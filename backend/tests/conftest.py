"""用例基座：内存 SQLite + FastAPI TestClient，数据走同一套服务层。"""
from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]        # backend/
REPO = ROOT.parent                                # 交付仓库根
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite://")
os.environ.setdefault("FEISHU_RECORDED_PATH", str(REPO / "fixtures" / "feishu_agenda_recorded.json"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main as app_main  # noqa: E402
from app import models, seed as seed_mod, services  # noqa: E402
from app.db import Base, make_engine, make_session_factory  # noqa: E402


def _bind(engine):
    factory = make_session_factory(engine)

    def _get_db():
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app_main.app.dependency_overrides[app_main.get_db] = _get_db
    app_main.ENGINE = engine
    return factory


@pytest.fixture()
def factory():
    engine = make_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    f = _bind(engine)
    yield f
    app_main.app.dependency_overrides.clear()


@pytest.fixture()
def client(factory):
    with TestClient(app_main.app) as c:
        yield c
    app_main.app.dependency_overrides.clear()


@pytest.fixture()
def seeded(client, factory):
    """载入演示数据（三日 / 三场区 / 三嘉宾 / 七个环节），返回 (client, event_id)。"""
    with factory() as db:
        ev = seed_mod.build_demo(db)
        db.commit()
        return client, ev.id


# ------------------------------------------------------------------ 建数据的便捷函数
def make_event(client, code="EVT-T", days=("2026-03-02", "2026-03-03", "2026-03-04"), tz="Asia/Shanghai"):
    r = client.post(
        "/api/v1/events",
        json={"code": code, "name": f"测试活动 {code}", "day_dates": list(days), "timezone": tz},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_area(client, event_id, name, exclusive=False):
    r = client.post(
        f"/api/v1/events/{event_id}/areas",
        json={"name": name, "exclusive": exclusive},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_guest(client, event_id, **kw):
    r = client.post(f"/api/v1/events/{event_id}/guests", json=kw)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_window(client, event_id, guest_id, day, start, end, kind="exact", label=""):
    r = client.post(
        f"/api/v1/events/{event_id}/availability",
        json={
            "guest_id": guest_id,
            "date": day,
            "start": start,
            "end": end,
            "kind": kind,
            "label": label,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_session(
    client,
    event_id,
    code,
    day,
    start,
    end,
    area_id,
    topic=None,
    guest_ids=None,
    host_text="",
):
    r = client.post(
        f"/api/v1/events/{event_id}/sessions",
        json={
            "code": code,
            "date": day,
            "start": start,
            "end": end,
            "area_id": area_id,
            "topic": topic or f"环节 {code}",
            "host_text": host_text,
            "guest_ids": guest_ids or [],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def draft(client, event_id):
    r = client.get(f"/api/v1/events/{event_id}/agenda/draft")
    assert r.status_code == 200, r.text
    return r.json()


def validate(client, event_id):
    r = client.post(f"/api/v1/events/{event_id}/agenda/validate")
    assert r.status_code == 200, r.text
    return r.json()


def kinds(result):
    return sorted({c["kind"] for c in result["conflicts"]})


def by_code(client, event_id, code):
    return [s for s in draft(client, event_id)["sessions"] if s["code"] == code]
