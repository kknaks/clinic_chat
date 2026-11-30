"""WP-10 — 1차가 입력 줄 표기째 낸 이름(「이름 (= 별칭)」 · 「k) 이름」 · 「이름(코드)」)도 메모 · ask · cart 가 같은 풀이로 받는다.

외부 호출 0(손으로 만든 gold 목록 · 가짜 허브 · 가짜 CLI).
"""

from __future__ import annotations

from clinic_chat.consult import understand as und
from clinic_chat.consult import verify as vf
from tests.test_v09_memo import EL
from tests.test_v10_chat_flow import _raw, _run


def test_names_text_lines_resolve_as_written_in_memo_and_ask():
    lines = [x for x in und.names_text(EL).splitlines() if not x.startswith("## ")]
    ix = vf.index(EL)
    assert "울쎄라 (= 울쎄라리프팅)" in lines and all(vf.resolve(x, None, EL, ix) for x in lines)
    parsed = {"memo": {"procedure": ["울쎄라 (= 울쎄라리프팅)"], "site": ["1) 볼"]},
              "ask": {"about": ["울쎄라 (= 울쎄라리프팅)"], "site": ["볼"]}}
    acc = vf.accept(parsed, EL, prev=None)
    assert acc.names["procedure"] == ["울쎄라"] and acc.names["site"] == ["볼"] and not acc.unresolved  # 표기 벗겨 메모에
    assert [v["code"] for v in acc.conditions["procedure"]] == ["PRC-2"] and acc.about == ["울쎄라"]
    assert [v["code"] for v in acc.list_conditions["procedure"]] == ["PRC-2"]
    assert vf.name_forms("가짜(26-ZZ-1)") == ["가짜(26-ZZ-1)", "가짜"] and vf.clean_name("BBL (페이스)") == "BBL (페이스)"


def test_chat_cart_name_as_written_on_screen_line(tmp_path, fake_cli):
    r = _run(tmp_path, fake_cli)
    try:
        (fake_cli[1] / "understand.json").write_text(
            _raw(cart=[{"name": "1) 가짜 턱 보톡스 A", "option": "5회"}]), encoding="utf-8")
        row, _, _ = r.turn("1번 5회로 담아줘")
        cc = row["consult"]["cart_chat"]
        assert cc["asks"][0]["name"] == "가짜 턱 보톡스 A" and cc["added"] == ["ZZ-BTX-A"] and not cc["unresolved"]
    finally:
        r.close()
