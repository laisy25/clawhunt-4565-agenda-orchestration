"""业务服务：议程编排、嘉宾、校验、发布快照、飞书同步。

接口层只做参数装配与错误映射，规则都在这里，方便用例直接调。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .config import SETTINGS
from .conflicts import (
    AgendaValidator,
    areas_of,
    draft_sessions,
    project_session,
    validate,
)
from .feishu import FeishuRecordError, parse_day
from .timeutil import as_utc, fmt_local_time, local_to_utc


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------- 活动与场区
def create_event(db: Session, data: dict) -> models.Event:
    exists = db.execute(
        select(models.Event).where(models.Event.code == data["code"])
    ).scalars().first()
    if exists:
        raise ServiceError("event_code_taken", "活动编号已存在", 409)
    days = sorted({d.isoformat() if hasattr(d, "isoformat") else str(d) for d in data["day_dates"]})
    ev = models.Event(
        id=models.new_id(),
        code=data["code"],
        name=data["name"],
        timezone=data.get("timezone") or "Asia/Shanghai",
        day_dates=days,
        note=data.get("note") or "",
        feishu_table_id=data.get("feishu_table_id"),
        created_by=data.get("created_by") or "节目统筹",
    )
    db.add(ev)
    db.flush()
    return ev


def create_area(db: Session, event: models.Event, data: dict) -> models.Area:
    dup = db.execute(
        select(models.Area).where(
            models.Area.event_id == event.id,
            models.Area.name == data["name"],
            models.Area.deleted_at.is_(None),
        )
    ).scalars().first()
    if dup:
        raise ServiceError("area_name_taken", "该活动下已有同名场区", 409)
    area = models.Area(
        id=models.new_id(),
        event_id=event.id,
        name=data["name"],
        exclusive=bool(data.get("exclusive")),
        sort_order=int(data.get("sort_order") or 0),
        location=data.get("location") or "",
    )
    db.add(area)
    db.flush()
    return area


# ---------------------------------------------------------------- 环节
def _link_guests(db: Session, event: models.Event, session_obj: models.Session, guest_ids: list[str]) -> None:
    for old in db.execute(
        select(models.SessionGuest).where(models.SessionGuest.session_id == session_obj.id)
    ).scalars().all():
        db.delete(old)
    db.flush()
    for gid in dict.fromkeys(guest_ids):
        guest = db.get(models.Guest, gid)
        if guest is None or guest.event_id != event.id or guest.deleted_at is not None:
            raise ServiceError("guest_not_found", f"嘉宾不存在: {gid}", 404)
        db.add(
            models.SessionGuest(
                id=models.new_id(),
                event_id=event.id,
                session_id=session_obj.id,
                guest_id=gid,
                role="speaker",
            )
        )
    db.flush()


def _check_interval(db: Session, event: models.Event, day, start: str, end: str):
    start_at = local_to_utc(event.timezone, day, start)
    end_at = local_to_utc(event.timezone, day, end)
    if end_at <= start_at:
        raise ServiceError("invalid_interval", "结束时间必须晚于开始时间")
    return start_at, end_at


def _content_key(db: Session, s: models.Session) -> tuple:
    """环节「内容」的指纹：决定要不要把已发布的环节重新打回草稿态。"""
    guest_ids = sorted(
        link.guest_id
        for link in db.execute(
            select(models.SessionGuest).where(models.SessionGuest.session_id == s.id)
        ).scalars().all()
    )
    return (
        s.date,
        as_utc(s.start_at),
        as_utc(s.end_at),
        s.area_id,
        s.topic,
        s.host_text,
        s.owner,
        s.planning_url,
        s.equipment,
        s.prep_notes,
        s.cooperation_ref,
        s.sort_order,
        tuple(guest_ids),
    )


def _reopen_draft(s: models.Session, before: tuple, after: tuple) -> None:
    """发布后又被改动的环节回到草稿态。

    publish() 会把当时的环节标成 published；此后任何一次真实改动（编辑、移动、
    对调、飞书同步）都应该让它不再自称「已发布」，否则页面上的「已发布」标记会
    指着一份和发布快照不一样的草稿。
    """
    if before != after and s.status != "draft":
        s.status = "draft"


def create_session(db: Session, event: models.Event, data: dict) -> models.Session:
    dup = db.execute(
        select(models.Session).where(
            models.Session.event_id == event.id,
            models.Session.code == data["code"],
            models.Session.deleted_at.is_(None),
        )
    ).scalars().first()
    if dup:
        raise ServiceError("session_code_taken", "环节编号在活动内必须唯一", 409)
    area = db.get(models.Area, data["area_id"])
    if area is None or area.event_id != event.id or area.deleted_at is not None:
        raise ServiceError("area_not_found", "场区不存在", 404)
    start_at, end_at = _check_interval(db, event, data["date"], data["start"], data["end"])
    s = models.Session(
        id=models.new_id(),
        event_id=event.id,
        code=data["code"],
        date=data["date"],
        start_at=start_at,
        end_at=end_at,
        area_id=area.id,
        topic=data["topic"],
        host_text=data.get("host_text") or "",
        owner=data.get("owner") or "",
        planning_url=data.get("planning_url"),
        equipment=data.get("equipment"),
        prep_notes=data.get("prep_notes"),
        cooperation_ref=data.get("cooperation_ref"),
        sort_order=int(data.get("sort_order") or 0),
        created_by=data.get("created_by") or "节目统筹",
    )
    db.add(s)
    db.flush()
    _link_guests(db, event, s, list(data.get("guest_ids") or []))
    return s


def get_session(
    db: Session, event: models.Event, session_id: str, for_update: bool = False
) -> models.Session:
    """取环节。for_update=True 时对 PG 发 SELECT … FOR UPDATE，
    两个编辑者同时改同一条环节会被行锁串行化（SQLite 下该子句被忽略，测试照跑）。"""
    stmt = select(models.Session).where(models.Session.id == session_id)
    if for_update:
        stmt = stmt.with_for_update()
    s = db.execute(stmt).scalars().first()
    if s is None or s.event_id != event.id or s.deleted_at is not None:
        raise ServiceError("session_not_found", "环节不存在", 404)
    return s


def move_session(db: Session, event: models.Event, session_id: str, data: dict) -> models.Session:
    """跨日移动或换场区：沿用原环节编号，不新建记录。"""
    s = get_session(db, event, session_id, for_update=True)
    before = _content_key(db, s)
    day = data.get("date") or s.date
    area_id = data.get("area_id") or s.area_id
    area = db.get(models.Area, area_id)
    if area is None or area.event_id != event.id or area.deleted_at is not None:
        raise ServiceError("area_not_found", "场区不存在", 404)
    start_clock = data.get("start") or fmt_local_time(event.timezone, s.start_at)
    end_clock = data.get("end") or fmt_local_time(event.timezone, s.end_at)
    start_at, end_at = _check_interval(db, event, day, start_clock, end_clock)
    s.date = day
    s.area_id = area.id
    s.start_at = start_at
    s.end_at = end_at
    db.flush()
    _reopen_draft(s, before, _content_key(db, s))
    return s


def update_session(db: Session, event: models.Event, session_id: str, data: dict) -> models.Session:
    """总议程与逐日页都走这一条：改的是同一条环节记录。"""
    s = get_session(db, event, session_id, for_update=True)
    before = _content_key(db, s)
    day = data.get("date") or s.date
    area_id = data.get("area_id") or s.area_id
    start_clock = data.get("start") or fmt_local_time(event.timezone, s.start_at)
    end_clock = data.get("end") or fmt_local_time(event.timezone, s.end_at)
    if data.get("date") or data.get("start") or data.get("end"):
        start_at, end_at = _check_interval(db, event, day, start_clock, end_clock)
        s.start_at, s.end_at = start_at, end_at
    if data.get("area_id"):
        area = db.get(models.Area, area_id)
        if area is None or area.event_id != event.id or area.deleted_at is not None:
            raise ServiceError("area_not_found", "场区不存在", 404)
        s.area_id = area.id
    s.date = day
    for field in (
        "topic",
        "host_text",
        "owner",
        "planning_url",
        "equipment",
        "prep_notes",
        "cooperation_ref",
        "sort_order",
    ):
        if field in data and data[field] is not None:
            setattr(s, field, data[field])
    if data.get("guest_ids") is not None:
        _link_guests(db, event, s, list(data["guest_ids"]))
    db.flush()
    _reopen_draft(s, before, _content_key(db, s))
    return s


def swap_sessions(db: Session, event: models.Event, a_id: str, b_id: str) -> tuple[models.Session, models.Session]:
    """对调两个环节：时间与场区互换，编号/主题跟着自己的编号走。

    两行按 id 排序加锁，避免两个方向的对调互相等待。"""
    if a_id == b_id:
        raise ServiceError("swap_same_session", "不能与自己对调")
    first, second = sorted((a_id, b_id))
    a = get_session(db, event, first, for_update=True)
    b = get_session(db, event, second, for_update=True)
    if a.id != a_id:
        a, b = b, a
    a_before, b_before = _content_key(db, a), _content_key(db, b)
    a_date, a_start, a_end, a_area = a.date, a.start_at, a.end_at, a.area_id
    b_date, b_start, b_end, b_area = b.date, b.start_at, b.end_at, b.area_id
    a.date, a.start_at, a.end_at, a.area_id = b_date, b_start, b_end, b_area
    b.date, b.start_at, b.end_at = a_date, a_start, a_end
    b.area_id = a_area
    db.flush()
    _reopen_draft(a, a_before, _content_key(db, a))
    _reopen_draft(b, b_before, _content_key(db, b))
    return a, b


def delete_session(db: Session, event: models.Event, session_id: str) -> None:
    s = get_session(db, event, session_id)
    s.deleted_at = datetime.now(timezone.utc)


# ---------------------------------------------------------------- 嘉宾
def create_guest(db: Session, event: models.Event, data: dict) -> models.Guest:
    g = models.Guest(
        id=models.new_id(),
        event_id=event.id,
        display_name=data.get("display_name") or "",
        job_title=data.get("job_title") or "",
        organization=data.get("organization") or "",
        photo_version=data.get("photo_version") or "",
        is_public=bool(data.get("is_public", True)),
        invite_status=data.get("invite_status") or "invited",
        tags=list(data.get("tags") or []),
        bio=data.get("bio") or "",
    )
    db.add(g)
    db.flush()
    return g


def update_guest(db: Session, event: models.Event, guest_id: str, data: dict) -> models.Guest:
    g = db.get(models.Guest, guest_id)
    if g is None or g.event_id != event.id or g.deleted_at is not None:
        raise ServiceError("guest_not_found", "嘉宾不存在", 404)
    for field, value in data.items():
        if value is not None and hasattr(g, field):
            setattr(g, field, value)
    db.flush()
    return g


def add_availability(db: Session, event: models.Event, data: dict) -> models.GuestAvailability:
    g = db.get(models.Guest, data["guest_id"])
    if g is None or g.event_id != event.id or g.deleted_at is not None:
        raise ServiceError("guest_not_found", "嘉宾不存在", 404)
    start_at = local_to_utc(event.timezone, data["date"], data["start"])
    end_at = local_to_utc(event.timezone, data["date"], data["end"])
    if end_at <= start_at:
        raise ServiceError("invalid_interval", "可出席时间的结束必须晚于开始")
    w = models.GuestAvailability(
        id=models.new_id(),
        event_id=event.id,
        guest_id=g.id,
        date=data["date"],
        start_at=start_at,
        end_at=end_at,
        kind=data.get("kind") or "exact",
        label=data.get("label") or "",
    )
    db.add(w)
    db.flush()
    return w


# ---------------------------------------------------------------- 视图
def draft_payload(db: Session, event: models.Event) -> dict:
    """「读取当前草稿」：EVT-04 发布时直接吃这份。"""
    areas = areas_of(db, event.id)
    sessions = draft_sessions(db, event.id)
    pub = db.execute(
        select(models.AgendaPublication)
        .where(models.AgendaPublication.event_id == event.id)
        .order_by(models.AgendaPublication.version_no.desc())
    ).scalars().first()
    days = []
    for day in event.day_dates or []:
        rows = [s for s in sessions if s.date.isoformat() == day]
        days.append(
            {
                "date": day,
                "session_count": len(rows),
                "session_codes": [s.code for s in rows],
            }
        )
    return {
        "event": {
            "id": event.id,
            "code": event.code,
            "name": event.name,
            "timezone": event.timezone,
            "day_dates": list(event.day_dates or []),
            "status": event.status,
            "feishu_table_id": event.feishu_table_id,
        },
        "areas": [
            {
                "id": a.id,
                "name": a.name,
                "exclusive": bool(a.exclusive),
                "sort_order": a.sort_order,
                "location": a.location,
            }
            for a in sorted(areas.values(), key=lambda x: (x.sort_order, x.name))
        ],
        "sessions": [project_session(s, event.timezone, areas, db) for s in sessions],
        "days": days,
        "draft_version": (pub.version_no + 1) if pub else 1,
        "last_published_version": pub.version_no if pub else None,
    }


def day_view(db: Session, event: models.Event, day: str) -> dict:
    areas = areas_of(db, event.id)
    rows = [s for s in draft_sessions(db, event.id) if s.date.isoformat() == day]
    return {
        "date": day,
        "timezone": event.timezone,
        "sessions": [project_session(s, event.timezone, areas, db) for s in rows],
    }


def timeline(db: Session, event: models.Event, day: str) -> dict:
    """按场区并排的时间轴：同一时段不同场区可以并行。"""
    areas = areas_of(db, event.id)
    rows = [s for s in draft_sessions(db, event.id) if s.date.isoformat() == day]
    columns = []
    for area in sorted(areas.values(), key=lambda x: (x.sort_order, x.name)):
        mine = [s for s in rows if s.area_id == area.id]
        columns.append(
            {
                "area": {"id": area.id, "name": area.name, "exclusive": bool(area.exclusive)},
                "sessions": [project_session(s, event.timezone, areas, db) for s in mine],
                "overlaps": _count_overlaps(mine),
            }
        )
    return {"date": day, "timezone": event.timezone, "columns": columns}


def _count_overlaps(rows: list[models.Session]) -> int:
    n = 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            if a.start_at < b.end_at and b.start_at < a.end_at:
                n += 1
    return n


def guest_list(db: Session, event: models.Event, tag: str | None = None, status: str | None = None) -> list[dict]:
    rows = db.execute(
        select(models.Guest).where(
            models.Guest.event_id == event.id, models.Guest.deleted_at.is_(None)
        )
    ).scalars().all()
    if tag:
        rows = [g for g in rows if tag in (g.tags or [])]
    if status:
        rows = [g for g in rows if g.invite_status == status]
    return [guest_payload(db, event, g) for g in rows]


def guest_payload(db: Session, event: models.Event, g: models.Guest) -> dict:
    windows = db.execute(
        select(models.GuestAvailability)
        .where(models.GuestAvailability.guest_id == g.id)
        .order_by(models.GuestAvailability.date, models.GuestAvailability.start_at)
    ).scalars().all()
    return {
        "id": g.id,
        "display_name": g.display_name,
        "job_title": g.job_title,
        "organization": g.organization,
        "photo_version": g.photo_version,
        "is_public": bool(g.is_public),
        "invite_status": g.invite_status,
        "tags": list(g.tags or []),
        "bio": g.bio,
        "availability": [
            {
                "id": w.id,
                "date": w.date.isoformat(),
                "start_local": fmt_local_time(event.timezone, w.start_at),
                "end_local": fmt_local_time(event.timezone, w.end_at),
                "kind": w.kind,
                "label": w.label,
            }
            for w in windows
        ],
    }


# ---------------------------------------------------------------- 校验与发布
def validate_event(db: Session, event: models.Event) -> dict:
    return validate(db, event.id).to_dict()


def publish(db: Session, event: models.Event, published_by: str, summary: str) -> dict:
    result = validate(db, event.id)
    if not result.publishable:
        raise ServiceError(
            "not_publishable",
            "存在阻断冲突，不能发布",
            409,
        )
    payload = draft_payload(db, event)
    last = db.execute(
        select(func.max(models.AgendaPublication.version_no)).where(
            models.AgendaPublication.event_id == event.id
        )
    ).scalar()
    version = int(last or 0) + 1
    pub = models.AgendaPublication(
        id=models.new_id(),
        event_id=event.id,
        version_no=version,
        payload=payload,
        published_by=published_by,
        summary=summary,
    )
    db.add(pub)
    event.status = "published"
    for s in draft_sessions(db, event.id):
        s.status = "published"
    db.flush()
    return {
        "version_no": version,
        "published_at": pub.published_at.isoformat(),
        "sessions": len(payload["sessions"]),
        "publishable": result.publishable,
    }


def publication_of(db: Session, event: models.Event, version: int | None = None) -> dict:
    stmt = select(models.AgendaPublication).where(
        models.AgendaPublication.event_id == event.id
    )
    if version is not None:
        stmt = stmt.where(models.AgendaPublication.version_no == version)
    pub = db.execute(stmt.order_by(models.AgendaPublication.version_no.desc())).scalars().first()
    if pub is None:
        raise ServiceError("publication_not_found", "还没有发布版本", 404)
    return {
        "version_no": pub.version_no,
        "published_at": pub.published_at.isoformat(),
        "published_by": pub.published_by,
        "payload": pub.payload,
    }


# ---------------------------------------------------------------- 飞书同步
def _clock(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if "T" in text:
        text = text.split("T", 1)[1]
    parts = text.split(":")
    if len(parts) < 2:
        return None
    return f"{int(parts[0]):02d}:{int(parts[1]):02d}"


def _apply_row(db: Session, event: models.Event, s: models.Session, row, areas_by_name: dict) -> list[str]:
    """把来源表的一行落到草稿：先把新值全部算完并校验，最后才一起赋值。

    这一点很关键：单条失败要「保留原草稿」。如果边算边改，像「场区合法、时间不合法」
    这种记录会先改掉场区再抛错，失败记录就会在草稿上留下半截改动。
    """
    changed: list[str] = []
    old_date = s.date
    new_date = s.date
    if row.date:
        try:
            parsed = parse_day(row.date)
        except (TypeError, ValueError) as exc:
            # 来源表里的日期是人工填的，可能出现 2026/3/4 这类写法：
            # 这是「这一条记录失败」，不能让整批同步 500、把其余记录一起回滚。
            raise ServiceError(
                "sync_invalid_date", f"来源表里日期「{row.date}」格式不合法，需为 YYYY-MM-DD"
            ) from exc
        if parsed is not None:
            new_date = parsed
    new_area_id = s.area_id
    if row.area_name:
        area = areas_by_name.get(row.area_name)
        if area is None:
            raise ServiceError("sync_area_unknown", f"来源表里的场区「{row.area_name}」在本活动不存在")
        new_area_id = area.id
    start_clock = _clock(row.start)
    if start_clock is None:
        if row.start:
            raise ServiceError(
                "sync_invalid_time", f"来源表里开始时间「{row.start}」格式不合法，需为 HH:MM"
            )
        start_clock = fmt_local_time(event.timezone, s.start_at)
    end_clock = _clock(row.end)
    if end_clock is None:
        if row.end:
            raise ServiceError(
                "sync_invalid_time", f"来源表里结束时间「{row.end}」格式不合法，需为 HH:MM"
            )
        end_clock = fmt_local_time(event.timezone, s.end_at)
    try:
        start_at = local_to_utc(event.timezone, new_date, start_clock)
        end_at = local_to_utc(event.timezone, new_date, end_clock)
    except (TypeError, ValueError) as exc:
        raise ServiceError(
            "sync_invalid_time",
            f"来源表里时间「{row.start or ''}-{row.end or ''}」不在合法范围内",
        ) from exc
    if end_at <= start_at:
        raise ServiceError("sync_invalid_interval", "来源表里结束时间早于开始时间")

    # ---- 到这里为止没有动过任何字段；下面全部是赋值 ----
    before = _content_key(db, s)
    if new_area_id != s.area_id:
        s.area_id = new_area_id
        changed.append("area_id")
    if new_date != old_date:
        s.date = new_date
        changed.append("date")
    # SQLite 读回来是 naive、PG 是 aware：比较前统一折算 UTC，保证重复同步幂等
    if as_utc(start_at) != as_utc(s.start_at):
        s.start_at = start_at
        changed.append("start_at")
    if as_utc(end_at) != as_utc(s.end_at):
        s.end_at = end_at
        changed.append("end_at")
    for attr, value in (
        ("topic", row.topic),
        ("host_text", row.host),
        ("equipment", row.equipment),
        ("prep_notes", row.prep_notes),
        ("planning_url", row.planning_url),
    ):
        if value is not None and getattr(s, attr) != value:
            setattr(s, attr, value)
            changed.append(attr)
    db.flush()
    if changed:
        _reopen_draft(s, before, _content_key(db, s))
    return changed


def sync_feishu(
    db: Session,
    event: models.Event,
    adapter,
    source_table: str | None = None,
    only_record_ids: list[str] | None = None,
    existing_run: models.SyncRun | None = None,
) -> dict:
    """只写草稿：已发布快照不碰；单条失败不影响其余记录。"""
    # 来源表优先级：本次请求指定 > 活动上配置的唯一来源表 > 环境变量里的缺省来源表
    table = source_table or event.feishu_table_id or SETTINGS.feishu_source_table
    if not table:
        raise ServiceError("sync_table_required", "未指定飞书唯一来源表")
    areas_by_name = {a.name: a for a in areas_of(db, event.id).values()}

    run = existing_run or models.SyncRun(
        id=models.new_id(), event_id=event.id, source_table=table, status="running"
    )
    if existing_run is None:
        db.add(run)
        db.flush()

    try:
        fetched = adapter.fetch(table)
    except Exception as exc:  # noqa: BLE001 - 适配器整体不可用：草稿与发布版都不动
        run.status = "failed"
        run.total = 0
        run.synced = 0
        run.failed = 0
        run.detail = {"error": f"来源表读取失败：{exc}", "changed": []}
        db.flush()
        payload = sync_run_payload(db, run)
        payload["failed_record_ids"] = []
        return payload
    rows = [r for r in fetched.rows if only_record_ids is None or r.record_id in only_record_ids]
    errors = [e for e in fetched.errors if only_record_ids is None or e.record_id in only_record_ids]
    sessions_by_code = {s.code: s for s in draft_sessions(db, event.id)}
    changed: list[dict] = []
    failures: list[models.SyncFailure] = []

    for row in rows:
        s = sessions_by_code.get(row.session_code)
        if s is None:
            failures.append(
                _record_failure(
                    db,
                    run,
                    event,
                    record_id=row.record_id,
                    session_code=row.session_code,
                    reason=f"环节编号「{row.session_code}」不在草稿里，需先在系统建环节",
                    retryable=False,
                    dedupe=existing_run is not None,
                )
            )
            continue
        try:
            fields = _apply_row(db, event, s, row, areas_by_name)
        except ServiceError as exc:
            failures.append(
                _record_failure(
                    db,
                    run,
                    event,
                    record_id=row.record_id,
                    session_code=row.session_code,
                    reason=exc.message,
                    retryable=False,
                    dedupe=existing_run is not None,
                )
            )
            continue
        changed.append({"record_id": row.record_id, "session_code": s.code, "fields": fields})

    for err in errors:
        failures.append(
            _record_failure(
                db,
                run,
                event,
                record_id=err.record_id,
                session_code=err.session_code,
                reason=err.reason,
                retryable=bool(getattr(err, "retryable", True)),
                dedupe=existing_run is not None,
            )
        )

    db.flush()

    if existing_run is None:
        run.total = len(rows) + len(errors)
        run.synced = len(changed)
    else:
        run.synced = (run.synced or 0) + len(changed)
    # 分开计数：真改动的、读了但没变的，避免「其余记录正常同步」口径不清
    updated = sum(1 for c in changed if c["fields"])
    unchanged = len(changed) - updated
    prev = (run.detail or {}) if existing_run is not None else {}
    run.failed = len(failures)
    run.status = "partial" if run.failed else "succeeded"
    run.detail = {
        "changed": changed,
        "synced_updated": int(prev.get("synced_updated", 0)) + updated,
        "synced_unchanged": int(prev.get("synced_unchanged", 0)) + unchanged,
    }
    db.flush()
    payload = sync_run_payload(db, run)
    payload["failed_record_ids"] = [f.record_id for f in failures]
    return payload


def _record_failure(
    db: Session,
    run: models.SyncRun,
    event: models.Event,
    *,
    record_id: str,
    session_code: str,
    reason: str,
    retryable: bool,
    dedupe: bool,
) -> models.SyncFailure:
    """重试时更新同一条失败记录，不产生重复行。"""
    if dedupe:
        existing = db.execute(
            select(models.SyncFailure).where(
                models.SyncFailure.run_id == run.id,
                models.SyncFailure.record_id == record_id,
            )
        ).scalars().first()
        if existing is not None:
            existing.session_code = session_code
            existing.reason = reason
            existing.retryable = retryable
            existing.resolved = False
            existing.attempts = (existing.attempts or 1) + 1
            db.flush()
            return existing
    row = models.SyncFailure(
        id=models.new_id(),
        run_id=run.id,
        event_id=event.id,
        record_id=record_id,
        session_code=session_code,
        reason=reason,
        retryable=retryable,
    )
    db.add(row)
    db.flush()
    return row


def retry_sync(db: Session, event: models.Event, run_id: str, adapter_factory, source_table: str | None = None) -> dict:
    run = db.get(models.SyncRun, run_id)
    if run is None or run.event_id != event.id:
        raise ServiceError("sync_run_not_found", "同步记录不存在", 404)
    pending = db.execute(
        select(models.SyncFailure).where(
            models.SyncFailure.run_id == run.id,
            models.SyncFailure.resolved.is_(False),
        )
    ).scalars().all()
    retryable = [f for f in pending if f.retryable]
    if not retryable:
        return sync_run_payload(db, run) | {"retried": 0, "note": "没有可重试的记录"}
    record_ids = [f.record_id for f in retryable]
    adapter = adapter_factory(already_failed=record_ids)
    result = sync_feishu(
        db,
        event,
        adapter,
        source_table=source_table or run.source_table,
        only_record_ids=record_ids,
        existing_run=run,
    )
    # 本次仍失败的记录保持未解决，其余置为已解决
    failed_now = set(result.get("failed_record_ids") or [])
    for f in retryable:
        if f.record_id in failed_now:
            # 又失败一次：attempts 已由 _record_failure 累加，这里不再加，避免重复计数
            f.resolved = False
        else:
            f.attempts = (f.attempts or 1) + 1
            f.resolved = True
    db.flush()
    unresolved = db.execute(
        select(func.count()).select_from(models.SyncFailure).where(
            models.SyncFailure.run_id == run.id,
            models.SyncFailure.resolved.is_(False),
        )
    ).scalar()
    run.failed = int(unresolved or 0)
    run.status = "succeeded" if not unresolved else "partial"
    run.detail = dict(run.detail or {})
    run.detail["retried"] = len(record_ids)
    db.flush()
    payload = sync_run_payload(db, run)
    payload["retried"] = len(record_ids)
    return payload


def sync_run_payload(db: Session, run: models.SyncRun) -> dict:
    failures = db.execute(
        select(models.SyncFailure)
        .where(models.SyncFailure.run_id == run.id)
        .order_by(models.SyncFailure.created_at)
    ).scalars().all()
    return {
        "run_id": run.id,
        "status": run.status,
        "source_table": run.source_table,
        "total": run.total,
        "synced": run.synced,
        "synced_updated": (run.detail or {}).get("synced_updated", 0),
        "synced_unchanged": (run.detail or {}).get("synced_unchanged", 0),
        "failed": sum(1 for f in failures if not f.resolved),
        "error": (run.detail or {}).get("error"),
        "changed": (run.detail or {}).get("changed", []),
        "failures": [
            {
                "record_id": f.record_id,
                "session_code": f.session_code,
                "reason": f.reason,
                "retryable": bool(f.retryable),
                "resolved": bool(f.resolved),
                "attempts": f.attempts,
            }
            for f in failures
        ],
    }
