"""S8-T17 — 장부 · 패널(SPEC-008 §6 · WORK-017 WP-8). 가짜 CLI · 가짜 허브."""

from __future__ import annotations

import html
import json
import re

from clinic_chat.consult.ledger import CONSULT_REV
from clinic_chat.consult.render import state_view
from tests.state_fixture import Run
from tests.v04_fixture import set_out

UNDERSTAND_KEYS = {"model", "thinking", "pick_version", "list_sha", "aliases", "input_bytes", "output_raw", "parsed",
                   "accepted", "changed", "pressed", "ms", "api_ms", "usage", "models", "error",
                   "retry"}  # WP-5 — 주제 표지(D2 ~ D4 · visible) 지움
GONE = ("retract", "retract_ms", "retract_resolve_ms", "retract_requests", "options_carried", "jev_requests",
        "after", "diff", "site_filter", "follow_target",
        "topics", "active_topic", "topic", "conditions", "zero")  # SPEC-013 — 객체 · 부위 거르개 · follow 없음 · WP-5 — 주제 칸 없음


def test_s8_t17_ledger_fields(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli, chat_debug_panel="on")
    try:
        set_out(fake_cli[1], [("procedure", "ZZP-1"), ("procedure", "ZZP-404")], sites=["ZZS-1"], kinds=["indication"])
        row, kinds, body = r.turn("가짜고민 가짜부위")
        c = row["consult"]
        assert set(c["understand"]) == UNDERSTAND_KEYS
        u = c["understand"]
        assert u["pick_version"] == "1.1.0-draft"
        assert u["accepted"]["unresolved"] == [{"slot": "procedure", "name": "procedure:ZZP-404"}]  # 목록 밖 = 풀지 못한 이름
        assert set(c["memo"]) >= {"product", "procedure", "site", "concern", "conditions", "items", "sites", "zero", "unresolved"}
        assert set(c["list_from"]) == {"about", "site", "concern", "from", "conditions"}  # WP-6 — 채점 워커가 읽음
        assert c["list_from"]["from"] == "memo"  # 가짜 1차 ask 빔 → 메모 전체
        assert set(u["input_bytes"]) == {"system", "message"} and set(u["usage"]) == {
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens", "thinking_tokens"}
        assert "가짜고민 가짜부위" not in json.dumps(u, ensure_ascii=False).replace(u["output_raw"], "")  # 메시지 전문 없음
        assert c["turn_kind"] == {"kind": "new", "from": "memo"}
        for k in GONE:
            assert k not in c
        assert row["subjects"] and all(set(t) == {"table", "code", "name"} for t in row["subjects"])  # §3-4
        assert "entry" not in row["trace"] and "entry_pick" not in row["trace"]
        assert set(row["trace"]["depth"]) == {"decisions", "read"}
        assert set(row["timing"]["parts"]) == {"understand_ms", "hub_ms", "llm_ms", "material_ms"}
        assert r.rows("start")[0]["consult_rev"] == CONSULT_REV == 4
        block = body.split("event: state\n", 1)[1].split("\n\n", 1)[0]
        frag = html.unescape(block)
        assert 'data-key="understand"' in frag
        fields = dict(state_view(row)["fields"])
        assert "understand" in set(fields)
        assert not re.search(r"[가-힣]", "".join(k for k in fields))  # 칸 이름 = 장부 키
    finally:
        r.close()
