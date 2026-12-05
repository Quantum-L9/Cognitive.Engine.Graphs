"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, evidence-refs, gr-evref]
owner: engine-team
status: active
--- /L9_META ---

GR-EVREF (F-S4-5) without a graph: the flag and its cap, the optional row keys in the response
contract and ``MatchCandidate``, and the Cypher that collects the evidence refs of the edges that
admitted a returned row. Real-Neo4j witnesses: ``tests/integration/test_match_edge_evidence_refs.py``.
"""

from __future__ import annotations

from pathlib import Path

import jsonschema
import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import Settings
from engine.gates.compiler import GateCompiler
from engine.handlers import _edge_evidence_summary_expression
from engine.models.payloads import ENTITY_REF_PATTERN, MatchCandidate
from engine.traversal.assembler import TraversalAssembler
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = REPO / "docs" / "FEATURE_GATES.md"
SCHEMA = REPO / "contracts" / "payloads" / "match-response.schema.yaml"


def _spec():
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("l9-org")


def test_flag_defaults_off_and_is_documented_once_in_the_table() -> None:
    field = Settings.model_fields["match_edge_evidence_refs_enabled"]
    assert field.annotation is bool
    assert field.default is False
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and "`match_edge_evidence_refs_enabled`" in line
    ]
    assert len(rows) == 1
    assert "`MATCH_EDGE_EVIDENCE_REFS_ENABLED`" in rows[0]
    assert "| `False` |" in rows[0]


def test_cap_is_bounded() -> None:
    assert Settings.model_fields["match_edge_evidence_refs_limit"].default == 10
    for bad in (0, 101):
        with pytest.raises(ValueError, match="match_edge_evidence_refs_limit"):
            Settings(match_edge_evidence_refs_limit=bad)


def test_row_keys_are_optional_in_the_model_and_the_contract() -> None:
    row = {
        "entity_ref": "l9:intervention/C0",
        "eligible": True,
        "score": 0.5,
        "score_scale": "0_to_1",
        "failed_gates": [],
        "feature_contributions": [],
        "missing_evidence": [],
    }
    assert MatchCandidate.model_validate(row).evidence_refs is None
    assert MatchCandidate.model_validate(row).evidence_refs_dropped is None
    full = {**row, "evidence_refs": ["controlled:advances:C0"], "evidence_refs_dropped": 1}
    assert MatchCandidate.model_validate(full).model_dump(exclude_none=True)["evidence_refs"] == [
        "controlled:advances:C0"
    ]
    with pytest.raises(ValueError):
        MatchCandidate.model_validate({**row, "evidence_refs": ["not a ref"]})
    with pytest.raises(ValueError):
        MatchCandidate.model_validate({**row, "evidence_refs_dropped": -1})

    schema = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    item = schema["properties"]["candidates"]["items"]
    assert "evidence_refs" not in item["required"]
    assert "evidence_refs_dropped" not in item["required"]
    common = yaml.safe_load((SCHEMA.parent / "common.schema.yaml").read_text(encoding="utf-8"))
    entity_ref = common["$defs"]["entity_ref"]
    props = item["properties"]
    assert props["evidence_refs"]["items"] == {"$ref": "./common.schema.yaml#/$defs/entity_ref"}
    props = {
        **props,
        "entity_ref": entity_ref,
        "failed_gates": {"type": "array"},
        "evidence_refs": {**props["evidence_refs"], "items": entity_ref},
    }
    item = {**item, "properties": {**props, "feature_contributions": {"type": "array"}}}
    jsonschema.validate(full, item)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**full, "evidence_refs": ["not a ref"]}, item)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**full, "evidence_refs": ["a:b", "a:b"]}, item)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**full, "evidence_refs_dropped": -1}, item)


def test_the_expression_rebinds_the_steps_and_mirrors_the_traversal_gate() -> None:
    spec = _spec()
    compiler = GateCompiler(spec)
    where = compiler.compile_all_gates("executable_now")
    steps = TraversalAssembler(spec).assemble_traversal("executable_now")
    cypher = _edge_evidence_summary_expression(spec, compiler, "executable_now", steps, where)
    assert cypher is not None
    # The traversal step, under a path variable, filtered by the very gates the match applies.
    assert "MATCH ev_p0 = (candidate:Intervention)-[:ADVANCES]->(objective:Objective)" in cypher
    assert f"WITH * WHERE {where}" in cypher
    assert "relationships(ev_p0)" in cypher
    # The traversal gate's own edge, mirrored with a relationship variable and the bound operand.
    assert "MATCH (candidate)-[rel:ADVANCES]->(t:Objective) WHERE t.objective_id = $objective_id" in cypher
    # Deduplicated, ordered, validated against a bound pattern, capped by a bound limit.
    assert "WITH DISTINCT ref" in cypher
    assert "ORDER BY ref" in cypher
    assert "=~ ${ev_pattern}" in cypher
    assert "[..${ev_cap}]" in cypher
    assert "'" not in cypher  # no quoted value is interpolated


def test_no_step_and_no_traversal_gate_compiles_no_expression() -> None:
    spec = _spec()
    compiler = GateCompiler(spec)
    no_traversal = spec.model_copy(update={"traversal": None, "gates": []})
    assert _edge_evidence_summary_expression(no_traversal, compiler, "executable_now", [], "true") is None


def test_the_contract_pattern_is_the_model_pattern() -> None:
    common = yaml.safe_load((SCHEMA.parent / "common.schema.yaml").read_text(encoding="utf-8"))
    assert common["$defs"]["entity_ref"]["pattern"] == ENTITY_REF_PATTERN
