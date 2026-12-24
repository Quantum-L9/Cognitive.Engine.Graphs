"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, joint-selection, benchmark]
owner: engine-team
status: active
--- /L9_META ---

One slice of ``tools/bench/joint_selection_bench.py`` as a test: the adversarial
set contains an instance that branch-and-bound does not solve at the root node,
and the provider's answer on it is checker-verified and beats the default only
where the default is infeasible.
"""

from __future__ import annotations

import importlib.util
import os

import pytest

if os.environ.get("CI") and importlib.util.find_spec("scipy") is None:
    pytest.fail("`solver` extra missing under CI: the bench slice must run, not skip", pytrace=False)
pytest.importorskip("scipy.optimize", reason="optional `solver` extra not installed")

from tools.bench import joint_selection_bench as bench

pytestmark = pytest.mark.unit


def test_instance_set_is_seeded_and_covers_every_family() -> None:
    a = [(f, p.model_dump()) for f, _, p in bench.instances()]
    b = [(f, p.model_dump()) for f, _, p in bench.instances()]
    assert a == b
    assert {f for f, _ in a} == {
        "correlated_knapsack_2budget",
        "tight_3budget",
        "near_ties_budget",
        "negative_trap",
        "prerequisite_chains",
        "dense_interactions",
    }


def test_correlated_knapsack_is_not_solved_at_the_root_node() -> None:
    family, uses_j, problem = bench.instances()[0]
    row = bench.run_one(family, uses_j, problem, time_limit=20.0)
    assert row["milp_method"] == "milp"
    assert row["nodes"] > 1
    assert row["milp_feasible"] is True
    assert row["default_feasible"] is False  # the first top_n by score breaks both budgets


# Enough "../" to reach the filesystem root from any checkout: a fixed few levels stay
# inside the temp directory, an allowed root, when the checkout itself is under it.
@pytest.mark.parametrize("raw", ["/etc/joint.json", "../" * 64 + "joint.json", "out.txt"])
def test_output_path_refuses_traversal_and_wrong_suffix(raw: str) -> None:
    with pytest.raises(SystemExit):
        bench._output_path(raw, ".json")


def test_output_path_accepts_a_repo_file() -> None:
    target = bench.REPO_ROOT / "artifacts" / "joint.json"
    assert bench._output_path(str(target), ".json") == target


def test_negative_trap_milp_beats_the_feasible_default() -> None:
    family, uses_j, problem = next(x for x in bench.instances() if x[0] == "negative_trap")
    row = bench.run_one(family, uses_j, problem, time_limit=20.0)
    assert row["default_feasible"] is True
    assert row["milp_objective"] > row["default_objective"]
