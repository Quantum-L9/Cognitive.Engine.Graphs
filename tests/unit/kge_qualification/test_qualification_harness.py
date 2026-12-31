"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, qualification]
owner: engine-team
status: active
--- /L9_META ---

The KGE qualification harness measures what it says: ranks, calibration
metrics, splits, leakage, baselines and dataset loading (tools/kge_qualification).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from tests.fixtures.kge_qualification import synthetic_commerce
from tools.kge_qualification import dataset, metrics, splits
from tools.kge_qualification.baselines import GraphBaselines, evaluate_scorer

pytestmark = pytest.mark.unit


class TestRanking:
    def test_realistic_rank_averages_ties_and_sinks_non_finite(self) -> None:
        assert metrics.realistic_rank({"a": 3, "b": 2, "t": 2, "c": 1}, "t") == 2.5
        assert metrics.realistic_rank({"a": 1, "t": 1, "b": 1}, "t") == 2.0  # constant scorer is mid-rank
        assert metrics.realistic_rank({"a": 1.0, "t": float("nan")}, "t") == 2.0
        assert metrics.realistic_rank({"a": float("nan"), "t": 0.0}, "t") == 1.0

    def test_mrr_and_hits_hand_computed(self) -> None:
        rep = metrics.ranking_report([1, 2, 4, 10], ks=(1, 3, 10))
        assert rep.mrr == pytest.approx((1 + 0.5 + 0.25 + 0.1) / 4)
        assert rep.hits == {1: 0.25, 3: 0.5, 10: 1.0}
        assert "ranks" not in rep.summary()

    def test_empty_report_is_nan_not_zero(self) -> None:
        assert math.isnan(metrics.ranking_report([]).mrr)


class TestCandidates:
    def test_filtered_removes_other_true_tails_only(self) -> None:
        known = {("h", "r", "x"), ("h", "r", "t")}
        assert splits.candidate_tails("h", "r", "t", ["t", "x", "y"], policy="filtered", known=known) == ["t", "y"]

    def test_type_compatible_restricts_to_declared_tail_type(self) -> None:
        got = splits.candidate_tails(
            "h",
            "r",
            "t",
            ["t", "p", "s"],
            policy="type_compatible",
            known=set(),
            entity_type={"t": "P", "p": "P", "s": "S"},
            domains={"r": splits.RelationDomain("C", "P")},
        )
        assert got == ["p", "t"]

    def test_type_compatible_requires_a_declared_domain(self) -> None:
        with pytest.raises(ValueError, match="declared domain"):
            splits.candidate_tails(
                "h", "r", "t", ["t"], policy="type_compatible", known=set(), entity_type={}, domains={}
            )

    def test_unknown_policy_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown policy"):
            splits.candidate_tails("h", "r", "t", ["t"], policy="raw")


class TestCalibrationMetrics:
    def test_hand_values(self) -> None:
        p, y = [0.9, 0.1, 0.8, 0.3], [1, 0, 1, 0]
        assert metrics.brier(p, y) == pytest.approx((0.01 + 0.01 + 0.04 + 0.09) / 4)
        assert metrics.log_loss([0.5, 0.5], [1, 0]) == pytest.approx(math.log(2))
        assert metrics.ece([0.25, 0.25, 0.75, 0.75], [0, 1, 1, 1], n_bins=2) == pytest.approx(0.25)

    def test_refuse_unknown_labels_and_non_finite(self) -> None:
        with pytest.raises(ValueError, match="unknown is not a label"):
            metrics.brier([0.5], [2])
        with pytest.raises(ValueError, match="finite"):
            metrics.brier([float("nan")], [1])

    def test_reference_platt_recovers_planted_parameters(self) -> None:
        rng = np.random.default_rng(0)
        d = rng.uniform(0, 4, 4000)
        y = (rng.uniform(size=d.size) < 1 / (1 + np.exp(1.5 * d - 2.0))).astype(int)
        a, b, ok = metrics.fit_platt_reference(d, y)
        assert ok
        assert a == pytest.approx(1.5, abs=0.15)
        assert b == pytest.approx(2.0, abs=0.25)

    def test_reference_platt_refuses_invalid_input(self) -> None:
        with pytest.raises(ValueError, match="finite"):
            metrics.fit_platt_reference([0.1, float("inf")], [1, 0])
        with pytest.raises(ValueError, match="both classes"):
            metrics.fit_platt_reference([0.1, 0.2], [1, 1])

    def test_auc_hand_values(self) -> None:
        assert metrics.auc({"a": 2, "b": 1}, {"a": 1, "b": 0}) == 1.0
        assert metrics.auc({"a": 1, "b": 1}, {"a": 1, "b": 0}) == 0.5
        assert metrics.auc({"a": float("nan"), "b": 0}, {"a": 1, "b": 0}) == 0.0
        assert math.isnan(metrics.auc({"a": 1}, {"a": 1}))


class TestUncertainty:
    def test_bootstrap_is_seeded(self) -> None:
        v = list(range(50))
        first = metrics.bootstrap_ci(v, seed=3)
        second = metrics.bootstrap_ci(v, seed=3)
        assert first == second

    def test_paired_bootstrap(self) -> None:
        d = metrics.paired_bootstrap_delta([1.0] * 30, [0.0] * 30)
        assert d["delta"] == 1.0
        assert d["p_not_better"] == 0.0
        with pytest.raises(ValueError, match="equal length"):
            metrics.paired_bootstrap_delta([1.0], [1.0, 2.0])


class TestSplits:
    def test_fixture_is_deterministic(self) -> None:
        first = synthetic_commerce.build().digest
        second = synthetic_commerce.build().digest
        assert first == second
        assert synthetic_commerce.build(seed=1).digest != first

    def test_chronological_split_has_no_leakage_and_reports_dropped(self) -> None:
        ds = synthetic_commerce.build()
        split = splits.chronological_split(ds.events, ds.train_cutoff, ds.valid_cutoff)
        splits.assert_no_leakage(split, ds.events)
        assert split.dropped_repeats > 0  # repeat purchases restate, they do not discover
        assert split.dropped_unseen_entities > 0  # late customers are a reported cold-start slice
        assert not set(split.train) & set(split.test)

    def test_leakage_detector_fires(self) -> None:
        ev = [splits.TimedTriple("a", "r", "b", 5), splits.TimedTriple("a", "r", "c", 50)]
        bad = splits.TemporalSplit((("a", "r", "c"),), (), (), 10, 20, 0, 0, "x")
        with pytest.raises(splits.LeakageError, match="leakage"):
            splits.assert_no_leakage(bad, ev)

    def test_cutoffs_must_be_ordered(self) -> None:
        with pytest.raises(ValueError, match="precede"):
            splits.chronological_split([], 10, 10)


class TestBaselines:
    def test_read_train_only(self) -> None:
        b = GraphBaselines([("c1", "buys", "p1"), ("c2", "buys", "p1")])
        assert b.popularity("c3", "buys", "p1") == 2.0
        assert b.popularity("c3", "buys", "p_future") == 0.0
        assert b.relation_popularity("c3", "other", "p1") == 0.0

    def test_adamic_adar_rewards_shared_neighbours(self) -> None:
        b = GraphBaselines([("c1", "buys", "p1"), ("c2", "buys", "p1"), ("c2", "buys", "p2")])
        assert b.adamic_adar("c1", "buys", "p2") > b.adamic_adar("c1", "buys", "p3")

    def test_evaluate_scorer_ranks_a_perfect_scorer_first(self) -> None:
        rep = evaluate_scorer(
            lambda h, r, t: 1.0 if t == "p1" else 0.0,
            [("c", "buys", "p1")],
            ["p1", "p2", "p3"],
            policy="filtered",
            known=set(),
        )
        assert rep.mrr == 1.0

    def test_unknown_baseline_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown baseline"):
            GraphBaselines([]).scorer("oracle")


class TestDataset:
    def test_round_trip_preserves_digest(self, tmp_path) -> None:
        path = tmp_path / "ds.json"
        ds = synthetic_commerce.write(path)
        assert dataset.load(path).digest == ds.digest

    def test_refuses_unknown_schema(self) -> None:
        with pytest.raises(ValueError, match="schema"):
            dataset.from_json({"schema": "other"})

    def test_refuses_event_without_integer_time(self) -> None:
        doc = synthetic_commerce.build().to_json()
        doc["events"][0]["t"] = "2026-01-01"
        with pytest.raises(ValueError, match="integer event time"):
            dataset.from_json(doc)

    def test_refuses_target_relation_without_domain(self) -> None:
        doc = synthetic_commerce.build().to_json()
        doc["target_relation"] = "sells"
        with pytest.raises(ValueError, match="no declared domain"):
            dataset.from_json(doc)
