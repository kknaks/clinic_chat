"""한 턴 흐름(SPEC-004 §4-2 TF2 ~ TF6 · §4-3 · WORK-011 §12 · 검수 W-6 · W-8 · N-6).

걷기(시험 앱 B 와 같은 `walk()` — 앞 턴 대상만 `carry` · Jev 지시는 상담 프롬프트의 `jev_front`) → 재료(대화 번호 · 덧붙이기)
→ 메시지 크기 확인(넘으면 `FT5` 실행 중단 — `list` 를 보내기 **전에** 잰다 · N-6) → `list` · `sites`(LLM 을 기다리지 않음)
→ 실행기 한 번(`delta` 는 꼬리 표식 앞까지만) → `done`(꼬리 뗀 본문) 또는 `turn_error` → 맺는 줄.
턴은 구독자와 무관하게 서버 작업으로 끝까지 돈다(W-6) · 취소 라우트는 없다.

0.2(SPEC-005 §3-1 L1 ~ L9 · WORK-012 §5): 대화가 켠 상태(`Conv.consult_state == "on"`)일 때만 `_Consult` 가 끼어든다 —
L2 든 후보 뒤에 걸린 선택지 · L3 거둠 요청을 걷기와 함께 · L4 객체 갱신(세 종료 상태 턴에도) · L5 객체 기준 조회 · 시너지 ·
L7 빈 칸 하나 · 재료 뒤 요약 줄 · L6 객체 기준 `list` · `sites`(바뀐 것이 있을 때만 · 세 종료 상태 턴에는 안 보냄) ·
L9 장부 `consult{…}`. 끈 상태는 0.1 의 줄 그대로 돈다.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from clinic_chat import progress
from clinic_chat.columns.base import Deps
from clinic_chat.columns.col_b import NO_B_ON, Walk, b_trace, walk
from clinic_chat.config import Settings
from clinic_chat.consult import blanks as blanks_mod
from clinic_chat.consult import carry as carry_mod
from clinic_chat.consult import cart as cart_mod
from clinic_chat.consult import close as close_mod
from clinic_chat.consult import detect as dt
from clinic_chat.consult import entry_list as el_mod
from clinic_chat.consult import fetch_read as fr_mod
from clinic_chat.consult import images as img_mod
from clinic_chat.consult import items_view as iv_mod
from clinic_chat.consult import kos_block as kb_mod
from clinic_chat.consult import material as mat
from clinic_chat.consult import material_read as mr_mod
from clinic_chat.consult import memo as mm
from clinic_chat.consult import modal as modal_mod
from clinic_chat.consult import plan as plan_mod
from clinic_chat.consult import site_index as si_mod
from clinic_chat.consult import synergy as syn_mod
from clinic_chat.consult import turn_kind as tk
from clinic_chat.consult import understand as und
from clinic_chat.consult import verify as vf_mod
from clinic_chat.consult import voice as voice_mod
from clinic_chat.consult.kos_map import KosMap
from clinic_chat.consult.ledger import Conv, Ledger
from clinic_chat.consult.listing import build_list, list_codes, state_list
from clinic_chat.consult.prompt import file_sha
from clinic_chat.consult.render import Render, state_view
from clinic_chat.consult.sites import build_sites
from clinic_chat.consult.steps import Steps
from clinic_chat.consult.tail import TailFilter, split_close, split_tail
from clinic_chat.consult.verify import Accepted
from clinic_chat.llm.chat import ChatLLM
from clinic_chat.runs import app_commit
from clinic_chat.walk import end_state as es
from clinic_chat.walk.kinds import KIND_NAME
from clinic_chat.walk.material import Material
from clinic_chat.walk.ranges import OFFER_NAME

Push = Callable[[str, str], None]


@dataclass
class Ctx:
    settings: Settings
    ledger: Ledger
    render: Render
    llm: ChatLLM
    deps_factory: Callable[[Settings], Deps] = Deps.from_settings
    extra: dict[str, Any] = field(default_factory=dict)
    kos: KosMap | None = None  # 0.5 — 매핑 JSON v3 색인(서버 시작 때 한 번 · JS1)


def fig_re(marker: str):
    """CH3 — 프롬프트 `kos.fig_marker`(예 `[[…:{code}]]`)의 줄 꼴 정규식(코드 = MEC-000)."""
    import re

    pre, _, post = marker.partition("{code}")
    return re.compile(r"^[ \t]*" + re.escape(pre) + r"(MEC-\d{3})" + re.escape(post) + r"[ \t]*$", re.M)


_COUNTRY: dict[str, dict[str, str]] = {}  # 0.5 CD6 — gold_hash → 제품 국가(프로세스 캐시)
_CASE_SITE: dict[tuple[str, str], str] = {}  # SPEC-012 HF2 — (gold_hash, 케이스) → 케이스 부위 코드(프로세스 캐시)


def asked_history(turns: list[dict]) -> list[dict]:
    """SPEC-013 §3-3 — `asked` = 대화 기록(되묻기 횟수 · 상태 아님): 성공 턴 장부 `consult.ask` 를 차례로 되읽는다.
    준 물음을 답 끝에서 묻지 않았으면(끝맺음 `ask` · 말한 수 0 — W-8) 세지 않는다."""
    out: list[dict] = []
    for t in turns:
        c = t.get("consult") or {}
        a = c.get("ask")
        if t.get("error") is not None or not a or not a.get("slot"):
            continue
        cl = c.get("close") or {}
        if cl.get("by") == "ask" and cl.get("said") == 0:
            continue
        out.append({"slot": a["slot"], "about": a.get("about"), "turn": t.get("turn"),
                    "options": [{k: o.get(k) for k in ("table", "code", "name")} for o in a.get("options") or []],
                    "answered": None})
    return out


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def targets_of(w) -> list[dict]:
    f = w.front
    out = []
    for e in (f.entries if f else []):
        if e.table == OFFER_NAME:
            continue
        x = {"table": e.table, "code": e.code, "name": e.name, "by": e.by}
        if e.by == "carried" and e.read_as:
            x["read_as"] = {"by": "carry", "from_turn": e.read_as.get("from_turn")}
        elif e.read_as and e.read_as.get("by") == "abbr+carry":  # 0.3 검수 W-3 ⓐ
            x["read_as"] = {"by": "abbr+carry"}
        out.append(x)
    return out


TOKEN_KEYS = (("input", "input_tokens"), ("output", "output_tokens"), ("cache_creation", "cache_creation_input_tokens"),
              ("cache_read", "cache_read_input_tokens"))


def _int_or_none(v: Any) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def call_tokens(cs, llm_res: dict | None) -> dict:
    """11-23 「호출마다 토큰 기록」 — 장부 `tokens`: 옛 칸(답 호출 usage 평평한 꼴 — `token-cause` · `fetch-plan` 이 읽음)은
    그대로 두고 `calls[]`(상담 경로 LLM 호출마다 `{role, model, ms, input, output, cache_creation, cache_read, thinking}`) ·
    `sum`(턴 합 · 네 칸)을 더한다. 값이 없으면 null(지어 넣지 않음) · CLI 왕복이 여럿이면 `llm/cli.py` 가 왕복 합을 낸 값."""
    base = dict((llm_res or {}).get("tokens") or {})
    calls: list[dict] = []
    raw = getattr(cs, "raw", None) if cs is not None else None
    if raw is not None:  # ② 이해 호출(`understand.call`)
        u = raw.usage or {}
        calls.append({"role": "understand", "model": ",".join(raw.models) or None, "ms": raw.ms,
                      **{k: _int_or_none(u.get(src)) for k, src in TOKEN_KEYS},
                      "thinking": _int_or_none(u.get("thinking_tokens"))})
    if llm_res is not None:  # ⑧ 답 호출(`ChatLLM.turn` — `--resume`)
        calls.append({"role": "answer", "model": llm_res.get("observed_model"),
                      "ms": ((llm_res.get("timing") or {}).get("total_ms")),
                      **{k: _int_or_none(base.get(src)) for k, src in TOKEN_KEYS}, "thinking": None})
    tot: dict[str, int | None] = {}
    for k, _ in TOKEN_KEYS:
        vals = [c[k] for c in calls if c[k] is not None]
        tot[k] = sum(vals) if vals else None
    return {**base, "calls": calls, "sum": tot}


async def run_turn(ctx: Ctx, conv: Conv, n: int, question: str, push: Push, *, clicked_at: float | None = None,
                   viewing: str | None = None) -> None:
    s, r = ctx.settings, ctx.render
    t0 = clicked_at or time.perf_counter()
    prompt = conv.prompt
    assert prompt is not None
    d = ctx.deps_factory(s)
    jms0, hlog0 = getattr(d.jev, "ms_total", 0.0), len(d.hub.log)
    timing: dict[str, Any] = {"first_list_ms": None, "ttft_ms": None, "total_ms": None, "parts": {}}

    steps = Steps()
    shown = {"text": ""}  # 지금까지 화면에 보낸 답 글(꼬리 앞까지) — `delta` 는 늘 이 전체를 마크다운으로 다시 그린다

    def push_steps() -> None:
        push("step", r.steps(steps.view()))

    def sink(ev: dict) -> None:
        kind = ev.get("event")
        if kind == "step":
            if steps.raw(str(ev.get("stage") or ev.get("step") or "")):
                push_steps()
        elif kind == "delta" and ev.get("text"):
            if timing["ttft_ms"] is None:
                timing["ttft_ms"] = _ms(t0)
            shown["text"] += ev["text"]
            if shown["text"].strip():
                push("delta", r.delta(shown["text"]))

    cs = Consult.begin(ctx, conv, n, question, d, viewing) if conv.consult_state == "on" else None
    with progress.listen(sink):
        if cs is None:  # 끈 가지(0.1 그대로 — CP7: 0.4 서버에서 새로 열지 않는다 · 옛 끈 대화는 `blocked` 로 막힌다)
            carried_in = carry_mod.candidates(conv.turns, s.chat_carry_turns)
            w = await walk(question, d, carry=carried_in or None, instr=prompt.jev_front)
        else:  # SPEC-008 ① ~ ⑤(나) — 이해 호출 하나 → 검증 → 객체 → 답 재료
            w = await cs.understand(sink)
    talk = cs is not None and cs.kind == "talk"
    walk_ms = _ms(t0)
    row: dict[str, Any] = {"turn": n, "asked_at": conv.starts[n]["asked_at"], "question": question}
    build = cs.build(w) if cs is not None else w.build()
    gh = (build or {}).get("gold_hash")
    err: dict | None = w.error
    conv_end = None
    llm_res: dict | None = None
    size_rec: dict | None = None
    tm = mat.TurnMaterial(next_n=conv.next_n)
    lst = sites = None
    msg = ""
    if conv.gold_hash and gh and gh != conv.gold_hash:  # CL14 · C-20 — 앞 턴 재료의 줄이 다른 판의 것
        err, conv_end = {"kind": "build_changed", "stage": "walk", "detail": None}, "build_changed"
    else:
        if w.end_state not in NO_B_ON and not talk and cs is None:
            tm = mat.renumber(w, conv.sent, conv.summaries, conv.next_n, v3=False)
        if talk:  # TT1 ~ TT3 · D11 — 걷기 없이 · 새 재료 줄 0
            await cs.after_talk()
            msg = cs.message(w, tm)
        elif cs is not None:  # L4 · L5 · L7 — 객체 갱신 · 객체 기준 조회 · 시너지 · 빈 칸(메시지보다 먼저)
            await cs.after_walk(w)
            if w.end_state not in NO_B_ON:  # SPEC-011 — 2차 읽기(G6 은 이번 턴 주제를 본다 → 감지 뒤)
                await cs.prep_case_sites(w)  # SPEC-012 HF2 — 케이스 holder 부위(허브 profile GET · 캐시)
                cut = cs.fetch_cut(w)
                on = s.chat_fetch_cut == "on"
                tm = mat.renumber(w, conv.sent, conv.summaries, conv.next_n, v3=True, cut=cut if on else None,
                                  branch_procs=(fr_mod.md_sets(ctx.kos).get("procedure")
                                                if ctx.kos is not None and on and cs.fetch_plan is not None
                                                and cs.fetch_plan.scope == "branch" else None),  # HN1 둘째 줄
                                  sent_names=conv.sent_names)
                if not on:  # 끈 상태 — 판단만 기록(재생에서 인용 줄과 맞대 빠짐을 센다)
                    for ln in tm.new_lines:
                        if ln.get("gid") in cut:
                            ln["fetch_would"] = ":".join(cut[ln["gid"]])
            msg = cs.message(w, tm)
        else:
            msg = mat.message(prompt, mat.judgement_of(w, tm, n), tm, question)
        sys_t = cs.system_text if cs else None
        size_rec = {**mat.size_of(prompt, msg, sys_t), "limit": s.answer_input_max_tokens}  # 테스트 고침 E — 원인 재기
        if cs is not None and cs.fetch_plan is not None:  # SPEC-011 LG3
            size_rec["by_fetch"] = cs.fetch_size(tm)
        if mat.too_large(prompt, msg, s.answer_input_max_tokens, sys_t) and cs is not None and not tm.empty:
            # 테스트 고침 E(11-23) — 넘으면 재료를 줄여서라도 답한다(중단 0) · 어떻게 줄였는지 장부 `material_size.shrink`

            def fits(t: mat.TurnMaterial) -> bool:
                return not mat.too_large(prompt, cs.message(w, t), s.answer_input_max_tokens, sys_t)

            size_rec["shrink"] = mat.shrink(tm, fits)
            msg = cs.message(w, tm)
            size_rec["after"] = mat.size_of(prompt, msg, sys_t)
        if mat.too_large(prompt, msg, s.answer_input_max_tokens, sys_t):  # AP8 · C-21(줄여도 못 실으면 옛 길)
            w.error = w.error or {"kind": "fold", "stage": "material", "detail": None}
            w.end_state, w.reason, w.material = es.ABORTED, "FT5", Material()
            err = w.error
            tm = mat.TurnMaterial(next_n=conv.next_n)
            if cs is not None:  # 넘으면 `ask` · 시너지 줄도 뺀다(WORK-012 §5)
                cs.drop_extras()
                msg = cs.message(w, tm)
            else:
                msg = mat.message(prompt, mat.judgement_of(w, tm, n), tm, question)
        if cs is not None:
            pass  # WP-7 — 화면은 답 뒤(답이 추천 · 말한 진료항목 · `Consult.screen_items`)
        elif w.end_state not in NO_B_ON:  # TF3 — LLM 을 기다리지 않고 먼저
            names = {e.node.split(":", 1)[1]: e.name for e in (w.front.entries if w.front else [])
                     if e.table == "concern"}
            lst = build_list(w.reads, names)
            sites = build_sites(w.reads)
            if lst is not None:
                push("list", r.list(lst))
                timing["first_list_ms"] = _ms(t0)
                if steps.listed():
                    push_steps()
            if sites is not None:
                push("sites", r.sites(sites))
        history = [{"user_message": t.get("llm_user_message"), "answer_raw": t.get("answer_raw")}
                   for t in conv.turns if (t.get("llm") or {}).get("answered")]
        llm_prompt = dataclasses.replace(prompt, system_text=cs.system_text) if cs is not None else prompt
        with progress.listen(sink), progress.gate(TailFilter(prompt.tail_marker)):
            llm_res = await ctx.llm.turn(conv.chat, msg, llm_prompt, history)
        if llm_res["error"]:
            err = {**err, "llm": llm_res["error"]} if err else llm_res["error"]
            if conv.chat.state == "broken":
                conv_end = "broken"
    raw = (llm_res or {}).get("answer_raw") or ""
    raw_tail, said = split_close(raw, prompt.tail_marker) if cs is not None else (raw, None)  # 0.3 CS5
    body, lines, tail_chars = split_tail(raw_tail, prompt.tail_marker)
    if cs is not None:
        cs.close["said"] = said
    llm_err = (llm_res or {}).get("error")
    if cs is not None and llm_res is not None and not llm_err:
        cs.check_voice(body)
        if cs.screen_items(body) is not None:  # WP-7 — 화면 = 이번 답이 추천 · 말한 진료항목(이름 → 코드 · 데이터)
            push("items", r.items(cs.items_view, conv.conv_id))
            timing["first_list_ms"] = _ms(t0)
            if steps.listed():
                push_steps()
    if steps.finish():
        push_steps()
    consult_row = cs.ledger(w, err, conv_end) if cs is not None else None  # L9 — `asked` · `shown` 까지 맺은 값(SV8)
    if r.panel:  # 0.3 SV8 — `state` 이벤트는 `done` 바로 앞(끈 상태 · 오류 턴은 빈 묶음)
        push("state", r.state_turn(state_view({"turn": n, "error": err,
                                               "consult": consult_row[1] if consult_row else None}, open_=True)))
    if llm_res is None or llm_err:
        kind = (llm_err or err or {}).get("kind") or "internal"
        push("turn_error", r.error(n, kind))
    else:
        fig, fig_dropped = cs.figure(body) if cs is not None else (None, [])
        push("done", r.answer(n, body, w.end_state, fig))
    timing["total_ms"] = _ms(t0)
    hub_ms = round(sum(x.get("ms") or 0 for x in d.hub.log[hlog0:]), 1)
    llm_ms = ((llm_res or {}).get("timing") or {}).get("total_ms")
    timing["parts"] = ({"understand_ms": cs.understand_ms, "hub_ms": hub_ms, "llm_ms": llm_ms,
                        "material_ms": cs.material_ms} if cs is not None else
                       {"jev_ms": round(getattr(d.jev, "ms_total", 0.0) - jms0, 1), "hub_ms": hub_ms, "llm_ms": llm_ms,
                        "walk_ms": walk_ms})
    llm = dict((llm_res or {}).get("llm") or {})
    if cs is not None and cs.kos_meta is not None:  # 0.5 LC6
        llm["kos_block"] = cs.kos_meta
    llm.update({"observed_model": (llm_res or {}).get("observed_model"),
                "observed_models": (llm_res or {}).get("observed_models"), "error": llm_err,
                "answered": llm_res is not None and not llm_err})
    now_sha = file_sha(ctx.settings.chat_prompt_path())
    if cs is None:
        trace = b_trace(w, {"answer_lines": lines, "answer_tail_chars": tail_chars,
                            "input_bytes": len(msg.encode("utf-8"))})
    elif talk:  # X-7 — `talk` 턴은 짧은 꼴
        trace = {"understand": {"kind": cs.kind, "ms": cs.understand_ms}, "answer_lines": lines,
                 "answer_tail_chars": tail_chars, "llm_input_bytes": len(msg.encode("utf-8"))}
    else:  # §6-1 — `trace.entry` · `trace.entry_pick` 없음 · `trace.depth` 새 꼴
        trace = b_trace(w, {"answer_lines": lines, "answer_tail_chars": tail_chars,
                            "input_bytes": len(msg.encode("utf-8"))})
        for k in ("entry", "entry_pick", "steps", "depth_decisions"):
            trace.pop(k, None)
        trace["depth"] = mr_mod.depth_trace(w)
    row.update({
        "llm": llm, "session_state": conv.chat.state,
        "session_next": {"session_id": conv.chat.session_id},
        "targets": cs.targets() if cs is not None else targets_of(w),  # 켠 턴 = subjects(§3-4 · 옛 칸 이름 읽는 곳 호환)
        **({"subjects": cs.targets()} if cs is not None else {}),
        "carried": [] if cs is not None else (w.front.carried if w.front else []),
        "kinds": list(w.front.kinds) if w.front else [], "end_state": w.end_state, "reason": w.reason,
        "trace": trace,
        "material": tm.ledger() if err is None else {**tm.ledger(), "not_counted": True},
        "list": lst, "sites": sites, "llm_user_message": msg,
        "answer": body if not llm_err else "", "answer_raw": raw, "answer_lines": lines,
        "timing": timing, "tokens": call_tokens(cs, llm_res),
        "thinking_seen": (llm_res or {}).get("thinking_seen"), "build": build,
        "prompts": {"version": prompt.version, "consult_at_start": conv.prompt_sha, "consult_now": now_sha,
                    "changed": bool(now_sha and conv.prompt_sha and now_sha != conv.prompt_sha)},
        "commits": {"app": app_commit()}, "error": err, "conv_end": conv_end,
        "material_size": size_rec,  # 테스트 고침 E — 답 입력 크기 · 줄임 기록
    })
    if consult_row is not None:  # L9 — 장부 `consult{…}`(켠 턴의 `carried[]` = [] — AR-9)
        row["carried"], row["consult"] = consult_row
    if cs is not None and cs.items_rec is not None:  # 0.5 §5-1 ⑦ — 장부 `items{…}`
        row["items"] = cs.items_rec
    if cs is not None and llm_res is not None and not llm_err:  # 0.5 CH3 — 채팅 원리 그림(다시 읽기에도)
        f, dropped = cs.figure(body)
        row["fig"] = {"fig": f, "dropped": dropped}
    ctx.ledger.end(conv, row)


class Consult:
    """켠 상태의 한 턴 몫(WP-5 — 상태 = 상담 메모 세 칸 이름 · 판단은 1차 상담사). 메모는 맺는 줄 `consult.memo` 에 적고
    다음 턴이 마지막 성공 줄에서 되읽는다(`memo.last`). 메모 보기(`memo.view`)는 턴마다 짓고 저장하지 않는다.

    ① 목록 적재 → ② 1차 호출 하나(메모 · ask · out) → ③ 받기(`verify.accept` · 이름 풀이) → ④ 셈 · 0(앞 목록 + 까닭) →
    ⑤ 답 재료(`material_read.build_walk` · ask.about(비면 메모) · 메모 부위) · 메모 보기 기준 조회 → ⑥ 화면 → ⑦ 빈 칸 → ⑧ 답 →
    ⑨ 장부. 실패(D1 두 번 깨짐 · FL1)는 앞 메모 그대로 · 대상 없이 되묻는다."""

    def __init__(self, ctx: Ctx, conv: Conv, n: int, question: str, d: Deps, viewing: str | None = None) -> None:
        self.ctx, self.conv, self.n, self.question, self.d = ctx, conv, n, question, d
        self.s = ctx.settings
        self.prompt = conv.prompt
        self.viewing = viewing  # 누른 고민(폼 값) → 1차 입력 「# 누른 것」(판단은 1차 몫)
        self.prev_row = tk.prev_ok(conv.turns)  # 바로 앞 성공 턴(talk 앞 턴 블록)
        self.memo0 = mm.last(conv.turns)  # 앞 메모(마지막 성공 턴)
        self.memo1 = dict(self.memo0)  # 이번 턴 메모(1차 실패 · 허브 오류면 앞 메모)
        self.lc: dict = dict(self.memo0.get("conditions") or {})  # WP-6 — 이번 목록 · 2차를 지은 조건 칸(ask · 비면 메모)
        self.asked = asked_history(conv.turns)  # 대화 기록(되묻기 횟수 · 상태 아님)
        self.tv = mm.view(self.memo0, self.asked, (conv.record or {}).get("shown"))  # 메모 보기
        self.focus0 = self.tv.get("focus")
        self.kind = "new"
        self.changed = False  # 메모가 바뀌었나(이름 · 풀린 값 · talk 면 늘 거짓)
        self.ch: dict = {}  # 장부 `understand.changed`(칸마다 앞 → 뒤 이름 차이 · 기록 칸)
        self.zero: dict | None = None  # 장부 `memo.zero`(0 인 값 · 앞 목록 보임)
        self.hits: list = []  # D6 — 이번 말 안 명동점 이름(1차 입력 줄로만)
        self.pressed: list[str] = []  # 1차 입력 「# 누른 것」
        self.system_text = self.prompt.system_text_v3 or self.prompt.system_text  # 0.3 VO1 — 켠 상태 = `system_v3` 통째
        self.turn_kind: dict = {"kind": "new", "from": "memo"}  # 장부 `consult.turn_kind{kind, from}`
        self.close: dict = {"by": None}  # 0.3 CS1 — 장부 `consult.close`
        self.close_view: dict = {"by": None}
        self.empty: list[dict] = []
        self.empty_view: list[dict] = []
        self.prev_view: dict | None = None
        self.site_view: dict | None = None
        self.voice: dict | None = None
        self.blanks: list[dict] = []
        self.ask: dict | None = None
        self.ask_why: str | None = None
        self.ask_view: dict | None = None
        self.syn_lines: list[int] = []
        self.syn: dict = {"lines": [], "bundles": [], "diff": []}
        self.plan = plan_mod.Plan()
        self.queries: list[dict] = []
        self.list_state: dict | None = None
        self.prev_ask: dict | None = None  # 앞 턴 물음 + D10 `answered`
        self.error: dict | None = None
        self.skipped: str | None = None
        self.ms: dict[str, float] = {}
        self.el = None  # 이번 턴 목록(`entry_list.EntryList`)
        self.raw: und.Raw | None = None
        self.parsed: dict | None = None
        self.acc: Accepted | None = None
        self.uerr: dict | None = None  # FL1 — `consult.understand.error`
        self.in_bytes: dict = {"system": None, "message": None}
        self.site_index_rec: dict | None = None
        self.material_ms: float | None = None
        self.understand_ms: float | None = None
        self.retry_rec: dict | None = None  # D1 — 1차 JSON 깨짐 다시 부르기 기록
        self.case_sites: dict[str, str] = {}  # SPEC-012 HF2 — 케이스 holder → 부위
        self.case_site_calls = 0  # 허브 GET 수(매핑 밖 케이스만 · 장부 consult.fetch.case_site)
        self.case_site_mapped = 0
        self.items_view: dict | None = None  # 0.5 `items` 이벤트 값(WP-7 — 답이 말한 진료항목이 있을 때만)
        self.screen_rec: dict | None = None  # WP-7 · WP-8 — 장부 `consult.screen{codes, sites, from}`(옛 `consult.shown` = 시너지 기록)
        self.cart_chat: dict | None = None  # WP-7 — 장부 `consult.cart_chat{names, added, unresolved}`
        self.items_rec: dict | None = None  # 0.5 장부 `items{…}`
        self.detect_error: dict | None = None
        self.hub_error = False  # D8
        self.kos_text: str | None = None  # 0.5 §7-1 — 턴 메시지 블록
        self.kos_meta: dict | None = None  # 장부 `llm.kos_block`
        self.figs: list[dict] = []  # CH3 — 이번 턴 받을 수 있는 원리 그림(코드 · 이름 · 파일 있음)
        self.fetch_plan: fr_mod.Plan | None = None  # SPEC-011 LG2 — 2차가 실제로 쓴 값
        self.fetch_decided: dict[str, tuple[str, str]] = {}
        self.fetch_g2: list[str] = []
        if self.prompt.kos:  # 0.5 §7-2 — 답 규칙을 켠 상태 시스템 글 끝에
            self.system_text = self.system_text + "\n\n" + "\n".join(self.prompt.kos["rules"])

    @classmethod
    def begin(cls, ctx: Ctx, conv: Conv, n: int, question: str, d: Deps, viewing: str | None = None) -> Consult:
        return cls(ctx, conv, n, question, d, viewing)

    async def understand(self, sink: Callable[[dict], None]) -> Walk:
        """① ~ ⑤(나) — 1차(메모 · ask · out) → 받기(이름 풀이) → 2차(ask.about(비면 메모 시술 · 제품) · 메모 부위).
        실패(D1 두 번 깨짐 · 시간 초과 · CLI)면 앞 메모 그대로 · 「입구 없음」 의 빈 걷기."""
        t0 = time.perf_counter()
        s, pick = self.s, self.prompt.pick
        kos = self.ctx.kos
        sink({"event": "step", "stage": "front"})  # UC10 — `understand`
        try:
            self.el = await el_mod.load(self.d.hub, aliases=s.chat_pick_aliases == "on",
                                        cache=s.chat_pick_list_cache == "on", gold_hash=self.conv.gold_hash)
        except el_mod.EntryListError as e:
            self.uerr = {"kind": "list", "detail": str(e)[:200]}
        if self.uerr is None:
            self.hits = dt.name_hits(kos, self.question) if kos is not None else []  # D6 — 입력 줄로만
            self.pressed = self._pressed()
            system = und.system_text(pick, self.el)
            msg = und.turn_message(self.conv.turns, self.question, pick, s, self.el, memo=self.memo0,
                                   names=[h.name for h in self.hits], pressed=self.pressed,
                                   shown=self._names((self.conv.last_screen() or {}).get("codes")),
                                   cart=self._names([e["code"] for e in self.conv.cart]))
            self.in_bytes = {"system": len(system.encode("utf-8")), "message": len(msg.encode("utf-8"))}
            got = await und.call_parsed(s, system, msg)  # D1 — 깨지면 한 번 더
            self.raw, self.parsed, self.uerr, self.retry_rec = got.raw, got.parsed, got.error, got.retry
        self.understand_ms = _ms(t0)
        if self.uerr is not None:  # FL2 — 대상 없이 되묻는다(「입구 없음」) · 메모는 앞 그대로(D1)
            w = Walk()
            w.end_state, w.reason = es.NO_ENTRY, None
            return w
        self.acc = acc = vf_mod.accept(self.parsed, self.el, prev=self.memo0, kos=kos)
        self.memo1 = {**self.memo0, **acc.names, "conditions": acc.conditions, "unresolved": acc.unresolved}
        self.ch = mm.changed(self.memo0, acc.names)
        self.changed = bool(self.ch) or mm.keys(acc.conditions) != mm.keys(self.memo0.get("conditions"))
        self.kind = acc.turn_kind
        self.turn_kind = {"kind": acc.turn_kind, "from": "memo"}
        self.lc = acc.list_conditions
        await self._cart_from_chat()  # WP-7 — 「담아줘」 말 = 화면 담기 버튼과 같은 길(블록 장바구니 · 최저가 줄 앞)
        self.tv = mm.view({"conditions": self.lc}, self.asked, (self.conv.record or {}).get("shown"))
        self.prev_ask = self._prev_ask()
        if acc.turn_kind == "talk":  # 말만 턴 — 2차 안 부름
            return Walk()
        sink({"event": "step", "stage": "hub"})  # `search`
        t1 = time.perf_counter()
        w = await mr_mod.build_walk(self.d, acc, self._site_codes(), self.el)  # 이번 대상(비면 메모) · 그 부위
        self.material_ms = _ms(t1)
        return w

    def _names(self, codes) -> list[str]:
        """명동점 진료항목 코드 → 이름(매핑 · 1차 입력 줄)."""
        kos = self.ctx.kos
        return [((kos.item.get(c) or {}).get("kos_item_name") or c) for c in codes or []] if kos is not None else []

    def _site_codes(self) -> list[str]:
        """이번 목록을 지은 부위 코드(WP-6 — ask 부위 · 비면 메모 부위)."""
        return [v["code"] for v in (self.lc or {}).get("site") or [] if v.get("code")]

    def _pressed(self) -> list[str]:
        """1차 입력 「# 누른 것」 — 화면에서 누른 진료항목(모달 · `conv.viewed`) · 고민(폼 `viewing`). 사실만(판단 0)."""
        kos = self.ctx.kos
        out: list[str] = []
        for c in self.conv.viewed:
            nm = ((kos.item.get(c) or {}).get("kos_item_name") if kos is not None else "") or ""
            out.append(f"{nm}({c})" if nm else c)
        for c in [x.strip() for x in (self.viewing or "").split(",") if x.strip()]:
            nm = self.el.name("concern", c) if self.el is not None else ""
            out.append(f"{nm}(concern:{c})" if nm else f"concern:{c}")
        return out

    def _new_values(self) -> set[str]:
        return mm.new_values(self.memo0.get("conditions"), self.memo1.get("conditions"))

    def _prev_ask(self) -> dict | None:
        """앞 턴 물음(바로 앞 턴에 물었을 때만) + `answered` = 물은 값이 이번 턴 메모에 새로 듦(데이터)."""
        last = self.asked[-1] if self.asked else None
        if not last or last.get("turn") != self.n - 1:
            return None
        return {**last, "answered": mm.answered(last, self._new_values())}

    def build(self, w) -> dict | None:
        return w.build() or ({"gold_hash": self.el.gold_hash} if self.el is not None and self.el.gold_hash else None)

    async def after_talk(self) -> None:
        """말만 턴 — 메모가 같아 조회 · 리스트 0(실패 턴도)."""
        await self._after(terminal=not self.changed or self.uerr is not None, reads=[], talk=True)

    async def after_walk(self, w) -> None:
        if self.conv.gold_hash and (self.build(w) or {}).get("gold_hash") not in (None, self.conv.gold_hash):
            self.skipped = "build_changed"
            return
        await self._after(terminal=w.end_state in NO_B_ON, reads=w.reads, talk=False, w=w)

    async def _site_options(self, site_code: str) -> list[dict]:
        """QS6 ⓐ — 그 부위에 `concern_site` 로 묶인 고민(색인 — `gold_hash` 마다 한 번)."""
        codes, rec = await si_mod.concerns_of_site(self.d.hub, self.el, site_code)
        if rec is not None:
            self.site_index_rec = rec
        return [{"table": "concern", "code": c, "name": self.el.name("concern", c), "layer": "", "holder": "",
                 "rank": -1, "first": i, "gids": [], "rows": 0} for i, c in enumerate(codes)]

    async def _detect(self) -> None:
        """§1 ④ — 메모 셈 · 0(0 이면 앞 목록 + 까닭) · 허브 오류면 앞 메모(D8) · 얼굴 점 = 메모 부위 · 장부 `items{…}` ·
        화면 값 · 다음 질문 축."""
        kos = self.ctx.kos
        if kos is None:
            return
        m0 = self.memo0
        if self.uerr is not None or self.acc is None:  # D1 — 1차 실패: 앞 메모 · 목록 그대로
            if m0.get("items") or not mm.is_empty(m0.get("conditions")):
                self.items_rec = {"codes": list(m0.get("items") or []), "conditions": m0.get("conditions"),
                                  "understand_error": (self.uerr or {}).get("kind")}
            return
        t0 = time.perf_counter()
        gh = (self.el.gold_hash if self.el is not None else "") or ""
        det = dt.Detector(kos, self.d.hub, cache={}, countries=_COUNTRY.setdefault(gh, {}))

        async def items(conds: dict) -> list[str]:
            return (await det.items(conds)).codes

        conds = self.lc or {}  # WP-6 — 이번 대상(ask)으로 지은 조건 칸 · 비면 메모 전체
        codes, self.zero = await mm.count(conds, items)
        hits = [h.view() for h in self.hits]
        if det.errors:  # D8 — 허브 오류는 「0 결과」 가 아니다: 이 턴은 메모 · 목록을 바꾸지 않는다
            self.memo1, self.zero, self.hub_error = dict(m0), None, True
            self.lc = dict(m0.get("conditions") or {})
            self.ch, self.changed = {}, False
            self.tv = mm.view(m0, self.asked, (self.conv.record or {}).get("shown"))
            self.prev_ask = self._prev_ask()
            self.items_rec = {"codes": list(m0.get("items") or []), "conditions": m0.get("conditions"),
                              "hub_error": True, "errors": list(det.errors), "name_hits": hits, "ms": _ms(t0),
                              "hub_calls": det.hub_calls}
            return
        self.memo1["items"] = codes  # WP-7 — 이번 턴 명동점 후보(3차 블록 입력 · 화면 아님 · 0 이면 0)
        self.memo1["zero"] = self.zero
        self.memo1["sites"] = [c for c in dict.fromkeys(self._site_codes()) if c in kos.sites]
        res = await det.items(conds) if not mm.is_empty(conds) else dt.Result()
        now = list(codes)
        self.items_rec = {"codes": now, "by": {c: res.by.get(c, []) for c in now}, "conditions": conds,
                          "name_hits": hits, "unresolved": self.memo1.get("unresolved") or [],
                          "dropped_reach": res.dropped_reach, "upper": res.upper, "errors": res.errors,
                          "case_scope": res.case_scope, "excluded": res.excluded, "zero": self.zero,
                          "ms": _ms(t0), "hub_calls": det.hub_calls}

    async def _kos_block(self, reads) -> None:
        """0.5 §7-1 LC1 ~ LC9 · CH3 — 블록 글 · 장부 칸 · 원리 그림 후보(재료 · 본 진료항목의 원리 코드 가운데 파일 있는 것)."""
        kos = self.ctx.kos
        if kos is None or not self.prompt.kos:
            return
        conv, s = self.conv, self.s
        image_dir = str(s.path(s.chat_image_dir)) if s.chat_image_dir else None
        gold = kos.hub_gold_hash
        mechs: dict[str, str] = {}
        for r in reads or []:
            ra = getattr(r, "ra", None)
            body = ra.as_response() if ra is not None and hasattr(ra, "as_response") else {}
            for row in (body.get("rows") or []) if isinstance(body, dict) else []:
                if isinstance(row, dict) and row.get("mechanism_code"):
                    mechs.setdefault(row["mechanism_code"], row.get("mechanism_name") or "")
        course = []
        for c in list(conv.viewed):
            if c not in kos.item:
                continue
            pm = await modal_mod.build(kos, self.d.hub, gold, c, image_dir)
            for m in pm["mechanisms"]:
                if m["code"]:
                    mechs.setdefault(m["code"], m["name"])
            if pm["course"] or pm["side_other"]:
                course.append({"code": c, "name": pm["name"], "course": pm["course"], "side_other": pm["side_other"]})
        self.figs = [{"code": k, "name": v} for k, v in mechs.items() if img_mod.present(image_dir, "mechanism", k)]
        sent = kb_mod.sent_before(conv.turns)
        pairs: dict[tuple[str, str], list[dict]] = {}
        all_pairs = kb_mod.cart_pairs(kos, conv.cart)
        # WP-5 — 1차 kinds 를 지웠다: 같이 받기 표지(kinds combo · same_day)로 쌍 줄을 다시 싣던 LC5 예외 없음
        force = False
        for a, b in all_pairs[: kb_mod.PAIRS_MAX]:
            if f"{a}|{b}" in sent["pairs"] and not force:
                continue
            ra = await self.d.hub.read_all("pair", {"a": f"procedure:{a}", "b": f"procedure:{b}"})
            pairs[(a, b)] = list(ra.items) if ra.complete else []
        acc = self.acc
        question = acc.question if acc is not None else ""
        cond = kb_mod.cond_view(self.items_rec, None, zero=(self.items_rec or {}).get("zero"), question=question)
        items = list((self.items_rec or {}).get("codes") or [])
        cart_rec = cart_mod.rec_view(kos, conv.cart, cards=s.chat_rec_max) if conv.cart else None
        # WP-5 — 물음이 있는 턴(1차 `ask.question` 이 빔 아님 · 데이터)은 지금 목록 진료항목 줄(옵션 값)을 다시 싣는다(LC5 예외)
        force_items = bool(question)
        # 물었는데 대상이 없음(데이터): ask 이름이 있는데 하나도 풀리지 않음(목록 = 메모로 물러남) · 또는 out
        no_ask = acc is not None and bool(acc.about) and acc.list_from == "memo"
        if acc is not None and (no_ask or acc.out):
            cond["unmatched"] = True
        # 풀지 못한 메모 · about 이름마다 명동점 진료항목 이름 일치(NM)가 0 이면 사실 줄(이름 · 0)
        absent = []
        for nm in dict.fromkeys([*(u["name"] for u in (acc.unresolved if acc is not None else [])
                                   if u["slot"] not in ("site", "concern")),
                                 *(acc.about if no_ask else [])]):
            if not dt.name_hits(kos, nm):
                absent.append({"name": nm, "branch_items": 0})
        self.kos_text, self.kos_meta = kb_mod.build(
            kos, self.prompt.kos, cond=cond, items=items, cart=conv.cart, cart_rec=cart_rec, viewed=list(conv.viewed),
            pairs=pairs, pairs_capped=len(all_pairs) > kb_mod.PAIRS_MAX, course=course, figs=self.figs, sent=sent,
            force_cart=force, force_items=force_items, absent=absent)

    async def prep_case_sites(self, w) -> None:
        """SPEC-012 HF2 — 이번 턴 걷기 줄의 케이스 holder · 대상 케이스마다 케이스 부위 코드(허브 `facets profile` 의 `site_name` →
        매핑 부위 이름이 하나뿐인 코드). 메모에 부위가 없으면 하지 않음. gold 별 캐시(프로세스)."""
        self.case_sites = {}
        kos = self.ctx.kos
        if kos is None or w.material is None or not self._site_codes():
            return
        codes: set[str] = set()
        for x in w.material.lines:
            h = ((x.get("layer") or {}).get("holder") or {}) if isinstance(x.get("layer"), dict) else {}
            if h.get("holder_table") == "procedure_case" and h.get("holder_code"):
                codes.add(h["holder_code"])
        if not codes:
            return
        # 검수 P2-5 — 명동점 케이스는 매핑 `hub.case_codes` → 그 진료항목의 매핑 부위(`hub.site_codes`)로 먼저 정한다(허브 GET 0)
        mapped: dict[str, set[str]] = {}
        for it in kos.items:
            for cc in it["hub"].get("case_codes") or []:
                mapped.setdefault(cc, set()).update(it["hub"].get("site_codes") or [])
        names: dict[str, list[str]] = {}
        for c, v in kos.sites.items():
            names.setdefault(v.get("name") or "", []).append(c)
        gh = (self.el.gold_hash if self.el is not None else "") or ""
        for c in sorted(codes):
            if mapped.get(c):
                self.case_sites[c] = "|".join(sorted(mapped[c]))
                self.case_site_mapped += 1
                continue
            k = (gh, c)
            if k not in _CASE_SITE:
                try:
                    ra = await self.d.hub.read_all("facets", {"facet": "profile", "node": f"procedure_case:{c}"})
                    row = next((r for r in ra.items if r.get("subject_code") == c), {}) if ra.complete else {}
                except Exception:  # noqa: BLE001 — 못 읽으면 그 케이스는 부위 판단 없음(지금처럼 실음)
                    row = {}
                cs_ = names.get(str(row.get("site_name") or ""), [])
                _CASE_SITE[k] = cs_[0] if len(cs_) == 1 else ""
                self.case_site_calls += 1
            if _CASE_SITE[k]:
                self.case_sites[c] = _CASE_SITE[k]

    def fetch_cut(self, w) -> dict[str, tuple[str, str]]:
        """SPEC-011 §5 G1 ~ G6 — 기본 가져오기 계획(WP-5 — 1차 `fetch` 칸 없음 · about = 대상 · scope = branch · lineup = none)으로
        이번 턴 걷기 줄마다 전체 · 이름만 · 뺌(「읽고 잘라 내기」 — 허브 호출은 그대로)."""
        acc = self.acc
        if acc is None or w.material is None or not w.material.lines:
            return {}
        plan = fr_mod.Plan.of(None)
        plan.layers = "sub"  # JC3 — 2차는 `sub` 고정
        plan.kinds = list(w.front.kinds) if w.front else []  # 앱 판정 `fetch.kinds` = 2차가 읽은 종류(기본 묶음)
        self.fetch_plan = plan
        f = w.front
        tables = [e.table for e in (f.entries if f else [])]
        conds = self.lc or {}
        tg = {t["code"] for t in acc.targets}  # 2차 자료 대상 = 이번 대상(비면 메모)
        kos = self.ctx.kos
        fam: set[str] = set()
        for v in conds.get("site") or []:  # SPEC-012 HF2 — 메모 부위 가족(자기 · 조상 · 자손)
            sc = v.get("code")
            if kos is not None and sc in kos.sites:
                fam |= {sc, *kos.ancestors(sc), *kos.descendants(sc)}
        ctx = fr_mod.Ctx(targets=tg, question=self.question or "", md=fr_mod.md_sets(kos),
                         g2=fr_mod.g2_kinds(tables, [], plan),
                         topic_concerns={v.get("name") for v in conds.get("concern") or [] if v.get("name")},
                         topic_codes=fr_mod.topic_codes(kos, self.memo1.get("items")),
                         topic_sites=fam, case_site=dict(self.case_sites))
        self.fetch_g2 = sorted(ctx.g2)  # G2 종류(장부 `consult.fetch.g2`)
        self.fetch_decided = fr_mod.decide(fr_mod.app_lines(w), plan, ctx)
        return self.fetch_decided

    def fetch_view(self) -> dict | None:
        """장부 `consult.fetch`(LG2) — 2차가 쓴 값 + G2 종류 + 줄 판단 수."""
        if self.fetch_plan is None:  # 2차를 안 탄 턴(talk · 재료 없음)
            return {"applied": False} if self.acc is not None else None
        cnt: dict[str, int] = {}
        for fate, why in self.fetch_decided.values():
            cnt[f"{fate}:{why}"] = cnt.get(f"{fate}:{why}", 0) + 1
        return {**self.fetch_plan.view(), "g2": self.fetch_g2, "lines": cnt, "applied": True,
                "case_site": {"mapped": self.case_site_mapped, "hub_get": self.case_site_calls,
                              "known": len(self.case_sites)}}  # SPEC-012 HF2 · 검수 P2-5 — 허브 호출 수 기록(C6)

    def fetch_size(self, tm: mat.TurnMaterial) -> dict:
        """LG3 — 실린 줄의 종류별 · 층별 · 범위별 · 강제(명시 · 안전) 바이트와 추정 토큰(`est_tokens` — 앱 한도와 같은 식)."""
        import json as _json

        meta = {x["n"]: x for x in tm.new_lines if not x.get("summary")}
        acc: dict[str, dict[str, int]] = {"kind": {}, "layer": {}, "scope": {}, "forced": {}, "holder": {}}

        def add(kind: str, key: str, b: int) -> None:
            acc[kind][key] = acc[kind].get(key, 0) + b

        for g in tm.groups:
            for r in g["rows"]:
                m = meta.get(r.get("n"))
                if m is None:
                    continue
                b = len(_json.dumps(r, ensure_ascii=False).encode("utf-8")) + 1
                add("kind", "+".join(m.get("kind") or []) or "?", b)
                add("layer", ((m.get("layer") or {}).get("role") if isinstance(m.get("layer"), dict) else None) or "-", b)
                why = m.get("fetch") or ""
                scope = self.fetch_plan.scope if self.fetch_plan else "branch"
                add("scope", "names_only" if m.get("names_only") else scope, b)
                if why in ("explicit", "safety"):
                    add("forced", why, b)
                h = ((m.get("layer") or {}).get("holder") or {}) if isinstance(m.get("layer"), dict) else {}
                if h.get("holder_table") == "procedure_case":  # SPEC-012 HF2 — 케이스 holder 부위 갈래(크기 기록만)
                    add("holder", "site_other" if m.get("names_only") and why == "site_other"
                        else ("site_family" if h.get("holder_code") in self.case_sites else "site_unknown"), b)
                else:
                    add("holder", "no_site", b)
        return {k: {kk: {"bytes": vv, "est_tokens": vv // 3 + 1} for kk, vv in v.items()}  # `fold.est_tokens` 와 같은 식
                for k, v in acc.items()}

    def screen_items(self, body: str) -> dict | None:
        """WP-7 — 화면 = 이번 답이 추천 · 말한 명동점 진료항목(답 글 안 이름 일치 · D6 `name_hits` · 데이터).
        진료항목 이름 일치는 그 진료항목, 시술 묶음 이름 일치는 그 묶음 가운데 이번 후보 · 장바구니 · 앞 화면에 든 것.
        점 = 그 진료항목들의 매핑 부위 + 대화에서 말한 부위(메모 부위). 이름이 하나도 없으면 화면을 바꾸지 않는다(None)."""
        kos = self.ctx.kos
        if kos is None or not body:
            return None
        near = set(self.memo1.get("items") or []) | {e["code"] for e in self.conv.cart} | \
            set((self.conv.last_screen() or {}).get("codes") or [])
        codes: list[str] = []
        for h in dt.name_hits(kos, body):
            got = list(h.items) if h.kind == "item" else [c for c in h.items if c in near]
            codes += [c for c in got if c in kos.item and c not in codes]
        if not codes:
            return None
        said = [v["code"] for v in ((self.memo1.get("conditions") or {}).get("site") or []) if v.get("code")]
        item_sites = [sc for c in codes for sc in kos.item[c]["hub"].get("site_codes") or []]
        sites = [x for x in dict.fromkeys([*item_sites, *said]) if x in kos.sites]
        self.items_view = iv_mod.view(kos, codes, cart={e["code"] for e in self.conv.cart}, sites=sites)
        self.screen_rec = {"codes": codes, "sites": sites, "from": "answer"}
        return self.screen_rec

    async def _cart_from_chat(self) -> None:
        """WP-7 · WP-8 — 1차 `cart` [{name, option}] → 명동점 진료항목 이름 일치(이름 전체 · 데이터) → `cart.apply("add")` ·
        옵션 말이 그 진료항목 옵션 데이터와 맞으면(`cart.option_match` — 같은 이름 여럿이면 그것으로 고름) `line_add`(화면 버튼과
        같은 길) · 장부 `cart` 줄. 맞는 옵션이 없으면 담기만(`no_pick`). 못 푼 이름은 `cart_chat.unresolved`."""
        kos, acc = self.ctx.kos, self.acc
        asks = list((acc.cart if acc is not None else None) or [])
        if kos is None or not asks:
            return
        from clinic_chat.consult.verify import name_forms, norm

        added, lines, miss = [], [], []
        new = list(self.conv.cart)
        for a in asks:
            nm, opt = a["name"], a.get("option") or ""
            hit = next((h for f in name_forms(nm) for h in dt.name_hits(kos, f)
                        if h.kind == "item" and norm(h.name) == norm(f)), None)  # WP-10 — 표기 후보 차례(verify 와 같은 풀이)
            if hit is None:
                miss.append(nm)
                continue
            m = cart_mod.option_match(kos, list(hit.items), opt)
            code = m[0] if m else hit.items[0]
            new = cart_mod.apply(kos, new, "add", code=code)
            added.append(code)
            if m:
                new = cart_mod.apply(kos, new, "line_add", code=code, product_key=m[1][0], option_key=m[1][1])
                lines.append({"code": code, "key": list(m[1])})
        if added:
            rec = cart_mod.rec_view(kos, new, cards=self.s.chat_rec_max) if new else None
            self.ctx.ledger.cart(self.conv, cart_mod.ledger_view(new), "line_add" if lines else "add",
                                 cart_mod.rec_ledger(rec) if rec else None)
        self.cart_chat = {"asks": asks, "added": added, "lines": lines, "unresolved": miss}

    def figure(self, body: str) -> tuple[dict | None, list[str]]:
        """CH3 — 답 안 표지 줄의 코드가 이번 턴 그림 후보면 그 하나(한 답 한 그림) · 나머지는 지움(장부 `fig.dropped`)."""
        if not self.prompt.kos:
            return None, []
        rx = fig_re(self.prompt.kos["fig_marker"])
        ok = {f["code"]: f for f in self.figs}
        fig, dropped = None, []
        for m in rx.finditer(body or ""):
            code = m.group(1)
            if fig is None and code in ok:
                fig = dict(ok[code])
            else:
                dropped.append(code)
        return fig, dropped

    async def _after(self, *, terminal: bool, reads, talk: bool, w=None) -> None:
        try:
            await self._detect()
        except Exception as e:  # noqa: BLE001 — 감지가 깨져도 답은 낸다(기록만)
            self.detect_error = {"kind": type(e).__name__, "detail": str(e)[:200]}
        try:
            await self._kos_block(reads)
        except Exception as e:  # noqa: BLE001 — 블록이 깨져도 답은 낸다(기록만)
            self.kos_meta = {"error": {"kind": type(e).__name__, "detail": str(e)[:200]}}
        reader = plan_mod.Reader(self.d.hub, self.conv.memo, reads, self.queries)
        t1 = time.perf_counter()
        tv = self.tv
        try:
            if terminal:  # 그 턴에 필요해진 조회는 다음 턴이 따라잡는다(W-6) · 실패 턴은 조회 0(FL2)
                plan_mod.derive(tv, self.conv.memo, extra=list(reads or []))
            else:
                names = [x.get("name") or "" for x in tv["sites"]]  # 부위 거르개 = 지금 주제 부위(§3-4)
                calls = plan_mod.list_calls(tv, names, self.focus0, self.conv.list_calls)
                self.plan = await plan_mod.run(tv, reader, calls=calls,
                                               site_options=self._site_options if self.el is not None else None)
                cnames = {x["code"]: x["name"] for x in tv["concerns"]}
                base = build_list(self.plan.lists, cnames, codes=True) if self.plan.lists else None
                procs, mods = list_codes(base)
                self.syn = await syn_mod.run(tv, reader, self.n, procs, mods, on=self.s.chat_synergy == "on")
                self.list_state = state_list(tv, self.plan.lists, cnames, self.syn["bundles"],
                                             syn_mod.marks(self.syn["bundles"], tv))
                self._site()
        except Exception as e:  # noqa: BLE001 — 조회가 깨져도 답은 낸다(기록만)
            self.error = {"kind": type(e).__name__, "detail": str(e)[:200]}
        self.ms["plan_ms"] = _ms(t1)
        list_shown = bool(self.list_state and self.list_state["concerns"])
        self.blanks = blanks_mod.count(tv, self.plan, list_shown)  # L7 — 기록만(WP-7 — 앱이 물음을 고르지 않음)
        # SPEC-012 HK1 — 늘 더해 읽은 안전 종류(`safety_always`)는 「안전을 물음」으로 치지 않는다
        kinds_read = ([k for k in w.front.kinds if w.front.by.get(k) != "safety_always"]
                      if w is not None and w.front else [])
        self.ask, self.ask_why = None, "wp7"  # WP-7 — 되물음 · 다음 질문은 상담사(3차) 판단(빈 칸 고르기 · 축 질문 지움)
        self._close(w, kinds_read, talk)

    def _site(self) -> None:
        """SP-5 — 부위 거르개가 걸린 `focus` 리스트의 `site` → 장부 `list.site{name, …}` · 「앱 판정」 `site`."""
        names = [c.request["site"] for c in self.plan.list_calls if c.request.get("site")]
        self.site_view = None
        for c in (self.list_state or {}).get("concerns") or []:
            if c.get("site") and names:
                c["site"]["name"] = ", ".join(names)
                self.site_view = {"name": c["site"]["name"], "applied": c["site"]["applied"],
                                  "prefer_n": c["site"]["prefer_rows"]}

    def _close(self, w, kinds_read: list[str], talk: bool) -> None:
        """L7 — `empty[]`(EM1 · EM5 · EM6) → `close`(CS2). `talk` 턴은 새로 읽은 것이 없어 `empty` 0 · `offered` 0."""
        emp: list[dict] = []
        alts: list[dict] = []
        offered: list[str] = []
        if not talk and w is not None:
            f = w.front
            names = {e.node: e.name for e in (f.entries if f else [])}
            emp = close_mod.merge(close_mod.empties(w, names), close_mod.synergy_empty(self.tv, self.queries, kinds_read),
                                  close_mod.list_empty(self.list_state if w.end_state not in NO_B_ON else None))
            if emp:
                alts = close_mod.alt(self.list_state, self.tv.get("focus"), self._target_mods(w),
                                     self.s.chat_alt_max)
            if f is not None and w.end_state not in NO_B_ON:
                offered = [o["code"] for o in f.offered if o.get("code")]
        self.empty = emp
        self.empty_view = close_mod.view(emp, self.prompt.kind_labels)
        self.close = close_mod.pick(self.ask, emp, alts, offered)

    def _target_mods(self, w) -> set[str]:
        """EM3 — 이번 대상의 계열(계열 대상 · 대상 profile 의 계열 · 리스트에서 대상 시술이 든 계열)."""
        f = w.front
        nodes = {e.node for e in (f.entries if f else [])}
        mods = {e.code for e in (f.entries if f else []) if e.table == "modality"}
        for node, rows in mat._profiles(w.reads).items():
            if node in nodes:
                mods |= {str(x.get("modality_code")) for x in rows if x.get("modality_code")}
        procs = {e.code for e in (f.entries if f else []) if e.table == "procedure"}
        for c in (self.list_state or {}).get("concerns") or []:
            for m in c.get("modalities") or []:
                if m.get("modality_code") and any(p["procedure_code"] in procs for p in m.get("procedures") or []):
                    mods.add(m["modality_code"])
        return mods

    def _summaries(self, tm: mat.TurnMaterial) -> None:
        """재료 뒤에 객체 조회의 요약 줄 — QY3 · QY7 선택지(그 턴에 BK2 로 물을 때만) · SY4 시너지(리스트 안 상대만)."""
        self.syn_lines, self.ask_view = [], None
        if self.ask is not None:
            opt_n: dict[str, int] = {}
            if self.ask["bk"] in ("BK2", "BK2s"):
                raw = {o["code"]: o for o in self.plan.options.get(self.ask["about"], [])}
                rows = []
                for o in self.ask["options"]:
                    r = raw.get(o["code"]) or {}
                    gids = r.get("gids") or []
                    key = mat.summary_key(f"{self.ask['bk']}|{self.ask['about']}", o["code"], gids)
                    rows.append((key, gids, {"option": True, "concern_name": o["name"],
                                             "holder": r.get("holder") or o.get("holder") or ""}))  # 0.3 VO4 · EM4
                rule = "QY3" if self.ask["bk"] == "BK2" else "QY7"
                ns = mat.add_summaries(tm, rule, {"about": self._name(self.ask["about"])}, rows,
                                       self.conv.summaries)
                opt_n = {o["code"]: k for o, k in zip(self.ask["options"], ns, strict=True)}
            raw_opts = {x["code"]: x for x in self.plan.options.get(self.ask["about"], [])}
            self.ask_view = {"slot": self.ask["slot"], "about": self._name(self.ask["about"]),
                             "options": [{"name": o["name"], "holder": o.get("holder") or (raw_opts.get(o["code"]) or {}).get("holder") or "",
                                          **({"n": opt_n[o["code"]]} if o["code"] in opt_n else {})}
                                         for o in self.ask["options"]]}  # 0.3 VO4 — `layer` 대신 주인 이름
        rows = []
        for ln in self.syn["lines"]:
            p = ln["partner"]
            rows.append((syn_mod.line_key(ln["a"], p), p["gids"],
                         {"synergy": True, "with": ln["a_name"], "name": p["name"], "table": p["table"],
                          "a_layer": p["a_layer"], "same_day": p["same_day"],
                          "goal_effects": p["goal_effects"], "same_day_caution": p["caution"]}))
        if rows:
            self.syn_lines = mat.add_summaries(tm, "QY4", {}, rows, self.conv.summaries)

    def _name(self, about: str) -> str:
        table, _, code = about.partition(":")
        it = mm.find(self.tv, table, code)
        return (it or {}).get("name") or (self.el.name(table, code) if self.el is not None else "")

    def message(self, w, tm: mat.TurnMaterial) -> str:
        talk = self.kind == "talk"
        if talk or w.end_state not in NO_B_ON:
            self._summaries(tm)
        self.tm = tm
        if talk:  # TT3 · D11 — 「앱 판정」 = turn_kind · 앞 턴 블록 · 끝맺음 · seen_lines [] · 새 재료 줄 0
            self.prev_view = tk.prev_block(self.prev_row, self.prompt.kind_labels)
            j = {"turn_kind": "talk", "seen_lines": [], "ask": self.ask_view, "synergy_lines": self.syn_lines,
                 "empty": self.empty_view}
        else:
            extra = {"turn_kind": self.turn_kind["kind"], "ask": self.ask_view, "synergy_lines": self.syn_lines,
                     "empty": self.empty_view}  # AN1 — `turn_kind` = D11 값
            if self.site_view is not None:
                extra["site"] = self.site_view
            # WP-9 — 늘 더해 읽은 안전 종류(HK1 `safety_always`)는 「이번에 답할 것」(`kinds` · `fetch.kinds`)에서 뺀다 ·
            # 안전 자료 줄은 그대로 실린다(묶음 머리 `marks.by`). 손님이 물은 종류만 남는다(데이터 — `front.by`)
            by = (w.front.by if w.front is not None else None) or {}
            asked = [k for k in (w.front.kinds if w.front is not None else []) if by.get(k) != "safety_always"]
            extra["kinds"] = [KIND_NAME[k] for k in asked]
            if self.fetch_plan is not None:  # SPEC-011 AR2 — 이번 턴에 가져온 것(안 실린 종류를 「정보 없음」 으로 말하지 않게)
                fb = self.fetch_plan.brief()
                extra["fetch"] = {**fb, "kinds": [k for k in fb["kinds"] if by.get(k) != "safety_always"]}
            j = mat.judgement_v3(w, tm, self.n, kind_labels=self.prompt.kind_labels, extra=extra)
        self.close_view = close_mod.close_view(self.close, self.ask_view, self.prompt.kind_labels)
        msg = mat.message_v3(self.prompt, j, self.close_view, self.prev_view, tm, self.question)  # 「## 상담 상태」 지움
        if self.kos_text:  # 0.5 §7-1 — 블록은 질문 머리 앞
            qh = self.prompt.turn_headers["question"]
            i = msg.rfind(qh)
            msg = (msg[:i] + self.kos_text + "\n\n" + msg[i:]) if i >= 0 else msg + "\n\n" + self.kos_text
        return msg

    def check_voice(self, body: str) -> None:
        """0.3 VO10 — 기록만(답을 고치지 않는다)."""
        if self.s.chat_voice_check == "on":
            self.voice = voice_mod.check(body, self.prompt.voice_check)

    def drop_extras(self) -> None:
        self.ask, self.ask_why, self.ask_view, self.syn_lines = None, "FT5", None, []
        self.empty, self.empty_view = [], []
        self.close = close_mod.pick(None, [], [], [])
        self.syn = {**self.syn, "lines": []}

    def understand_view(self) -> dict:
        """장부 `consult.understand` — 턴 메시지 전문은 싣지 않고 바이트 수만."""
        raw, acc, pick = self.raw, self.acc, self.prompt.pick or {}
        return {"model": self.s.chat_pick_model, "thinking": self.s.chat_pick_thinking,
                "pick_version": pick.get("version"), "list_sha": self.el.sha if self.el else None,
                "aliases": self.s.chat_pick_aliases == "on", "input_bytes": self.in_bytes,
                "output_raw": raw.output_raw if raw else None,
                "parsed": vf_mod.parsed_view(self.parsed) if self.parsed is not None else None,
                "accepted": acc.view() if acc else None, "changed": self.ch, "pressed": self.pressed,
                "retry": self.retry_rec,
                "ms": raw.ms if raw else self.understand_ms, "api_ms": raw.api_ms if raw else None,
                "usage": {k: (raw.usage or {}).get(k) for k in ("input_tokens", "cache_creation_input_tokens",
                                                                "cache_read_input_tokens", "output_tokens",
                                                                "thinking_tokens")} if raw else None,
                "models": list(raw.models) if raw else [],
                "error": self.uerr}

    def targets(self) -> list[dict]:
        """턴 줄 `subjects[]` = 2차 대상 `{table, code, name}`(ask.about · 비면 메모)."""
        return [{"table": t["table"], "code": t["code"], "name": t.get("name") or ""}
                for t in (self.acc.targets if self.acc else [])]

    def ledger(self, w, err: dict | None, conv_end: str | None) -> tuple[list[dict], dict]:
        if self.skipped:
            return [], {"skipped": self.skipped, "understand": self.understand_view(), "turn_kind": self.turn_kind}
        if err is None and self.plan.list_calls:
            self.conv.list_calls = list(self.plan.list_calls)  # QS4 — 다음 턴의 「앞 리스트」(메모리만)
        out = {"blanks": blanks_mod.ledger_view(self.blanks),
               "ask": ({k: self.ask[k] for k in ("slot", "about", "options", "why")} if self.ask else None),
               "ask_why": self.ask_why, "prev_ask": self.prev_ask, "queries": self.queries,
               "synergy_lines": self.syn_lines, "turn_kind": self.turn_kind,
               "close": self.close, "viewing": ({"concern_code": self.viewing, "as_input": True} if self.viewing else None),
               "empty": self.empty, **({"voice": self.voice} if self.voice is not None else {}),
               "understand": self.understand_view(),
               "fetch": self.fetch_view(),  # SPEC-011 LG2
               "shown": {"synergy": self.tv["shown"]["synergy"]} if err is None else None,  # 대화 기록(되풀이 막기 · 상태 아님)
               **({"site_index": self.site_index_rec} if self.site_index_rec is not None else {}),
               "hub_queries": len(self.queries) - sum(1 for q in self.queries if q.get("skipped")), **self.ms}
        # WP-5 — 상담 메모(= 상태 한 벌 · 매핑이 없어도 적음) · D1 · D8 표지
        lf = self.acc.list_view() if self.acc is not None and not self.hub_error else \
            {"about": [], "site": [], "concern": [], "from": "memo", "conditions": self.lc}
        out.update(screen=self.screen_rec, cart_chat=self.cart_chat, memo=self.memo1, list_from=lf, memo_flags={"hub_error": self.hub_error or None,
                                                "understand_error": (self.uerr or {}).get("kind")})
        if self.detect_error:
            out["detect_error"] = self.detect_error
        if self.error:
            out["error"] = self.error
        if err is not None:
            out["not_counted"] = True
        return [], out
