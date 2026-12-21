"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, feedback-loop, scoring-context, packet-store, postgres, tenancy]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_outcome_recorded_match_gate_actor.py
The recorded-match lookup and the outcome linkage for a Gate-routed request whose
packet actor is not its organization.

The SDK calls a handler with ``packet.tenant.org_id`` as ``tenant``, while the
chassis audit stores the ingress packet under ``actor_tenant = packet.tenant.actor``
(``PacketStore.persist``). With ``ingress_packet_audit_enabled`` (the default) the
stored packet is the Gate packet itself, so when Gate names an actor other than the
organization, a lookup keyed by ``tenant`` alone finds no row. Both requests here go
through the chassis's own packet-aware handler wrapper
(``chassis.handler_registration._with_packet_audit``) against a real PostgreSQL
PacketStore and a real Neo4j, exactly as an SDK-dispatched Gate packet does.

Requires ``PACKET_STORE_TEST_DSN`` and the Neo4j fixture (see
tests/integration/test_outcome_recorded_match_fingerprint.py); skipped without the DSN.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from chassis.handler_registration import _with_packet_audit
from engine.config.settings import settings
from engine.models.outcomes import decode_outcome_map
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot
from tests.integration.test_outcome_recorded_match_fingerprint import (  # noqa: F401 (fixtures)
    _ADMIN_DSN,
    FLAG,
    OUTCOME_NODE,
    SEED_CYPHER,
    live_store,
    packet_db,
)

asyncpg = pytest.importorskip("asyncpg")
create_transport_packet = pytest.importorskip("constellation_node_sdk").create_transport_packet

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

GATE_ACTOR = "gate-routed-actor"
MATCH_PAYLOAD = {"query": {"min_ports": 2}, "match_direction": DIRECTION, "top_n": 10}


def _gate_packet(action: str, payload: dict[str, Any]) -> Any:
    """A packet as Gate routes it: the organization in org_id, Gate's own actor in actor."""
    return create_transport_packet(
        action=action,
        payload=payload,
        tenant={
            "actor": GATE_ACTOR,
            "on_behalf_of": GATE_ACTOR,
            "originator": GATE_ACTOR,
            "org_id": ORBITAL,
            "user_id": None,
        },
        source_node="gate",
        destination_node="graph",
        reply_to="gate",
    )


async def _call(action: str, packet: Any) -> dict[str, Any]:
    """Invoke the chassis's packet-aware wrapper the way the SDK does: (org_id, payload, packet)."""
    from engine.handlers import ACTION_HANDLERS

    handler = _with_packet_audit(action, ACTION_HANDLERS[action])
    return await handler(packet.tenant.org_id, dict(packet.payload), packet)


async def _response_row(dsn: str, query_id: str) -> dict[str, Any]:
    conn = await asyncpg.connect(dsn)
    try:
        (row,) = await conn.fetch(
            "SELECT packet_id, actor_tenant, org_id, outcome_jsonb FROM packet_store "
            "WHERE match_query_id = $1 AND packet_type = 'response'",
            query_id,
        )
    finally:
        await conn.close()
    return dict(row)


@pytest.fixture
async def gate_match(
    *,
    engine_deps: Any,
    graph_driver: Any,
    clean_db: Any,
    live_store: ps_mod.PacketStore,  # noqa: F811
    packet_db: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """A real match served through the chassis wrapper for a Gate packet, stored under its actor."""
    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", True)
    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", True)
    monkeypatch.setattr(settings, "outcome_persistence_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    await graph_driver.execute_write(
        cypher=SEED_CYPHER,
        parameters={"batch": [depot("d1", docking_ports=6, reliability=0.9), depot("d2", docking_ports=3)]},
        database=ORBITAL,
    )
    body = await _call("match", _gate_packet("match", MATCH_PAYLOAD))
    stored = await _response_row(packet_db, body["query_id"])
    # The row is stored under the packet's actor, not the organization the handler saw.
    assert (stored["actor_tenant"], stored["org_id"]) == (GATE_ACTOR, ORBITAL)
    return {"body": body, "packet_id": str(stored["packet_id"])}


async def test_a_gate_routed_outcome_reads_the_match_stored_under_its_actor(
    gate_match: dict[str, Any],
    graph_driver: Any,
    packet_db: str,  # noqa: F811
) -> None:
    body = gate_match["body"]
    bare = {"match_id": body["query_id"], "candidate_id": "d2", "outcome": "success"}
    reply = await _call("outcomes", _gate_packet("outcomes", bare))

    assert reply["scoring_context"] == "recorded"
    (served,) = [row for row in body["candidates"] if row["candidate"]["depot_id"] == "d2"]
    (node,) = await graph_driver.execute_query(
        cypher=OUTCOME_NODE, parameters={"outcome_id": reply["outcome_id"]}, database=ORBITAL
    )
    assert decode_outcome_map(node["dimension_scores"]) == served["dimension_scores"]
    assert node["match_packet_id"] == gate_match["packet_id"]
    # The outcome linkage updated the same row: record_outcome is actor-scoped too.
    linked = (await _response_row(packet_db, body["query_id"]))["outcome_jsonb"]
    assert linked is not None
    assert json.loads(linked)["outcome_id"] == reply["outcome_id"]


async def test_another_organization_under_the_same_actor_reads_and_links_nothing(
    gate_match: dict[str, Any],
    packet_db: str,  # noqa: F811
) -> None:
    """One Gate actor serving two organizations: the org_id predicate keeps them apart."""
    from engine.packet.actor_context import packet_actor

    query_id = gate_match["body"]["query_id"]
    other_org = f"other-org-{uuid.uuid4().hex[:6]}"
    store = ps_mod.get_packet_store()
    with packet_actor(GATE_ACTOR):
        assert await store.get_match_response(ORBITAL, query_id) is not None
        assert await store.get_match_response(other_org, query_id) is None
        linked = await store.record_outcome(
            match_packet_id=gate_match["packet_id"],
            tenant=other_org,
            outcome_id="o-other",
            outcome="success",
            match_id=query_id,
            candidate_id="d1",
            value=None,
            feedback_metadata=None,
        )
    assert linked is False
    assert (await _response_row(packet_db, query_id))["outcome_jsonb"] is None


async def test_flag_off_keeps_the_organization_key(gate_match: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """With the WP3 flag off the store reads by the organization alone, as before the fix."""
    from engine.packet.actor_context import packet_actor

    monkeypatch.setattr(settings, FLAG, False)
    with packet_actor(GATE_ACTOR):
        assert await ps_mod.get_packet_store().get_match_response(ORBITAL, gate_match["body"]["query_id"]) is None
