"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, subgraph, gr-1, gr-2, feature-gates]
owner: engine-team
status: active
--- /L9_META ---

GR-1 ``subgraph`` on real Neo4j (FEATURE_GATES "Subgraph read"). Most cases run on a neutral
graph in the synthetic ``orbital-logistics`` tenant: exact hop bound, direction, cycles, truncation
and its determinism, tenant and database isolation, withdrawn edges (#666 ``_withdrawn``), evidence
refs, mixed edge types and declared-property projection. GR-2 is the same action with an Objective
subject, shown on the S2R snapshot (read only), where the p95 latency is also measured and recorded.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.integration.test_l9_org_s2r_reach import S2R, _evaluate, _jsonl, _materialize, engine, lower

pytestmark = pytest.mark.integration
__all__ = ["engine"]  # the S2R fixture, imported for the GR-2 case

ORBITAL = "orbital-logistics"
OUT = {"subject_label": "OrbitalDepot", "subject_id": "D1", "edge_types": ["RESUPPLIED_BY"], "direction": "out"}

# D1 -> D2 -> D3 -> D1 (cycle), D3 -> D4 -> D5; D2 -> D6 withdrawn. D1 -> X1 lands on another tenant's
# node; D1 -> X2 is an edge stamped for another tenant. D1 also STOCKS G1 and SERVES_ORBIT LEO.
_GRAPH = """
CREATE (d1:OrbitalDepot {depot_id: 'D1', reliability: 0.9, _tenant: $t}),
       (d2:OrbitalDepot {depot_id: 'D2', _tenant: $t}), (d3:OrbitalDepot {depot_id: 'D3', _tenant: $t}),
       (d4:OrbitalDepot {depot_id: 'D4', _tenant: $t}), (d5:OrbitalDepot {depot_id: 'D5', _tenant: $t}),
       (d6:OrbitalDepot {depot_id: 'D6', _tenant: $t}),
       (x1:OrbitalDepot {depot_id: 'X1', _tenant: 'other-tenant'}), (x2:OrbitalDepot {depot_id: 'X2', _tenant: $t}),
       (g1:PropellantGrade {grade_code: 'G1', purity: 0.99, _tenant: $t, _internal: 1}),
       (leo:OrbitClass {class_code: 'LEO', _tenant: $t}),
       (d1)-[:RESUPPLIED_BY {_tenant: $t, evidence_ref: 'ev-12'}]->(d2),
       (d2)-[:RESUPPLIED_BY {_tenant: $t}]->(d3), (d3)-[:RESUPPLIED_BY {_tenant: $t}]->(d1),
       (d3)-[:RESUPPLIED_BY {_tenant: $t}]->(d4), (d4)-[:RESUPPLIED_BY {_tenant: $t}]->(d5),
       (d2)-[:RESUPPLIED_BY {_tenant: $t, evidence_ref: 'ev-26', _withdrawn: true}]->(d6),
       (d1)-[:RESUPPLIED_BY {_tenant: $t}]->(x1), (d1)-[:RESUPPLIED_BY {_tenant: 'other-tenant'}]->(x2),
       (d1)-[:STOCKS {_tenant: $t}]->(g1), (d1)-[:SERVES_ORBIT]->(leo)
"""


@pytest.fixture
async def orbital(
    engine_deps: Any, graph_driver: Any, domain_database: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    for database in (ORBITAL, "neo4j"):
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)
    await graph_driver.execute_write(cypher=_GRAPH, parameters={"t": ORBITAL}, database=ORBITAL)
    # The same subject in another database, with a neighbour that must never be read.
    await graph_driver.execute_write(
        cypher="CREATE (:OrbitalDepot {depot_id: 'D1', _tenant: $t})-[:RESUPPLIED_BY {_tenant: $t}]->"
        "(:OrbitalDepot {depot_id: 'D9', _tenant: $t})",
        parameters={"t": ORBITAL},
        database="neo4j",
    )
    yield graph_driver
    for database in (ORBITAL, "neo4j"):
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)


async def _read(**request: Any) -> dict[str, Any]:
    from engine.handlers import handle_subgraph

    return await handle_subgraph(ORBITAL, {**OUT, **request})


def _ids(result: dict[str, Any]) -> list[tuple[str, int]]:
    return [(node["id"], node["hop"]) for node in result["nodes"]]


async def test_the_hop_bound_is_exact_and_a_cycle_adds_no_duplicate(orbital: Any) -> None:
    two = await _read(max_hops=2)
    assert _ids(two) == [("D2", 1), ("D3", 2)]
    assert two["hops_reached"] == 2
    three = await _read(max_hops=3)
    assert _ids(three) == [("D2", 1), ("D3", 2), ("D4", 3)]  # D1 is the subject, reached again but not repeated
    assert [(e["from"]["id"], e["to"]["id"], e["hop"]) for e in three["edges"]] == [
        ("D1", "D2", 1),
        ("D2", "D3", 2),
        ("D3", "D1", 3),
        ("D3", "D4", 3),
    ]
    assert three["truncated"] == {"nodes": False, "edges": False, "frontier": False}


async def test_direction_in_and_both(orbital: Any) -> None:
    assert _ids(await _read(direction="in", max_hops=1)) == [("D3", 1)]
    both = await _read(direction="both", max_hops=1)
    assert _ids(both) == [("D2", 1), ("D3", 1)]
    assert {(e["from"]["id"], e["to"]["id"]) for e in both["edges"]} == {("D1", "D2"), ("D3", "D1")}


async def test_truncation_is_reported_and_deterministic(orbital: Any) -> None:
    first = await _read(max_hops=3, limit=1)
    assert _ids(first) == [("D2", 1)]
    assert first["truncated"]["nodes"] is True
    assert await _read(max_hops=3, limit=1) == first


async def test_another_tenant_and_another_database_are_never_read(orbital: Any) -> None:
    result = await _read(direction="both", max_hops=3)
    ids = {node["id"] for node in result["nodes"]}
    assert ids == {"D2", "D3", "D4", "D5"}
    assert not ids & {"X1", "X2", "D9"}


async def test_a_withdrawn_edge_is_skipped_and_counted_until_reasserted(orbital: Any) -> None:
    withdrawn = await _read(subject_id="D2", max_hops=1)
    assert _ids(withdrawn) == [("D3", 1)]
    assert withdrawn["withdrawn_skipped"] == 1
    await orbital.execute_write(
        cypher="MATCH ()-[r:RESUPPLIED_BY {evidence_ref: 'ev-26'}]->() SET r._withdrawn = false",
        parameters={},
        database=ORBITAL,
    )
    reasserted = await _read(subject_id="D2", max_hops=1)
    assert _ids(reasserted) == [("D3", 1), ("D6", 1)]
    assert reasserted["withdrawn_skipped"] == 0
    assert next(e for e in reasserted["edges"] if e["to"]["id"] == "D6")["evidence_ref"] == "ev-26"


async def test_evidence_refs_mixed_edge_types_and_declared_properties(orbital: Any) -> None:
    result = await _read(edge_types=["STOCKS", "SERVES_ORBIT"], max_hops=1)
    assert result["nodes"] == [
        {"label": "OrbitClass", "id": "LEO", "hop": 1, "properties": {"class_code": "LEO"}},
        {"label": "PropellantGrade", "id": "G1", "hop": 1, "properties": {"grade_code": "G1", "purity": 0.99}},
    ]
    assert {e["type"]: e["evidence_ref"] for e in result["edges"]} == {"SERVES_ORBIT": None, "STOCKS": None}
    assert (await _read(max_hops=1))["edges"][0]["evidence_ref"] == "ev-12"


async def test_an_unknown_subject_reads_nothing(orbital: Any) -> None:
    result = await _read(subject_id="NOPE", max_hops=3)
    assert result["subject"] == {"label": "OrbitalDepot", "id": "NOPE", "found": False}
    assert result["nodes"] == []
    assert result["edges"] == []
    assert result["hops_reached"] == 0


async def test_gr2_objective_view_matches_the_s2r_candidates_and_records_latency(
    engine: Any, monkeypatch: pytest.MonkeyPatch, record_property: Any
) -> None:
    """GR-2 is GR-1 with an Objective subject: the interventions that ADVANCE OBJ-1."""
    from engine.config.settings import settings
    from engine.handlers import handle_subgraph

    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    await _materialize(lower.TENANT, _jsonl(S2R / "batches.jsonl"))
    candidates = set().union(*(set(rows) for rows in (await _evaluate(lower.TENANT)).values()))
    view = await handle_subgraph(
        lower.TENANT,
        {"subject_label": "Objective", "subject_id": "OBJ-1", "edge_types": ["ADVANCES"], "direction": "in",
         "max_hops": 1},
    )  # fmt: skip
    assert view["subject"]["found"] is True
    assert {node["id"] for node in view["nodes"] if node["label"] == "Intervention"} == candidates
    assert all(edge["evidence_ref"] for edge in view["edges"])  # S2R lowers ADVANCES as evidence

    from engine.state import get_state

    # Latency, recorded not asserted: every declared edge type, both directions, the design's bounds.

    engine_spec = get_state().domain_loader.load_domain(lower.TENANT)
    request = {
        "subject_label": "Objective",
        "subject_id": "OBJ-1",
        "edge_types": sorted({edge.type for edge in engine_spec.ontology.edges})[:16],
        "direction": "both",
        "max_hops": 3,
        "limit": 200,
    }
    timings = []
    for _ in range(20):
        start = time.perf_counter()
        await handle_subgraph(lower.TENANT, request)
        timings.append((time.perf_counter() - start) * 1000)
    p95 = sorted(timings)[18]
    record_property("subgraph_p95_ms", round(p95, 1))
    logging.getLogger(__name__).warning(
        "GR-1 subgraph p95 on the S2R snapshot (max_hops 3, limit 200, n=20): %.1f ms", p95
    )
