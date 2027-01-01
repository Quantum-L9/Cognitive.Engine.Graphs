"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, gds, louvain, evidence-state]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY) L8-2 on a real Neo4j 5.18 enterprise with GDS.

One tenant: x1 -> x2 carries an ``expires_at`` in the past, y1 -> y2 one in the
future, z1 -> z2 none. With ``gds_projection_evidence_filter_enabled`` the expired
relationship is not projected (the projection holds 2 relationships, x1 and x2 are
not joined); off, it is (characterization of main: x1 and x2 share a community).

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from engine.config.settings import settings
from engine.gds.scheduler import GDSScheduler, louvain_projection_cypher

from ._graph import communities, facility_spec, link, louvain_job, projections, rows, seed_facilities

pytestmark = pytest.mark.integration

FLAG = "gds_projection_evidence_filter_enabled"
PAST = (datetime.now(tz=UTC) - timedelta(days=1)).isoformat()
FUTURE = (datetime.now(tz=UTC) + timedelta(days=30)).isoformat()


async def _seed(driver: Any) -> None:
    await seed_facilities(driver, [(f, "a") for f in ("x1", "x2", "y1", "y2", "z1", "z2")])
    await link(driver, [("x1", "x2", "a")], {"expires_at": PAST})
    await link(driver, [("y1", "y2", "a")], {"expires_at": FUTURE})
    await link(driver, [("z1", "z2", "a")])


async def _projected_relationships(driver: Any, *, tenant_scoped: bool) -> int:
    graph_name = "m2l8_probe"
    cypher = louvain_projection_cypher(
        louvain_job(), domain_id="example-domain", tenant_scoped=tenant_scoped, evidence_filter=True
    )
    params = {
        "graph_name": graph_name,
        "node_labels": ["Facility"],
        "edge_types": ["TRANSACTED_WITH"],
        "tenant": "a",
        "as_of": datetime.now(tz=UTC).isoformat(),
    }
    try:
        projected = await rows(driver, cypher, params)
    finally:
        await rows(driver, "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName", {"g": graph_name})
    assert projected[0]["nodeCount"] == 6
    return int(projected[0]["relationshipCount"])


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
@pytest.mark.parametrize("tenant_scoped", [False, True], ids=["database-wide", "tenant-scoped"])
async def test_expired_relationship_is_not_projected(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch, tenant_scoped: bool
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", tenant_scoped)
    await _seed(graph_driver)
    job = louvain_job()

    assert await _projected_relationships(graph_driver, tenant_scoped=tenant_scoped) == 2
    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert result["evidence_filter"] is True
    assert found["x1"][1] != found["x2"][1]  # the expired relationship shaped nothing
    assert found["y1"][1] == found["y2"][1]  # unexpired evidence still does
    assert found["z1"][1] == found["z2"][1]  # no expiry: projected
    assert not [name for name in await projections(graph_driver) if name.startswith("facility_communities")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_flag_off_projects_expired_relationship(graph_driver: Any) -> None:
    """Characterization of main: the native projection ignores ``expires_at``."""
    assert getattr(settings, FLAG) is False
    assert settings.gds_tenant_scoped_projection_enabled is False
    await _seed(graph_driver)
    job = louvain_job()

    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert "evidence_filter" not in result
    assert found["x1"][1] == found["x2"][1]
