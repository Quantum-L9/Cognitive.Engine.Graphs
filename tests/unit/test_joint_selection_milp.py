"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, scoring, joint-selection, milp]
owner: engine-team
status: active
--- /L9_META ---

Joint-selection provider against the real ``scipy.optimize.milp``.

Pack-04 adversarial cases (verbatim figures), the lower-conjunction ablation,
real fallbacks, and agreement with brute-force enumeration on seeded instances.

SciPy is the optional ``solver`` extra. The ``full`` profile (``make setup``,
PR CI) installs it, so under CI a missing SciPy fails this module instead of
skipping; elsewhere it skips. ``test_joint_selection.py`` runs without SciPy.
"""

from __future__ import annotations

import importlib.util
import itertools
import math
import os
import random
from typing import Any

import pytest

if os.environ.get("CI") and importlib.util.find_spec("scipy") is None:
    pytest.fail("`solver` extra missing under CI: the MILP tests must run, not skip", pytrace=False)
pytest.importorskip("scipy.optimize", reason="optional `solver` extra not installed")

from engine.scoring import joint_selection as js

pytestmark = pytest.mark.unit


def c(i: str, u: float | None, **kw: Any) -> js.Candidate:
    return js.Candidate(id=i, utility=u, **kw)


def unit_cost(us: dict[str, float], cap: float) -> dict[str, Any]:
    return {"candidates": [c(i, u, cost={"cap": 1.0}) for i, u in us.items()], "budgets": {"cap": cap}}


ABC = {"A": 10.0, "B": 9.0, "C": 6.0}


def test_pack04_complement_lost_by_precut() -> None:
    p = js.Problem(
        **unit_cost(ABC, 2.0),
        interactions=[
            js.Interaction(a="A", b="B", value=0.0),
            js.Interaction(a="A", b="C", value=0.0),
            js.Interaction(a="B", b="C", value=10.0),
        ],
    )
    r = js.solve(p)
    assert r["selection"] == ["B", "C"]
    assert r["objective"] == 25.0
    assert js.check(p, ["A", "B"])["objective"] == 19.0  # what a top-2 pre-cut keeps


def test_pack04_negative_interaction_and_ablation() -> None:
    p = js.Problem(**unit_cost(ABC, 2.0), interactions=[js.Interaction(a="A", b="B", value=-12.0)])
    r = js.solve(p)
    assert r["selection"] == ["A", "C"]
    assert r["objective"] == 16.0
    assert js.check(p, ["B", "C"])["objective"] == 15.0
    assert js.check(p, ["A", "B"])["objective"] == 7.0
    abl = js.solve(p, ablate_lower=True)  # without y >= x_i + x_j - 1 the solver books 19 for A+B
    assert abl["status"] == "checker_rejected"
    assert abl["solver"]["objective_incumbent"] == pytest.approx(19.0)


def test_pack04_prerequisite_c_wins_and_forced_a_infeasible() -> None:
    p = js.Problem(**unit_cost({"A": 10.0, "B": 1.0, "C": 7.0}, 1.0), prerequisites=[("A", "B")])
    r = js.solve(p)
    assert r["selection"] == ["C"]
    assert r["objective"] == 7.0
    forced = p.model_copy(update={"forced": ["A"]})
    assert js.solve(forced)["status"] == "infeasible"
    sel, rec = js.select_or_fallback(forced, ["C"])
    assert sel == ["C"]
    assert rec["fallback_reason"] == "infeasible"


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_pack04_ties_both_preserved(order: tuple[str, str]) -> None:
    p = js.Problem(candidates=[c(i, 5.0) for i in order], max_selected=1)
    r = js.solve(p)
    assert r["optima"] == [["A"], ["B"]]
    assert r["selection"] == ["A"]
    assert r["objective"] == 5.0


def test_pack04_all_negative_gives_empty_set() -> None:
    r = js.solve(js.Problem(candidates=[c("A", -1.0), c("B", -2.0), c("C", -3.0)]))
    assert r["status"] == "optimal"
    assert r["selection"] == []
    assert r["objective"] == 0.0


@pytest.mark.parametrize(
    ("interval", "cls"),
    [
        (js.Interval(lo=1.0, hi=4.0), "known_only_robust"),  # cannot displace A
        (js.Interval(lo=4.0, hi=6.0), "conditional"),
        (js.Interval(lo=4.0, hi=None), "conditional"),  # missing upper bound: no unconditional winner
        (None, "threshold_only"),
    ],
)
def test_pack04_unknown_x(interval: js.Interval | None, cls: str) -> None:
    p = js.Problem(candidates=[c("A", 5.0), c("X", None, utility_interval=interval)], max_selected=1)
    r = js.solve(p)
    assert r["selection"] == ["A"]  # known-only solve: X's missing value is never zero
    (f,) = r["frontier"]
    assert f["id"] == "X"
    assert f["flip_threshold"] == 5.0
    assert f["classification"] == cls


def test_real_time_limit_and_model_error_fallbacks() -> None:
    rnd = random.Random(7)
    n = 120
    hard = js.Problem(
        candidates=[c(f"c{i}", rnd.gauss(3, 3)) for i in range(n)],
        interactions=[
            js.Interaction(a=f"c{i}", b=f"c{j}", value=rnd.gauss(0, 3))
            for i in range(n)
            for j in range(i + 1, n)
            if rnd.random() < 0.25
        ],
    )
    _, rec = js.select_or_fallback(hard, ["c0"], time_limit=1e-6)
    assert rec["fallback_reason"] == "time_limit"
    huge = js.Problem(candidates=[c("A", 1.0, cost={"b": 1e15})], budgets={"b": 2e15})
    _, rec = js.select_or_fallback(huge, ["A"])
    assert rec["fallback_reason"] == "solver_error"
    assert "Model error" in rec["solver"]["message"]


def _brute(p: js.Problem) -> float | None:
    best = None
    ids = [x.id for x in p.candidates]
    for k in range(len(ids) + 1):
        for s in itertools.combinations(ids, k):
            chk = js.check(p, list(s))
            if (chk["feasible"] and best is None) or (chk["feasible"] and chk["objective"] > best):
                best = chk["objective"]
    return best


@pytest.mark.parametrize("seed", range(20261221, 20261241))
def test_checker_and_milp_agree_with_brute_force(seed: int) -> None:
    rnd = random.Random(seed)
    n = rnd.randint(5, 10)
    ids = [f"c{i}" for i in range(n)]
    p = js.Problem(
        candidates=[
            c(
                i,
                round(rnd.gauss(3, 3), 6),
                cost={"b1": round(rnd.uniform(0.5, 5), 4), "b2": round(rnd.uniform(0.5, 5), 4)},
            )
            for i in ids
        ],
        budgets={"b1": round(n * 1.2, 4), "b2": round(n * 1.0, 4)},
        interactions=[
            js.Interaction(a=a, b=b, value=round(rnd.gauss(0, 3), 6))
            for a, b in itertools.combinations(ids, 2)
            if rnd.random() < 0.3
        ],
        max_selected=rnd.randint(2, n),
        exclusions=[rnd.sample(ids, 2)],
        prerequisites=[tuple(rnd.sample(ids, 2))],
    )
    expected = _brute(p)
    r = js.solve(p)
    if expected is None:
        assert r["status"] == "infeasible"
        return
    assert r["status"] == "optimal"
    assert r["check"]["feasible"]
    assert math.isclose(r["objective"], expected, abs_tol=1e-6)
    assert math.isclose(r["check"]["objective"], r["solver"]["objective_incumbent"], abs_tol=1e-6)
