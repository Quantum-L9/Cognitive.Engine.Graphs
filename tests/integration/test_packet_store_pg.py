"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, audit]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_packet_store_pg.py
PacketStore.persist against a real PostgreSQL with the shipped
engine/packet/packet_store.sql applied.

Requires ``PACKET_STORE_TEST_DSN``: a superuser DSN for a PostgreSQL 16
server, e.g. ``postgresql://postgres@127.0.0.1:5432/postgres``. Each test
module creates a throw-away database, applies the DDL, and drops it again.
The repository has no PostgreSQL test fixture (the testcontainers extra is
neo4j only), so without that variable the module is skipped, the same way
the Neo4j fixture skips without ``NEO4J_TEST_URI`` (R4-DEC-05 decides whether
a PostgreSQL container joins CI).

Scenarios:
  A. (RG-102) Two requests with identical payloads from one tenant: both
     pairs stored.
  B. (RG-102) The same pair persisted twice: hop_trace keeps one row per hop.
  D. (RG-105) Connected as a login role in l9_product (RLS enforced): persist
     succeeds, and a row whose actor_tenant differs from the session tenant
     is still rejected.
  C. (RG-109, RU-081) record_outcome() for a persisted match request returns
     True as the owner and as an l9_product member; the l9_product UPDATE
     grant covers outcome_jsonb only, and another tenant's row is not updated.
  F. (RU-066 follow-up, PR #352 review) PIIHandler.erase_subject erases the
     requesting tenant's packets for a subject id and nothing of another
     tenant's that reuses the id, as the owner and as an l9_product member;
     the dry-run packet count has the same scope; through handle_admin the
     erasure's PII_ERASURE audit row is durable before any delete.
  E. (RG-107, RU-080) packet_store.sql applied a second time to a populated
     database exits cleanly and keeps every row, foreign key and policy.
  G. (RU-078) A packet stored under the legacy payload_hash key, re-delivered
     with the flag on: skipped, and the new response is stored.
  H. get_match_response() returns CEG's own stored response to a persisted
     match by the query_id in its body, as the owner and as an l9_product
     member; never another tenant's row, even one RLS lets that tenant see;
     None for two responses carrying one query_id. The insert trigger derives
     match_query_id from the envelope alone, and under RLS the lookup is an
     index condition on idx_ps_match_query. A database that predates the
     column answers None until the DDL is re-applied, then finds new matches.
  I. A Gate-routed match: the request's lineage parent is a Gate packet CEG
     never stores. The pair is persisted without that lineage_graph edge,
     packet_store.parent_ids keeps the foreign id, the response keeps its edge
     to the stored request and get_match_response() finds it, as the owner and
     as an l9_product member.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.packet.chassis_contract import deflate_egress, inflate_ingress

asyncpg = pytest.importorskip("asyncpg")

_ADMIN_DSN = os.getenv("PACKET_STORE_TEST_DSN")
_DDL = (Path(__file__).resolve().parents[2] / "engine" / "packet" / "packet_store.sql").read_text()

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]


def _with_database(dsn: str, database: str) -> str:
    parts = urlsplit(dsn)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment))


def _with_user(dsn: str, user: str, password: str) -> str:
    parts = urlsplit(dsn)
    host = parts.hostname or ""
    netloc = f"{user}:{password}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


async def _execute_quoted(conn: Any, template: str, *args: str) -> None:
    """Run a utility statement whose identifiers and literals PostgreSQL itself quotes.

    CREATE/DROP DATABASE, CREATE ROLE and DROP OWNED take no bind parameters, so the
    statement is built server-side by ``format()`` (``%I`` quotes an identifier,
    ``%L`` a literal) from bound arguments, never by Python string formatting.
    """
    statement = await conn.fetchval("SELECT format($1, VARIADIC $2::text[])", template, list(args))
    await conn.execute(statement)


@pytest.fixture(scope="module")
async def packet_db() -> AsyncIterator[str]:
    """Create a fresh database with packet_store.sql applied; yield its owner DSN."""
    assert _ADMIN_DSN is not None
    name = f"ceg_packet_store_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(_ADMIN_DSN)
    try:
        await _execute_quoted(admin, "CREATE DATABASE %I", name)
    finally:
        await admin.close()
    dsn = _with_database(_ADMIN_DSN, name)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(_DDL)
    finally:
        await conn.close()
    yield dsn
    admin = await asyncpg.connect(_ADMIN_DSN)
    try:
        await _execute_quoted(admin, "DROP DATABASE IF EXISTS %I WITH (FORCE)", name)
    finally:
        await admin.close()


async def _store_for(monkeypatch: pytest.MonkeyPatch, dsn: str) -> AsyncIterator[ps_mod.PacketStore]:
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    monkeypatch.setattr(settings, "packet_store_dsn", dsn)
    monkeypatch.setattr(settings, "packet_store_pool_min", 1)
    monkeypatch.setattr(settings, "packet_store_pool_max", 2)
    manager = ps_mod._PoolManager()
    monkeypatch.setattr(ps_mod, "_pool_manager", manager)
    try:
        yield ps_mod.PacketStore()
    finally:
        await manager.close()


@pytest.fixture
async def owner_store(monkeypatch: pytest.MonkeyPatch, packet_db: str) -> AsyncIterator[ps_mod.PacketStore]:
    """PacketStore connected as the database owner (RLS not enforced)."""
    async for store in _store_for(monkeypatch, packet_db):
        yield store


def _pair(payload: dict[str, Any], tenant: str, trace_id: str) -> tuple[Any, Any]:
    request = inflate_ingress(action="match", payload=payload, tenant=tenant, trace_id=trace_id)
    response = deflate_egress(
        request=request,
        engine_data={"ok": True},
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    return request, response


async def _count(dsn: str, sql: str, *args: Any) -> int:
    conn = await asyncpg.connect(dsn)
    try:
        return int(await conn.fetchval(sql, *args))
    finally:
        await conn.close()


async def test_identical_payload_pairs_are_all_stored(owner_store: ps_mod.PacketStore, packet_db: str) -> None:
    """Scenario A: before RU-078 pair 2 raised ForeignKeyViolation and rolled back."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req1, resp1 = _pair({"query": {"x": 1}}, tenant, "tr-a1")
    req2, resp2 = _pair({"query": {"x": 1}}, tenant, "tr-a2")

    await owner_store.persist(req1, resp1)
    await owner_store.persist(req2, resp2)

    assert await _count(packet_db, "SELECT count(*) FROM packet_store WHERE actor_tenant = $1", tenant) == 4
    assert (
        await _count(
            packet_db,
            "SELECT count(*) FROM lineage_graph WHERE child_id = ANY($1::uuid[])",
            [str(resp1.header.packet_id), str(resp2.header.packet_id)],
        )
        == 2
    )


async def test_repersisted_pair_keeps_one_hop_row_per_hop(owner_store: ps_mod.PacketStore, packet_db: str) -> None:
    """Scenario B: before RU-078 hop_trace held 2 rows for a packet carrying 1 hop."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, resp = _pair({"query": {"x": 2}}, tenant, "tr-b")

    await owner_store.persist(req, resp)
    await owner_store.persist(req, resp)

    for packet in (req, resp):
        rows = await _count(
            packet_db, "SELECT count(*) FROM hop_trace WHERE packet_id = $1::uuid", str(packet.header.packet_id)
        )
        assert rows == len(packet.hop_trace)
    assert await _count(packet_db, "SELECT count(*) FROM packet_store WHERE actor_tenant = $1", tenant) == 2


@pytest.fixture(scope="module")
async def product_dsn(packet_db: str) -> AsyncIterator[str]:
    """A LOGIN role that is a member of l9_product, the DDL's RLS-enforced role."""
    role = f"ceg_app_{uuid.uuid4().hex[:10]}"
    password = uuid.uuid4().hex
    conn = await asyncpg.connect(packet_db)
    try:
        await _execute_quoted(conn, "CREATE ROLE %I LOGIN PASSWORD %L IN ROLE l9_product", role, password)
    finally:
        await conn.close()
    yield _with_user(packet_db, role, password)
    conn = await asyncpg.connect(packet_db)
    try:
        await _execute_quoted(conn, "DROP OWNED BY %I", role)
        await _execute_quoted(conn, "DROP ROLE IF EXISTS %I", role)
    finally:
        await conn.close()


@pytest.fixture
async def product_store(monkeypatch: pytest.MonkeyPatch, product_dsn: str) -> AsyncIterator[ps_mod.PacketStore]:
    """PacketStore connected as an l9_product member (RLS enforced)."""
    async for store in _store_for(monkeypatch, product_dsn):
        yield store


async def test_persist_as_l9_product_member(product_store: ps_mod.PacketStore, packet_db: str) -> None:
    """Scenario D: before RU-079 this raised InsufficientPrivilegeError (RLS)."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, resp = _pair({"query": {"x": 3}}, tenant, "tr-d")

    await product_store.persist(req, resp)

    assert await _count(packet_db, "SELECT count(*) FROM packet_store WHERE actor_tenant = $1", tenant) == 2
    assert (
        await _count(packet_db, "SELECT count(*) FROM hop_trace WHERE packet_id = $1::uuid", str(resp.header.packet_id))
        == 1
    )


async def test_l9_product_cannot_write_another_tenants_row(product_dsn: str) -> None:
    """The session tenant still bounds what an l9_product connection may insert."""
    req, _resp = _pair({"query": {"x": 4}}, "tenant-other", "tr-d2")
    row = ps_mod._extract_packet_row(req)
    conn = await asyncpg.connect(product_dsn)
    try:
        async with conn.transaction():
            await conn.fetchval(ps_mod._SET_TENANT_SQL, "tenant-session")
            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
                await conn.execute(ps_mod._INSERT_PACKET_SQL, *row)
    finally:
        await conn.close()


async def _fresh_database() -> tuple[str, str]:
    assert _ADMIN_DSN is not None
    name = f"ceg_packet_store_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(_ADMIN_DSN)
    try:
        await _execute_quoted(admin, "CREATE DATABASE %I", name)
    finally:
        await admin.close()
    return name, _with_database(_ADMIN_DSN, name)


async def _drop_database(name: str) -> None:
    assert _ADMIN_DSN is not None
    admin = await asyncpg.connect(_ADMIN_DSN)
    try:
        await _execute_quoted(admin, "DROP DATABASE IF EXISTS %I WITH (FORCE)", name)
    finally:
        await admin.close()


async def test_reapplying_ddl_preserves_rows() -> None:
    """Scenario E: before RU-080 the second apply dropped packet_store and
    packet_audit_log, then aborted with 'relation "hop_trace" already exists'."""
    name, dsn = await _fresh_database()
    try:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(_DDL)
            await conn.execute(
                "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant,"
                " originator_tenant, envelope, content_hash, trace_id)"
                " VALUES ('request', 'match', 'n', 'acme', 'acme', '{}', 'h-reapply', 't-reapply')"
            )
            await conn.execute(
                "INSERT INTO packet_audit_log (packet_id, action, actor, tenant)"
                " SELECT packet_id, 'INSERT', 'n', 'acme' FROM packet_store"
            )
            await conn.execute(
                "INSERT INTO hop_trace (packet_id, node_id, action, entered_at, seq)"
                " SELECT packet_id, 'n', 'match', now(), 1 FROM packet_store"
            )
            before = {
                "fks": await conn.fetchval("SELECT count(*) FROM pg_constraint WHERE contype = 'f'"),
                "policies": await conn.fetchval("SELECT count(*) FROM pg_policies"),
            }

            await conn.execute(_DDL)

            for count_sql in (
                "SELECT count(*) FROM packet_store",
                "SELECT count(*) FROM packet_audit_log",
                "SELECT count(*) FROM hop_trace",
            ):
                assert await conn.fetchval(count_sql) == 1, count_sql
            assert await conn.fetchval("SELECT count(*) FROM pg_constraint WHERE contype = 'f'") == before["fks"]
            assert await conn.fetchval("SELECT count(*) FROM pg_policies") == before["policies"]
        finally:
            await conn.close()
    finally:
        await _drop_database(name)


async def _record(store: ps_mod.PacketStore, packet_id: str, tenant: str) -> bool:
    return await store.record_outcome(
        match_packet_id=packet_id,
        tenant=tenant,
        outcome_id=f"out-{uuid.uuid4().hex[:8]}",
        outcome="success",
        match_id="m-1",
        candidate_id="c-1",
        value=1.0,
        feedback_metadata=None,
    )


async def _outcome_of(dsn: str, packet_id: str) -> Any:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval("SELECT outcome_jsonb FROM packet_store WHERE packet_id = $1::uuid", packet_id)
    finally:
        await conn.close()


async def test_record_outcome_as_owner(owner_store: ps_mod.PacketStore, packet_db: str) -> None:
    """Scenario C: before RU-081 the UPDATE failed ('column "outcome_jsonb" ... does not exist')."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, resp = _pair({"query": {"x": 5}}, tenant, "tr-c1")
    await owner_store.persist(req, resp)
    packet_id = str(req.header.packet_id)

    assert await _record(owner_store, packet_id, tenant) is True
    assert await _outcome_of(packet_db, packet_id) is not None


async def test_record_outcome_as_l9_product_member(product_store: ps_mod.PacketStore, packet_db: str) -> None:
    """Scenario C as the RLS-enforced role: needs the column grant and the UPDATE policy."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, resp = _pair({"query": {"x": 6}}, tenant, "tr-c2")
    await product_store.persist(req, resp)
    packet_id = str(req.header.packet_id)

    assert await _record(product_store, packet_id, tenant) is True
    assert await _outcome_of(packet_db, packet_id) is not None
    # Another tenant cannot annotate this row (WHERE actor_tenant + RLS).
    assert await _record(product_store, packet_id, "tenant-other") is False


async def test_l9_product_cannot_update_other_packet_columns(product_dsn: str, packet_db: str) -> None:
    """The column-level grant keeps the envelope and every other column immutable."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, _resp = _pair({"query": {"x": 7}}, tenant, "tr-c3")
    conn = await asyncpg.connect(packet_db)
    try:
        await conn.execute(ps_mod._INSERT_PACKET_SQL, *ps_mod._extract_packet_row(req))
    finally:
        await conn.close()
    conn = await asyncpg.connect(product_dsn)
    try:
        async with conn.transaction():
            await conn.fetchval(ps_mod._SET_TENANT_SQL, tenant)
            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
                await conn.execute(
                    "UPDATE packet_store SET envelope = '{}'::jsonb WHERE packet_id = $1::uuid",
                    str(req.header.packet_id),
                )
    finally:
        await conn.close()


async def _seed_subject_packets(dsn: str, subject: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        for tenant in ("tenant-gdpr-a", "tenant-gdpr-b"):
            await conn.execute(
                "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant, org_id,"
                " originator_tenant, envelope, content_hash, trace_id, data_subject_id)"
                " VALUES ('request', 'match', 'n', $1, $1, $1, '{}', $2, 't-gdpr', $3)",
                tenant,
                f"h-{tenant}-{subject}",
                subject,
            )
    finally:
        await conn.close()


async def _tenants_with_subject(dsn: str, subject: str) -> list[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT actor_tenant FROM packet_store WHERE data_subject_id = $1 ORDER BY actor_tenant", subject
        )
        return [r["actor_tenant"] for r in rows]
    finally:
        await conn.close()


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_gdpr_erase_is_tenant_scoped(role: str, packet_db: str, product_dsn: str) -> None:
    """Scenario F: before the fix the owner call deleted both tenants' packets
    (returned 2) and the l9_product call saw no row (returned 0)."""
    from engine.compliance.pii import PIIHandler

    subject = f"subj-{uuid.uuid4().hex[:8]}"
    await _seed_subject_packets(packet_db, subject)
    pool = await asyncpg.create_pool(packet_db if role == "owner" else product_dsn, min_size=1, max_size=1)
    try:
        summary = await PIIHandler().erase_subject(
            subject, db_pool=pool, tenant="tenant-gdpr-a", performed_by="tenant-gdpr-a"
        )
    finally:
        await pool.close()

    assert summary["packets_deleted"] == 1
    assert await _tenants_with_subject(packet_db, subject) == ["tenant-gdpr-b"]
    assert (
        await _count(
            packet_db,
            "SELECT count(*) FROM packet_audit_log WHERE action = 'GDPR_DELETE' AND metadata->>'data_subject_id' = $1",
            subject,
        )
        == 1
    )


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_gdpr_dry_run_counts_only_the_requesting_tenants_packets(
    role: str, packet_db: str, product_dsn: str
) -> None:
    """Scenario F (dry run): the packet count covers exactly the rows the live
    erasure would delete — tenant A's, not tenant B's for the same subject id,
    and not 0 under the RLS-enforced role."""
    from engine.compliance.pii import PIIHandler

    subject = f"subj-{uuid.uuid4().hex[:8]}"
    await _seed_subject_packets(packet_db, subject)
    pool = await asyncpg.create_pool(packet_db if role == "owner" else product_dsn, min_size=1, max_size=1)
    try:
        count = await PIIHandler().count_subject_packets(subject, pool, tenant="tenant-gdpr-a")
    finally:
        await pool.close()

    assert count == 1
    assert await _tenants_with_subject(packet_db, subject) == ["tenant-gdpr-a", "tenant-gdpr-b"]


def _erasure_spec(tenant: str) -> Any:
    from unittest.mock import MagicMock

    from engine.config.schema import ComplianceSpec

    spec = MagicMock()
    spec.domain.id = tenant
    spec.compliance = ComplianceSpec()
    return spec


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_gdpr_admin_erase_is_tenant_scoped_and_audited_before_delete(
    role: str, packet_db: str, product_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario F end to end through handle_admin: tenant A's erase of a subject
    id that tenant B reuses deletes only tenant A's packet, and the domain's
    PII_ERASURE entry is durable in packet_audit_log by the time a delete runs
    (asserted at the graph step; the unit suite asserts it precedes the packet
    step too)."""
    from unittest.mock import AsyncMock, MagicMock

    from engine.handlers import handle_admin, init_dependencies
    from engine.state import get_state

    subject = f"subj-{uuid.uuid4().hex[:8]}"
    tenant = "tenant-gdpr-a"
    await _seed_subject_packets(packet_db, subject)

    audit_rows_at_delete: list[int] = []

    async def execute_query(cypher: str, parameters: Any = None, database: Any = None) -> list[dict[str, int]]:
        audit_rows_at_delete.append(
            await _count(
                packet_db,
                "SELECT count(*) FROM packet_audit_log WHERE action = 'pii_erasure' AND data_subject_id = $1",
                subject,
            )
        )
        return [{"deleted": 0}]

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=execute_query)
    loader = MagicMock()
    loader.load_domain.return_value = _erasure_spec(tenant)
    monkeypatch.setattr(settings, "gdpr_erasure_enabled", True)
    monkeypatch.setattr(settings, "gdpr_dry_run", False)
    monkeypatch.setattr(settings, "packet_store_enabled", True)
    audit_pool = await asyncpg.create_pool(packet_db, min_size=1, max_size=1)
    init_dependencies(driver, loader, db_pool=audit_pool)
    get_state().compliance_engines.pop(tenant, None)
    try:
        # the PacketStore pool (get_packet_store().get_pool()) connects as `role`
        async for _store in _store_for(monkeypatch, packet_db if role == "owner" else product_dsn):
            result = await handle_admin(
                tenant, {"subaction": "erase_subject", "data_subject_id": subject, "domain_id": tenant}
            )
    finally:
        get_state().compliance_engines.pop(tenant, None)
        get_state()._db_pool = None
        await audit_pool.close()

    assert result["status"] == "erased"
    assert result["summary"]["packets_deleted"] == 1
    assert await _tenants_with_subject(packet_db, subject) == ["tenant-gdpr-b"]
    # the graph step (after the packet step) already saw the durable entry
    assert audit_rows_at_delete == [1]


async def test_redelivered_legacy_packet_is_skipped(
    owner_store: ps_mod.PacketStore, packet_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario G: a row written before RU-078 carries payload_hash in content_hash.

    Re-delivering that packet with the flag on hashes it by transport_hash, so
    (content_hash, actor_tenant) does not match. Before the fix the INSERT then
    hit the packet_id primary key and the whole new pair rolled back.
    """
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    req, resp1 = _pair({"query": {"x": 5}}, tenant, "tr-e")
    monkeypatch.setattr(settings, "packet_store_packet_identity_dedup_enabled", False)
    await owner_store.persist(req, resp1)
    stored_hash = await _count_text(
        packet_db, "SELECT content_hash FROM packet_store WHERE packet_id = $1::uuid", str(req.header.packet_id)
    )
    assert stored_hash == req.security.payload_hash  # precondition: legacy key

    monkeypatch.setattr(settings, "packet_store_packet_identity_dedup_enabled", True)
    resp2 = deflate_egress(
        request=req,
        engine_data={"ok": True, "retry": 1},
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    await owner_store.persist(req, resp2)

    assert await _count(packet_db, "SELECT count(*) FROM packet_store WHERE actor_tenant = $1", tenant) == 3
    assert await _count(
        packet_db, "SELECT count(*) FROM hop_trace WHERE packet_id = $1::uuid", str(req.header.packet_id)
    ) == len(req.hop_trace)
    assert (
        await _count(
            packet_db,
            "SELECT count(*) FROM lineage_graph WHERE parent_id = $1::uuid AND child_id = $2::uuid",
            str(req.header.packet_id),
            str(resp2.header.packet_id),
        )
        == 1
    )


async def _count_text(dsn: str, sql: str, *args: Any) -> str:
    conn = await asyncpg.connect(dsn)
    try:
        return str(await conn.fetchval(sql, *args))
    finally:
        await conn.close()


def _match_body(query_id: str) -> dict[str, Any]:
    return {
        "status": "success",
        "query_id": query_id,
        "match_direction": "window_to_depot",
        "total_candidates": 2,
        "candidates": [
            {"candidate": {"depot_id": "depot-1"}, "score": 0.9, "dimension_scores": {"geo": 0.8, "capacity": 1.0}},
            {"candidate": {"depot_id": "depot-2"}, "score": 0.4, "dimension_scores": {"geo": 0.1, "capacity": 0.7}},
        ],
        "scoring_meta": {"weights_used": {"geo": 0.6, "capacity": 0.4}, "normalization_applied": False},
    }


def _gate_routed_match_pair(tenant: str, query_id: str, trace_id: str) -> tuple[Any, Any, Any]:
    """The Gate-side parent, the request Gate derives from it, and CEG's response."""
    client_request = inflate_ingress(
        action="match", payload={"query": {"x": trace_id}}, tenant=tenant, trace_id=trace_id
    )
    request = client_request.derive(source_node="gate", destination_node="graph", reply_to="gate")
    response = deflate_egress(
        request=request,
        engine_data=_match_body(query_id),
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    return client_request, request, response


def _query_id() -> str:
    return f"q_{uuid.uuid4().hex[:12]}"  # the expression handle_match mints


def _match_pair(tenant: str, query_id: str, trace_id: str) -> tuple[Any, Any]:
    request = inflate_ingress(action="match", payload={"query": {"x": trace_id}}, tenant=tenant, trace_id=trace_id)
    response = deflate_egress(
        request=request,
        engine_data=_match_body(query_id),
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    return request, response


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_get_match_response_round_trip(
    role: str, packet_db: str, product_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario H: the stored response is found by the query_id in its own body."""
    from engine.feedback.match_scoring_context import scoring_context_for_candidate

    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    request, response = _match_pair(tenant, query_id, "tr-h1")
    async for store in _store_for(monkeypatch, packet_db if role == "owner" else product_dsn):
        await store.persist(request, response)

        recorded = await store.get_match_response(tenant, query_id)
        absent = await store.get_match_response(tenant, _query_id())

    assert recorded is not None
    # The row is the response CEG stored, not the request and not a wire packet id.
    assert recorded.packet_id == str(response.header.packet_id)
    assert recorded.created_at == response.header.created_at
    assert recorded.data == _match_body(query_id)
    assert absent is None
    context = scoring_context_for_candidate(recorded, "depot-2", id_properties=["depot_id"])
    assert context is not None
    assert context.dimension_scores == {"geo": 0.1, "capacity": 0.7}
    assert (context.candidate_rank, context.candidate_count) == (2, 2)
    assert context.match_packet_id == str(response.header.packet_id)


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_gate_routed_match_is_stored_without_its_foreign_lineage_edge(
    role: str, packet_db: str, product_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario I: this raised ForeignKeyViolationError (lineage_graph_parent_id_fkey),
    which rolled back the pair, so no Gate-routed match was ever stored."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    gate_parent, request, response = _gate_routed_match_pair(tenant, query_id, "tr-i1")
    assert request.lineage.parent_id == gate_parent.header.packet_id  # precondition
    async for store in _store_for(monkeypatch, packet_db if role == "owner" else product_dsn):
        await store.persist(request, response)
        recorded = await store.get_match_response(tenant, query_id)

    assert recorded is not None
    assert recorded.packet_id == str(response.header.packet_id)
    assert recorded.data == _match_body(query_id)

    conn = await asyncpg.connect(packet_db)
    try:
        packets = await conn.fetch("SELECT packet_id, parent_ids FROM packet_store WHERE actor_tenant = $1", tenant)
        edges = await conn.fetch(
            "SELECT parent_id, child_id FROM lineage_graph WHERE child_id = ANY($1::uuid[])",
            [str(request.header.packet_id), str(response.header.packet_id)],
        )
    finally:
        await conn.close()
    # Both packets are stored, each naming its parent; the Gate packet is not stubbed in.
    assert {str(row["packet_id"]): [str(p) for p in row["parent_ids"]] for row in packets} == {
        str(request.header.packet_id): [str(gate_parent.header.packet_id)],
        str(response.header.packet_id): [str(request.header.packet_id)],
    }
    # Only the locally stored parent gets an edge.
    assert [(str(e["parent_id"]), str(e["child_id"])) for e in edges] == [
        (str(request.header.packet_id), str(response.header.packet_id))
    ]


async def test_get_match_response_never_returns_another_tenants_row(
    product_store: ps_mod.PacketStore, packet_db: str
) -> None:
    """Scenario H as the RLS-enforced role: tenant B cannot read tenant A's match."""
    tenant_a, tenant_b = f"tenant-a-{uuid.uuid4().hex[:8]}", f"tenant-b-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    request, response = _match_pair(tenant_a, query_id, "tr-h2")
    await product_store.persist(request, response)

    assert await product_store.get_match_response(tenant_b, query_id) is None
    assert await product_store.get_match_response(tenant_a, query_id) is not None

    # A row RLS shows tenant B (it is the originator) is still tenant A's match:
    # the lookup is scoped to actor and organization, not to what the session may see.
    shared_query_id = _query_id()
    conn = await asyncpg.connect(packet_db)
    try:
        await conn.execute(
            "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant,"
            " org_id, originator_tenant, on_behalf_of, envelope, content_hash, trace_id)"
            " VALUES ('response', 'match', 'n', $1, $1, $2, $2, $3::jsonb, $4, 't-h2')",
            tenant_a,
            tenant_b,
            json.dumps({"payload": {"data": _match_body(shared_query_id)}}),
            f"h-{shared_query_id}",
        )
    finally:
        await conn.close()
    assert await product_store.get_match_response(tenant_b, shared_query_id) is None
    assert await product_store.get_match_response(tenant_a, shared_query_id) is not None


@pytest.mark.parametrize("role", ["owner", "l9_product"])
async def test_get_match_response_refuses_duplicates(
    role: str, packet_db: str, product_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario H: two stored responses carry one query_id; neither is chosen."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    async for store in _store_for(monkeypatch, packet_db if role == "owner" else product_dsn):
        await store.persist(*_match_pair(tenant, query_id, "tr-h3a"))
        assert await store.get_match_response(tenant, query_id) is not None
        await store.persist(*_match_pair(tenant, query_id, "tr-h3b"))

        assert await store.get_match_response(tenant, query_id) is None

    assert (
        await _count(
            packet_db,
            "SELECT count(*) FROM packet_store WHERE actor_tenant = $1 AND match_query_id = $2",
            tenant,
            query_id,
        )
        == 2
    )


async def test_match_query_id_is_derived_from_the_envelope_only(packet_db: str) -> None:
    """Scenario H: the trigger sets the column; an INSERT cannot choose its value."""
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    cases = [
        # (packet_type, action, envelope data, expected match_query_id)
        ("response", "match", {"query_id": query_id}, query_id),
        ("request", "match", {"query_id": query_id}, None),
        ("response", "sync", {"query_id": query_id}, None),
        ("response", "match", {"error": "handler_failed"}, None),
        ("response", "match", {"query_id": "q_0123456789AB"}, None),
        ("response", "match", {"query_id": "x" * 5000}, None),
        ("response", "match", {"query_id": 12}, None),
        ("response", "match", [query_id], None),
    ]
    conn = await asyncpg.connect(packet_db)
    try:
        for index, (packet_type, action, data, expected) in enumerate(cases):
            content_hash = f"h-{tenant}-{index}"
            await conn.execute(
                "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant, originator_tenant,"
                " envelope, content_hash, trace_id, match_query_id)"
                " VALUES ($1, $2, 'n', $3, $3, $4::jsonb, $5, 't-h4', 'q_ffffffffffff')",
                packet_type,
                action,
                tenant,
                json.dumps({"payload": {"data": data}}),
                content_hash,
            )
            stored = await conn.fetchval(
                "SELECT match_query_id FROM packet_store WHERE content_hash = $1", content_hash
            )
            assert stored == expected, (packet_type, action, data)
    finally:
        await conn.close()


async def test_match_lookup_is_an_index_condition_under_rls(
    product_store: ps_mod.PacketStore, product_dsn: str
) -> None:
    """Scenario H: as l9_product both lookup columns are index conditions on idx_ps_match_query.

    Under RLS a clause is an index condition only when its operator is leakproof;
    that is why the lookup is a column equality and not a predicate on the
    envelope. Sequential scans are disabled so the plan shows what the role may
    use, not what a near-empty table makes cheapest.
    """
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    query_id = _query_id()
    await product_store.persist(*_match_pair(tenant, query_id, "tr-h5"))
    conn = await asyncpg.connect(product_dsn)
    try:
        async with conn.transaction():
            await conn.fetchval(ps_mod._SET_TENANT_SQL, tenant)
            await conn.execute("SET LOCAL enable_seqscan = off")
            await conn.execute("SET LOCAL enable_bitmapscan = off")
            plan_rows = await conn.fetch(
                "EXPLAIN (COSTS OFF) " + ps_mod._SELECT_MATCH_RESPONSE_SQL, tenant, query_id, tenant
            )
    finally:
        await conn.close()
    plan = "\n".join(row[0] for row in plan_rows)

    assert "Index Scan using idx_ps_match_query" in plan, plan
    index_cond = next(line for line in plan.splitlines() if "Index Cond:" in line)
    assert "actor_tenant = " in index_cond
    assert "match_query_id = " in index_cond


async def test_database_without_the_column_answers_none_until_ddl_is_reapplied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario H on a database that predates match_query_id.

    Before the re-apply the SELECT fails (undefined column) and the read answers
    None instead of raising. After it, the legacy row stays unindexed (NULL, not
    found) and a newly persisted match is found.
    """
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    legacy_query_id, new_query_id = _query_id(), _query_id()
    name, dsn = await _fresh_database()
    try:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(_DDL)
            await conn.execute("DROP TRIGGER packet_store_match_query_id ON packet_store")
            await conn.execute("DROP INDEX idx_ps_match_query")
            await conn.execute("ALTER TABLE packet_store DROP COLUMN match_query_id")
        finally:
            await conn.close()
        async for store in _store_for(monkeypatch, dsn):
            await store.persist(*_match_pair(tenant, legacy_query_id, "tr-h6a"))
            assert await store.get_match_response(tenant, legacy_query_id) is None

        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(_DDL)
        finally:
            await conn.close()
        async for store in _store_for(monkeypatch, dsn):
            await store.persist(*_match_pair(tenant, new_query_id, "tr-h6b"))
            assert await store.get_match_response(tenant, legacy_query_id) is None
            assert await store.get_match_response(tenant, new_query_id) is not None
        assert await _count(dsn, "SELECT count(*) FROM packet_store WHERE actor_tenant = $1", tenant) == 4
    finally:
        await _drop_database(name)
