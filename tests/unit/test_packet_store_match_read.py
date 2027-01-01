"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, packet-store, outcome, feedback-loop, tenant-isolation]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_packet_store_match_read.py
Unit tests for PacketStore.get_match_response(): the tenant-scoped read of
CEG's own audited response to one match, keyed by the query_id it returned.

Coverage:
  - The SELECT text: tenant and query id are bound parameters, every predicate
    is a plain column equality (no jsonb operator, which an l9_product
    connection cannot use as an index condition), LIMIT 2
  - RU-079: transaction-local set_config('app.current_tenant') with the tenant
    precedes the SELECT in the same transaction; flag off issues neither
  - A stored body is returned decoded, from jsonb text or from a decoded map
  - Every None path: store disabled, unusable tenant, unusable query id, no
    row, more than one row (never guessed), a malformed body, a body that
    names another query id, a pool / driver / server / network failure
  - A cancellation is not swallowed
  - The warning names a reason and ids, never the body or an unvalidated id
  - The accepted query id shape is the one handle_match mints

The real-PostgreSQL proof (round trip, RLS isolation, duplicates) is
tests/integration/test_packet_store_pg.py.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings

pytestmark = pytest.mark.unit

TENANT = "tenant-a"
QUERY_ID = "q_0123456789ab"
PACKET_ID = uuid.UUID("550e8400-e29b-41d4-a716-446655440000")
CREATED_AT = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
BODY: dict[str, Any] = {
    "status": "success",
    "query_id": QUERY_ID,
    "candidates": [{"candidate": {"entity_id": "c-1", "contact_name": "SECRET-BODY-VALUE"}, "score": 0.9}],
    "scoring_meta": {"weights_used": {"geo": 0.5}},
}

Event = tuple[str, str, tuple[Any, ...]]


def _row(match_data: Any = None, *, created_at: Any = CREATED_AT) -> dict[str, Any]:
    """One result row; asyncpg returns jsonb as text unless a codec is installed."""
    return {
        "packet_id": PACKET_ID,
        "created_at": created_at,
        "match_data": json.dumps(BODY) if match_data is None else match_data,
    }


def _recording_pool(
    monkeypatch: pytest.MonkeyPatch,
    rows: list[dict[str, Any]] | None = None,
    *,
    fetch_error: BaseException | None = None,
) -> tuple[Any, list[Event]]:
    """Enable the store on a fake pool that records every call in order."""
    events: list[Event] = []

    async def fetch(sql: str, *args: Any) -> list[dict[str, Any]]:
        events.append(("fetch", sql, args))
        if fetch_error is not None:
            raise fetch_error
        return [_row()] if rows is None else rows

    async def fetchval(sql: str, *args: Any) -> Any:
        events.append(("fetchval", sql, args))
        return args[0] if args else None

    async def enter(*_a: Any) -> Any:
        events.append(("tx_begin", "", ()))
        return tx

    async def leave(*_a: Any) -> bool:
        events.append(("tx_end", "", ()))
        return False

    tx = MagicMock()
    tx.__aenter__ = AsyncMock(side_effect=enter)
    tx.__aexit__ = AsyncMock(side_effect=leave)
    conn = AsyncMock()
    conn.fetch = AsyncMock(side_effect=fetch)
    conn.fetchval = AsyncMock(side_effect=fetchval)
    # asyncpg's Connection.transaction() is a plain call returning an async CM.
    conn.transaction = MagicMock(return_value=tx)
    acquire_ctx = MagicMock()
    acquire_ctx.__aenter__ = AsyncMock(return_value=conn)
    acquire_ctx.__aexit__ = AsyncMock(return_value=False)
    pool = AsyncMock()
    pool.acquire = MagicMock(return_value=acquire_ctx)
    pool_mgr = AsyncMock()
    pool_mgr.get_pool = AsyncMock(return_value=pool)
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    monkeypatch.setattr(ps_mod, "_pool_manager", pool_mgr)
    return pool_mgr, events


async def _read(tenant: Any = TENANT, query_id: Any = QUERY_ID) -> ps_mod.RecordedMatch | None:
    return await ps_mod.PacketStore().get_match_response(tenant, query_id)


class TestSelectStatement:
    """The statement is fixed text; the tenant and the query id are only ever bound."""

    def test_predicates_are_bound_column_equalities(self) -> None:
        sql = " ".join(ps_mod._SELECT_MATCH_RESPONSE_SQL.split())
        assert sql == (
            "SELECT packet_id, created_at, envelope->'payload'->'data' AS match_data "
            "FROM packet_store "
            "WHERE actor_tenant = $1 AND match_query_id = $2 AND org_id = $3 "
            "AND action = 'match' AND packet_type = 'response' "
            "LIMIT 2"
        )

    def test_no_jsonb_operator_in_the_where_clause(self) -> None:
        """A jsonb predicate is not leakproof: under RLS it could not be an index condition."""
        where = ps_mod._SELECT_MATCH_RESPONSE_SQL.split("WHERE", 1)[1]
        assert "@>" not in where
        assert "->" not in where

    async def test_tenant_and_query_id_are_bound_not_interpolated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _pool_mgr, events = _recording_pool(monkeypatch)

        await _read()

        _kind, sql, args = next(e for e in events if e[0] == "fetch")
        assert sql is ps_mod._SELECT_MATCH_RESPONSE_SQL
        assert args == (TENANT, QUERY_ID, TENANT)
        assert TENANT not in sql
        assert QUERY_ID not in sql


class TestRlsTenantSession:
    """RU-079: the SELECT runs under the DDL's tenant GUC, as persist and record_outcome do."""

    async def test_set_config_then_select_in_one_transaction(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _pool_mgr, events = _recording_pool(monkeypatch)

        assert await _read() is not None

        assert [kind for kind, _sql, _args in events] == ["tx_begin", "fetchval", "fetch", "tx_end"]
        _, set_sql, set_args = events[1]
        assert set_sql.strip() == "SELECT set_config('app.current_tenant', $1, true)"
        assert set_args == (TENANT,)
        assert events[2][2][0] == TENANT  # C-3: the tenant is still in the WHERE clause

    async def test_flag_off_no_set_config_no_transaction(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "packet_store_rls_tenant_session_enabled", False)
        _pool_mgr, events = _recording_pool(monkeypatch)

        assert await _read() is not None

        assert [kind for kind, _sql, _args in events] == ["fetch"]
        assert events[0][2] == (TENANT, QUERY_ID, TENANT)


class TestRecordedMatch:
    async def test_returns_the_stored_row_decoded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _recording_pool(monkeypatch)

        recorded = await _read()

        assert recorded is not None
        assert recorded.packet_id == str(PACKET_ID)
        assert recorded.created_at == CREATED_AT
        assert recorded.data == BODY

    async def test_accepts_a_body_the_driver_already_decoded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _recording_pool(monkeypatch, [_row(dict(BODY))])

        recorded = await _read()

        assert recorded is not None
        assert recorded.data == BODY

    def test_recorded_match_is_immutable(self) -> None:
        from pydantic import ValidationError

        recorded = ps_mod.RecordedMatch(packet_id=str(PACKET_ID), created_at=CREATED_AT, data=BODY)
        with pytest.raises(ValidationError):
            recorded.packet_id = "other"  # type: ignore[misc]


class TestReturnsNone:
    async def test_store_disabled_makes_no_db_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pool_mgr, events = _recording_pool(monkeypatch)
        monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", False)

        assert await _read() is None
        pool_mgr.get_pool.assert_not_called()
        assert events == []

    @pytest.mark.parametrize(
        "query_id",
        [
            "",
            "q_0123456789a",  # 11 hex
            "q_0123456789abc",  # 13 hex
            "q_0123456789AB",  # the engine mints lowercase hex
            "q_0123456789ag",
            "Q_0123456789ab",
            "0123456789ab",
            "q_0123456789ab\n",
            " q_0123456789ab",
            "q_0123456789ab' OR '1'='1",
            "550e8400-e29b-41d4-a716-446655440000",  # a packet id is not a query id
            None,
            12,
            b"q_0123456789ab",
            ["q_0123456789ab"],
        ],
    )
    async def test_unusable_query_id_is_refused_before_any_db_call(
        self, monkeypatch: pytest.MonkeyPatch, query_id: Any
    ) -> None:
        pool_mgr, events = _recording_pool(monkeypatch)

        assert await _read(query_id=query_id) is None
        pool_mgr.get_pool.assert_not_called()
        assert events == []

    @pytest.mark.parametrize("tenant", ["", None, 7])
    async def test_unusable_tenant_is_refused_before_any_db_call(
        self, monkeypatch: pytest.MonkeyPatch, tenant: Any
    ) -> None:
        pool_mgr, events = _recording_pool(monkeypatch)

        assert await _read(tenant=tenant) is None
        pool_mgr.get_pool.assert_not_called()
        assert events == []

    async def test_no_row(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _recording_pool(monkeypatch, [])

        assert await _read() is None

    async def test_more_than_one_row_is_never_guessed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        first = _row()
        second = dict(_row(), packet_id=uuid.UUID("550e8400-e29b-41d4-a716-446655440001"))
        _recording_pool(monkeypatch, [first, second])

        assert await _read() is None

    @pytest.mark.parametrize(
        "match_data",
        [
            "not json",
            "null",
            "[]",
            '"q_0123456789ab"',
            "{}",  # an object without the query id
            json.dumps(dict(BODY, query_id="q_ffffffffffff")),  # the body names another match
            json.dumps({"error": "handler_failed"}),
            b"{}",
            17,
        ],
    )
    async def test_malformed_body(self, monkeypatch: pytest.MonkeyPatch, match_data: Any) -> None:
        _recording_pool(monkeypatch, [_row(match_data)])

        assert await _read() is None

    async def test_sql_null_body(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The envelope has no payload.data: the projection is SQL NULL."""
        row = _row()
        row["match_data"] = None
        _recording_pool(monkeypatch, [row])

        assert await _read() is None

    async def test_row_without_a_timestamp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _recording_pool(monkeypatch, [_row(created_at=None)])

        assert await _read() is None


class TestStoreFailureIsNotRaised:
    async def test_pool_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """_PoolManager raises RuntimeError for a missing DSN or a missing asyncpg."""
        _pool_mgr, _events = _recording_pool(monkeypatch)
        failing = AsyncMock()
        failing.get_pool = AsyncMock(side_effect=RuntimeError("PACKET_STORE_DSN is required"))
        monkeypatch.setattr(ps_mod, "_pool_manager", failing)

        assert await _read() is None

    @pytest.mark.parametrize(
        "error",
        [
            asyncpg.PostgresError("server error"),
            asyncpg.UndefinedColumnError('column "match_query_id" does not exist'),  # DDL not re-applied
            asyncpg.InsufficientPrivilegeError("permission denied for table packet_store"),
            asyncpg.QueryCanceledError("canceling statement due to statement timeout"),
            asyncpg.InterfaceError("connection is closed"),
            asyncpg.InternalClientError("unexpected message"),
            ConnectionResetError("connection reset by peer"),
            TimeoutError(),
            OSError("network unreachable"),
        ],
    )
    async def test_driver_server_and_network_errors(self, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
        _recording_pool(monkeypatch, fetch_error=error)

        assert await _read() is None

    async def test_every_asyncpg_error_root_is_covered(self) -> None:
        """Each exception class asyncpg exports derives from a root the read answers with None."""
        roots = ps_mod._store_read_errors()
        uncovered = [
            name
            for name in asyncpg.exceptions.__all__
            if isinstance(cls := getattr(asyncpg.exceptions, name), type)
            and issubclass(cls, Exception)
            and not issubclass(cls, Warning)
            and not issubclass(cls, roots)
        ]
        assert uncovered == []

    async def test_cancellation_is_not_swallowed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _recording_pool(monkeypatch, fetch_error=asyncio.CancelledError())

        with pytest.raises(asyncio.CancelledError):
            await _read()


class TestWarningNamesAReasonOnly:
    @pytest.mark.parametrize(
        ("rows", "reason"),
        [
            ([], "not_found"),
            ([_row(), _row()], "ambiguous"),
            ([_row("not json")], "malformed"),
        ],
    )
    async def test_reason_and_ids_are_logged_never_the_body(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        rows: list[dict[str, Any]],
        reason: str,
    ) -> None:
        _recording_pool(monkeypatch, rows)

        with caplog.at_level(logging.WARNING, logger="engine.packet.packet_store"):
            assert await _read() is None

        (record,) = caplog.records
        message = record.getMessage()
        assert f"reason={reason}" in message
        assert f"tenant={TENANT}" in message
        assert f"query_id={QUERY_ID}" in message
        assert "SECRET-BODY-VALUE" not in message
        assert "candidates" not in message

    async def test_store_error_logs_the_class_not_the_message(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        _recording_pool(monkeypatch, fetch_error=asyncpg.PostgresError("detail: SECRET-BODY-VALUE"))

        with caplog.at_level(logging.WARNING, logger="engine.packet.packet_store"):
            assert await _read() is None

        (record,) = caplog.records
        message = record.getMessage()
        assert "reason=store_error" in message
        assert "error_class=PostgresError" in message
        assert "SECRET-BODY-VALUE" not in message

    async def test_an_unvalidated_query_id_is_not_logged(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        _recording_pool(monkeypatch)

        with caplog.at_level(logging.WARNING, logger="engine.packet.packet_store"):
            assert await _read(query_id="q_0123456789ab\nforged log line") is None

        (record,) = caplog.records
        message = record.getMessage()
        assert "reason=invalid_query_id" in message
        assert "forged" not in message

    async def test_store_disabled_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", False)

        with caplog.at_level(logging.WARNING, logger="engine.packet.packet_store"):
            assert await _read() is None

        (record,) = caplog.records
        assert "reason=store_disabled" in record.getMessage()


class TestQueryIdShapeIsTheEnginesOwn:
    def test_pattern_accepts_what_handle_match_mints(self) -> None:
        """The minting expression is pinned: change it and this pattern must follow."""
        handlers = (Path(__file__).resolve().parents[2] / "engine" / "handlers.py").read_text()
        assert '"query_id": f"q_{uuid.uuid4().hex[:12]}",' in handlers
        for _ in range(50):
            assert re.fullmatch(ps_mod.MATCH_QUERY_ID_PATTERN, f"q_{uuid.uuid4().hex[:12]}")
