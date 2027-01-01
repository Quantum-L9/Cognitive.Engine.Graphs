"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, gds, louvain, evidence-state, lane-d, p-11]
owner: engine-team
status: active
--- /L9_META ---

LANE-D (relationship intelligence; EIE P-11 fix option B) on a real Neo4j with GDS.

One tenant, five facility pairs joined by one ``TRANSACTED_WITH`` each:

* p1 -> p2  positive, observed   (qualified)
* n1 -> n2  negative, observed
* r1 -> r2  positive, reported
* i1 -> i2  positive, inferred
* u1 -> u2  neither property (not written by relationship evidence sync)

With ``gds_projection_qualified_evidence_enabled`` only the qualified and the
unmarked relationship are projected (2 of 5) and only those pairs share a
community. Off, all five are projected (characterization of main).

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from engine.config.settings import settings
from engine.gds.scheduler import QUALIFIED_EVIDENCE_PARAMS, GDSScheduler, louvain_projection_cypher

from ._graph import communities, facility_spec, link, louvain_job, projections, rows, seed_facilities

pytestmark = pytest.mark.integration

FLAG = "gds_projection_qualified_evidence_enabled"
PAIRS = ("p", "n", "r", "i", "u")
EVIDENCE: dict[str, dict[str, Any]] = {
    "p": {"polarity": "positive", "assertion_status": "observed"},
    "n": {"polarity": "negative", "assertion_status": "observed"},
    "r": {"polarity": "positive", "assertion_status": "reported"},
    "i": {"polarity": "positive", "assertion_status": "inferred"},
    "u": {},
}
QUALIFIED = {"p", "u"}


async def _seed(driver: Any) -> None:
    await seed_facilities(driver, [(f"{pair}{n}", "a") for pair in PAIRS for n in (1, 2)])
    for pair in PAIRS:
        await link(driver, [(f"{pair}1", f"{pair}2", "a")], EVIDENCE[pair])


async def _projected_relationships(driver: Any, *, tenant_scoped: bool) -> int:
    graph_name = "lane_d_probe"
    cypher = louvain_projection_cypher(
        louvain_job(), domain_id="example-domain", tenant_scoped=tenant_scoped, evidence_filter=False
    )
    params = {
        "graph_name": graph_name,
        "node_labels": ["Facility"],
        "edge_types": ["TRANSACTED_WITH"],
        "tenant": "a",
        "as_of": datetime.now(tz=UTC).isoformat(),
        **QUALIFIED_EVIDENCE_PARAMS,
    }
    try:
        projected = await rows(driver, cypher, params)
    finally:
        await rows(driver, "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName", {"g": graph_name})
    assert projected[0]["nodeCount"] == 2 * len(PAIRS)
    return int(projected[0]["relationshipCount"])


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
@pytest.mark.parametrize("tenant_scoped", [False, True], ids=["database-wide", "tenant-scoped"])
async def test_only_positive_observed_evidence_shapes_a_community(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch, tenant_scoped: bool
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", tenant_scoped)
    await _seed(graph_driver)
    job = louvain_job()

    assert await _projected_relationships(graph_driver, tenant_scoped=tenant_scoped) == len(QUALIFIED)
    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert result["qualified_evidence"] is True
    for pair in PAIRS:
        joined = found[f"{pair}1"][1] == found[f"{pair}2"][1]
        assert joined is (pair in QUALIFIED), (pair, found)
    assert not [name for name in await projections(graph_driver) if name.startswith("facility_communities")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_flag_off_projects_negative_and_unobserved_evidence(graph_driver: Any) -> None:
    """Characterization of main: the native projection reads no evidence property."""
    assert getattr(settings, FLAG) is False
    assert settings.gds_tenant_scoped_projection_enabled is False
    await _seed(graph_driver)
    job = louvain_job()

    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert "qualified_evidence" not in result
    for pair in PAIRS:
        assert found[f"{pair}1"][1] == found[f"{pair}2"][1], (pair, found)
