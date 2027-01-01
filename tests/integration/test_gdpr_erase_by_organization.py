"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, gdpr, tenancy]
owner: engine-team
status: active
--- /L9_META ---

Erasing a person's packets reaches all packets of the organization and none of another one.

An organization's packets carry whichever actor called for it, and an actor of another organization
may have this organization's name. Needs ``PACKET_STORE_TEST_DSN``, as test_packet_store_pg.py does.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from engine.compliance.pii import PIIHandler
from tests.integration.test_packet_store_pg import (  # noqa: F401 (fixtures)
    _ADMIN_DSN,
    packet_db,
    product_dsn,
)

asyncpg = pytest.importorskip("asyncpg")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

ORG, OTHER, CALLER = "org-a", "org-b", "gate-caller"
#: (actor, organization) of each stored packet of one person.
STORED = [(ORG, ORG), (CALLER, ORG), (ORG, OTHER), (CALLER, OTHER), (OTHER, OTHER), (ORG, None)]
LEFT = [(CALLER, OTHER), (ORG, None), (ORG, OTHER), (OTHER, OTHER)]


@pytest.fixture(params=["owner", "l9_product"])
async def pool(
    request: pytest.FixtureRequest,
    packet_db: str,  # noqa: F811
    product_dsn: str,  # noqa: F811
) -> AsyncIterator[Any]:
    """As the schema's owner, and as the role production uses (row-level security in force)."""
    opened = await asyncpg.create_pool(packet_db if request.param == "owner" else product_dsn, min_size=1, max_size=1)
    yield opened
    await opened.close()


@pytest.fixture
async def subject(packet_db: str) -> AsyncIterator[str]:  # noqa: F811
    """A person with one packet of each kind, and a step of each packet's way."""
    name = f"subj-{uuid.uuid4().hex[:8]}"
    conn = await asyncpg.connect(packet_db)
    for number, (actor, org) in enumerate(STORED):
        packet_id = await conn.fetchval(
            "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant, org_id, originator_tenant,"
            " envelope, content_hash, trace_id, data_subject_id)"
            " VALUES ('request', 'match', 'n', $1, $2, $1, '{}', $3, 't', $4) RETURNING packet_id",
            actor,
            org,
            f"h-{name}-{number}",
            name,
        )
        await conn.execute(
            "INSERT INTO hop_trace (packet_id, node_id, action, entered_at, seq) VALUES ($1, 'n', 'match', now(), 0)",
            packet_id,
        )
    yield name
    await conn.close()


async def _left(dsn: str, subject: str) -> list[tuple[str, str | None]]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT p.actor_tenant, p.org_id FROM packet_store p JOIN hop_trace h USING (packet_id)"
            " WHERE p.data_subject_id = $1",
            subject,
        )
        return sorted(((r["actor_tenant"], r["org_id"]) for r in rows), key=str)
    finally:
        await conn.close()


async def test_erasing_takes_every_packet_of_the_organization_and_no_other(
    pool: Any,
    packet_db: str,  # noqa: F811
    subject: str,
) -> None:
    assert await PIIHandler().count_subject_packets(subject, pool, tenant=ORG) == 2
    assert len(await _left(packet_db, subject)) == len(STORED)  # the dry run deletes nothing

    summary = await PIIHandler().erase_subject(subject, db_pool=pool, tenant=ORG, performed_by=ORG)

    assert summary["packets_deleted"] == 2
    assert await _left(packet_db, subject) == sorted(LEFT, key=str)
    conn = await asyncpg.connect(packet_db)
    try:
        logged = await conn.fetch(
            "SELECT tenant, metadata->>'actor_tenant' AS actor FROM packet_audit_log"
            " WHERE action = 'GDPR_DELETE' AND metadata->>'data_subject_id' = $1",
            subject,
        )
    finally:
        await conn.close()
    assert sorted((r["tenant"], r["actor"]) for r in logged) == [(ORG, CALLER), (ORG, ORG)]


async def test_the_door_is_shut_again_within_the_same_transaction(
    product_dsn: str,  # noqa: F811
    subject: str,
) -> None:
    """After counting, the role sees what it saw before: nothing another actor stored for the organization."""
    conn = await asyncpg.connect(product_dsn)
    visible = "SELECT count(*) FROM packet_store WHERE data_subject_id = $1 AND actor_tenant = $2"
    try:
        async with conn.transaction():
            await conn.fetchval("SELECT set_config('app.current_tenant', $1, true)", ORG)
            assert await conn.fetchval(visible, subject, CALLER) == 0
            assert await conn.fetchval("SELECT gdpr_count_subject($1, $2)", subject, ORG) == 2
            assert await conn.fetchval(visible, subject, CALLER) == 0
    finally:
        await conn.close()


async def test_outside_an_erasure_the_role_deletes_no_more_than_before(
    product_dsn: str,  # noqa: F811
    subject: str,
) -> None:
    """A bare DELETE is held by the delete policies alone: it takes the session actor's rows and no other."""
    conn = await asyncpg.connect(product_dsn)
    try:
        transaction = conn.transaction()
        await transaction.start()
        await conn.fetchval("SELECT set_config('app.current_tenant', $1, true)", CALLER)
        own = await conn.fetchval("SELECT count(*) FROM packet_store WHERE actor_tenant = $1", CALLER)
        status = await conn.execute("DELETE FROM packet_store")
        assert int(status.removeprefix("DELETE ")) == own
        await transaction.rollback()
    finally:
        await conn.close()


@pytest.mark.parametrize("organization", ["", None])
async def test_no_organization_is_refused_by_the_database_too(
    packet_db: str,  # noqa: F811
    organization: str | None,
) -> None:
    conn = await asyncpg.connect(packet_db)
    try:
        with pytest.raises(asyncpg.RaiseError):
            await conn.fetchval("SELECT gdpr_count_subject('s', $1)", organization)
        with pytest.raises(asyncpg.RaiseError):
            await conn.fetchval("SELECT gdpr_erase_subject('s', 'x', $1)", organization)
    finally:
        await conn.close()
