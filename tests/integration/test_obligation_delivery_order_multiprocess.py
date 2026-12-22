"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, inference, feedback, gate, ordering, multiprocess]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-order, the D33 witness: two OS processes (production runs 4 uvicorn workers in
one container) deliver the same obligation through one real Neo4j, with a stub emitter
that appends each send's start and arrival to a shared sends_log, so the sends_log is arrival order.

1. Worker 1 syncs A (credit band "rated", confidence 0.6); its send of A starts and is held
   until it sees B arrive, or for ``HOLD_SECONDS``.
2. Worker 2 waits for A's send to start, then syncs B (confidence 0.9) and delivers it.

Flag off (main): worker 2 sends B while A is in flight, so B arrives and then A arrives
after it: an older send lands after a newer one for the same obligation (#624).
Flag on: worker 2's claim is refused while A's claim is unsettled, A arrives, its record
settles the claim and schedules B, so B starts only after A arrived: sends arrive in
``emit_seq`` order and never overlap.

The sequencing is by marker (A started, B arrived), not by sleeps, so the flag-off run
reproduces the defect deterministically; the flag-on run waits ``HOLD_SECONDS`` once.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import time
from pathlib import Path
from typing import Any

import pytest

from tests.integration.test_obligation_key_content import (
    BAND,
    _bind,
    _obligations,
    _row,
    _sync,
    neo4j_pack,  # noqa: F401 - fixture
)

pytestmark = pytest.mark.integration

# A graph ref: the pack's Facility endpoint declares refnamespace res.partner (1.7.0) and refuses any other id.
FACILITY = "res.partner:8"
HOLD_SECONDS = 5.0
START_TIMEOUT_SECONDS = 60.0
JOIN_TIMEOUT_SECONDS = 180.0


@pytest.fixture
def pack(neo4j_pack: Any) -> Any:  # noqa: F811 - the imported fixture, requested by name
    return neo4j_pack


def _append(sends_log: Path, line: str) -> None:
    with sends_log.open("a", encoding="utf-8") as handle:  # one short O_APPEND write per event
        handle.write(f"{line}\n")
        handle.flush()


def _events(sends_log: Path) -> list[tuple[str, str, int]]:
    """``(event, send, pid)`` in sends_log (= arrival) order; ``send`` is A or B."""
    if not sends_log.exists():
        return []
    rows = [line.split() for line in sends_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [(event, send, int(pid)) for event, send, pid in rows]


async def _wait_for(predicate: Any, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return False


async def _worker(role: str, neo4j: dict[str, str], ordering: bool, workdir: str) -> None:
    from engine.config.settings import settings
    from engine.feedback import graph_inference_trigger as trigger
    from engine.graph.driver import GraphDriver

    sends_log = Path(workdir) / "sends.sends_log"
    b_arrived = Path(workdir) / "B.arrived"
    os.environ["GATE_URL"] = "http://gate.test"
    settings.graph_inference_feedback_enabled = True
    settings.graph_inference_trigger_enabled = True
    settings.graph_inference_content_key_enabled = True
    settings.graph_inference_delivery_ordering_enabled = ordering

    async def emit(*, tenant: str, entity_id: str, results: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        send = "A" if results[0]["confidence"] == 0.6 else "B"
        _append(sends_log, f"start {send} {os.getpid()}")
        if send == "A":
            await _wait_for(b_arrived.exists, HOLD_SECONDS)
        _append(sends_log, f"arrive {send} {os.getpid()}")
        if send == "B":
            b_arrived.touch()
        n = len(results)
        return {
            "status": "ok",
            "sent_outputs": n,
            "payload": {"status": "accepted", "targets_queued": n},
            "idempotency_key": kwargs.get("idempotency_key"),
        }

    import engine.gate_egress

    engine.gate_egress.emit_graph_inference_result = emit  # type: ignore[assignment]
    driver = GraphDriver(uri=neo4j["uri"], username=neo4j["user"], password=neo4j["password"])
    await driver.connect()
    try:
        await _bind(driver, [BAND])
        if role == "second":
            started = await _wait_for(
                lambda: any(e[:2] == ("start", "A") for e in _events(sends_log)), START_TIMEOUT_SECONDS
            )
            if not started:
                msg = "worker 2: A's send never started"
                raise RuntimeError(msg)
        await _sync(_row(FACILITY, credit_score=650 if role == "first" else 750))
        await trigger.drain_inflight()
    finally:
        await driver.close()


def _run_worker(role: str, neo4j: dict[str, str], ordering: bool, workdir: str) -> None:
    """Process entry point (spawned: a fresh interpreter, its own driver, engine state and event loop)."""
    asyncio.run(_worker(role, neo4j, ordering, workdir))


@pytest.mark.asyncio
@pytest.mark.parametrize("ordering", [False, True], ids=["flag-off-reproduces", "flag-on-ordered"])
async def test_two_workers_deliver_one_obligation(
    pack: Any, graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, ordering: bool
) -> None:
    await pack([BAND])
    context = multiprocessing.get_context("spawn")
    neo4j = {key: neo4j_container[key] for key in ("uri", "user", "password")}
    workers = [
        context.Process(target=_run_worker, args=(role, neo4j, ordering, str(tmp_path)), name=f"worker-{role}")
        for role in ("first", "second")
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        await asyncio.to_thread(worker.join, JOIN_TIMEOUT_SECONDS)
    assert [w.exitcode for w in workers] == [0, 0], [(w.name, w.exitcode) for w in workers]

    events = _events(tmp_path / "sends.sends_log")
    order = [(event, send) for event, send, _ in events]
    pids = {send: pid for event, send, pid in events if event == "start"}
    assert len({w.pid for w in workers}) == 2
    [obligation] = await _obligations(graph_driver, FACILITY)

    if not ordering:
        # The defect (#624): B started and arrived while A was in flight; A, the older send, lands last.
        assert order == [("start", "A"), ("start", "B"), ("arrive", "B"), ("arrive", "A")], order
        assert pids["A"] != pids["B"]  # two processes sent for one obligation
        return
    # Ordered and non-overlapping: B starts only after A arrived, once, in emit_seq order.
    assert order == [("start", "A"), ("arrive", "A"), ("start", "B"), ("arrive", "B")], order
    assert (obligation["emit_seq"], obligation["claimed_seq"], obligation["settled_seq"]) == (2, 2, 2)
    assert obligation["status"] == "accepted"
