"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, inference, feedback, gate, ordering]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-order on Neo4j (docs/campaigns/last-mile-11-30-26/lanes/l-obl-order.md, D29/D30/D33):
with ``graph_inference_delivery_ordering_enabled`` the stored obligation arbitrates which
sequence may be sent. Real Cypher on testcontainers Neo4j 5.18 Enterprise through the
TEST_ONLY PlasticOS pack; Gate is a recording double. Facility ids are graph refs
``res.partner:<id>``: the pack's Facility endpoint declares ``refnamespace: res.partner``
(1.7.0) and refuses any other id.

* a claim is refused while an earlier claim is unsettled, and for a sequence that is not
  the current ``emit_seq``; granted for the newest sequence when the earlier one was never
  claimed; a claim older than the lease is taken over (``claim_expired``), same key (D30);
* settle-then-schedule: a delivery deferred behind an in-flight send is sent once that
  send is recorded, after it;
* a superseded, never-claimed sequence is never sent;
* ``retry_pending`` goes through the claim.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.test_obligation_key_content import (
    BAND,
    LABEL,
    PLASTICOS,
    RecordingGate,
    _obligations,
    _row,
    _settled_sync,
    _spec,
    _sync,
    neo4j_pack,  # noqa: F401 - fixture
)

pytestmark = pytest.mark.integration


@pytest.fixture
def pack(neo4j_pack: Any) -> Any:  # noqa: F811 - the imported fixture, requested by name
    """Binds the pack's rules; ``neo4j_pack`` wipes the database afterwards."""
    return neo4j_pack


class HoldingGate(RecordingGate):
    """Records each send; while ``hold`` is set a send waits for ``release`` before it is answered."""

    def __init__(self) -> None:
        super().__init__()
        self.hold = False
        self.release = asyncio.Event()
        self.entered = asyncio.Event()

    async def execute(self, **kwargs: Any) -> Any:
        if self.hold:
            self.hold = False
            self.entered.set()
            await self.release.wait()
        return await super().execute(**kwargs)


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> HoldingGate:
    fake = HoldingGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", True)
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


async def _evaluate(graph_driver: Any, facility_id: str, monkeypatch: pytest.MonkeyPatch, **fields: Any) -> Any:
    """Write the node without the trigger, then evaluate and record it: an emission nobody sends yet."""
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)
    await _sync(_row(facility_id, **fields))
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    report = await trigger.evaluate_and_record(
        graph_driver, _spec([BAND]), tenant=PLASTICOS, label=LABEL, id_property="facility_id", ids=[facility_id]
    )
    [pending] = report.pending
    return pending


async def _claim(graph_driver: Any, facility_id: str, pending_key: str, seq: int, owner: str) -> bool:
    return None is not await trigger.claim_send(
        graph_driver,
        _spec([BAND]),
        tenant=PLASTICOS,
        label=LABEL,
        entity_id=facility_id,
        pending_key=pending_key,
        seq=seq,
        owner=owner,
    )


async def _age_claim(graph_driver: Any, facility_id: str) -> None:
    await graph_driver.execute_query(
        cypher=(
            "MATCH (o:CegInferenceObligation {tenant: $tenant, entity_type: $label, entity_id: $id}) "
            "SET o.claimed_at = datetime() - duration({seconds: $age})"
        ),
        parameters={
            "tenant": PLASTICOS,
            "label": LABEL,
            "id": facility_id,
            "age": trigger.delivery_claim_lease_seconds() + 1,
        },
        database=PLASTICOS,
    )


@pytest.mark.asyncio
async def test_the_claim_rules(
    pack: Any, gate: HoldingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pack([BAND])
    a = await _evaluate(graph_driver, "res.partner:1", monkeypatch, credit_score=650)
    assert await _claim(graph_driver, "res.partner:1", a.pending_key, 1, "w1")  # seq 1 claimed, not yet settled
    b = await _evaluate(graph_driver, "res.partner:1", monkeypatch, credit_score=750)
    [stored] = await _obligations(graph_driver, "res.partner:1")
    assert (stored["emit_seq"], stored["claimed_seq"], stored.get("settled_seq")) == (2, 1, None)
    assert not await _claim(graph_driver, "res.partner:1", b.pending_key, 2, "w2")  # an earlier claim is unsettled
    assert not await _claim(graph_driver, "res.partner:1", b.pending_key, 1, "w2")  # not the current emit_seq
    assert not await _claim(graph_driver, "res.partner:1", a.pending_key, 2, "w2")  # not the pending key
    zero_intake = "targets_queued=0 < sent=1"  # the marker retry_pending derives a new wire key from
    await graph_driver.execute_query(
        cypher="MATCH (o:CegInferenceObligation {tenant: $tenant, entity_id: $id}) SET o.last_detail = $detail",
        parameters={"tenant": PLASTICOS, "id": "res.partner:1", "detail": zero_intake},
        database=PLASTICOS,
    )
    await _age_claim(graph_driver, "res.partner:1")
    assert await _claim(graph_driver, "res.partner:1", b.pending_key, 2, "w2")  # past the lease: taken over
    [taken] = await _obligations(graph_driver, "res.partner:1")
    assert (taken["claimed_seq"], taken["settled_seq"], taken["claim_owner"]) == (2, 1, "w2")
    assert taken["claim_detail"] == "claim_expired"
    assert taken["last_detail"] == zero_intake  # the disposition is not overwritten by the takeover
    assert taken["pending_key"] == b.pending_key  # D30: the key is kept, no rotation

    # An earlier sequence that was never claimed was never on the wire: it is not waited for.
    c = await _evaluate(graph_driver, "res.partner:2", monkeypatch, credit_score=650)
    d = await _evaluate(graph_driver, "res.partner:2", monkeypatch, credit_score=750)
    assert c.pending_key != d.pending_key
    assert await _claim(graph_driver, "res.partner:2", d.pending_key, 2, "w1")
    assert gate.sent == []


@pytest.mark.asyncio
async def test_a_deferred_delivery_is_sent_after_the_in_flight_one_settles(
    pack: Any, gate: HoldingGate, graph_driver: Any
) -> None:
    await pack([BAND])
    gate.hold = True
    await _sync(_row("res.partner:3", credit_score=650))  # A: its send waits in Gate
    await asyncio.wait_for(gate.entered.wait(), timeout=10)
    await _sync(_row("res.partner:3", credit_score=750))  # B: claim refused while A is unsettled
    [during] = await _obligations(graph_driver, "res.partner:3")
    assert (during["emit_seq"], during["claimed_seq"]) == (2, 1)
    assert [s["payload"]["inference_outputs"][0]["confidence"] for s in gate.sent] == []
    gate.release.set()
    await trigger.drain_inflight()
    assert [s["payload"]["inference_outputs"][0]["confidence"] for s in gate.sent] == [0.6, 0.9]  # A, then B
    [after] = await _obligations(graph_driver, "res.partner:3")
    assert (after["emit_seq"], after["claimed_seq"], after["settled_seq"]) == (2, 2, 2)
    assert (after["status"], after["accepted_key"]) == ("accepted", after["pending_key"])
    assert gate.keys()[-1] == after["pending_key"]


@pytest.mark.asyncio
async def test_a_superseded_unclaimed_sequence_is_never_sent(
    pack: Any, gate: HoldingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pack([BAND])
    a = await _evaluate(graph_driver, "res.partner:4", monkeypatch, credit_score=650)
    b = await _evaluate(graph_driver, "res.partner:4", monkeypatch, credit_score=750)
    spec = _spec([BAND])
    stale = await trigger.deliver(graph_driver, spec, tenant=PLASTICOS, label=LABEL, pending=a)
    assert stale["delivery_status"] == "superseded"
    fresh = await trigger.deliver(graph_driver, spec, tenant=PLASTICOS, label=LABEL, pending=b)
    assert fresh["delivery_status"] == "accepted"
    assert gate.keys() == [b.pending_key]


@pytest.mark.asyncio
async def test_retry_pending_goes_through_the_claim(pack: Any, gate: HoldingGate, graph_driver: Any) -> None:
    await pack([BAND])
    gate.refuse = True
    await _settled_sync(_row("res.partner:5", credit_score=650))  # sent, refused: pending, its claim settled
    [refused] = await _obligations(graph_driver, "res.partner:5")
    assert (refused["status"], refused["claimed_seq"], refused["settled_seq"]) == ("pending", 1, 1)
    gate.refuse = False
    key = refused["pending_key"]
    assert await _claim(graph_driver, "res.partner:5", key, 1, "another-worker")  # someone else holds it
    spec = _spec([BAND])
    held = await trigger.retry_pending(graph_driver, spec, tenant=PLASTICOS, label=LABEL, entity_id="res.partner:5")
    assert held is not None
    assert held["delivery_status"] == "deferred"
    assert len(gate.sent) == 1  # only the refused first attempt
    await _age_claim(graph_driver, "res.partner:5")
    taken = await trigger.retry_pending(graph_driver, spec, tenant=PLASTICOS, label=LABEL, entity_id="res.partner:5")
    assert taken is not None
    assert taken["delivery_status"] == "accepted"
    assert gate.keys() == [key, key]  # D30: the takeover keeps the wire key


@pytest.mark.asyncio
async def test_a_retry_in_flight_holds_back_a_newer_sequence(
    pack: Any, gate: HoldingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-claim of an already settled sequence (a retry) is an open claim: a newer sequence waits for it.

    A comparison of sequences alone (claimed = settled) could not tell this re-claim from a settled one.
    """
    await pack([BAND])
    gate.refuse = True
    await _settled_sync(_row("res.partner:6", credit_score=650))  # sequence 1 sent once, refused, settled
    gate.refuse = False
    spec = _spec([BAND])
    gate.hold = True
    retry = asyncio.create_task(
        trigger.retry_pending(graph_driver, spec, tenant=PLASTICOS, label=LABEL, entity_id="res.partner:6")
    )
    await asyncio.wait_for(gate.entered.wait(), timeout=10)  # the retry of sequence 1 is in flight
    newer = await _evaluate(graph_driver, "res.partner:6", monkeypatch, credit_score=750)
    assert not await _claim(graph_driver, "res.partner:6", newer.pending_key, 2, "w2")
    gate.release.set()
    await retry
    await trigger.drain_inflight()  # the settle schedules the newer sequence
    a_key = gate.keys()[0]
    assert gate.keys() == [a_key, a_key, newer.pending_key]  # A refused, A retried, then B once
    [after] = await _obligations(graph_driver, "res.partner:6")
    assert (after["emit_seq"], after["settled_seq"], after["claim_open"]) == (2, 2, False)


@pytest.mark.asyncio
async def test_a_deferred_delivery_behind_a_holder_that_never_settles_is_sent_after_the_lease(
    pack: Any, gate: HoldingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CodeRabbit #631 (4760167135): the holder of A's claim crashed before recording anything. B is deferred
    behind it; the watcher retries once the lease (shortened here to 2 s) may have expired, the claim statement
    takes the stale claim over, and B is sent under its own key."""
    monkeypatch.setattr(trigger, "delivery_claim_lease_seconds", lambda: 2)
    await pack([BAND])
    a = await _evaluate(graph_driver, "res.partner:7", monkeypatch, credit_score=650)
    assert await _claim(graph_driver, "res.partner:7", a.pending_key, 1, "crashed-worker")  # never settled
    await _sync(_row("res.partner:7", credit_score=750))  # B: deferred, watched
    assert gate.sent == []
    await trigger.drain_inflight()  # the watcher runs to completion
    [after] = await _obligations(graph_driver, "res.partner:7")
    assert gate.keys() == [after["pending_key"]]  # B, once; A never left the crashed worker
    assert (after["emit_seq"], after["claimed_seq"], after["settled_seq"]) == (2, 2, 2)
    assert (after["status"], after["claim_open"]) == ("accepted", False)
