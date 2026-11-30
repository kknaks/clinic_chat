"""WP-6 — `list` 조각 · 표지(S5-T12 · T14 · 코디 W-3 · 검수 §3-2 ①-a) — 가짜 셋 · 켠 상태 명시."""

from __future__ import annotations

import re
from pathlib import Path

from clinic_chat.consult.render import Render
from tests.state_fixture import Run
from tests.v04_fixture import set_out

CONSULT = Path(__file__).resolve().parent.parent / "clinic_chat" / "consult"
HANGUL = re.compile(r"[가-힣]")
NEW_CODE = ("state.py", "plan.py", "blanks.py", "synergy.py", "e5.py")
NEW_TEMPLATES = ("list_interest.html", "list_synergy.html", "list.html")


def _event_html(body: str, name: str) -> str:
    for block in body.strip().split("\n\n"):
        if f"event: {name}" in block:
            return "".join(ln[6:] for ln in block.splitlines() if ln.startswith("data: "))
    return ""

def test_unchanged_list_not_resent(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli)
    set_out(fake_cli[1], [("concern", "ZZC-1")], kinds=["indication"])
    r.turn("가짜고민 시술")
    row, kinds, _ = r.turn("가짜고민 다시")
    assert "list" not in kinds and row["list"] is None  # SC3 — 바뀐 것이 없으면 안 보낸다
    r.close()


def test_off_list_render_unchanged():
    lst = {"concerns": [{"concern_code": "C", "concern_name": "n", "inherited_from": None,
                         "modalities": [{"modality_name": "m", "procedures": [
                             {"procedure_code": "P", "procedure_name": "p", "reach": ["r"], "concern_match": ["c"],
                              "gids": []}]}], "modality_only": [], "unreached": [], "counts": {}}]}
    out = Render().list(lst)
    assert "data-interest" not in out and "data-synergy" not in out and "cs-interest" not in out
    assert '<div class="cs-mod">' in out and '<li class="cs-proc" data-procedure-code="P">' in out


def _strip(text: str, kind: str) -> str:
    if kind == "py":
        text = re.sub(r'(?s)""".*?"""', "", text)
        return "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    return re.sub(r"(?s)\{#.*?#\}", "", text)


def test_s5_t14_no_hangul_in_new_code_and_templates():
    """새 코드 · 새 조각에 한글 문장 0 — 예외는 실측 입력 글(`consult/e5_inputs.json` — 시험 자료 · 화면에 보일 문장 아님)."""
    bad = []
    for name in NEW_CODE:
        p = CONSULT / name
        if p.is_file() and HANGUL.search(_strip(p.read_text(encoding="utf-8"), "py")):
            bad.append(name)
    for name in NEW_TEMPLATES:
        p = CONSULT / "templates" / "partials" / name
        if HANGUL.search(_strip(p.read_text(encoding="utf-8"), "html")):
            bad.append(name)
    assert bad == []
    for name in NEW_TEMPLATES:
        t = (CONSULT / "templates" / "partials" / name).read_text(encoding="utf-8")
        assert "style=" not in t and not re.search(r"\son[a-z]+=", t) and "<script" not in t
