"""SPEC-012 고침 4 — after3 하락 셋 · S08 T3(받아도 되나 = 안전 물음 원칙 · 명동점 이름 out 거둠 · 계열 주제 케이스 = 같은 말 ·
진료항목 줄 매핑 제품). 외부 호출 0."""

from __future__ import annotations

import json
from types import SimpleNamespace

from clinic_chat.consult import kos_block as kb
from clinic_chat.consult import turn as turn_mod
from clinic_chat.consult import understand as und
from clinic_chat.consult import verify as vf

PROMPT = json.loads(open("prompts/consult.json", encoding="utf-8").read())


def _rule(prefix: str) -> str:
    return next(r for r in PROMPT["pick"]["rules"] if r.startswith(prefix))


# ---------- 1. S10 T1 「맞아도돼 ?」 = 안전 물음(원칙 · 판단은 1차 소넷) ----------

# ---------- 2. S06 T4 명동점 이름이면 out 거둠(데이터) ----------


def _kos_names(*names):
    items = [{"kos_item_code": f"I{i}", "kos_item_name": n} for i, n in enumerate(names)]
    return SimpleNamespace(items=items, groups=[], sort_codes=lambda xs: sorted(xs))


class _t:  # SPEC-013 D5 — `turn._clear_out_named` → `verify.clear_out_named`(받기 단계)
    def __init__(self, kos):
        self.kos = kos

    def _clear_out_named(self, a):
        vf.clear_out_named(a, self.kos)

# ---------- 3. S10 T2 주제 시술 칸 = 계열일 때 케이스 = 같은 말 ----------


class _Det:
    def __init__(self, sets, fail=False):
        self.sets, self.fail = sets, fail

    async def modality(self, code):
        if self.fail:
            raise RuntimeError("hub")
        return self.sets.get(code, set())


MOD_TOPIC = {"items": ["J1", "J2", "K1"],
             "conditions": {"procedure": [{"table": "modality", "code": "M1", "name": "보톡스"}],
                            "site": [{"table": "site", "code": "S-JAW", "name": "턱"}]}}


# ---------- 4. S08 T3 진료항목 줄에 매핑 제품 ----------


def test_item_line_has_mapped_products():
    kos = SimpleNamespace(
        item={"KR": {"kos_item_name": "턱보톡스(국산)", "kos_medicine": "보톡스",
                     "hub": {"products": [{"code": "PRD-022", "name": "하이톡스"}], "procedure_codes": ["PRC-001"]}}},
        covers_of={}, option_product={}, option={})
    line = kb.item_line(kos, "KR")
    assert line["medicine"] == "보톡스" and line["products"] == ["하이톡스"]


# ---------- 고침 5(코디 ① ~ ③) ----------

from tests.state_fixture import Run  # noqa: E402
from tests.test_v04_turn import understand_calls  # noqa: E402
from tests.v04_fixture import out, set_seq  # noqa: E402


def test_understand_json_broken_retried_once_ok(tmp_path, fake_cli):
    """① 1차 출력 JSON 이 깨지면 같은 입력으로 한 번 다시 부른다 — 둘째가 맞으면 그 턴은 정상(장부 retry · 토큰 두 호출 합)."""
    r = Run(tmp_path, fake_cli)
    try:
        set_seq(fake_cli[1], [out(raw='{"memo":{},"}'), out([("product", "ZZR-1")], kinds=["overview"])])
        row, kinds, _ = r.turn("가짜고민 시술")
        u = row["consult"]["understand"]
        assert u["error"] is None and u["retry"]["kind"] == "json" and u["retry"]["ok"] is True
        assert u["retry"]["first_raw"].startswith('{"memo"') and len(understand_calls(r.log)) == 2
        assert "done" in kinds  # WP-7 — 리스트 이벤트 없음
    finally:
        r.close()


def test_usage_sum():
    assert und._usage_sum({"input_tokens": 3, "output_tokens": None}, {"input_tokens": 4, "output_tokens": 2}) == {
        "input_tokens": 7, "output_tokens": 2}


class _PDet:
    def __init__(self, sets, fail=False):
        self.sets, self.fail = sets, fail

    async def product(self, code):
        if self.fail:
            raise RuntimeError("hub")
        return self.sets.get(code, set())


def _pturn(q):
    t = turn_mod.Consult.__new__(turn_mod.Consult)
    t.question = q
    items = {("product", "P-THM"): SimpleNamespace(name="써마지"), ("product", "P-THMF"): SimpleNamespace(name="써마지FLX"),
             ("procedure", "R-RF"): SimpleNamespace(name="고주파")}
    t.el = SimpleNamespace(items=items, name=lambda tb, c: items[(tb, c)].name if (tb, c) in items else "")
    return t


P_KOS = SimpleNamespace(item={"T1": {"hub": {"procedure_codes": ["R-RF"]}}, "T2": {"hub": {"procedure_codes": ["R-RF"]}}})
EYE = {"table": "site", "code": "S-EYE", "sure": True}
RF = {"table": "procedure", "code": "R-RF", "sure": False}


