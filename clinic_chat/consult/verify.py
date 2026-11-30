"""③ 1차 출력 받기(WP-5 — 1차 = 상담사 · 메모 = 상품 · 시술 · 부위 · 고민 네 칸 이름 · WP-8 고민 칸 = 고민 · 효과).

1차는 이번 말까지 반영한 **상담 메모 전체**(이름) · 이번 말이 묻는 것(`ask`) · `out` 을 낸다. 앱은 뜻을 해석하지 않고 데이터만 본다:
D1 JSON 받기(끝 완결 객체 · 재호출은 `understand.call_parsed`) → 이름 풀이(gold 목록 이름 · 별칭 → 코드 · 같은 이름은 넓은 것 하나
(D3 넓히기 재사용) · 없으면 명동점 이름(D6 이름 일치) · 그래도 없으면 풀지 못한 이름으로 기록) → 말만 턴(메모가 같고 · `ask` 빔 ·
`out` false → `talk`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from clinic_chat.consult import memo as mm
from clinic_chat.consult.entry_list import TABLES, EntryList

WIDE = ("modality", "procedure", "product")  # D3 — 넓은 것부터
SLOT_TABLES = {  # 칸 → 이름을 찾는 표(차례)
    "site": ("site",),
    "concern": ("concern", "effect"),  # WP-8 — 고민 칸 = gold 고민 · 효과 이름(효과 표 = 「타이트닝」 같은 이름)
    "procedure": ("modality", "procedure", "procedure_case", "product"),
    "product": ("modality", "procedure", "product", "procedure_case"),
    None: TABLES,  # `ask.about` — 표를 가리지 않음
}


class UnderstandJSONError(ValueError):
    pass


@dataclass
class Accepted:
    names: dict = field(default_factory=mm.empty_names)  # 메모 네 칸 이름(1차 값 그대로 · 같은 이름 한 번)
    conditions: dict = field(default_factory=lambda: {s: [] for s in mm.COND_SLOTS})  # 풀린 값(셈 입력)
    unresolved: list[dict] = field(default_factory=list)  # {slot, name} — gold · 명동점 이름 어디에도 없음
    about: list[str] = field(default_factory=list)  # 1차 `ask.about`(이름)
    ask_site: list[str] = field(default_factory=list)  # 1차 `ask.site`(이름)
    ask_concern: list[str] = field(default_factory=list)  # 1차 `ask.concern`(이름)
    list_conditions: dict = field(default_factory=lambda: {s: [] for s in mm.COND_SLOTS})  # 이번 목록을 지은 값
    list_from: str = "memo"  # "ask"(이번 대상 값이 하나라도 풀림) · "memo"(메모 전체)
    targets: list[dict] = field(default_factory=list)  # 2차 대상 {table, code, name} = 목록 조건 칸의 시술 · 제품 · 고민
    question: str = ""  # 1차 `ask.question`(3차에 그대로)
    out: bool = False
    turn_kind: str = "new"  # "talk" · "new"
    kinds: list[str] = field(default_factory=list)  # 2차 기본 묶음(1차 칸 아님 · 늘 빔)
    cart: list[dict] = field(default_factory=list)  # WP-7 · WP-8 — 1차 `cart` [{name, option}](담아 달라고 한 진료항목 · 말한 회차 · 샷)

    def view(self) -> dict:
        """장부 `consult.understand.accepted`."""
        return {"memo": self.names, "conditions": self.conditions, "unresolved": self.unresolved,
                "about": self.about, "site": self.ask_site, "concern": self.ask_concern,
                "list_from": self.list_from, "targets": self.targets, "question": self.question, "out": self.out,
                "cart": self.cart,
                "turn_kind": self.turn_kind}

    def list_view(self) -> dict:
        """장부 `consult.list_from` — 이번 목록 · 2차 대상을 지은 값(이름 · 풀린 값 · 어디서)."""
        return {"about": self.about, "site": self.ask_site, "concern": self.ask_concern, "from": self.list_from,
                "conditions": self.list_conditions}


def norm(s: str) -> str:
    """허브 R1 과 같은 식(공백 연속 제거 + 소문자 · 다른 정규화 없음)."""
    return re.sub(r"\s+", "", s or "").lower()


ALIAS_FORM = re.compile(r"^(?P<head>.+?)\s*\(=\s*(?P<alias>[^()]*)\)\s*$")  # 1차 입력 이름 목록 줄 꼴(understand.names_text)
NUM_FORM = re.compile(r"^\d+\)\s*(?P<name>.+)$")  # 「# 화면 진료항목」 · 선택지 · 목록 줄 꼴 「k) 이름」
CODE_FORM = re.compile(r"^(?P<name>.+?)\((?:[a-z_]+:)?[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+\)\s*$")  # 「# 누른 것」 줄 꼴 「이름(코드)」


def _bare(name: str) -> tuple[str, list[str]]:
    """표기 벗기기 → (이름, 별칭들). 「k) 이름」 · 「이름(코드)」 · 「이름 (= 별칭, …)」(입력 줄 꼴)만."""
    x = name.strip()
    for rx in (NUM_FORM, CODE_FORM):
        m = rx.match(x)
        if m:
            x = m.group("name").strip()
    m = ALIAS_FORM.match(x)
    if m:
        return m.group("head").strip(), [a.strip() for a in m.group("alias").split(",") if a.strip()]
    return x, []


def name_forms(name: str) -> list[str]:
    """WP-10 — 1차가 입력 줄 표기째 낸 이름의 풀이 후보(차례): 그대로 → 벗긴 이름 → 별칭들. 표기만 벗긴다(뜻 판단 0)."""
    head, aliases = _bare(name)
    return list(dict.fromkeys(x for x in (name.strip(), head, *aliases) if x))


def clean_name(name: str) -> str:
    """메모 · cart 에 둘 이름 = 표기를 벗긴 이름(다음 턴 1차 입력 메모 줄이 같은 꼴을 되풀이하지 않게)."""
    return _bare(name)[0] or name


def last_object(text: str) -> dict | None:
    """D1 — 글 안의 맨 끝 완결 JSON 객체(`memo` 칸이 있는 것) — 없으면 None."""
    dec = json.JSONDecoder()
    found, i = None, text.find("{")
    while i >= 0:
        try:
            d, end = dec.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(d, dict) and "memo" in d:
            found = d
        i = text.find("{", end)
    return found


def parse(output_raw: str) -> dict:
    """D1 — 첫 `{` 부터 마지막 `}` 까지. 그 범위가 JSON 이 아니면 **맨 끝 완결 객체**. `memo` 가 객체가 아니면 깨짐(`shape`)."""
    i, j = (output_raw or "").find("{"), (output_raw or "").rfind("}")
    if i < 0 or j < i:
        raise UnderstandJSONError("no_object")
    try:
        d = json.loads(output_raw[i : j + 1])
    except ValueError as e:
        d = last_object(output_raw[i : j + 1])
        if d is None:
            raise UnderstandJSONError("json") from e
    if not isinstance(d, dict):
        raise UnderstandJSONError("not_object")
    if not isinstance(d.get("memo"), dict):
        raise UnderstandJSONError("shape")
    return d


def parsed_view(d: dict) -> dict:
    """장부 `consult.understand.parsed` — 읽은 그대로."""
    return {k: d.get(k) for k in ("memo", "ask", "out", "cart")}


def _strs(raw: object) -> list[str]:
    xs = raw if isinstance(raw, list) else ([raw] if isinstance(raw, str) else [])
    return list(dict.fromkeys(clean_name(x) for x in xs if isinstance(x, str) and x.strip()))  # WP-10 — 표기 벗김


@dataclass
class Index:
    """이름(`norm`) → gold 값 · 명동점 이름 → 진료항목(턴마다 한 번 짓는다)."""
    by_name: dict[str, list[tuple[str, str]]]
    wide: dict[str, tuple[str, str]]


def index(el: EntryList) -> Index:
    by: dict[str, list[tuple[str, str]]] = {}
    for (t, c), it in el.items.items():
        for n in (it.name, *it.aliases):
            k = norm(n)
            if k and (t, c) not in by.setdefault(k, []):
                by[k].append((t, c))
    return Index(by, wide_index(el))


def wide_index(el: EntryList) -> dict[str, tuple[str, str]]:
    """D3 — gold 목록에서 이름(`norm`)마다 가장 넓은 계열 · 시술 · 제품(계열 > 시술 > 제품 · 같은 표면 목록 차례 처음 것)."""
    out: dict[str, tuple[str, str]] = {}
    for (t, c), it in el.items.items():
        if t not in WIDE:
            continue
        k = norm(it.name)
        if k and (k not in out or WIDE.index(t) < WIDE.index(out[k][0])):
            out[k] = (t, c)
    return out


def _gold(name: str, slot: str | None, el: EntryList, ix: Index) -> tuple[str, str] | None:
    """gold 값 하나 — `table:code` 로 왔으면 그대로(목록에 있을 때) · 이름(별칭)이면 칸의 표 차례로 · 고르기 칸은 같은 이름의
    가장 넓은 값(D3)."""
    t, sep, c = name.partition(":")
    if sep and t in TABLES and el.has(t, c.strip()):
        return t, c.strip()
    k = norm(name)
    tables = SLOT_TABLES.get(slot, TABLES)
    if slot != "site" and k in ix.wide and ix.wide[k][0] in tables:
        return ix.wide[k]
    hits = ix.by_name.get(k) or []
    for tb in tables:
        for x in hits:
            if x[0] == tb:
                return x
    return None


def _branch(name: str, kos) -> dict | None:
    """명동점 이름(진료항목 · 시술 묶음 이름 · D6 이름 일치) — 이름 전체가 그 이름일 때만 → `{table: "name", items}`."""
    if kos is None:
        return None
    from clinic_chat.consult import detect as dt

    k = norm(name)
    for h in dt.name_hits(kos, name):
        if norm(h.name) == k and h.items:
            return {"table": "name", "code": h.name, "name": h.name, "items": list(h.items)}
    return None


def resolve(name: str, slot: str | None, el: EntryList, ix: Index, kos=None) -> dict | None:
    """이름 하나 → 값 `{table, code, name(, items)}` | None(풀지 못함). WP-10 — 입력 줄 표기째 온 이름은 후보(`name_forms`)
    차례로 — 후보마다 gold → 명동점 이름."""
    for nm in name_forms(name):
        g = _gold(nm, slot, el, ix)
        if g is not None:
            return {"table": g[0], "code": g[1], "name": el.name(*g)}
        if slot not in ("site", "concern"):
            b = _branch(nm, kos)
            if b is not None:
                return b
    return None


def _cond_slot(v: dict, slot: str) -> str:
    """값이 들 조건 칸 — 부위 = site · 제품 표 = product · 그 밖(계열 · 시술 · 케이스 · 명동점 이름) = procedure(표가 정함)."""
    if slot == "site" or v["table"] == "site":
        return "site"
    if v["table"] in ("concern", "effect"):
        return "concern"
    return "product" if v["table"] == "product" else "procedure"


def _targets_of(vals: list[dict], kos) -> list[dict]:
    """2차 대상(gold 값 · 부위 빼고) — 명동점 이름 값은 그 진료항목의 허브 시술 코드로(매핑 데이터)."""
    out: list[dict] = []
    seen: set[str] = set()
    for v in vals:
        if v["table"] == "name":
            for c in v.get("items") or []:
                it = (kos.item.get(c) if kos is not None else None) or {}
                for p in (it.get("hub") or {}).get("procedure_codes") or []:
                    x = {"table": "procedure", "code": p, "name": ""}
                    if mm.node(x) not in seen:
                        seen.add(mm.node(x))
                        out.append(x)
            continue
        if v["table"] in TABLES and mm.node(v) not in seen:
            seen.add(mm.node(v))
            out.append({"table": v["table"], "code": v["code"], "name": v.get("name") or ""})
    return out


def cart_of(raw: object) -> list[dict]:
    """WP-8 — 1차 `cart` → [{name, option}](이름만 온 글 줄은 option "" · 같은 (이름, 옵션) 한 번)."""
    xs = raw if isinstance(raw, list) else ([raw] if raw else [])
    out: list[dict] = []
    for x in xs:
        if isinstance(x, str):
            x = {"name": x}
        if not isinstance(x, dict) or not isinstance(x.get("name"), str) or not x["name"].strip():
            continue
        o = x.get("option")
        e = {"name": clean_name(x["name"]), "option": o.strip() if isinstance(o, str) else ""}  # WP-10 — 표기 벗김
        if e not in out:
            out.append(e)
    return out


def accept(parsed: dict, el: EntryList, *, prev: dict | None, kos=None) -> Accepted:
    """1차 출력 → `Accepted`. `prev` = 앞 턴 장부 메모(말만 턴 판단 · 기록)."""
    acc = Accepted()
    ix = index(el)
    raw = parsed.get("memo") or {}
    seen: set[str] = set()
    for slot in mm.NAME_SLOTS:
        acc.names[slot] = _strs(raw.get(slot))
        for nm in acc.names[slot]:
            v = resolve(nm, slot, el, ix, kos)
            if v is None:
                acc.unresolved.append({"slot": slot, "name": nm})
                continue
            if mm.node(v) in seen:
                continue
            seen.add(mm.node(v))
            acc.conditions[_cond_slot(v, slot)].append(v)
    ask = parsed.get("ask") if isinstance(parsed.get("ask"), dict) else {}
    acc.about, acc.ask_site, acc.ask_concern = (_strs(ask.get(k)) for k in ("about", "site", "concern"))
    q = ask.get("question")
    acc.question = q.strip() if isinstance(q, str) else ""
    acc.out = parsed.get("out") is True
    acc.cart = cart_of(parsed.get("cart"))
    # WP-6 — 이번 대상(ask) 값으로 목록 조건 칸을 짓는다 · 하나도 안 풀리면 메모 전체(데이터)
    lc = {s: [] for s in mm.COND_SLOTS}
    got: set[str] = set()
    for slot, names in ((None, acc.about), ("site", acc.ask_site), ("concern", acc.ask_concern)):
        for nm in names:
            v = resolve(nm, slot, el, ix, kos)
            if v is not None and mm.node(v) not in got:
                got.add(mm.node(v))
                lc[_cond_slot(v, slot or "")].append(v)
    if mm.is_empty(lc):
        lc, acc.list_from = {s: list(acc.conditions[s]) for s in mm.COND_SLOTS}, "memo"
    else:
        acc.list_from = "ask"
    acc.list_conditions = lc
    acc.targets = _targets_of([v for s in ("concern", *mm.PICK) for v in lc[s]], kos)
    if el is not None:
        for t in acc.targets:
            t["name"] = t["name"] or el.name(t["table"], t["code"])
    same = mm.keys(acc.conditions) == mm.keys((prev or {}).get("conditions")) and \
        mm.names_of(acc.names) == mm.names_of(prev)
    if same and not (acc.about or acc.ask_site or acc.ask_concern or acc.question or acc.out or acc.cart):
        acc.turn_kind = "talk"
    return acc
