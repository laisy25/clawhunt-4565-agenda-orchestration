"""验收 7：桌面端构建产物与截图证据存在，且后端能把它们挂到 /ui 下。

这不是代替人工看页面，只是保证交付物里确实有可打开的桌面端与截图，
评审打开 /ui/ 就能看到总议程、逐日页、分区时间轴、嘉宾与档案四个页面。
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SHOTS = REPO / "evidence" / "screenshots"
MANIFEST = SHOTS / "manifest.json"


def test_ac7_desktop_bundle_and_screenshots_exist():
    index = REPO / "frontend" / "dist" / "index.html"
    assert index.exists(), "缺少桌面端构建产物 frontend/dist/index.html"
    html = index.read_text(encoding="utf-8")
    assert "assets/" in html and "root" in html
    assets = list((REPO / "frontend" / "dist" / "assets").glob("*.js"))
    assert assets and all(a.stat().st_size > 1000 for a in assets)

    shots = sorted((REPO / "evidence" / "screenshots").glob("*.png"))
    names = [p.name for p in shots]
    for expected in (
        "01-agenda-all.png",
        "02-day-page.png",
        "03-timeline.png",
        "04-guests.png",
    ):
        assert expected in names, f"缺少截图 {expected}"
    assert all(p.stat().st_size > 20000 for p in shots)


def test_ac7_backend_serves_ui_mount(client):
    if not (REPO / "frontend" / "dist" / "index.html").exists():
        pytest.skip("未构建桌面端，跳过 /ui 挂载检查")
    r = client.get("/ui/index.html")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def _png_size(path: Path) -> tuple[int, int]:
    """直接读 PNG 的 IHDR，不依赖 Pillow：宽高是字节里的事实。"""
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} 不是 PNG"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def test_ac7_screenshot_manifest_binds_page_draft_and_validate(seeded):
    """截图不是「有个 png 就算」：把截图 / 打包产物 / 草稿接口 / 校验接口绑在一起。

    任一处漂移都会失败并指出是哪张图、哪个字段：
    - 截图被换过 -> sha256 不符；尺寸不符 -> IHDR 打脸；
    - 截图拍的是旧数据 -> 声明的编号不在此刻草稿里；
    - 页面不对 -> 声明的页面标题在打包产物里找不到；
    - 校验面板数字与接口不一致 -> stats 断言失败。
    """
    client, event_id = seeded
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    draft = client.get(f"/api/v1/events/{event_id}/agenda/draft").json()
    validation = client.post(f"/api/v1/events/{event_id}/agenda/validate").json()
    guests = client.get(f"/api/v1/events/{event_id}/guests").json()
    guest_names = {g["display_name"] for g in (guests if isinstance(guests, list) else guests["guests"])}

    assert manifest["event_code"] == draft["event"]["code"] == "EVT-DEMO-2026"
    assert manifest["timezone"] == draft["event"]["timezone"]
    assert manifest["day_dates"] == draft["event"]["day_dates"]

    # 校验面板上的四组数字必须等于接口此刻的真实返回
    panel, stats = manifest["panel"], validation["stats"]
    for key in ("sessions", "areas", "guests", "blocking", "advisory", "missing_display"):
        assert panel[key] == stats[key], f"面板 {key}={panel[key]} 与接口 {stats[key]} 不一致"
    assert panel["sessions"] == len(draft["sessions"])
    assert panel["missing_display"] == len(validation["guest_display_warnings"])

    codes = {s["code"] for s in draft["sessions"]}
    bundle = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in (REPO / "frontend" / "dist" / "assets").glob("*.js")
    )

    assert [s["tab"] for s in manifest["shots"]] == ["all", "day", "timeline", "guests"]
    seen_codes: set[str] = set()
    for shot in manifest["shots"]:
        path = SHOTS / shot["file"]
        assert path.exists(), f"缺截图 {shot['file']}"
        assert _png_size(path) == (shot["width"], shot["height"]), f"{shot['file']} 尺寸与声明不符"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == shot["sha256"], f"{shot['file']} 已被替换"
        assert shot["page_title"] in bundle, f"{shot['file']} 声称的页面「{shot['page_title']}」不在打包产物里"
        assert set(shot["session_codes"]) <= codes, f"{shot['file']} 出现草稿里没有的编号"
        assert set(shot["guest_names"]) <= guest_names, f"{shot['file']} 出现草稿里没有的嘉宾"
        if "day" in shot:
            assert shot["day"] in draft["event"]["day_dates"]
        seen_codes |= set(shot["session_codes"])

    # 四张合起来覆盖草稿里的全部环节；嘉宾页必须拍到缺展示信息那一位
    assert seen_codes == codes
    missing = [w["name"] for w in validation["guest_display_warnings"]]
    assert missing and set(missing) <= set(manifest["shots"][3]["guest_names"])
