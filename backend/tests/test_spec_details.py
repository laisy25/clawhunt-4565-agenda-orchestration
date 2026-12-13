"""规格里点名、但前面的验收用例没有专门盖到的几处细节：

- 嘉宾可打标签并按标签筛选（需求 2）；
- 邀请状态三态（邀请中 / 已确认 / 退出）能改能读（需求 2）；
- 环节编号在活动内唯一，跨活动可重名，软删后可复用（需求 1「唯一编号」）；
- 环节上的关联字段（策划案链接 / 设备 / 准备事项 / 合作方编号 / 负责人）能写能读（需求 1）；
- 场区「独占」标记能写能读（需求 1）；
- 可出席时间的口头说法（如「下午两点左右」）原样保留（需求 2）。

这些都不改变验收 1–7 的判定口径，只是把需求原文里其余可验证的约定补上自动化。
"""
from __future__ import annotations

from .conftest import add_window, by_code, draft, make_area, make_event, make_guest, make_session


# ---------------------------------------------------------------- 嘉宾：标签与状态
def test_guest_tag_filter_returns_only_tagged_guests(client):
    """按标签筛选：?tag=演讲 只返回带该标签的嘉宾。"""
    eid = make_event(client)
    a = make_guest(client, eid, display_name="张岚", tags=["演讲", "圆桌"])
    b = make_guest(client, eid, display_name="陈砚", tags=["演讲"])
    c = make_guest(client, eid, display_name="周珂", tags=["工作坊"])

    only_speech = client.get(f"/api/v1/events/{eid}/guests", params={"tag": "演讲"}).json()
    assert {g["id"] for g in only_speech} == {a, b}

    only_workshop = client.get(f"/api/v1/events/{eid}/guests", params={"tag": "工作坊"}).json()
    assert [g["id"] for g in only_workshop] == [c]

    # 没有这个标签 -> 空列表，而不是「整表返回」
    assert client.get(f"/api/v1/events/{eid}/guests", params={"tag": "不存在的标签"}).json() == []
    # 不带筛选 -> 三位都在
    assert len(client.get(f"/api/v1/events/{eid}/guests").json()) == 3


def test_guest_tag_and_status_filters_combine(client):
    """标签与邀请状态可以叠加：两个条件都要满足。"""
    eid = make_event(client)
    confirmed_speaker = make_guest(
        client, eid, display_name="张岚", tags=["演讲"], invite_status="confirmed"
    )
    invited_speaker = make_guest(
        client, eid, display_name="陈砚", tags=["演讲"], invite_status="invited"
    )

    rows = client.get(
        f"/api/v1/events/{eid}/guests", params={"tag": "演讲", "status": "confirmed"}
    ).json()
    assert [g["id"] for g in rows] == [confirmed_speaker]
    assert invited_speaker not in {g["id"] for g in rows}


def test_guest_invite_status_lifecycle(client):
    """邀请状态：默认「邀请中」，可改为「已确认」，再改为「退出」，每次读回都是新值。"""
    eid = make_event(client)
    gid = make_guest(client, eid, display_name="李禾")
    url = f"/api/v1/events/{eid}/guests"

    assert client.get(url).json()[0]["invite_status"] == "invited"

    client.patch(f"{url}/{gid}", json={"invite_status": "confirmed"})
    assert client.get(url).json()[0]["invite_status"] == "confirmed"

    client.patch(f"{url}/{gid}", json={"invite_status": "withdrawn"})
    assert client.get(url).json()[0]["invite_status"] == "withdrawn"
    assert [g["id"] for g in client.get(url, params={"status": "withdrawn"}).json()] == [gid]


# ---------------------------------------------------------------- 环节编号唯一
def test_session_code_unique_within_event(client):
    """同一活动里同一环节编号只能有一条草稿，重复创建返回 409。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    make_session(client, eid, "S-DUP", "2026-03-02", "09:00", "10:00", hall)

    r = client.post(
        f"/api/v1/events/{eid}/sessions",
        json={
            "code": "S-DUP",
            "date": "2026-03-03",
            "start": "09:00",
            "end": "10:00",
            "area_id": hall,
            "topic": "重复编号",
        },
    )
    assert r.status_code == 409
    assert r.json()["error"] == "session_code_taken"
    # 草稿里仍然只有一条
    assert len(by_code(client, eid, "S-DUP")) == 1


def test_session_code_can_repeat_across_events(client):
    """编号唯一性只在活动内：两个活动各自都有 S-D1-01 是合法的。"""
    e1 = make_event(client, code="EVT-A")
    e2 = make_event(client, code="EVT-B")
    a1 = make_area(client, e1, "主会场")
    a2 = make_area(client, e2, "主会场")
    make_session(client, e1, "S-D1-01", "2026-03-02", "09:00", "10:00", a1)
    make_session(client, e2, "S-D1-01", "2026-03-02", "09:00", "10:00", a2)

    assert len(by_code(client, e1, "S-D1-01")) == 1
    assert len(by_code(client, e2, "S-D1-01")) == 1


def test_session_code_reusable_after_soft_delete(client):
    """软删除后编号可复用：旧记录不再出现在草稿里，新记录拿到同一编号。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    sid = make_session(client, eid, "S-REUSE", "2026-03-02", "09:00", "10:00", hall, "旧主题")

    assert client.delete(f"/api/v1/events/{eid}/sessions/{sid}").status_code in (200, 204)
    assert by_code(client, eid, "S-REUSE") == []

    new_id = make_session(client, eid, "S-REUSE", "2026-03-03", "14:00", "15:00", hall, "新主题")
    rows = by_code(client, eid, "S-REUSE")
    assert len(rows) == 1
    assert rows[0]["id"] == new_id and rows[0]["topic"] == "新主题"
    assert rows[0]["date"] == "2026-03-03"


# ---------------------------------------------------------------- 环节关联字段
def test_session_related_fields_round_trip(client):
    """策划案链接 / 设备 / 准备事项 / 合作方编号 / 负责人：写入后草稿原样读出。"""
    eid = make_event(client)
    hall = make_area(client, eid, "主会场")
    r = client.post(
        f"/api/v1/events/{eid}/sessions",
        json={
            "code": "S-FIELDS",
            "date": "2026-03-02",
            "start": "09:00",
            "end": "10:30",
            "area_id": hall,
            "topic": "开场与主题演讲",
            "host_text": "林洁",
            "owner": "策展组",
            "planning_url": "https://example.invalid/plan/s-fields",
            "equipment": "领夹麦 ×2；翻页笔 ×1",
            "prep_notes": "提前 30 分钟试音",
            "cooperation_ref": "COOP-2026-001",
        },
    )
    assert r.status_code == 201, r.text

    row = by_code(client, eid, "S-FIELDS")[0]
    assert row["owner"] == "策展组"
    assert row["planning_url"] == "https://example.invalid/plan/s-fields"
    assert row["equipment"] == "领夹麦 ×2；翻页笔 ×1"
    assert row["prep_notes"] == "提前 30 分钟试音"
    assert row["cooperation_ref"] == "COOP-2026-001"
    assert row["host_text"] == "林洁"

    # 改一次也要能读回
    sid = row["id"]
    client.patch(
        f"/api/v1/events/{eid}/sessions/{sid}",
        json={"equipment": "手麦 ×1", "cooperation_ref": "COOP-2026-002"},
    )
    row = by_code(client, eid, "S-FIELDS")[0]
    assert row["equipment"] == "手麦 ×1"
    assert row["cooperation_ref"] == "COOP-2026-002"
    assert row["planning_url"] == "https://example.invalid/plan/s-fields"  # 未传的不被清空


# ---------------------------------------------------------------- 场区与可出席时间
def test_area_exclusive_flag_round_trip(client):
    """场区「独占」标记：建的时候写、草稿与时间轴里都能读出来。"""
    eid = make_event(client)
    make_area(client, eid, "主会场", exclusive=True)
    make_area(client, eid, "工作坊区", exclusive=False)

    areas = {a["name"]: a["exclusive"] for a in draft(client, eid)["areas"]}
    assert areas == {"主会场": True, "工作坊区": False}

    columns = client.get(f"/api/v1/events/{eid}/views/timeline/2026-03-02").json()["columns"]
    flags = {c["area"]["name"]: c["area"]["exclusive"] for c in columns}
    assert flags == {"主会场": True, "工作坊区": False}


def test_availability_label_preserves_colloquial_wording(client):
    """可出席时间的口头说法（「下午两点左右到」「压轴」）原样保留，不被规整成时间。"""
    eid = make_event(client)
    gid = make_guest(client, eid, display_name="周珂")
    add_window(client, eid, gid, "2026-03-03", "14:00", "15:00", kind="afternoon", label="下午两点左右到")
    add_window(client, eid, gid, "2026-03-04", "16:00", "17:00", kind="finale", label="压轴")

    windows = client.get(f"/api/v1/events/{eid}/guests").json()[0]["availability"]
    assert [w["label"] for w in windows] == ["下午两点左右到", "压轴"]
    assert [w["kind"] for w in windows] == ["afternoon", "finale"]
    assert windows[0]["start_local"] == "14:00" and windows[0]["end_local"] == "15:00"


# ---------------------------------------------------------------- 发布态与草稿态
def test_publish_then_edit_reopens_only_the_edited_session(client):
    """发布后再改环节：被改的那条回到草稿态，没动过的仍是已发布。

    否则页面上的「已发布」标记会指着一份和发布快照不一样的内容。
    """
    eid = make_event(client, days=("2026-03-02",))
    hall = make_area(client, eid, "主会场")
    a = make_session(client, eid, "PUB-A", "2026-03-02", "09:00", "10:00", hall, "开场", host_text="林洁")
    make_session(client, eid, "PUB-B", "2026-03-02", "10:30", "11:30", hall, "收尾")

    assert client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹"}).status_code == 200
    statuses = {s["code"]: s["status"] for s in draft(client, eid)["sessions"]}
    assert statuses == {"PUB-A": "published", "PUB-B": "published"}

    client.patch(f"/api/v1/events/{eid}/sessions/{a}", json={"host_text": "王砚"})
    statuses = {s["code"]: s["status"] for s in draft(client, eid)["sessions"]}
    assert statuses == {"PUB-A": "draft", "PUB-B": "published"}
    # 发布快照不受影响
    pub = client.get(f"/api/v1/events/{eid}/publications").json()
    assert next(s for s in pub["payload"]["sessions"] if s["code"] == "PUB-A")["host_text"] == "林洁"
