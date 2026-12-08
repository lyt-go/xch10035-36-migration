"""救护时间线迁移、补传、观察期交割的端到端业务测试。

场景主线（旧案 R21 / R22）：
- R21 旧库只填 09:00，养护班按旧库收到一个“已领但未开始观察”的候办班次；
- 迁移保留 09:00 原文并登记缺项，不能把开始处理当作观察已开始；
- 补传 09:40 完工、10:05 观察起点后才生成观察任务；
- R22 同班组请求，旧安排与更正后观察期限冲突；
- 养护方案凭观察期交割凭据接走/交回，履历不删除；
- 迁移中断可续跑，重跑不重复生成观察任务，已确认时间不被旧值覆盖。
"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path
    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]
    from app.main import app
    client = TestClient(app)
    yield client
    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        del os.environ["WORKBENCH_DB"]
    try:
        os.unlink(path)
    except OSError:
        pass


def _create_rescue(client, code: str, text_time: str) -> int:
    resp = client.post("/api/emergency_rescue", json={"values": {
        "救护编号": code, "古树编号": "TREE-0003", "受灾类型": "台风折枝",
        "受损程度": "主枝折断", "救护措施": "断面修整", "救护效果": "待观察",
        "救护人": "何救护", "救护日期": text_time,
    }})
    assert resp.json()["ok"] is True
    return resp.json()["entry"]["id"]


CREW = "养护一班"


class TestMigrationOfLegacyText:
    def test_r21_plain_time_keeps_text_and_records_missing_items(self, fresh_client):
        """09:00 只能解释为处置开始；完工与观察起点是具体缺项，且不生成观察任务。"""
        client = fresh_client
        r21 = _create_rescue(client, "R21", "09:00")

        report = client.post("/api/rescue/migration/run", json={}).json()
        processed = {item["rescue_id"]: item for item in report["processed"]}
        item = processed[r21]
        # 原文 09:00 保留，只落处置开始
        assert item["original_text"] == "09:00"
        assert item["events_written"] == ["处置开始"]
        assert set(item["missing_fields"]) == {"完工时间", "观察起点"}
        assert item["tasks_created"] == []

        timeline = client.get(f"/api/rescue/{r21}/timeline").json()
        assert timeline["original_text"] == "09:00"
        assert timeline["events"]["处置开始"]["value"] == "09:00"
        assert "完工时间" in timeline["missing_fields"]
        assert "观察起点" in timeline["missing_fields"]
        # 开始处理不等于观察已开始：没有观察任务
        assert timeline["tasks"] == []
        assert timeline["vouchers"] == []

    def test_pure_date_legacy_record_marks_all_three_missing(self, fresh_client):
        """纯日期旧资料没有时刻，三个时间字段全部缺项，原文仍保留。"""
        client = fresh_client
        rid = _create_rescue(client, "R-OLD", "2025-08-15")
        report = client.post("/api/rescue/migration/run", json={}).json()
        item = next(i for i in report["processed"] if i["rescue_id"] == rid)
        assert item["events_written"] == []
        assert set(item["missing_fields"]) == {"处置开始", "完工时间", "观察起点"}
        assert item["original_text"] == "2025-08-15"

    def test_migration_is_resumable_and_skips_done_cases(self, fresh_client):
        """中断后续跑：已完整迁移的旧案跳过，部分迁移/未迁移旧案接续完成。"""
        client = fresh_client
        a = _create_rescue(client, "RA", "08:00")
        b = _create_rescue(client, "RB", "09:00")

        first = client.post("/api/rescue/migration/run", json={"rescue_id": a}).json()
        assert [i["rescue_id"] for i in first["processed"]] == [a]

        # 给 A 补齐缺项使其成为完整迁移，验证再跑时整体跳过
        client.post(f"/api/rescue/{a}/backfill", json={
            "field": "完工时间", "value": "08:40"})
        client.post(f"/api/rescue/{a}/backfill", json={
            "field": "观察起点", "value": "09:05", "crew": CREW})

        second = client.post("/api/rescue/migration/run", json={}).json()
        processed_ids = [i["rescue_id"] for i in second["processed"]]
        skipped_ids = [i["rescue_id"] for i in second["skipped"]]
        assert b in processed_ids
        assert a in skipped_ids

        ledger = client.get("/api/rescue/migration/ledger").json()
        entries = {row["rescue_id"]: row for row in ledger}
        assert entries[a]["status"] == "已迁移"
        assert entries[b]["original_text"] == "09:00"
        # 已完整迁移的 A 只有一条观察任务，未被再跑复制
        assert len(client.get(f"/api/rescue/{a}/timeline").json()["tasks"]) == 1


class TestBackfillAndConflict:
    def test_backfill_creates_observation_task_and_r22_conflicts(self, fresh_client):
        client = fresh_client
        r21 = _create_rescue(client, "R21", "09:00")
        r22 = _create_rescue(client, "R22", "09:10")
        client.post("/api/rescue/migration/run", json={})

        # 补传完工 09:40：仍无观察任务（观察起点未确认）
        completion = client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "完工时间", "value": "09:40"}).json()
        assert completion["accepted"] is True
        assert client.get(f"/api/rescue/{r21}/timeline").json()["tasks"] == []

        # 补传观察起点 10:05，指定原养护班：观察任务才生成
        obs = client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "观察起点", "value": "10:05", "crew": CREW}).json()
        assert obs["accepted"] is True
        task21 = obs["task"]
        assert task21["status"] == "待观察"
        assert task21["scheduled_start"] == "10:05"
        # 观察期自观察起点开放，完工时间不作为窗口终点
        assert task21["scheduled_end"] is None
        assert task21["crew"] == CREW
        # 完工时间作为独立时间事实保留
        timeline = client.get(f"/api/rescue/{r21}/timeline").json()
        assert timeline["events"]["完工时间"]["value"] == "09:40"

        # R22 也请求同一班，观察窗口与 R21 重叠 → 冲突并记录冲突对象
        client.post(f"/api/rescue/{r22}/backfill", json={
            "field": "完工时间", "value": "09:50"})
        r22_obs = client.post(f"/api/rescue/{r22}/backfill", json={
            "field": "观察起点", "value": "10:00", "crew": CREW}).json()
        task22 = r22_obs["task"]
        assert task22["status"] == "冲突"
        assert "R21" in task22["conflict_with"]
        assert any(c["rescue_id"] == r21 for c in r22_obs["conflicts"])

        # R21 原班仍是待观察的在办责任（已接单但还没开始观察）
        detail = client.get(f"/api/rescue/{r21}/handoff").json()
        assignment = detail["assignments"][0]
        assert assignment["crew"] == CREW
        assert assignment["status"] == "待观察"
        assert assignment["still_responsible"] is True

    def test_confirmed_time_cannot_be_overwritten_by_old_value(self, fresh_client):
        """已被现场确认的时间事实拒绝覆盖；重跑迁移不重复生成观察任务。"""
        client = fresh_client
        r21 = _create_rescue(client, "R21", "09:00")
        client.post("/api/rescue/migration/run", json={})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "完工时间", "value": "09:40"})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "观察起点", "value": "10:05", "crew": CREW})

        before = client.get(f"/api/rescue/{r21}/timeline").json()
        assert len(before["tasks"]) == 1

        # 试图用旧值/另一值覆盖观察起点 → 拒绝，保留 10:05
        again = client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "观察起点", "value": "09:00", "crew": CREW}).json()
        assert again["accepted"] is False
        timeline = client.get(f"/api/rescue/{r21}/timeline").json()
        assert timeline["events"]["观察起点"]["value"] == "10:05"

        # 再跑迁移：R21 已迁移完成被跳过，观察任务仍只有一条
        rerun = client.post("/api/rescue/migration/run", json={}).json()
        assert all(i["rescue_id"] != r21 for i in rerun["processed"])
        timeline = client.get(f"/api/rescue/{r21}/timeline").json()
        assert len(timeline["tasks"]) == 1

    def test_backfill_before_migration_does_not_duplicate_task(self, fresh_client):
        """补传与迁移重叠：先补传观察起点生成的任务，迁移不得再生成一条。"""
        client = fresh_client
        rid = _create_rescue(client, "RBF", "09:00")
        client.post(f"/api/rescue/{rid}/backfill", json={
            "field": "完工时间", "value": "09:40"})
        client.post(f"/api/rescue/{rid}/backfill", json={
            "field": "观察起点", "value": "10:05", "crew": CREW})
        assert len(client.get(f"/api/rescue/{rid}/timeline").json()["tasks"]) == 1

        # 之后才跑迁移：接续补齐处置开始，观察任务仍只有一条（幂等不重复）
        report = client.post("/api/rescue/migration/run", json={}).json()
        item = next(i for i in report["processed"] if i["rescue_id"] == rid)
        assert item["resumed"] is True
        assert item["events_written"] == ["处置开始"]
        assert item["tasks_created"] == []
        timeline = client.get(f"/api/rescue/{rid}/timeline").json()
        assert len(timeline["tasks"]) == 1
        assert timeline["ledger"]["status"] == "已迁移"

    def test_restart_after_confirmed_backfill_keeps_single_task(self, fresh_client):
        """中断后重启迁移：R21 已确认的观察起点不会在再跑时重复生成观察任务。"""
        client = fresh_client
        r21 = _create_rescue(client, "R21", "09:00")
        # 先迁移单案（模拟中断前的进度），再补传观察起点
        client.post("/api/rescue/migration/run", json={"rescue_id": r21})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "完工时间", "value": "09:40"})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "观察起点", "value": "10:05", "crew": CREW})
        assert len(client.get(f"/api/rescue/{r21}/timeline").json()["tasks"]) == 1

        # 重启完整迁移：R21 已在台账中被跳过，观察任务依旧只有一条
        rerun = client.post("/api/rescue/migration/run", json={}).json()
        assert all(i["rescue_id"] != r21 for i in rerun["processed"])
        assert len(client.get(f"/api/rescue/{r21}/timeline").json()["tasks"]) == 1


class TestHandoffVoucher:
    def test_takeover_requires_observation_start(self, fresh_client):
        """没有观察起点不能交割接班。"""
        client = fresh_client
        rid = _create_rescue(client, "RX", "09:00")
        client.post("/api/rescue/migration/run", json={})
        resp = client.post(f"/api/rescue/{rid}/handoff/take", json={
            "plan_code": "CONS-X", "voucher_time": "10:30", "crew": CREW})
        assert resp.status_code == 400
        assert "观察起点" in resp.json()["detail"]

    def test_take_over_hand_back_and_next_takeover_query(self, fresh_client):
        client = fresh_client
        r21 = _create_rescue(client, "R21", "09:00")
        r22 = _create_rescue(client, "R22", "09:10")
        client.post("/api/rescue/migration/run", json={})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "完工时间", "value": "09:40"})
        client.post(f"/api/rescue/{r21}/backfill", json={
            "field": "观察起点", "value": "10:05", "crew": CREW})
        client.post(f"/api/rescue/{r22}/backfill", json={
            "field": "完工时间", "value": "09:50"})
        client.post(f"/api/rescue/{r22}/backfill", json={
            "field": "观察起点", "value": "10:00", "crew": CREW})

        # 养护方案凭观察期交割凭据接走 R21 现场观察
        take = client.post(f"/api/rescue/{r21}/handoff/take", json={
            "plan_code": "CONS-0002", "voucher_time": "10:05", "crew": CREW}).json()
        assert take["ok"] is True
        assert take["task"]["status"] == "已接走"
        assert take["task"]["actual_start"] == "10:05"
        voucher = take["voucher"]
        assert voucher["kind"] == "接走"
        assert voucher["observation_start"] == "10:05"
        assert voucher["plan_code"] == "CONS-0002"

        # 重新打开交接详情：原班仍负责 R21（已接走），分配履历保留
        detail = client.get(f"/api/rescue/{r21}/handoff").json()
        assert detail["observation_start"] == "10:05"
        assignment = detail["assignments"][0]
        assert assignment["crew"] == CREW
        assert assignment["status"] == "已接走"
        assert assignment["still_responsible"] is True

        # 救护端查下一次实际接班：采用时间、班组、实际接班任务数
        nxt = client.get(f"/api/rescue/{r21}/next-takeover").json()
        assert nxt["next_crew"] == CREW
        assert nxt["next_plan_code"] == "CONS-0002"
        assert nxt["adopted_time"] == "10:05"
        assert nxt["adopted_observation_start"] == "10:05"
        assert nxt["actual_takeover_count"] == 1

        # 交回：履历保留为已交回，任务数仍计入实际接班
        back = client.post(f"/api/rescue/{r21}/handoff/return", json={
            "voucher_time": "16:00", "crew": CREW}).json()
        assert back["task"]["status"] == "已交回"
        assert back["task"]["actual_end"] == "16:00"
        nxt = client.get(f"/api/rescue/{r21}/next-takeover").json()
        assert nxt["actual_takeover_count"] == 1
        assert len(nxt["vouchers"]) == 2
        assert {v["kind"] for v in nxt["vouchers"]} == {"接走", "交回"}

        # 已交回后不能重复交回
        bad = client.post(f"/api/rescue/{r21}/handoff/return", json={
            "voucher_time": "17:00", "crew": CREW})
        assert bad.status_code == 404

        # R22 的冲突任务履历依旧保留，未被 R21 交割动作删除
        r22_detail = client.get(f"/api/rescue/{r22}/handoff").json()
        assert r22_detail["assignments"][0]["status"] == "冲突"
