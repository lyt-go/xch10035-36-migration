"""应急救护领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.rescue import repository as rescue_repo
from app.services.base import BaseModuleService


class EmergencyRescueService(BaseModuleService):
    MODULE = "emergency_rescue"
    ENTITY = "救护记录"
    OPERATION_TERM = "开始救护"
    ACTION_HOLD = None
    LIST_FIELDS = ["救护编号", "古树编号", "受灾类型", "受损程度", "救护措施", "救护效果", "救护人", "救护日期"]
    REQUIRED_FIELDS = ["救护编号", "古树编号", "受灾类型"]
    STATUS_ORDER = ["已发现", "救护中", "已救护", "持续观察"]
    ACTION_RULES = {"开始救护": "救护中", "救护完成": "已救护", "持续观察": "持续观察"}
    NEGATIVE_ACTIONS = []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        """详情附结构化救护时间线（处置开始/完工/观察起点）与观察任务、交割凭据。"""
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        events = {
            event["field"]: event["value"]
            for event in rescue_repo.list_time_events(entry_id)
        }
        ledger = rescue_repo.get_ledger(entry_id)
        entry = dict(entry)
        entry["处置开始"] = events.get("处置开始")
        entry["完工时间"] = events.get("完工时间")
        entry["观察起点"] = events.get("观察起点")
        entry["迁移缺项"] = ledger["missing"] if ledger else None
        entry["观察任务"] = rescue_repo.list_tasks(entry_id)
        entry["交割凭据"] = rescue_repo.list_vouchers(entry_id)
        return entry
