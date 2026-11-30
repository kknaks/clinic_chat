"""0.3 WP-7 — 점 누적 · 누르기 · `viewing`(SPEC-006 §7 FD1 ~ FD7 · FD9 ~ FD11 · S6-T17 ~ T19 · 코디 W-1 · W-2 · B-2 · B-4)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from clinic_chat.consult.render import TEMPLATES
from clinic_chat.consult.sites import place
from tests.conftest import read_log
from tests.state_fixture import Run, state_hub
from tests.v04_fixture import out, set_map

ROOT = Path(__file__).resolve().parent.parent
FACE_SHA = {"clinic_chat/consult/templates/_face.svg": "6337a357a3b9eff57e57b9dfede839f44b2ddc33",
            "clinic_chat/consult/face_coords.py": "669574aa1df52bcbb229b9cba73f547d260dcf3d"}  # WP-0 때 뜬 sha1(shasum)
SUB = "하위"  # 허브 `match` 값 「하위」
DIRECT = "직접"  # 「직접」
SITES = {"ZZC-1": [{"site_code": "SITE-014", "site_name": "가짜이마", "concern_code": "ZZC-1", "csi_id": "CSI-1",
                    "match": DIRECT}],
         "ZZC-2": [{"site_code": "SITE-015", "site_name": "가짜미간", "concern_code": "ZZC-2", "csi_id": "CSI-2",
                    "match": DIRECT},
                   {"site_code": "SITE-046", "site_name": "가짜볼", "concern_code": "ZZC-3", "csi_id": "CSI-3",
                    "match": SUB}]}
# 0.4 — 입력 = 가짜 이해 출력(이번 말 낱말 → 출력 · 「됐어요」 가 먼저)
# SPEC-013 — 1차가 주제 목록 전체를 낸다(지금 주제 고민 칸 · 첫 값 = 지금 보는 고민) · 「됐어요」 = 1차가 그 고민을 뺀 목록
UMAP = {"됐어요": out([("concern", "ZZC-9"), ("concern", "ZZC-1")]), "그렇군요": out([], kind="talk"),
        "가짜윗고민": out([("concern", "ZZC-2"), ("concern", "ZZC-1")], kinds=["indication"]),
        "가짜고민": out([("concern", "ZZC-1")], kinds=["indication"]),
        "가짜팔자": out([("concern", "ZZC-9"), ("concern", "ZZC-2"), ("concern", "ZZC-1")], kinds=["indication"]),
        "*": out([])}


@pytest.fixture
def run(tmp_path, fake_cli):
    set_map(fake_cli[1], UMAP)
    r = Run(tmp_path, fake_cli, hub=state_hub(sites=SITES), chat_ask_max=0)
    yield r
    r.close()


def sites_frag(body: str) -> str:
    blk = body.split("event: sites\n", 1)[1].split("\n\n", 1)[0]
    return "\n".join(ln[6:] for ln in blk.splitlines() if ln.startswith("data: "))


def dots(row):
    return {d["site_code"]: d for d in row["sites"]["dots"]}


# ───── S6-T17 점 누적 ─────

def test_s6_t17_place_focus_and_old_shape():
    pairs = [{"concern_code": "C1", "site_code": "SITE-014", "site_name": "a", "csi_id": "1", "asked": "C1",
              "match": DIRECT},
             {"concern_code": "C3", "site_code": "SITE-007", "site_name": "c", "csi_id": "2", "asked": "C2",
              "match": SUB}]
    s = place(pairs, "C2")
    assert s["dots"][0]["focus"] is False and s["labels"][0]["focus"] is True
    assert s["labels"][0]["concern_codes"] == ["C3"] and s["labels"][0]["asked_codes"] == ["C2"]
    old = place([{k: v for k, v in p.items() if k not in ("asked", "match")} for p in pairs])
    assert "focus" not in old["dots"][0] and "concern_codes" not in old["labels"][0]  # 0.1 꼴 그대로


# ───── S6-T18 누르기 ─────

# ───── S6-T19 viewing ─────
# SPEC-013 §3-3 — 앱이 누른 고민으로 focus 를 옮기던 `_viewing`(W-2 포함)은 지움. 누른 것은 1차 입력 「# 누른 것」 줄(1차 몫).


def test_s6_t19_viewing_is_1st_input_line(run):
    run.turn("가짜고민 시술")
    run.n += 1
    run.c.post(f"/c/{run.cid}/turns", data={"text": "이 중에 뭐가 좋아요", "viewing": "ZZC-1"})
    run.c.get(f"/c/{run.cid}/turns/{run.n}/events")
    row = run.rows()[-1]
    stdin = [x for x in read_log(run.log) if "--no-session-persistence" in x["argv"]][-1]["stdin"]
    assert "# 누른 것\n가짜고민(concern:ZZC-1)" in stdin  # 화면 사실을 입력 줄로만(판단 0)
    assert row["consult"]["viewing"] == {"concern_code": "ZZC-1", "as_input": True}
    assert row["consult"]["understand"]["pressed"] == ["가짜고민(concern:ZZC-1)"]


def test_fd9_face_files_unchanged_and_t23():
    for f, sha in FACE_SHA.items():
        assert hashlib.sha1((ROOT / f).read_bytes()).hexdigest() == sha, f  # shasum(sha1) 값
    body = re.sub(r"(?s)\{#.*?#\}", "", (TEMPLATES / "partials" / "sites.html").read_text(encoding="utf-8"))
    assert not re.search(r"[가-힣]", body)
