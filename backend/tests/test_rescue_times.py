"""救护时间文本解析与观察窗口冲突的单元测试。"""
from __future__ import annotations

import pytest

from app.rescue.times import extract_time_of_day, overlaps, parse_value


@pytest.mark.parametrize(
    "text, expected",
    [
        ("09:00", "09:00"),
        ("2026-08-12 09:05", "09:05"),
        ("2026-08-12T09:05", "09:05"),
        ("上午9点", None),
        ("2026-08-12", None),
        ("", None),
        (None, None),
    ],
)
def test_extract_time_of_day(text, expected):
    assert extract_time_of_day(text) == expected


def test_parse_plain_time_has_no_date():
    day, time_of_day, normalized = parse_value("09:00")
    assert day is None
    assert time_of_day == "09:00"
    assert normalized == "09:00"


def test_parse_datetime_and_plain_date():
    assert parse_value("2026-08-12 09:00") == ("2026-08-12", "09:00", "2026-08-12 09:00")
    assert parse_value("2026-08-12") == ("2026-08-12", None, "2026-08-12")


def test_overlap_same_day_open_windows():
    # 两个开放窗口（无终点），同日时刻重叠
    assert overlaps("10:05", None, "10:00", None) is True
    assert overlaps("09:00", "10:00", "10:00", "11:00") is False  # 半开，端点相接不重叠
    assert overlaps("09:00", "10:30", "10:00", "11:00") is True


def test_overlap_different_dated_days_never_conflicts():
    assert overlaps("2026-08-12 10:05", None, "2026-08-13 10:00", None) is False


def test_overlap_missing_start():
    assert overlaps(None, "10:00", "09:00", None) is False
