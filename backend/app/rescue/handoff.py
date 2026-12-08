"""观察期交割：养护方案凭交割凭据接走/交回现场观察。

- 接班条件：救护案必须已有确认的「观察起点」，凭据随接走动作留痕。
- 已经接走或被交回的班组分配只改状态、不删除，履历完整保留。
- 救护端可查本案下一次实际由谁接手、采用的时间以及实际接班任务数。
"""
from __future__ import annotations

from typing import Any

from app.rescue import repository as repo
from app.rescue.repository import (
    FIELD_OBSERVATION_START,
    TASK_RETURNED,
    TASK_TAKEN,
    OPEN_TASK_STATUSES,
)
from app.store import store

MODULE = "emergency_rescue"
VOUCHER_TAKE = "接走"
VOUCHER_RETURN = "交回"


class ObservationHandoff:
    def take_over(
        self, rescue_id: int, *, plan_code: str, voucher_time: str,
        crew: str | None = None, task_id: int | None = None, note: str | None = None,
    ) -> dict[str, Any]:
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            raise LookupError(f"救护记录 {rescue_id} 不存在")
        observation = repo.get_time_event(rescue_id, FIELD_OBSERVATION_START)
        if observation is None:
            # 观察起点未确认，交割凭据不能成立：不能把开始处理当作观察已开始
            raise ValueError("观察起点尚未确认，无法出具观察期交割凭据接班")

        task = self._locate_task(rescue_id, crew, task_id, statuses=OPEN_TASK_STATUSES)
        if task is None:
            raise LookupError("该救护案没有可接走的在办观察任务")
        if task["status"] not in OPEN_TASK_STATUSES:
            raise ValueError(f"观察任务当前为「{task['status']}」，不能再次接走")

        repo.update_task(task["id"], {
            "status": TASK_TAKEN,
            "actual_start": voucher_time,
            "notes": f"养护方案 {plan_code} 凭观察期交割凭据接走现场观察",
        })
        voucher_id = repo.insert_voucher({
            "task_id": task["id"],
            "rescue_id": rescue_id,
            "rescue_code": task["rescue_code"],
            "crew": task["crew"],
            "plan_code": plan_code,
            "kind": VOUCHER_TAKE,
            "observation_start": observation["value"],
            "voucher_time": voucher_time,
            "note": note,
        })
        return {
            "ok": True,
            "task": repo.get_task(task["id"]),
            "voucher": repo.get_voucher(voucher_id),
        }

    def hand_back(
        self, rescue_id: int, *, voucher_time: str,
        crew: str | None = None, task_id: int | None = None, note: str | None = None,
    ) -> dict[str, Any]:
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            raise LookupError(f"救护记录 {rescue_id} 不存在")
        # 只能交回处于“已接走”的任务（已交回/在办任务不在此列）
        task = self._locate_task(rescue_id, crew, task_id, statuses=(TASK_TAKEN,))
        if task is None:
            raise LookupError("该救护案没有处于已接走状态的观察任务，无法交回")
        repo.update_task(task["id"], {
            "status": TASK_RETURNED,
            "actual_end": voucher_time,
            "notes": "养护班交回现场观察，班组分配履历保留",
        })
        observation = repo.get_time_event(rescue_id, FIELD_OBSERVATION_START)
        repo.insert_voucher({
            "task_id": task["id"],
            "rescue_id": rescue_id,
            "rescue_code": task["rescue_code"],
            "crew": task["crew"],
            "plan_code": None,
            "kind": VOUCHER_RETURN,
            "observation_start": observation["value"] if observation else None,
            "voucher_time": voucher_time,
            "note": note,
        })
        return {
            "ok": True,
            "task": repo.get_task(task["id"]),
            "voucher": repo.list_vouchers(rescue_id)[-1],
        }

    def next_takeover(self, rescue_id: int) -> dict[str, Any]:
        """救护端查询：本案下一次实际由谁接手、采用时间与实际接班任务数。"""
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            raise LookupError(f"救护记录 {rescue_id} 不存在")
        vouchers = [v for v in repo.list_vouchers(rescue_id) if v["kind"] == VOUCHER_TAKE]
        tasks = repo.list_tasks(rescue_id)
        actual_tasks = [t for t in tasks if t["status"] in (TASK_TAKEN, TASK_RETURNED)]
        latest = vouchers[-1] if vouchers else None
        return {
            "rescue_id": rescue_id,
            "rescue_code": entry.get("救护编号"),
            "adopted_observation_start": (
                repo.get_time_event(rescue_id, FIELD_OBSERVATION_START) or {}
            ).get("value"),
            "next_crew": latest["crew"] if latest else None,
            "next_plan_code": latest["plan_code"] if latest else None,
            "adopted_time": latest["voucher_time"] if latest else None,
            "actual_takeover_count": len(actual_tasks),
            "tasks": tasks,
            "vouchers": repo.list_vouchers(rescue_id),
        }

    def handoff_detail(self, rescue_id: int) -> dict[str, Any]:
        """重新打开养护交接详情：核对原班是否仍负责该救护案。"""
        entry = store.find(MODULE, rescue_id)
        if entry is None:
            raise LookupError(f"救护记录 {rescue_id} 不存在")
        tasks = repo.list_tasks(rescue_id)
        return {
            "rescue_id": rescue_id,
            "rescue_code": entry.get("救护编号"),
            "observation_start": (
                repo.get_time_event(rescue_id, FIELD_OBSERVATION_START) or {}
            ).get("value"),
            "assignments": [
                {
                    "task_id": task["id"],
                    "crew": task["crew"],
                    "source": task["source"],
                    "status": task["status"],
                    "scheduled_start": task["scheduled_start"],
                    "actual_start": task["actual_start"],
                    "actual_end": task["actual_end"],
                    "conflict_with": task["conflict_with"],
                    "still_responsible": task["status"] in OPEN_TASK_STATUSES + (TASK_TAKEN,),
                }
                for task in tasks
            ],
            "vouchers": repo.list_vouchers(rescue_id),
        }

    def _locate_task(
        self, rescue_id: int, crew: str | None, task_id: int | None,
        statuses: tuple[str, ...],
    ) -> dict[str, Any] | None:
        if task_id is not None:
            task = repo.get_task(task_id)
            if task and task["rescue_id"] == rescue_id and task["status"] in statuses:
                return task
            return None
        for task in repo.list_tasks(rescue_id):
            if task["status"] in statuses and (crew is None or task["crew"] == crew):
                return task
        return None


handoff = ObservationHandoff()
