"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, scoring, joint-selection]
owner: engine-team
status: active
--- /L9_META ---

Joint-selection provider: everything that must hold WITHOUT SciPy installed.

Validation, the independent checker, the absent-SciPy import path and every
fallback reason. Fallbacks are driven by a fake ``milp`` that returns each
status the real one can (shapes as observed on SciPy 1.18.1), so this module
needs no solver and runs in the core profile.
"""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from engine.config.settings import Settings
from engine.scoring import joint_selection as js

pytestmark = pytest.mark.unit


def _p(**kw: Any) -> js.Problem:
    base: dict[str, Any] = {
        "candidates": [js.Candidate(id=i, utility=u) for i, u in (("A", 10.0), ("B", 9.0), ("C", 6.0))],
        "max_selected": 2,
    }
    return js.Problem(**{**base, **kw})


DEFAULT = ["A", "B"]


def test_flag_declared_bool_default_off() -> None:
    field = Settings.model_fields["joint_selection_enabled"]
    assert field.annotation is bool
    assert field.default is False


def test_engine_imports_with_scipy_unimportable() -> None:
    code = (
        "import sys\n"
        "sys.modules['scipy'] = None\n"  # any `import scipy...` now raises ImportError
        "import engine.handlers, engine.scoring.joint_selection as js\n"
        "p = js.Problem(candidates=[js.Candidate(id='A', utility=1.0)])\n"
        "sel, rec = js.select_or_fallback(p, ['A'])\n"
        "assert (sel, rec['fallback_reason']) == (['A'], 'scipy_absent'), rec\n"
    )
    out = subprocess.run(  # noqa: S603 - current interpreter, test-owned literal program
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        ({"candidates": [js.Candidate(id="A", utility=float("nan"))]}, "NON_FINITE"),
        ({"candidates": [js.Candidate(id="A", utility=float("inf"))]}, "NON_FINITE"),
        ({"candidates": [js.Candidate(id="A", utility=1.0), js.Candidate(id="A", utility=2.0)]}, "DUPLICATE_ID"),
        ({"interactions": [js.Interaction(a="A", b="Z", value=1.0)]}, "DANGLING_REFERENCE"),
        ({"exclusions": [["A", "Z"]]}, "DANGLING_REFERENCE"),
        ({"prerequisites": [("A", "Z")]}, "DANGLING_REFERENCE"),
        ({"forced": ["Z"]}, "DANGLING_REFERENCE"),
        (
            {"interactions": [js.Interaction(a="A", b="B", value=1.0), js.Interaction(a="B", b="A", value=-1.0)]},
            "DUPLICATE_PAIR_CONTRADICTORY",
        ),
        (
            {"interactions": [js.Interaction(a="A", b="B", value=1.0), js.Interaction(a="B", b="A", value=1.0)]},
            "DUPLICATE_PAIR",
        ),
        ({"exclusions": [["A", "A"]]}, "DUPLICATE_REFERENCE"),
        ({"budgets": {"cap": 1.0}}, "MISSING_COST"),
        ({"min_selected": 3, "max_selected": 1}, "BAD_CARDINALITY"),
        (
            {"budgets": {"cap": -1.0}, "candidates": [js.Candidate(id="A", utility=1.0, cost={"cap": 1.0})]},
            "NEGATIVE_BUDGET",
        ),
        (
            {
                "budgets": {"cap": 1.0},
                "candidates": [js.Candidate(id="A", utility=1.0, cost={"cap": -0.5})],
            },
            "NEGATIVE_COST",
        ),
        ({"interactions": [js.Interaction(a="A", b="A", value=1.0)]}, "SELF_PAIR"),
        ({"forced": ["A", "A"]}, "DUPLICATE_REFERENCE"),
        (
            {"candidates": [js.Candidate(id="A", utility=None)], "forced": ["A"]},
            "MISSING_FORCED_EVIDENCE",
        ),
        (
            {"candidates": [js.Candidate(id="A", utility=1.0, cost={"other": 1.0})]},
            "DANGLING_REFERENCE",
        ),
        (
            {"candidates": [js.Candidate(id="A", utility=1.0, utility_interval=js.Interval(lo=float("nan")))]},
            "NON_FINITE",
        ),
    ],
)
def test_invalid_input_rejected_before_any_solve(
    monkeypatch: pytest.MonkeyPatch, mutate: dict[str, Any], code: str
) -> None:
    def boom() -> None:
        raise AssertionError("solver reached on invalid input")

    monkeypatch.setattr(js, "_load_milp", boom)
    problem = _p(**mutate)
    with pytest.raises(js.JointSelectionInputError) as err:
        js.validate(problem)
    assert err.value.code == code
    sel, rec = js.select_or_fallback(problem, DEFAULT)
    assert sel == DEFAULT
    assert rec["fallback_reason"] == "invalid_input"


def test_checker_prices_interactions_and_flags_every_violation() -> None:
    p = _p(
        interactions=[js.Interaction(a="A", b="B", value=-12.0)],
        budgets={"cap": 2.0},
        candidates=[
            js.Candidate(id=i, utility=u, cost={"cap": 1.0}, eligible=(i != "C"))
            for i, u in (("A", 10.0), ("B", 9.0), ("C", 6.0))
        ],
        exclusions=[["A", "B"]],
        prerequisites=[("B", "C")],
    )
    good = js.check(p, ["A"])
    assert good["feasible"]
    assert good["objective"] == 10.0
    bad = js.check(p, ["A", "B", "C"])
    assert bad["objective"] == 10.0 + 9.0 + 6.0 - 12.0
    text = " ".join(bad["violations"])
    for needle in ("C ineligible", "budget cap", "cardinality", "exclusion"):
        assert needle in text
    assert "B requires C" in " ".join(js.check(p, ["B"])["violations"])


def _fake(status: int, message: str, *, x: Any = None, fun: float | None = None) -> Any:
    def milp(**kw: Any) -> Any:
        xs = np.ones(len(kw["c"])) if x == "ones" else x
        f = float(kw["c"] @ xs) if fun is None and xs is not None else fun
        return SimpleNamespace(
            status=status, message=message, x=xs, fun=f, mip_node_count=1, mip_gap=0.0, mip_dual_bound=f
        )

    return lambda: (milp, lambda *a, **k: None, lambda *a, **k: None)


@pytest.mark.parametrize(
    ("fake", "reason"),
    [
        (_fake(1, "Time limit reached. (HiGHS Status 13: Time limit reached)", x="ones"), "time_limit"),
        (_fake(1, "Time limit reached. (HiGHS Status 13: model_status is Time limit reached)"), "time_limit"),
        (_fake(4, "(HiGHS Status 16: Solution limit reached)"), "time_limit"),
        (_fake(2, "The problem is infeasible. (HiGHS Status 8: model_status is Infeasible)"), "infeasible"),
        (_fake(2, "(HiGHS Status 2: Model error)"), "solver_error"),  # SciPy 1.18.1 status 2 is NOT always infeasible
        (_fake(4, "(HiGHS Status 4: Numerical error)"), "solver_error"),
        (_fake(0, "claimed optimal", x="ones"), "checker_rejected"),  # x=1 everywhere breaks max_selected=2
    ],
)
def test_every_fallback_returns_default_and_reason(monkeypatch: pytest.MonkeyPatch, fake: Any, reason: str) -> None:
    monkeypatch.setattr(js, "_load_milp", fake)
    sel, rec = js.select_or_fallback(_p(), DEFAULT)
    assert sel == DEFAULT
    assert rec["method"] == "default"
    assert rec["fallback_reason"] == reason


def test_solver_exception_is_solver_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def raising(**_: Any) -> Any:
        raise RuntimeError("HiGHS crashed")

    monkeypatch.setattr(js, "_load_milp", lambda: (raising, lambda *a, **k: None, lambda *a, **k: None))
    sel, rec = js.select_or_fallback(_p(), DEFAULT)
    assert sel == DEFAULT
    assert rec["fallback_reason"] == "solver_error"


def test_scipy_absent_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def absent() -> Any:
        raise ImportError("No module named 'scipy'")

    monkeypatch.setattr(js, "_load_milp", absent)
    sel, rec = js.select_or_fallback(_p(), DEFAULT)
    assert sel == DEFAULT
    assert rec["fallback_reason"] == "scipy_absent"


def test_empty_pool_is_not_an_empty_success() -> None:
    sel, rec = js.select_or_fallback(js.Problem(candidates=[]), [])
    assert sel == []
    assert rec["method"] == "default"
    assert rec["fallback_reason"] == "empty_input"


def _optimal_loader(mask: list[float], *, repeats: int = 1) -> Any:
    state = {"left": repeats}

    def milp(**kw: Any) -> Any:
        if state["left"] <= 0:
            return SimpleNamespace(
                status=2,
                message="The problem is infeasible. (HiGHS Status 8: model_status is Infeasible)",
                x=None,
                fun=None,
                mip_node_count=0,
                mip_gap=0.0,
                mip_dual_bound=None,
            )
        state["left"] -= 1
        xs = np.zeros(len(kw["c"]))
        width = min(len(mask), len(xs))
        xs[:width] = np.asarray(mask[:width], dtype=float)
        fun = float(kw["c"] @ xs)
        return SimpleNamespace(status=0, message="ok", x=xs, fun=fun, mip_node_count=0, mip_gap=0.0, mip_dual_bound=fun)

    return lambda: (milp, lambda *a, **k: None, lambda *a, **k: None)


def test_fake_optimal_solve_enumerates_and_builds_frontier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(js, "_load_milp", _optimal_loader([1.0, 1.0, 0.0]))
    result = js.solve(_p())
    assert result["status"] == "optimal"
    assert result["selection"] == ["A", "B"]
    unknown = js.Problem(
        candidates=[js.Candidate(id="A", utility=5.0), js.Candidate(id="X", utility=None)],
        max_selected=1,
    )
    monkeypatch.setattr(js, "_load_milp", _optimal_loader([1.0, 0.0], repeats=2))
    frontier = js.solve(unknown)
    assert frontier["status"] == "optimal"
    assert frontier["selection"] == ["A"]
    assert frontier["frontier"][0]["id"] == "X"


def test_select_rows_keeps_pool_order_and_falls_back_on_bad_score(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        {"candidate": {"id": "A"}, "score": 10.0},
        {"candidate": {"id": "B"}, "score": 9.0},
        {"candidate": {"id": "C"}, "score": 6.0},
    ]
    monkeypatch.setattr(js, "_load_milp", _optimal_loader([1.0, 0.0, 1.0]))
    kept, record = js.select_rows(rows, id_key="id", top_n=2, time_limit=1.0)
    assert [row["candidate"]["id"] for row in kept] == ["A", "C"]
    assert record["method"] == "milp"
    bad = [{"candidate": {"id": "A"}, "score": {"nested": 1}}, {"candidate": {"id": "B"}, "score": 1.0}]
    kept, record = js.select_rows(bad, id_key="id", top_n=1, time_limit=1.0)
    assert kept == bad[:1]
    assert record["fallback_reason"] == "invalid_input"
    missing = [{"candidate": {"id": "A"}, "score": None}, {"candidate": {"id": "B"}, "score": 1.0}]
    monkeypatch.setattr(js, "_load_milp", _optimal_loader([0.0, 1.0]))
    kept, record = js.select_rows(missing, id_key="id", top_n=1, time_limit=1.0)
    assert [row["candidate"]["id"] for row in kept] == ["B"]


@pytest.mark.parametrize(
    ("threshold", "interval", "status", "expected"),
    [
        (None, js.Interval(), "infeasible", "never_selectable"),
        (None, js.Interval(), "limit", "not_evaluated"),
        (5.0, js.Interval(), "optimal", "threshold_only"),
        (5.0, js.Interval(lo=1.0, hi=4.0), "optimal", "known_only_robust"),
        (5.0, js.Interval(lo=1.0, hi=5.0), "optimal", "known_only_robust_tie_at_upper"),
        (5.0, js.Interval(lo=6.0, hi=7.0), "optimal", "flip_robust"),
        (5.0, js.Interval(lo=4.0, hi=6.0), "optimal", "conditional"),
    ],
)
def test_unknown_frontier_classification(
    threshold: float | None, interval: js.Interval, status: str, expected: str
) -> None:
    assert js._classify_unknown(threshold, interval, status) == expected


def test_non_integral_optimal_claim_is_solver_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def milp(**kw: Any) -> Any:
        xs = np.full(len(kw["c"]), 0.3)
        return SimpleNamespace(status=0, message="ok", x=xs, fun=0.0, mip_node_count=0, mip_gap=0.0, mip_dual_bound=0.0)

    monkeypatch.setattr(js, "_load_milp", lambda: (milp, lambda *a, **k: None, lambda *a, **k: None))
    sel, rec = js.select_or_fallback(_p(), DEFAULT)
    assert sel == DEFAULT
    assert rec["fallback_reason"] == "solver_error"
