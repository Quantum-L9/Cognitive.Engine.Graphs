"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, safety]
owner: engine-team
status: active
--- /L9_META ---

The action-graph harness never wipes a database it did not create empty.

``claim_database`` is what stands between the harness's ``DETACH DELETE`` and a
database that already holds data (an external ``NEO4J_TEST_URI``, another run).
The probe database is created and dropped by this test alone.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.action_graph.conftest import ForeignDatabaseError, claim_database

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_PROBE = "action-proof-guard-probe"


async def test_claim_refuses_a_pre_existing_database_that_holds_data(graph_driver: Any) -> None:
    await graph_driver.execute_query(
        cypher=f"CREATE DATABASE `{_PROBE}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )
    try:
        await graph_driver.execute_write(cypher="CREATE (:Foreign {id: 'kept'})", parameters={}, database=_PROBE)
        with pytest.raises(ForeignDatabaseError, match="refusing to claim pre-existing database"):
            await claim_database(graph_driver, _PROBE)
        rows = await graph_driver.execute_query(
            cypher="MATCH (n:Foreign) RETURN n.id AS id", parameters={}, database=_PROBE
        )
        assert [r["id"] for r in rows] == ["kept"]  # refused, nothing deleted

        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=_PROBE)
        await claim_database(graph_driver, _PROBE)  # an empty pre-existing database is claimable
    finally:
        await graph_driver.execute_query(
            cypher=f"DROP DATABASE `{_PROBE}` IF EXISTS WAIT", parameters={}, database="system"
        )
