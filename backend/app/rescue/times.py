"""救护时间文本解析与观察窗口冲突判定。

兼容三类历史文本：
- 纯时刻 ``09:00``（旧库“救护日期”只填时刻的场景）
- 纯日期 ``2026-08-12``
- 日期+时刻 ``2026-08-12 09:00`` / ``2026-08-12T09:00``
"""
from __future__ import annotations

import re
from datetime import datetime, date

_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_DATETIME_RE = re.compile(
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T]?([01]?\d|2[0-3])?:?([0-5]\d)?"
)


def extract_time_of_day(text: str | None) -> str | None:
    """从文本中提取 HH:MM；无时刻返回 None（不把纯日期当作时刻）。"""
    if not text:
        return None
    match = _TIME_RE.search(str(text))
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def parse_value(text: str | None) -> tuple[str | None, str | None, str | None]:
    """返回 (日期, 时刻, 归一化原文)。纯时刻文本的日期为 None。"""
    if not text:
        return None, None, None
    raw = str(text).strip()
    time_of_day = extract_time_of_day(raw)
    match = _DATETIME_RE.search(raw)
    day = None
    if match and match.group(1):
        day = (
            f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-"
            f"{int(match.group(3)):02d}"
        )
    if day and time_of_day:
        return day, time_of_day, f"{day} {time_of_day}"
    if time_of_day:
        return None, time_of_day, time_of_day
    if day:
        return day, None, day
    return None, None, raw


def sort_key(value: str | None):
    """生成可比较键：完整日期时刻 > 纯时刻 > 纯日期 > 空值。"""
    day, time_of_day, _ = parse_value(value)
    if day and time_of_day:
        return (2, datetime.strptime(f"{day} {time_of_day}", "%Y-%m-%d %H:%M"))
    if time_of_day:
        today = date.today().isoformat()
        return (1, datetime.strptime(f"{today} {time_of_day}", "%Y-%m-%d %H:%M"))
    if day:
        return (0, datetime.strptime(day, "%Y-%m-%d"))
    return (-1, datetime.min)


def overlaps(start_a: str | None, end_a: str | None,
             start_b: str | None, end_b: str | None) -> bool:
    """两个半开观察窗口是否重叠。同案同班组不视为冲突（由调用方排除）。

    纯时刻与完整日期时刻可混合比较；任一边界缺失按开区间处理；
    两个带日期的起点若不在同一天，直接判为不重叠。
    """
    if not start_a or not start_b:
        return False
    day_a, _, _ = parse_value(start_a)
    day_b, _, _ = parse_value(start_b)
    if day_a and day_b and day_a != day_b:
        return False
    key_a_start, key_b_start = sort_key(start_a), sort_key(start_b)
    key_a_end = sort_key(end_a) if end_a else None
    key_b_end = sort_key(end_b) if end_b else None
    # 完全无交集：A 在 B 前，或 B 在 A 前
    if key_a_end is not None and key_a_end <= key_b_start:
        return False
    if key_b_end is not None and key_b_end <= key_a_start:
        return False
    return True
