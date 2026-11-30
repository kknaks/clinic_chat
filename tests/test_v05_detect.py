"""SPEC-010 WP-3 — 조건 누적 · 주제 → 진료항목(§5-0 · §5-0b · §5-1 ~ §5-3). 외부 호출 0(가짜 허브 · 가짜 CLI · 고정본 `$J`).

- 이름 일치 NM1 ~ NM7(고정본 + 실물 `$J` 가 있으면 E7 · E7b · E7d)
- 칸 → 진료항목(Detector): reach 「케이스 직접」 만 · 쪽 넘김 · 효과 길(케이스 · 시술 행만) · 계열 · 제품 하위 · 부위 SF1 ~ SF3 ·
  CZ1 · 국가 CD6 · 교집합 · 순서 · 같은 호출 한 번 · 허브 오류
- 주제 · 조건(topics.decide — 진료항목 셈은 장난감 집합): CD2 · CD4 · LS1 ~ LS3 · T1 ~ T19 · C1 ~ C7
- 한 턴 끝까지(가짜 CLI · 가짜 허브): `items` 이벤트 · 장부 `items` · `consult.topics` · 재시작 복원 · 머리 = 조건 이름
"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from clinic_chat.config import ROOT
from clinic_chat.consult import detect as dt
from clinic_chat.consult import kos_map as km
from clinic_chat.consult.server import create_app
from tests.conftest import KOS_FIXTURE, KOS_FIXTURE_ITEMS
from tests.fake_hub import FakeHub
from tests.state_fixture import Run, state_hub
from tests.v04_fixture import entry_rows, list_route

REAL = ROOT / "data" / "kos" / "myeongdong-mapping-20261120-v3.json"
need_real = pytest.mark.skipif(not REAL.is_file(), reason="실물 $J(git 무시) 없음")


def kos() -> km.KosMap:
    return km.load(KOS_FIXTURE, expect_items=KOS_FIXTURE_ITEMS)


def run(coro):
    return asyncio.run(coro)


# ---------- 이름 일치(NM) ----------


def test_nm_fixture_item_kos_and_spaces():
    m = kos()
    hits = dt.name_hits(m, "가짜턱 보톡스 A 받고 싶어요")  # NM2 — 공백 지움 · 「가짜 턱 보톡스 A」
    assert [(h.kind, h.items) for h in hits] == [("item", ["ZZ-BTX-A"])]
    hits = dt.name_hits(m, "가짜 보톡스 궁금")  # KOS 시술 이름 → 묶음 전부(NM4)
    assert [(h.kind, h.items) for h in hits] == [("kos_procedure", ["ZZ-BTX-A", "ZZ-BTX-B"])]
    assert dt.name_hits(m, "") == [] and dt.name_hits(m, "전혀 없는 말") == []


def test_nm3_longer_wins():
    m = kos()
    hits = dt.name_hits(m, "가짜 입꼬리 보톡스 B")  # 「가짜 입꼬리 보톡스 B」 ⊃ 짧은 이름 없음 · 진료항목 하나
    assert [h.name for h in hits] == ["가짜 입꼬리 보톡스 B"]


@need_real
def test_nm_real_e7_e7b_e7c_e7d():
    m = km.load(REAL)
    e7 = dt.name_hits(m, "자갈턱 주름보톡스 앨러간 하고 싶어요")
    assert any(h.kind == "item" and h.items == ["26-JUREJ-ALLG"] for h in e7)
    sof = dt.name_hits(m, "소프웨이브 받고 싶어요")  # E7b — 진료항목 이름 5 먼저 · KOS 시술 이름 묶음
    assert sof[0].kind == "item" and len(sof[0].items) == 5 and sof[1].kind == "kos_procedure"
    c = dt.name_hits(m, "입꼬리 보톡스 제오민")  # E7c
    assert any(
        "입꼬리보톡스 제오민" == h.name.replace(" ", "") or "입꼬리보톡스제오민" in h.name.replace(" ", "") for h in c
    )
    assert any(h.name == "LDM" for h in dt.name_hits(m, "LDM 받고 싶어요"))  # E7d — 낱말 경계
    assert not any(h.name == "LDM" for h in dt.name_hits(m, "LDMX 받고 싶어요"))
    por = [h for h in dt.name_hits(m, "포트라 받고 싶어요") if h.name == "포트라"]
    assert por and len({x for h in por for x in h.items}) == 5
    assert any(h.name == "셀코어" for h in dt.name_hits(m, "셀코어 궁금해요"))  # E8b — 케이스 0 이지만 이름 일치


# ---------- 칸 → 진료항목(가짜 허브) ----------


def cc_route(p):
    code = p.get("concern_code")
    rows = {
        "ZZC-A": [  # 「케이스 직접」 ZCAS-001 · 제품 경유 ZCAS-010 · 물려받은 행 ZCAS-002(E3)
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-001",
                "rows": [
                    {
                        "reach": "케이스 직접",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-001",
                        "concern_code": "ZZC-A",
                    }
                ],
            },
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-010",
                "rows": [
                    {
                        "reach": "제품 경유",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-010",
                        "concern_code": "ZZC-A",
                    }
                ],
            },
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-002",
                "rows": [
                    {
                        "reach": "케이스 직접",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-002",
                        "concern_code": "ZZC-UP",
                    }
                ],
            },
        ],
        "ZZC-E2": [
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-404",
                "rows": [
                    {
                        "reach": "케이스 직접",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-404",
                        "concern_code": "ZZC-E2",
                    }
                ],
            }
        ],
        "ZZC-PROD": [
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-001",
                "rows": [
                    {
                        "reach": "제품 경유",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-001",
                        "concern_code": "ZZC-PROD",
                    }
                ],
            }
        ],
        "ZZC-NECK": [
            {
                "candidate_table": "procedure_case",
                "candidate_code": "ZCAS-020",
                "rows": [
                    {
                        "reach": "케이스 직접",
                        "candidate_table": "procedure_case",
                        "candidate_code": "ZCAS-020",
                        "concern_code": "ZZC-NECK",
                    }
                ],
            }
        ],
    }.get(code, [])
    return {"groups": rows, "unreached": [{"reach": "제품 — 케이스 없음"}], "modality_only": []}


def scope_route(p):
    return {
        "holders": {
            "modality:ZM-1": [
                {"holder_table": "modality", "holder_code": "ZM-1", "role": "자기"},
                {"holder_table": "procedure", "holder_code": "ZPRC-020", "role": "하위 시술"},
                {"holder_table": "procedure_case", "holder_code": "ZCAS-001", "role": "하위 케이스"},
            ],
            "product:ZPRD-001": [
                {"holder_table": "product", "holder_code": "ZPRD-001", "role": "자기"},
                {"holder_table": "product", "holder_code": "ZPRD-002", "role": "하위 제품"},
                {"holder_table": "procedure", "holder_code": "ZPRC-010", "role": "물려받음"},
            ],
        }.get(p.get("node"), [])
    }


def facets_route(p):
    node, f = p.get("node"), p.get("facet")
    if f == "outcome" and node == "effect:ZEFF-1":
        return {
            "rows": [
                {"target_table": "procedure_case", "target_code": "ZCAS-002"},
                {"target_table": "procedure", "target_code": "ZPRC-010"},
                {"target_table": "modality", "target_code": "ZM-1"},
                {"target_table": "product", "target_code": "ZPRD-001"},
                {"target_table": "package", "target_code": "ZPKG-1"},
            ]
        }
    if f == "profile" and node.startswith("product:"):
        code = node.split(":", 1)[1]
        country = {"ZPRD-001": "KR", "ZPRD-002": "US", "ZPRD-010": ""}.get(code, "")
        return {"rows": [{"subject_table": "product", "subject_code": code, "country": country}]}
    return {"rows": []}


def fake_hub(**kw) -> FakeHub:
    return FakeHub({"concern_candidates": cc_route, "scope": scope_route, "facets": facets_route}, **kw)


def det(hub: FakeHub | None = None) -> tuple[dt.Detector, FakeHub]:
    h = hub or fake_hub()
    return dt.Detector(kos(), h.client(page_limit=2)), h


def v(t, c, name=""):
    return {"table": t, "code": c, "name": name}


def test_concern_case_direct_only_paging_and_dropped():
    d, h = det()
    r = run(d.items({"concern": [v("concern", "ZZC-A")]}))
    assert r.codes == ["ZZ-BTX-A", "ZZ-BTX-B"]  # 「케이스 직접」 만 · 제품 경유 ZCAS-010(LIFT) 0(E1 · E3b)
    assert r.dropped_reach == {"제품 경유": 1} and r.upper == ["ZZC-UP"]  # E3 — 물려받은 행
    assert sum(1 for t, p in h.requests if t == "concern_candidates") == 2  # 3 묶음 · 쪽 2 개(read_all 끝까지)
    assert all(
        p.get("upper") == "auto" and p.get("to_procedure") == "none" for t, p in h.requests if t == "concern_candidates"
    )


def test_concern_e2_e3b():
    d, _ = det()
    assert run(d.items({"concern": [v("concern", "ZZC-E2")]})).codes == []  # E2 — 케이스 직접인데 by_case 0
    r = run(d.items({"concern": [v("concern", "ZZC-PROD")]}))
    assert r.codes == [] and r.dropped_reach == {"제품 경유": 1}  # E3b


def test_effect_case_and_procedure_rows_only():
    d, _ = det()
    r = run(d.items({"effect": [v("effect", "ZEFF-1")]}))
    assert r.codes == ["ZZ-BTX-B", "ZZ-LIFT"]  # E15 · N2 — 케이스 ZCAS-002 + 시술 ZPRC-010
    assert r.dropped_reach == {"modality": 1, "product": 1, "package": 1}


def test_modality_product_procedure_case_paths():
    d, _ = det()
    assert run(d.items({"procedure": [v("modality", "ZM-1")]})).codes == ["ZZ--"]  # E6 — 계열 → 시술 행만
    assert run(d.items({"product": [v("product", "ZPRD-001")]})).codes == ["ZZ-BTX-A", "ZZ-BTX-B"]  # E8 하위 제품
    assert run(d.items({"procedure": [v("procedure", "ZPRC-001")]})).codes == ["ZZ-BTX-A", "ZZ-BTX-B"]  # E5
    assert run(d.items({"procedure": [v("procedure_case", "ZCAS-010")]})).codes == ["ZZ-LIFT"]  # E18


def test_site_sf2_sf3_and_cz1():
    d, _ = det()
    assert run(d.items({"site": [v("site", "ZS-072")]})).codes == [
        "ZZ-BTX-A",
        "ZZ-LIFT",
    ]  # E4 — 자손 + 조상 얼굴(얼굴 · 몸 가능)
    face = run(d.items({"site": [v("site", "ZS-007")]})).codes
    assert face == ["ZZ-BTX-A", "ZZ-BTX-B", "ZZ-LIFT"] and "ZZ-시트" not in face  # E4b — CZ1(케이스 0)
    assert run(d.items({"site": [v("site", "ZS-079")]})).codes == [
        "ZZ-LIFT",
        "ZZ--",
    ]  # 몸 부위 — 조상 몸(얼굴 · 몸 가능)
    assert run(d.items({"site": [v("site", "ZS-404")]})).codes == []


def test_intersection_and_one_call_per_args():
    d, h = det()
    r = run(d.items({"concern": [v("concern", "ZZC-A")], "site": [v("site", "ZS-072")]}))
    assert r.codes == ["ZZ-BTX-A"] and r.by["ZZ-BTX-A"] == ["site", "concern"]  # E9
    run(d.items({"concern": [v("concern", "ZZC-A")]}))
    assert sum(1 for t, p in h.requests if t == "concern_candidates" and not p.get("cursor")) == 1  # §5-2 한 번


def test_country_cd6():
    d, _ = det()
    r = run(d.items({"procedure": [v("procedure", "ZPRC-001")], "country": "KR"}))
    assert r.codes == ["ZZ-BTX-A"] and r.country_dropped == 0  # C5 — ZPRD-001 KR
    r2 = run(d.items({"site": [v("site", "ZS-007")], "country": "KR"}))
    assert r2.codes == ["ZZ-BTX-A"] and r2.country_dropped == 1  # 써 LIFT 제품 국가 빈칸 → 뺀 수 1(R7)
    assert run(d.items({"procedure": [v("procedure", "ZPRC-001")], "country": "수입"})).codes == ["ZZ-BTX-B"]


def test_hub_error_drops_that_basis_only():
    hub = fake_hub()
    hub.routes["concern_candidates"] = lambda p: (500, {"detail": "internal: fixture"})
    d, _ = det(hub)
    r = run(d.items({"concern": [v("concern", "ZZC-A")], "procedure": [v("procedure", "ZPRC-001")]}))
    assert r.errors and r.errors[0]["slot"] == "concern"
    assert r.codes == ["ZZ-BTX-A", "ZZ-BTX-B"] and "concern" not in r.per_slot  # 검수 P1-1 — 오류 칸은 교집합에서 뺌
    assert d.errors and d.errors[0]["code"] == "ZZC-A"


def test_hub_error_one_value_of_slot():
    hub = fake_hub()
    hub.routes["concern_candidates"] = lambda p: (
        (500, {"detail": "x"}) if p.get("concern_code") == "ZZC-E2" else cc_route(p)
    )
    d, _ = det(hub)
    r = run(d.items({"concern": [v("concern", "ZZC-A"), v("concern", "ZZC-E2")]}))
    assert r.codes == ["ZZ-BTX-A", "ZZ-BTX-B"] and len(r.errors) == 1  # 오류 값만 그 칸 합집합에서 빠짐


def test_country_asks_only_products_of_other_slots():
    hub = fake_hub()
    d, h = det(hub)
    run(d.items({"procedure": [v("procedure", "ZPRC-001")], "country": "KR"}))
    asked = sorted(p["node"] for t, p in h.requests if t == "facets" and p.get("facet") == "profile")
    assert asked == ["product:ZPRD-001", "product:ZPRD-002"]  # 검수 P2-4 — ZPRD-010 은 안 물음


# ---------- 주제 · 조건(장난감 셈) ----------

U = {  # 값 코드 → 진료항목 집합(장난감)
    "S-BOL": set(range(1, 9)) | {20},
    "C-VOL": set(range(1, 7)),
    "P-FIL": set(range(1, 7)) | {9},
    "R-JUV": {1},
    "C-GIMI": set(range(10, 37)),
    "C-WRK": set(range(40, 61)),
    "S-JAW": {45, 46, 100},
    "C-DHJ": set(range(80, 95)),
    "R-THM": set(range(100, 105)),
    "C-BOLKK": set(),
    "S-CALF": {110},
    "R-JUV2": {1, 2},
}


def V(code: str, table: str | None = None) -> dict:
    t = table or {"S": "site", "C": "concern", "P": "procedure", "R": "product"}[code[0]]
    return {"table": t, "code": code, "name": code}


async def toy(conds: dict) -> list[str]:
    sets = []
    for s in dt.SLOTS:
        if conds.get(s):
            sets.append(set().union(*[U.get(x["code"], set()) for x in conds[s]]))
    return [str(x) for x in sorted(set.intersection(*sets))] if sets else []


# ---------- 한 턴 끝까지(가짜 CLI · 가짜 허브) ----------

EXTRA_ENTRY = [
    {
        "entity_table": "procedure",
        "entity_code": "ZPRC-001",
        "entity_name": "가짜보톡스시술",
        "name_kind": "정식",
        "text": "가짜보톡스시술",
    },
    {
        "entity_table": "procedure",
        "entity_code": "ZPRC-010",
        "entity_name": "가짜리프팅시술",
        "name_kind": "정식",
        "text": "가짜리프팅시술",
    },
    {
        "entity_table": "product",
        "entity_code": "ZPRD-010",
        "entity_name": "가짜기기제품",
        "name_kind": "정식",
        "text": "가짜기기제품",
    },
]


def understand_out(targets, topic=None, country=None) -> str:
    """SPEC-013 §1-2 꼴(`tests.v04_fixture.out`) — `topic` 은 옛 칸(쓰지 않음)."""
    from tests.v04_fixture import out

    return out(list(targets), country=country)


def test_turns_items_event_from_answer_and_restart(tmp_path, fake_cli):
    """WP-7 — 화면(`items` 조각) = 이번 답이 추천 · 말한 진료항목(답 글 이름 일치) · 후보(`items.codes`)는 블록 입력 ·
    답이 진료항목을 말하지 않으면 화면 그대로 · 재시작 복원(`consult.screen`)."""
    from tests.v04_fixture import set_answer

    hub = state_hub()
    hub.routes["resolve"] = list_route(entry_rows() + EXTRA_ENTRY)
    r = Run(tmp_path, fake_cli, hub=hub)
    try:
        (fake_cli[1] / "understand.json").write_text(understand_out([("procedure", "ZPRC-001")]), encoding="utf-8")
        set_answer(fake_cli[1], "가짜 턱 보톡스 A 를 권해 드려요.")
        row, kinds, body = r.turn("가짜보톡스시술 궁금해요")
        assert row["items"]["codes"] == ["ZZ-BTX-A", "ZZ-BTX-B"]  # 후보(3차 블록)
        assert "items" in kinds and kinds.index("items") < kinds.index("done")
        assert row["consult"]["screen"] == {"codes": ["ZZ-BTX-A"], "sites": ["ZS-072"], "from": "answer"}
        set_answer(fake_cli[1], "더 궁금한 점이 있으세요?")  # 진료항목 이름 0 → 화면 그대로
        row2, kinds2, _ = r.turn("고마워요")
        assert "items" not in kinds2 and row2["consult"]["screen"] is None
        page = r.c.get(f"/c/{r.cid}").text
        assert 'data-code="ZZ-BTX-A"' in page and 'data-code="ZZ-BTX-B"' not in page
    finally:
        r.close()
    page2 = TestClient(create_app(r.s)).get(f"/c/{r.cid}").text  # 재시작 — 마지막 `consult.screen`
    assert 'data-code="ZZ-BTX-A"' in page2 and 'data-code="ZZ-BTX-B"' not in page2


def test_turn_message_has_memo_block_not_topics(tmp_path, fake_cli):
    """WP-5 — 둘째 턴 1차 입력 = 앞 메모(세 칸 이름) · 주제 블록 · 코드 0."""
    hub = state_hub()
    hub.routes["resolve"] = list_route(entry_rows() + EXTRA_ENTRY)
    r = Run(tmp_path, fake_cli, hub=hub)
    try:
        (fake_cli[1] / "understand.json").write_text(understand_out([("procedure", "ZPRC-001")]), encoding="utf-8")
        r.turn("가짜보톡스시술")
        r.turn("가격은요")
        msgs = [json.loads(x)["stdin"] for x in r.log.read_text(encoding="utf-8").splitlines()
                if "--no-session-persistence" in x]
        m = msgs[-1]
        assert "# 상담 메모" in m and "시술: procedure:ZPRC-001" in m and "# 주제" not in m
    finally:
        r.close()


def test_header_names_deduped():
    from clinic_chat.consult import items_view as iv

    c = {"procedure": [{"table": "name", "code": "item:LDM", "name": "LDM"}], "product": [{"code": "P", "name": "LDM"}]}
    assert iv.cond_names(c) == ["LDM"]  # 실물 LDM — 제품 이름 · 이름 일치가 같은 글자면 한 번


def test_p1_1_hub_error_turn_keeps_memo_and_list(tmp_path, fake_cli):
    """D8 — 허브 오류는 「0 결과」 가 아니다: 그 턴은 앞 메모 · 목록 그대로(조각 없음)."""
    hub = state_hub()
    hub.routes["resolve"] = list_route(entry_rows() + EXTRA_ENTRY)
    r = Run(tmp_path, fake_cli, hub=hub)
    try:
        (fake_cli[1] / "understand.json").write_text(understand_out([("procedure", "ZPRC-001")]), encoding="utf-8")
        row1, _, _ = r.turn("가짜보톡스시술")
        hub.routes["scope"] = lambda p: (500, {"detail": "internal: fixture"})
        (fake_cli[1] / "understand.json").write_text(
            understand_out([("procedure", "ZPRC-001"), ("product", "ZPRD-010")]), encoding="utf-8")
        row2, kinds2, _ = r.turn("가짜기기제품도 있어요")
        c1, c2 = row1["consult"], row2["consult"]
        assert row2["items"]["hub_error"] is True and row2["items"]["errors"][0]["slot"] == "product"
        assert c2["memo"] == c1["memo"] and c2["memo_flags"]["hub_error"] is True  # 메모 그대로
        assert row2["items"]["codes"] == row1["items"]["codes"] and "items" not in kinds2  # 목록 그대로(조각 없음)
    finally:
        r.close()
