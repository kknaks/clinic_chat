"""② 1차 상담사 호출(SPEC-008 UC1 ~ UC10 · FL1 · FL3 · FL4 · WP-5 · D1).

- `claude -p` 한 번 · 세션을 남기지 않는다(`--no-session-persistence` — `--resume` · `--session-id` · `--fallback-model` 없음) ·
  격리 인자는 답 실행기와 같은 값(`llm/cli.py` 의 `DISALLOWED_TOOLS` 를 그대로 import — 두 벌 금지) · 턴 메시지는 stdin ·
  cwd = 답 실행기의 고정 cwd(UC2). thinking 끔(`CHAT_PICK_THINKING=off`) = `--settings {"alwaysThinkingEnabled": false}` +
  env `MAX_THINKING_TOKENS=0`(`llm/cli.py` 의 추론 끔 꼴 — E8-0 실측으로 정함).
- 시스템 글 = `pick.rules[]` 를 줄바꿈으로 이은 글 + 빈 줄 + 이름 목록(코드 0 · UC5 — 턴 · 대화와 무관).
- 턴 메시지(WP-5) = 대화(성공 턴 전부 · 가까운 n 턴에만 앞 답 요약 · 보여 준 리스트) · # 상담 메모(세 칸 이름) ·
  # 이번 말 안 명동점 이름 · # 누른 것 · # 이번 말.
- 실패(FL1): 시간 초과 → `timeout` · 종료 코드 · 인증 · 프로세스 → `cli` · 재시도 0(FL3). JSON 깨짐은 `call_parsed` 가 한 번 더
  부른다(D1).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from clinic_chat.consult import memo as mm
from clinic_chat.consult.entry_list import TABLE_TITLES, TABLES, EntryList
from clinic_chat.llm.cli import DISALLOWED_TOOLS, OFF_SETTINGS
from clinic_chat.llm.cli_process import child_env, run_cli

THINKING_OFF_ENV = {"MAX_THINKING_TOKENS": "0"}


@dataclass
class Raw:
    output_raw: str = ""
    ms: float | None = None
    api_ms: float | None = None
    usage: dict = field(default_factory=dict)
    models: list[str] = field(default_factory=list)
    error: dict | None = None


def system_text(pick: dict, el: EntryList) -> str:
    return "\n".join(pick["rules"]) + "\n\n" + names_text(el)


def args(s, system: str) -> list[str]:
    a = [
        s.claude_cli_bin,
        "-p",
        "--model",
        s.chat_pick_model,
        "--effort",
        s.chat_pick_effort,
        "--max-turns",
        "1",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--system-prompt",
        system,
        "--setting-sources",
        "",
        "--tools",
        "",
        "--disallowedTools",
        DISALLOWED_TOOLS,
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--permission-mode",
        "bypassPermissions",
    ]
    if s.chat_pick_thinking == "off":
        a += ["--settings", json.dumps(OFF_SETTINGS)]
    return a


def env(s) -> dict[str, str]:
    return child_env(dict(THINKING_OFF_ENV) if s.chat_pick_thinking == "off" else {})


def names_text(el: EntryList) -> str:
    """WP-5 — 1차 시스템 글 끝 이름 목록(코드 없음 · 표마다 `## 표 이름` · `이름 (= 별칭, …)` · 표 순서 = `TABLES`)."""
    lines: list[str] = []
    for t in TABLES:
        lines.append(f"## {TABLE_TITLES[t]}")
        for (tt, _), it in el.items.items():
            if tt == t:
                lines.append(it.name + (f" (= {', '.join(it.aliases)})" if el.aliases and it.aliases else ""))
    return "\n".join(lines)


def _nm(el: EntryList | None, table: str, code: str, name: str = "") -> str:
    """이름만(코드 0 — WP-5)."""
    return name or (el.name(table, code) if el else "") or code


def _list_text(lst: dict, max_n: int, el) -> str:
    """장부 `list` 를 화면에 그린 차례 — ① 관심 대상 · ② 계열 → 시술(내려온 시술 포함) · ③ 시너지. 번호는 손님이 세는
    항목 줄(관심 대상 · 시술 · 시너지 상대)에만 단다 — 계열은 번호 없는 머리 `[이름]`. 앞에서 `max_n` 개."""
    parts: list[str] = []
    seen: set[tuple[str, str]] = set()
    k = 0

    def item(t: str, c: str, n: str) -> None:
        nonlocal k
        if t and c and (t, c) not in seen and k < max_n:
            seen.add((t, c))
            k += 1
            parts.append(f"{k}) {_nm(el, t, c, n)}")

    for x in lst.get("interest") or []:
        item(x.get("table") or "", x.get("code") or "", x.get("name") or "")
    for c in lst.get("concerns") or []:
        for m in [*(c.get("modalities") or []), *(c.get("descended") or [])]:
            if k >= max_n:
                break
            if m.get("modality_code"):
                parts.append(f"[{_nm(el, 'modality', m['modality_code'], m.get('modality_name') or '')}]")
            for p in m.get("procedures") or []:
                item("procedure", p.get("procedure_code") or "", p.get("procedure_name") or "")
    for b in lst.get("synergy") or []:
        for p in [*(b.get("inside") or []), *(b.get("outside") or [])]:
            item(p.get("table") or "", p.get("code") or "", p.get("name") or "")
    return " ".join(parts) if k else ""


def _ok(row: dict) -> bool:
    u = (row.get("consult") or {}).get("understand")
    return row.get("error") is None and u is not None and u.get("error") is None


def memo_lines(m: dict | None, h: dict) -> list[str]:
    """앞 상담 메모(세 칸 이름) — 빈 칸은 줄 0 · 메모가 비면 머리도 0."""
    labels = h.get("memo_slots") or {}
    rows = [f"{labels.get(s, s)}: {', '.join(m[s])}" for s in mm.NAME_SLOTS if (m or {}).get(s)]
    return [h.get("memo") or "#", *rows] if rows else []


def turn_message(
    turns: list[dict], question: str, pick: dict, s, el: EntryList | None = None, *,
    memo: dict | None = None, names: list[str] | None = None, pressed: list[str] | None = None,
    shown: list[str] | None = None, cart: list[str] | None = None,
) -> str:
    """WP-5 — 대화 지금까지(성공 턴 · 가까운 n 턴에만 앞 답 요약 · 보여 준 리스트 · 물은 선택지) · # 상담 메모(앞 메모 세 칸 이름) ·
    # 이번 말 안 명동점 이름 · # 누른 것 · # 이번 말. 코드 0."""
    h, mk = pick["headers"], pick["marks"]
    rows = [t for t in turns if (t.get("consult") or {}).get("understand") is not None or t.get("error") is not None]
    ok_idx = [i for i, t in enumerate(rows) if _ok(t)]
    near = set(ok_idx[-s.chat_pick_context_turns :]) if s.chat_pick_context_turns > 0 else set()
    lines: list[str] = []
    if rows:
        lines.append(h["history"])
        had_list = False
        for i, t in enumerate(rows):
            q = t.get("question") or ""
            if not _ok(t):  # FL4 — 실패 턴은 손님 말 + 표지
                lines.append(f"{t['turn']}. {h['user']} {q} {mk['failed']}")
                continue
            c = t.get("consult") or {}
            lines.append(f"{t['turn']}. {h['user']} {q}")
            ask = c.get("ask")
            if ask and ask.get("options"):
                lines.append(
                    f"   {h['options']} "
                    + " / ".join(
                        f"{k}) {_nm(el, o.get('table') or '', o.get('code') or '', o.get('name') or '')}"
                        for k, o in enumerate(ask["options"], 1)
                    )
                )
            if i in near:
                ans = (t.get("answer") or "")[: s.chat_pick_answer_chars]
                if ans:
                    lines.append(f"   {h['answer']} {ans}")
                lst = t.get("list")
                if lst is not None:
                    txt = _list_text(lst, s.chat_pick_list_max, el)
                    if txt:
                        lines.append(f"   {h['list']} {txt}")
                elif had_list:
                    lines.append(f"   {h['list']} {mk['same_list']}")
            if t.get("list") is not None:
                had_list = True
    lines += memo_lines(memo, h)
    if shown:  # WP-7 — 지금 화면 진료항목(번호 = 화면 차례 · 이름만)
        lines.append(h.get("shown") or "#")
        lines.append(" ".join(f"{k}) {x}" for k, x in enumerate(shown, 1)))
    if cart:
        lines.append(h.get("cart") or "#")
        lines.append(" · ".join(cart))
    if names:
        lines.append(h.get("names") or "#")
        lines.append(" · ".join(dict.fromkeys(names)))
    if pressed:
        lines.append(h.get("pressed") or "#")
        lines.append(" · ".join(dict.fromkeys(pressed)))
    lines.append(h["utterance"])
    lines.append(question)
    return "\n".join(lines)


def _cli_out(text: str) -> dict | None:
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if isinstance(d, list):
        d = next((x for x in reversed(d) if isinstance(x, dict) and x.get("type") == "result"), None)
    return d if isinstance(d, dict) else None


async def call(
    s, system: str, message: str, *, argv: list[str] | None = None, child: dict[str, str] | None = None
) -> Raw:
    """UC2 · UC9 · FL1 · FL3 — 한 번만 부른다(재시도 0). `argv` · `child` = 실측(E8-0)에서 인자 · env 를 바꿀 때만."""
    t0 = time.perf_counter()
    buf: list[str] = []
    out = Raw()
    try:
        res = await run_cli(
            argv or args(s, system),
            cwd=str(s.chat_cli_cwd_path()),
            env=child if child is not None else env(s),
            timeout_s=s.chat_pick_timeout_sec,
            on_line=buf.append,
            stdin_text=message,
        )
    except Exception as e:  # noqa: BLE001 — 프로세스를 못 띄움 = cli
        out.ms = round((time.perf_counter() - t0) * 1000, 1)
        out.error = {"kind": "cli", "detail": type(e).__name__}
        return out
    out.ms = round((time.perf_counter() - t0) * 1000, 1)
    if res.timed_out:
        out.error = {"kind": "timeout", "detail": f"{s.chat_pick_timeout_sec}s"}
        return out
    d = _cli_out("".join(buf))
    if res.returncode != 0 or d is None or d.get("is_error"):
        tail = (res.stderr_tail or [""])[-1][:200] if res.stderr_tail else ""
        out.error = {"kind": "cli", "detail": f"exit={res.returncode}" + (f" {tail}" if tail else "")}
        if d is not None:
            out.output_raw = str(d.get("result") or "")[:2000]
        return out
    out.output_raw = str(d.get("result") or "")
    out.api_ms = d.get("duration_api_ms")
    u = d.get("usage") or {}
    th = (u.get("output_tokens_details") or {}).get("thinking_tokens")
    out.usage = {
        "input_tokens": u.get("input_tokens"),
        "cache_creation_input_tokens": u.get("cache_creation_input_tokens"),  # SPEC-011 LG4 — 버리던 캐시 쓰기 토큰
        "cache_read_input_tokens": u.get("cache_read_input_tokens"),
        "output_tokens": u.get("output_tokens"),
        "thinking_tokens": th,
    }
    out.models = list((d.get("modelUsage") or {}).keys())
    return out


def _usage_sum(a: dict | None, b: dict | None) -> dict:
    """두 호출 토큰 합(칸마다 · 둘 다 비면 None)."""
    a, b = a or {}, b or {}
    out = {}
    for k in set(a) | set(b):
        xs = [v for v in (a.get(k), b.get(k)) if isinstance(v, (int, float))]
        out[k] = sum(xs) if xs else None
    return out


@dataclass
class Got:
    """D1 결과 — `parsed` 가 None 이면 `error`(앞 주제 목록 그대로 · 첫 턴이면 「입구 없음」 은 부르는 쪽 몫)."""
    raw: Raw
    parsed: dict | None = None
    error: dict | None = None
    retry: dict | None = None  # 장부 `understand.retry` {kind, first_raw, first_ms, ok}


async def call_parsed(s, system: str, message: str) -> Got:
    """D1 — 부르고 받는다(`verify.parse` · 끝 완결 객체). JSON 이 깨졌으면 같은 입력으로 **한 번 더** 부른다(토큰은 두 호출 합).
    시간 초과 · CLI 오류는 다시 부르지 않는다(FL3)."""
    from clinic_chat.consult import verify as vf

    def take(r: Raw) -> tuple[dict | None, dict | None]:
        if r.error is not None:
            return None, r.error
        try:
            return vf.parse(r.output_raw), None
        except vf.UnderstandJSONError as e:
            return None, {"kind": "json", "detail": str(e)}

    raw = await call(s, system, message)
    parsed, err = take(raw)
    if err is None or err.get("kind") != "json":
        return Got(raw, parsed, err)
    first = raw
    raw = await call(s, system, message)
    raw.usage = _usage_sum(first.usage, raw.usage)
    parsed, err = take(raw)
    return Got(raw, parsed, err, {"kind": "json", "first_raw": first.output_raw or "", "first_ms": first.ms,
                                  "ok": err is None})
