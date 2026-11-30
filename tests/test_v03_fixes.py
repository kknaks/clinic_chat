"""0.3 WP-5 — 옛 대화(SPEC-006 §8 FX3 · FX4 · S6-T21 · B-5). SPEC-013 — 객체 급(guess · BK5 · follow) 시험은 지움(객체 없음)."""

from __future__ import annotations

import json

from clinic_chat.consult.ledger import CONSULT_REV, TURNS_FILE, Ledger, blocked
from tests.state_fixture import Run
from tests.v04_fixture import set_out

# ───── S6-T12 guess(FX1 · FX2) ─────

# ───── S6-T13 BK5 줄임(CS7) ─────

# ───── S6-T21 옛 대화(FX3 · FX4) ─────

def _w(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _old_rows(cid, state, rev=None):
    st_row = {"conv_id": cid, "turn": 1, "phase": "start", "asked_at": "2026-11-17T09:00:00+09:00", "question": "q-old",
              "llm": {"session_id": "S"}, "consult_state": state, "prompts": {"consult_at_start": None}}
    if rev is not None:
        st_row["consult_rev"] = rev
    return [st_row, {"conv_id": cid, "turn": 1, "phase": "end", "question": "q-old", "error": None,
                     "llm": {"answered": True, "session_id": "S"}, "session_state": "open", "answer": "a-old"}]


def test_s6_t21_rev_less_on_conv_rejected_without_writing(tmp_path, fake_cli):
    f = tmp_path / "chat" / TURNS_FILE
    _w(f, _old_rows("old02", "on"))
    before = f.read_text(encoding="utf-8")
    c = Ledger(f.parent).get("old02")
    assert blocked(c, 20) == "rev_changed"
    r = Run(tmp_path, fake_cli)
    try:
        page = r.c.get("/c/old02").text
        assert 'data-slot="conv-outdated"' in page and 'href="/" data-slot="error-new-conversation"' in page
        frag = r.c.post("/c/old02/turns", data={"text": "다음 말"}).text
        assert 'data-error="rev_changed"' in frag and 'href="/"' in frag
        assert f.read_text(encoding="utf-8") == before  # B-5 — 장부 줄을 쓰지 않는다
    finally:
        r.close()


def test_s6_t21_off_conv_marked_but_runs_as_0_1(tmp_path, fake_cli):
    """0.4 CP7 — 옛 끈 대화: 표지(빈 `data-slot` 하나) · 열기는 되고 · 새 턴은 막힌다(줄을 쓰지 않는다 · C8-8)."""
    f = tmp_path / "chat" / TURNS_FILE
    _w(f, _old_rows("off01", "off"))
    before = f.read_text(encoding="utf-8")
    r = Run(tmp_path, fake_cli)
    try:
        page = r.c.get("/c/off01").text
        assert 'data-slot="conv-off-closed"' in page and "q-old" in page and "a-old" in page
        frag = r.c.post("/c/off01/turns", data={"text": "가짜고민 시술"}).text
        assert 'data-error="rev_changed"' in frag
        assert f.read_text(encoding="utf-8") == before
    finally:
        r.close()


def test_s6_t21_new_on_conv_has_rev_and_no_marker(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli)
    try:
        set_out(fake_cli[1], [("concern", "ZZC-1")], kinds=["indication"])
        r.turn("가짜고민 시술")
        assert r.rows("start")[0]["consult_rev"] == CONSULT_REV
        assert 'data-slot="conv-outdated"' not in r.c.get(f"/c/{r.cid}").text
        set_out(fake_cli[1], [("procedure", "ZZP-1")], kinds=["overview"])
        row2, _, _ = r.turn("가짜시술 개요")
        assert row2["error"] is None  # 같은 판 대화는 계속 받는다
    finally:
        r.close()


