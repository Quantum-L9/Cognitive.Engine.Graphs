"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, inference, feedback, gate, idempotency]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-key on Neo4j: the graph-inference obligation's idempotency key (what
CEG sends as the packet header ``idempotency_key``) follows the content CEG
sends, not the evidence revision, with ``graph_inference_content_key_enabled``
on (the default since D25; the last test pins that off keeps today's revision-bound key).

Gate caches a terminal success per (tenant, action, idempotency_key) and answers
a same-key packet from that cache; EIE keys intake on the header key plus the
fact. So an unaccepted obligation re-sent with byte-identical content must reuse
its key, and any change to what the receiver acts on (a value, a rule, the
entity, the tenant, a confidence) must produce a new one
(docs/campaigns/last-mile-11-30-26/lanes/l-obl-key.md).

Runs ``handle_sync`` on the TEST_ONLY PlasticOS pack (Facility, with a declared
``postal_code``) against testcontainers-neo4j through the real sync, inference
and delivery path. Gate is a recording double that can refuse; every other
statement is real Cypher.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
import yaml
from constellation_node_sdk import GateClientError

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from engine.inference_rule_registry import _RULE_REGISTRY, InferenceResult, register_inference_rule

pytestmark = pytest.mark.integration

PLASTICOS = "plasticos"
LABEL = "Facility"
SPEC = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs" / "plasticos" / "spec.yaml"
GEO = "infer_geography_from_postal_code"
BAND = "test_obl_key_credit_band"
CONCURRENT_ROUNDS = 20
CONCURRENT_WRITERS = 3


def _credit_band(entity: dict[str, Any], _ctx: Any) -> InferenceResult | None:
    """Same value for any score; the confidence follows the score (a confidence-only change)."""
    score = entity.get("credit_score")
    if score is None:
        return None
    return InferenceResult("credit_band", "rated", 0.9 if int(score) >= 700 else 0.6, BAND)


if BAND not in _RULE_REGISTRY:
    register_inference_rule(BAND)(_credit_band)


def _spec(rules: list[str]) -> DomainSpec:
    raw = yaml.safe_load(SPEC.read_text())
    for node in raw["ontology"]["nodes"]:
        if node["label"] == LABEL:
            node["properties"].append({"name": "postal_code", "type": "string"})
    raw["plugins"] = {"inference_rules": rules, "inference_rule_parameters": {}}
    return DomainSpec.model_validate(raw)


class RecordingGate:
    """Gate client double: records each send; refuses while ``refuse`` is set."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.refuse = False
        self.readable_ack = True  # False: Gate succeeds but CEG reads no intake ack (``unconfirmed``)

    async def execute(self, **kwargs: Any) -> Any:
        self.sent.append(kwargs)
        if self.refuse:
            msg = "gate unavailable"
            raise GateClientError(msg)
        header = MagicMock(packet_id="pkt", packet_type="response", correlation_id=None)
        response = MagicMock(header=header)
        response.payload = {
            "status": "accepted",
            "targets_queued": len(kwargs["payload"]["inference_outputs"]),
            "tenant": kwargs["tenant"],
        }
        if not self.readable_ack:
            response.payload = {"tenant": kwargs["tenant"]}
        return response

    def keys(self) -> list[str]:
        return [s["idempotency_key"] for s in self.sent]


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> RecordingGate:
    fake = RecordingGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


async def _bind(graph_driver: Any, rules: list[str]) -> None:
    from engine.handlers import init_dependencies
    from engine.state import get_state

    loader = MagicMock()
    loader.load_domain.return_value = _spec(rules)
    get_state().reset()
    init_dependencies(graph_driver, loader)
    await graph_driver.execute_query(cypher=trigger.obligation_constraint_cypher(), parameters={}, database=PLASTICOS)


@pytest_asyncio.fixture
async def neo4j_pack(graph_driver: Any, plasticos_database: str) -> AsyncGenerator[Any, None]:
    """Yields a binder for the pack's authorized rules; wipes the database afterwards."""
    from engine.state import get_state

    async def bind(rules: list[str]) -> None:
        await _bind(graph_driver, rules)

    yield bind
    await trigger.drain_inflight()
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=plasticos_database)


async def _sync(*rows: dict[str, Any]) -> None:
    from engine.handlers import handle_sync

    result = await handle_sync(PLASTICOS, {"entity_type": "facilities", "batch": list(rows)})
    assert result.get("status") in ("ok", "success"), result


async def _settled_sync(*rows: dict[str, Any]) -> None:
    await _sync(*rows)
    await trigger.drain_inflight()


async def _obligations(graph_driver: Any, facility_id: str) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        cypher=(
            "MATCH (o:CegInferenceObligation {tenant: $tenant, entity_type: $label, entity_id: $id}) "
            "RETURN properties(o) AS o"
        ),
        parameters={"tenant": PLASTICOS, "label": LABEL, "id": facility_id},
        database=PLASTICOS,
    )
    return [dict(r["o"]) for r in rows]


def _row(facility_id: str, **fields: Any) -> dict[str, Any]:
    return {"facility_id": facility_id, "name": f"Plant {facility_id}", "postal_code": "10001", **fields}


@pytest.mark.asyncio
async def test_a_revision_bump_with_unchanged_findings_resends_under_the_same_key(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    """Unaccepted delivery, then a non-finding fact changes: what CEG sends is identical, so is the key."""
    await neo4j_pack([GEO])
    gate.refuse = True
    await _settled_sync(_row("res.partner:k-1"))
    [first] = await _obligations(graph_driver, "res.partner:k-1")
    assert first["status"] == "pending", first

    await _settled_sync(_row("res.partner:k-1", name="Plant k-1 renamed"))  # evidence moves, the finding does not
    [second] = await _obligations(graph_driver, "res.partner:k-1")
    assert second["evidence_revision"] != first["evidence_revision"]

    findings = [s["payload"]["inference_outputs"] for s in gate.sent]
    assert len(findings) == 2
    assert [(o["field"], o["value"], o["confidence"]) for o in findings[0]] == [
        (o["field"], o["value"], o["confidence"]) for o in findings[1]
    ]
    assert len(set(gate.keys())) == 1, f"unchanged content sent under {len(set(gate.keys()))} keys: {gate.keys()}"
    assert second["pending_key"] == first["pending_key"]


@pytest.mark.asyncio
async def test_a_confidence_only_change_sends_under_a_new_key(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    await neo4j_pack([BAND])
    await _settled_sync(_row("res.partner:k-2", credit_score=650))
    await _settled_sync(_row("res.partner:k-2", credit_score=750))  # value "rated" both times; 0.6 -> 0.9

    outputs = [s["payload"]["inference_outputs"][0] for s in gate.sent]
    assert [(o["value"], o["confidence"]) for o in outputs] == [("rated", 0.6), ("rated", 0.9)]
    first, second = gate.keys()
    assert first != second


@pytest.mark.asyncio
async def test_the_sent_key_is_the_obligation_key(neo4j_pack: Any, gate: RecordingGate, graph_driver: Any) -> None:
    await neo4j_pack([GEO])
    await _settled_sync(_row("res.partner:k-3"))
    [obligation] = await _obligations(graph_driver, "res.partner:k-3")
    assert gate.keys() == [obligation["pending_key"]]
    assert obligation["status"] == "accepted"


@pytest.mark.asyncio
async def test_concurrent_resyncs_send_one_key_per_content(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    """Delivery refused throughout; each round renames the facility concurrently (evidence moves, content does not)."""
    await neo4j_pack([GEO])
    gate.refuse = True
    await _settled_sync(_row("res.partner:k-4"))
    for round_no in range(CONCURRENT_ROUNDS):
        rows = [_row("res.partner:k-4", name=f"Plant k-4 r{round_no} w{w}") for w in range(CONCURRENT_WRITERS)]
        await asyncio.gather(*(_sync(row) for row in rows))
        await trigger.drain_inflight()
        assert len(await _obligations(graph_driver, "res.partner:k-4")) == 1, f"round {round_no}"
    assert len(set(gate.keys())) == 1, f"one content sent under {len(set(gate.keys()))} keys"
    [obligation] = await _obligations(graph_driver, "res.partner:k-4")
    assert obligation["pending_key"] == obligation["last_sent_key"] == gate.keys()[0]


@pytest.mark.asyncio
async def test_flag_off_keeps_the_revision_bound_key(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off restores today's behaviour: the same findings re-sent after a revision bump take a new key."""
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    await neo4j_pack([GEO])
    gate.refuse = True
    await _settled_sync(_row("res.partner:k-5"))
    await _settled_sync(_row("res.partner:k-5", name="Plant k-5 renamed"))
    first, second = gate.keys()
    assert first != second
    assert all("@" in o["provenance"] for s in gate.sent for o in s["payload"]["inference_outputs"])


# ── D24: chained key on Neo4j ───────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("readable_ack", [True, False], ids=["b-accepted", "b-gate-success-unconfirmed"])
async def test_a_then_b_then_a_sends_under_three_keys(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any, readable_ack: bool
) -> None:
    """CodeRabbit #622 (4754556063): the return to A must not reuse A's first key, which Gate cached a
    terminal success under (86400 s) and EIE took intake on (7 days); else EIE keeps B."""
    await neo4j_pack([BAND])
    gate.readable_ack = readable_ack
    for score in (650, 750, 650):  # A ("rated", 0.6) -> B ("rated", 0.9) -> A
        await _settled_sync(_row("res.partner:k-6", credit_score=score))
    [obligation] = await _obligations(graph_driver, "res.partner:k-6")
    assert obligation["status"] == ("accepted" if readable_ack else "unconfirmed"), obligation

    first, second, third = (s["payload"]["inference_outputs"] for s in gate.sent)
    assert first != second
    assert first == third  # byte-identical content ...
    assert len(set(gate.keys())) == 3, gate.keys()  # ... under a new key
    assert obligation["pending_key"] == obligation["last_sent_key"] == gate.keys()[-1]


@pytest.mark.asyncio
async def test_identical_pending_content_keeps_its_key_across_a_restart(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    """The previous sent key and the pending bytes come from the stored obligation, never process memory."""
    from engine.state import get_state

    await neo4j_pack([GEO])
    gate.refuse = True
    await _settled_sync(_row("res.partner:k-7"))
    [first] = await _obligations(graph_driver, "res.partner:k-7")
    await neo4j_pack([GEO])  # a fresh process: state reset, dependencies re-bound
    assert not get_state().inference_deliveries
    await _settled_sync(_row("res.partner:k-7", name="Plant k-7 after restart"))
    [second] = await _obligations(graph_driver, "res.partner:k-7")
    assert second["evidence_revision"] != first["evidence_revision"]
    assert len(set(gate.keys())) == 1, gate.keys()
    assert second["pending_key"] == first["pending_key"] == first["last_sent_key"]


@pytest.mark.asyncio
async def test_a_stale_chain_read_does_not_write(neo4j_pack: Any, gate: RecordingGate, graph_driver: Any) -> None:
    """The read of the previous sent key and the write of the new pending key commit as one: a row derived
    from a last sent key that has since moved is refused, even with matching revisions."""
    await neo4j_pack([BAND])
    gate.refuse = True
    await _settled_sync(_row("res.partner:k-8", credit_score=650))
    [stored] = await _obligations(graph_driver, "res.partner:k-8")
    stale = {
        "entity_id": "res.partner:k-8",
        "prior_evidence_revision": stored["evidence_revision"],
        "prior_rule_revision": stored["rule_revision"],
        "prior_accepted_findings_digest": stored.get("accepted_findings_digest"),
        "evidence_revision": "x" * 64,
        "rule_revision": stored["rule_revision"],
        "decision": trigger.DECISION_EMIT,
        "findings_digest": "d",
        "pending_key": "ceg:stale",
        "outputs_json": "[]",
        "chain_checked": True,
        "prior_pending_key": stored["pending_key"],
        "prior_last_sent_key": "ceg:an-earlier-key",
    }
    spec = _spec([BAND])
    written = await trigger.record_evaluations(graph_driver, spec, tenant=PLASTICOS, label=LABEL, rows=[stale])
    assert written == set()
    [after] = await _obligations(graph_driver, "res.partner:k-8")
    assert after["pending_key"] == after["last_sent_key"] == stored["pending_key"]


@pytest.mark.asyncio
async def test_back_to_the_accepted_set_with_b_unconfirmed_is_sent_again(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    """D27: A accepted, B Gate-success but recorded unconfirmed, then A: EIE may hold B, so A is sent again
    under a new chained key (flag off keeps #599's ``same_findings``)."""
    await neo4j_pack([BAND])
    await _settled_sync(_row("res.partner:k-9", credit_score=650))  # A accepted
    gate.readable_ack = False
    await _settled_sync(_row("res.partner:k-9", credit_score=750))  # B: Gate success, no readable intake ack
    [stored] = await _obligations(graph_driver, "res.partner:k-9")
    assert stored["status"] == "unconfirmed", stored
    gate.readable_ack = True
    await _settled_sync(_row("res.partner:k-9", credit_score=650))  # back to A
    first, _, third = (s["payload"]["inference_outputs"] for s in gate.sent)
    assert first == third
    assert len(set(gate.keys())) == 3, gate.keys()
    [obligation] = await _obligations(graph_driver, "res.partner:k-9")
    assert obligation["status"] == "accepted"


# ── D31 / D32 ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_sent_b_never_sent_back_to_a_reuses_a_key(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D31: A sent and recorded unconfirmed, B pending but never sent (Gate not configured), then A: A's key,
    so Gate answers the resend from its cache and EIE takes no second intake."""
    await neo4j_pack([BAND])
    gate.readable_ack = False
    await _settled_sync(_row("res.partner:k-10", credit_score=650))  # A: sent, unconfirmed
    [after_a] = await _obligations(graph_driver, "res.partner:k-10")
    monkeypatch.delenv("GATE_URL")
    await _settled_sync(_row("res.partner:k-10", credit_score=750))  # B: blocked, never left CEG
    [after_b] = await _obligations(graph_driver, "res.partner:k-10")
    assert after_b["status"] == "blocked", after_b
    assert after_b["last_sent_key"] == after_a["pending_key"] != after_b["pending_key"]
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    await _settled_sync(_row("res.partner:k-10", credit_score=650))  # back to A
    assert gate.keys() == [after_a["pending_key"], after_a["pending_key"]]
    [final] = await _obligations(graph_driver, "res.partner:k-10")
    assert final["pending_key"] == final["last_sent_key"] == after_a["pending_key"]
    assert final["last_sent_outputs_digest"] == after_a["last_sent_outputs_digest"]


@pytest.mark.asyncio
async def test_the_last_sent_digest_survives_a_no_findings_write(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any
) -> None:
    await neo4j_pack([BAND])
    gate.readable_ack = False
    await _settled_sync(_row("res.partner:k-11", credit_score=650))  # A: sent, unconfirmed
    [after_a] = await _obligations(graph_driver, "res.partner:k-11")
    await _settled_sync(_row("res.partner:k-11", credit_score=None))  # no findings: pending retired
    [empty] = await _obligations(graph_driver, "res.partner:k-11")
    assert (empty["decision"], empty.get("pending_key")) == ("no_findings", None), empty
    assert empty["last_sent_key"] == after_a["pending_key"]
    assert empty["last_sent_outputs_digest"] == after_a["last_sent_outputs_digest"]
    await _settled_sync(_row("res.partner:k-11", credit_score=650))
    assert len(set(gate.keys())) == 1, gate.keys()


@pytest.mark.asyncio
@pytest.mark.parametrize("readable_ack", [False, None], ids=["unconfirmed", "pending"])
async def test_a_pre_flag_obligation_resent_unchanged_keeps_its_stored_key(
    neo4j_pack: Any, gate: RecordingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch, readable_ack: bool | None
) -> None:
    """D32: the one-time re-key is for new emissions only; an identical resend of an obligation stored with
    the flag off (pending or unconfirmed) keeps its stored key once the flag is on."""
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", False)
    await neo4j_pack([GEO])
    if readable_ack is None:
        gate.refuse = True
    else:
        gate.readable_ack = readable_ack
    await _settled_sync(_row("res.partner:k-12"))
    [before] = await _obligations(graph_driver, "res.partner:k-12")
    assert before["status"] in ("pending", "unconfirmed"), before
    assert "last_sent_key" not in before
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    await _settled_sync(_row("res.partner:k-12", name="Plant k-12 after deploy"))  # evidence moves, finding does not
    [after] = await _obligations(graph_driver, "res.partner:k-12")
    assert after["evidence_revision"] != before["evidence_revision"]
    assert after["pending_key"] == before["pending_key"]
    assert len(set(gate.keys())) == 1, gate.keys()
