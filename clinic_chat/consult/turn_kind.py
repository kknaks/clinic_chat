"""앞 턴 읽기(SPEC-006 TK4 · TT3 · SPEC-013 D11).

- 턴 종류 = `new` · `talk` 둘(SPEC-013 D11 — 1차 출력 칸만 보는 데이터 판정 · `verify.py`). `follow` 는 없다.
- 이 모듈은 앞 턴 읽기(`prev_ok` · `prev_turn` · `prev_state` · `prev_block`) · 잇단 talk 한도(TT6)는 SPEC-013 #4 로 지움만 남긴다.
- Jev state(TK4) = `question` · `prev{question, answer, targets[이름], ask{slot, options[이름]}, closed_by, empty[]}` · `consult`.
  코드 · 줄 번호를 싣지 않는다.
"""

from __future__ import annotations

KINDS = ("new", "talk")


def prev_ok(turns: list[dict]) -> dict | None:
    """바로 앞 성공 턴 — 오류 없고 이해 호출이 실패하지 않은 켠 줄(실패 턴은 건너뛴다)."""
    for t in reversed(turns):
        u = (t.get("consult") or {}).get("understand")
        if t.get("error") is None and u is not None and u.get("error") is None:
            return t
    return None


def prev_turn(turns: list[dict]) -> dict | None:
    """바로 앞 **성공** 턴의 맺는 줄."""
    return next((t for t in reversed(turns) if t.get("error") is None and (t.get("llm") or {}).get("answered")), None)


def empty_names(row: dict, kind_labels: dict[str, str]) -> list[dict]:
    return [{"about": (x.get("about") or {}).get("name") or "", "what": kind_labels.get(x.get("what"), "")}
            for x in (row.get("consult") or {}).get("empty") or []]


def prev_state(row: dict, kind_labels: dict[str, str]) -> dict:
    """TK4 — Jev 에 주는 앞 턴(이름만)."""
    c = row.get("consult") or {}
    ask = c.get("ask")
    return {"question": row.get("question") or "", "answer": row.get("answer") or "",
            "targets": [x.get("name") or "" for x in row.get("subjects") or row.get("targets") or []],
            "ask": ({"slot": ask.get("slot"), "options": [o.get("name") or "" for o in ask.get("options") or []]}
                    if ask else None),
            "closed_by": (c.get("close") or {}).get("by"), "empty": empty_names(row, kind_labels)}


def prev_block(row: dict | None, kind_labels: dict[str, str]) -> dict:
    """TT3 — `talk` 턴의 「앱 판정」 앞 턴 블록."""
    row = row or {}
    return {"closed_by": ((row.get("consult") or {}).get("close") or {}).get("by"),
            "empty": empty_names(row, kind_labels), "end_state": row.get("end_state")}
