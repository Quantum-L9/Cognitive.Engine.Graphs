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
it is a digest of the canonical bytes sent, not of the evidence revision
(docs/campaigns/last-mile-11-30-26/lanes/l-obl-key.md). Off (the default) keeps
today's payload and key byte for byte. Real-Neo4j behaviour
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


def test_the_flag_defaults_off() -> None:
    from engine.config.settings import Settings

    assert Settings.model_fields["graph_inference_content_key_enabled"].default is False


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


def test_flag_off_sends_todays_bytes_under_todays_key() -> None:
    row, sent = _row()
    provenance = f"ceg:graph:{REF}:{ENTITY}@{EVIDENCE[:16]}/rules@{RULES[:16]}"
    expected = [{**o, "provenance": provenance} for o in build_inference_outputs(ENTITY, [_finding()])]
    evaluation = trigger.Evaluation(ENTITY, EVIDENCE, RULES, [_finding()])
    assert sent.outputs == expected
    assert row["outputs_json"] == json.dumps(expected, sort_keys=True, default=str)
    assert sent.pending_key == trigger.obligation_key(TENANT, f"{REF}:{ENTITY}", evaluation)
    _, moved = _row(evidence=OTHER_EVIDENCE)
    assert moved.pending_key != sent.pending_key


# ── Revert to an earlier accepted set (CodeRabbit #622, comment 4754556063) ────


def _prior_after(row: dict[str, Any], *, accepted: bool) -> dict[str, Any]:
    """The obligation as stored once ``row`` was written and its delivery recorded."""
    prior = {
        "evidence_revision": row["evidence_revision"],
        "rule_revision": row["rule_revision"],
        "pending_key": row["pending_key"],
        "pending_findings_digest": row["findings_digest"],
        "outputs_json": row["outputs_json"],
    }
    if accepted:
        prior.update(accepted_key=row["pending_key"], accepted_findings_digest=row["findings_digest"])
    return prior


def _emit(prior: dict[str, Any], evidence: str, *findings: Any) -> tuple[dict[str, Any], Any]:
    evaluation = trigger.Evaluation(
        entity_id=ENTITY, evidence_revision=evidence, rule_revision=RULES, findings=list(findings)
    )
    assert trigger.decide(prior or None, evaluation) == trigger.DECISION_EMIT
    return trigger._evaluation_row(
        tenant=TENANT, ref_prefix=REF, entity_id=ENTITY, prior=prior, evaluation=evaluation, decision=trigger.DECISION_EMIT
    )


def test_a_revert_to_an_earlier_accepted_set_is_not_sent_under_that_sets_old_key(content_key_on: None) -> None:
    """A accepted, then B accepted, then A again: the second A must reach EIE.

    Gate answers a same-key packet from its terminal-success cache (86400 s) and EIE's
    intake is unique on (tenant, sha256(key | fact)) for 7 days, so re-sending A under
    A's first key is dropped by both receivers and EIE keeps B.
    """
    a, b = _finding(value="Northeast"), _finding(value="South")
    row_a1, sent_a1 = _emit({}, "1" * 64, a)
    row_b, sent_b = _emit(_prior_after(row_a1, accepted=True), "2" * 64, b)
    _, sent_a2 = _emit(_prior_after(row_b, accepted=True), "3" * 64, a)
    assert sent_a2.outputs == sent_a1.outputs  # byte-identical content ...
    assert sent_a2.pending_key != sent_a1.pending_key  # ... but not the key Gate cached A's success under
    assert sent_a2.pending_key != sent_b.pending_key
