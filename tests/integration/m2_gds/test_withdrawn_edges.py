"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, gds, louvain, node-similarity, withdrawal, withdrawn-readers]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS (PR-B, M2-L9 step 4) on a real Neo4j 5.18 enterprise with GDS. One tenant:
x1 -> x2 is a withdrawn relationship (``_withdrawn = true``, as relationship sync marks it),
y1 -> y2 and z1 -> z2 are live. With ``withdrawn_edges_excluded_enabled`` (and the withdrawal
contract it requires) the withdrawn relationship is in neither the Louvain projection nor the
nodeSimilarity projection, so it shapes no community; once reinstated (the mark removed, as a
strictly newer re-assertion does) it is projected again. With the flag off the native projection
still projects it (today's behaviour).

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import settings
from engine.gds.node_similarity import LIVE_PROJECT_CYPHER
from engine.gds.scheduler import GDSScheduler

from ._graph import communities, facility_spec, link, louvain_job, projections, rows, seed_facilities, write

pytestmark = pytest.mark.integration

FLAG = "withdrawn_edges_excluded_enabled"


async def _seed(driver: Any) -> None:
    await seed_facilities(driver, [(f, "a") for f in ("x1", "x2", "y1", "y2", "z1", "z2")])
    await link(driver, [("x1", "x2", "a")], {"_withdrawn": True, "evidence_ref": "synthetic:x"})
    await link(driver, [("y1", "y2", "a")], {"evidence_ref": "synthetic:y"})
    await link(driver, [("z1", "z2", "a")])


async def _reinstate(driver: Any) -> None:
    await write(driver, "MATCH ()-[r:TRANSACTED_WITH {evidence_ref: 'synthetic:x'}]->() REMOVE r._withdrawn")


async def _louvain(driver: Any) -> dict[str, tuple[str, Any]]:
    job = louvain_job()
    result = await GDSScheduler(facility_spec([job]), driver).execute_job(job)
    assert result["status"] == "success", result
    assert not [name for name in await projections(driver) if name.startswith("facility_communities")]
    return await communities(driver)


async def _similarity_relationships(driver: Any) -> int:
    graph_name = "withdrawn_similarity_probe"
    params = {"graph_name": graph_name, "node_labels": ["Facility"], "edge_types": ["TRANSACTED_WITH"]}
    try:
        projected = await rows(driver, LIVE_PROJECT_CYPHER, params)
    finally:
        await rows(driver, "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName", {"g": graph_name})
    assert projected[0]["nodeCount"] == 6
    return int(projected[0]["relationshipCount"])


def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    # Only the new filter routes this job: neither M2-L8 projection flag is on.
    assert settings.gds_tenant_scoped_projection_enabled is False
    assert settings.gds_projection_evidence_filter_enabled is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_a_withdrawn_relationship_shapes_no_community_until_reinstated(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch)
    await _seed(graph_driver)

    found = await _louvain(graph_driver)
    assert found["x1"][1] != found["x2"][1]  # the withdrawn relationship shaped nothing
    assert found["y1"][1] == found["y2"][1]  # live evidence still does
    assert found["z1"][1] == found["z2"][1]  # never withdrawn: no mark, projected

    await _reinstate(graph_driver)
    found = await _louvain(graph_driver)
    assert found["x1"][1] == found["x2"][1]  # reinstated: counts again


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_the_node_similarity_projection_skips_a_withdrawn_relationship(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch)
    await _seed(graph_driver)
    assert await _similarity_relationships(graph_driver) == 2
    await _reinstate(graph_driver)
    assert await _similarity_relationships(graph_driver) == 3


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_flag_off_the_native_projection_still_projects_it(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    assert getattr(settings, FLAG) is False
    await _seed(graph_driver)
    found = await _louvain(graph_driver)
    assert found["x1"][1] == found["x2"][1]
