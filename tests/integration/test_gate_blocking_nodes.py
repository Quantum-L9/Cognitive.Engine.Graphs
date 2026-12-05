"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, gate-diagnostics, gr-gatediag]
owner: engine-team
status: active
--- /L9_META ---

GR-GATEDIAG (F-S4-4): with ``match_gate_blocking_nodes_enabled`` an exclusion-gate failure
in the gate exclusion diagnostics names the nodes that blocked the candidate, on real Neo4j.
Fixture: the frozen S2 l9-org snapshot, ``executable_now`` (C1 blocked by undecided DQ-3,
C3 by undecided DN-D1, both through ``required_decisions_decided``). Off, the evaluation is
byte-identical to the S3 reproduction record.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.integration.test_l9_org_s3_evaluation import RECORD, _rows, _run, engine, w

pytestmark = pytest.mark.integration
__all__ = ["engine"]  # the fixture, imported for use here


def _failed(evaluation: dict[str, Any], cid: str) -> dict[str, Any]:
    (gate,) = _rows(evaluation, "executable_now")[cid]["failed_gates"]
    return gate


async def test_blocking_nodes_name_the_undecided_decision(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_gate_blocking_nodes_enabled", True)
    evaluation = await _run("base")
    for cid, decision in (("C1", "DQ-3"), ("C3", "DN-D1")):
        gate = _failed(evaluation, cid)
        assert gate["gate_id"] == "required_decisions_decided"
        assert gate["blocking_nodes"] == [
            {"node_id": decision, "label": "Decision", "edge_type": "REQUIRES_DECISION"}
        ], cid
        assert gate["blocking_nodes_truncated"] is False, cid


async def test_blocking_nodes_respect_the_limit(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_gate_blocking_nodes_enabled", True)
    monkeypatch.setattr(settings, "match_gate_blocking_nodes_limit", 1)
    payloads = w.variant("base")
    # A second undecided decision for C1, so its exclusion has two blocking nodes.
    payloads.append({"entity_type": "decisions", "batch": [
        {"decision_id": "DQ-X", "decided": False, "record_ref": "controlled:gr-gatediag", "source_class": "curated"}
    ]})  # fmt: skip
    edge = {"from_id": "C1", "to_id": "DQ-X", "evidence_ref": "controlled:gr-gatediag:C1->DQ-X",
            "source_ref": "controlled:gr-gatediag", "confidence": 1.0, "assertion_status": "reported",
            "polarity": "positive"}  # fmt: skip
    payloads.append({"entity_type": "requires-decision", "batch": [edge]})
    from tests.integration.test_l9_org_s3_evaluation import _evaluate, _materialize

    await _materialize(payloads)
    gate = _failed(await _evaluate(), "C1")
    assert gate["blocking_nodes"] == [
        {"node_id": "DQ-3", "label": "Decision", "edge_type": "REQUIRES_DECISION"}
    ]  # ordered by node id, capped at 1
    assert gate["blocking_nodes_truncated"] is True


async def test_flag_off_is_byte_identical_to_the_reproduction_record(engine: Any) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction
        for row in evaluation[direction]["candidates"]:
            for gate in row["failed_gates"]:
                assert "blocking_nodes" not in gate
                assert "blocking_nodes_truncated" not in gate


async def test_a_node_is_named_by_its_own_labels_id_property(graph_driver: Any) -> None:
    """Review finding on #685: with several target labels, the id comes from the label the node carries.

    The same label/id-property selection the blocking-node Cypher uses: a Person carrying an
    ``org_id`` affiliation is named by its ``person_id``, never by the Organization id property.
    """
    rows = await graph_driver.execute_query(
        cypher=(
            "WITH {person_id: 'P1', org_id: 'O1'} AS props "
            "CREATE (n:Person) SET n = props "
            "WITH n RETURN head([pair IN $ids WHERE pair[0] IN labels(n) "
            "| [pair[0], toString(n[pair[1]])]]) AS hit"
        ),
        parameters={"ids": [["Organization", "org_id"], ["Person", "person_id"]]},
        database="neo4j",
    )
    assert rows[0]["hit"] == ["Person", "P1"]
