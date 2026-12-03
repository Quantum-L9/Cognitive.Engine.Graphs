"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, sync]
owner: engine-team
status: active
--- /L9_META ---

AG-01 end-to-end witnesses (A02, A03, A04, A09-missing-endpoint) on a real Neo4j.

Every node and every FOR_CONTEXT / TARGETS edge here is written by ``handle_sync``
(the Action endpoint's ``taxonomyedges``); nothing is seeded. Evaluation is
``handle_match``. Expected results are computed by the producer's independent
oracle, never read back from the engine.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.fixtures.action_graph.producer import abstain, expected_score, offer, utility

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CONTEXTS = [
    {"context_id": "ctx-1", "value_at_stake": 1000.0},
    {"context_id": "ctx-2", "value_at_stake": 400.0},
    {"context_id": "ctx-3", "value_at_stake": 200.0},
]
ACCOUNTS = [{"account_id": "acc-1"}, {"account_id": "acc-2"}]


async def _endpoints(world: Any) -> None:
    await world.sync("accounts", ACCOUNTS)
    await world.sync("commercial-contexts", CONTEXTS)


async def _graph_shape(world: Any) -> dict[str, int]:
    rows = await world.read(
        "MATCH (a:Action) OPTIONAL MATCH (a)-[r]->() "
        "RETURN count(DISTINCT a) AS actions, count(r) AS edges, "
        "count(CASE WHEN type(r) = 'FOR_CONTEXT' THEN 1 END) AS for_context, "
        "count(CASE WHEN type(r) = 'TARGETS' THEN 1 END) AS targets"
    )
    return dict(rows[0])


async def test_a02_a03_a04_sync_materializes_identified_bound_actions(world: Any) -> None:
    await _endpoints(world)
    offer_1 = offer("acc-1", "ctx-1", dp=0.3, cost=50.0)  # U = 250
    call_1 = offer("acc-1", "ctx-1", dp=0.1, cost=10.0, kind="call")  # U = 90
    offer_2 = offer("acc-2", "ctx-3", dp=0.3, cost=50.0)  # same kind, other entity: U = 10
    batch = [offer_1, call_1, offer_2]
    await world.sync("actions", batch)

    # A04: nodes and edges are produced by the supported sync path.
    assert await _graph_shape(world) == {"actions": 3, "edges": 6, "for_context": 3, "targets": 3}
    # A03: every action is bound to exactly its own target and context.
    bound = await world.read(
        "MATCH (a:Action)-[:FOR_CONTEXT]->(c:CommercialContext), (a)-[:TARGETS]->(t:Account) "
        "RETURN a.action_id AS id, a.context_id AS a_ctx, c.context_id AS ctx, a.account_id AS a_acc, "
        "t.account_id AS acc"
    )
    assert {r["id"]: (r["ctx"], r["acc"]) for r in bound} == {
        offer_1["action_id"]: ("ctx-1", "acc-1"),
        call_1["action_id"]: ("ctx-1", "acc-1"),
        offer_2["action_id"]: ("ctx-3", "acc-2"),
    }
    assert all(r["a_ctx"] == r["ctx"] and r["a_acc"] == r["acc"] for r in bound)

    # A02: two actions on one entity are separately identified and ranked.
    rows = await world.match("ctx-1", "acc-1", label="A02 two actions on one entity")
    assert [r["candidate"]["action_id"] for r in rows] == [offer_1["action_id"], call_1["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.3, 1000.0, 50.0, 0.0)))
    assert rows[1]["score"] == pytest.approx(expected_score(utility(0.1, 1000.0, 10.0, 0.0)))
    # A02: the same action type on another entity is its own instance, ranked in its own request.
    rows = await world.match("ctx-3", "acc-2", label="A02 same kind on another entity")
    assert [r["candidate"]["action_id"] for r in rows] == [offer_2["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.3, 200.0, 50.0, 0.0)))
    assert world.last_match["database"] == "action-proof"

    # A04: a replay of every batch duplicates nothing.
    await _endpoints(world)
    await world.sync("actions", batch)
    assert await _graph_shape(world) == {"actions": 3, "edges": 6, "for_context": 3, "targets": 3}
    counts = await world.read("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")
    assert {r["label"]: r["n"] for r in counts} == {"Account": 2, "Action": 3, "CommercialContext": 3}


async def test_a03_material_change_is_a_new_instance_status_change_is_not(world: Any) -> None:
    await _endpoints(world)
    original = offer("acc-1", "ctx-1", dp=0.3, cost=50.0)
    cheaper = offer("acc-1", "ctx-1", dp=0.3, cost=20.0)  # materially different proposal
    assert cheaper["action_id"] != original["action_id"]
    await world.sync("actions", [original])
    await world.sync("actions", [cheaper])
    stored = await world.read("MATCH (a:Action) RETURN a.action_id AS id, a.cost AS cost")
    assert {r["id"]: r["cost"] for r in stored} == {original["action_id"]: 50.0, cheaper["action_id"]: 20.0}

    # A status change (availability) keeps the identity and updates the same instance.
    withdrawn = offer("acc-1", "ctx-1", dp=0.3, cost=50.0, available=False)
    assert withdrawn["action_id"] == original["action_id"]
    await world.sync("actions", [withdrawn])
    assert await _graph_shape(world) == {"actions": 2, "edges": 4, "for_context": 2, "targets": 2}
    rows = await world.match("ctx-1", "acc-1", label="A03 status change updates in place")
    assert [r["candidate"]["action_id"] for r in rows] == [cheaper["action_id"]]


async def test_a04_a09_missing_endpoint_links_nothing_until_resynced(world: Any) -> None:
    """Native contract: a taxonomy link is made on the node write, only to an existing endpoint."""
    await world.sync("accounts", ACCOUNTS)
    early = offer("acc-1", "ctx-late", dp=0.5, cost=0.0)
    await world.sync("actions", [early])
    assert await _graph_shape(world) == {"actions": 1, "edges": 1, "for_context": 0, "targets": 1}
    # A09: the required FOR_CONTEXT relationship is missing, so the candidate fails.
    await world.sync("commercial-contexts", [{"context_id": "ctx-late", "value_at_stake": 100.0}])
    assert await world.match("ctx-late", "acc-1", label="A09 required relationship missing") == []
    # Syncing the endpoint later does not back-fill the edge; replaying the action does.
    await world.sync("actions", [early])
    assert await _graph_shape(world) == {"actions": 1, "edges": 2, "for_context": 1, "targets": 1}
    rows = await world.match("ctx-late", "acc-1", label="A04 edge after action replay")
    assert [r["candidate"]["action_id"] for r in rows] == [early["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.5, 100.0, 0.0, 0.0)))


async def test_a04_a08_identity_violating_update_leaves_stale_edge_that_cannot_lend_context(world: Any) -> None:
    """A producer that re-points an existing id to another context (violating the identity contract)
    leaves the old FOR_CONTEXT edge in place: taxonomy sync MERGEs links and never removes one.
    The denormalised ``context_id`` gate and scoring guard keep that stale edge from lending its
    context: the candidate is evaluated only for the context it now declares."""
    await _endpoints(world)
    row = offer("acc-1", "ctx-2", dp=0.5, cost=0.0)
    await world.sync("actions", [row, abstain("acc-1", "ctx-1")])
    repointed = {**row, "context_id": "ctx-1"}  # same action_id, new context: identity contract broken
    await world.sync("actions", [repointed])
    edges = await world.read(
        "MATCH (a:Action {action_id: $id})-[:FOR_CONTEXT]->(c) RETURN c.context_id AS ctx ORDER BY ctx",
        {"id": row["action_id"]},
    )
    assert [e["ctx"] for e in edges] == ["ctx-1", "ctx-2"]  # observed: stale edge retained
    # Requested ctx-2 (the stale edge's context): EXISTS(FOR_CONTEXT->ctx-2) is true, the candidate is not.
    assert await world.match("ctx-2", "acc-1", label="A08 stale edge cannot satisfy request") == []
    assert "candidate.context_id = $context_id" in world.last_match["cypher"]
    # Requested ctx-1: one row, scored from ctx-1 (value 1000), never ctx-2 (value 400).
    rows = await world.match("ctx-1", "acc-1", label="A08/A10 two context paths, one row")
    ids = [r["candidate"]["action_id"] for r in rows]
    assert ids.count(row["action_id"]) == 1
    hit = next(r for r in rows if r["candidate"]["action_id"] == row["action_id"])
    assert hit["score"] == pytest.approx(expected_score(utility(0.5, 1000.0, 0.0, 0.0)))
