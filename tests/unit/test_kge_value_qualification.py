"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge]
owner: engine-team
status: active
--- /L9_META ---
"""

from __future__ import annotations

import pytest

from engine.kge.value_qualification import (
    ValueCandidate,
    ValueExperimentManifest,
    ValueQualificationError,
    evaluate_value_matrix,
)

pytestmark = pytest.mark.unit


def manifest(experiment: str = "quantum_match") -> ValueExperimentManifest:
    return ValueExperimentManifest(
        experiment=experiment,
        tenant="tenant-a",
        dataset_id="authorized-fixture",
        train_cutoff="2025-01-01T00:00:00+00:00",
        test_cutoff="2025-02-01T00:00:00+00:00",
        label_provenance="owner-labeled-fixture-v1",
    )


def candidate(
    query: str, item: str, rank: int, score: float, success: bool | None, *, cost: float = 1.0
) -> ValueCandidate:
    return ValueCandidate(query, item, rank, score, success, cost)


def test_quantum_match_reports_incremental_success_and_utility() -> None:
    baseline = [
        candidate("q1", "a", 1, 0.9, False, cost=2.0),
        candidate("q1", "b", 2, 0.8, True, cost=2.0),
        candidate("q2", "c", 1, 0.7, False, cost=1.0),
        candidate("q2", "d", 2, 0.6, False, cost=1.0),
    ]
    compound = [
        candidate("q1", "b", 1, 0.95, True, cost=2.0),
        candidate("q1", "a", 2, 0.7, False, cost=2.0),
        candidate("q2", "d", 1, 0.9, False, cost=1.0),
        candidate("q2", "c", 2, 0.5, False, cost=1.0),
    ]
    result = evaluate_value_matrix(
        manifest(),
        {"historical_popularity": baseline, "compound_e3d": compound},
        baseline_model="historical_popularity",
        k=1,
    )
    assert result["status"] == "computed"
    assert result["authoritative_writes"] is False
    assert result["causal_claim"] is False
    assert result["models"]["compound_e3d"]["new_successful_relationships"] == 1
    assert result["models"]["compound_e3d"]["successes_per_investigation_cost"] == pytest.approx(1 / 3, abs=1e-6)


def test_engineering_relationships_keep_unknown_labels_unknown() -> None:
    rows = [candidate("q1", "a", 1, 0.9, None)]
    result = evaluate_value_matrix(
        manifest("engineering_relationships"), {"ceg": rows, "transe": rows}, baseline_model="ceg"
    )
    assert result["status"] == "Unknown"
    assert result["unknown_reason"]
    assert result["models"]["transe"] == {"status": "Unknown"}


def test_value_matrix_rejects_mismatched_universe_and_authoritative_writes() -> None:
    with pytest.raises(ValueQualificationError, match="must not write"):
        ValueExperimentManifest(
            experiment="quantum_match",
            tenant="t",
            dataset_id="d",
            train_cutoff="2025-01-01",
            test_cutoff="2025-02-01",
            label_provenance="owner",
            authoritative_writes=True,
        )
    with pytest.raises(ValueQualificationError, match="identical query/candidate"):
        evaluate_value_matrix(
            manifest(),
            {"ceg": [candidate("q", "a", 1, 1.0, True)], "transe": [candidate("q", "b", 1, 1.0, True)]},
            baseline_model="ceg",
        )


def test_value_matrix_rejects_invalid_experiment_and_cost() -> None:
    with pytest.raises(ValueQualificationError, match="quantum_match"):
        ValueExperimentManifest("other", "t", "d", "2025-01-01", "2025-02-01", "owner")
    with pytest.raises(ValueQualificationError, match="investigation_cost"):
        ValueCandidate("q", "a", 1, 1.0, True, 0.0)
