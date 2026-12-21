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

from engine.kge.qualification_benchmark import (
    TemporalBenchmarkManifest,
    TemporalTriple,
    TransEBaseline,
    TransEConfig,
    materialize_temporal_splits,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def manifest() -> TemporalBenchmarkManifest:
    return TemporalBenchmarkManifest(
        tenant="tenant-a",
        dataset_id="synthetic-lane3",
        snapshot_id="snap-1",
        train_cutoff="2025-01-03T00:00:00+00:00",
        validation_cutoff="2025-01-05T00:00:00+00:00",
        test_cutoff="2025-01-07T00:00:00+00:00",
        candidate_entity_ids=("a", "b", "c", "d"),
    )


def events() -> list[TemporalTriple]:
    return [
        TemporalTriple("e1", "tenant-a", "2025-01-01T00:00:00+00:00", "a", "R", "b"),
        TemporalTriple("e2", "tenant-a", "2025-01-02T00:00:00+00:00", "a", "R", "c"),
        TemporalTriple("e3", "tenant-a", "2025-01-03T00:00:00+00:00", "b", "R", "c"),
        TemporalTriple("e4", "tenant-a", "2025-01-04T00:00:00+00:00", "a", "R", "d"),
        TemporalTriple("e5", "tenant-a", "2025-01-05T00:00:00+00:00", "c", "R", "d"),
        TemporalTriple("e6", "tenant-a", "2025-01-06T00:00:00+00:00", "d", "R", "b"),
    ]


def test_temporal_materializer_has_disjoint_chronological_splits_and_manifest_candidates(
    manifest: TemporalBenchmarkManifest,
) -> None:
    splits = materialize_temporal_splits(events(), manifest)
    assert [item.event_id for item in splits.train] == ["e1", "e2"]
    assert [item.event_id for item in splits.validation] == ["e3", "e4"]
    assert [item.event_id for item in splits.test] == ["e5", "e6"]
    assert splits.validation_examples[0].candidates == ("a", "b", "c", "d")
    assert splits.validation_examples[0].known_positive_tails == ("c",)
    assert splits.test_examples[0].known_positive_tails == ("d",)


def test_temporal_materializer_rejects_tenant_and_candidate_leakage(manifest: TemporalBenchmarkManifest) -> None:
    bad_tenant = [*events(), TemporalTriple("bad", "other", "2025-01-01T00:00:00+00:00", "a", "R", "b")]
    with pytest.raises(ValueError, match="authorized tenant"):
        materialize_temporal_splits(bad_tenant, manifest)
    bad_entity = [*events(), TemporalTriple("bad", "tenant-a", "2025-01-01T00:00:00+00:00", "a", "R", "future")]
    with pytest.raises(ValueError, match="candidate universe"):
        materialize_temporal_splits(bad_entity, manifest)


def test_transe_replay_is_deterministic_and_filtered_evaluation_is_available(
    manifest: TemporalBenchmarkManifest,
) -> None:
    splits = materialize_temporal_splits(events(), manifest)
    config = TransEConfig(embedding_dim=8, epochs=4, learning_rate=0.02)
    first = TransEBaseline(config, seed=7).fit(splits.train, entity_ids=manifest.candidate_entity_ids)
    second = TransEBaseline(config, seed=7).fit(splits.train, entity_ids=manifest.candidate_entity_ids)
    assert first.replay_digest() == second.replay_digest()
    metrics = first.evaluate(splits.validation_examples)
    assert metrics.objective_name == "transe_filtered_link_prediction"
    assert metrics.query_count == 2
    assert all(
        value >= 0.0 for value in (metrics.filtered_mrr, metrics.hits_at_1, metrics.hits_at_3, metrics.hits_at_10)
    )


def test_manifest_requires_authorization_and_strict_cutoff_order() -> None:
    with pytest.raises(ValueError, match="authorized manifest"):
        TemporalBenchmarkManifest(
            tenant="tenant-a",
            dataset_id="d",
            snapshot_id="s",
            train_cutoff="2025-01-01T00:00:00+00:00",
            validation_cutoff="2025-01-02T00:00:00+00:00",
            test_cutoff="2025-01-03T00:00:00+00:00",
            candidate_entity_ids=("a",),
            authorization_status="unknown",
        )
    with pytest.raises(ValueError, match="train_cutoff"):
        TemporalBenchmarkManifest(
            tenant="tenant-a",
            dataset_id="d",
            snapshot_id="s",
            train_cutoff="2025-01-02T00:00:00+00:00",
            validation_cutoff="2025-01-01T00:00:00+00:00",
            test_cutoff="2025-01-03T00:00:00+00:00",
            candidate_entity_ids=("a",),
        )
