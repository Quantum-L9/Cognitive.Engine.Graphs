"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, recovery, inference, obligation, boot]
owner: engine-team
status: active
--- /L9_META ---

M2-L7 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P06): obligation recovery after an idle
restart, on a real Neo4j (the session testcontainer, neo4j:5.18-enterprise).

The engine boots through ``GraphLifecycle.startup`` exactly as the chassis does it, over a domains
root holding only the TEST_ONLY synthneutral pack (one inference rule,
``infer_geography_from_postal_code``, on ``Station.postal_code``). Gate is the recording double of
``tests/integration/test_obligation_key_content.py``; every statement is real Cypher.

* L7-1: a pending obligation recorded by one process is delivered once, under its stored key, by the
  next process to boot with ``graph_inference_obligation_recovery_enabled`` on, with no sync.
* L7-2 (characterization of today): an evaluation lost between the source commit and the obligation
  write is recovered by an identical resync.
* L7-3: the same lost evaluation is recovered with no resync, by the reconciler pass at boot.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.test_obligation_key_content import RecordingGate

pytestmark = pytest.mark.integration

TENANT = "synthneutral"
LABEL = "Station"
SPEC = Path(__file__).resolve().parents[2] / "fixtures" / "test_only_packs" / TENANT / "spec.yaml"
RECOVERY_FLAG = "graph_inference_obligation_recovery_enabled"
PASS_WAIT_SECONDS = 20.0
QUIET_SECONDS = 1.0


def _row(station_id: str, **fields: Any) -> dict[str, Any]:
    return {"station_id": station_id, "title": f"Station {station_id}", "postal_code": "10001", **fields}


async def _wipe(graph_driver: Any) -> None:
    await graph_driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


async def obligations(graph_driver: Any, tenant: str = TENANT) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        cypher="MATCH (o:CegInferenceObligation {tenant: $t}) RETURN properties(o) AS o ORDER BY o.entity_id",
        parameters={"t": tenant},
        database=TENANT,
    )
    return [dict(r["o"]) for r in rows]


def set_recovery(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    """Set the recovery flag where it exists; before M2-L7 there is no such setting (main's behaviour)."""
    if RECOVERY_FLAG in type(settings).model_fields:
        monkeypatch.setattr(settings, RECOVERY_FLAG, value)


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> RecordingGate:
    fake = RecordingGate()
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


@pytest_asyncio.fixture
async def boot_env(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[Any, None]:
    """A domains root holding only synthneutral, an empty database, the graph-read trigger on."""
    from engine.state import _reset_singleton

    await graph_driver.execute_query(
        cypher=f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )
    await _wipe(graph_driver)
    root = tmp_path / "domains"
    (root / TENANT).mkdir(parents=True)
    shutil.copy(SPEC, root / TENANT / "spec.yaml")
    monkeypatch.setattr(settings, "neo4j_uri", neo4j_container["uri"])
    monkeypatch.setattr(settings, "neo4j_username", neo4j_container["user"])
    monkeypatch.setattr(settings, "neo4j_password", neo4j_container["password"])
    monkeypatch.setattr(settings, "domains_root", root)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    set_recovery(monkeypatch, False)
    _reset_singleton()
    yield graph_driver
    _reset_singleton()
    await _wipe(graph_driver)


async def boot(monkeypatch: pytest.MonkeyPatch, *, recovery: bool) -> Any:
    """A fresh process: a new ``EngineState``, then ``GraphLifecycle.startup`` with the flag as given."""
    from engine.boot import GraphLifecycle
    from engine.state import _reset_singleton

    _reset_singleton()
    set_recovery(monkeypatch, recovery)
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    return lifecycle


async def sync(*rows: dict[str, Any]) -> None:
    from engine.handlers import handle_sync

    result = await handle_sync(TENANT, {"entity_type": "stations", "batch": list(rows)})
    assert result.get("status") in ("ok", "success"), result
    await trigger.drain_inflight()


async def wait_for(predicate: Callable[[], bool], seconds: float = PASS_WAIT_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.1)
    return predicate()


async def lose_the_evaluation(monkeypatch: pytest.MonkeyPatch, graph_driver: Any, station_id: str) -> None:
    """Commit the station, then fail the obligation write that follows the commit (P06(a))."""

    async def fail(*_args: Any, **_kwargs: Any) -> set[str]:
        msg = "injected: lost between the source commit and the obligation write"
        raise RuntimeError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(trigger, "record_evaluations", fail)
        await sync(_row(station_id))
    rows = await graph_driver.execute_query(
        cypher="MATCH (s:Station {station_id: $id}) RETURN count(s) AS c",
        parameters={"id": station_id},
        database=TENANT,
    )
    assert rows[0]["c"] == 1  # the source write committed
    assert await obligations(graph_driver) == []  # the evaluation was lost


@pytest.mark.asyncio
async def test_p06_pending_obligation_is_delivered_after_restart_without_a_resync(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph_driver = boot_env
    first = await boot(monkeypatch, recovery=False)
    try:
        gate.refuse = True
        await sync(_row("st-r1"))
    finally:
        await first.shutdown()
    [stored] = await obligations(graph_driver)
    assert stored["status"] in (trigger.STATUS_PENDING, trigger.STATUS_BLOCKED, trigger.STATUS_UNCONFIRMED), stored
    key = stored["pending_key"]
    assert key

    gate.refuse = False
    gate.sent.clear()
    second = await boot(monkeypatch, recovery=True)  # no sync from here on
    try:
        assert await wait_for(lambda: len(gate.sent) >= 1), "no delivery after the restart"
        await asyncio.sleep(QUIET_SECONDS)
        assert gate.keys() == [key]
        [after] = await obligations(graph_driver)
        assert after["status"] == "accepted", after
        assert after["pending_key"] == key
    finally:
        await second.shutdown()


@pytest.mark.asyncio
async def test_p06_evaluation_lost_between_commit_and_record_is_recovered_by_an_identical_resync(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CHARACTERIZATION of P06(a) on main: any later sync of the entity, an identical one included."""
    graph_driver = boot_env
    lifecycle = await boot(monkeypatch, recovery=False)
    try:
        await lose_the_evaluation(monkeypatch, graph_driver, "st-r2")
        assert gate.sent == []
        await sync(_row("st-r2"))  # the identical row again
        [only] = await obligations(graph_driver)
        assert only["entity_id"] == "st-r2"
        assert len(gate.sent) == 1
        assert gate.keys() == [only["pending_key"]]
    finally:
        await lifecycle.shutdown()


@pytest.mark.asyncio
async def test_p06_evaluation_lost_between_commit_and_record_is_recovered_without_any_resync(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph_driver = boot_env
    first = await boot(monkeypatch, recovery=False)
    try:
        await lose_the_evaluation(monkeypatch, graph_driver, "st-r3")
    finally:
        await first.shutdown()
    assert gate.sent == []

    second = await boot(monkeypatch, recovery=True)  # no sync from here on
    try:
        assert await wait_for(lambda: len(gate.sent) >= 1), "the lost evaluation was not recovered"
        await asyncio.sleep(QUIET_SECONDS)
        [only] = await obligations(graph_driver)
        assert only["entity_id"] == "st-r3"
        assert len(gate.sent) == 1
        assert gate.keys() == [only["pending_key"]]
        assert only["status"] == "accepted", only
    finally:
        await second.shutdown()
