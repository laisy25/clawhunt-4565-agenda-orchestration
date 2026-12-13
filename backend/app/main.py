"""EVT-03 逐日议程编排：FastAPI 应用入口。

路径前缀 /api/v1，桌面端页面在 /ui（构建产物存在时）。
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import models, schemas, services
from .config import SETTINGS
from .conflicts import load_event
from .db import Base, make_engine, make_session_factory
from .evt09 import Principal, current_actor
from .feishu import build_adapter

ENGINE = make_engine()
SessionFactory = make_session_factory(ENGINE)


def get_db():
    db = SessionFactory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("AGENDA_AUTO_CREATE", "1") not in ("0", "false"):
        Base.metadata.create_all(ENGINE)
    yield


app = FastAPI(title="线下活动管理系统 · 逐日议程编排", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(services.ServiceError)
async def service_error_handler(request: Request, exc: services.ServiceError):
    return JSONResponse(
        status_code=exc.status, content={"error": exc.code, "message": exc.message}
    )


@app.get("/api/v1/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"status": "ok", "timezone_default": SETTINGS.default_tz}


# ------------------------------------------------------------------ 活动 / 场区
@app.post("/api/v1/events", status_code=201)
def create_event(body: schemas.EventIn, db: Session = Depends(get_db), actor: Principal = Depends(current_actor)):
    data = body.model_dump()
    data["created_by"] = actor.actor
    ev = services.create_event(db, data)
    return {"id": ev.id, "code": ev.code, "name": ev.name, "timezone": ev.timezone, "day_dates": ev.day_dates}


@app.get("/api/v1/events")
def list_events(db: Session = Depends(get_db)):
    rows = db.execute(
        select(models.Event).where(models.Event.deleted_at.is_(None)).order_by(models.Event.created_at)
    ).scalars().all()
    return [
        {
            "id": e.id,
            "code": e.code,
            "name": e.name,
            "timezone": e.timezone,
            "day_dates": list(e.day_dates or []),
            "status": e.status,
        }
        for e in rows
    ]


def _event(db: Session, event_id: str) -> models.Event:
    try:
        return load_event(db, event_id)
    except LookupError as exc:
        raise services.ServiceError("event_not_found", "活动不存在", 404) from exc


@app.get("/api/v1/events/{event_id}")
def get_event(event_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return {
        "id": ev.id,
        "code": ev.code,
        "name": ev.name,
        "timezone": ev.timezone,
        "day_dates": list(ev.day_dates or []),
        "status": ev.status,
        "feishu_table_id": ev.feishu_table_id,
    }


@app.post("/api/v1/events/{event_id}/areas", status_code=201)
def create_area(event_id: str, body: schemas.AreaIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    area = services.create_area(db, ev, body.model_dump())
    return {"id": area.id, "name": area.name, "exclusive": bool(area.exclusive), "sort_order": area.sort_order}


@app.get("/api/v1/events/{event_id}/areas")
def list_areas(event_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    rows = db.execute(
        select(models.Area).where(
            models.Area.event_id == ev.id, models.Area.deleted_at.is_(None)
        )
    ).scalars().all()
    return [
        {"id": a.id, "name": a.name, "exclusive": bool(a.exclusive), "sort_order": a.sort_order}
        for a in sorted(rows, key=lambda x: (x.sort_order, x.name))
    ]


# ------------------------------------------------------------------ 嘉宾
@app.post("/api/v1/events/{event_id}/guests", status_code=201)
def create_guest(event_id: str, body: schemas.GuestIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    g = services.create_guest(db, ev, body.model_dump())
    return services.guest_payload(db, ev, g)


@app.get("/api/v1/events/{event_id}/guests")
def list_guests(
    event_id: str,
    tag: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    ev = _event(db, event_id)
    return services.guest_list(db, ev, tag=tag, status=status)


@app.patch("/api/v1/events/{event_id}/guests/{guest_id}")
def patch_guest(event_id: str, guest_id: str, body: schemas.GuestPatch, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    g = services.update_guest(db, ev, guest_id, body.model_dump())
    return services.guest_payload(db, ev, g)


@app.post("/api/v1/events/{event_id}/availability", status_code=201)
def add_availability(event_id: str, body: schemas.AvailabilityIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    w = services.add_availability(db, ev, body.model_dump())
    return {"id": w.id, "guest_id": w.guest_id, "date": w.date.isoformat(), "kind": w.kind, "label": w.label}


# ------------------------------------------------------------------ 环节
def _session_payload(db: Session, ev: models.Event, s: models.Session) -> dict:
    from .conflicts import areas_of, project_session

    return project_session(s, ev.timezone, areas_of(db, ev.id), db)


@app.post("/api/v1/events/{event_id}/sessions", status_code=201)
def create_session(event_id: str, body: schemas.SessionIn, db: Session = Depends(get_db), actor: Principal = Depends(current_actor)):
    ev = _event(db, event_id)
    data = body.model_dump()
    data["created_by"] = actor.actor
    s = services.create_session(db, ev, data)
    return _session_payload(db, ev, s)


@app.get("/api/v1/events/{event_id}/sessions")
def list_sessions(event_id: str, date: str | None = Query(default=None), db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    payload = services.draft_payload(db, ev)
    if date:
        return [s for s in payload["sessions"] if s["date"] == date]
    return payload["sessions"]


@app.patch("/api/v1/events/{event_id}/sessions/{session_id}")
def patch_session(event_id: str, session_id: str, body: schemas.SessionPatch, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    s = services.update_session(db, ev, session_id, body.model_dump(exclude_unset=True))
    return _session_payload(db, ev, s)


@app.delete("/api/v1/events/{event_id}/sessions/{session_id}", status_code=204)
def delete_session(event_id: str, session_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    services.delete_session(db, ev, session_id)
    return None


# ------------------------------------------------------------------ 编排 / 校验 / 发布
@app.post("/api/v1/events/{event_id}/agenda/move")
def move_session(event_id: str, body: schemas.MoveIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    s = services.move_session(db, ev, body.session_id, body.model_dump())
    return {"session": _session_payload(db, ev, s), "validation": services.validate_event(db, ev)}


@app.post("/api/v1/events/{event_id}/agenda/swap")
def swap_sessions(event_id: str, body: schemas.SwapIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    a, b = services.swap_sessions(db, ev, body.session_a, body.session_b)
    # 一次整体校验：对调后所有环节一起看一遍
    return {
        "sessions": [_session_payload(db, ev, a), _session_payload(db, ev, b)],
        "validation": services.validate_event(db, ev),
    }


@app.get("/api/v1/events/{event_id}/agenda/draft")
def get_draft(event_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.draft_payload(db, ev)


@app.post("/api/v1/events/{event_id}/agenda/validate")
def validate_agenda(event_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.validate_event(db, ev)


@app.get("/api/v1/events/{event_id}/views/day/{day}")
def day_view(event_id: str, day: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.day_view(db, ev, day)


@app.get("/api/v1/events/{event_id}/views/timeline/{day}")
def timeline_view(event_id: str, day: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.timeline(db, ev, day)


@app.post("/api/v1/events/{event_id}/publish")
def publish(event_id: str, body: schemas.PublishIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.publish(db, ev, body.published_by, body.summary)


@app.get("/api/v1/events/{event_id}/publications")
def publications(event_id: str, version: int | None = Query(default=None), db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.publication_of(db, ev, version)


# ------------------------------------------------------------------ 飞书同步
@app.post("/api/v1/events/{event_id}/sync/feishu")
def sync_feishu(event_id: str, body: schemas.SyncIn, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    adapter = build_adapter()
    return services.sync_feishu(db, ev, adapter, source_table=body.source_table)


@app.get("/api/v1/events/{event_id}/sync/runs")
def sync_runs(event_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    rows = db.execute(
        select(models.SyncRun)
        .where(models.SyncRun.event_id == ev.id)
        .order_by(models.SyncRun.created_at.desc())
    ).scalars().all()
    return [services.sync_run_payload(db, r) for r in rows]


@app.post("/api/v1/events/{event_id}/sync/runs/{run_id}/retry")
def retry_sync(event_id: str, run_id: str, db: Session = Depends(get_db)):
    ev = _event(db, event_id)
    return services.retry_sync(
        db, ev, run_id, lambda already_failed: build_adapter(already_failed=already_failed)
    )


# ------------------------------------------------------------------ 桌面端静态页
DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/ui", StaticFiles(directory=str(DIST), html=True), name="ui")
