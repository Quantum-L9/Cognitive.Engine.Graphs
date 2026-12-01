"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, inference, feedback, gate, idempotency]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-key: the graph-inference obligation key is what CEG sends as the
packet header ``idempotency_key``, and with ``graph_inference_content_key_enabled``
(the default) it is sha256 over the canonical bytes sent chained with the
previous sent key, not over the evidence revision; identical pending bytes keep
their stored key (docs/campaigns/last-mile-11-30-26/lanes/l-obl-key.md, D24/D25).
Off keeps today's payload and key byte for byte. Real-Neo4j behaviour
lives in tests/integration/test_obligation_key_content.py.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from constellation_node_sdk.gate.client import GateClient
from constellation_node_sdk.gate.config import GateClientConfig

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from engine.gate_egress import build_inference_outputs, emit_graph_inference_result
from engine.inference_rule_registry import InferenceResult

if TYPE_CHECKING:
    from constellation_node_sdk import TransportPacket

pytestmark = pytest.mark.unit


class CapturingGateClient(GateClient):
    """The SDK's own client up to the wire: root packet built as in production, then captured."""

    def __init__(self) -> None:
        super().__init__(GateClientConfig(gate_url="http://gate.test", local_node="ceg"))
        self.packets: list[TransportPacket] = []

    async def send_to_gate(self, packet: TransportPacket) -> Any:
        self.packets.append(packet)
        response = MagicMock(header=MagicMock(packet_id="pkt", packet_type="response", correlation_id=None))
        response.payload = {"status": "accepted", "targets_queued": len(packet.payload["inference_outputs"])}
        return response


@pytest.mark.asyncio
async def test_the_obligation_key_is_the_packet_header_idempotency_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = CapturingGateClient()
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: client)
    key = "ceg:graph-inference:t1:Facility:f-1:0123456789abcdef01234567"
    finding = {"field": "region", "value": "Northeast", "confidence": 0.82, "rule": "r"}

    result = await emit_graph_inference_result(tenant="t1", entity_id="f-1", results=[finding], idempotency_key=key)

    [packet] = client.packets
    assert packet.header.idempotency_key == key
    assert result["idempotency_key"] == key


# ── Content-derived key (flag on) and byte-identity (flag off) ─────────────────

TENANT, REF, ENTITY = "t1", "Facility", "f-1"
EVIDENCE, OTHER_EVIDENCE, RULES = "e" * 64, "f" * 64, "r" * 64


def _finding(field: str = "region", value: object = "Northeast", confidence: float = 0.82, rule: str = "geo") -> Any:
    return InferenceResult(field, value, confidence, rule, rationale="US zip=10001")


def _row(
    *findings: Any, evidence: str = EVIDENCE, tenant: str = TENANT, entity: str = ENTITY
) -> tuple[dict[str, Any], Any]:
    evaluation = trigger.Evaluation(
        entity_id=entity, evidence_revision=evidence, rule_revision=RULES, findings=list(findings or [_finding()])
    )
    return trigger._evaluation_row(
        tenant=tenant, ref_prefix=REF, entity_id=entity, prior={}, evaluation=evaluation, decision=trigger.DECISION_EMIT
    )


@pytest.fixture
def content_key_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)


def test_the_flag_defaults_on() -> None:
    from engine.config.settings import Settings

    assert Settings.model_fields["graph_inference_content_key_enabled"].default is True


def test_identical_content_keeps_its_key_across_an_evidence_revision_change(content_key_on: None) -> None:
    (row_a, sent_a), (row_b, sent_b) = _row(evidence=EVIDENCE), _row(evidence=OTHER_EVIDENCE)
    assert sent_a.pending_key == sent_b.pending_key == row_a["pending_key"] == row_b["pending_key"]
    assert sent_a.outputs == sent_b.outputs
    assert row_a["evidence_revision"] != row_b["evidence_revision"]  # still recorded for audit


@pytest.mark.parametrize(
    ("change", "kwargs"),
    [
        ("value", {"findings": [_finding(value="South")]}),
        ("rule", {"findings": [_finding(rule="geo2")]}),
        ("confidence", {"findings": [_finding(confidence=0.83)]}),
        ("entity", {"entity": "f-2"}),
        ("tenant", {"tenant": "t2"}),
    ],
)
def test_any_change_the_receiver_acts_on_is_a_new_key(content_key_on: None, change: str, kwargs: dict) -> None:
    _, base = _row()
    findings = kwargs.pop("findings", [])
    _, changed = _row(*findings, **kwargs)
    assert changed.pending_key != base.pending_key, change


def test_the_key_is_the_digest_of_the_canonical_bytes_sent(content_key_on: None) -> None:
    row, sent = _row()
    assert sent.pending_key == trigger.content_key(TENANT, f"{REF}:{ENTITY}", sent.outputs)
    assert all(EVIDENCE[:16] not in o["provenance"] for o in sent.outputs)
    assert [o["provenance"] for o in sent.outputs] == [f"ceg:graph:{REF}:{ENTITY}/rules@{RULES[:16]}"]
    assert json.loads(row["outputs_json"]) == sent.outputs


def test_canonicalisation_is_independent_of_finding_and_key_order(content_key_on: None) -> None:
    a, b = _finding(field="region", rule="geo"), _finding(field="tier", value="mid", rule="size")
    _, forward = _row(a, b)
    _, backward = _row(b, a)
    assert forward.pending_key == backward.pending_key
    assert forward.outputs == backward.outputs  # sent in the defined order too
    reordered = [dict(reversed(list(o.items()))) for o in forward.outputs]
    assert trigger.content_key(TENANT, f"{REF}:{ENTITY}", reordered) == forward.pending_key


def test_flag_off_sends_todays_bytes_under_todays_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    row, sent = _row()
    provenance = f"ceg:graph:{REF}:{ENTITY}@{EVIDENCE[:16]}/rules@{RULES[:16]}"
    expected = [{**o, "provenance": provenance} for o in build_inference_outputs(ENTITY, [_finding()])]
    evaluation = trigger.Evaluation(ENTITY, EVIDENCE, RULES, [_finding()])
    assert sent.outputs == expected
    assert row["outputs_json"] == json.dumps(expected, sort_keys=True, default=str)
    assert sent.pending_key == trigger.obligation_key(TENANT, f"{REF}:{ENTITY}", evaluation)
    _, moved = _row(evidence=OTHER_EVIDENCE)
    assert moved.pending_key != sent.pending_key


# ── Chained key (D24): revert to an earlier set, restart, resend ───────────────
# CodeRabbit #622 (comment 4754556063): with a pure content key, A -> B -> A re-sent A
# under A's first key; Gate answers that key from its terminal-success cache (86400 s)
# and EIE's intake is unique on (tenant, sha256(key | fact)) for 7 days, so the revert
# never reached EIE. D24: identical pending bytes reuse the stored pending key; any other
# emission is keyed sha256(canonical bytes || previous sent key).


def _store(prior: dict[str, Any], row: dict[str, Any], *, status: str, sent: bool = True) -> dict[str, Any]:
    """The obligation as ``record_evaluations`` then ``record_delivery`` leave it, JSON round-tripped
    (what a restarted process reads back: nothing is carried in process memory). ``sent``: the delivery
    left CEG, so ``last_sent_key`` / ``last_sent_outputs_digest`` record it (D31)."""
    stored = {
        **prior,
        "evidence_revision": row["evidence_revision"],
        "rule_revision": row["rule_revision"],
        "decision": row["decision"],
        "status": status,
        "pending_key": row["pending_key"],
        "pending_findings_digest": row["findings_digest"],
        "pending_outputs_json": row["outputs_json"],
    }
    if sent and row.get("chain_checked"):
        stored.update(
            last_sent_key=row["pending_key"],
            last_sent_outputs_digest=trigger.outputs_digest(json.loads(row["outputs_json"])),
        )
    if status == "accepted":
        stored.update(accepted_key=row["pending_key"], accepted_findings_digest=row["findings_digest"])
    return json.loads(json.dumps(stored))


def _emit(prior: dict[str, Any], evidence: str, *findings: Any) -> tuple[dict[str, Any], Any]:
    evaluation = trigger.Evaluation(
        entity_id=ENTITY, evidence_revision=evidence, rule_revision=RULES, findings=list(findings)
    )
    assert trigger.decide(prior or None, evaluation) == trigger.DECISION_EMIT
    return trigger._evaluation_row(
        tenant=TENANT,
        ref_prefix=REF,
        entity_id=ENTITY,
        prior=prior,
        evaluation=evaluation,
        decision=trigger.DECISION_EMIT,
    )


A, B = _finding(value="Northeast"), _finding(value="South")


@pytest.mark.parametrize("b_status", ["accepted", "unconfirmed"])
def test_a_then_b_then_a_is_three_distinct_keys(content_key_on: None, b_status: str) -> None:
    """B accepted, and B Gate-success but recorded unconfirmed by CEG (A likewise, so A re-emits)."""
    row_a1, sent_a1 = _emit({}, "1" * 64, A)
    stored = _store({}, row_a1, status=b_status)
    row_b, sent_b = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status=b_status)
    _, sent_a2 = _emit(stored, "3" * 64, A)
    assert sent_a2.outputs == sent_a1.outputs  # byte-identical content ...
    assert len({sent_a1.pending_key, sent_b.pending_key, sent_a2.pending_key}) == 3  # ... three keys


def test_the_key_chains_the_previous_sent_key(content_key_on: None) -> None:
    row_a, sent_a = _emit({}, "1" * 64, A)
    assert sent_a.pending_key == trigger.content_key(TENANT, f"{REF}:{ENTITY}", sent_a.outputs)  # empty previous
    _, sent_b = _emit(_store({}, row_a, status="accepted"), "2" * 64, B)
    assert sent_b.pending_key == trigger.content_key(
        TENANT, f"{REF}:{ENTITY}", sent_b.outputs, previous_key=sent_a.pending_key
    )


@pytest.mark.parametrize("status", ["pending", "unconfirmed", "partial"])
def test_identical_pending_content_keeps_its_key_across_revision_and_restart(content_key_on: None, status: str) -> None:
    row_a, sent_a = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status=status)  # read back as a restarted process would
    row_again, sent_again = _emit(stored, "2" * 64, A)
    assert sent_again.pending_key == sent_a.pending_key
    assert row_again["prior_pending_key"] == sent_a.pending_key  # the compare-and-set guards the chain read
    assert row_again["prior_last_sent_key"] == sent_a.pending_key


def _no_findings(stored: dict[str, Any], evidence: str) -> dict[str, Any]:
    """What a ``no_findings`` write leaves: pending retired, ``last_sent_*`` untouched (D28, D31)."""
    retired = {
        **stored,
        "evidence_revision": evidence,
        "decision": "no_findings",
        "status": "no_findings",
        "pending_key": None,
        "pending_findings_digest": None,
        "pending_outputs_json": None,
    }
    return json.loads(json.dumps(retired))


def test_retired_content_that_was_sent_returns_under_its_sent_key(content_key_on: None) -> None:
    """D31 rule 2: A sent, then no findings (pending retired), then A: the bytes equal the last sent
    bytes, so A's sent key (Gate and EIE dedup the resend; EIE still holds A)."""
    row_a, sent_a = _emit({}, "1" * 64, A)
    retired = _no_findings(_store({}, row_a, status="pending"), "2" * 64)
    _, sent_again = _emit(retired, "3" * 64, A)
    assert sent_again.pending_key == sent_a.pending_key


def test_retired_content_never_sent_is_keyed_afresh(content_key_on: None) -> None:
    row_a, sent_a = _emit({}, "1" * 64, A)
    retired = _no_findings(_store({}, row_a, status="pending", sent=False), "2" * 64)
    _, sent_again = _emit(retired, "3" * 64, A)
    assert (
        sent_again.pending_key == sent_a.pending_key == trigger.content_key(TENANT, f"{REF}:{ENTITY}", sent_a.outputs)
    )  # nothing was sent: the first emission's key, empty previous key


def test_a_legacy_obligation_chains_its_stored_key(content_key_on: None) -> None:
    """Written before this flag (no last_sent_key): its stored key is the last one sent."""
    legacy = {"evidence_revision": "0" * 64, "rule_revision": RULES, "pending_key": "ceg:legacy", "status": "pending"}
    _, sent = _emit(legacy, "1" * 64, A)
    assert sent.pending_key == trigger.content_key(TENANT, f"{REF}:{ENTITY}", sent.outputs, previous_key="ceg:legacy")


def test_flag_off_rows_skip_the_chain_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    row, _ = _emit({}, "1" * 64, A)
    assert row["chain_checked"] is False


# ── D27: a return to the accepted set while a later emission is outstanding ────


@pytest.mark.parametrize("b_status", ["unconfirmed", "partial", "pending"])
def test_back_to_the_accepted_set_with_b_outstanding_emits_under_a_new_key(content_key_on: None, b_status: str) -> None:
    """A accepted, B sent (Gate may have succeeded; CEG recorded it not accepted), then A: EIE may hold B,
    so A is emitted again, under a new chained key."""
    row_a, sent_a = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="accepted")
    row_b, sent_b = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status=b_status)
    assert stored["accepted_findings_digest"] == row_a["findings_digest"]
    _, sent_a2 = _emit(stored, "3" * 64, A)
    assert sent_a2.outputs == sent_a.outputs
    assert len({sent_a.pending_key, sent_b.pending_key, sent_a2.pending_key}) == 3


def test_back_to_the_accepted_set_with_nothing_outstanding_is_same_findings(content_key_on: None) -> None:
    row_a, _ = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="accepted")
    retired = {**stored, "evidence_revision": "2" * 64, "pending_key": None, "pending_findings_digest": None}
    evaluation = trigger.Evaluation(ENTITY, "3" * 64, RULES, [A])
    assert trigger.decide(retired, evaluation) == trigger.DECISION_SAME_FINDINGS
    assert trigger.decide(stored, evaluation) == trigger.DECISION_SAME_FINDINGS  # pending is the accepted set


def test_flag_off_back_to_the_accepted_set_is_same_findings_as_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    row_a, _ = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="accepted")
    row_b, _ = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status="unconfirmed")
    evaluation = trigger.Evaluation(ENTITY, "3" * 64, RULES, [A])
    assert trigger.decide(stored, evaluation) == trigger.DECISION_SAME_FINDINGS


def test_an_empty_evaluation_does_not_hide_an_outstanding_emission(content_key_on: None) -> None:
    """CodeRabbit #622 (4757974446): A accepted, B sent and recorded unconfirmed, then no findings
    (``record_evaluations`` clears the pending digest), then A: B may still be at EIE, so A is emitted."""
    row_a, _ = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="accepted")
    row_b, _ = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status="unconfirmed")
    empty = trigger.Evaluation(ENTITY, "3" * 64, RULES, [])
    assert trigger.decide(stored, empty) == trigger.DECISION_NO_FINDINGS
    stored = {
        **stored,
        "evidence_revision": "3" * 64,
        "status": "no_findings",
        "pending_key": None,
        "pending_findings_digest": None,
        "pending_outputs_json": None,
    }
    assert trigger.decide(stored, trigger.Evaluation(ENTITY, "4" * 64, RULES, [A])) == trigger.DECISION_EMIT


def test_a_legacy_row_keeps_the_pending_digest_test(content_key_on: None) -> None:
    """D28: a row written before ``last_sent_key`` existed falls back to D27's pending-digest test."""
    evaluation = trigger.Evaluation(ENTITY, "9" * 64, RULES, [A])
    legacy = {
        "evidence_revision": "1" * 64,
        "rule_revision": RULES,
        "accepted_findings_digest": evaluation.findings_digest,
    }
    assert trigger.decide(legacy, evaluation) == trigger.DECISION_SAME_FINDINGS
    assert trigger.decide(legacy | {"pending_findings_digest": "b"}, evaluation) == trigger.DECISION_EMIT


# ── Review of #623 (held with the master): R4, R1 ──────────────────────────────


def _pre_flag_pending(status: str) -> dict[str, Any]:
    """An obligation stored before ``graph_inference_content_key_enabled`` existed: flag-off bytes and key,
    no ``last_sent_key``."""
    evaluation = trigger.Evaluation(ENTITY, "1" * 64, RULES, [A])
    row, _ = trigger._evaluation_row(
        tenant=TENANT, ref_prefix=REF, entity_id=ENTITY, prior={}, evaluation=evaluation, decision=trigger.DECISION_EMIT
    )
    stored = {
        "evidence_revision": row["evidence_revision"],
        "rule_revision": row["rule_revision"],
        "status": status,
        "pending_key": row["pending_key"],
        "pending_findings_digest": row["findings_digest"],
        "pending_outputs_json": row["outputs_json"],
    }
    return json.loads(json.dumps(stored))


@pytest.mark.parametrize("status", ["pending", "unconfirmed"])
def test_r4_identical_resend_of_a_pre_flag_obligation_keeps_its_stored_key(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    stored = _pre_flag_pending(status)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    _, sent = _emit(stored, "2" * 64, A)  # same findings; the evidence moved
    assert sent.pending_key == stored["pending_key"]


def test_r1_a_sent_then_b_never_sent_then_a_reuses_a_key(content_key_on: None) -> None:
    """D31: A sent and recorded unconfirmed; B recorded pending but never sent; back to A: A's key."""
    row_a, sent_a = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="unconfirmed")
    row_b, sent_b = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status="pending", sent=False)  # B never left CEG
    _, sent_a2 = _emit(stored, "3" * 64, A)
    assert sent_a2.pending_key == sent_a.pending_key != sent_b.pending_key


def test_r1_last_sent_digest_survives_a_no_findings_write_and_a_restart(content_key_on: None) -> None:
    row_a, sent_a = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="unconfirmed")
    row_b, _ = _emit(stored, "2" * 64, B)
    stored = _no_findings(_store(stored, row_b, status="pending", sent=False), "3" * 64)  # JSON round-tripped
    assert stored["last_sent_key"] == sent_a.pending_key
    assert stored["last_sent_outputs_digest"] == trigger.outputs_digest(sent_a.outputs)
    _, sent_a2 = _emit(stored, "4" * 64, A)
    assert sent_a2.pending_key == sent_a.pending_key


def test_pending_bytes_take_precedence_over_last_sent_bytes(content_key_on: None) -> None:
    """D31 rule order: (1) stored pending bytes, (2) last sent bytes, (3) chained."""
    row_a, sent_a = _emit({}, "1" * 64, A)
    stored = _store({}, row_a, status="unconfirmed")
    row_b, sent_b = _emit(stored, "2" * 64, B)
    stored = _store(stored, row_b, status="pending", sent=False)
    _, again_b = _emit(stored, "3" * 64, B)
    assert again_b.pending_key == sent_b.pending_key  # rule 1, though A is the last sent
    assert sent_b.pending_key == trigger.content_key(
        TENANT, f"{REF}:{ENTITY}", sent_b.outputs, previous_key=sent_a.pending_key
    )  # rule 3 for B's first emission


def test_an_evaluation_never_writes_the_last_sent_fields() -> None:
    """D31: ``last_sent_*`` is written only with a send (``record_delivery``); evaluation only compares it."""
    import inspect

    writes = inspect.getsource(trigger.record_evaluations).split("AS emit", 1)[1]
    assert "last_sent" not in writes


class _DeliveryDriver:
    """Answers ``read_obligations`` with one active obligation and records every statement's parameters."""

    def __init__(self, pending_key: str) -> None:
        self.pending_key = pending_key
        self.deliveries: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> Any:
        if "read_obligations" in cypher:
            return [{"entity_id": ENTITY, "obligation": {"pending_key": self.pending_key}}]
        if "claim_send" in cypher:  # l-obl-order (D38): the claim is granted
            return [{"claim_id": parameters["claim_id"]}]
        if "record_delivery" in cypher:
            self.deliveries.append(parameters)
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flag", "dispatch", "recorded"),
    [
        (True, {"status": "ok", "sent_outputs": 1, "payload": {"status": "accepted", "targets_queued": 1}}, True),
        (True, {"status": "ok", "sent_outputs": 1, "payload": {}}, True),  # unconfirmed: it left CEG
        (True, {"status": "failed", "error": "timeout"}, True),  # may have reached Gate
        (True, {"status": "failed", "error": "gate_not_configured"}, False),  # never left CEG
        (False, {"status": "ok", "sent_outputs": 1, "payload": {"status": "accepted", "targets_queued": 1}}, False),
    ],
    ids=["accepted", "unconfirmed", "failed", "blocked", "flag-off"],
)
async def test_a_delivery_records_the_send_with_its_outputs_digest(
    monkeypatch: pytest.MonkeyPatch, flag: bool, dispatch: dict[str, Any], recorded: bool
) -> None:
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", flag)
    _, pending = _emit({}, "1" * 64, A)

    async def emit(**kwargs: Any) -> dict[str, Any]:
        return dispatch

    monkeypatch.setattr("engine.gate_egress.emit_graph_inference_result", emit)
    driver = _DeliveryDriver(pending.pending_key)
    spec = MagicMock()
    await trigger.deliver(driver, spec, tenant=TENANT, label=REF, pending=pending)
    [params] = driver.deliveries
    expected = trigger.outputs_digest(pending.outputs) if recorded else None
    assert params["sent_outputs_digest"] == expected
    assert params["pending_key"] == pending.pending_key
