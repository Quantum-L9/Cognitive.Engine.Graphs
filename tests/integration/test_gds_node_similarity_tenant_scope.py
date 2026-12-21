"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, gds, node-similarity, tenant-scope, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D: tenant-scoped nodeSimilarity on a real graph (Neo4j + GDS).

Two tenants share one database and the reference nodes their sites point at,
as child sync leaves them: a reference node carries the ``_tenant`` of its last
writer, or none.

* Database-wide (the flag off, today): two sites of different tenants that use
  the same resources are written as similar to each other.
* With ``gds_node_similarity_tenant_scoped_enabled``: no relationship joins two
  tenants, the earlier cross-tenant relationships are deleted, every relationship
  carries its tenant, a site without a tenant is counted and never compared, and
  another producer's relationship of the same type is left alone.
* The evidence switches Louvain honours apply: an expired relationship and
  negative evidence make no two sites similar.

Requires the GDS plugin; skipped when the container or plugin is unavailable
(fails under CEG_REQUIRE_INTEGRATION=1).
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.schema import (
    DomainSpec,
    GDSJobScheduleSpec,
    GDSJobSpec,
    GDSNodeSimilaritySpec,
    GDSProjectionSpec,
)
from engine.config.settings import settings
from engine.gds.node_similarity import OWNER_PROPERTY, staging_edge_for
from engine.gds.scheduler import GDSScheduler

pytestmark = pytest.mark.integration

DB = "orbital-logistics"  # synthetic tenant db (ADR-112 Stage 4, A16): domain_database creates it, clean_db wipes it
JOB = "site_similarity"
FLAG = "gds_node_similarity_tenant_scoped_enabled"

# Sites carry their tenant. r1 and r2 were last written by t-b; r3 was never stamped.
SITES = [("a1", "t-a"), ("a2", "t-a"), ("a3", "t-a"), ("b1", "t-b"), ("b2", "t-b")]
RESOURCES = [("r1", "t-b"), ("r2", "t-b"), ("r3", None)]
USES = [
    {"site": "a1", "resource": "r1", "props": {}},
    {"site": "a1", "resource": "r2", "props": {}},
    {"site": "a2", "resource": "r1", "props": {}},
    {"site": "a2", "resource": "r2", "props": {}},
    {"site": "a3", "resource": "r3", "props": {}},
    # Evidence that must not make a3 similar to a1 and a2 once the switches are on.
    {"site": "a3", "resource": "r1", "props": {"polarity": "negative", "assertion_status": "observed"}},
    {"site": "a3", "resource": "r2", "props": {"expires_at": "2020-01-01T00:00:00+00:00"}},
    {"site": "b1", "resource": "r1", "props": {}},
    {"site": "b1", "resource": "r2", "props": {}},
    {"site": "b2", "resource": "r1", "props": {}},
]

SEED_CYPHER = """
UNWIND $sites AS s
MERGE (site:Site {sid: s.sid}) SET site._tenant = s.tenant
WITH count(*) AS sites
UNWIND $resources AS r
MERGE (res:Resource {rid: r.rid}) SET res._tenant = r.tenant
WITH count(*) AS resources
UNWIND $uses AS u
MATCH (site:Site {sid: u.site}), (res:Resource {rid: u.resource})
CREATE (site)-[e:USES]->(res) SET e += u.props
"""


def _spec() -> DomainSpec:
    job = GDSJobSpec(
        name=JOB,
        algorithm="nodeSimilarity",
        schedule=GDSJobScheduleSpec(type="manual"),
        projection=GDSProjectionSpec(nodelabels=["Site", "Resource"], edgetypes=["USES"]),
        writeedge="SIMILAR_SITE",
        writeproperty="similarity",
        nodesimilarity=GDSNodeSimilaritySpec(topk=5),
    )
    raw = {
        "domain": {"id": DB, "name": "Node similarity tenant scope", "version": "0.0.1"},
        "ontology": {
            "nodes": [
                {
                    "label": "Site",
                    "managedby": "sync",
                    "candidate": True,
                    "matchdirection": "d1",
                    "properties": [{"name": "sid", "type": "string", "required": True}],
                },
                {"label": "Resource", "managedby": "sync", "properties": []},
                {
                    "label": "Query",
                    "managedby": "api",
                    "queryentity": True,
                    "matchdirection": "d1",
                    "properties": [{"name": "query_id", "type": "int", "required": True}],
                },
            ],
            "edges": [
                {
                    "type": "USES",
                    "from": "Site",
                    "to": "Resource",
                    "direction": "DIRECTED",
                    "category": "capability",
                    "managedby": "sync",
                },
            ],
        },
        "matchentities": {
            "candidate": [{"label": "Site", "matchdirection": "d1"}],
            "queryentity": [{"label": "Query", "matchdirection": "d1"}],
        },
        "queryschema": {"matchdirections": ["d1"], "fields": []},
        "traversal": {"steps": []},
        "gates": [],
        "scoring": {"dimensions": []},
        "gdsjobs": [job.model_dump()],
    }
    return DomainSpec(**raw)


async def _seed(graph_driver: Any) -> None:
    await graph_driver.execute_write(
        cypher=SEED_CYPHER,
        parameters={
            "sites": [{"sid": sid, "tenant": tenant} for sid, tenant in SITES],
            "resources": [{"rid": rid, "tenant": tenant} for rid, tenant in RESOURCES],
            "uses": USES,
        },
        database=DB,
    )


async def _similar(graph_driver: Any) -> dict[tuple[str, str], dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (a:Site)-[r:SIMILAR_SITE]->(b:Site) "
        "RETURN a.sid AS a, b.sid AS b, a._tenant AS a_tenant, b._tenant AS b_tenant, "
        f"r.similarity AS score, r._tenant AS tenant, r.{OWNER_PROPERTY} AS owner",
        parameters={},
        database=DB,
    )
    return {(row["a"], row["b"]): row for row in rows}


async def _run(graph_driver: Any) -> dict[str, Any]:
    spec = _spec()
    return await GDSScheduler(spec, graph_driver).execute_job(spec.gdsjobs[0])


async def _leftovers(graph_driver: Any) -> tuple[int, list[str]]:
    stage = staging_edge_for(JOB)
    staged = await graph_driver.execute_query(
        f"MATCH ()-[s:{stage}]->() RETURN count(s) AS n", parameters={}, database=DB
    )
    graphs = await graph_driver.execute_query(
        "CALL gds.graph.list() YIELD graphName RETURN graphName", parameters={}, database=DB
    )
    return int(staged[0]["n"]), [row["graphName"] for row in graphs if JOB in row["graphName"]]


@pytest.fixture
def similarity_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "gds_node_similarity_enabled", True)
    for flag in (FLAG, "gds_projection_evidence_filter_enabled", "gds_projection_qualified_evidence_enabled"):
        monkeypatch.setattr(settings, flag, False)


@pytest.mark.asyncio
async def test_database_wide_run_joins_sites_of_two_tenants(
    graph_driver: Any, domain_database: Any, clean_db: Any, similarity_on: None
) -> None:
    """Today's behaviour, recorded: the flag off compares every site with every other."""
    await _seed(graph_driver)
    result = await _run(graph_driver)
    assert result["status"] == "success", result
    edges = await _similar(graph_driver)
    assert edges[("a1", "b1")]["score"] == pytest.approx(1.0)
    assert any(row["a_tenant"] != row["b_tenant"] for row in edges.values())
    assert all(row["tenant"] is None for row in edges.values())


@pytest.mark.asyncio
async def test_scoped_run_joins_no_two_tenants_and_removes_the_earlier_cross_tenant_edges(
    graph_driver: Any, domain_database: Any, clean_db: Any, similarity_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(graph_driver)
    before = await _run(graph_driver)  # database-wide: writes cross-tenant relationships
    crossing = sum(1 for row in (await _similar(graph_driver)).values() if row["a_tenant"] != row["b_tenant"])
    assert crossing > 0

    monkeypatch.setattr(settings, FLAG, True)
    result = await _run(graph_driver)

    assert result["status"] == "success", result
    assert result["tenant_scoped"] is True
    assert (result["tenants"], result["tenants_excluded"]) == (2, 0)
    assert result["unattributed_nodes"] == 1  # r3: reference data nobody stamped
    assert result["unscoped_relationships_deleted"] == crossing
    assert result["unscoped_relationships_deleted"] + result["relationships_deleted"] == before["relationships_written"]

    edges = await _similar(graph_driver)
    assert edges, "the scoped run wrote nothing"
    for row in edges.values():
        assert row["a_tenant"] == row["b_tenant"] == row["tenant"]
        assert row["owner"] == JOB
    assert edges[("a1", "a2")]["score"] == pytest.approx(1.0)
    assert edges[("b1", "b2")]["score"] == pytest.approx(0.5)  # {r1, r2} against {r1}
    # Without the evidence switches a3's three relationships all count: {r1, r2, r3} against {r1, r2}.
    assert edges[("a3", "a1")]["score"] == pytest.approx(2 / 3)
    assert result["relationships_written"] == len(edges)
    assert await _leftovers(graph_driver) == (0, [])

    again = await _run(graph_driver)
    assert again["status"] == "success", again
    assert again["relationships_deleted"] == result["relationships_written"]
    assert again["unscoped_relationships_deleted"] == 0
    assert {pair: row["score"] for pair, row in (await _similar(graph_driver)).items()} == {
        pair: row["score"] for pair, row in edges.items()
    }


@pytest.mark.asyncio
async def test_scoped_run_honours_the_evidence_switches(
    graph_driver: Any, domain_database: Any, clean_db: Any, similarity_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(graph_driver)
    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "gds_projection_evidence_filter_enabled", True)
    monkeypatch.setattr(settings, "gds_projection_qualified_evidence_enabled", True)

    result = await _run(graph_driver)

    assert result["status"] == "success", result
    assert (result["evidence_filter"], result["qualified_evidence"]) == (True, True)
    edges = await _similar(graph_driver)
    # a3 keeps only its r3 relationship, which no other site shares.
    assert not any("a3" in pair for pair in edges)
    assert set(edges) == {("a1", "a2"), ("a2", "a1"), ("b1", "b2"), ("b2", "b1")}


@pytest.mark.asyncio
async def test_a_site_without_a_tenant_is_counted_and_never_compared(
    graph_driver: Any, domain_database: Any, clean_db: Any, similarity_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(graph_driver)
    await graph_driver.execute_write(
        cypher=(
            "CREATE (x:Site {sid: 'x1'}) WITH x MATCH (r:Resource) WHERE r.rid IN ['r1', 'r2'] CREATE (x)-[:USES]->(r)"
        ),
        parameters={},
        database=DB,
    )
    monkeypatch.setattr(settings, FLAG, True)

    result = await _run(graph_driver)

    assert result["status"] == "success", result
    assert result["unattributed_nodes"] == 2  # x1 and r3
    assert not any("x1" in pair for pair in await _similar(graph_driver))


@pytest.mark.asyncio
async def test_scoped_run_keeps_another_producers_relationship_of_the_same_type(
    graph_driver: Any, domain_database: Any, clean_db: Any, similarity_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(graph_driver)
    await graph_driver.execute_write(
        cypher="MATCH (a:Site {sid: 'a1'}), (b:Site {sid: 'b2'}) CREATE (a)-[:SIMILAR_SITE {similarity: 0.9}]->(b)",
        parameters={},
        database=DB,
    )
    monkeypatch.setattr(settings, FLAG, True)

    for _ in range(2):
        result = await _run(graph_driver)
        assert result["status"] == "success", result
        assert result["unscoped_relationships_deleted"] == 0

    edges = await _similar(graph_driver)
    foreign = edges[("a1", "b2")]
    assert (foreign["score"], foreign["owner"], foreign["tenant"]) == (pytest.approx(0.9), None, None)
    assert all(row["a_tenant"] == row["b_tenant"] for pair, row in edges.items() if pair != ("a1", "b2"))
