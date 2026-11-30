"""WP-7 — 채팅 상담 기본 흐름: 화면 = 답이 추천 · 말한 진료항목 · 「담아줘」 말 = 담기 버튼과 같은 길(cart · recommend).

외부 호출 0(가짜 허브 · 가짜 CLI · 고정본 `$J`).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from clinic_chat.consult.turn import Consult
from tests.state_fixture import Run, state_hub
from tests.test_v04_prompt import PROMPT
from tests.test_v05_detect import EXTRA_ENTRY
from tests.v04_fixture import entry_rows, list_route, set_answer
from tests.v04_fixture import out as u_out

P = json.loads(PROMPT.read_text(encoding="utf-8"))


def _raw(memo=None, ask=None, cart=None):
    d = {"memo": {"product": [], "procedure": [], "site": [], "concern": [], **(memo or {})},
         "ask": {"about": [], "site": [], "concern": [], "question": "", **(ask or {})}, "cart": cart or [], "out": False}
    return u_out(raw=json.dumps(d, ensure_ascii=False))


def _run(tmp_path, fake_cli):
    hub = state_hub()
    hub.routes["resolve"] = list_route(entry_rows() + EXTRA_ENTRY)
    return Run(tmp_path, fake_cli, hub=hub)


def test_prompts_role_output_only():
    pick = P["pick"]["rules"]
    assert len(pick) <= 10 and '"cart":[{"name":"","option":""}]' in pick[1]
    assert any(r.startswith("cart = ") for r in pick)
    kos = P["kos"]["rules"]
    assert any(r.startswith("R26.") and "name 그대로" in r for r in kos) and not any(r.startswith("R21.") for r in kos)


def test_chat_cart_goes_through_cart_and_recommend(tmp_path, fake_cli):
    r = _run(tmp_path, fake_cli)
    try:
        (fake_cli[1] / "understand.json").write_text(
            _raw({"procedure": ["procedure:ZPRC-001"]}, cart=["가짜 턱 보톡스 A", "없는 진료항목"]), encoding="utf-8")
        set_answer(fake_cli[1], "가짜 턱 보톡스 A 를 담았어요.")
        row, kinds, _ = r.turn("1번 담아줘")
        c = row["consult"]
        assert c["cart_chat"] == {"asks": [{"name": "가짜 턱 보톡스 A", "option": ""}, {"name": "없는 진료항목", "option": ""}],
                                  "added": ["ZZ-BTX-A"], "lines": [], "unresolved": ["없는 진료항목"]}
        carts = r.rows("cart")
        assert carts and carts[-1]["op"] == "add" and carts[-1]["cart"] == [{"code": "ZZ-BTX-A", "lines": []}]
        assert carts[-1]["rec"]["no_pick"] == ["ZZ-BTX-A"]  # 옵션 안 고름 = 지금 동작(OP6) 그대로
        labels = P["kos"]["labels"]
        assert labels["cart"] in row["llm_user_message"] and labels["rec"] in row["llm_user_message"]  # 블록 장바구니 · 최저가 줄
        assert c["screen"]["codes"] == ["ZZ-BTX-A"]
        # 다음 턴 1차 입력 = 화면 진료항목(번호) · 장바구니(이름)
        (fake_cli[1] / "understand.json").write_text(_raw(), encoding="utf-8")
        r.turn("고마워요")
        stdin = [json.loads(x)["stdin"] for x in r.log.read_text(encoding="utf-8").splitlines()
                 if "--no-session-persistence" in x][-1]
        h = P["pick"]["headers"]
        assert f"{h['shown']}\n1) 가짜 턱 보톡스 A" in stdin and f"{h['cart']}\n가짜 턱 보톡스 A" in stdin
    finally:
        r.close()


def _kos():
    items = {"A": {"kos_item_name": "가짜 A", "hub": {"site_codes": ["S1"]}},
             "B": {"kos_item_name": "가짜 B", "hub": {"site_codes": ["S2"]}}}
    return SimpleNamespace(item=items, sites={"S1": {}, "S2": {}, "S9": {}})


def test_screen_items_item_hits_and_group_only_near(monkeypatch):
    from clinic_chat.consult import detect as dt
    from clinic_chat.consult import items_view as iv

    hits = [SimpleNamespace(kind="kos_procedure", items=["A", "B"]), SimpleNamespace(kind="item", items=["B"])]
    monkeypatch.setattr(dt, "name_hits", lambda kos, text: hits)
    monkeypatch.setattr(iv, "view", lambda kos, codes, **kw: {"codes": codes, **kw})
    conv = SimpleNamespace(cart=[], last_screen=lambda: None)
    me = SimpleNamespace(ctx=SimpleNamespace(kos=_kos()), conv=conv, items_view=None, screen_rec=None,
                         memo1={"items": ["A"], "conditions": {"site": [{"code": "S9"}]}})
    got = Consult.screen_items(me, "답")
    assert got == {"codes": ["A", "B"], "sites": ["S1", "S2", "S9"], "from": "answer"}  # 묶음 이름 = 후보 안 A · 이름 = B
    me.memo1 = {"items": [], "conditions": {}}
    monkeypatch.setattr(dt, "name_hits", lambda kos, text: hits[:1])
    assert Consult.screen_items(me, "답") is None  # 묶음 이름만 · 후보 · 장바구니 · 앞 화면 밖 → 화면 그대로
