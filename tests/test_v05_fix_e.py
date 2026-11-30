"""테스트 고침 E(사용자 11-23) — 큰 재료 답 실패(줄여서라도 답함). SPEC-013 — 주제 머리 · 찢기 · 짝(pairs) · 넓히기 · 바로잡기
시험은 지움(판단은 1차 몫 · 찢기 · pairs 칸 없음). 외부 호출 0."""

from __future__ import annotations

import json

from clinic_chat.consult import material as mat


def test_shrink_halves_largest_group_until_fits_and_prunes_new_lines():
    rows_a = [{"n": i, "text": "가" * 200} for i in range(1, 41)]
    rows_b = [{"n": i, "text": "나" * 20} for i in range(41, 46)]
    tm = mat.TurnMaterial(
        groups=[
            {"group": 1, "table": "g_indication", "rows": rows_a, "lines": [r["n"] for r in rows_a]},
            {"group": 2, "table": "g_profile", "rows": rows_b, "lines": [r["n"] for r in rows_b]},
        ],
        new_lines=[{"n": i} for i in range(1, 46)],
    )

    def fits(t):
        return sum(len(json.dumps(g["rows"], ensure_ascii=False).encode()) for g in t.groups) < 6000

    rec = mat.shrink(tm, fits)
    assert fits(tm) and rec["rounds"] >= 1 and rec["dropped_rows"] > 0
    a = tm.groups[0]
    assert a["rows"][0]["n"] == 1 and a["lines"] == [r["n"] for r in a["rows"]]  # 앞쪽 행이 남음
    assert len(tm.groups[1]["rows"]) == 5  # 작은 묶음은 그대로
    kept = {r["n"] for g in tm.groups for r in g["rows"]}
    assert {x["n"] for x in tm.new_lines} == kept  # 뺀 줄은 장부 new_lines 에서도 빠짐
    assert rec["by_table"]["g_indication"][0] == 40


# ---------- 끝까지(가짜 CLI) — 찢기 · 장부 · 머리 ----------


def understand_raw(targets, *, pairs=()) -> str:
    raw = json.dumps(
        {
            "targets": [{"table": t, "code": c, "sure": True} for t, c in targets],
            "kind": "new",
            "sites": [],
            "withdraw": [],
            "exclude": [],
            "pairs": list(pairs),
            "kinds": [],
            "out": False,
            "country": None,
            "topic": None,
        },
        ensure_ascii=False,
    )
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": raw,
            "duration_api_ms": 9,
            "usage": {"input_tokens": 3, "output_tokens": 20},
            "modelUsage": {"claude-test": {}},
        },
        ensure_ascii=False,
    )
