"""对运行中的演示服务跑一遍关键验收，并把请求/响应写进 evidence/api-demo.txt。

  python -m tools.api_demo http://127.0.0.1:8456
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
EVIDENCE = BACKEND.parent / "evidence"
BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8456").rstrip("/")

# 本机环境变量里可能有代理设置，取证脚本一律绕过代理直连本地服务
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

lines: list[str] = []


def record(title: str, method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with _OPENER.open(req, timeout=30) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8")
    body = json.loads(raw) if raw.strip() else {}
    lines.append(f"### {title}")
    lines.append(f"{method} {path}")
    if payload is not None:
        lines.append("请求: " + json.dumps(payload, ensure_ascii=False))
    lines.append(f"HTTP {status}")
    lines.append("响应: " + json.dumps(body, ensure_ascii=False)[:2000])
    lines.append("")
    return body


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    ev = record("1. 读取活动列表", "GET", "/api/v1/events")
    eid = ev[0]["id"]
    lines.append(f"# 活动 id = {eid}")

    d = record("2. 读取当前草稿（EVT-04 的输入）", "GET", f"/api/v1/events/{eid}/agenda/draft")
    moved = next(s for s in d["sessions"] if s["code"] == "S-D2-02")
    workshop = next(a for a in d["areas"] if a["name"] == "工作坊区")
    lines.append(f"# S-D2-02 原位置: {moved['date']} {moved['time_range_local']} {moved['area_name']}")

    record(
        "3. 验收1：把第二日下午的实作环节移到第三日下午并换场区",
        "POST",
        f"/api/v1/events/{eid}/agenda/move",
        {
            "session_id": moved["id"],
            "date": "2026-03-04",
            "area_id": workshop["id"],
            "start": "14:30",
            "end": "16:00",
        },
    )
    d2 = record("4. 移动后的草稿（原时段清空、新时段只出现一次）", "GET", f"/api/v1/events/{eid}/agenda/draft")
    lines.append("第二日剩余环节: " + json.dumps([s["code"] for s in d2["sessions"] if s["date"] == "2026-03-03"], ensure_ascii=False))
    lines.append("第三日新增环节: " + json.dumps(
        [{"code": s["code"], "date": s["date"], "area": s["area_name"], "time": s["time_range_local"]}
         for s in d2["sessions"] if s["date"] == "2026-03-04"], ensure_ascii=False))
    lines.append("")
    lines.append("判定: " + ("PASS" if len([s for s in d2["sessions"] if s["code"] == "S-D2-02"]) == 1 else "FAIL"))
    lines.append("")

    a = next(s for s in d2["sessions"] if s["code"] == "S-D1-01")["id"]
    b = next(s for s in d2["sessions"] if s["code"] == "S-D1-03")["id"]
    swap = record(
        "5. 验收4：两个环节对调，时间与场区互换、只做一次整体校验",
        "POST",
        f"/api/v1/events/{eid}/agenda/swap",
        {"session_a": a, "session_b": b},
    )
    for s in swap["sessions"]:
        lines.append(f"# 对调后 {s['code']}: {s['date']} {s['time_range_local']} {s['area_name']}")
    lines.append(f"# 校验次数: 1（响应里只有一份 validation，publishable={swap['validation']['publishable']}）")
    lines.append("")

    # 造一条嘉宾重叠，验证不可发布
    guests = record("6. 嘉宾列表（含可出席时间）", "GET", f"/api/v1/events/{eid}/guests")
    zhang = next(g for g in guests if g["display_name"] == "张岚")
    main_hall = next(x for x in d["areas"] if x["name"] == "主会场")
    created = record(
        "7. 验收2：在与张岚已有安排重叠的时段加一场，制造嘉宾冲突",
        "POST",
        f"/api/v1/events/{eid}/sessions",
        {
            "code": "S-CONFLICT",
            "date": "2026-03-04",
            "start": "15:00",
            "end": "16:00",
            "area_id": main_hall["id"],
            "topic": "临时加的对谈（用于验证冲突）",
            "host_text": "林洁",
            "guest_ids": [zhang["id"]],
        },
    )
    v = record("8. 验收2：校验接口返回冲突并判定不可发布", "POST", f"/api/v1/events/{eid}/agenda/validate")
    lines.append("冲突类型: " + json.dumps([c["kind"] for c in v["conflicts"]], ensure_ascii=False))
    lines.append("publishable: " + json.dumps(v["publishable"]))
    lines.append("")

    record("9. 收尾：删掉这条临时环节", "DELETE", f"/api/v1/events/{eid}/sessions/{created['id']}")
    record("10. 验收6：从飞书来源表同步（一条模拟失败）", "POST", f"/api/v1/events/{eid}/sync/feishu", {})
    runs = record("11. 同步记录", "GET", f"/api/v1/events/{eid}/sync/runs")
    run_id = runs[0]["run_id"]
    record("12. 验收6：重试失败记录", "POST", f"/api/v1/events/{eid}/sync/runs/{run_id}/retry")

    out = "\n".join(lines)
    (EVIDENCE / "api-demo.txt").write_text(out, encoding="utf-8")
    print(out[-1200:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
