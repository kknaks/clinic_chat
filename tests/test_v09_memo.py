"""WP-5 — 1차 = 상담사 · 메모 = 상품 · 시술 · 부위 세 칸 이름 · 앱은 데이터만(이름 풀이 · 셈 · 0 이면 앞 목록 + 까닭).

외부 호출 0(손으로 만든 gold 목록 · 장난감 셈 · 장부 줄).
"""

from __future__ import annotations

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from clinic_chat.consult import entry_list as el_mod
from clinic_chat.consult import memo as mm
from clinic_chat.consult import understand as und
from clinic_chat.consult import verify as vf
from tests.test_v04_prompt import PROMPT

PICK = json.loads(PROMPT.read_text(encoding="utf-8"))["pick"]


def _row(t, c, name, text=None):
    return {"entity_table": t, "entity_code": c, "entity_name": name, "text": text or name}


EL = el_mod.build([
    _row("modality", "MOD-1", "보톡스"), _row("procedure", "PRC-1", "보톡스"), _row("product", "PRD-1", "보톡스"),
    _row("procedure", "PRC-2", "울쎄라"), _row("procedure", "PRC-2", "울쎄라", "울쎄라리프팅"),
    _row("product", "PRD-2", "하이 톡스"), _row("site", "SITE-051", "볼"), _row("site", "SITE-007", "얼굴"),
    _row("concern", "CON-1", "볼처짐"),
], "g-test", aliases=True)

KOS = SimpleNamespace(
    items=[{"kos_item_code": "K-1", "kos_item_name": "울쎄라피 프라임",
            "hub": {"procedure_codes": ["PRC-2"]}}],
    groups=[{"kos_procedure": "울쎄라피", "items": ["K-1"]}],
    item={"K-1": {"kos_item_code": "K-1", "kos_item_name": "울쎄라피 프라임", "hub": {"procedure_codes": ["PRC-2"]}}},
    sort_codes=lambda cs: sorted(cs),
)


def _acc(memo=None, about=None, question="", out=False, prev=None, kos=KOS):
    parsed = {"memo": memo or {}, "ask": {"about": about or [], "question": question}, "out": out}
    return vf.accept(parsed, EL, prev=prev, kos=kos)


# ---------- 프롬프트 ----------


def test_pick_rules_counselor_only_within_10_lines():
    rules = PICK["rules"]
    assert len(rules) <= 10 and PICK["version"] == "1.1.0-draft"
    text = "\n".join(rules)
    out = json.loads(rules[1].split(":", 1)[1].strip())  # 출력 꼴
    assert set(out) == {"memo", "ask", "cart", "out"} and set(out["memo"]) == {"product", "procedure", "site", "concern"}
    assert set(out["ask"]) == {"about", "site", "concern", "question"} and out["out"] is False  # WP-6
    # 규칙 계산 0 — 셈 방법 · 코드 고르기 · 가져오기 매개변수 · kinds 갈래 · 말 꼴 갈래 · 예시
    for gone in ("table:code", "fetch", "kinds", "scope", "lineup", "subjects", "topics", "current", "(가)", "「"):
        assert gone not in text, gone
    assert "상담사" in rules[0] and "추천" in rules[0] and "가격" in rules[0]


def test_system_text_names_only_no_codes():
    t = und.system_text(PICK, EL)
    assert "울쎄라 (= 울쎄라리프팅)" in t and "## 시술" in t
    assert not re.search(r"(MOD|PRC|PRD|SITE|CON)-\d", t)


# ---------- 이름 풀이(데이터) ----------


def test_names_resolve_gold_alias_spaces_and_widest():
    a = _acc({"procedure": ["보톡스", "울쎄라리프팅"], "product": ["하이톡스"], "site": ["볼"]})
    c = a.conditions
    assert [(v["table"], v["code"]) for v in c["procedure"]] == [("modality", "MOD-1"), ("procedure", "PRC-2")]  # D3 · 별칭
    assert [(v["table"], v["code"]) for v in c["product"]] == [("product", "PRD-2")]  # 공백 지운 이름(R1)
    assert [v["code"] for v in c["site"]] == ["SITE-051"] and a.unresolved == []


def test_product_slot_name_goes_to_slot_of_its_table():
    a = _acc({"product": ["보톡스"]})  # 같은 이름의 가장 넓은 값 = 계열 → 시술 칸(표가 정함)
    assert a.conditions["product"] == [] and a.conditions["procedure"][0]["code"] == "MOD-1"


def test_branch_name_when_not_in_gold_and_unresolved_recorded(monkeypatch):
    from clinic_chat.consult import detect as dt

    def hits(kos, text):
        k = vf.norm(text)
        return [SimpleNamespace(name="울쎄라피 프라임", items=["K-1"])] if k == vf.norm("울쎄라피 프라임") else []

    monkeypatch.setattr(dt, "name_hits", hits)
    a = _acc({"procedure": ["울쎄라피 프라임", "니들rf"], "site": ["이마"]})
    assert a.conditions["procedure"] == [{"table": "name", "code": "울쎄라피 프라임", "name": "울쎄라피 프라임",
                                          "items": ["K-1"]}]
    assert a.unresolved == [{"slot": "procedure", "name": "니들rf"}, {"slot": "site", "name": "이마"}]
    assert a.targets == [{"table": "procedure", "code": "PRC-2", "name": "울쎄라"}]  # 명동점 이름 → 허브 시술(매핑)


def test_code_form_still_accepted_and_dedup():
    a = _acc({"procedure": ["procedure:PRC-2", "울쎄라"]})
    assert [v["code"] for v in a.conditions["procedure"]] == ["PRC-2"]


def test_targets_about_else_memo():
    a = _acc({"procedure": ["울쎄라"], "site": ["볼"]}, about=["볼처짐"])
    assert a.targets == [{"table": "concern", "code": "CON-1", "name": "볼처짐"}]  # about 은 표를 가리지 않음
    b = _acc({"procedure": ["울쎄라"], "site": ["볼"]})
    assert [t["code"] for t in b.targets] == ["PRC-2"]  # about 이 비면 메모 시술 · 제품(부위는 따로 2차 입구)


def test_talk_only_when_memo_same_and_nothing_asked():
    prev = {**mm.empty(), "procedure": ["울쎄라"], "conditions": _acc({"procedure": ["울쎄라"]}).conditions}
    assert _acc({"procedure": ["울쎄라"]}, prev=prev).turn_kind == "talk"
    assert _acc({"procedure": ["울쎄라"]}, prev=prev, question="가격은?").turn_kind == "new"
    assert _acc({"procedure": ["울쎄라"]}, prev=prev, about=["울쎄라"]).turn_kind == "new"
    assert _acc({"procedure": ["울쎄라"], "site": ["볼"]}, prev=prev).turn_kind == "new"
    assert _acc({}, prev=None, out=True).out is True


def test_parse_shape():
    assert vf.parse('{"memo":{"site":["볼"]},"ask":{"about":[]},"out":false}')["memo"]["site"] == ["볼"]
    with pytest.raises(vf.UnderstandJSONError):
        vf.parse('{"topics":[],"current":"t1"}')


# ---------- 셈 · 0 ----------

TOY = {"PRC-2": {"K-1", "K-2"}, "PRD-9": set(), "SITE-051": {"K-1"}}


async def _toy(c):
    """장난감 셈 — 시술 ∪ 제품 은 한 고르기 · 부위와는 교집합."""
    def u(slots):
        return set().union(*[TOY.get(v["code"], set()) for s in slots for v in c.get(s) or []])
    sets = ([u(mm.PICK)] if any(c.get(s) for s in mm.PICK) else []) + ([u(("site",))] if c.get("site") else [])
    return sorted(set.intersection(*sets)) if sets else []


def _c(**kw):
    c = {s: [] for s in mm.COND_SLOTS}
    for s, codes in kw.items():
        c[s] = [{"table": s, "code": x, "name": x} for x in codes]
    return c


def test_count_zero_held_and_zero_values():
    codes, z = asyncio.run(mm.count(_c(procedure=["PRC-2"], site=["SITE-051"]), _toy))
    assert codes == ["K-1"] and z is None
    codes, z = asyncio.run(mm.count(_c(product=["PRD-9"]), _toy))
    assert codes == [] and z == {"values": [{"table": "product", "code": "PRD-9", "name": "PRD-9"}], "held": True}
    codes, z = asyncio.run(mm.count(_c(procedure=["PRC-2"], product=["PRD-9"]), _toy))
    assert codes == ["K-1", "K-2"] and z == {"values": [{"table": "product", "code": "PRD-9", "name": "PRD-9"}],
                                             "held": False}
    assert asyncio.run(mm.count(_c(), _toy)) == ([], None)


# ---------- 장부 · 보기 ----------


def test_last_memo_skips_error_rows_and_view_has_no_concerns():
    m = {**mm.empty(), "procedure": ["울쎄라"], "conditions": _c(procedure=["PRC-2"], site=["SITE-051"]),
         "items": ["K-1"]}
    turns = [{"turn": 1, "error": None, "consult": {"memo": m}},
             {"turn": 2, "error": {"kind": "hub"}, "consult": {"memo": mm.empty()}}]
    got = mm.last(turns)
    assert got["items"] == ["K-1"] and got["procedure"] == ["울쎄라"]
    assert mm.last([]) == mm.empty()
    v = mm.view(got, [], None)
    assert v["concerns"] == [] and v["focus"] is None and [x["code"] for x in v["subjects"]] == ["PRC-2"]
    assert [x["code"] for x in v["sites"]] == ["SITE-051"]


def test_answered_and_changed_are_data():
    c0, c1 = _c(procedure=["PRC-2"]), _c(procedure=["PRC-2"], site=["SITE-051"])
    new = mm.new_values(c0, c1)
    assert new == {"site:SITE-051"}
    assert mm.answered({"options": [{"table": "site", "code": "SITE-051"}]}, new) is True
    assert mm.answered({"options": []}, new) is False  # 「관심」 물음 = 고르기 값이 새로 듦
    assert mm.answered(None, new) is None
    assert mm.changed({"procedure": ["울쎄라"]}, {"procedure": ["보톡스"], "site": []}) == {
        "procedure": {"added": ["보톡스"], "removed": ["울쎄라"]}}


def test_turn_message_memo_block_and_names_only():
    s = SimpleNamespace(chat_pick_context_turns=2, chat_pick_answer_chars=10, chat_pick_list_max=5)
    m = und.turn_message([], "가격은?", PICK, s, EL, memo={"product": [], "procedure": ["울쎄라"], "site": ["볼"]},
                         names=["울쎄라피 프라임"], pressed=[])
    L = m.splitlines()
    h = PICK["headers"]
    assert L[:3] == [h["memo"], f"{h['memo_slots']['procedure']}: 울쎄라", f"{h['memo_slots']['site']}: 볼"]
    assert L[3:5] == [h["names"], "울쎄라피 프라임"] and L[-2:] == [h["utterance"], "가격은?"]
    assert und.turn_message([], "안녕", PICK, s, EL, memo=mm.empty()).splitlines() == [h["utterance"], "안녕"]


# ---------- WP-6 — 고민 칸 · 목록 = 이번 대상 ----------


def _acc6(memo=None, ask=None, prev=None):
    parsed = {"memo": memo or {}, "ask": {"about": [], "site": [], "concern": [], "question": "", **(ask or {})},
              "out": False}
    return vf.accept(parsed, EL, prev=prev, kos=KOS)


def test_concern_slot_resolves_and_not_branch_name():
    a = _acc6({"concern": ["볼처짐", "울쎄라피 프라임"], "procedure": ["울쎄라"]})
    assert [v["code"] for v in a.conditions["concern"]] == ["CON-1"]
    assert {"slot": "concern", "name": "울쎄라피 프라임"} in a.unresolved  # 고민 칸은 명동점 이름으로 풀지 않음


def test_list_from_ask_else_memo():
    memo = {"procedure": ["울쎄라", "보톡스"], "site": ["볼"], "concern": ["볼처짐"]}
    a = _acc6(memo, {"about": ["보톡스"], "site": ["얼굴"]})
    lc = a.list_conditions
    assert a.list_from == "ask" and [v["code"] for v in lc["procedure"]] == ["MOD-1"]
    assert [v["code"] for v in lc["site"]] == ["SITE-007"] and lc["concern"] == []  # 이번 대상만(메모는 그대로)
    assert [t["code"] for t in a.targets] == ["MOD-1"]
    assert [v["code"] for v in a.conditions["procedure"]] == ["PRC-2", "MOD-1"]  # 메모 칸은 쌓인 그대로
    b = _acc6(memo, {"about": ["없는시술"]})  # ask 가 하나도 안 풀리면 메모 전체
    assert b.list_from == "memo" and b.list_conditions == b.conditions
    assert [t["code"] for t in b.targets] == ["CON-1", "PRC-2", "MOD-1"]  # 고민 · 시술(부위는 2차 입구로 따로)
    c = _acc6(memo, {"concern": ["볼처짐"]})
    assert c.list_from == "ask" and [v["code"] for v in c.list_conditions["concern"]] == ["CON-1"]
    v = c.list_view()
    assert set(v) == {"about", "site", "concern", "from", "conditions"} and v["concern"] == ["볼처짐"]


def test_view_has_concerns_and_focus_again():
    a = _acc6({"concern": ["볼처짐"], "site": ["볼"]})
    v = mm.view({"conditions": a.list_conditions}, [], None)
    assert [x["code"] for x in v["concerns"]] == ["CON-1"] and v["focus"] == "CON-1"


def test_talk_needs_empty_ask_site_concern():
    prev = {**mm.empty(), "procedure": ["울쎄라"], "conditions": _acc6({"procedure": ["울쎄라"]}).conditions}
    assert _acc6({"procedure": ["울쎄라"]}, prev=prev).turn_kind == "talk"
    assert _acc6({"procedure": ["울쎄라"]}, {"site": ["볼"]}, prev=prev).turn_kind == "new"
