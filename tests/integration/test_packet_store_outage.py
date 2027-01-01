"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, outage]
owner: engine-team
status: active
--- /L9_META ---

Storing never costs an answer: the PacketStore against a real PostgreSQL that hangs, stops and returns.

Needs Docker: the container is paused (its kernel still accepts connections, nothing answers: a hang)
and stopped. Skipped without Docker, like the other database tests without their server.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

import chassis.handler_registration as registration
import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.packet.chassis_contract import deflate_egress, inflate_ingress

asyncpg = pytest.importorskip("asyncpg")

ROOT = Path(__file__).resolve().parents[2]
SDK_LIMIT_S = 30  # engine/spec.yaml timeout_ms
LIMIT = ps_mod._ACCESS_LIMIT_S
MARGIN = 1.0

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker to stop and pause a PostgreSQL"),
]


def _docker(*args: str) -> str:
    command = ["docker", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603 - fixed arguments of this module


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, str]]:
    """The PostgreSQL image production runs, with packet_store.sql applied: (container, DSN)."""
    profile = yaml.safe_load((ROOT / ".l9" / "deployment.yaml").read_text(encoding="utf-8"))
    image = profile["targets"]["production"]["host"]["prerequisites"]["containers"][1]["image"]
    name = f"ceg-outage-{uuid.uuid4().hex[:8]}"
    try:
        _docker("run", "-d", "--name", name, "-e", "POSTGRES_HOST_AUTH_METHOD=trust", image)
    except subprocess.CalledProcessError as exc:
        pytest.skip(f"Docker cannot run the image: {exc.stderr[-200:]}")
    try:
        address = _docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name)
        dsn = f"postgresql://postgres@{address}:5432/postgres"
        asyncio.run(_apply_schema(dsn))
        yield name, dsn
    finally:
        _docker("rm", "-f", name)


async def _connect(dsn: str) -> Any:
    for _ in range(120):
        try:
            return await asyncpg.connect(dsn, timeout=2)
        except (OSError, asyncpg.PostgresError):
            await asyncio.sleep(0.5)
    pytest.fail("PostgreSQL did not start")


async def _apply_schema(dsn: str) -> None:
    conn = await _connect(dsn)
    await conn.execute((ROOT / "engine" / "packet" / "packet_store.sql").read_text(encoding="utf-8"))
    await conn.close()


@pytest.fixture
async def store(server: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[ps_mod.PacketStore]:
    """A store of its own, with a short pause, used by the chassis as the singleton is."""
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    monkeypatch.setattr(ps_mod, "_RETRY_PAUSE_S", 3.0)
    monkeypatch.setattr(settings, "packet_store_dsn", server[1])
    monkeypatch.setattr(ps_mod, "_pool_manager", ps_mod._PoolManager())
    made = ps_mod.PacketStore()
    monkeypatch.setattr(registration, "get_packet_store", lambda: made)
    yield made
    name = server[0]
    state = _docker("inspect", "-f", "{{.State.Status}}", name)
    if state != "running":
        _docker("unpause" if state == "paused" else "start", name)
    await (await _connect(server[1])).close()
    await made.close()


def _request() -> Any:
    return inflate_ingress(
        action="match", payload={"query": {"x": 1}}, tenant="tenant-a", trace_id=f"tr-{uuid.uuid4().hex}"
    )


async def _match(request: Any) -> tuple[dict[str, Any], float]:
    """One match as the SDK runs it: the handler with its audit, inside the SDK's limit."""

    async def handler(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"candidates": [1], "query_id": f"q_{uuid.uuid4().hex[:12]}"}

    audited = registration._with_packet_audit("match", handler)
    start = time.perf_counter()
    answer = await asyncio.wait_for(audited("tenant-a", {}, request), SDK_LIMIT_S)
    return answer, time.perf_counter() - start


async def _rows(dsn: str, request: Any) -> int:
    """Rows of one pair: 2 when it is stored, 0 when not. 1 would be half a pair."""
    conn = await _connect(dsn)
    try:
        packet_id = str(request.header.packet_id)
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM packet_store WHERE packet_id::text = $1 OR root_id::text = $2",
                packet_id,
                str(request.lineage.root_id),
            )
        )
    finally:
        await conn.close()


async def test_a_reachable_store_keeps_the_pair(store: ps_mod.PacketStore, server: tuple[str, str]) -> None:
    request = _request()
    answer, _ = await _match(request)
    assert answer["candidates"] == [1]
    assert await _rows(server[1], request) == 2


@pytest.mark.parametrize("pool_open", [True, False], ids=["pool-open", "first-connect"])
async def test_a_hanging_store_costs_one_request_the_limit_and_the_next_ones_nothing(
    store: ps_mod.PacketStore, server: tuple[str, str], caplog: pytest.LogCaptureFixture, pool_open: bool
) -> None:
    name, dsn = server
    if pool_open:
        await _match(_request())
    _docker("pause", name)
    lost = [_request() for _ in range(6)]
    with caplog.at_level(logging.WARNING, logger="engine.packet.packet_store"):
        answer, waited = await _match(lost[0])
        assert answer["candidates"] == [1]
        assert LIMIT - 0.1 <= waited < LIMIT + MARGIN
        for request in lost[1:]:
            answer, waited = await _match(request)
            assert answer["candidates"] == [1]
            assert waited < 0.2
    counted = [r.getMessage() for r in caplog.records if "pair not stored" in r.getMessage()]
    assert [m.rsplit("=", 1)[1] for m in counted] == ["1", "2", "3", "4", "5", "6"]
    assert "error_class=TimeoutError" in counted[0]

    _docker("unpause", name)
    await asyncio.sleep(ps_mod._RETRY_PAUSE_S)
    request = _request()
    await _match(request)
    assert await _rows(dsn, request) == 2
    assert [await _rows(dsn, r) for r in lost] == [0] * 6
    assert not store._given_up


async def test_requests_that_arrive_together_wait_no_longer_than_one(
    store: ps_mod.PacketStore, server: tuple[str, str]
) -> None:
    """More requests than the pool has connections: the wait for a connection counts too."""
    await _match(_request())
    _docker("pause", server[0])
    waits = [waited for _, waited in await asyncio.gather(*(_match(_request()) for _ in range(25)))]
    assert max(waits) < LIMIT + MARGIN


async def test_a_stopped_store_and_an_unknown_name_cost_no_answer(
    store: ps_mod.PacketStore, server: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    name, dsn = server
    await _match(_request())
    _docker("stop", "-t", "3", name)
    answer, waited = await _match(_request())
    assert answer["candidates"] == [1]
    assert waited < LIMIT + MARGIN
    await asyncio.sleep(ps_mod._RETRY_PAUSE_S)
    _, waited = await _match(_request())  # the pool has to connect anew
    assert waited < LIMIT + MARGIN

    _docker("start", name)
    await (await _connect(dsn)).close()
    await asyncio.sleep(ps_mod._RETRY_PAUSE_S)
    request = _request()
    await _match(request)
    assert await _rows(dsn, request) == 2

    monkeypatch.setattr(settings, "packet_store_dsn", "postgresql://postgres@no-such-host.invalid:5432/postgres")
    monkeypatch.setattr(ps_mod, "_pool_manager", ps_mod._PoolManager())
    answer, waited = await _match(_request())
    assert answer["candidates"] == [1]
    assert waited < LIMIT + MARGIN


async def test_a_pair_given_up_between_its_two_rows_leaves_neither(
    store: ps_mod.PacketStore, server: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    dsn = server[1]
    write_one = ps_mod._persist_one_packet
    written: list[str] = []

    async def hang_after_the_first(conn: Any, packet: Any, insert_sql: str, *, identity_dedup: bool) -> None:
        if written:
            await conn.execute("SELECT pg_sleep(20)")
        await write_one(conn, packet, insert_sql, identity_dedup=identity_dedup)
        written.append(str(packet.header.packet_id))

    monkeypatch.setattr(ps_mod, "_persist_one_packet", hang_after_the_first)
    request = _request()
    _, waited = await _match(request)
    assert written == [str(request.header.packet_id)]
    assert waited < LIMIT + MARGIN
    await asyncio.sleep(0.5)
    assert await _rows(dsn, request) == 0


async def test_a_refused_pair_does_not_pause_the_store(store: ps_mod.PacketStore, server: tuple[str, str]) -> None:
    """One bad row says nothing about the next: only an unreachable store is a reason to pause."""
    conn = await _connect(server[1])
    await conn.execute("ALTER TABLE packet_store ADD CONSTRAINT no_bad_tenant CHECK (actor_tenant <> 'bad')")
    try:
        bad = inflate_ingress(action="match", payload={}, tenant="bad", trace_id="tr-bad")
        with pytest.raises(asyncpg.CheckViolationError):
            await store.persist(bad, _answer_to(bad))
        request = _request()
        await _match(request)
        assert await _rows(server[1], request) == 2
    finally:
        await conn.execute("ALTER TABLE packet_store DROP CONSTRAINT no_bad_tenant")
        await conn.close()


async def test_an_outcome_neither_waits_longer_nor_fails_when_the_store_hangs(
    store: ps_mod.PacketStore, server: tuple[str, str]
) -> None:
    """An outcome reads its match, notes itself beside it and is stored: one limit for the three."""
    request = _request()
    await _match(request)
    _docker("pause", server[0])
    start = time.perf_counter()
    assert await store.get_match_response("tenant-a", "q_0123456789ab") is None
    assert not await store.record_outcome(
        match_packet_id=str(request.header.packet_id),
        tenant="tenant-a",
        outcome_id="o1",
        outcome="success",
        match_id="q_0123456789ab",
        candidate_id="c1",
        value=None,
        feedback_metadata=None,
    )
    await registration._persist(request, _answer_to(request))
    assert time.perf_counter() - start < LIMIT + MARGIN


def _answer_to(request: Any) -> Any:
    return deflate_egress(
        request=request,
        engine_data={"ok": True},
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
