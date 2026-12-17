"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
--- /L9_META ---

Harness self-witnesses: the qualification metrics and splits are right.

These must PASS on any CEG revision; they test scratch code only."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "experimental_fixtures"))

import qual_lib as q  # noqa: E402
import synthetic_commerce as sc  # noqa: E402


def test_realistic_rank_averages_ties_and_sinks_nan() -> None:
    assert q.realistic_rank({"a": 3, "b": 2, "t": 2, "c": 1}, "t") == 2.5
    assert q.realistic_rank({"a": 1, "t": 1, "b": 1}, "t") == 2.0  # constant scorer is mid-rank, not rank 1
    assert q.realistic_rank({"a": 1.0, "t": float("nan")}, "t") == 2.0


def test_mrr_and_hits_hand_computed() -> None:
    rep = q.ranking_report([1, 2, 4, 10], ks=(1, 3, 10))
    assert rep.mrr == pytest.approx((1 + 0.5 + 0.25 + 0.1) / 4)
    assert rep.hits == {1: 0.25, 3: 0.5, 10: 1.0}


def test_filtered_candidates_remove_other_true_tails_only() -> None:
    known = {("h", "r", "x"), ("h", "r", "t")}
    c = q.candidate_tails("h", "r", "t", ["t", "x", "y"], policy="filtered", known=known)
    assert c == ["t", "y"]


def test_type_compatible_requires_declared_domain() -> None:
    with pytest.raises(ValueError, match="declared domain"):
        q.candidate_tails("h", "r", "t", ["t"], policy="type_compatible", known=set(), entity_type={}, domains={})


def test_brier_logloss_ece_hand_values() -> None:
    p, y = [0.9, 0.1, 0.8, 0.3], [1, 0, 1, 0]
    assert q.brier(p, y) == pytest.approx((0.01 + 0.01 + 0.04 + 0.09) / 4)
    assert q.log_loss([0.5, 0.5], [1, 0]) == pytest.approx(math.log(2))
    assert q.ece([0.25, 0.25, 0.75, 0.75], [0, 1, 1, 1], n_bins=2) == pytest.approx(0.5 * 0.25 + 0.5 * 0.25)


def test_calibration_metrics_refuse_unknown_labels_and_nonfinite() -> None:
    with pytest.raises(ValueError, match="unknown is not a label"):
        q.brier([0.5], [2])
    with pytest.raises(ValueError, match="finite"):
        q.brier([float("nan")], [1])


def test_numpy_platt_recovers_planted_parameters() -> None:
    rng = np.random.default_rng(0)
    d = rng.uniform(0, 4, 4000)
    p = 1 / (1 + np.exp(1.5 * d - 2.0))
    y = (rng.uniform(size=d.size) < p).astype(int)
    a, b, ok = q.fit_platt_numpy(d, y)
    assert ok
    assert a == pytest.approx(1.5, abs=0.15)
    assert b == pytest.approx(2.0, abs=0.25)


def test_bootstrap_is_seeded() -> None:
    v = list(range(50))
    assert q.bootstrap_ci(v, seed=3) == q.bootstrap_ci(v, seed=3)
    d = q.paired_bootstrap_delta([1.0] * 30, [0.0] * 30)
    assert d["delta"] == 1.0 and d["p_not_better"] == 0.0


def test_fixture_is_deterministic_and_hashed() -> None:
    assert sc.build().digest == sc.build().digest
    assert sc.build(seed=1).digest != sc.build().digest


def test_chronological_split_has_no_leakage_and_drops_repeats() -> None:
    fx = sc.build()
    split = q.chronological_split(fx.events, fx.train_cutoff, fx.valid_cutoff)
    q.assert_no_leakage(split, fx.events)
    assert split.dropped_repeats > 0  # repeated purchases are restatements, not discoveries
    assert split.dropped_unseen_entities > 0  # late customers are a reported cold-start slice
    assert not set(split.train) & set(split.test)


def test_leakage_detector_fires() -> None:
    ev = [q.TimedTriple("a", "r", "b", 5), q.TimedTriple("a", "r", "c", 50)]
    bad = q.TemporalSplit((("a", "r", "c"),), (), (), 10, 20, 0, 0, "x")
    with pytest.raises(AssertionError, match="leakage"):
        q.assert_no_leakage(bad, ev)


def test_baselines_read_train_only() -> None:
    b = q.GraphBaselines([("c1", "buys", "p1"), ("c2", "buys", "p1")])
    assert b.popularity("c3", "buys", "p1") == 2.0
    assert b.popularity("c3", "buys", "p_future") == 0.0
