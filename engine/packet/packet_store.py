"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [packet]
tags: [packet, audit, persistence]
owner: engine-team
status: active
--- /L9_META ---

engine/packet/packet_store.py
PacketStore — async persistence layer for TransportPacket audit trail
plus outcome_jsonb feedback-loop linkage (column, column-level UPDATE grant
and tenant UPDATE policy declared in packet_store.sql; RU-081).
Writes immutable request/response pairs to the packet_store PostgreSQL
schema defined in engine/packet/packet_store.sql.

Uses constellation_node_sdk.TransportPacket as the canonical wire format.

New in this version:
  PacketStore.record_outcome(...)
    -- Writes outcome_jsonb to an existing packet_store row, linking a
       the domain's outcome node (Neo4j) back to the TransportPacket that
       triggered the match. Called from handle_outcomes() when both
       PACKET_STORE_ENABLED=true and settings.outcome_persistence_enabled=True.
    -- Non-fatal: degrades gracefully on any DB error (log warning, return False).
  PacketStore.get_match_response(tenant, query_id)
    -- The one packet read: CEG's own audited response to one match, found by the
       ``query_id`` the engine returned from it (the ``match_id`` an outcome
       cites). The packet id a consumer holds is never a row here, so the
       lookup keys on ``match_query_id``, the column the DDL's insert trigger
       derives from the stored response body. Tenant-scoped; returns None
       instead of raising or guessing.

Configuration (PERSIST-01: read through ``engine.config.settings.Settings``,
the settings SSOT, under the same environment variable names as before):
  - PACKET_STORE_ENABLED  -> settings.packet_store_enabled   (default False)
  - PACKET_STORE_DSN      -> settings.packet_store_dsn       (PostgreSQL DSN,
    shape "postgresql://<user>:<password>@<host>:5432/<db>"; required when enabled)
  - PACKET_STORE_POOL_MIN -> settings.packet_store_pool_min  (default 2)
  - PACKET_STORE_POOL_MAX -> settings.packet_store_pool_max  (default 10)
Production activation prerequisites are in docs/FEATURE_GATES.md §7.

Storing never costs an answer: each access on the request path ends after
``_ACCESS_LIMIT_S``, see ``PacketStore._access``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel, ConfigDict

from engine.config.settings import settings
from engine.graph.circuit_breaker import CircuitBreaker, CircuitOpenError
from engine.packet.actor_context import current_packet_actor

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from constellation_node_sdk import TransportPacket

logger = logging.getLogger(__name__)

# A request waits for the store, inside the limit the SDK gives the whole handler. So one access
# gets this long in all: pool creation, connecting, waiting for a connection and every statement.
_ACCESS_LIMIT_S = 2.0
# After an access that found the store unreachable, the next ones are given up at once for this long;
# then one access tries again.
_RETRY_PAUSE_S = 10.0

# Resolved once at import, as the os.environ read before it was. Kept as a
# module attribute because it is the seam tests use to enable the store.
_PACKET_STORE_ENABLED: bool = settings.packet_store_enabled

# ── SQL ──────────────────────────────────────────────────────

_INSERT_PACKET_VALUES_SQL = """
    INSERT INTO packet_store (
        packet_id, packet_type, action, schema_version,
        source_node, destination_node, reply_to,
        actor_tenant, on_behalf_of, originator_tenant, org_id, user_id,
        envelope,
        content_hash, hash_algorithm, signature, signing_key_id,
        classification, encryption_status,
        trace_id, span_id, correlation_id, created_at, ingested_at,
        parent_ids, root_id, generation, derivation_type,
        intent, compliance_tags, retention_days, redaction_applied,
        audit_required, data_subject_id,
        tags, ttl
    ) VALUES (
        $1, $2, $3, $4,
        $5, $6, $7,
        $8, $9, $10, $11, $12,
        $13,
        $14, $15, $16, $17,
        $18, $19,
        $20, $21, $22, $23, $24,
        $25, $26, $27, $28,
        $29, $30, $31, $32,
        $33, $34,
        $35, $36
    )
"""

# Legacy key (flag off): skip a packet whose (content_hash, actor_tenant) is stored.
_INSERT_PACKET_SQL = _INSERT_PACKET_VALUES_SQL + "    ON CONFLICT (content_hash, actor_tenant) DO NOTHING\n"

# Packet-identity key (packet_store_packet_identity_dedup_enabled): skip a packet
# whose packet_id is stored. transport_hash covers header.packet_id, so every
# (content_hash, actor_tenant) conflict of a transport_hash row is also a
# packet_id conflict; keying on packet_id additionally skips a re-delivery of a
# row written under the legacy key, whose content_hash is the payload_hash and
# which would otherwise raise on packet_store_pkey and roll back the pair.
_INSERT_PACKET_IDENTITY_SQL = _INSERT_PACKET_VALUES_SQL + "    ON CONFLICT (packet_id) DO NOTHING\n"

# lineage_graph.parent_id references packet_store, and a Gate-routed request's
# parent is Gate's own packet, which CEG never stores. The edge is written only
# when the parent is stored; packet_store.parent_ids records the id either way.
_INSERT_LINEAGE_SQL = """
    INSERT INTO lineage_graph (parent_id, child_id, generation, derivation_type, created_at)
    SELECT $1::uuid, $2::uuid, $3::int, $4::text, $5::timestamptz
    WHERE EXISTS (SELECT 1 FROM packet_store WHERE packet_id = $1::uuid)
    ON CONFLICT (parent_id, child_id) DO NOTHING
"""

_INSERT_HOP_SQL = """
    INSERT INTO hop_trace (packet_id, node_id, action, entered_at, exited_at, status, signature, seq)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
"""

_INSERT_DELEGATION_SQL = """
    INSERT INTO delegation_chain (
        packet_id, delegator, delegatee, scope, granted_at, expires_at, proof_hash, seq
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
"""
# RLS (packet_store.sql): every policy compares against the
# app.current_tenant GUC. is_local=true scopes it to the current transaction,
# so a pooled connection never carries one tenant's setting into the next
# write (RU-079).
_SET_TENANT_SQL = """
    SELECT set_config('app.current_tenant', $1, true)
"""

# NEW: Outcome feedback-loop linkage
_UPDATE_OUTCOME_SQL = """
    UPDATE packet_store
    SET outcome_jsonb = $1
    WHERE packet_id = $2::uuid
      AND actor_tenant = $3
"""
# The same update for a Gate-routed request whose packet actor is not its
# organization: the row is the actor's, and must also be the organization's.
_UPDATE_OUTCOME_FOR_ACTOR_SQL = """
    UPDATE packet_store
    SET outcome_jsonb = $1
    WHERE packet_id = $2::uuid
      AND actor_tenant = $3
      AND org_id = $4
"""

# The query id handle_match mints: ``f"q_{uuid.uuid4().hex[:12]}"``. Nothing else
# is looked up, and packet_store.sql's insert trigger stores nothing else in
# match_query_id (tests/unit/test_packet_store_ddl.py keeps the two in step).
MATCH_QUERY_ID_PATTERN = r"^q_[0-9a-f]{12}$"
_MATCH_QUERY_ID = re.compile(MATCH_QUERY_ID_PATTERN)

# The recorded response to one match. Every predicate is a plain column equality
# on purpose: under RLS (an l9_product connection) PostgreSQL uses a clause as an
# index condition only when its operator is leakproof. Text equality is; the
# jsonb operators (``@>``, ``->``, ``->>``) are not, so a predicate on the
# envelope itself scans every match response of the tenant. LIMIT 2 is enough to
# tell one row from several without reading them all.
_SELECT_MATCH_RESPONSE_SQL = """
    SELECT packet_id, created_at, envelope->'payload'->'data' AS match_data
    FROM packet_store
    WHERE actor_tenant = $1
      AND match_query_id = $2
      AND action = 'match'
      AND packet_type = 'response'
    LIMIT 2
"""
# Gate-routed form (see _UPDATE_OUTCOME_FOR_ACTOR_SQL): still plain column equalities.
_SELECT_MATCH_RESPONSE_FOR_ACTOR_SQL = """
    SELECT packet_id, created_at, envelope->'payload'->'data' AS match_data
    FROM packet_store
    WHERE actor_tenant = $1
      AND match_query_id = $2
      AND org_id = $3
      AND action = 'match'
      AND packet_type = 'response'
    LIMIT 2
"""


def _actor_scope(tenant: str) -> str | None:
    """The ingress actor to key this request's own rows by, or None to key by ``tenant``.

    The SDK passes a handler ``tenant`` = the packet's ``org_id``; ``persist`` stores
    the packet under ``actor_tenant`` = its ``actor``. With
    ``outcome_fingerprint_from_recorded_match_enabled`` and a bound actor that differs
    from ``tenant``, rows are keyed by ``actor_tenant = actor AND org_id = tenant``.
    Flag off, no actor bound (reconstructed request), or actor equal to ``tenant``:
    None, and the key is ``tenant`` exactly as before.
    """
    if not settings.outcome_fingerprint_from_recorded_match_enabled:
        return None
    actor = current_packet_actor()
    if actor is None or actor == tenant:
        return None
    return actor


# ── Pool Management ──────────────────────────────────────────


class _PoolManager:
    """Lazy-initialised asyncpg connection pool."""

    def __init__(self) -> None:
        self._pool: Any = None
        # Requests that arrive together before the pool exists share one, instead of opening one each.
        self._opening = asyncio.Lock()

    async def get_pool(self) -> Any:
        """Return the asyncpg pool, creating it on first call."""
        if self._pool is not None:
            return self._pool
        async with self._opening:
            return self._pool if self._pool is not None else await self._open()

    async def _open(self) -> Any:
        try:
            import asyncpg
        except ImportError as exc:
            raise RuntimeError(
                "asyncpg is required for PacketStore persistence. Install with: pip install asyncpg"
            ) from exc

        dsn = settings.packet_store_dsn
        if not dsn:
            raise RuntimeError(
                "PACKET_STORE_DSN (settings.packet_store_dsn) is required when the PacketStore is enabled. "
                "Set it to your PostgreSQL connection string."
            )

        min_size = settings.packet_store_pool_min
        max_size = settings.packet_store_pool_max

        self._pool = await asyncpg.create_pool(
            dsn=dsn,
            min_size=min_size,
            max_size=max_size,
            command_timeout=30,
        )
        logger.info(
            "PacketStore pool initialized: min=%d max=%d",
            min_size,
            max_size,
        )
        return self._pool

    async def close(self) -> None:
        """Gracefully close the pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            logger.info("PacketStore pool closed")


_pool_manager = _PoolManager()


async def _set_session_tenant(conn: Any, tenant: str) -> None:
    """Set the transaction-local tenant GUC the RLS policies check.

    Must run inside ``conn.transaction()``: with is_local=true the setting
    outside a transaction block would end with the statement.
    """
    await conn.fetchval(_SET_TENANT_SQL, tenant)


async def _persist_one_packet(conn: Any, packet: Any, insert_sql: str, *, identity_dedup: bool) -> None:
    """Insert one packet and its hop, delegation, and lineage rows."""
    row = _extract_packet_row(packet)
    if settings.packet_store_rls_tenant_session_enabled:
        await _set_session_tenant(conn, packet.tenant.actor)
    status = await conn.execute(insert_sql, *row)
    if identity_dedup and not _insert_wrote_row(status):
        return

    for seq, hop in enumerate(packet.hop_trace):
        await conn.execute(
            _INSERT_HOP_SQL,
            str(packet.header.packet_id),
            hop.node,
            hop.action,
            hop.timestamp,
            None,  # exited_at (TransportHop uses duration_ms)
            hop.status,
            hop.hop_hash,
            seq,
        )

    for seq, deleg in enumerate(packet.delegation_chain):
        await conn.execute(
            _INSERT_DELEGATION_SQL,
            str(packet.header.packet_id),
            deleg.delegator,
            deleg.delegatee,
            list(deleg.scope),
            deleg.granted_at,
            deleg.expires_at,
            deleg.proof,
            seq,
        )

    parent_ids = [packet.lineage.parent_id] if packet.lineage.parent_id else []
    for parent_id in parent_ids:
        await conn.execute(
            _INSERT_LINEAGE_SQL,
            str(parent_id),
            str(packet.header.packet_id),
            packet.lineage.generation,
            None,  # derivation_type (not in TransportLineage)
            datetime.now(UTC),
        )


def _insert_wrote_row(status: Any) -> bool:
    """Return False only when asyncpg reports the INSERT as skipped (``INSERT 0 0``).

    Uses the ``status.split()[-1]`` row-count convention record_outcome uses.
    An unrecognised status keeps the child rows (the pre-RU-078 behaviour).
    """
    if not isinstance(status, str):
        return True
    try:
        return int(status.split()[-1]) > 0
    except (IndexError, ValueError):
        return True


def _store_read_errors() -> tuple[type[Exception], ...]:
    """The failures a store access can end with; a read answers them with ``None`` instead of raising.

    Everything the pool, the driver and the network raise: this module's
    ``RuntimeError`` (asyncpg absent, no DSN), ``OSError`` (connection refused
    or reset, and timeouts, which are ``OSError`` subclasses), the pause after
    a failure (``CircuitOpenError``) and asyncpg's three exception roots (server errors, client-side errors, internal client
    errors). asyncpg is imported lazily, as in ``_PoolManager.get_pool``.
    """
    base: tuple[type[Exception], ...] = (RuntimeError, OSError, CircuitOpenError)
    try:
        import asyncpg
    except ImportError:
        return base
    return (*base, asyncpg.PostgresError, asyncpg.InterfaceError, asyncpg.InternalClientError)


def _store_unreachable(exc: BaseException) -> bool:
    """Whether ``exc`` says the store is unreachable or overloaded, rather than that one row was refused.

    Only the first is a reason to pause: a refused row says nothing about the next one.
    """
    if isinstance(exc, OSError):
        return True
    try:
        import asyncpg
    except ImportError:
        return False
    # asyncpg.DataError, a value the driver cannot encode, is an InterfaceError and a ValueError.
    return isinstance(
        exc,
        (
            asyncpg.PostgresConnectionError,
            asyncpg.InvalidAuthorizationSpecificationError,
            asyncpg.InsufficientResourcesError,
            asyncpg.OperatorInterventionError,
            asyncpg.InterfaceError,
            asyncpg.InternalClientError,
        ),
    ) and not isinstance(exc, ValueError)


def _decode_match_data(value: Any) -> dict[str, Any] | None:
    """The ``payload.data`` object of a stored response, or None when it is not one.

    asyncpg returns jsonb as text unless a codec is installed, so both forms
    are accepted. Anything that is not a JSON object is malformed.
    """
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return dict(value) if isinstance(value, dict) else None


def _log_no_recorded_match(
    reason: str,
    tenant: str | None,
    query_id: str | None = None,
    *,
    error_class: str | None = None,
) -> None:
    """Log why get_match_response has nothing to return. Ids and a reason only, never a body."""
    logger.warning(
        "PacketStore.get_match_response: no recorded match reason=%s tenant=%s query_id=%s error_class=%s",
        reason,
        tenant,
        query_id,
        error_class,
    )


# ── Recorded match (read model) ──────────────────────────────


class RecordedMatch(BaseModel):
    """CEG's own audited response to one match, as the packet store holds it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    packet_id: str  # the stored response row's packet_id (never the id a consumer saw on the wire)
    created_at: datetime
    data: dict[str, Any]  # the match body: envelope.payload.data


# ── Extraction Helpers ───────────────────────────────────────


def _extract_packet_row(packet: TransportPacket) -> tuple[Any, ...]:
    """Extract a flat tuple of values from a TransportPacket for INSERT."""
    hdr = packet.header
    addr = packet.address
    sec = packet.security
    gov = packet.governance
    lin = packet.lineage
    ten = packet.tenant

    parent_ids = [str(lin.parent_id)] if lin.parent_id else []

    return (
        # identity
        str(hdr.packet_id),
        hdr.packet_type,
        hdr.action,
        hdr.schema_version,
        # routing
        addr.source_node,
        addr.destination_node,
        addr.reply_to,
        # tenant
        ten.actor,
        ten.on_behalf_of,
        ten.originator or ten.actor,
        ten.org_id,
        getattr(ten, "user_id", None),
        # payload (full packet as JSONB)
        json.dumps(json.loads(packet.model_dump_json()), default=str),
        # security. content_hash is the (content_hash, actor_tenant) dedup key
        # (C-7): the SDK transport_hash covers the packet's identity (header
        # incl. packet_id/packet_type/action, address, tenant, payload,
        # governance, lineage, provenance), so only a re-delivery of the same
        # packet collides. payload_hash alone made distinct packets that carry
        # equal payloads collide (RU-078).
        sec.transport_hash if settings.packet_store_packet_identity_dedup_enabled else sec.payload_hash,
        "sha256",
        sec.signature,
        sec.signing_key_id,
        sec.classification,
        sec.encryption_status,
        # observability
        hdr.trace_id,
        None,  # span_id (not in TransportHeader)
        hdr.correlation_id,
        hdr.created_at,
        datetime.now(UTC),  # ingested_at
        # lineage
        parent_ids,
        str(lin.root_id),
        lin.generation,
        None,  # derivation_type (not in TransportLineage)
        # governance
        gov.intent,
        list(gov.compliance_tags),
        gov.retention_days,
        getattr(gov, "redaction_applied", False),
        getattr(gov, "audit_required", False),
        getattr(gov, "data_subject_id", None),
        # labels + expiry
        [],
        hdr.expires_at,
    )


# ── PacketStore ──────────────────────────────────────────────


class PacketStore:
    """Async persistence layer for TransportPacket request/response pairs.

    When PACKET_STORE_ENABLED=true and PACKET_STORE_DSN is set, persists
    packets to the PostgreSQL schema defined in packet_store.sql.
    Otherwise operates in stub mode (debug log only).
    """

    def __init__(self) -> None:
        self._breaker = CircuitBreaker(
            name="packet-store",
            failure_threshold=1,
            recovery_timeout=_RETRY_PAUSE_S,
            half_open_max_calls=1,
            is_failure=_store_unreachable,
        )
        self._pairs_lost = 0
        self._given_up: set[asyncio.Task[Any]] = set()

    async def _access[T](self, work: Callable[[Any], Awaitable[T]]) -> T:
        """Run ``work`` on a pooled connection, for at most ``_ACCESS_LIMIT_S`` in all.

        Every access on the request path goes through here, and every caller logs a failure and answers
        without the store. While the store is unreachable, one access per ``_RETRY_PAUSE_S`` tries it
        and the others are given up at once.
        """
        return await self._breaker.call(self._within_limit, work)

    async def _within_limit[T](self, work: Callable[[Any], Awaitable[T]]) -> T:
        connections: list[Any] = []

        async def attempt() -> T:
            pool = await _pool_manager.get_pool()
            async with pool.acquire() as conn:
                connections.append(conn)
                result = await work(conn)
                connections.clear()
                return result

        # Not asyncio.wait_for: it waits for the cancelled attempt, which waits for a rollback that a
        # hanging server does not answer either.
        task = asyncio.create_task(attempt())
        try:
            await asyncio.wait({task}, timeout=_ACCESS_LIMIT_S)
            if not task.done():
                msg = f"no answer from the packet store within {_ACCESS_LIMIT_S:g} s"
                raise TimeoutError(msg)
            return task.result()
        finally:
            if not task.done():
                self._give_up(task, connections)

    def _give_up(self, task: asyncio.Task[Any], connections: list[Any]) -> None:
        """End an attempt without waiting for it. Closing its connection makes the server roll back."""
        for conn in connections:
            conn.terminate()
        task.cancel()
        self._given_up.add(task)  # the event loop keeps only a weak reference
        task.add_done_callback(self._forget)

    def _forget(self, task: asyncio.Task[Any]) -> None:
        self._given_up.discard(task)
        if not task.cancelled():
            task.exception()  # read, so that asyncio does not report it as lost

    async def persist(
        self,
        request: TransportPacket,
        response: TransportPacket,
    ) -> None:
        """Persist an immutable request/response TransportPacket pair.

        Writes both packets to packet_store, their lineage to lineage_graph,
        hop entries to hop_trace, and delegation links to delegation_chain.
        All writes are wrapped in a single transaction.

        With ``packet_store_packet_identity_dedup_enabled`` a packet whose INSERT
        is skipped by ``ON CONFLICT (packet_id) DO NOTHING`` is a re-delivery of
        a stored packet (including a row stored under the legacy payload_hash
        key), so its hop_trace, delegation_chain and lineage_graph rows are
        already stored and are not written again. With the flag off the legacy
        ``ON CONFLICT (content_hash, actor_tenant) DO NOTHING`` applies.

        With ``packet_store_rls_tenant_session_enabled`` each packet INSERT is
        preceded by a transaction-local ``app.current_tenant`` = the packet's
        ``tenant.actor``, which the DDL's RLS policies require for an
        ``l9_product`` connection. Owner/superuser connections are unaffected.
        """
        if not _PACKET_STORE_ENABLED:
            logger.debug(
                "PacketStore is disabled. Set PACKET_STORE_ENABLED=true to enable. packet_id=%s",
                request.header.packet_id,
            )
            return

        identity_dedup = settings.packet_store_packet_identity_dedup_enabled
        insert_sql = _INSERT_PACKET_IDENTITY_SQL if identity_dedup else _INSERT_PACKET_SQL

        async def write_pair(conn: Any) -> None:
            async with conn.transaction():
                for packet in (request, response):
                    await _persist_one_packet(conn, packet, insert_sql, identity_dedup=identity_dedup)

        try:
            await self._access(write_pair)
        except _store_read_errors() as exc:
            self._pairs_lost += 1
            logger.warning(
                "PacketStore: pair not stored, request=%s error_class=%s pairs_lost_since_start=%d",
                request.header.packet_id,
                type(exc).__name__,
                self._pairs_lost,
            )
            raise

        logger.info(
            "PacketStore persisted pair: request=%s response=%s",
            request.header.packet_id,
            response.header.packet_id,
        )

    async def record_outcome(
        self,
        *,
        match_packet_id: str,
        tenant: str,
        outcome_id: str,
        outcome: str,
        match_id: str,
        candidate_id: str,
        value: float | None,
        feedback_metadata: dict[str, Any] | None,
    ) -> bool:
        """Write outcome_jsonb to the packet_store row for a match packet.

        Links the domain's outcome node written to Neo4j back to the
        TransportPacket row that triggered the match, completing the
        feedback loop substrate. This is the write half of the loop;
        SignalWeightCalculator is the read half.

        Args:
            match_packet_id: packet_id (UUID str) of the original match TransportPacket.
                             Provided by caller via payload.match_packet_id.
            tenant:          actor_tenant for RLS scoping. Always in the WHERE clause.
            outcome_id:      outcome node's outcome_id (Neo4j node id).
            outcome:         "success" | "failure" | "partial".
            match_id:        payload.match_id from the outcomes request.
            candidate_id:    payload.candidate_id from the outcomes request.
            value:           optional numeric outcome value (may be None).
            feedback_metadata: ConvergenceLoop metadata dict (may be None).

        Returns:
            True  -- UPDATE modified exactly one row (outcome recorded).
            False -- store disabled, packet not found, tenant mismatch, or DB error.

        Contracts:
            Non-fatal: exceptions logged as warnings, never re-raised.
            Tenant-scoped: actor_tenant always in SQL WHERE clause (Contract 3).
            Idempotent: repeated calls overwrite outcome_jsonb (UPDATE, not INSERT).
            Feature-gated: only called when settings.outcome_persistence_enabled=True
                           (callers enforce this; method itself does not re-check).
        """
        if not _PACKET_STORE_ENABLED:
            logger.debug(
                "PacketStore disabled -- outcome not persisted: outcome_id=%s match_packet_id=%s",
                outcome_id,
                match_packet_id,
            )
            return False

        outcome_payload: dict[str, Any] = {
            "outcome_id": outcome_id,
            "outcome": outcome,
            "match_id": match_id,
            "candidate_id": candidate_id,
            "value": value,
            "recorded_at": datetime.now(UTC).isoformat(),
            "feedback": feedback_metadata,
        }

        actor = _actor_scope(tenant)
        args: tuple[str, ...]
        if actor is None:
            session_tenant, sql, args = tenant, _UPDATE_OUTCOME_SQL, (match_packet_id, tenant)
        else:
            session_tenant, sql, args = actor, _UPDATE_OUTCOME_FOR_ACTOR_SQL, (match_packet_id, actor, tenant)

        async def write_outcome(conn: Any) -> Any:
            if settings.packet_store_rls_tenant_session_enabled:
                async with conn.transaction():
                    await _set_session_tenant(conn, session_tenant)
                    return await conn.execute(sql, json.dumps(outcome_payload), *args)
            return await conn.execute(sql, json.dumps(outcome_payload), *args)

        try:
            result = await self._access(write_outcome)
            rows_affected = int(result.split()[-1]) if result else 0
            if rows_affected == 1:
                logger.info(
                    "PacketStore.record_outcome: outcome_jsonb written packet_id=%s outcome=%s outcome_id=%s tenant=%s",
                    match_packet_id,
                    outcome,
                    outcome_id,
                    tenant,
                )
                return True

            logger.warning(
                "PacketStore.record_outcome: no row updated "
                "(packet not found or tenant mismatch) "
                "packet_id=%s tenant=%s outcome_id=%s rows_affected=%d",
                match_packet_id,
                tenant,
                outcome_id,
                rows_affected,
            )
            return False

        # broad-except retained (#642): outcome recording is non-fatal; any store failure returns False
        except Exception as exc:
            logger.warning(
                "PacketStore.record_outcome failed (non-fatal): outcome_id=%s match_packet_id=%s tenant=%s error=%s",
                outcome_id,
                match_packet_id,
                tenant,
                exc,
            )
            return False

    async def get_match_response(self, tenant: str, query_id: str) -> RecordedMatch | None:
        """Return CEG's own audited response to the match ``query_id`` of ``tenant``.

        ``query_id`` is the id handle_match returned (and an outcome cites as
        ``match_id``). The row is found by ``actor_tenant`` and
        ``match_query_id``; with ``packet_store_rls_tenant_session_enabled`` the
        SELECT runs after a transaction-local ``app.current_tenant`` = ``tenant``,
        which the DDL's RLS policies require for an ``l9_product`` connection.

        Returns None, with a warning naming the reason, when the store is
        disabled, ``tenant`` or ``query_id`` is not a usable key, no row or more
        than one row matches, the stored body is not a match body carrying that
        ``query_id``, or the pool, driver or server fails. It never chooses
        between duplicates and never returns another tenant's row. A database
        that predates the ``match_query_id`` column fails the SELECT and so
        answers None as well: re-apply packet_store.sql.
        """
        if not _PACKET_STORE_ENABLED:
            _log_no_recorded_match("store_disabled", tenant)
            return None
        if not isinstance(tenant, str) or not tenant:
            _log_no_recorded_match("invalid_tenant", None)
            return None
        if not isinstance(query_id, str) or _MATCH_QUERY_ID.fullmatch(query_id) is None:
            # The value is caller input of unknown shape: it is not logged.
            _log_no_recorded_match("invalid_query_id", tenant)
            return None

        actor = _actor_scope(tenant)
        args: tuple[str, ...]
        if actor is None:
            session_tenant, sql, args = tenant, _SELECT_MATCH_RESPONSE_SQL, (tenant, query_id)
        else:
            session_tenant, sql, args = actor, _SELECT_MATCH_RESPONSE_FOR_ACTOR_SQL, (actor, query_id, tenant)

        async def read_match(conn: Any) -> list[Any]:
            if settings.packet_store_rls_tenant_session_enabled:
                async with conn.transaction():
                    await _set_session_tenant(conn, session_tenant)
                    return cast("list[Any]", await conn.fetch(sql, *args))
            return cast("list[Any]", await conn.fetch(sql, *args))

        try:
            rows = await self._access(read_match)
        except _store_read_errors() as exc:
            _log_no_recorded_match("store_error", tenant, query_id, error_class=type(exc).__name__)
            return None

        if len(rows) != 1:
            _log_no_recorded_match("ambiguous" if rows else "not_found", tenant, query_id)
            return None
        row = rows[0]
        data = _decode_match_data(row["match_data"])
        created_at = row["created_at"]
        if data is None or data.get("query_id") != query_id or not isinstance(created_at, datetime):
            _log_no_recorded_match("malformed", tenant, query_id)
            return None
        return RecordedMatch(packet_id=str(row["packet_id"]), created_at=created_at, data=data)

    async def get_pool(self) -> Any:
        """Return the PacketStore asyncpg pool (lazily created; RU-066 GDPR erasure)."""
        return await _pool_manager.get_pool()

    async def close(self) -> None:
        """Close the underlying connection pool."""
        await _pool_manager.close()


# Module-level singleton — inject into execute_action via dependency
_packet_store = PacketStore()


def get_packet_store() -> PacketStore:
    """Return the module-level PacketStore singleton."""
    return _packet_store
