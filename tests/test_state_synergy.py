"""WP-5 — 시너지 먼저 · 같은 날 제약 표지(S5-T11 · T21 · U5-2 ~ U5-5) — 가짜 셋 · 켠 상태 명시."""

from __future__ import annotations

import json

import pytest

from clinic_chat.consult import synergy
from tests.state_fixture import Run, jev
from tests.v04_fixture import out, set_map

# 0.4(검수 C-3) — 켠 턴의 입구 = 가짜 이해 출력(이번 말 낱말 → 출력 · 기대값은 그대로 — QS5 · CP5)
# SPEC-013 — 1차가 이번 말까지 반영한 주제 목록 전체를 낸다(앞 말 값을 같이 냄)
UMAP = {"가짜윗고민": out([("concern", "ZZC-2"), ("product", "ZZR-1")], kinds=["indication"]),
        "가짜고민": out([("concern", "ZZC-1"), ("product", "ZZR-1")], kinds=["indication"]),
        "가짜시술": out([("concern", "ZZC-1"), ("product", "ZZR-1"), ("procedure", "ZZP-1")], kinds=["overview"]),
        "가짜제품": out([("product", "ZZR-1")], kinds=["overview"]), "*": out([])}


def _run(tmp_path, fake_cli, **kw):
    set_map(fake_cli[1], UMAP)
    return Run(tmp_path, fake_cli, **kw)



def _two_turns(r: Run) -> tuple[dict, dict]:
    row1, _, _ = r.turn("가짜제품 받고 싶어요")
    row2, kinds, _ = r.turn("가짜고민 때문에요")
    return row1, row2


@pytest.fixture
def run(tmp_path, fake_cli):
    r = _run(tmp_path, fake_cli, noul=jev({"가짜제품": 0.9}, kinds={"overview": 0.9}))
    yield r
    r.close()


def _syn_lines(row: dict) -> list[dict]:
    out = []
    for ln in row["llm_user_message"].splitlines():
        if ln.startswith("{") and '"synergy": true' in ln:
            out.append(json.loads(ln))
    return out

def test_partner_side_and_inside():
    row = {"from_table": "modality", "from_code": "M1", "from_name": "a", "to_table": "product", "to_code": "P1",
           "to_name": "b", "a_side": "to"}
    assert synergy.partner(row, "product:P1") == ("modality", "M1", "a")
    p = {"table": "product", "code": "P9", "reach": {"procedures": ["X"], "modalities": []}}
    assert synergy.inside(p, {"X"}, set()) and not synergy.inside(p, set(), {"X"})
