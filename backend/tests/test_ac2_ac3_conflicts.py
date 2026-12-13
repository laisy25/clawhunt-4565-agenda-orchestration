"""验收 2、3：冲突判定与可发布性、嘉宾可用时间提醒、缺展示信息提示。"""
from __future__ import annotations

from .conftest import (
    add_window,
    kinds,
    make_area,
    make_event,
    make_guest,
    make_session,
    validate,
)


# ---------------------------------------------------------------- 验收 2
def test_ac2_same_guest_overlap_blocks_publish(client):
    """目标时段里同一嘉宾已有安排：校验返回该冲突并判定不可发布。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    workshop = make_area(client, eid, "工作坊区")
    guest = make_guest(client, eid, display_name="张岚", job_title="品牌总监", organization="云杉设计（虚构）", photo_version="v1")
    make_session(client, eid, "S-1", "2026-03-03", "14:00", "15:00", hall, "实作演示", [guest])
    # 同一嘉宾在两个不同场区、时间段重叠
    make_session(client, eid, "S-2", "2026-03-03", "14:30", "15:30", workshop, "并行对谈", [guest])

    result = validate(client, eid)
    assert result["publishable"] is False
    assert "guest_double_booking" in kinds(result)
    conflict = next(c for c in result["conflicts"] if c["kind"] == "guest_double_booking")
    assert conflict["blocking"] is True
    assert conflict["guest_id"] == guest
    assert len(conflict["session_ids"]) == 2

    # 冲突存在时发布被拒绝，且没有产生发布版本
    r = client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹"})
    assert r.status_code == 409
    assert r.json()["error"] == "not_publishable"
    assert client.get(f"/api/v1/events/{eid}/publications").status_code == 404


def test_ac2_exclusive_area_overlap_blocks_publish(client):
    """独占场区时间重叠同样判定不可发布。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    make_session(client, eid, "S-1", "2026-03-03", "09:00", "10:30", hall, "主题演讲")
    make_session(client, eid, "S-2", "2026-03-03", "10:00", "11:00", hall, "圆桌")

    result = validate(client, eid)
    assert result["publishable"] is False
    conflict = next(c for c in result["conflicts"] if c["kind"] == "exclusive_area_overlap")
    assert conflict["blocking"] is True
    assert conflict["area_id"] == hall
    assert "主会场" in conflict["message"]


def test_ac2_non_exclusive_area_allows_overlap(client):
    """非独占场区（开放区）允许同一时段并行，不报冲突。"""
    eid = make_event(client)
    workshop = make_area(client, eid, "工作坊区", exclusive=False)
    make_session(client, eid, "S-1", "2026-03-03", "09:00", "10:30", workshop, "工作坊 A")
    make_session(client, eid, "S-2", "2026-03-03", "09:30", "11:00", workshop, "工作坊 B")
    result = validate(client, eid)
    assert result["publishable"] is True
    assert result["conflicts"] == []


def test_ac2_adjacent_sessions_are_not_conflict(client):
    """首尾衔接（前一个结束 == 后一个开始）不算冲突：含同一独占场区、同一嘉宾。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    guest = make_guest(client, eid, display_name="陈砚", job_title="策展人", organization="拾光（虚构）", photo_version="v1")
    make_session(client, eid, "S-1", "2026-03-02", "09:00", "10:00", hall, "上半场", [guest])
    make_session(client, eid, "S-2", "2026-03-02", "10:00", "11:00", hall, "下半场", [guest])

    result = validate(client, eid)
    assert result["publishable"] is True
    assert result["conflicts"] == [], result["conflicts"]
    # 发布成功，快照落库
    r = client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹", "summary": "首版"})
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 1


# ---------------------------------------------------------------- 验收 3
def test_ac3_guest_outside_availability_gives_reminder_only(client):
    """环节排在嘉宾可出席时间之外：给提醒，但不阻断发布。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    guest = make_guest(client, eid, display_name="周珂", job_title="技术负责人", organization="开源硬件社（虚构）", photo_version="v1")
    add_window(client, eid, guest, "2026-03-03", "09:00", "12:00", kind="morning", label="只限上午")
    make_session(client, eid, "S-1", "2026-03-03", "14:00", "15:00", hall, "下午的实作", [guest])

    result = validate(client, eid)
    assert "guest_unavailable" in kinds(result)
    warn = next(c for c in result["conflicts"] if c["kind"] == "guest_unavailable")
    assert warn["blocking"] is False
    # 缺展示信息不影响、可用时间提醒也不影响：仍可发布
    assert result["publishable"] is True
    r = client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹"})
    assert r.status_code == 200, r.text


def test_ac3_inside_availability_has_no_reminder(client):
    """排在可用时间内不提醒；跨出边界一秒就提醒。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    guest = make_guest(client, eid, display_name="周珂", job_title="技术", organization="社（虚构）", photo_version="v1")
    add_window(client, eid, guest, "2026-03-03", "09:00", "12:00", kind="morning", label="只限上午")
    make_session(client, eid, "S-IN", "2026-03-03", "09:00", "12:00", hall, "整段落在窗口内", [guest])
    assert "guest_unavailable" not in kinds(validate(client, eid))

    make_session(client, eid, "S-OUT", "2026-03-03", "11:59", "12:01", hall, "末尾越界", [guest])
    assert "guest_unavailable" in kinds(validate(client, eid))


def test_ac3_missing_guest_display_info_is_listed_but_not_blocking(client):
    """嘉宾缺必填展示信息时，发布前校验列出缺失项，不影响是否可发布。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场", exclusive=True)
    incomplete = make_guest(client, eid, display_name="李禾", job_title="", organization="", photo_version="")
    complete = make_guest(client, eid, display_name="张岚", job_title="品牌总监", organization="云杉设计（虚构）", photo_version="v1")
    make_session(client, eid, "S-1", "2026-03-02", "09:00", "10:00", hall, "对谈", [incomplete, complete])

    result = validate(client, eid)
    assert result["publishable"] is True
    assert result["stats"]["missing_display"] == 1
    missing = result["guest_display_warnings"][0]
    assert missing["guest_id"] == incomplete
    assert set(missing["missing"]) == {"职务", "机构", "照片版本"}

    # 不公开的嘉宾不参与展示信息要求
    client.patch(
        f"/api/v1/events/{eid}/guests/{incomplete}",
        json={"is_public": False},
    )
    assert validate(client, eid)["stats"]["missing_display"] == 0


def test_ac3_withdrawn_or_missing_display_does_not_block_publish(client):
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    guest = make_guest(client, eid, display_name="陈砚", invite_status="withdrawn")
    make_session(client, eid, "S-1", "2026-03-02", "09:00", "10:00", hall, "已退出的嘉宾", [guest])
    result = validate(client, eid)
    assert result["publishable"] is True
    assert result["stats"]["missing_display"] == 1  # 仍提示缺信息，但不阻断
