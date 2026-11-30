"""S8-T12 · S8-T14 · S8-T15 · S8-T18(켠 턴 Jev · resolve 맞춤 꼴 0) — 한 턴 흐름(SPEC-008 §2 · §4-1 · WORK-017 WP-7)."""

from __future__ import annotations

import pytest

from tests.conftest import read_log
from tests.state_fixture import Run, state_hub
from tests.v04_fixture import set_out

SITES = {"ZZC-1": [{"site_code": "SITE-014", "site_name": "가짜이마", "concern_code": "ZZC-1", "csi_id": "CSI-1",
                    "match": "직접"},
                   {"site_code": "SITE-015", "site_name": "가짜미간", "concern_code": "ZZC-3", "csi_id": "CSI-3",
                    "match": "하위"}]}


def no_jev(name, instr, state):
    raise AssertionError("켠 턴에서 Jev 를 부르면 안 된다")


def understand_calls(log):
    return [x for x in read_log(log) if "--no-session-persistence" in x["argv"]]


def test_s8_t18_on_turn_no_jev_no_resolve_text(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli, noul=no_jev)
    try:
        set_out(fake_cli[1], [("concern", "ZZC-1")], kinds=["indication"])
        row, kinds, _ = r.turn("가짜고민 시술")
        assert row["error"] is None and "done" in kinds
        assert r.fj.requests == []
        assert not [p for t, p in r.hub.requests if t == "resolve" and p.get("text")]
        assert len(understand_calls(r.log)) == 1
    finally:
        r.close()


@pytest.mark.parametrize("case", ["timeout", "cli", "json", "list"])
def test_s8_t15_failures(tmp_path, fake_cli, monkeypatch, case):
    hub = state_hub()
    kw = {}
    if case == "list":
        hub.routes["resolve"] = lambda p: (500, {"detail": "internal: fixture"})
    if case == "timeout":
        monkeypatch.setenv("FAKE_CLI_SLEEP_UNDERSTAND", "1")
        kw["chat_pick_timeout_sec"] = 0.01
    r = Run(tmp_path, fake_cli, hub=hub, noul=no_jev, **kw)
    try:
        if case == "json":
            set_out(fake_cli[1], raw="이해 못함")
        elif case == "cli":
            (fake_cli[1] / "understand.json").write_text("not json", encoding="utf-8")
        else:
            set_out(fake_cli[1], [("concern", "ZZC-1")])
        row, kinds, _ = r.turn("가짜고민 시술")
        u = row["consult"]["understand"]
        assert u["error"]["kind"] == case
        m = row["consult"]["memo"]  # D1 — 앞 메모 그대로(첫 턴 = 빈 메모)
        assert "diff" not in row["consult"] and not any(m[k] for k in ("product", "procedure", "site"))
        assert row["consult"]["queries"] == [] and "list" not in kinds and "sites" not in kinds
        assert row["end_state"] == "입구 없음" and "done" in kinds and "turn_error" not in kinds
        assert r.fj.requests == [] and not [p for t, p in r.hub.requests if t == "resolve" and p.get("text")]
        n = len(understand_calls(r.log))
        # 고침 5(코디 ①) — JSON 깨짐만 같은 입력으로 한 번 다시 부른다(두 번 다 깨지면 그대로 실패) · 그 밖 재시도 0
        assert n == 0 if case == "list" else (n <= 1 if case == "timeout" else (n == 2 if case == "json" else n == 1))
        if case == "json":
            assert u["retry"]["kind"] == "json" and u["retry"]["ok"] is False
    finally:
        r.close()


def test_s8_t15_next_turn_normal_and_failed_mark(tmp_path, fake_cli):
    r = Run(tmp_path, fake_cli)
    try:
        set_out(fake_cli[1], raw="깨짐")
        r.turn("가짜고민 시술")
        set_out(fake_cli[1], [("product", "ZZR-1")], kinds=["overview"])
        row, kinds, _ = r.turn("가짜제품이요")
        assert row["consult"]["understand"]["error"] is None and "done" in kinds  # WP-7 — 리스트 이벤트 없음(화면 = 답 뒤)
        assert "(이해 실패)" in understand_calls(r.log)[-1]["stdin"]
    finally:
        r.close()
