"""WP-3 — 객체 기준 조회(S5-T8 · QY6 · 검수 W-7 · 코디 W-9 · W-1 (가)) — 가짜 셋 · 켠 상태 명시."""

from __future__ import annotations

import asyncio

from clinic_chat.consult import plan
from clinic_chat.walk.calls import Entry, plan_calls
from tests.state_fixture import state_hub
from tests.v04_fixture import view

SAFETY = ("adverse", "adverse_detail", "contraindication", "avoid")


def _qs(row: dict) -> list[dict]:
    return row["consult"]["queries"]

def test_w9_wishes_only_turn_makes_no_query():
    obj = view([], 1)  # SPEC-013 — 바람(wishes) 칸 없음 · 빈 주제 보기는 조회 0
    hub = state_hub()

    async def go():
        r = plan.Reader(hub.client(page_limit=50), {}, [], [])
        await plan.run(obj, r)
        return r
    r = asyncio.run(go())
    assert r.queries == [] and hub.requests == []


def test_w7_query_key_equals_walk_call_key():
    """부위 거르개 값은 걷기와 같은 꼴(이름 글자) — `plan` 의 `Call.key()` 가 걷기의 것과 같다."""
    obj = view([("concern", "ZZC-9"), ("site", "ZZS-9")], 1)
    ents = [Entry("concern", "ZZC-9", "가짜팔자", "target", span="가짜팔자", start=0),
            Entry("site", "ZZS-9", "가짜팔자", "target", span="가짜팔자", start=0)]
    walk_keys = {c.key() for c in plan_calls(ents, ["indication"]) if c.tool == "concern_candidates"}
    assert {c.key() for c in plan.qy1_calls(obj, ["가짜팔자"])} == walk_keys


def test_w1_site_only_gives_concern_options():
    """QY7 → 0.4 QS6 — 선택지 = `concern_site` 로 묶인 고민(먼저) ∪ `facets(site, indication)` 행의 고민 · 같은 고민 한 번."""
    obj = view([("site", "ZZS-1")], 1)
    hub = state_hub()

    async def bound(code):
        return [{"table": "concern", "code": c, "name": "", "layer": "", "holder": "", "rank": -1, "first": 0,
                 "gids": [], "rows": 0} for c in ("ZZC-3", "ZZC-1")]

    async def go():
        r = plan.Reader(hub.client(page_limit=50), {}, [], [])
        return await plan.run(obj, r, site_options=bound), r
    p, r = asyncio.run(go())
    assert [q["rule"] for q in r.queries] == ["QY7"]
    assert [o["code"] for o in p.options["site:ZZS-1"]] == ["ZZC-3", "ZZC-1"]


def test_concern_options_layer_order():
    rows = [{"concern_code": "C9", "concern_name": "x", "gid": "g1",
             "layer": {"role": "물려받음", "holder": {"holder_table": "modality", "holder_name": "m"}}},
            {"concern_code": "C1", "concern_name": "y", "gid": "g2",
             "layer": {"role": "물려받음", "holder": {"holder_table": "procedure_case", "holder_name": "k"}}},
            {"concern_code": "C5", "concern_name": "z", "gid": "g3", "layer": {"role": "자기", "holder": {}}},
            {"concern_code": "C9", "concern_name": "x", "gid": "g4",
             "layer": {"role": "물려받음", "holder": {"holder_table": "procedure", "holder_name": "p"}}}]
    out = plan.concern_options(rows)
    assert [o["code"] for o in out] == ["C5", "C1", "C9"] and out[2]["holder"] == "p" and out[2]["rows"] == 2
