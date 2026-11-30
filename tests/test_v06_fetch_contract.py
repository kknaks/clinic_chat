"""SPEC-011 WP-1 · WP-4 — 1차 이해 `fetch` 계약(JC1 ~ JC6 · LG1 · LG4) · 호출마다 토큰 기록(11-23)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from clinic_chat.config import ROOT
from clinic_chat.consult import verify as vf
from clinic_chat.consult.turn import call_tokens
from clinic_chat.consult.understand import Raw

PICK = json.loads((ROOT / "prompts" / "consult.json").read_text())["pick"]

def test_understand_usage_keeps_cache_creation():
    from clinic_chat.consult import understand as und

    src = (ROOT / "clinic_chat" / "consult" / "understand.py").read_text()
    assert '"cache_creation_input_tokens": u.get("cache_creation_input_tokens")' in src  # LG4
    assert und.Raw().usage == {}


def test_call_tokens_per_call_and_sum():
    raw = Raw(ms=900.0, usage={"input_tokens": 3, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 9000,
                               "output_tokens": 150, "thinking_tokens": None}, models=["claude-sonnet-x"])
    cs = SimpleNamespace(raw=raw)
    llm = {"tokens": {"input_tokens": 5, "output_tokens": 700, "cache_creation_input_tokens": 2000,
                      "cache_read_input_tokens": 40000}, "observed_model": "claude-sonnet-x", "timing": {"total_ms": 8000}}
    t = call_tokens(cs, llm)
    assert t["input_tokens"] == 5 and t["output_tokens"] == 700  # 옛 칸(답 호출) 그대로
    assert [c["role"] for c in t["calls"]] == ["understand", "answer"]
    u, a = t["calls"]
    assert (u["input"], u["cache_creation"], u["cache_read"], u["output"], u["ms"]) == (3, 100, 9000, 150, 900.0)
    assert u["thinking"] is None and a["thinking"] is None  # 없으면 null — 지어 넣지 않음
    assert t["sum"] == {"input": 8, "output": 850, "cache_creation": 2100, "cache_read": 49000}


def test_call_tokens_missing_values_are_null():
    t = call_tokens(SimpleNamespace(raw=Raw(usage={})), {"tokens": {}, "observed_model": None, "timing": {}})
    assert all(c[k] is None for c in t["calls"] for k in ("input", "output", "cache_creation", "cache_read"))
    assert t["sum"] == {"input": None, "output": None, "cache_creation": None, "cache_read": None}
    assert call_tokens(None, None) == {"calls": [], "sum": {"input": None, "output": None, "cache_creation": None,
                                                             "cache_read": None}}


def test_parse_self_corrected_double_object_takes_last():
    """WP-1 재생 11-23(5bce T2) — 1차가 객체를 낸 뒤 「Wait —」 로 고친 객체를 하나 더 냄 → 맨 끝 객체(WP-5 — `memo` 꼴)."""
    raw = ('{"memo":{"procedure":["울쎄라"]},"ask":{"about":[]},"out":false}\n\n'
           'Wait — let me give the corrected final answer:\n\n'
           '{"memo":{"procedure":["울쎄라"],"site":["볼"]},"ask":{"about":[],"question":""},"out":false}')
    d = vf.parse(raw)
    assert d["memo"]["site"] == ["볼"]
    assert vf.parse('앞 글 {"memo":{}} 뒤 글') == {"memo": {}}


def test_parse_tail_fragment_object_is_not_taken():
    """검수 P2-1 — 객체 뒤 「Wait — {"out":true}」 같은 조각은 받지 않는다(앞 온전한 객체 · `memo` 칸이 있는 것만)."""
    raw = ('{"memo":{"procedure":["울쎄라"]},"ask":{"about":[],"question":""},"out":false}\n\n'
           'Wait — out 은 {"out":true} 이어야')
    d = vf.parse(raw)
    assert d["memo"]["procedure"] == ["울쎄라"] and d["out"] is False


def test_parse_memo_missing_is_shape_error():
    """D1 — `memo` 가 객체가 아니면 깨짐(`shape` · 다시 부름)."""
    import pytest

    for raw in ('{"topics":[]}', '{"memo":[]}'):
        with pytest.raises(vf.UnderstandJSONError):
            vf.parse(raw)
