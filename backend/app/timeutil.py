"""时区处理：库里只存 UTC，界面按活动所在时区显示。

约定：
- session.date 是「活动当地的实际日期」，逐日页和跨周择日都按它分组；
- session.start_at/end_at 存 UTC；
- 前端/接口收发的本地时间字符串（2026-03-02T13:30）按活动时区解释。
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"未知时区: {name}") from exc


def _as_utc(dt: datetime) -> datetime:
    """SQLite 读回来的是 naive，按 UTC 解释；PG 是 aware。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def local_to_utc(tz_name: str, day: date, clock: str | time) -> datetime:
    """当地日期 + 当地时刻 -> UTC。clock 支持 '13:30' / '13:30:00' / time。"""
    if isinstance(clock, str):
        raw = clock.strip()
        parts = [int(p) for p in raw.split(":")]
        if len(parts) == 2:
            parts.append(0)
        clock = time(parts[0], parts[1], parts[2])
    local = datetime.combine(day, clock).replace(tzinfo=zone(tz_name))
    return local.astimezone(timezone.utc)


def utc_to_local(tz_name: str, dt: datetime) -> datetime:
    return _as_utc(dt).astimezone(zone(tz_name))


def local_date(tz_name: str, dt: datetime) -> date:
    return utc_to_local(tz_name, dt).date()


def fmt_local(tz_name: str, dt: datetime) -> str:
    return utc_to_local(tz_name, dt).strftime("%Y-%m-%dT%H:%M")


def fmt_local_time(tz_name: str, dt: datetime) -> str:
    return utc_to_local(tz_name, dt).strftime("%H:%M")


def as_utc(dt: datetime) -> datetime:
    return _as_utc(dt)


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """半开区间 [start, end)。首尾相接（前一个结束 == 后一个开始）不算重叠。"""
    return _as_utc(a_start) < _as_utc(b_end) and _as_utc(b_start) < _as_utc(a_end)
