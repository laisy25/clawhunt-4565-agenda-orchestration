"""冲突与可发布性校验。

判定口径（每一条都对应验收里的说法）：
- 独占场区（area.exclusive=True）内时间重叠 -> 阻断，不可发布；
- 同一嘉宾在两个环节时间重叠 -> 阻断，不可发布；
- 非独占场区允许并行（开放区里的同时段活动是真实存在的），不报冲突；
- 相邻环节首尾相接（前一个结束 == 后一个开始）不算冲突：区间按 [start, end) 判定；
- 环节落在嘉宾可出席时间之外 -> 只给提醒，不影响是否可发布；
- 嘉宾缺必填展示信息 -> 只列提示，不影响是否可发布。

时间一律折算 UTC 比较；date 只是活动当地日期，用于逐日分组与提示。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models
from .timeutil import as_utc, fmt_local_time, overlaps

# 必填展示信息：缺一项就要在发布前提示
REQUIRED_DISPLAY_FIELDS = ("display_name", "job_title", "organization", "photo_version")
FIELD_LABELS = {
    "display_name": "展示姓名",
    "job_title": "职务",
    "organization": "机构",
    "photo_version": "照片版本",
}


@dataclass
class Conflict:
    kind: str
    blocking: bool
    message: str
    session_ids: list[str] = field(default_factory=list)
    guest_id: str | None = None
    area_id: str | None = None
    date: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MissingDisplay:
    guest_id: str
    name: str
    missing: list[str]
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ValidationResult:
    publishable: bool
    conflicts: list[Conflict]
    guest_display_warnings: list[MissingDisplay]
    stats: dict
    checked_at: datetime

    def to_dict(self) -> dict:
        return {
            "publishable": self.publishable,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "guest_display_warnings": [m.to_dict() for m in self.guest_display_warnings],
            "stats": self.stats,
            "checked_at": self.checked_at.isoformat(),
        }


def load_event(session: Session, event_id: str) -> models.Event:
    ev = session.get(models.Event, event_id)
    if ev is None or ev.deleted_at is not None:
        raise LookupError("event_not_found")
    return ev


def draft_sessions(session: Session, event_id: str) -> list[models.Session]:
    rows = session.execute(
        select(models.Session)
        .where(
            models.Session.event_id == event_id,
            models.Session.deleted_at.is_(None),
        )
        .order_by(models.Session.date, models.Session.start_at, models.Session.sort_order)
    ).scalars().all()
    return list(rows)


def areas_of(session: Session, event_id: str) -> dict[str, models.Area]:
    rows = session.execute(
        select(models.Area).where(
            models.Area.event_id == event_id, models.Area.deleted_at.is_(None)
        )
    ).scalars().all()
    return {a.id: a for a in rows}


def guests_of(session: Session, event_id: str) -> dict[str, models.Guest]:
    rows = session.execute(
        select(models.Guest).where(
            models.Guest.event_id == event_id, models.Guest.deleted_at.is_(None)
        )
    ).scalars().all()
    return {g.id: g for g in rows}


def guest_links(session: Session, event_id: str) -> dict[str, list[str]]:
    """session_id -> [guest_id]"""
    rows = session.execute(
        select(models.SessionGuest).where(models.SessionGuest.event_id == event_id)
    ).scalars().all()
    out: dict[str, list[str]] = {}
    for link in rows:
        out.setdefault(link.session_id, []).append(link.guest_id)
    return out


def windows_of(session: Session, event_id: str) -> dict[str, list[models.GuestAvailability]]:
    rows = session.execute(
        select(models.GuestAvailability).where(
            models.GuestAvailability.event_id == event_id
        )
    ).scalars().all()
    out: dict[str, list[models.GuestAvailability]] = {}
    for w in rows:
        out.setdefault(w.guest_id, []).append(w)
    return out


def _label(session_obj: models.Session, areas: dict[str, models.Area]) -> str:
    area = areas.get(session_obj.area_id)
    return f"{session_obj.code} {session_obj.topic}（{area.name if area else '未知场区'}）"


class AgendaValidator:
    """对整份草稿做一次校验：同一份快照里所有环节一起看，不做增量猜测。"""

    def __init__(self, db: Session, event_id: str):
        self.db = db
        self.event = load_event(db, event_id)
        self.tz = self.event.timezone
        self.sessions = draft_sessions(db, event_id)
        self.areas = areas_of(db, event_id)
        self.guests = guests_of(db, event_id)
        self.links = guest_links(db, event_id)
        self.windows = windows_of(db, event_id)

    # ---------- 单条规则 ----------
    def _invalid_intervals(self, out: list[Conflict]) -> None:
        for s in self.sessions:
            if as_utc(s.end_at) <= as_utc(s.start_at):
                out.append(
                    Conflict(
                        kind="invalid_interval",
                        blocking=True,
                        message=f"{_label(s, self.areas)} 的结束时间不晚于开始时间",
                        session_ids=[s.id],
                        area_id=s.area_id,
                        date=s.date.isoformat(),
                    )
                )

    def _exclusive_area_overlaps(self, out: list[Conflict]) -> None:
        by_area: dict[str, list[models.Session]] = {}
        for s in self.sessions:
            area = self.areas.get(s.area_id)
            if area is None or not area.exclusive:
                continue
            by_area.setdefault(s.area_id, []).append(s)
        for area_id, rows in by_area.items():
            rows.sort(key=lambda x: as_utc(x.start_at))
            for i in range(len(rows)):
                for j in range(i + 1, len(rows)):
                    a, b = rows[i], rows[j]
                    if overlaps(a.start_at, a.end_at, b.start_at, b.end_at):
                        area = self.areas[area_id]
                        out.append(
                            Conflict(
                                kind="exclusive_area_overlap",
                                blocking=True,
                                message=(
                                    f"独占场区「{area.name}」时间重叠："
                                    f"{a.code}（{fmt_local_time(self.tz, a.start_at)}-"
                                    f"{fmt_local_time(self.tz, a.end_at)}） 与 "
                                    f"{b.code}（{fmt_local_time(self.tz, b.start_at)}-"
                                    f"{fmt_local_time(self.tz, b.end_at)}）"
                                ),
                                session_ids=[a.id, b.id],
                                area_id=area_id,
                                date=a.date.isoformat(),
                            )
                        )

    def _guest_double_booking(self, out: list[Conflict]) -> None:
        by_guest: dict[str, list[models.Session]] = {}
        for s in self.sessions:
            for gid in self.links.get(s.id, []):
                by_guest.setdefault(gid, []).append(s)
        for gid, rows in by_guest.items():
            guest = self.guests.get(gid)
            name = guest.display_name if guest else gid
            rows.sort(key=lambda x: as_utc(x.start_at))
            for i in range(len(rows)):
                for j in range(i + 1, len(rows)):
                    a, b = rows[i], rows[j]
                    if overlaps(a.start_at, a.end_at, b.start_at, b.end_at):
                        out.append(
                            Conflict(
                                kind="guest_double_booking",
                                blocking=True,
                                message=(
                                    f"嘉宾「{name}」时间重叠：{_label(a, self.areas)} 与 "
                                    f"{_label(b, self.areas)}"
                                ),
                                session_ids=[a.id, b.id],
                                guest_id=gid,
                                date=a.date.isoformat(),
                            )
                        )

    def _guest_unavailable(self, out: list[Conflict]) -> None:
        for s in self.sessions:
            for gid in self.links.get(s.id, []):
                guest = self.guests.get(gid)
                if guest is None:
                    continue
                todays = [w for w in self.windows.get(gid, []) if w.date == s.date]
                if not todays:
                    # 没登记当天可出席时间 -> 无从判断，不臆造提醒
                    continue
                s_start, s_end = as_utc(s.start_at), as_utc(s.end_at)
                covered = any(
                    as_utc(w.start_at) <= s_start and s_end <= as_utc(w.end_at)
                    for w in todays
                )
                if covered:
                    continue
                spans = "、".join(
                    f"{fmt_local_time(self.tz, w.start_at)}-{fmt_local_time(self.tz, w.end_at)}"
                    f"（{w.label or w.kind}）"
                    for w in todays
                )
                out.append(
                    Conflict(
                        kind="guest_unavailable",
                        blocking=False,
                        message=(
                            f"嘉宾「{guest.display_name}」{s.date.isoformat()} 登记的可出席时间是 "
                            f"{spans}，{s.code} 排在 "
                            f"{fmt_local_time(self.tz, s.start_at)}-"
                            f"{fmt_local_time(self.tz, s.end_at)}，需要确认"
                        ),
                        session_ids=[s.id],
                        guest_id=gid,
                        date=s.date.isoformat(),
                    )
                )

    def _off_calendar(self, out: list[Conflict]) -> None:
        days = {str(d) for d in (self.event.day_dates or [])}
        if not days:
            return
        for s in self.sessions:
            if s.date.isoformat() not in days:
                out.append(
                    Conflict(
                        kind="off_calendar",
                        blocking=False,
                        message=(
                            f"{s.code} 的日期 {s.date.isoformat()} 不在活动举办日期里"
                            f"（{', '.join(sorted(days))}）"
                        ),
                        session_ids=[s.id],
                        date=s.date.isoformat(),
                    )
                )

    def _missing_display(self) -> list[MissingDisplay]:
        linked_ids: dict[str, set[str]] = {}
        for s in self.sessions:
            for gid in self.links.get(s.id, []):
                linked_ids.setdefault(gid, set()).add(s.code)
        out: list[MissingDisplay] = []
        for gid in sorted(linked_ids):
            guest = self.guests.get(gid)
            if guest is None:
                continue
            if not guest.is_public:
                continue  # 不对外公开的嘉宾不做展示信息要求
            missing = [
                FIELD_LABELS[f] for f in REQUIRED_DISPLAY_FIELDS if not getattr(guest, f)
            ]
            if missing:
                out.append(
                    MissingDisplay(
                        guest_id=gid,
                        name=guest.display_name or guest.id,
                        missing=missing,
                        message=(
                            f"嘉宾「{guest.display_name or guest.id}」缺展示信息："
                            f"{'、'.join(missing)}"
                        ),
                    )
                )
        return out

    # ---------- 汇总 ----------
    def run(self) -> ValidationResult:
        conflicts: list[Conflict] = []
        self._invalid_intervals(conflicts)
        self._exclusive_area_overlaps(conflicts)
        self._guest_double_booking(conflicts)
        self._guest_unavailable(conflicts)
        self._off_calendar(conflicts)
        missing = self._missing_display()
        blocking = [c for c in conflicts if c.blocking]
        return ValidationResult(
            publishable=not blocking,
            conflicts=conflicts,
            guest_display_warnings=missing,
            stats={
                "sessions": len(self.sessions),
                "areas": len(self.areas),
                "guests": len(self.guests),
                "blocking": len(blocking),
                "advisory": len(conflicts) - len(blocking),
                "missing_display": len(missing),
                "days": len({s.date.isoformat() for s in self.sessions}),
            },
            checked_at=datetime.now(tz=__import__("datetime").timezone.utc),
        )


def validate(session: Session, event_id: str) -> ValidationResult:
    return AgendaValidator(session, event_id).run()


def project_session(
    s: models.Session, tz: str, areas: dict[str, models.Area], db: Session
) -> dict:
    """环节的对外表示：同时给 UTC 与活动当地时间的显示值。"""
    from .timeutil import fmt_local, fmt_local_time

    area = areas.get(s.area_id)
    guest_ids = [
        link.guest_id
        for link in db.execute(
            select(models.SessionGuest).where(models.SessionGuest.session_id == s.id)
        ).scalars().all()
    ]
    return {
        "id": s.id,
        "code": s.code,
        "date": s.date.isoformat(),
        "area_id": s.area_id,
        "area_name": area.name if area else None,
        "area_exclusive": bool(area.exclusive) if area else None,
        "topic": s.topic,
        "host_text": s.host_text,
        "owner": s.owner,
        "planning_url": s.planning_url,
        "equipment": s.equipment,
        "prep_notes": s.prep_notes,
        "cooperation_ref": s.cooperation_ref,
        "status": s.status,
        "start_at": as_utc(s.start_at).isoformat(),
        "end_at": as_utc(s.end_at).isoformat(),
        "start_local": fmt_local(tz, s.start_at),
        "end_local": fmt_local(tz, s.end_at),
        "time_range_local": f"{fmt_local_time(tz, s.start_at)}-{fmt_local_time(tz, s.end_at)}",
        "guest_ids": guest_ids,
    }
