"""存量救护文本时间迁移：可中断续跑、按案幂等、缺项显式留痕。

规则要点：
- 旧库只有一个文本字段「救护日期」。09:00 这类纯时刻只能解释为**处置开始**，
  完工时间与观察起点属于缺项，绝不把开始处理当作观察已开始。
- 迁移为每个旧案在迁移台账留痕（原文、缺项、批次、状态），中断后重跑只处理
  尚未迁移或未完成的旧案，已确认的补传不会重复生成观察任务。
- 观察起点确认后，才为承接班组生成一条观察任务；旧安排（无观察起点时由旧库
  派给养护班的候办班次）与新观察窗口冲突的，标记冲突并记录冲突对象。
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from app.rescue import repository as repo
from app.rescue.repository import (
    FIELD_COMPLETION,
    FIELD_DISPOSAL_START,
    FIELD_OBSERVATION_START,
    TASK_CONFLICT,
    TASK_PENDING,
    OPEN_TASK_STATUSES,
)
from app.rescue.times import overlaps, parse_value
from app.store import store

MODULE = "emergency_rescue"
LEDGER_DONE = "已迁移"
LEDGER_PARTIAL = "部分迁移"
TASK_SOURCE_MIGRATION = "迁移"


class RescueMigration:
    # ---------- 读侧：结构化时间视图 ----------
    def rescue_timeline(self, rescue_id: int) -> dict[str, Any]:
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            return {}
        events = {event["field"]: event for event in repo.list_time_events(rescue_id)}
        ledger = repo.get_ledger(rescue_id)
        missing: list[str] = []
        if ledger is not None:
            missing = json.loads(ledger["missing"] or "[]")
        return {
            "rescue": entry,
            "original_text": entry.get("救护日期"),
            "events": events,
            "ledger": ledger,
            "missing_fields": missing,
            "tasks": repo.list_tasks(rescue_id),
            "vouchers": repo.list_vouchers(rescue_id),
        }

    # ---------- 迁移 ----------
    def run(self, *, only_rescue_id: int | None = None) -> dict[str, Any]:
        """迁移全部旧案（或单案）。每案独立提交，中断后可接续完成其余旧案。"""
        batch_id = uuid.uuid4().hex[:12]
        rows = store.rows(MODULE)
        if only_rescue_id is not None:
            rows = [row for row in rows if row["id"] == only_rescue_id]
        report = {"batch_id": batch_id, "processed": [], "skipped": []}
        for row in rows:
            ledger = repo.get_ledger(row["id"])
            # 已完整迁移的旧案整体跳过（观察任务绝不重复生成）；
            # 部分迁移（数据缺项/中断）的旧案再处理一次以接续补齐，
            # 任务幂等逻辑保证已确认的补传不会重复生成观察任务。
            if ledger is not None and ledger["status"] == LEDGER_DONE:
                report["skipped"].append(
                    {"rescue_id": row["id"], "reason": "已迁移，跳过"}
                )
                continue
            result = self._migrate_one(row, batch_id)
            if ledger is not None:
                result["resumed"] = True
            report["processed"].append(result)
        return report

    def _migrate_one(self, row: dict[str, Any], batch_id: str) -> dict[str, Any]:
        rescue_id = row["id"]
        rescue_code = row.get("救护编号") or f"RESCUE-{rescue_id}"
        original_text = row.get("救护日期") or ""
        _, time_of_day, normalized = parse_value(original_text)

        events_written: list[str] = []
        if time_of_day:
            # 纯时刻/含时刻原文：只能确认为处置开始；观察起点不在此处产生
            if repo.insert_time_event_if_absent(
                rescue_id, rescue_code, FIELD_DISPOSAL_START, normalized,
                TASK_SOURCE_MIGRATION, original_text=original_text,
            ):
                events_written.append(FIELD_DISPOSAL_START)

        existing_fields = {event["field"] for event in repo.list_time_events(rescue_id)}
        missing = [field for field in repo.TIME_FIELDS if field not in existing_fields]
        # 缺项必须具体：原文与缺项同时保留在台账
        repo.upsert_ledger(
            rescue_id, rescue_code, original_text, missing, batch_id,
            LEDGER_DONE if not missing else LEDGER_PARTIAL,
        )

        tasks_created: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        observation_event = repo.get_time_event(rescue_id, FIELD_OBSERVATION_START)
        if observation_event is not None:
            # 观察起点已确认（先于迁移的补传）：据此生成观察任务并做窗口冲突判定
            created, conflict_list = self._ensure_observation_task(
                row, rescue_code, observation_event["value"],
                source=observation_event["source"],
            )
            if created:
                tasks_created.append(created)
            conflicts.extend(conflict_list)

        return {
            "rescue_id": rescue_id,
            "rescue_code": rescue_code,
            "original_text": original_text,
            "normalized": normalized,
            "events_written": events_written,
            "missing_fields": missing,
            "tasks_created": tasks_created,
            "conflicts": conflicts,
        }

    # ---------- 补传 ----------
    def backfill(
        self, rescue_id: int, field: str, value: str, *, crew: str | None = None,
    ) -> dict[str, Any]:
        """补传一个时间点。已被现场确认的时间不得被旧值覆盖（INSERT OR IGNORE）。"""
        if field not in repo.TIME_FIELDS:
            raise ValueError(f"不支持的时间字段：{field}")
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            raise LookupError(f"救护记录 {rescue_id} 不存在")
        rescue_code = entry.get("救护编号") or f"RESCUE-{rescue_id}"
        _, _, normalized = parse_value(value)

        existing = repo.get_time_event(rescue_id, field)
        if existing is not None:
            # 已交班/已确认的履历保持当时的时间事实，拒绝覆盖
            return {
                "accepted": False,
                "reason": "该时间已被现场确认，保留原时间事实，不得覆盖",
                "existing": existing,
            }

        written = repo.insert_time_event_if_absent(
            rescue_id, rescue_code, field, normalized, "补传",
            original_text=value,
        )
        result: dict[str, Any] = {
            "accepted": written, "field": field, "value": normalized,
        }
        if field == FIELD_OBSERVATION_START and written:
            task, conflicts = self._ensure_observation_task(
                entry, rescue_code, normalized, source="补传", crew=crew,
            )
            result["task"] = task
            result["conflicts"] = conflicts
        # 刷新台账缺项
        self._refresh_ledger(rescue_id, rescue_code)
        return result

    # ---------- 观察任务与冲突 ----------
    def _ensure_observation_task(
        self, entry: dict[str, Any], rescue_code: str, observation_start: str,
        *, source: str, crew: str | None = None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """按 (救护案, 班组, 来源) 幂等创建观察任务；与同班其它在办任务判冲突。"""
        rescue_id = entry["id"]
        # 补传先于迁移时观察任务可能已存在：任何在案任务都阻止重复生成
        if repo.list_tasks(rescue_id):
            existing_task = repo.list_tasks(rescue_id)[0]
            return None, self._conflicts_for(existing_task)

        completion = repo.get_time_event(rescue_id, FIELD_COMPLETION)
        task_data = {
            "rescue_id": rescue_id,
            "rescue_code": rescue_code,
            "tree_code": entry.get("古树编号"),
            "crew": crew,
            "source": source,
            "status": TASK_PENDING,
            "scheduled_start": observation_start,
            # 观察期自观察起点向后开放，完工时间不是观察窗口终点
            "scheduled_end": None,
            "actual_start": None,
            "actual_end": None,
            "conflict_with": None,
            "notes": (
                "观察起点已确认，待养护班承接现场观察"
                + (f"；救护完工时间 {completion['value']}" if completion else "")
            ),
        }
        task_id = repo.insert_task(task_data)
        task = repo.get_task(task_id)

        conflicts = self._detect_conflicts(task)
        if conflicts:
            repo.update_task(task_id, {
                "status": TASK_CONFLICT,
                "conflict_with": "; ".join(
                    f"{c['rescue_code']}({c['scheduled_start']}起)" for c in conflicts
                ),
                "notes": "旧安排与更正后观察期限冲突，待养护交接核对",
            })
            task = repo.get_task(task_id)
        return task, conflicts

    def _detect_conflicts(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        if not task["crew"] or not task["scheduled_start"]:
            return []
        candidates = [
            other for other in repo.list_tasks(crew=task["crew"])
            if other["id"] != task["id"]
            and other["rescue_id"] != task["rescue_id"]
            and other["status"] in OPEN_TASK_STATUSES
        ]
        return [
            other for other in candidates
            if overlaps(
                task["scheduled_start"], task["scheduled_end"],
                other["scheduled_start"], other["scheduled_end"],
            )
        ]

    def _conflicts_for(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        return self._detect_conflicts(task)

    def _refresh_ledger(self, rescue_id: int, rescue_code: str) -> None:
        entry = store.find(MODULE, rescue_id) or {}
        ledger = repo.get_ledger(rescue_id)
        original_text = (
            ledger["original_text"] if ledger else entry.get("救护日期", "")
        )
        existing_fields = {event["field"] for event in repo.list_time_events(rescue_id)}
        missing = [field for field in repo.TIME_FIELDS if field not in existing_fields]
        repo.upsert_ledger(
            rescue_id, rescue_code, original_text, missing,
            ledger["batch_id"] if ledger else "backfill",
            LEDGER_DONE if not missing else LEDGER_PARTIAL,
        )


migration = RescueMigration()
