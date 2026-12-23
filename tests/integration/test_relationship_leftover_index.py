"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, relationship, schema, concurrency]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_relationship_leftover_index.py
The leftover of test_outcome_leftover_index.py, for the relationship evidence
constraint: an index ``ceg_relationship_evidence_<TYPE>`` that a failed creation
left without its constraint must not refuse every later relationship sync.

Requires the Neo4j fixture; the ``cm-cheese-aging`` pack of test_constraint_ensure_memo.py.
"""

from __future__ import annotations

import pytest

from engine.graph.driver import GraphDriver
from tests.integration.test_constraint_ensure_memo import (
    CAVES,
    EDGE_CONSTRAINT,
    _edge,
    _sync,
    caves,  # noqa: F401  (fixture)
    caves_root,  # noqa: F401  (fixture)
)
from tests.integration.test_outcome_leftover_index import (
    STORED,
    _clear_schema,
    _index_owners,
    _leave_index_behind,
    _query,
)

pytestmark = pytest.mark.integration

CREATE = (
    f"CREATE CONSTRAINT {EDGE_CONSTRAINT} IF NOT EXISTS "
    "FOR ()-[r:TENDED_BY]-() REQUIRE (r._tenant, r.evidence_ref) IS UNIQUE"
)


async def test_a_sync_is_recorded_on_a_database_that_holds_the_leftover(caves: GraphDriver) -> None:  # noqa: F811
    await _query(
        caves,
        "MATCH (a:AgingCave), (b:Affineur) WITH a, b LIMIT 1 UNWIND range(1, $n) AS i "
        "CREATE (a)-[:TENDED_BY {_tenant: $tenant, evidence_ref: 'stored-' + i}]->(b)",
        CAVES,
        n=STORED,
        tenant=CAVES,
    )
    try:
        await _leave_index_behind(caves, EDGE_CONSTRAINT, CREATE, CAVES)

        assert (await _sync(_edge("evidence:after-leftover")))["created_count"] == 1

        assert await _index_owners(caves, EDGE_CONSTRAINT, CAVES) == [EDGE_CONSTRAINT]
    finally:
        await _clear_schema(caves, EDGE_CONSTRAINT, CAVES)
