"""WP-9 — 늘 더해 읽은 안전 종류(HK1 `safety_always`)는 앱 판정 「이번에 답할 것」(`kinds` · `fetch.kinds`)에서 빠진다 ·
안전 종류는 그대로 읽는다(걷기 `front.kinds` · 장부 `kinds`). R2 — 합계 · 묶음 값은 카드 · 옵션 줄 값만.

외부 호출 0(가짜 허브 · 가짜 CLI).
"""

from __future__ import annotations

import json

from clinic_chat.walk.kinds import KIND_NAME
from tests.test_v10_chat_flow import P, _raw, _run

SAFE = ("adverse", "contraindication", "recovery")


def _judgement(msg: str) -> dict:
    line = msg.split("\n", 2)[1]
    return json.loads(line)


def test_safety_always_kinds_not_in_judgement_but_still_read(tmp_path, fake_cli):
    r = _run(tmp_path, fake_cli)
    try:
        (fake_cli[1] / "understand.json").write_text(
            _raw({"procedure": ["procedure:ZPRC-001"]}, ask={"question": "가짜 보톡스가 뭐예요"}), encoding="utf-8")
        row, _, _ = r.turn("가짜 보톡스가 뭐예요")
        read = row["kinds"]
        assert set(SAFE) & set(read)  # 안전 종류는 그대로 읽음(HK1)
        j = _judgement(row["llm_user_message"])
        assert not {KIND_NAME[k] for k in SAFE} & set(j["kinds"])  # 「이번에 답할 것」 에서 빠짐
        assert j["kinds"] and not set(SAFE) & set((j.get("fetch") or {}).get("kinds") or [])
    finally:
        r.close()


def test_r2_sum_only_from_cards():
    r2 = [x for x in P["kos"]["rules"] if x.startswith("R2.")][0]
    assert "최저가 카드" in r2 and "카드가 없으면 값마다 따로" in r2
    r25 = [x for x in P["kos"]["rules"] if x.startswith("R25.")][0]
    assert "앱 판정 kinds" not in r25  # WP-9 — kinds 에서 뺐으니 WP-8 정의 고침은 되돌림
