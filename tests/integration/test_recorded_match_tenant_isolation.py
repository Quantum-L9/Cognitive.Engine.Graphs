"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, tenancy, outcomes]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_recorded_match_tenant_isolation.py
Two organizations, one PacketStore: an outcome reads and links only its own
organization's recorded match.

Every packet goes through the chassis's own wrapper (``_with_packet_audit``) into a
real PostgreSQL, as the schema owner and as a member of l9_product (RLS enforced).
Requires ``PACKET_STORE_TEST_DSN`` (see tests/integration/test_packet_store_pg.py).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from chassis.handler_registration import _with_packet_audit
from engine.config.settings import settings
from tests.integration.test_packet_store_pg import (  # noqa: F401 (fixtures)
    _ADMIN_DSN,
    _store_for,
    packet_db,
    product_dsn,
)

asyncpg = pytest.importorskip("asyncpg")
create_transport_packet = pytest.importorskip("constellation_node_sdk").create_transport_packet

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

ORG_A, ORG_B = "org-alpha", "org-beta"
ACTOR, OTHER_ACTOR = "caller-one", "caller-two"


@pytest.fixture(params=["owner", "l9_product"])
async def store(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    packet_db: str,  # noqa: F811
    product_dsn: str,  # noqa: F811
) -> AsyncIterator[ps_mod.PacketStore]:
    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", True)
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", True)
    conn = await asyncpg.connect(packet_db)
    try:
        await conn.execute("TRUNCATE packet_store CASCADE")
    finally:
        await conn.close()
    async for opened in _store_for(monkeypatch, packet_db if request.param == "owner" else product_dsn):
        monkeypatch.setattr(ps_mod, "_packet_store", opened)
        yield opened


async def _through_chassis(action: str, org: str, actor: str, handler: Any) -> dict[str, Any]:
    packet = create_transport_packet(
        action=action,
        payload={"query": {}},
        tenant={"actor": actor, "on_behalf_of": actor, "originator": actor, "org_id": org, "user_id": None},
        source_node="gate",
        destination_node="graph",
        reply_to="gate",
    )
    return await _with_packet_audit(action, handler)(packet.tenant.org_id, dict(packet.payload), packet)


async def _serve_match(org: str, actor: str, query_id: str, owner: str) -> None:
    async def handler(_tenant: str, _payload: dict[str, Any]) -> dict[str, Any]:
        return {"query_id": query_id, "candidates": [], "served_to": owner}

    await _through_chassis("match", org, actor, handler)


async def _lookup(store: ps_mod.PacketStore, org: str, actor: str, query_id: str) -> str | None:
    """What an ``outcomes`` request of ``org`` by ``actor`` reads for ``query_id``."""

    async def handler(tenant: str, _payload: dict[str, Any]) -> dict[str, Any]:
        found = await store.get_match_response(tenant, query_id)
        return {"served_to": None if found is None else found.data["served_to"]}

    return (await _through_chassis("outcomes", org, actor, handler))["served_to"]


async def _link(store: ps_mod.PacketStore, org: str, actor: str, packet_id: str, query_id: str) -> bool:
    async def handler(tenant: str, _payload: dict[str, Any]) -> dict[str, Any]:
        linked = await store.record_outcome(
            match_packet_id=packet_id,
            tenant=tenant,
            outcome_id="outcome-of-the-other-organization",
            outcome="failure",
            match_id=query_id,
            candidate_id="c1",
            value=None,
            feedback_metadata=None,
        )
        return {"linked": linked}

    return bool((await _through_chassis("outcomes", org, actor, handler))["linked"])


async def _packet_id(dsn: str, query_id: str, org: str) -> str:
    conn = await asyncpg.connect(dsn)
    try:
        return str(
            await conn.fetchval(
                "SELECT packet_id FROM packet_store WHERE match_query_id = $1 AND org_id = $2 "
                "AND packet_type = 'response'",
                query_id,
                org,
            )
        )
    finally:
        await conn.close()


@pytest.mark.parametrize("actor_b", [ACTOR, OTHER_ACTOR])
async def test_different_match_ids_stay_with_their_organization(store: ps_mod.PacketStore, actor_b: str) -> None:
    await _serve_match(ORG_A, ACTOR, "q_aaaaaaaaaaaa", ORG_A)
    await _serve_match(ORG_B, actor_b, "q_bbbbbbbbbbbb", ORG_B)

    assert await _lookup(store, ORG_A, ACTOR, "q_aaaaaaaaaaaa") == ORG_A
    assert await _lookup(store, ORG_B, actor_b, "q_bbbbbbbbbbbb") == ORG_B
    assert await _lookup(store, ORG_A, ACTOR, "q_bbbbbbbbbbbb") is None
    assert await _lookup(store, ORG_B, actor_b, "q_aaaaaaaaaaaa") is None


@pytest.mark.parametrize("actor_b", [ACTOR, OTHER_ACTOR])
async def test_one_match_id_in_two_organizations_reads_each_its_own(store: ps_mod.PacketStore, actor_b: str) -> None:
    shared = "q_cccccccccccc"
    await _serve_match(ORG_A, ACTOR, shared, ORG_A)
    await _serve_match(ORG_B, actor_b, shared, ORG_B)

    assert await _lookup(store, ORG_A, ACTOR, shared) == ORG_A
    assert await _lookup(store, ORG_B, actor_b, shared) == ORG_B


@pytest.fixture(params=[True, False], ids=["recorded_match_on", "recorded_match_off"])
def either_setting(request: pytest.FixtureRequest, store: ps_mod.PacketStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs after ``store``, which turns the setting on."""
    del store
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", request.param)


@pytest.mark.usefixtures("either_setting")
async def test_an_actor_named_like_another_organization_reads_nothing_of_it(store: ps_mod.PacketStore) -> None:
    """ORG_B's own system calls for ORG_A; ORG_B's own request must not see ORG_A's match."""
    await _serve_match(ORG_A, ORG_B, "q_dddddddddddd", ORG_A)

    assert await _lookup(store, ORG_B, ORG_B, "q_dddddddddddd") is None


@pytest.mark.usefixtures("either_setting")
async def test_an_actor_named_like_another_organization_links_nothing_to_it(
    store: ps_mod.PacketStore,
    packet_db: str,  # noqa: F811
) -> None:
    await _serve_match(ORG_A, ORG_B, "q_eeeeeeeeeeee", ORG_A)
    packet_id = await _packet_id(packet_db, "q_eeeeeeeeeeee", ORG_A)

    assert await _link(store, ORG_B, ORG_B, packet_id, "q_eeeeeeeeeeee") is False


@pytest.mark.usefixtures("either_setting")
@pytest.mark.parametrize("actor", [ORG_B, ACTOR, OTHER_ACTOR])
async def test_no_actor_links_an_outcome_to_another_organizations_match(
    store: ps_mod.PacketStore,
    packet_db: str,  # noqa: F811
    actor: str,
) -> None:
    """The caller names the packet itself (``match_packet_id``), so the update alone must refuse it."""
    await _serve_match(ORG_A, ACTOR, "q_ffffffffffff", ORG_A)
    packet_id = await _packet_id(packet_db, "q_ffffffffffff", ORG_A)

    assert await _link(store, ORG_B, actor, packet_id, "q_ffffffffffff") is False


@pytest.mark.usefixtures("either_setting")
async def test_an_organization_acting_for_itself_still_reads_and_links_its_own_match(
    store: ps_mod.PacketStore,
    packet_db: str,  # noqa: F811
) -> None:
    await _serve_match(ORG_B, ORG_B, "q_abababababab", ORG_B)
    packet_id = await _packet_id(packet_db, "q_abababababab", ORG_B)

    assert await _lookup(store, ORG_B, ORG_B, "q_abababababab") == ORG_B
    assert await _link(store, ORG_B, ORG_B, packet_id, "q_abababababab") is True
