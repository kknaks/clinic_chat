"""WP-4 — 빈 칸 · `ask` · 프롬프트 절(S5-T9 · T10 · T19 · 코디 W-2 · W-4 · W-7) — 가짜 셋 · 켠 상태 명시."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from clinic_chat.consult import blanks
from clinic_chat.consult import plan as plan_mod
from clinic_chat.consult.prompt import STATE_SECTION_IDS, load, parse
from tests.state_fixture import Run
from tests.test_v03_fixes import _old_rows, _w
from tests.v04_fixture import view

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "consult.json"
SYSTEM_0_1_SHA = "b3fa8e2080077c3dc42cc053b5a84779c22d6c730b42267e11dec0f2be577440"  # 0.1(+ 수정 1) 보관본의 끈 시스템 글


def opt(code):
    return {"table": "concern", "code": code, "name": code, "layer": "x"}


def pick(bl, obj, turn, **kw):
    base = {"new_nodes": set(), "prev_ask": None, "end_state": "근거 충족", "kinds_read": [],
            "ask_max": 2}
    base.update(kw)
    return blanks.pick(bl, obj, turn, **base)


def obj_with(*targets, turn=1):
    """SPEC-013 — 주제 보기(옛 객체 자리 · 급 없음)."""
    return view(list(targets), turn)


def test_s5_t9_deterministic_new_item_first_and_limits():
    o = obj_with(("product", "ZZR-1"), ("site", "ZZS-1"))
    p = plan_mod.Plan(options={"product:ZZR-1": [opt("C1"), opt("C2")]})
    bl = blanks.count(o, p, False)
    assert {b["bk"] for b in bl} == {"BK2"}  # SPEC-013 — BK5(급 guess) 지움
    a1 = pick(bl, o, 1, new_nodes={"product:ZZR-1", "site:ZZS-1"})
    a2 = pick(copy.deepcopy(bl), copy.deepcopy(o), 1, new_nodes={"product:ZZR-1", "site:ZZS-1"})
    assert a1 == a2 and a1[0]["slot"] == "concern" and a1[0]["why"] == "NQ2-1"  # 같은 장부 → 같은 ask · 새 항목 먼저
    for turn in (1, 2):
        blanks.record(o, a1[0], turn)
    bl3 = blanks.count(o, p, False)
    a3, why = pick(bl3, o, 3)
    assert a3 is None and why == "NQ4"  # 같은 빈 칸 세 번째는 안 준다(NQ4 — 두 번까지)


def test_nq5_nq6_nq7_nq9():
    o = obj_with(("product", "ZZR-1"))
    p = plan_mod.Plan(options={"product:ZZR-1": [opt("C1")]})
    bl = blanks.count(o, p, False)
    assert pick(bl, o, 2, prev_ask={"answered": False}, new_nodes={"product:ZZR-1"})[1] == "NQ5"  # 새 항목 무관(W-2)
    assert pick(bl, o, 2, prev_ask={"answered": False}, qy7_new=False)[1] == "NQ5"  # BQ4 — QY7 이 안 선 턴은 그대로
    assert pick(bl, o, 2, kinds_read=["adverse"])[1] == "NQ6"
    assert pick(bl, o, 2, end_state="범위 밖")[1] == "NQ7"
    empty = blanks.count(o, plan_mod.Plan(options={"product:ZZR-1": []}), False)
    assert pick(empty, o, 2)[0] is None  # NQ9 — 선택지 0 은 안 준다


def test_w4_bk3_bk4_beat_bk1_and_fewer_wins():
    o = obj_with(("concern", "ZZC-2"))
    sub2 = [opt("C3"), opt("C4")]
    sites3 = [{"table": "site", "code": f"S{i}", "name": "s", "layer": ""} for i in range(3)]
    sites2 = sites3[:2]
    assert [b["bk"] for b in blanks.count(o, plan_mod.Plan(), True)] == ["BK1"]
    assert [b["bk"] for b in blanks.count(o, plan_mod.Plan(sub_concerns=sub2), True)] == ["BK3"]
    assert [b["bk"] for b in blanks.count(o, plan_mod.Plan(sub_concerns=sub2, sub_sites=sites3), True)] == ["BK3"]
    assert [b["bk"] for b in blanks.count(o, plan_mod.Plan(sub_concerns=sub2 + [opt("C5")], sub_sites=sites2),
                                          True)] == ["BK4"]
    assert [b["bk"] for b in blanks.count(o, plan_mod.Plan(sub_concerns=sub2, sub_sites=sites2), True)] == ["BK3"]  # B-8


def test_w1_site_only_blank_and_not_with_focus():
    o = obj_with(("site", "ZZS-1"))
    p = plan_mod.Plan(options={"site:ZZS-1": [opt("C1")]})
    a, _ = pick(blanks.count(o, p, False), o, 1, new_nodes={"site:ZZS-1"})
    assert a["slot"] == "concern" and a["about"] == "site:ZZS-1" and a["bk"] == "BK2s"
    a2, why = pick(blanks.count(o, p, False), o, 2, prev_ask={"answered": False}, qy7_new=True)
    assert a2 is not None and why != "NQ5"  # BQ4 — QY7 이 선 new 턴은 NQ5 를 걸지 않는다
    o = obj_with(("site", "ZZS-1"), ("concern", "ZZC-1"), turn=2)
    assert not [b for b in blanks.count(o, p, True) if b["bk"] == "BK2s"]

def test_s5_t19_system_texts_and_loader(tmp_path, fake_cli):
    p = load(PROMPT)
    assert hashlib.sha256(p.system_text.encode()).hexdigest() == SYSTEM_0_1_SHA  # 끈 글 = 0.1 글자 그대로(W-7)
    ids = [x["id"] for x in json.loads(PROMPT.read_text(encoding="utf-8"))["system"]]
    assert ids == ["role", "rules", "screen", "material", "tail"]
    on = p.system_text_state
    heads = [x["lines"][0] for x in json.loads(PROMPT.read_text(encoding="utf-8"))["system_state"]]
    i_screen, i_mat = on.index("## 화면"), on.index("## 자료를 얻는 법")
    assert all(i_screen < on.index(h) < i_mat for h in heads) and p.state_ready
    assert tuple(x["id"] for x in json.loads(PROMPT.read_text(encoding="utf-8"))["system_state"]) == STATE_SECTION_IDS
    d = json.loads(PROMPT.read_text(encoding="utf-8"))
    d.pop("system_v3")  # 0.3 달리 받음 ③(WORK-014 §15) — 켠 대화의 시작 조건은 `system_v3`(VO1)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    assert not parse(bad.read_bytes()).state_ready
    r = Run(tmp_path / "on", fake_cli, chat_prompt_file=str(bad))
    frag = r.c.post(f"/c/{r.cid}/turns", data={"text": "가짜고민"}).text
    assert 'data-error="prompt"' in frag or "prompt" in frag  # 켠 대화 시작 실패(오류 종류 prompt)
    assert not (tmp_path / "on" / "chat" / "turns.jsonl").exists()
    r.close()
    # 0.4 CP1 · CP7(검수 R-2 ⓓ) — 새 대화는 켬이라 `state_ready` 가 거짓이면 시작하지 않는다 · 장부에 끈 시작 줄을 둔
    # 옛 대화는 열기만 되고 턴은 막힌다(프롬프트와 무관)
    f = tmp_path / "off" / "chat" / "turns.jsonl"
    _w(f, _old_rows("off09", "off"))
    r2 = Run(tmp_path / "off", fake_cli, state="off", chat_prompt_file=str(bad))
    assert 'data-slot="conv-off-closed"' in r2.c.get("/c/off09").text
    assert 'data-error="rev_changed"' in r2.c.post("/c/off09/turns", data={"text": "가짜고민 시술"}).text
    r2.close()
