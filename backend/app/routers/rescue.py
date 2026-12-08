"""救护时间线接口：迁移、补传、观察期交割与接班查询。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.rescue import repository as repo
from app.rescue.handoff import handoff
from app.rescue.migration import migration

router = APIRouter(prefix="/api/rescue", tags=["救护时间线"])


class BackfillPayload(BaseModel):
    field: str
    value: str
    crew: str | None = None


class MigrationPayload(BaseModel):
    rescue_id: int | None = None


class TakeOverPayload(BaseModel):
    plan_code: str
    voucher_time: str
    crew: str | None = None
    task_id: int | None = None
    note: str | None = None


class HandBackPayload(BaseModel):
    voucher_time: str
    crew: str | None = None
    task_id: int | None = None
    note: str | None = None


@router.post("/migration/run")
def run_migration(payload: MigrationPayload) -> dict[str, Any]:
    """运行（或断点续跑）存量救护时间迁移。"""
    return migration.run(only_rescue_id=payload.rescue_id)


@router.get("/migration/ledger")
def migration_ledger() -> list[dict[str, Any]]:
    return repo.list_ledger()


@router.get("/tasks")
def all_tasks(crew: str | None = None) -> list[dict[str, Any]]:
    return repo.list_tasks(crew=crew)


@router.get("/{rescue_id}/timeline")
def rescue_timeline(rescue_id: int) -> dict[str, Any]:
    result = migration.rescue_timeline(rescue_id)
    if not result:
        raise HTTPException(status_code=404, detail=f"救护记录 {rescue_id} 不存在")
    return result


@router.post("/{rescue_id}/backfill")
def backfill_time(rescue_id: int, payload: BackfillPayload) -> dict[str, Any]:
    try:
        return migration.backfill(
            rescue_id, payload.field, payload.value, crew=payload.crew)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{rescue_id}/handoff/take")
def take_over(rescue_id: int, payload: TakeOverPayload) -> dict[str, Any]:
    try:
        return handoff.take_over(
            rescue_id, plan_code=payload.plan_code, voucher_time=payload.voucher_time,
            crew=payload.crew, task_id=payload.task_id, note=payload.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{rescue_id}/handoff/return")
def hand_back(rescue_id: int, payload: HandBackPayload) -> dict[str, Any]:
    try:
        return handoff.hand_back(
            rescue_id, voucher_time=payload.voucher_time,
            crew=payload.crew, task_id=payload.task_id, note=payload.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{rescue_id}/handoff")
def handoff_detail(rescue_id: int) -> dict[str, Any]:
    try:
        return handoff.handoff_detail(rescue_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{rescue_id}/next-takeover")
def next_takeover(rescue_id: int) -> dict[str, Any]:
    try:
        return handoff.next_takeover(rescue_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
