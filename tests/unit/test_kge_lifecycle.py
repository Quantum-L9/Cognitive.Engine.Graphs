from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.config.schema import KGESpec
from engine.kge.lifecycle import (
    KGERuntimeError,
    KGETriple,
    deterministic_model_id,
    extract_triples,
    graph_snapshot_fingerprint,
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
        ({"relation": "R"}, [{"head": "b", "tail": "z", "head_label": "A", "tail_label": "B", "relation": "R"}, {"head": "a", "tail": "y", "head_label": "A", "tail_label": "B", "relation": "R"}, {"head": "a", "tail": "y", "head_label": "A", "tail_label": "B", "relation": "R"}]),
    ]
    assert extract_triples(rows) == (
        KGETriple("a", "R", "y", "A", "B"),
        KGETriple("b", "R", "z", "A", "B"),
    )


def test_model_id_and_snapshot_are_deterministic() -> None:
    kge = KGESpec(model="CompoundE3D", embeddingdim=6, trainingrelations=["R"], seed=3)
    triples = (KGETriple("a", "R", "b", "A", "B"),)
    snapshot = graph_snapshot_fingerprint(triples)
    assert deterministic_model_id("tenant-a", "tenant-a", "sha256:spec", snapshot, kge) == deterministic_model_id("tenant-a", "tenant-a", "sha256:spec", snapshot, kge)


def test_cross_tenant_write_is_refused() -> None:
    class Driver:
        async def execute_write(self, **kwargs):
            raise AssertionError("must not write")

    receipt = SimpleNamespace(model_id="m", spec_digest="s", graph_snapshot_fingerprint="g")
    with pytest.raises(KGERuntimeError, match="tenant/domain mismatch"):
        import asyncio

        asyncio.run(write_scores(Driver(), "tenant-b", "tenant-a", _spec(), receipt, []))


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

    assert asyncio.run(write_scores(driver, "tenant-a", "tenant-a", spec, receipt, [{"candidate": "a", "candidate_label": "A", "relation": "R", "score": 0.5}])) == 1
    assert "kge_score_R" in driver.kwargs["cypher"]
    assert "n._tenant = $tenant" in driver.kwargs["cypher"]
    assert driver.kwargs["parameters"]["tenant"] == "tenant-a"
