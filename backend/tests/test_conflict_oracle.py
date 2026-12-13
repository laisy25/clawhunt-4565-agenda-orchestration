"""冲突判定的标准答案对照：随机议程 + 独立暴力枚举。

引擎按场区/嘉宾分组后两两比较（app/conflicts.py）；本用例不读它的实现细节，
用另一套写法（全组合 + 半开区间代数 + 计数分类）先算出「哪些环节对必然阻断」，
再与 POST /agenda/validate 的结果逐对比较。随机种子固定，失败可原样复现：

    python -m pytest -q tests/test_conflict_oracle.py

任何一条对不上都会打印 case 号、引擎结果与标准答案，便于定位是引擎漏报还是多重报。
"""
from __future__ import annotations

import itertools
import random
from collections import Counter

import pytest

from .conftest import make_area, make_event, make_guest, make_session, validate

SEED = 20261212
CASES = 48
BLOCKING_KINDS = ("exclusive_area_overlap", "guest_double_booking")
DAY = "2026-03-03"
OPEN, CLOSE = 9 * 60, 18 * 60


def _hhmm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _expected(sessions, exclusive_of) -> Counter:
    """标准答案：不查库、不看引擎代码，只按验收口径算。

    sessions: [(id, area_id, start_min, end_min, [guest_id])]
    - 独占场区里时间重叠 -> 一对一条 exclusive_area_overlap；
    - 同一嘉宾的两个环节时间重叠 -> 每个共同嘉宾各一条 guest_double_booking；
    - 半开区间 [start, end)：首尾相接（a.end == b.start）不算重叠。
    """
    out: Counter = Counter()
    for a, b in itertools.combinations(sessions, 2):
        overlap = a[2] < b[3] and b[2] < a[3]
        if not overlap:
            continue
        pair = frozenset((a[0], b[0]))
        if a[1] == b[1] and exclusive_of[a[1]]:
            out[("exclusive_area_overlap", pair)] += 1
        for guest in set(a[4]) & set(b[4]):
            out[("guest_double_booking", guest, pair)] += 1
    return out


@pytest.mark.parametrize("case", range(CASES))
def test_conflicts_match_bruteforce_oracle(client, case):
    rnd = random.Random(SEED + case)
    eid = make_event(client, code=f"ORACLE-{case:03d}", days=(DAY,))

    exclusive_of: dict[str, bool] = {}
    area_ids = []
    for name, exclusive in (("主会场", True), ("工作坊区", False), ("展区", rnd.choice([True, False]))):
        aid = make_area(client, eid, name, exclusive=exclusive)
        area_ids.append(aid)
        exclusive_of[aid] = exclusive

    guest_ids = [
        make_guest(
            client,
            eid,
            display_name=f"嘉宾{i}",
            job_title="总监",
            organization=f"机构{i}",
            photo_version="v1",
        )
        for i in range(2)
    ]

    rows = []
    for k in range(rnd.randint(2, 5)):
        start = rnd.randrange(OPEN, CLOSE - 90, 15)
        end = min(start + rnd.choice([15, 30, 45, 60, 90]), CLOSE)
        aid = rnd.choice(area_ids)
        picked = [g for g in guest_ids if rnd.random() < 0.55]
        sid = make_session(client, eid, f"S-{k}", DAY, _hhmm(start), _hhmm(end), aid, f"环节{k}", picked)
        rows.append((sid, aid, start, end, picked))

    expected = _expected(rows, exclusive_of)
    result = validate(client, eid)

    got: Counter = Counter()
    for c in result["conflicts"]:
        if c["kind"] not in BLOCKING_KINDS:
            continue
        pair = frozenset(c["session_ids"])
        if c["kind"] == "guest_double_booking":
            got[("guest_double_booking", c["guest_id"], pair)] += 1
        else:
            got[("exclusive_area_overlap", pair)] += 1

    assert got == expected, (
        f"case {case} 与标准答案不一致\n"
        f"  引擎: {sorted(got.items(), key=repr)}\n"
        f"  标准答案: {sorted(expected.items(), key=repr)}"
    )
    assert result["publishable"] is (not expected)
    assert result["stats"]["blocking"] == sum(expected.values())
