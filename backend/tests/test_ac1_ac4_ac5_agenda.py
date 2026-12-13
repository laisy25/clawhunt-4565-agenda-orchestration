"""验收 1、4、5：跨日移动与换场区、两视图一致与对调、并行与跨周择日。

每条用例对应验收原文的一条，函数名里带 ac1 / ac4 / ac5 便于对照。
"""
from __future__ import annotations

import pytest

from app import services

from .conftest import (
    add_window,
    by_code,
    draft,
    kinds,
    make_area,
    make_event,
    make_guest,
    make_session,
    validate,
)


# ---------------------------------------------------------------- 验收 1
def test_ac1_move_second_day_afternoon_to_third_day_and_other_area(client):
    """第二天下午的实作环节移到第三天下午并换场区：原时段清空、新时段只出现一次、编号不变。"""
    eid = make_event(client)
    main_hall = make_area(client, eid, "主会场", exclusive=True)
    workshop = make_area(client, eid, "工作坊区", exclusive=False)

    s_d1 = make_session(client, eid, "S-D1-01", "2026-03-02", "09:00", "10:00", main_hall, "开场")
    moved = make_session(client, eid, "S-D2-02", "2026-03-03", "14:00", "16:00", main_hall, "实作环节")
    make_session(client, eid, "S-D3-01", "2026-03-04", "09:30", "11:00", workshop, "黑客松冲刺")

    before = draft(client, eid)
    day1_before = [s for s in before["sessions"] if s["date"] == "2026-03-02"]
    assert len(day1_before) == 1

    r = client.post(
        f"/api/v1/events/{eid}/agenda/move",
        json={
            "session_id": moved,
            "date": "2026-03-04",
            "area_id": workshop,
            "start": "14:00",
            "end": "16:00",
        },
    )
    assert r.status_code == 200, r.text
    after = draft(client, eid)

    # 1) 草稿里原时段清空
    day2 = [s for s in after["sessions"] if s["date"] == "2026-03-03"]
    assert day2 == [], f"原时段应清空，实际 {day2}"
    # 2) 新时段只出现一次
    moved_rows = [s for s in after["sessions"] if s["code"] == "S-D2-02"]
    assert len(moved_rows) == 1
    new = moved_rows[0]
    assert new["id"] == moved                      # 同一条记录，不是新建
    assert new["date"] == "2026-03-04"
    assert new["area_id"] == workshop
    assert new["time_range_local"] == "14:00-16:00"
    # 3) 环节编号不变
    assert new["code"] == "S-D2-02"
    # 4) 第一天的排期不变（逐字段比对）
    day1_after = [s for s in after["sessions"] if s["date"] == "2026-03-02"]
    assert day1_after == day1_before
    assert day1_after[0]["id"] == s_d1
    # 5) 移动后整份草稿仍然可发布
    assert validate(client, eid)["publishable"] is True


def test_ac1_moving_keeps_single_record_when_code_reused(client):
    """跨日移动不产生新编号：全活动里该编号只有一条草稿记录。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    sid = make_session(client, eid, "S-KEEP", "2026-03-02", "09:00", "10:00", hall, "主题")
    for day in ("2026-03-03", "2026-03-04", "2026-03-02"):
        r = client.post(
            f"/api/v1/events/{eid}/agenda/move",
            json={"session_id": sid, "date": day, "start": "09:00", "end": "10:00"},
        )
        assert r.status_code == 200, r.text
        rows = by_code(client, eid, "S-KEEP")
        assert len(rows) == 1 and rows[0]["id"] == sid
    assert by_code(client, eid, "S-KEEP")[0]["date"] == "2026-03-02"


# ---------------------------------------------------------------- 验收 4
def test_ac4_global_and_daily_views_edit_same_session_record(client):
    """总议程与逐日页改同一条环节，两处读到的一致（含主持人字段）。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    sid = make_session(client, eid, "S-D1-01", "2026-03-02", "09:00", "10:00", hall, "开场")

    # 总议程侧（sessions 接口）改主题、时间和主持人
    r = client.patch(
        f"/api/v1/events/{eid}/sessions/{sid}",
        json={"topic": "开场与主题演讲（改）", "start": "09:15", "end": "10:15", "host_text": "林洁"},
    )
    assert r.status_code == 200, r.text
    # 逐日页侧读到同样内容
    day = client.get(f"/api/v1/events/{eid}/views/day/2026-03-02").json()
    global_row = by_code(client, eid, "S-D1-01")[0]
    daily_row = day["sessions"][0]
    for field in ("id", "code", "topic", "start_at", "end_at", "area_id", "host_text"):
        assert global_row[field] == daily_row[field], field
    assert daily_row["topic"] == "开场与主题演讲（改）"
    assert daily_row["host_text"] == "林洁"
    assert daily_row["time_range_local"] == "09:15-10:15"

    # 再从逐日页的数据入口改一次（同一 PATCH 接口），总议程侧立即可见
    client.patch(f"/api/v1/events/{eid}/sessions/{sid}", json={"topic": "开场与主题演讲（逐日页改）"})
    assert by_code(client, eid, "S-D1-01")[0]["topic"] == "开场与主题演讲（逐日页改）"


def test_ac4_swap_exchanges_time_and_area_with_one_validation(client, monkeypatch):
    """两个环节对调后时间与场区互换，且只做一次整体校验。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    workshop = make_area(client, eid, "工作坊区")
    a = make_session(client, eid, "S-A", "2026-03-02", "09:00", "10:00", hall, "主题演讲")
    b = make_session(client, eid, "S-B", "2026-03-03", "14:00", "15:30", workshop, "工作坊")
    before_a, before_b = by_code(client, eid, "S-A")[0], by_code(client, eid, "S-B")[0]

    calls = {"n": 0}
    real_validate = services.validate

    def counting_validate(db, event_id):
        calls["n"] += 1
        return real_validate(db, event_id)

    monkeypatch.setattr(services, "validate", counting_validate)

    r = client.post(
        f"/api/v1/events/{eid}/agenda/swap", json={"session_a": a, "session_b": b}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert calls["n"] == 1, f"一次对调只应做一次整体校验，实际 {calls['n']} 次"
    assert body["validation"]["publishable"] is True

    after_a, after_b = by_code(client, eid, "S-A")[0], by_code(client, eid, "S-B")[0]
    # 时间和场区互换
    assert after_a["start_at"] == before_b["start_at"]
    assert after_a["end_at"] == before_b["end_at"]
    assert after_a["area_id"] == before_b["area_id"]
    assert after_b["start_at"] == before_a["start_at"]
    assert after_b["end_at"] == before_a["end_at"]
    assert after_b["area_id"] == before_a["area_id"]
    assert after_a["date"] == before_b["date"] and after_b["date"] == before_a["date"]
    # 编号与主题跟着自己的编号走，不互换
    assert after_a["code"] == "S-A" and after_a["topic"] == "主题演讲"
    assert after_b["code"] == "S-B" and after_b["topic"] == "工作坊"


def test_ac4_swap_same_session_rejected(client):
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    sid = make_session(client, eid, "S-1", "2026-03-02", "09:00", "10:00", hall)
    r = client.post(f"/api/v1/events/{eid}/agenda/swap", json={"session_a": sid, "session_b": sid})
    assert r.status_code == 400
    assert r.json()["error"] == "swap_same_session"


# ---------------------------------------------------------------- 验收 5
def test_ac5_parallel_sessions_across_areas_are_allowed(client):
    """不同场区的环节可并行排期：时间轴按场区分列，校验不报冲突。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    workshop = make_area(client, eid, "工作坊区")
    make_session(client, eid, "S-HALL", "2026-03-02", "09:00", "10:30", hall, "主题演讲")
    make_session(client, eid, "S-WORK", "2026-03-02", "09:30", "11:00", workshop, "并行工作坊")

    result = validate(client, eid)
    assert result["publishable"] is True
    assert result["conflicts"] == []

    timeline = client.get(f"/api/v1/events/{eid}/views/timeline/2026-03-02").json()
    names = [c["area"]["name"] for c in timeline["columns"]]
    assert "主会场" in names and "工作坊区" in names
    hall_col = next(c for c in timeline["columns"] if c["area"]["name"] == "主会场")
    work_col = next(c for c in timeline["columns"] if c["area"]["name"] == "工作坊区")
    # 两列同一时段各有环节 —— 并行不冲突
    assert hall_col["sessions"][0]["time_range_local"] == "09:00-10:30"
    assert work_col["sessions"][0]["time_range_local"] == "09:30-11:00"


def test_ac5_cross_week_event_switches_by_real_date(client):
    """跨周择日的活动（3/2 与 3/10）能按实际日期切换。"""
    eid = make_event(client, days=("2026-03-02", "2026-03-10"))
    hall = make_area(client, eid, "主会场", exclusive=True)
    make_session(client, eid, "S-W1", "2026-03-02", "09:00", "10:00", hall, "第一周")
    make_session(client, eid, "S-W2", "2026-03-10", "09:00", "10:00", hall, "第二周")

    week1 = client.get(f"/api/v1/events/{eid}/views/day/2026-03-02").json()
    week2 = client.get(f"/api/v1/events/{eid}/views/day/2026-03-10").json()
    assert [s["code"] for s in week1["sessions"]] == ["S-W1"]
    assert [s["code"] for s in week2["sessions"]] == ["S-W2"]
    payload = draft(client, eid)
    assert payload["event"]["day_dates"] == ["2026-03-02", "2026-03-10"]
    assert [d["session_codes"] for d in payload["days"]] == [["S-W1"], ["S-W2"]]


def test_ac5_host_text_round_trip(client):
    """环节上能填写并读出主持人（文字填写，不参与冲突检查）。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    sid = make_session(
        client, eid, "S-HOST", "2026-03-02", "09:00", "10:00", hall, host_text="李明（外部主持）"
    )
    assert by_code(client, eid, "S-HOST")[0]["host_text"] == "李明（外部主持）"
    client.patch(f"/api/v1/events/{eid}/sessions/{sid}", json={"host_text": "王砚（内部）"})
    assert by_code(client, eid, "S-HOST")[0]["host_text"] == "王砚（内部）"
    # 主持人只是文字，不产生嘉宾类冲突
    assert validate(client, eid)["publishable"] is True
