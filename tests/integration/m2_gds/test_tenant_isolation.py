"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, gds, louvain, tenant-isolation]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY) L8-1 and L8-5 on a real Neo4j 5.18 enterprise
with Graph Data Science (the session testcontainer, or ``NEO4J_TEST_URI``).

Three tenants share the synthetic tenant database, separated by ``_tenant``:

* tenant ``a``: a1 and a2..a3 (a2-a3 transact);
* tenant ``b``: b1 and b2..b3 (b2-b3 transact);
* a1 -> b1 is a ``TRANSACTED_WITH`` whose endpoints sit in different tenants;
* tenant ``c`` (c1-c2 transact) is not on the tenant allowlist.

On main the native projection spans the database: {a1, b1} become one community
and tenant ``c``'s nodes are written. With ``gds_tenant_scoped_projection_enabled``
each allowlisted tenant is projected and written on its own.

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import pytest

from engine.config.settings import settings
from engine.gds.scheduler import GDSScheduler
from engine.state import get_state

from ._graph import communities, facility_spec, groups, link, louvain_job, projections, rows, seed_facilities, write

pytestmark = pytest.mark.integration

FLAG = "gds_tenant_scoped_projection_enabled"


@pytest.fixture
def allowlist_ab() -> Iterator[None]:
    state = get_state()
    previous = state._tenant_allowlist
    state._tenant_allowlist = {"a", "b"}
    yield
    state._tenant_allowlist = previous


async def _seed(driver: Any) -> None:
    await seed_facilities(
        driver,
        [("a1", "a"), ("a2", "a"), ("a3", "a"), ("b1", "b"), ("b2", "b"), ("b3", "b"), ("c1", "c"), ("c2", "c")],
    )
    await link(driver, [("a2", "a3", "a"), ("b2", "b3", "b"), ("c1", "c2", "c"), ("a1", "b1", "a")])


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db", "allowlist_ab")
async def test_louvain_communities_do_not_cross_tenants(graph_driver: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    await _seed(graph_driver)
    job = louvain_job()

    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    # No community holds two tenants' nodes.
    for community, members in groups(found).items():
        tenants = {found[fid][0] for fid in members}
        assert len(tenants) == 1, f"community {community} crosses tenants: {sorted(members)}"
    # The cross-tenant edge shaped nothing; each tenant's own edge did.
    assert found["a2"][1] == found["a3"][1]
    assert found["b2"][1] == found["b3"][1]
    assert found["a1"][1] != found["a2"][1]
    assert found["b1"][1] != found["b2"][1]
    # A tenant outside the allowlist is never written.
    assert found["c1"][1] is None
    assert found["c2"][1] is None
    assert result["tenants"] == 2
    assert not [name for name in await projections(graph_driver) if name.startswith("facility_communities")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db", "allowlist_ab")
async def test_unattributed_node_means_no_write_and_a_logged_reason(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """L8-5: a projected node without ``_tenant`` makes the tenant set undeterminable."""
    monkeypatch.setattr(settings, FLAG, True)
    await _seed(graph_driver)
    await write(graph_driver, "CREATE (:Facility {fid: 'orphan'})")
    job = louvain_job()

    with caplog.at_level(logging.WARNING, logger="engine.gds.scheduler"):
        result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)

    assert result["status"] == "failed", result
    assert "tenant set undeterminable" in result["error"]
    written = await rows(graph_driver, "MATCH (f:Facility) WHERE f.cluster IS NOT NULL RETURN count(f) AS n")
    assert written[0]["n"] == 0
    assert not [name for name in await projections(graph_driver) if name.startswith("facility_communities")]
    logged = [r.getMessage() for r in caplog.records if "tenant set undeterminable" in r.getMessage()]
    assert logged, "the refusal reason is logged"
    # The reason names counts, never a node's properties or ids.
    assert "orphan" not in " ".join(logged)


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db", "allowlist_ab")
async def test_flag_off_keeps_database_wide_projection(graph_driver: Any) -> None:
    """Characterization of main: the native projection spans every tenant (flag off)."""
    assert getattr(settings, FLAG) is False
    await _seed(graph_driver)
    job = louvain_job()

    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert found["a1"][1] == found["b1"][1]  # the cross-tenant edge joined them
    assert found["c1"][1] is not None  # the non-allowlisted tenant was written


@pytest.fixture
def allowlist_a() -> Iterator[None]:
    state = get_state()
    previous = state._tenant_allowlist
    state._tenant_allowlist = {"a"}
    yield
    state._tenant_allowlist = previous


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db", "allowlist_a")
async def test_a_connected_non_allowlisted_tenant_is_never_written(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L8-1 witness (auditor on #665): tenant c sits between two of tenant a's nodes.

    a1 -> c1 -> a2, allowlist {a}. Only a is run; c1 is reachable from a's nodes,
    so a projection without the target ``_tenant`` filter would carry c1 into a's
    graph, and a write without the ``_tenant`` guard would write it.
    """
    monkeypatch.setattr(settings, FLAG, True)
    await seed_facilities(graph_driver, [("a1", "a"), ("a2", "a"), ("c1", "c")])
    await link(graph_driver, [("a1", "c1", None), ("c1", "a2", None)])
    job = louvain_job()

    result = await GDSScheduler(facility_spec([job]), graph_driver).execute_job(job)
    found = await communities(graph_driver)

    assert result["status"] == "success", result
    assert result["tenants"] == 1
    assert result["tenant_results"][0]["nodes_written"] == 2
    assert found["c1"][1] is None, "tenant c's node was written by tenant a's run"
    assert found["a1"][1] is not None
    assert found["a2"][1] is not None
