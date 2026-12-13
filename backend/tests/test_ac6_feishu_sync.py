"""验收 6：飞书同步——改日期同步进草稿、已发布不变、单条失败列出且可重试。"""
from __future__ import annotations

import pytest

from app import models, services
from app.feishu import FeishuRecordError, FetchResult, RecordedFeishuAdapter, SourceRow

from .conftest import by_code, draft


def _publication(client, eid, version=None):
    url = f"/api/v1/events/{eid}/publications"
    if version:
        url += f"?version={version}"
    r = client.get(url)
    assert r.status_code == 200, r.text
    return r.json()


def test_ac6_sync_updates_draft_only_and_keeps_published_version(seeded):
    """模拟来源表改了某环节的日期：同步后草稿更新、已发布版本不变。"""
    client, eid = seeded
    # 先发布一版做基线
    r = client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹", "summary": "首版"})
    assert r.status_code == 200, r.text
    published_before = _publication(client, eid, 1)
    draft_before = draft(client, eid)
    src_before = by_code(client, eid, "S-D2-02")[0]

    r = client.post(f"/api/v1/events/{eid}/sync/feishu", json={})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "partial"
    assert run["synced"] == 4
    assert run["total"] == 5
    # 「其余记录正常同步」拆开计数：3 条真的改了字段，1 条读了但值没变，1 条失败
    assert run["synced_updated"] == 3
    assert run["synced_unchanged"] == 1
    assert run["failed"] == 1

    # 草稿更新：来源表把 S-D2-02 从第二日下午改到第三日下午、换到工作坊区
    src_after = by_code(client, eid, "S-D2-02")[0]
    assert src_after["id"] == src_before["id"]          # 同一条草稿记录
    assert src_after["code"] == "S-D2-02"               # 编号不变
    assert src_after["date"] == "2026-03-04"
    assert src_after["area_name"] == "工作坊区"
    assert src_after["time_range_local"] == "14:30-16:00"
    assert src_after["topic"] == "实作演示（来源表改到第三日下午）"
    # 第二日不再有这条环节
    assert [s["code"] for s in draft(client, eid)["sessions"] if s["date"] == "2026-03-03"] == ["S-D2-01"]

    # 已发布版本一字不动
    published_after = _publication(client, eid, 1)
    assert published_after["payload"] == published_before["payload"]
    assert published_after["version_no"] == published_before["version_no"]
    old = next(s for s in published_after["payload"]["sessions"] if s["code"] == "S-D2-02")
    assert old["date"] == "2026-03-03" and old["area_name"] == "主会场"
    # 也没多出新版本
    assert client.get(f"/api/v1/events/{eid}/publications").json()["version_no"] == 1

    # 其余记录正常同步
    assert by_code(client, eid, "S-D1-01")[0]["topic"] == "开场与主题演讲（来源表已改标题）"
    assert "S-D2-02" in [c["session_code"] for c in run["changed"]]


def test_ac6_failed_record_is_listed_and_retryable(seeded):
    """模拟一条失败记录：其余记录正常同步，失败记录被列出且可重试。"""
    client, eid = seeded
    run = client.post(f"/api/v1/events/{eid}/sync/feishu", json={}).json()
    assert run["failed"] == 1
    failure = run["failures"][0]
    assert failure["record_id"] == "rec004"
    assert failure["session_code"] == "S-D2-01"
    assert failure["retryable"] is True
    assert failure["resolved"] is False
    assert "超时" in failure["reason"]
    # 其余记录照常改动
    assert run["synced"] >= 3

    retried = client.post(
        f"/api/v1/events/{eid}/sync/runs/{run['run_id']}/retry"
    ).json()
    assert retried["retried"] == 1
    assert retried["status"] == "succeeded"
    assert retried["failed"] == 0
    assert all(f["resolved"] for f in retried["failures"])
    assert retried["failures"][0]["attempts"] == 2
    # 重试只补拉那一条，来源表值没变时不应产生字段改动（重复同步幂等）
    assert all(item["fields"] == [] for item in retried["changed"])


def test_ac6_sync_keeps_draft_when_source_unreachable(seeded, monkeypatch):
    """同步整体失败时保留原草稿与上次发布版，不半途改动数据。"""
    client, eid = seeded
    assert client.post(f"/api/v1/events/{eid}/publish", json={"published_by": "统筹"}).status_code == 200
    before = draft(client, eid)

    class Broken:
        def fetch(self, table_id):
            raise RuntimeError("飞书接口不可达（模拟）")

    from app import main as app_main

    monkeypatch.setattr(app_main, "build_adapter", lambda *a, **k: Broken())
    r = client.post(f"/api/v1/events/{eid}/sync/feishu", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "failed"
    assert body["synced"] == 0 and body["failed"] == 0
    assert "来源表读取失败" in body["error"]
    # 草稿与上次发布版都保留原样
    assert draft(client, eid) == before
    assert _publication(client, eid)["version_no"] == 1


def test_ac6_unknown_session_code_is_recorded_not_retryable(factory):
    """来源表里出现草稿没有的编号：该条失败、标记不可重试，其余不受影响。"""
    with factory() as db:
        from app import seed as seed_mod

        ev = seed_mod.build_demo(db)
        db.commit()

        class Partial:
            def fetch(self, table_id):
                return FetchResult(
                    rows=[
                        SourceRow(
                            record_id="rec-x",
                            session_code="S-NOT-EXIST",
                            date="2026-03-02",
                            start="09:00",
                            end="10:00",
                        ),
                        SourceRow(
                            record_id="rec-y",
                            session_code="S-D1-01",
                            date="2026-03-02",
                            topic="只改标题，不动时间",
                        ),
                    ]
                )

        run = services.sync_feishu(db, ev, Partial())
        db.commit()
        assert run["synced"] == 1
        assert run["failed"] == 1
        bad = run["failures"][0]
        assert bad["record_id"] == "rec-x"
        assert bad["retryable"] is False
        assert "不在草稿里" in bad["reason"]


def test_ac6_no_source_table_configured(client):
    eid = client.post(
        "/api/v1/events",
        json={"code": "EVT-NOSYNC", "name": "无来源表", "day_dates": ["2026-03-02"]},
    ).json()["id"]
    r = client.post(f"/api/v1/events/{eid}/sync/feishu", json={})
    assert r.status_code == 400
    assert r.json()["error"] == "sync_table_required"


def test_ac6_default_source_table_from_env(factory, monkeypatch):
    """活动上没配来源表时，回退到环境变量里的缺省来源表（FEISHU_SOURCE_TABLE）。"""
    import dataclasses

    from app import services as svc

    monkeypatch.setattr(
        svc, "SETTINGS", dataclasses.replace(svc.SETTINGS, feishu_source_table="tbl_demo_agenda_2026")
    )
    with factory() as db:
        from app import seed as seed_mod

        ev = seed_mod.build_demo(db, event_code="EVT-ENV-TABLE")
        ev.feishu_table_id = None
        db.commit()

        run = services.sync_feishu(db, ev, RecordedFeishuAdapter())
        db.commit()
        assert run["source_table"] == "tbl_demo_agenda_2026"
        assert run["total"] == 5 and run["synced"] == 4


def test_ac6_recorded_adapter_is_independent_of_process_state():
    """录制适配器：已失败过的记录重试不再制造故障，与进程是否重启无关。"""
    first = RecordedFeishuAdapter()
    result = first.fetch("tbl_demo_agenda_2026")
    assert len(result.errors) == 1 and result.errors[0].record_id == "rec004"
    assert len(result.rows) == 4

    again = RecordedFeishuAdapter(already_failed=["rec004"])
    retried = again.fetch("tbl_demo_agenda_2026")
    assert retried.errors == []
    assert len(retried.rows) == 5


def _sync_with(client, eid, adapter):
    """把主入口里的 build_adapter 换成一个给定适配器，跑一次真实 HTTP 同步。"""
    from app import main as app_main

    real = app_main.build_adapter
    app_main.build_adapter = lambda *a, **k: adapter
    try:
        return client.post(f"/api/v1/events/{eid}/sync/feishu", json={})
    finally:
        app_main.build_adapter = real


def test_ac6_failed_row_does_not_half_apply_fields(seeded):
    """失败的记录不能在草稿上留半截改动：场区合法、时间不合法时，场区也不许改。

    这条是验收 6「同步失败时保留原草稿」的边界：引擎以前是边算边改，场区先落库、
    时间校验再抛错，失败记录会悄悄把场区换掉。顺带覆盖来源表人工填错日期/时间：
    坏记录只进失败清单，不能抛 500 把同一批里的好记录一起回滚。
    """
    client, eid = seeded
    before = [s for s in draft(client, eid)["sessions"] if s["code"] == "S-D2-02"][0]
    before_bad_date = [s for s in draft(client, eid)["sessions"] if s["code"] == "S-D3-02"][0]

    class BadRow:
        def fetch(self, table_id):
            return FetchResult(
                rows=[
                    SourceRow(
                        record_id="rec-bad",
                        session_code="S-D2-02",
                        date="2026-03-04",      # 日期合法
                        start="16:00",
                        end="15:00",            # 结束早于开始 -> 该条失败
                        area_name="工作坊区",   # 场区合法，但不应生效
                        topic="不该被写进来的标题",
                    ),
                    SourceRow(
                        record_id="rec-bad-date",
                        session_code="S-D3-02",
                        date="2026/03/04",      # 日期写法不合法 -> 该条失败
                        topic="坏日期也不该写进来",
                    ),
                    SourceRow(
                        record_id="rec-good",
                        session_code="S-D1-01",
                        topic="同一批里的好行",
                    ),
                ]
            )

    r = _sync_with(client, eid, BadRow())
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["failed"] == 2
    failures = {f["record_id"]: f for f in run["failures"]}
    assert failures["rec-bad"]["retryable"] is False
    assert "结束时间早于开始时间" in failures["rec-bad"]["reason"]
    assert failures["rec-bad-date"]["retryable"] is False
    assert "日期" in failures["rec-bad-date"]["reason"]
    assert "2026/03/04" in failures["rec-bad-date"]["reason"]

    after = [s for s in draft(client, eid)["sessions"] if s["code"] == "S-D2-02"][0]
    assert after["date"] == before["date"] == "2026-03-03"
    assert after["area_name"] == before["area_name"] == "主会场"
    assert after["topic"] == before["topic"]
    assert after["time_range_local"] == before["time_range_local"]
    after_bad_date = [s for s in draft(client, eid)["sessions"] if s["code"] == "S-D3-02"][0]
    assert after_bad_date == before_bad_date
    # 同批里的好记录照常落草稿：坏记录不拖垮整批
    assert [s for s in draft(client, eid)["sessions"] if s["code"] == "S-D1-01"][0]["topic"] == "同一批里的好行"


def test_ac6_retry_failing_again_counts_one_attempt(factory):
    """重试又失败时 attempts 只加 1（不能一边累加一边再累加一次）。"""
    with factory() as db:
        from app import seed as seed_mod

        ev = seed_mod.build_demo(db, event_code="EVT-RETRY-AGAIN")
        db.commit()

        class AlwaysFails:
            def fetch(self, table_id):
                return FetchResult(
                    errors=[FeishuRecordError("rec004", "S-D2-01", "读取超时（一直失败）")]
                )

        run = services.sync_feishu(db, ev, AlwaysFails())
        db.commit()
        assert run["failed"] == 1
        assert run["failures"][0]["attempts"] == 1

        again = services.retry_sync(
            db, ev, run["run_id"], lambda **kw: AlwaysFails()
        )
        db.commit()
        assert again["retried"] == 1
        assert again["status"] == "partial"
        assert again["failures"][0]["attempts"] == 2
        assert again["failures"][0]["resolved"] is False
