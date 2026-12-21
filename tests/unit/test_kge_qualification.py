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

import numpy as np
import pytest

from engine.config.settings import settings
from engine.kge.beam_search import BeamSearchConfig, BeamSearchEngine, PruneStrategy
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.qualification import (
    LinkPredictionExample,
    build_icp_profile,
    build_qualification_manifest,
    build_qualification_receipt,
    evaluate_filtered_link_prediction,
)


@pytest.mark.unit
def test_filtered_link_prediction_is_deterministic_and_removes_other_positives() -> None:
    examples = [
        LinkPredictionExample(
            head="h",
            relation="R",
            positive_tail="b",
            candidates=("a", "b", "c"),
            known_positive_tails=("a", "b"),
            snapshot="2025-01",
        )
    ]
    scores = {"a": 0.99, "b": 0.8, "c": 0.7}
    metrics = evaluate_filtered_link_prediction(examples, lambda _h, _r, tail: scores[tail])
    assert metrics.filtered_mrr == 1.0
    assert metrics.hits_at_1 == 1.0
    assert metrics.snapshot == "2025-01"


@pytest.mark.unit
def test_filtered_link_prediction_rejects_mixed_snapshots() -> None:
    first = LinkPredictionExample("h1", "R", "t1", ("t1", "x"), snapshot="s1")
    second = LinkPredictionExample("h2", "R", "t2", ("t2", "x"), snapshot="s2")
    with pytest.raises(ValueError, match="validation snapshot"):
        evaluate_filtered_link_prediction([first, second], lambda _h, _r, _t: 0.5)


@pytest.mark.unit
def test_beam_validation_objective_is_explicit_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)
    monkeypatch.setattr(settings, "kge_enabled", True)
    model = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    model._entity_embeddings["a"] = np.zeros(6)
    config = BeamSearchConfig(
        max_depth=1,
        prune_strategy=PruneStrategy.SCORE_THRESHOLD,
        score_threshold=0.0,
        validation_objective=lambda _tx, _model: 0.75,
        objective_name="filtered_mrr_fixture",
    )
    result = BeamSearchEngine(model, config).search()
    assert result["objective"] == {"name": "filtered_mrr_fixture", "qualified": True}
    assert all(candidate["score"] == pytest.approx(0.75) for candidate in result["variants"])


@pytest.mark.unit
def test_icp_profile_reports_segments_weights_outliers_and_uncertainty() -> None:
    embeddings = {
        "a": np.array([0.0, 0.0]),
        "b": np.array([1.0, 0.0]),
        "outlier": np.array([100.0, 0.0]),
    }
    profile = build_icp_profile(
        embeddings,
        ["a", "b", "outlier"],
        segments={"a": "x", "b": "x", "outlier": "x"},
        segment="x",
        outlier_policy="trimmed_norm",
        trim_fraction=1 / 3,
    )
    assert profile["entity_ids"] == ["a", "b"]
    assert profile["sample_count"] == 2
    assert profile["uncertainty"]["status"] == "computed"
    assert "outlier" not in profile["leave_one_out_shift"]


@pytest.mark.unit
def test_icp_profile_refuses_invalid_weights() -> None:
    with pytest.raises(ValueError, match="strictly positive"):
        build_icp_profile({"a": np.ones(2)}, ["a"], weights={"a": 0.0})


@pytest.mark.unit
def test_qualification_manifest_requires_temporal_separation() -> None:
    with pytest.raises(ValueError, match="snapshots must be distinct"):
        build_qualification_manifest(
            tenant="tenant-a",
            model_id="m",
            spec_digest="s",
            graph_snapshot_fingerprint="g",
            seed=1,
            train_snapshot="same",
            validation_snapshot="same",
            dataset_ids=["d"],
        )


@pytest.mark.unit
def test_qualification_receipt_is_incomplete_when_evidence_is_unknown() -> None:
    manifest = build_qualification_manifest(
        tenant="tenant-a",
        model_id="m",
        spec_digest="s",
        graph_snapshot_fingerprint="g",
        seed=1,
        train_snapshot="2025-01",
        validation_snapshot="2025-02",
        dataset_ids=["d"],
    )
    receipt = build_qualification_receipt(manifest)
    assert receipt["verdict"] == "incomplete"
    assert receipt["production_activation"] == "disabled"
    assert "metrics" in receipt["unknowns"]
    assert receipt["economic_outcome"] == "Unknown"
