"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, performance, pareto]
owner: engine-team
status: active
--- /L9_META ---

tests/performance/test_pareto_numerics.py
Wall-time bounds for the vectorised Pareto and KS kernels (NUM-N1..N3)
and the calibration Kendall-tau kernel (NUM-N4).

Each bound is the best of three runs, so one scheduler stall does not fail the
suite. Baselines on the scalar implementation (8eaa484): ranks at n=1000 took
0.625 s, discovery with 1000 samples x 1000 outcomes 1.416 s, KS at 5k x 5k
2.193 s. NUM-N4 baseline (scalar pairwise tau, 2026-12-31 sandbox): n=5000
took 2.138 s.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any

import pytest

from engine.scoring.calibration import _kendall_tau, score_distribution_drift
from engine.scoring.pareto import discover_pareto_weights, non_dominated_ranks

pytestmark = pytest.mark.performance

RANKS_BOUND_S = 0.200
DISCOVER_BOUND_S = 0.500
KS_BOUND_S = 0.100
TAU_BOUND_S = 0.100
DIMS = ["geo", "price", "rate", "fit"]


def _best_of(fn: Callable[[], Any], runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def test_ranks_at_1000_within_bound() -> None:
    rng = random.Random(7)
    vectors = [{d: rng.random() for d in DIMS} for _ in range(1000)]
    elapsed = _best_of(lambda: non_dominated_ranks(vectors, DIMS, {"price": "minimize"}))
    assert elapsed < RANKS_BOUND_S, f"ranks@1000 took {elapsed:.3f}s"


def test_discover_1000_samples_1000_outcomes_within_bound() -> None:
    rng = random.Random(11)
    history = [{"dimension_scores": {d: rng.random() for d in DIMS}} for _ in range(1000)]
    weights = dict.fromkeys(DIMS, 0.25)
    elapsed = _best_of(lambda: discover_pareto_weights(DIMS, weights, outcome_history=history, n_samples=1000, seed=42))
    assert elapsed < DISCOVER_BOUND_S, f"discover 1000x1000 took {elapsed:.3f}s"


def test_ks_5k_within_bound() -> None:
    rng = random.Random(13)
    baseline = [rng.random() for _ in range(5000)]
    current = [rng.random() * 0.9 for _ in range(5000)]
    elapsed = _best_of(lambda: score_distribution_drift(baseline, current))
    assert elapsed < KS_BOUND_S, f"KS 5k x 5k took {elapsed:.3f}s"


def test_kendall_tau_at_5000_within_bound() -> None:
    rng = random.Random(17)
    abstract = [f"c{i}" for i in range(5000)]
    abstract_pos = {cid: i for i, cid in enumerate(abstract)}
    concrete = abstract[:]
    rng.shuffle(concrete)
    elapsed = _best_of(lambda: _kendall_tau(concrete, abstract_pos))
    assert elapsed < TAU_BOUND_S, f"tau@5000 took {elapsed:.3f}s"
