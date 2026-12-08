"""救护时间线持久层：时间事件、迁移台账、观察任务、观察期交割凭据。"""
from __future__ import annotations

import json
from typing import Any

from app import store as app_store


# 三个可分别保存的时间字段
FIELD_DISPOSAL_START = "处置开始"
FIELD_COMPLETION = "完工时间"
FIELD_OBSERVATION_START = "观察起点"
TIME_FIELDS = (FIELD_DISPOSAL_START, FIELD_COMPLETION, FIELD_OBSERVATION_START)

# 观察任务状态
TASK_PENDING = "待观察"
TASK_ACTIVE = "观察中"
TASK_CONFLICT = "冲突"
TASK_TAKEN = "已接走"
TASK_RETURNED = "已交回"
# 仍占用班组的开放状态（窗口冲突判定范围）
OPEN_TASK_STATUSES = (TASK_PENDING, TASK_ACTIVE, TASK_CONFLICT)
TERMINAL_TASK_STATUSES = (TASK_TAKEN, TASK_RETURNED)

SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS rescue_time_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rescue_id INTEGER NOT NULL,
        rescue_code TEXT NOT NULL,
        field TEXT NOT NULL,
        value TEXT NOT NULL,
        source TEXT NOT NULL,
        original_text TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        UNIQUE(rescue_id, field)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rescue_migration_ledger (
        rescue_id INTEGER PRIMARY KEY,
        rescue_code TEXT NOT NULL,
        original_text TEXT,
        missing TEXT NOT NULL DEFAULT '[]',
        batch_id TEXT,
        status TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS observation_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rescue_id INTEGER NOT NULL,
        rescue_code TEXT NOT NULL,
        tree_code TEXT,
        crew TEXT,
        source TEXT NOT NULL,
        status TEXT NOT NULL,
        scheduled_start TEXT,
        scheduled_end TEXT,
        actual_start TEXT,
        actual_end TEXT,
        conflict_with TEXT,
        notes TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        UNIQUE(rescue_id, crew, source)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS handoff_vouchers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER,
        rescue_id INTEGER NOT NULL,
        rescue_code TEXT NOT NULL,
        crew TEXT NOT NULL,
        plan_code TEXT,
        kind TEXT NOT NULL,
        observation_start TEXT,
        voucher_time TEXT NOT NULL,
        note TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    )
    """,
]


def ensure_rescue_schema(db) -> None:
    for sql in SCHEMA_SQL:
        db.execute(sql)


# ---------------- 时间事件 ----------------

def insert_time_event_if_absent(
    rescue_id: int, rescue_code: str, field: str, value: str, source: str,
    original_text: str | None = None,
) -> bool:
    """只在该字段尚无已确认时间时插入；返回是否真正写入（已存在则不覆盖）。"""
    lastrowid, rowcount = app_store.store.db_execute(
        """
        INSERT OR IGNORE INTO rescue_time_events
            (rescue_id, rescue_code, field, value, source, original_text)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (rescue_id, rescue_code, field, value, source, original_text),
    )
    return rowcount > 0


def list_time_events(rescue_id: int) -> list[dict[str, Any]]:
    return app_store.store.db_query(
        "SELECT * FROM rescue_time_events WHERE rescue_id=? ORDER BY id",
        (rescue_id,),
    )


def get_time_event(rescue_id: int, field: str) -> dict[str, Any] | None:
    rows = app_store.store.db_query(
        "SELECT * FROM rescue_time_events WHERE rescue_id=? AND field=?",
        (rescue_id, field),
    )
    return rows[0] if rows else None


# ---------------- 迁移台账 ----------------

def get_ledger(rescue_id: int) -> dict[str, Any] | None:
    rows = app_store.store.db_query(
        "SELECT * FROM rescue_migration_ledger WHERE rescue_id=?", (rescue_id,)
    )
    return rows[0] if rows else None


def upsert_ledger(
    rescue_id: int, rescue_code: str, original_text: str | None,
    missing: list[str], batch_id: str, status: str,
) -> None:
    app_store.store.db_execute(
        """
        INSERT INTO rescue_migration_ledger
            (rescue_id, rescue_code, original_text, missing, batch_id, status, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
        ON CONFLICT(rescue_id) DO UPDATE SET
            rescue_code=excluded.rescue_code,
            original_text=excluded.original_text,
            missing=excluded.missing,
            batch_id=excluded.batch_id,
            status=excluded.status,
            updated_at=datetime('now', 'localtime')
        """,
        (rescue_id, rescue_code, original_text, json.dumps(
            missing, ensure_ascii=False), batch_id, status),
    )


def list_ledger() -> list[dict[str, Any]]:
    return app_store.store.db_query(
        "SELECT * FROM rescue_migration_ledger ORDER BY rescue_id"
    )


# ---------------- 观察任务 ----------------

def insert_task(data: dict[str, Any]) -> int:
    columns = [
        "rescue_id", "rescue_code", "tree_code", "crew", "source", "status",
        "scheduled_start", "scheduled_end", "actual_start", "actual_end",
        "conflict_with", "notes",
    ]
    placeholders = ", ".join("?" for _ in columns)
    values = [data.get(col) for col in columns]
    lastrowid, _ = app_store.store.db_execute(
        f"INSERT INTO observation_tasks ({', '.join(columns)}) VALUES ({placeholders})",
        values,
    )
    return lastrowid


def get_task(task_id: int) -> dict[str, Any] | None:
    rows = app_store.store.db_query(
        "SELECT * FROM observation_tasks WHERE id=?", (task_id,)
    )
    return rows[0] if rows else None


def list_tasks(rescue_id: int | None = None, crew: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM observation_tasks WHERE 1=1"
    params: list[Any] = []
    if rescue_id is not None:
        sql += " AND rescue_id=?"
        params.append(rescue_id)
    if crew is not None:
        sql += " AND crew=?"
        params.append(crew)
    sql += " ORDER BY id"
    return app_store.store.db_query(sql, params)


def find_task(rescue_id: int, crew: str | None, source: str | None = None) -> dict[str, Any] | None:
    sql = "SELECT * FROM observation_tasks WHERE rescue_id=?"
    params: list[Any] = [rescue_id]
    if crew is None:
        sql += " AND crew IS NULL"
    else:
        sql += " AND crew=?"
        params.append(crew)
    if source is not None:
        sql += " AND source=?"
        params.append(source)
    rows = app_store.store.db_query(sql + " ORDER BY id LIMIT 1", params)
    return rows[0] if rows else None


def update_task(task_id: int, changes: dict[str, Any]) -> None:
    if not changes:
        return
    assignments = ", ".join(f"{key}=?" for key in changes)
    params = [*changes.values(), task_id]
    app_store.store.db_execute(
        f"UPDATE observation_tasks SET {assignments}, "
        "updated_at=datetime('now', 'localtime') WHERE id=?",
        params,
    )


# ---------------- 交割凭据 ----------------

def insert_voucher(data: dict[str, Any]) -> int:
    columns = [
        "task_id", "rescue_id", "rescue_code", "crew", "plan_code",
        "kind", "observation_start", "voucher_time", "note",
    ]
    placeholders = ", ".join("?" for _ in columns)
    values = [data.get(col) for col in columns]
    lastrowid, _ = app_store.store.db_execute(
        f"INSERT INTO handoff_vouchers ({', '.join(columns)}) VALUES ({placeholders})",
        values,
    )
    return lastrowid


def get_voucher(voucher_id: int) -> dict[str, Any] | None:
    rows = app_store.store.db_query(
        "SELECT * FROM handoff_vouchers WHERE id=?", (voucher_id,)
    )
    return rows[0] if rows else None


def list_vouchers(rescue_id: int | None = None) -> list[dict[str, Any]]:
    if rescue_id is None:
        return app_store.store.db_query("SELECT * FROM handoff_vouchers ORDER BY id")
    return app_store.store.db_query(
        "SELECT * FROM handoff_vouchers WHERE rescue_id=? ORDER BY id", (rescue_id,)
    )
