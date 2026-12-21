"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, inference, feedback, sync, provenance]
owner: engine-team
status: active
--- /L9_META ---

A8 P22 on Neo4j: an identical resync must not change the inference obligation's
``evidence_revision`` (docs/FEATURE_GATES.md §13).

Runs ``handle_sync`` on the TEST_ONLY PlasticOS pack's facilities endpoint
(``tests/fixtures/test_only_packs/plasticos``: ``sync_version`` stale-write guard,
``*_provenance`` companions, ``plugins.inference_rules`` =
infer_geography_from_postal_code) against testcontainers-neo4j, through the real
sync and inference path. The only in-test change to that pack is a declared
``postal_code`` on Facility, so the authorized rule finds something and the
obligation emits. Gate is a recording double; every other statement is real
Cypher. The unit suite (test_graph_inference_handlers) covers P22 against an
in-memory store; this file is the real-graph witness.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger

pytestmark = pytest.mark.integration

PLASTICOS = "plasticos"
LABEL = "Facility"
SPEC = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs" / "plasticos" / "spec.yaml"
CONCURRENT_ROUNDS = 20
CONCURRENT_WRITERS = 3
WRITER_NODE = "odoo-plasticos-sync"  # D37: the deploy-checklist node id of the observed writer


def _spec() -> DomainSpec:
    raw = yaml.safe_load(SPEC.read_text())
    for node in raw["ontology"]["nodes"]:
        if node["label"] == LABEL:
            node["properties"].append({"name": "postal_code", "type": "string"})
    return DomainSpec.model_validate(raw)


class RecordingGate:
    """Gate client double: records each send, answers with a complete intake ack."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def execute(self, **kwargs: Any) -> Any:
        self.sent.append(kwargs)
        header = MagicMock(packet_id="pkt", packet_type="response", correlation_id=None)
        response = MagicMock(header=header)
        response.payload = {
            "status": "accepted",
            "targets_queued": len(kwargs["payload"]["inference_outputs"]),
            "tenant": kwargs["tenant"],
        }
        return response


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> RecordingGate:
    fake = RecordingGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    # D37 (M-P22): precedence alone over a line_provenance target is an invalid configuration
    # (startup refuses it); run the two-writer contract, as the observed writer node.
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {WRITER_NODE: "observed"})
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def _observed_writer() -> Iterator[None]:
    """D37: the sync calls run as the verified observed writer node (engine/sync/writer_context.py)."""
    from engine.sync.writer_context import writer_node

    with writer_node(WRITER_NODE):
        yield


@pytest_asyncio.fixture
async def inference_pack(graph_driver: Any, plasticos_database: str) -> AsyncGenerator[None, None]:
    """Real handler DI over the inference-enabled pack, the obligation constraint, a wiped database."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    loader = MagicMock()
    loader.load_domain.return_value = _spec()
    get_state().reset()
    init_dependencies(graph_driver, loader)
    await graph_driver.execute_query(
        cypher=trigger.obligation_constraint_cypher(), parameters={}, database=plasticos_database
    )
    yield
    await trigger.drain_inflight()
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=plasticos_database)


async def _sync(*rows: dict[str, Any]) -> None:
    from engine.handlers import handle_sync

    result = await handle_sync(PLASTICOS, {"entity_type": "facilities", "batch": list(rows)})
    assert result.get("status") in ("ok", "success"), result


async def _settle() -> None:
    await trigger.drain_inflight()


async def _node(graph_driver: Any, facility_id: str) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        cypher="MATCH (f:Facility {facility_id: $id}) RETURN properties(f) AS props",
        parameters={"id": facility_id},
        database=PLASTICOS,
    )
    assert len(rows) == 1
    return dict(rows[0]["props"])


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


def _digested_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """The digested properties that moved between two reads of the node."""
    a, b = trigger.first_party_properties(before), trigger.first_party_properties(after)
    return {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}


def _facts(facility_id: str) -> dict[str, Any]:
    # D37 (M-P22): under the writer-scoped contract every row names its writer (CTO approved).
    return {
        "facility_id": facility_id,
        "name": f"Plant {facility_id}",
        "postal_code": "10001",
        "credit_score": 710,
        "line_provenance": "observed",
    }


_COMPANIONS = {"name_provenance": "observed", "credit_score_provenance": "observed"}

# (first row, second row): identical facts each time.
_RESYNCS = {
    "identical_row_same_sync_version": (
        {**_facts("res.partner:p22-a"), **_COMPANIONS, "sync_version": 1},
        {**_facts("res.partner:p22-a"), **_COMPANIONS, "sync_version": 1},
    ),
    "sync_version_bumped": (
        {**_facts("res.partner:p22-b"), **_COMPANIONS, "sync_version": 1},
        {**_facts("res.partner:p22-b"), **_COMPANIONS, "sync_version": 2},
    ),
    "companions_omitted": (
        {**_facts("res.partner:p22-c"), **_COMPANIONS, "sync_version": 1},
        {**_facts("res.partner:p22-c"), "sync_version": 1},
    ),
    "companions_omitted_sync_version_bumped": (
        {**_facts("res.partner:p22-d"), **_COMPANIONS, "sync_version": 1},
        {**_facts("res.partner:p22-d"), "sync_version": 2},
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(_RESYNCS))
async def test_identical_resync_keeps_the_evidence_revision(
    case: str, inference_pack: None, gate: RecordingGate, graph_driver: Any
) -> None:
    first, second = _RESYNCS[case]
    facility_id = first["facility_id"]

    await _sync(first)
    await _settle()
    node_before = await _node(graph_driver, facility_id)
    [obligation] = await _obligations(graph_driver, facility_id)
    assert obligation["status"] == "accepted", obligation
    assert len(gate.sent) == 1

    await _sync(second)
    await _settle()
    node_after = await _node(graph_driver, facility_id)
    obligations = await _obligations(graph_driver, facility_id)

    assert len(obligations) == 1
    assert obligations[0]["evidence_revision"] == obligation["evidence_revision"], (
        f"{case}: evidence_revision moved on an identical resync; digested diff "
        f"{_digested_diff(node_before, node_after)}"
    )
    assert obligations[0]["status"] == "accepted"
    assert len(gate.sent) == 1, f"{case}: an identical resync sent again ({len(gate.sent)} sends)"


@pytest.mark.asyncio
async def test_concurrent_identical_resyncs_keep_one_obligation_and_one_send(
    inference_pack: None, gate: RecordingGate, graph_driver: Any
) -> None:
    """Concurrent identical resyncs (each with its own sync_version) leave one node, one revision, one send."""
    facility_id = "res.partner:p22-concurrent"
    version = 1
    await _sync({**_facts(facility_id), **_COMPANIONS, "sync_version": version})
    await _settle()
    [baseline] = await _obligations(graph_driver, facility_id)
    assert len(gate.sent) == 1

    for round_no in range(CONCURRENT_ROUNDS):
        rows = []
        for _ in range(CONCURRENT_WRITERS):
            version += 1
            rows.append({**_facts(facility_id), **_COMPANIONS, "sync_version": version})
        await asyncio.gather(*(_sync(row) for row in rows))
        await _settle()
        obligations = await _obligations(graph_driver, facility_id)
        assert len(obligations) == 1, f"round {round_no}: {len(obligations)} obligation nodes"
        assert obligations[0]["evidence_revision"] == baseline["evidence_revision"], f"round {round_no}"
        assert obligations[0]["pending_key"] == baseline["pending_key"], f"round {round_no}"
        assert len(gate.sent) == 1, f"round {round_no}: {len(gate.sent)} sends"
