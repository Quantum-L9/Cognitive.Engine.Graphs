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


async def record_pending(
    monkeypatch: pytest.MonkeyPatch, gate: RecordingGate, graph_driver: Any, *station_ids: str
) -> dict[str, str]:
    """One process (recovery off) syncs each station in turn while Gate refuses, then shuts down.

    Returns each station's stored pending key; Gate's record is cleared and it accepts again.
    """
    lifecycle = await boot(monkeypatch, recovery=False)
    try:
        gate.refuse = True
        for station_id in station_ids:
            await sync(_row(station_id))
    finally:
        await lifecycle.shutdown()
    gate.refuse = False
    gate.sent.clear()
    keys = {o["entity_id"]: o["pending_key"] for o in await obligations(graph_driver)}
    assert set(keys) == set(station_ids), keys
    return keys


def loader() -> Any:
    from engine.config.loader import DomainPackLoader

    return DomainPackLoader(config_path=str(settings.domains_root))


@pytest.mark.asyncio
async def test_p06_flag_off_boot_creates_no_recovery_task_and_delivers_nothing(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L7-4: with the flag off, boot is main's: no task, and a pending obligation stays as it was."""
    from engine.state import get_state

    graph_driver = boot_env
    await record_pending(monkeypatch, gate, graph_driver, "st-off")
    [before] = await obligations(graph_driver)
    lifecycle = await boot(monkeypatch, recovery=False)
    try:
        assert get_state().inference_recovery_task is None
        await asyncio.sleep(QUIET_SECONDS * 3)
        assert gate.sent == []
        assert await obligations(graph_driver) == [before]
    finally:
        await lifecycle.shutdown()
    assert get_state().inference_recovery_task is None


@pytest.mark.asyncio
async def test_p06_a_pass_retries_at_most_the_batch_size_oldest_first(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L7-6: the obligation sweep is bounded by ``graph_inference_recovery_batch_size``, oldest first."""
    from engine.feedback.obligation_recovery import run_pass

    graph_driver = boot_env
    keys = await record_pending(monkeypatch, gate, graph_driver, "st-b1", "st-b2", "st-b3")
    monkeypatch.setattr(settings, RECOVERY_FLAG, True)
    monkeypatch.setattr(settings, "graph_inference_recovery_batch_size", 2)
    cursors: dict[Any, Any] = {}
    await run_pass(graph_driver, loader(), cursors=cursors)
    assert gate.keys() == [keys["st-b1"], keys["st-b2"]]
    await run_pass(graph_driver, loader(), cursors=cursors)
    assert gate.keys() == [keys["st-b1"], keys["st-b2"], keys["st-b3"]]
    assert {o["status"] for o in await obligations(graph_driver)} == {"accepted"}


@pytest.mark.asyncio
async def test_p06_the_reconciler_is_bounded_by_the_batch_size_and_pages_on(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L7-6: three lost evaluations, batch 2: the first pass recovers two, the next the third, then nothing."""
    from engine.feedback.obligation_recovery import run_pass

    graph_driver = boot_env
    lifecycle = await boot(monkeypatch, recovery=False)
    try:
        for station_id in ("st-l1", "st-l2", "st-l3"):
            await lose_the_evaluation(monkeypatch, graph_driver, station_id)
    finally:
        await lifecycle.shutdown()
    monkeypatch.setattr(settings, RECOVERY_FLAG, True)
    monkeypatch.setattr(settings, "graph_inference_recovery_batch_size", 2)
    cursors: dict[Any, Any] = {}
    [first] = await run_pass(graph_driver, loader(), cursors=cursors)
    assert (first.evaluated, first.emitted) == (2, 2)
    assert [o["entity_id"] for o in await obligations(graph_driver)] == ["st-l1", "st-l2"]
    [second] = await run_pass(graph_driver, loader(), cursors=cursors)
    assert (second.evaluated, second.emitted) == (1, 1)
    [third] = await run_pass(graph_driver, loader(), cursors=cursors)  # wrapped: already evaluated
    assert (third.evaluated, third.emitted) == (2, 0)
    stored = await obligations(graph_driver)
    assert [o["entity_id"] for o in stored] == ["st-l1", "st-l2", "st-l3"]
    assert sorted(gate.keys()) == sorted(o["pending_key"] for o in stored)


@pytest.mark.asyncio
async def test_p06_obligations_that_keep_failing_do_not_starve_newer_ones(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review on #659: a delivery attempt does not move ``evaluated_at``, so the sweep pages on past a failing batch."""
    from engine.feedback.obligation_recovery import run_pass

    graph_driver = boot_env
    keys = await record_pending(monkeypatch, gate, graph_driver, "st-s1", "st-s2", "st-s3")
    monkeypatch.setattr(settings, RECOVERY_FLAG, True)
    monkeypatch.setattr(settings, "graph_inference_recovery_batch_size", 2)
    cursors: dict[Any, Any] = {}
    gate.refuse = True  # the two oldest fail again
    await run_pass(graph_driver, loader(), cursors=cursors)
    assert gate.keys() == [keys["st-s1"], keys["st-s2"]]
    gate.refuse = False
    gate.sent.clear()
    await run_pass(graph_driver, loader(), cursors=cursors)
    assert gate.keys()[0] == keys["st-s3"]  # the newer one is reached, not the failing pair again
    await run_pass(graph_driver, loader(), cursors=cursors)  # wrapped: the failing pair is retried
    assert sorted(gate.keys()) == sorted(keys.values())
    assert {o["status"] for o in await obligations(graph_driver)} == {"accepted"}


@pytest.mark.asyncio
async def test_p06_a_reconciler_page_beyond_the_trigger_cap_is_evaluated_in_chunks(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review on #659: ``evaluate_and_record`` takes at most ``MAX_TRIGGER_ENTITIES`` ids; none of a page is lost."""
    from engine.feedback.obligation_recovery import run_pass

    graph_driver = boot_env
    lifecycle = await boot(monkeypatch, recovery=False)
    try:
        for station_id in ("st-c1", "st-c2", "st-c3"):
            await lose_the_evaluation(monkeypatch, graph_driver, station_id)
    finally:
        await lifecycle.shutdown()
    monkeypatch.setattr(settings, RECOVERY_FLAG, True)
    monkeypatch.setattr(settings, "graph_inference_recovery_batch_size", 3)
    monkeypatch.setattr(trigger, "MAX_TRIGGER_ENTITIES", 2)  # the cap, made smaller than the batch
    [only] = await run_pass(graph_driver, loader())
    assert (only.evaluated, only.emitted) == (3, 3)
    assert [o["entity_id"] for o in await obligations(graph_driver)] == ["st-c1", "st-c2", "st-c3"]


@pytest.mark.asyncio
async def test_p06_a_sweep_never_reads_or_delivers_another_tenants_obligations(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L7-6: another tenant's obligation and entity in the same database are neither sent nor evaluated."""
    from engine.feedback.obligation_recovery import run_pass

    graph_driver = boot_env
    keys = await record_pending(monkeypatch, gate, graph_driver, "st-own")
    intruder = "another-tenant"
    await graph_driver.execute_query(
        cypher=(
            "CREATE (:Station {station_id: 'st-foreign', title: 'Foreign', postal_code: '10001', _tenant: $t}) "
            "CREATE (:CegInferenceObligation {tenant: $t, entity_type: 'Station', entity_id: 'st-foreign-2', "
            "status: 'pending', pending_key: 'foreign-key', attempts: 0, "
            "evaluated_at: datetime('2000-01-01T00:00:00Z'), pending_outputs_json: $outputs})"
        ),
        parameters={"t": intruder, "outputs": '[{"field": "region", "value": "x", "confidence": 0.9}]'},
        database=TENANT,
    )
    monkeypatch.setattr(settings, RECOVERY_FLAG, True)
    await run_pass(graph_driver, loader())
    assert gate.keys() == [keys["st-own"]]
    [foreign] = await obligations(graph_driver, tenant=intruder)
    assert (foreign["entity_id"], foreign["status"], foreign["attempts"]) == ("st-foreign-2", "pending", 0)
    assert [o["entity_id"] for o in await obligations(graph_driver)] == ["st-own"]


@pytest.mark.asyncio
async def test_p06_startup_is_not_blocked_when_neo4j_is_unreachable(
    boot_env: Any, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L7-6: startup returns with the task alive (its pass failed and is retried); shutdown cancels it."""
    from engine.state import get_state

    monkeypatch.setattr(settings, "neo4j_uri", "bolt://127.0.0.1:1")
    started = time.monotonic()
    lifecycle = await boot(monkeypatch, recovery=True)
    try:
        assert time.monotonic() - started < PASS_WAIT_SECONDS
        task = get_state().inference_recovery_task
        assert task is not None
        await asyncio.sleep(QUIET_SECONDS)
        assert not task.done()  # the failed pass was logged; the loop waits for the next one
        assert gate.sent == []
    finally:
        await lifecycle.shutdown()
    assert task.cancelled()
    assert get_state().inference_recovery_task is None


# --- L7-5: two processes sweep one database at once -------------------------------------------------

HOLD_SECONDS = 2.0
JOIN_TIMEOUT_SECONDS = 180.0


async def _sweep_worker(role: str, neo4j: dict[str, str], root: str, workdir: str) -> None:
    import os

    import engine.gate_egress
    from engine.config.loader import DomainPackLoader
    from engine.feedback.obligation_recovery import run_pass
    from engine.graph.driver import GraphDriver
    from tests.integration.test_obligation_delivery_order_multiprocess import _append, _wait_for

    sends_log = Path(workdir) / "sends.sends_log"
    os.environ["GATE_URL"] = "http://gate.test"
    settings.graph_inference_feedback_enabled = True
    settings.graph_inference_trigger_enabled = True
    settings.graph_inference_obligation_recovery_enabled = True

    async def emit(*, tenant: str, entity_id: str, results: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        _append(sends_log, f"start {entity_id} {os.getpid()}")
        await asyncio.sleep(HOLD_SECONDS)  # long enough for the other process's sweep to reach the claim
        _append(sends_log, f"arrive {entity_id} {os.getpid()}")
        n = len(results)
        return {
            "status": "ok",
            "sent_outputs": n,
            "payload": {"status": "accepted", "targets_queued": n},
            "idempotency_key": kwargs.get("idempotency_key"),
        }

    engine.gate_egress.emit_graph_inference_result = emit  # type: ignore[assignment]
    driver = GraphDriver(uri=neo4j["uri"], username=neo4j["user"], password=neo4j["password"])
    await driver.connect()
    try:
        (Path(workdir) / f"ready-{role}").touch()
        both = await _wait_for(lambda: all((Path(workdir) / f"ready-{r}").exists() for r in ("a", "b")), 60.0)
        if not both:
            msg = f"worker {role}: the other worker never became ready"
            raise RuntimeError(msg)
        await run_pass(driver, DomainPackLoader(config_path=root))
    finally:
        await driver.close()


def _run_sweep_worker(role: str, neo4j: dict[str, str], root: str, workdir: str) -> None:
    """Process entry point (spawned: a fresh interpreter, its own driver, ``EngineState`` and event loop)."""
    asyncio.run(_sweep_worker(role, neo4j, root, workdir))


@pytest.mark.asyncio
async def test_p06_two_concurrent_sweeps_deliver_one_emission_once(
    boot_env: Any,
    gate: RecordingGate,
    monkeypatch: pytest.MonkeyPatch,
    neo4j_container: dict[str, str],
    tmp_path: Path,
) -> None:
    """L7-5: two processes sweep the same pending obligation; the delivery claim lets one send it, once."""
    import multiprocessing

    from tests.integration.test_obligation_delivery_order_multiprocess import _events

    graph_driver = boot_env
    keys = await record_pending(monkeypatch, gate, graph_driver, "st-mp")
    assert settings.graph_inference_delivery_ordering_enabled  # the claim recovery goes through (default on)
    context = multiprocessing.get_context("spawn")
    neo4j = {key: neo4j_container[key] for key in ("uri", "user", "password")}
    workdir = tmp_path / "sweeps"
    workdir.mkdir()
    workers = [
        context.Process(
            target=_run_sweep_worker,
            args=(role, neo4j, str(settings.domains_root), str(workdir)),
            name=f"sweep-{role}",
        )
        for role in ("a", "b")
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        await asyncio.to_thread(worker.join, JOIN_TIMEOUT_SECONDS)
    assert [w.exitcode for w in workers] == [0, 0], [(w.name, w.exitcode) for w in workers]

    events = _events(workdir / "sends.sends_log")
    assert [(event, entity) for event, entity, _ in events] == [("start", "st-mp"), ("arrive", "st-mp")], events
    [after] = await obligations(graph_driver)
    assert after["status"] == "accepted", after
    assert after["pending_key"] == keys["st-mp"]
