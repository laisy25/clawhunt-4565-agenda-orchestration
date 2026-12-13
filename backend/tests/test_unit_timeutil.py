"""时区与区间语义的单元用例：UTC 存储、当地显示、半开区间。"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.timeutil import (
    fmt_local,
    fmt_local_time,
    local_to_utc,
    overlaps,
    utc_to_local,
)


def test_local_to_utc_uses_event_timezone():
    utc = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "09:00")
    assert utc.tzinfo is not None
    assert utc == datetime(2026, 3, 2, 1, 0, tzinfo=timezone.utc)


def test_each_event_displays_in_its_own_timezone():
    utc = datetime(2026, 3, 2, 1, 0, tzinfo=timezone.utc)
    assert fmt_local("Asia/Shanghai", utc) == "2026-03-02T09:00"
    assert fmt_local("Europe/Berlin", utc) == "2026-03-02T02:00"   # 冬季 +1
    assert fmt_local("America/New_York", utc) == "2026-03-01T20:00"


def test_same_local_clock_differs_across_timezones_in_utc():
    a = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "09:00")
    b = local_to_utc("Europe/Berlin", date(2026, 3, 2), "09:00")
    assert a != b
    assert fmt_local_time("Europe/Berlin", b) == "09:00"


def test_unknown_timezone_is_rejected():
    with pytest.raises(ValueError):
        local_to_utc("Mars/Olympus", date(2026, 3, 2), "09:00")


def test_half_open_interval_adjacent_is_not_overlap():
    a_start, a_end = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "09:00"), local_to_utc("Asia/Shanghai", date(2026, 3, 2), "10:00")
    b_start, b_end = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "10:00"), local_to_utc("Asia/Shanghai", date(2026, 3, 2), "11:00")
    assert overlaps(a_start, a_end, b_start, b_end) is False
    assert overlaps(b_start, b_end, a_start, a_end) is False


def test_half_open_interval_one_minute_overlap_is_overlap():
    a_start, a_end = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "09:00"), local_to_utc("Asia/Shanghai", date(2026, 3, 2), "10:00")
    b_start, b_end = local_to_utc("Asia/Shanghai", date(2026, 3, 2), "09:59"), local_to_utc("Asia/Shanghai", date(2026, 3, 2), "11:00")
    assert overlaps(a_start, a_end, b_start, b_end) is True


def test_naive_datetime_from_sqlite_treated_as_utc():
    naive = datetime(2026, 3, 2, 1, 0)
    assert fmt_local("Asia/Shanghai", naive) == "2026-03-02T09:00"
    assert utc_to_local("Asia/Shanghai", naive).hour == 9
