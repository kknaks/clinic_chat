"""WP-7 — 켠 상태 시스템 글 · 대화 상태 고정(S5-T16). SPEC-013 — 객체 예시 셋(diff · after · 급 · how)은 지움(객체 없음 ·
주제 목록 흐름은 test_v04_turn · test_v06_pick_topics · test_v08_topic_state 가 본다)."""

from __future__ import annotations

from tests.conftest import read_log
from tests.state_fixture import Run
from tests.v04_fixture import set_out


def test_on_state_system_text_and_conv_keeps_state(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli)
    set_out(fake_cli[1], [("concern", "ZZC-1")], kinds=["indication"])
    r.turn("가짜고민 시술")
    cli = [x for x in read_log(r.log) if "-p" in x["argv"] and "--session-id" in x["argv"]]  # 답 실행기(이해 호출 빼고)
    sys_text = cli[0]["argv"][cli[0]["argv"].index("--system-prompt") + 1]
    assert "## 상담 상태" not in sys_text and "## 시너지" in sys_text  # SPEC-013 §3-5 — 「상담 상태」 절 지움
    r.app.state.ctx.settings.chat_state = "off"  # 서버 값이 바뀌어도 대화는 첫 턴 값으로 끝까지
    row2, _, _ = r.turn("가짜고민 더요")
    assert "consult" in row2 and r.rows("start")[1]["consult_state"] == "on"
    r.close()
