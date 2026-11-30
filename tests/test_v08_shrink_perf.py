"""SPEC-013 WP-4 2 회차 — `material.shrink` 성능 고침: 옛 꼴(`_shrink_old`)과 결과(남는 행 · 줄 · 풀 · new_lines · 기록)가 같고,
큰 재료(수백 묶음 · 수천 행)에서도 `fits` 부름이 로그 수준이다. 외부 호출 0."""

from __future__ import annotations

import copy
import json
import random
import time

from clinic_chat.consult import material as mat


def make(seed: int, n_groups: int, max_rows: int) -> mat.TurnMaterial:
    rnd = random.Random(seed)
    groups, n = [], 1
    for gi in range(n_groups):
        rows = []
        for _ in range(rnd.randint(0, max_rows)):
            rows.append({"n": n, "text": "가" * rnd.randint(1, 120)})
            n += 1
        groups.append({"group": gi, "table": f"g_t{gi % 5}", "rows": rows, "lines": [r["n"] for r in rows]})
    summ = [{"group": "s", "table": "summary", "rows": [{"n": n + i, "text": "나" * 30} for i in range(rnd.randint(0, 6))]}]
    return mat.TurnMaterial(groups=groups, summary_groups=summ, new_lines=[{"n": i} for i in range(1, n + 8)])


def fits_under(limit: int, counter: list[int]):
    def fits(t: mat.TurnMaterial) -> bool:
        counter[0] += 1
        return len(json.dumps(t.groups + t.summary_groups, ensure_ascii=False).encode()) < limit
    return fits


def state(t: mat.TurnMaterial):
    return json.dumps([t.groups, t.summary_groups, t.new_lines], ensure_ascii=False, sort_keys=True)


def test_shrink_same_as_old_on_random_materials():
    for seed in range(60):
        base = make(seed, random.Random(seed).randint(1, 25), 30)
        full = len(json.dumps(base.groups + base.summary_groups, ensure_ascii=False).encode())
        for frac in (0.0, 0.05, 0.3, 0.6, 0.95, 1.2):
            a, b = copy.deepcopy(base), copy.deepcopy(base)
            ra = mat._shrink_old(a, fits_under(int(full * frac), [0]))
            rb = mat.shrink(b, fits_under(int(full * frac), [0]))
            assert ra == rb and state(a) == state(b), (seed, frac)


def test_shrink_large_material_is_fast_and_same():
    base = make(7, 396, 25)  # 실물 꼴(396 묶음 · 수천 행)
    full = len(json.dumps(base.groups + base.summary_groups, ensure_ascii=False).encode())
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    ca, cb = [0], [0]
    t0 = time.perf_counter()
    rb = mat.shrink(b, fits_under(full // 20, cb))
    dt = time.perf_counter() - t0
    ra = mat._shrink_old(a, fits_under(full // 20, ca))
    assert ra == rb and state(a) == state(b)
    assert cb[0] <= 40 < ca[0] and dt < 10  # fits 부름 = 로그 수준(옛 꼴은 단계마다)
