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

from types import SimpleNamespace

import pytest

from engine.config.schema import KGESpec
from engine.config.settings import settings
from engine.kge.lifecycle import (
    KGERuntimeError,
    KGETriple,
    cleanup_lifecycle_writes,
    deterministic_model_id,
    extract_graph_triples,
    extract_triples,
    graph_snapshot_fingerprint,
    restore_model,
    serialize_model,
    verify_score_writeback,
    write_scores,
)

pytestmark = pytest.mark.unit


def _spec() -> SimpleNamespace:
    return SimpleNamespace(
        domain=SimpleNamespace(id="tenant-a"),
        sync=None,
        ontology=SimpleNamespace(nodes=[], edges=[]),
    )


def test_extraction_is_sorted_deduplicated_and_typed() -> None:
    rows = [
        (
            {"relation": "R"},
            [
                {"head": "b", "tail": "z", "head_label": "A", "tail_label": "B", "relation": "R"},
                {"head": "a", "tail": "y", "head_label": "A", "tail_label": "B", "relation": "R"},
                {"head": "a", "tail": "y", "head_label": "A", "tail_label": "B", "relation": "R"},
            ],
        ),
    ]
    assert extract_triples(rows) == (
        KGETriple("a", "R", "y", "A", "B"),
        KGETriple("b", "R", "z", "A", "B"),
    )


@pytest.mark.parametrize(
    ("withdrawal", "excluded", "filtered"),
    [(False, False, False), (True, False, False), (False, True, False), (True, True, True)],
)
async def test_training_read_skips_withdrawn_edges_only_with_both_flags(
    monkeypatch: pytest.MonkeyPatch, withdrawal: bool, excluded: bool, filtered: bool
) -> None:
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", withdrawal)
    monkeypatch.setattr(settings, "withdrawn_edges_excluded_enabled", excluded)
    seen: list[str] = []

    class Driver:
        async def execute_read(self, cypher, **kwargs):
            seen.append(cypher)
            return []

    spec = _spec()
    spec.kge = KGESpec(model="CompoundE3D", embeddingdim=6, trainingrelations=["R"], seed=3)
    spec.ontology.nodes = []
    spec.ontology.edges = [SimpleNamespace(type="R", from_="A", to="B")]
    monkeypatch.setattr("engine.kge.lifecycle.node_id_property", lambda _spec, _label: "id")

    assert await extract_graph_triples(Driver(), "tenant-a", "tenant-a", spec) == ()

    live = "AND coalesce(r._withdrawn, false) = false " if filtered else ""
    assert seen == [
        "MATCH (h:A)-[r:R]->(t:B) "
        "WHERE h._tenant = $tenant AND t._tenant = $tenant AND r._tenant = $tenant "
        + live
        + "RETURN h.id AS head, t.id AS tail, "
        "$head_label AS head_label, $tail_label AS tail_label, $relation AS relation"
    ]


def test_model_id_and_snapshot_are_deterministic() -> None:
    kge = KGESpec(model="CompoundE3D", embeddingdim=6, trainingrelations=["R"], seed=3)
    triples = (KGETriple("a", "R", "b", "A", "B"),)
    snapshot = graph_snapshot_fingerprint(triples)
    first = deterministic_model_id("tenant-a", "tenant-a", "sha256:spec", snapshot, kge)
    second = deterministic_model_id("tenant-a", "tenant-a", "sha256:spec", snapshot, kge)
    assert first == second


def test_cross_tenant_write_is_refused() -> None:
    class Driver:
        async def execute_write(self, **kwargs):
            raise AssertionError("must not write")

    import asyncio

    receipt = SimpleNamespace(model_id="m", spec_digest="s", graph_snapshot_fingerprint="g")
    with pytest.raises(KGERuntimeError, match="tenant/domain mismatch"):
        asyncio.run(write_scores(Driver(), "tenant-b", "tenant-a", _spec(), receipt=receipt, scores=[]))


def test_writeback_uses_relation_property_and_tenant_predicate() -> None:
    class Driver:
        def __init__(self):
            self.kwargs = None

        async def execute_write(self, **kwargs):
            self.kwargs = kwargs
            return {"written": 1}

    spec = _spec()
    spec.ontology.nodes = [SimpleNamespace(label="A", properties=[SimpleNamespace(name="id", required=True)])]
    driver = Driver()
    receipt = SimpleNamespace(model_id="m", spec_digest="s", graph_snapshot_fingerprint="g")
    import asyncio

    assert (
        asyncio.run(
            write_scores(
                driver,
                "tenant-a",
                "tenant-a",
                spec,
                receipt=receipt,
                scores=[{"candidate": "a", "candidate_label": "A", "relation": "R", "score": 0.5}],
            )
        )
        == 1
    )
    assert "kge_score_R" in driver.kwargs["cypher"]
    assert "n._tenant = $tenant" in driver.kwargs["cypher"]
    assert driver.kwargs["parameters"]["tenant"] == "tenant-a"


def test_model_artifact_round_trips_without_training(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings
    from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig

    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)
    monkeypatch.setattr(settings, "kge_enabled", True)
    model = CompoundE3D(CompoundE3DConfig(embedding_dim=6, seed=4))
    model._entity_embeddings = {"a": __import__("numpy").arange(6, dtype=float)}
    model._relation_embeddings = {"R": __import__("numpy").zeros(6)}
    model._trained = True
    restored = restore_model(serialize_model(model))
    assert restored._trained is True
    assert restored.dim == model.dim
    assert restored._entity_embeddings["a"].tolist() == model._entity_embeddings["a"].tolist()


def test_exact_writeback_verification_checks_relation_property_and_provenance() -> None:
    class Driver:
        async def execute_read(self, cypher, parameters, database):
            self.cypher = cypher
            self.parameters = parameters
            self.database = database
            return [{"verified": len(parameters["scores"])}]

    spec = _spec()
    spec.ontology.nodes = [SimpleNamespace(label="A", properties=[SimpleNamespace(name="id", required=True)])]
    receipt = SimpleNamespace(tenant="tenant-a", model_id="m", spec_digest="s", graph_snapshot_fingerprint="g")
    driver = Driver()
    import asyncio

    assert asyncio.run(
        verify_score_writeback(
            driver,
            "tenant-a",
            "tenant-a",
            spec,
            receipt=receipt,
            scores=[{"candidate": "a", "candidate_label": "A", "relation": "R", "score": 0.5}],
        )
    )
    assert "kge_score_R" in driver.cypher
    assert "kge_spec_digest = $spec_digest" in driver.cypher
    assert driver.database == "tenant-a"


def test_cleanup_is_tenant_bound_and_removes_model_owned_state() -> None:
    class Driver:
        def __init__(self):
            self.calls = []

        async def execute_write(self, **kwargs):
            self.calls.append(kwargs)
            return {"status": "ok"}

    spec = _spec()
    spec.ontology.nodes = [SimpleNamespace(label="A", properties=[SimpleNamespace(name="id", required=True)])]
    receipt = SimpleNamespace(tenant="tenant-a", model_id="m", spec_digest="s", graph_snapshot_fingerprint="g")
    driver = Driver()
    import asyncio

    asyncio.run(
        cleanup_lifecycle_writes(
            driver,
            "tenant-a",
            "tenant-a",
            spec,
            receipt=receipt,
            scores=[{"candidate": "a", "candidate_label": "A", "relation": "R", "score": 0.5}],
        )
    )
    assert len(driver.calls) == 2
    assert all(call["parameters"]["tenant"] == "tenant-a" for call in driver.calls)
    assert "REMOVE n.kge_score_R" in driver.calls[0]["cypher"]
    assert "DETACH DELETE m" in driver.calls[1]["cypher"]
