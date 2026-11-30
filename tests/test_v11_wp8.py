"""WP-8 — 고민 칸 = 고민 · 효과 이름 · 답 블록 진료항목 줄 자르지 않음 · 말 담기 = 옵션까지 · 장부 `consult.screen`(옛 `consult.shown`
시너지 기록 RV9 와 따로).

외부 호출 0(손으로 만든 gold 목록 · 고정본 `$J` · 가짜 허브 · 가짜 CLI).
"""

from __future__ import annotations

import json

from clinic_chat.consult import cart as cart_mod
from clinic_chat.consult import entry_list as el_mod
from clinic_chat.consult import kos_block as kb
from clinic_chat.consult import kos_map as km
from clinic_chat.consult import verify as vf
from clinic_chat.consult.ledger import Conv, Ledger
from clinic_chat.llm.chat import ChatConv
from tests.test_v05_cart import REAL
from tests.test_v09_memo import _row
from tests.test_v10_chat_flow import P, _raw, _run

EL = el_mod.build([_row("site", "SITE-007", "얼굴"), _row("concern", "CON-1", "볼처짐"),
                   _row("effect", "EFF-021", "타이트닝")], "g-test", aliases=True)


def test_concern_slot_resolves_effect_names_into_list_and_targets():
    parsed = {"memo": {"site": ["얼굴"], "concern": ["타이트닝"]},
              "ask": {"site": ["얼굴"], "concern": ["타이트닝"], "question": "얼굴 타이트닝 시술"}}
    acc = vf.accept(parsed, EL, prev=None)
    eff = {"table": "effect", "code": "EFF-021", "name": "타이트닝"}
    assert acc.conditions["concern"] == [eff] and not acc.unresolved
    assert acc.list_conditions["concern"] == [eff] and acc.list_from == "ask"  # 셈(Detector 효과 길)에 듦
    assert {"table": "effect", "code": "EFF-021", "name": "타이트닝"} in acc.targets  # 2차 대상


def test_block_sends_every_candidate_item_line():
    kos = km.load(REAL)
    items = list(kos.item)[:45]
    text, meta = kb.build(kos, P["kos"], cond={}, items=items, cart=[], cart_rec=None, viewed=[], pairs={},
                          pairs_capped=False, course=[], figs=[], sent={"codes": set(), "cart_sig": "", "pairs": set()})
    assert meta["codes"] == items and text.count(P["kos"]["labels"]["items"]) == 45  # 앞 30 자름 없음
    assert len(kb.cond_view({"codes": items}, None)["list_codes"]) == 45


def test_option_match_picks_same_name_item_by_shots_and_lowest_two_cards():
    kos = km.load(REAL)
    codes = [c for c, it in kos.item.items() if it["kos_item_name"] == "울쎄라피 프라임"]
    assert len(codes) >= 4  # 같은 이름 100 · 300 · 600 · 900샷
    code, key = cart_mod.option_match(kos, codes, "300샷")
    assert code == "26-USPP-300SHOT"
    cart = cart_mod.apply(kos, cart_mod.apply(kos, [], "add", code=code), "line_add", code=code,
                          product_key=key[0], option_key=key[1])
    rec = cart_mod.rec_view(kos, cart, cards=2)
    assert len(rec["cards"]) == 2 and not rec.get("no_pick_names")  # 최저 · 두 번째(첫방문 상품도 후보 — CO3 세기만)
    assert cart_mod.option_match(kos, codes, "") is None and cart_mod.option_match(kos, codes, "777샷") is None


def test_chat_cart_with_option_adds_line_without_option_no_pick(tmp_path, fake_cli):
    r = _run(tmp_path, fake_cli)
    try:
        (fake_cli[1] / "understand.json").write_text(
            _raw({"procedure": ["procedure:ZPRC-001"]}, cart=[{"name": "가짜 턱 보톡스 A", "option": "5회"}]),
            encoding="utf-8")
        row, _, _ = r.turn("턱 보톡스 5회로 담아줘")
        assert row["consult"]["cart_chat"]["lines"] == [{"code": "ZZ-BTX-A", "key": ["P1", "P1-2"]}]
        last = r.rows("cart")[-1]
        assert last["op"] == "line_add" and last["cart"] == [{"code": "ZZ-BTX-A", "lines": [["P1", "P1-2"]]}]
        assert last["rec"]["cards"] and not last["rec"].get("no_pick")  # 옵션 고름 → 최저가 카드
        (fake_cli[1] / "understand.json").write_text(
            _raw(cart=[{"name": "가짜 입꼬리 보톡스 B", "option": ""}]), encoding="utf-8")
        r.turn("입꼬리 보톡스도 담아줘")
        last = r.rows("cart")[-1]
        assert last["op"] == "add" and last["rec"]["no_pick"] == ["ZZ-BTX-B"]  # 옵션 말 없음 → 담기만(no_pick)
    finally:
        r.close()


def test_screen_and_synergy_record_live_apart(tmp_path):
    """`consult.screen`(화면) 과 옛 `consult.shown{synergy}`(되풀이 막기 RV9)가 서로 덮지 않는다."""
    lg = Ledger(tmp_path)
    c = Conv(conv_id="c1", chat=ChatConv(conv_id="c1"))
    syn = {"synergy": [{"table": "procedure", "code": "PRC-1", "turn": 1}]}
    lg.end(c, {"turn": 1, "error": None, "consult": {"shown": syn, "screen": {"codes": ["K-1"], "sites": [],
                                                                               "from": "answer"}}})
    assert c.record == {"shown": syn} and c.last_screen()["codes"] == ["K-1"]
    c2 = Conv(conv_id="c1", chat=ChatConv(conv_id="c1"))
    for r in map(json.loads, lg.file.read_text(encoding="utf-8").splitlines()):
        Ledger._apply_end(c2, r)  # 재시작 복원
    assert c2.record == {"shown": syn} and c2.last_screen()["codes"] == ["K-1"]
