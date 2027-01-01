"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, tenancy]
owner: engine-team
status: active
--- /L9_META ---

A stored packet belongs to an actor and to an organization, and both are always compared.

An actor of one organization may be named like another organization. With the recorded-match setting
on and off, that other organization must neither read the match nor note an outcome beside it.

Needs ``PACKET_STORE_TEST_DSN``, as tests/integration/test_packet_store_pg.py does.
"""

from __future__ import annotations

from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.packet.actor_context import packet_actor
from engine.packet.chassis_contract import create_transport_packet, deflate_egress
from tests.integration.test_packet_store_pg import (  # noqa: F401 (fixtures)
    _ADMIN_DSN,
    _query_id,
    owner_store,
    packet_db,
    product_dsn,
    product_store,
)

asyncpg = pytest.importorskip("asyncpg")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

OWNER, OTHER = "org-owner", "org-other"


@pytest.fixture(params=["owner_store", "product_store"])
def store(request: pytest.FixtureRequest) -> ps_mod.PacketStore:
    """As the database's owner, and as the role production uses (row-level security in force)."""
    found: ps_mod.PacketStore = request.getfixturevalue(request.param)
    return found


@pytest.fixture(params=[True, False], ids=["setting-on", "setting-off"])
def setting(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", request.param)
    return bool(request.param)


async def _stored_match(store: ps_mod.PacketStore, actor: str, org: str, query_id: str) -> str:
    """Store a match of ``org`` that ``actor`` asked for; the id of its request."""
    request: Any = create_transport_packet(
        action="match",
        payload={"query": {}},
        tenant={"actor": actor, "on_behalf_of": actor, "originator": actor, "org_id": org, "user_id": None},
        source_node="gate",
        destination_node="graph",
        reply_to="gate",
    )
    response = deflate_egress(
        request=request,
        engine_data={"query_id": query_id, "candidates": []},
        processing_ms=1.0,
        responding_node="graph",
    )
    await store.persist(request, response)
    return str(request.header.packet_id)


async def _note_outcome(store: ps_mod.PacketStore, org: str, packet_id: str, query_id: str) -> bool:
    return await store.record_outcome(
        match_packet_id=packet_id,
        tenant=org,
        outcome_id="o-1",
        outcome="failure",
        match_id=query_id,
        candidate_id="c-1",
        value=None,
        feedback_metadata=None,
    )


async def test_an_organization_named_like_the_actor_reads_nothing(store: ps_mod.PacketStore, setting: bool) -> None:
    query_id = _query_id()
    await _stored_match(store, OTHER, OWNER, query_id)
    with packet_actor(OTHER):
        assert await store.get_match_response(OTHER, query_id) is None


async def test_an_organization_named_like_the_actor_notes_nothing(store: ps_mod.PacketStore, setting: bool) -> None:
    query_id = _query_id()
    packet_id = await _stored_match(store, OTHER, OWNER, query_id)
    with packet_actor(OTHER):
        assert not await _note_outcome(store, OTHER, packet_id, query_id)


async def test_an_organization_still_finds_its_own_match(store: ps_mod.PacketStore, setting: bool) -> None:
    query_id = _query_id()
    packet_id = await _stored_match(store, OWNER, OWNER, query_id)
    with packet_actor(OWNER):
        found = await store.get_match_response(OWNER, query_id)
        assert found is not None
        assert found.data["query_id"] == query_id
        assert await _note_outcome(store, OWNER, packet_id, query_id)


async def test_a_row_without_an_organization_is_found_by_nobody(
    owner_store: ps_mod.PacketStore,  # noqa: F811
    packet_db: str,  # noqa: F811
    setting: bool,
) -> None:
    query_id = _query_id()
    packet_id = await _stored_match(owner_store, OWNER, OWNER, query_id)
    conn = await asyncpg.connect(packet_db)
    try:
        await conn.execute("UPDATE packet_store SET org_id = NULL WHERE root_id::text = $1", packet_id)
        left = await conn.fetchval(
            "SELECT count(*) FROM packet_store WHERE match_query_id = $1 AND org_id IS NULL", query_id
        )
    finally:
        await conn.close()
    assert left == 1
    with packet_actor(OWNER):
        assert await owner_store.get_match_response(OWNER, query_id) is None
        assert not await _note_outcome(owner_store, OWNER, packet_id, query_id)
