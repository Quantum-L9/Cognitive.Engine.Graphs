"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, packet-store, outage]
owner: engine-team
status: active
--- /L9_META ---

Storing never costs an answer, without a PostgreSQL: a fake pool that hangs, refuses or answers.

The same against a real server: tests/integration/test_packet_store_outage.py.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.graph.circuit_breaker import CircuitOpenError

asyncpg = pytest.importorskip("asyncpg")

pytestmark = pytest.mark.unit


class _Conn:
    def __init__(self) -> None:
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True


class _Pool:
    def __init__(self) -> None:
        self.conn = _Conn()

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self.conn


class _Manager:
    def __init__(self) -> None:
        self.pool = _Pool()
        self.asked = 0

    async def get_pool(self) -> _Pool:
        self.asked += 1
        return self.pool


@pytest.fixture
def manager(monkeypatch: pytest.MonkeyPatch) -> _Manager:
    made = _Manager()
    monkeypatch.setattr(ps_mod, "_pool_manager", made)
    monkeypatch.setattr(ps_mod, "_ACCESS_LIMIT_S", 0.05)
    monkeypatch.setattr(ps_mod, "_RETRY_PAUSE_S", 0.2)
    return made


async def _stubborn(_: Any) -> None:
    """Hangs, and hangs again while it is cancelled, as a rollback on a hanging server does."""
    try:
        await asyncio.sleep(60)
    finally:
        await asyncio.sleep(1)


async def _answers(_: Any) -> str:
    return "stored"


async def test_a_hang_ends_at_the_limit_even_when_its_rollback_hangs_too(manager: _Manager) -> None:
    store = ps_mod.PacketStore()
    start = time.perf_counter()
    with pytest.raises(TimeoutError, match="no answer from the packet store within"):
        await store._access(_stubborn)
    assert time.perf_counter() - start < 0.5
    assert manager.pool.conn.terminated


async def test_after_a_hang_the_store_is_left_alone_and_then_tried_again(manager: _Manager) -> None:
    store = ps_mod.PacketStore()
    with pytest.raises(TimeoutError):
        await store._access(_stubborn)
    for _ in range(3):
        with pytest.raises(CircuitOpenError):
            await store._access(_answers)
    assert manager.asked == 1
    await asyncio.sleep(0.25)
    assert await store._access(_answers) == "stored"
    assert await store._access(_answers) == "stored"


async def test_a_cancelled_request_ends_its_access(manager: _Manager, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ps_mod, "_ACCESS_LIMIT_S", 30.0)
    request = asyncio.create_task(ps_mod.PacketStore()._access(_stubborn))
    await asyncio.sleep(0.02)
    request.cancel()
    start = time.perf_counter()
    with pytest.raises(asyncio.CancelledError):
        await request
    assert time.perf_counter() - start < 0.5
    assert manager.pool.conn.terminated


@pytest.mark.parametrize(
    ("error", "pauses"),
    [
        (ConnectionRefusedError(), True),
        (asyncpg.ConnectionDoesNotExistError("gone"), True),
        (asyncpg.TooManyConnectionsError("full"), True),
        (asyncpg.CannotConnectNowError("starting"), True),
        (asyncpg.InvalidPasswordError("no"), True),
        (asyncpg.InterfaceError("closing"), True),
        (asyncpg.CheckViolationError("row"), False),
        (asyncpg.DataError("value"), False),
        (RuntimeError("PACKET_STORE_DSN is required"), False),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else str(value),
)
async def test_only_an_unreachable_store_pauses(manager: _Manager, error: Exception, pauses: bool) -> None:
    store = ps_mod.PacketStore()

    async def fails(_: Any) -> None:
        raise error

    with pytest.raises(type(error)):
        await store._access(fails)
    if pauses:
        with pytest.raises(CircuitOpenError):
            await store._access(_answers)
    else:
        assert await store._access(_answers) == "stored"


async def test_requests_that_arrive_together_open_one_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each used to open its own, and all but the last stayed connected with nobody to close them."""
    opened: list[object] = []

    async def create_pool(**_: Any) -> object:
        await asyncio.sleep(0.01)
        opened.append(object())
        return opened[-1]

    monkeypatch.setattr(asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(settings, "packet_store_dsn", "postgresql://x")
    manager = ps_mod._PoolManager()
    pools = await asyncio.gather(*(manager.get_pool() for _ in range(5)))
    assert len(opened) == 1
    assert pools == opened * 5
