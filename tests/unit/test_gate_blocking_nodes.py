"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, gate-diagnostics, gr-gatediag]
owner: engine-team
status: active
--- /L9_META ---

GR-GATEDIAG (F-S4-4) without a graph: the flag and its bound, the optional response keys, and the
diagnostic Cypher for an exclusion gate's blocking nodes. Real-Neo4j witnesses:
``tests/integration/test_gate_blocking_nodes.py``.
"""

from __future__ import annotations

from pathlib import Path

import jsonschema
import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import Settings
from engine.gates.compiler import GateCompiler
from engine.handlers import _blocking_node_expressions, _excluded_gate_list
from engine.models.payloads import FailedGate
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = REPO / "docs" / "FEATURE_GATES.md"
SCHEMA = REPO / "contracts" / "payloads" / "match-response.schema.yaml"


def _spec():
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("l9-org")


def test_flag_defaults_off_and_is_documented_once_in_the_table() -> None:
    field = Settings.model_fields["match_gate_blocking_nodes_enabled"]
    assert field.annotation is bool
    assert field.default is False
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and "`match_gate_blocking_nodes_enabled`" in line
    ]
    assert len(rows) == 1
    assert "`MATCH_GATE_BLOCKING_NODES_ENABLED`" in rows[0]
    assert "| `False` |" in rows[0]


def test_limit_is_bounded() -> None:
    assert Settings.model_fields["match_gate_blocking_nodes_limit"].default == 10
    for bad in (0, 101):
        with pytest.raises(ValueError, match="match_gate_blocking_nodes_limit"):
            Settings(match_gate_blocking_nodes_limit=bad)


def test_failed_gate_keys_are_optional_and_closed() -> None:
    assert FailedGate(gate_id="g", reason="r").blocking_nodes is None
    entry = {
        "gate_id": "required_decisions_decided",
        "reason": "exclusion gate 'required_decisions_decided' not satisfied",
        "evidence_refs": [],
        "blocking_nodes": [{"node_id": "DQ-3", "label": "Decision", "edge_type": "REQUIRES_DECISION"}],
        "blocking_nodes_truncated": False,
    }
    assert FailedGate.model_validate(entry).model_dump(exclude_none=True) == entry
    with pytest.raises(ValueError):
        FailedGate.model_validate(
            {**entry, "blocking_nodes": [{"node_id": "x", "label": "y", "edge_type": "z", "w": 1}]}
        )
    schema = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    item = _find(schema, "failed_gates")["items"]  # the failed-gate entry schema in the contract
    item = {**item, "properties": {**item["properties"], "evidence_refs": {"type": "array"}}}
    jsonschema.validate(entry, item)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**entry, "blocking_nodes": [{"node_id": "x"}]}, item)


def _find(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find(value, key)
            if found is not None:
                return found
    if isinstance(node, list):
        for value in node:
            found = _find(value, key)
            if found is not None:
                return found
    return None


def test_only_the_exclusion_gate_gets_a_parameterized_blocking_expression() -> None:
    spec = _spec()
    gates = _excluded_gate_list(spec, "executable_now")
    compiler = GateCompiler(spec)
    for gate in gates:
        compiler._compile_for(gate, "executable_now")
    expressions = _blocking_node_expressions(spec, gates, compiler, "Intervention")
    names = {gates[i].name for i in expressions}
    assert names == {"required_decisions_decided"}  # traversal and boolean gates name no node
    ((index, (cypher, edge_type, pairs)),) = expressions.items()
    assert edge_type == "REQUIRES_DECISION"
    assert f"CASE WHEN {index} IN failed THEN COLLECT {{" in cypher
    assert "MATCH (candidate)-[:REQUIRES_DECISION]->(excluded) WHERE excluded.decided = $" in cypher
    assert "LIMIT ${blocking_cap}" in cypher
    assert "ORDER BY node_id, label" in cypher
    # declared target label and that label's own id property, bound as a parameter
    assert pairs == [["Decision", "decision_id"]]
    assert f"pair IN ${{blocking_ids_{index}}} WHERE pair[0] IN labels(excluded)" in cypher
    assert "coalesce(" not in cypher  # the id comes from the node's own label, never the first populated one
    assert "'" not in cypher  # no quoted value is interpolated
    assert "false" not in cypher.split("WHERE", 1)[1].split("WITH", 1)[0]  # the operand is bound, not inlined
