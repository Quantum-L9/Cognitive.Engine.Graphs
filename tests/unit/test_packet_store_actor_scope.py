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

tests/unit/test_packet_store_actor_scope.py
The Gate-routed key of PacketStore.get_match_response() and record_outcome().

The SDK passes a handler ``tenant`` = the packet's org_id; persist() stores the
packet under actor_tenant = its actor. With
``outcome_fingerprint_from_recorded_match_enabled`` and a bound ingress actor
(engine/packet/actor_context.py) that differs from ``tenant``, both statements key
on ``actor_tenant = actor AND org_id = tenant`` and set the RLS GUC to the actor.
Flag off, no actor bound, or actor equal to tenant: the statements, arguments and
GUC are exactly the organization-keyed ones.

The real-PostgreSQL proof through the chassis wrapper is
tests/integration/test_outcome_recorded_match_gate_actor.py.
"""

from __future__ import annotations

from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.packet.actor_context import current_packet_actor, packet_actor
from tests.unit.test_packet_store_match_read import QUERY_ID, _recording_pool

pytestmark = pytest.mark.unit

ORG = "org-a"
ACTOR = "gate-actor"
PACKET_ID = "550e8400-e29b-41d4-a716-446655440000"
FLAG = "outcome_fingerprint_from_recorded_match_enabled"


def _norm(sql: str) -> str:
    return " ".join(sql.split())


def _statements(events: list[Any], kind: str) -> list[tuple[str, tuple[Any, ...]]]:
    return [(_norm(sql), args) for event, sql, args in events if event == kind]


@pytest.fixture(autouse=True)
def _rls_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "packet_store_rls_tenant_session_enabled", True)


class TestActorContext:
    def test_bound_for_the_block_only(self) -> None:
        assert current_packet_actor() is None
        with packet_actor(f"  {ACTOR} "):
            assert current_packet_actor() == ACTOR
        assert current_packet_actor() is None

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_a_blank_actor_binds_nothing(self, value: str | None) -> None:
        with packet_actor(value):
            assert current_packet_actor() is None


class TestScope:
    @pytest.mark.parametrize(
        ("flag", "actor", "expected"),
        [
            (True, ACTOR, ACTOR),
            (True, ORG, None),  # actor equal to the organization: unchanged
            (True, None, None),  # reconstructed request: unchanged
            (False, ACTOR, None),  # flag off: unchanged
        ],
    )
    def test_scope(self, monkeypatch: pytest.MonkeyPatch, flag: bool, actor: str | None, expected: str | None) -> None:
        monkeypatch.setattr(settings, FLAG, flag)
        with packet_actor(actor):
            assert ps_mod._actor_scope(ORG) == expected


class TestMatchRead:
    def test_actor_statement_is_plain_column_equalities(self) -> None:
        sql = _norm(ps_mod._SELECT_MATCH_RESPONSE_FOR_ACTOR_SQL)
        assert "WHERE actor_tenant = $1 AND match_query_id = $2 AND org_id = $3 " in sql
        where = sql.split("WHERE", 1)[1]
        assert "->" not in where
        assert "@>" not in where

    async def test_gate_routed_read_keys_on_actor_and_org(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, FLAG, True)
        _mgr, events = _recording_pool(monkeypatch)
        with packet_actor(ACTOR):
            await ps_mod.PacketStore().get_match_response(ORG, QUERY_ID)
        assert _statements(events, "fetchval")[0][1] == (ACTOR,)
        ((sql, args),) = _statements(events, "fetch")
        assert sql == _norm(ps_mod._SELECT_MATCH_RESPONSE_FOR_ACTOR_SQL)
        assert args == (ACTOR, QUERY_ID, ORG)

    @pytest.mark.parametrize(("flag", "actor"), [(False, ACTOR), (True, ORG), (True, None)])
    async def test_otherwise_the_organization_key_is_unchanged(
        self, monkeypatch: pytest.MonkeyPatch, flag: bool, actor: str | None
    ) -> None:
        monkeypatch.setattr(settings, FLAG, flag)
        _mgr, events = _recording_pool(monkeypatch)
        with packet_actor(actor):
            await ps_mod.PacketStore().get_match_response(ORG, QUERY_ID)
        assert _statements(events, "fetchval")[0][1] == (ORG,)
        ((sql, args),) = _statements(events, "fetch")
        assert sql == _norm(ps_mod._SELECT_MATCH_RESPONSE_SQL)
        assert args == (ORG, QUERY_ID)


class _UpdateConn:
    """A fake connection recording the GUC and the UPDATE of record_outcome()."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append(("fetchval", _norm(sql), args))
        return args[0]

    async def execute(self, sql: str, *args: Any) -> str:
        self.calls.append(("execute", _norm(sql), args))
        return "UPDATE 1"

    def transaction(self) -> Any:
        return _Async()


class _Async:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc: object) -> bool:
        return False


class _Pool:
    def __init__(self, conn: _UpdateConn) -> None:
        self.conn = conn

    def acquire(self) -> Any:
        conn = self.conn

        class _Ctx:
            async def __aenter__(self) -> _UpdateConn:
                return conn

            async def __aexit__(self, *_exc: object) -> bool:
                return False

        return _Ctx()


class _Manager:
    def __init__(self, pool: _Pool) -> None:
        self.pool = pool

    async def get_pool(self) -> _Pool:
        return self.pool


async def _record(monkeypatch: pytest.MonkeyPatch, actor: str | None) -> _UpdateConn:
    conn = _UpdateConn()
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    monkeypatch.setattr(ps_mod, "_pool_manager", _Manager(_Pool(conn)))
    with packet_actor(actor):
        assert await ps_mod.PacketStore().record_outcome(
            match_packet_id=PACKET_ID,
            tenant=ORG,
            outcome_id="o-1",
            outcome="success",
            match_id=QUERY_ID,
            candidate_id="c-1",
            value=None,
            feedback_metadata=None,
        )
    return conn


class TestOutcomeLinkage:
    async def test_gate_routed_update_keys_on_actor_and_org(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, FLAG, True)
        conn = await _record(monkeypatch, ACTOR)
        (guc, update) = conn.calls
        assert guc[2] == (ACTOR,)
        assert update[1] == _norm(ps_mod._UPDATE_OUTCOME_FOR_ACTOR_SQL)
        assert update[2][1:] == (PACKET_ID, ACTOR, ORG)

    @pytest.mark.parametrize(("flag", "actor"), [(False, ACTOR), (True, ORG), (True, None)])
    async def test_otherwise_the_organization_key_is_unchanged(
        self, monkeypatch: pytest.MonkeyPatch, flag: bool, actor: str | None
    ) -> None:
        monkeypatch.setattr(settings, FLAG, flag)
        conn = await _record(monkeypatch, actor)
        (guc, update) = conn.calls
        assert guc[2] == (ORG,)
        assert update[1] == _norm(ps_mod._UPDATE_OUTCOME_SQL)
        assert update[2][1:] == (PACKET_ID, ORG)
