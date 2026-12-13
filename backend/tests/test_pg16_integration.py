"""真实 PostgreSQL 16 集成跑：同一套接口在 PG 上再走一遍关键验收。

默认跳过；提供 AGENDA_PG_URL 后启用，例如：
  AGENDA_PG_URL=postgresql+psycopg://postgres@127.0.0.1:5432/agenda pytest -q
"""
from __future__ import annotations

import os
from datetime import timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app import main as app_main
from app import models
from app import seed as seed_mod
from app.db import Base

from .conftest import (
    by_code,
    draft,
    kinds,
    make_area,
    make_event,
    make_guest,
    make_session,
    validate,
)

PG_URL = os.environ.get("AGENDA_PG_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_URL, reason="未提供 AGENDA_PG_URL，跳过真实 PostgreSQL 集成跑（本机其余用例已覆盖同一套逻辑）"
)


@pytest.fixture(scope="module")
def pg_engine():
    engine = create_engine(PG_URL, pool_pre_ping=True, future=True)
    with engine.connect() as conn:
        assert conn.execute(text("show server_version")).scalar().startswith("16"), "需要 PostgreSQL 16"
    # 表结构由 alembic upgrade head 建好；这里只在缺失时兜底建表，跑完只清数据不删表
    Base.metadata.create_all(engine)
    yield engine
    with engine.begin() as conn:
        tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    engine.dispose()


@pytest.fixture()
def pg_client(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False, future=True)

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

    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with pg_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    app_main.app.dependency_overrides[app_main.get_db] = _get_db
    app_main.ENGINE = pg_engine
    with TestClient(app_main.app) as c:
        yield c, factory
    app_main.app.dependency_overrides.clear()
    app_main.app.dependency_overrides.clear()


def test_pg_server_version_is_16(pg_engine):
    with pg_engine.connect() as conn:
        version = conn.execute(text("show server_version")).scalar()
        dialect = conn.dialect.name
    assert dialect == "postgresql"
    assert version.startswith("16")


def test_pg_ac1_move_cross_day_and_area(pg_client):
    client, _factory = pg_client
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    workshop = make_area(client, eid, "工作坊区")
    moved = make_session(client, eid, "S-D2-02", "2026-03-03", "14:00", "16:00", hall, "实作环节")
    make_session(client, eid, "S-D3-01", "2026-03-04", "09:30", "11:00", workshop, "黑客松冲刺")

    r = client.post(
        f"/api/v1/events/{eid}/agenda/move",
        json={"session_id": moved, "date": "2026-03-04", "area_id": workshop, "start": "14:00", "end": "16:00"},
    )
    assert r.status_code == 200, r.text
    rows = by_code(client, eid, "S-D2-02")
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-03-04"
    assert rows[0]["area_name"] == "工作坊区"
    assert rows[0]["time_range_local"] == "14:00-16:00"
    assert [s for s in draft(client, eid)["sessions"] if s["date"] == "2026-03-03"] == []


def test_pg_ac2_conflicts_and_adjacency(pg_client):
    client, _factory = pg_client
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    guest = make_guest(client, eid, display_name="张岚", job_title="总监", organization="云杉（虚构）", photo_version="v1")
    make_session(client, eid, "S-1", "2026-03-03", "14:00", "15:00", hall, "实作", [guest])
    assert validate(client, eid)["publishable"] is True

    # 首尾相接不算冲突
    make_session(client, eid, "S-2", "2026-03-03", "15:00", "16:00", hall, "收尾", [guest])
    assert validate(client, eid)["publishable"] is True

    # 同一嘉宾重叠 -> 阻断
    make_session(client, eid, "S-3", "2026-03-03", "14:30", "15:30", hall, "插进来的场次", [guest])
    result = validate(client, eid)
    assert result["publishable"] is False
    assert {"guest_double_booking", "exclusive_area_overlap"} & set(kinds(result))


def test_pg_ac6_sync_keeps_published_snapshot(pg_client):
    client, factory = pg_client
    with factory() as db:
        ev = seed_mod.build_demo(db)
        db.commit()
        eid = ev.id

    assert client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹"}).status_code == 200
    before = client.get(f"/api/v1/events/{eid}/publications").json()["payload"]

    run = client.post(f"/api/v1/events/{eid}/sync/feishu", json={}).json()
    assert run["status"] == "partial" and run["failed"] == 1
    after = client.get(f"/api/v1/events/{eid}/publications").json()["payload"]
    assert after == before

    moved = by_code(client, eid, "S-D2-02")[0]
    assert moved["date"] == "2026-03-04" and moved["area_name"] == "工作坊区"

    retried = client.post(f"/api/v1/events/{eid}/sync/runs/{run['run_id']}/retry").json()
    assert retried["status"] == "succeeded"


def test_pg_timezone_stored_as_utc_aware(pg_client):
    """PG 存 timestamptz：读回来必须是 aware 的 UTC 时间；换柏林时区也一致。"""
    client, factory = pg_client
    eid = make_event(client, code="EVT-BERLIN", days=("2026-03-02",), tz="Europe/Berlin")
    hall = make_area(client, eid, "主会场")
    make_session(client, eid, "S-TZ", "2026-03-02", "09:00", "10:00", hall, "柏林上午")

    with factory() as db:
        row = db.execute(select(models.Session)).scalars().one()
        assert row.start_at.tzinfo is not None
        assert row.start_at.astimezone(timezone.utc).hour == 8  # 柏林冬季 09:00 = UTC 08:00

    row = by_code(client, eid, "S-TZ")[0]
    assert row["start_local"] == "2026-03-02T09:00"
    assert row["start_at"].endswith("+00:00")
    assert row["time_range_local"] == "09:00-10:00"


def test_pg_soft_deleted_session_frees_its_code(pg_client):
    """软删掉的环节不再占用编号：唯一性是「部分唯一索引」，只在未删行之间生效。

    这条必须在真 PG 上跑：SQLite 的部分索引与 PG 的 postgresql_where 是两条不同实现，
    只测 SQLite 说明不了生产库的行为。
    """
    client, factory = pg_client
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    sid = make_session(client, eid, "S-REUSE", "2026-03-02", "09:00", "10:00", hall, "旧主题")

    # 未删除时同编号再建 -> 409
    r = client.post(
        f"/api/v1/events/{eid}/sessions",
        json={"code": "S-REUSE", "date": "2026-03-03", "start": "14:00", "end": "15:00",
              "area_id": hall, "topic": "并发重复"},
    )
    assert r.status_code == 409
    assert r.json()["error"] == "session_code_taken"

    # 软删之后旧行仍留在表里（deleted_at 非空），但编号可以被重新使用
    assert client.delete(f"/api/v1/events/{eid}/sessions/{sid}").status_code in (200, 204)
    with factory() as db:
        kept = db.execute(
            select(models.Session).where(models.Session.code == "S-REUSE")
        ).scalars().all()
        assert len(kept) == 1 and kept[0].deleted_at is not None  # 行还在，只是软删

    new_id = make_session(client, eid, "S-REUSE", "2026-03-03", "14:00", "15:00", hall, "新主题")
    rows = by_code(client, eid, "S-REUSE")
    assert len(rows) == 1 and rows[0]["id"] == new_id and rows[0]["topic"] == "新主题"

    with factory() as db:
        alive = db.execute(
            select(models.Session).where(
                models.Session.code == "S-REUSE", models.Session.deleted_at.is_(None)
            )
        ).scalars().all()
        assert len(alive) == 1 and alive[0].id == new_id

