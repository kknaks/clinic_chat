"""상담 메모 = 상품 · 시술 · 부위 · 고민 네 칸 이름(WP-5 · WP-6 · 사용자 결정 11-29 — 주제 구조 대체).

판단(더함 · 뺌 · 바꿈)은 1차 상담사가 문맥으로 한다. 이 모듈은 데이터만 다룬다:
- 장부 꼴 메모 `{product, procedure, site, concern: [이름], conditions, items, sites, zero, unresolved}` — 맺는 줄 `consult.memo` 에 적고
  다음 턴이 마지막 성공 줄에서 되읽는다(`last`).
- `count` — 명동점 진료항목 셈(시술 ∪ 상품 · 부위가 있으면 부위로 거름) · 0 이면 앞 목록 + 까닭(`zero`).
- `answered` — 앞 물음에 답했나(물은 선택지 값이 이번 턴 새로 든 값에 있음 · 선택지 없는 「관심」 은 고르기 값이 새로 듦).
- `view` — 빈 칸 · 조회 · 시너지 · 리스트 함수가 받는 읽기 전용 dict(턴마다 짓고 저장 0). 칸 이름은 받는 함수 쪽 그대로.

조건 칸 = `{site, concern, procedure, product: [{table, code, name(, items)}]}`(`detect.Detector.items` 가 받는 꼴 · 효과 칸 없음).
WP-6 — 화면 목록 · 2차 대상은 이번 대상(1차 `ask`)으로 지은 조건 칸(`list_from`)으로 · 비면 메모 전체.
"""

from __future__ import annotations

from clinic_chat.walk import end_state as es

NAME_SLOTS = ("product", "procedure", "site", "concern")  # 메모 네 칸(1차 출력 차례)
COND_SLOTS = ("site", "concern", "procedure", "product")  # 조건 칸(셈 · 기록 차례)
PICK = ("procedure", "product")  # 한 고르기(시술 ∪ 제품)
PICK_TABLES = ("procedure", "modality", "procedure_case", "product", "name")  # BK1 「관심」 답 = 이 표 값이 새로 듦
# 보기 칸(받는 함수 쪽 칸 이름 그대로) · 표 → 칸
SLOT_OF = {"concern": "concerns", "site": "sites", "modality": "subjects", "procedure": "subjects",
           "procedure_case": "subjects", "product": "subjects"}
TERMINAL = (es.OUT, es.NO_ENTRY, es.ABORTED)  # 세 종료 상태


def empty_names() -> dict:
    return {s: [] for s in NAME_SLOTS}


def empty() -> dict:
    return {**empty_names(), "conditions": {s: [] for s in COND_SLOTS}, "items": [], "sites": [], "zero": None,
            "unresolved": []}


def names_of(m: dict | None) -> dict:
    m = m or {}
    return {s: list(m.get(s) or []) for s in NAME_SLOTS}


def is_empty(c: dict | None) -> bool:
    return not c or not any(c.get(s) for s in COND_SLOTS)


def last(turns: list[dict]) -> dict:
    """마지막 성공 맺는 줄의 `consult.memo`(없으면 빈 메모) — 오류 턴은 메모를 바꾸지 않는다."""
    for t in reversed(turns):
        m = (t.get("consult") or {}).get("memo")
        if t.get("error") is None and isinstance(m, dict):
            return {**empty(), **m}
    return empty()


def _key(v: dict) -> str:
    return f"{v.get('table')}:{v.get('code')}"


def keys(c: dict | None) -> set[str]:
    return {_key(v) for s in COND_SLOTS for v in (c or {}).get(s) or []}


def changed(prev: dict, now: dict) -> dict:
    """칸마다 앞 → 뒤 이름 차이(장부 `understand.changed` · 기록 칸)."""
    out: dict = {}
    for s in NAME_SLOTS:
        a, b = set(prev.get(s) or []), set(now.get(s) or [])
        if a != b:
            out[s] = {"added": sorted(b - a), "removed": sorted(a - b)}
    return out


def new_values(prev_c: dict | None, now_c: dict | None) -> set[str]:
    """이번 턴 메모 조건에 새로 든 값(`table:code`) — 빈 칸 순위 · D10."""
    return keys(now_c) - keys(prev_c)


async def count(c: dict, items) -> tuple[list[str], dict | None]:
    """셈 · 0 — ① `codes` = 셈 ② 고르기 값이 둘 이상이거나 셈이 0 이면 값마다(고르기 = {v}) 셈이 0 인 값 ③ 셈이 0 이면
    held(앞 목록 그대로 · 까닭 = 0 인 값). → (셈, `zero` 표지 | None)."""
    if is_empty(c):
        return [], None
    codes = await items(c)
    picks = [v for s in PICK for v in c.get(s) or []]
    values: list[dict] = []
    if len(picks) >= 2 or not codes:
        for v in picks:
            one = {**c, **{s: [x for x in c.get(s) or [] if _key(x) == _key(v)] for s in PICK}}
            if not await items(one):
                values.append({"table": v["table"], "code": v["code"], "name": v.get("name") or ""})
    held = not codes
    return list(codes), ({"values": values, "held": held} if values or held else None)


def answered(prev_ask: dict | None, new: set[str]) -> bool | None:
    """앞 물음에 답했나 = 물은 선택지 값이 이번 턴 새로 든 값에 들어옴 · 선택지 없는 「관심」(BK1)은 고르기 값이 새로 듦."""
    if not prev_ask:
        return None
    opts = {f"{o.get('table')}:{o.get('code')}" for o in prev_ask.get("options") or []}
    if opts:
        return bool(opts & new)
    return any(v.split(":", 1)[0] in PICK_TABLES for v in new)


# ---------- 보기(받는 함수 쪽 칸 이름) ----------


def view(m: dict | None, asked: list[dict] | None = None, shown: dict | None = None) -> dict:
    """보기 — `concerns` · `sites` · `subjects`(= 조건 칸의 고민 · 부위 · 시술 + 제품의 gold 값) · `focus`(고민 첫 값) ·
    `asked` · `shown`(대화 기록 — 상태 아님). 저장 0. `m` = 조건 칸을 가진 dict(WP-6 — 이번 목록을 지은 `list_from`)."""
    c = (m or {}).get("conditions") or {}

    def items(slots: tuple[str, ...]) -> list[dict]:
        return [{"table": v["table"], "code": v["code"], "name": v.get("name") or "", "turn": 0}
                for s in slots for v in c.get(s) or [] if v.get("table") in SLOT_OF]

    concerns = items(("concern",))
    return {"concerns": concerns, "sites": items(("site",)), "subjects": items(PICK),
            "focus": concerns[0]["code"] if concerns else None, "procedures": [], "concern_sites": [],
            "all_concerns": [{"table": "concern", "code": v["code"], "name": v["name"]} for v in concerns],
            "asked": list(asked or []),
            "shown": {"synergy": list((shown or {}).get("synergy") or [])}}


def node(it: dict) -> str:
    return f"{it['table']}:{it['code']}"


def find(v: dict, table: str, code: str) -> dict | None:
    slot = SLOT_OF.get(table)
    if not slot:
        return None
    return next((x for x in v.get(slot) or [] if x.get("table") == table and x.get("code") == code), None)


def axis_items(v: dict, slot: str) -> list[dict]:
    """조회 축 = 그 칸 값 전부."""
    return [x for x in v.get(slot) or [] if x.get("table")]


def focus_item(v: dict) -> dict | None:
    f = v.get("focus")
    return next((x for x in v.get("concerns") or [] if x["code"] == f), None) if f else None
