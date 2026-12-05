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

GR-EVREF R3 part 3 without a graph: ``evidence_edges.properties`` lets a dimension whose known
value is property-sourced cite the record the candidate's lowering stored on it, through the
same flag and query as the declared paths. Real-Neo4j witness:
``tests/integration/test_dimension_evidence_properties.py``.
"""

from __future__ import annotations

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.handlers import _dimension_evidence_query
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit


def _spec(evidence_edges: dict, *, prop_type: str = "string") -> DomainSpec:
    raw = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-org" / "spec.yaml").read_text(encoding="utf-8"))
    intervention = next(n for n in raw["ontology"]["nodes"] if n["label"] == "Intervention")
    intervention["properties"].append({"name": "evidence_ref", "type": prop_type})
    for dimension in raw["scoring"]["dimensions"]:
        if dimension["name"] == "effort_efficiency":
            dimension["evidence_edges"] = evidence_edges
    return DomainSpec.model_validate(raw)


def test_a_property_source_alone_is_admitted_and_cited_in_the_query() -> None:
    spec = _spec({"properties": ["evidence_ref"]})
    (effort,) = [d for d in spec.scoring.dimensions if d.name == "effort_efficiency"]
    assert effort.evidence_edges is not None
    assert effort.evidence_edges.properties == ["evidence_ref"]
    assert effort.evidence_edges.paths == []
    built = _dimension_evidence_query(spec, "Intervention", "intervention_id", ["effort_efficiency"])
    assert built is not None
    cypher, params = built
    assert "WITH candidate RETURN candidate.evidence_ref AS ref" in cypher
    assert "MATCH p =" not in cypher  # no path declared
    assert params == {}
    assert "=~ $ev_pattern" in cypher  # validated exactly as an edge ref, never rewritten
    assert "'" not in cypher


@pytest.mark.parametrize(
    ("evidence_edges", "prop_type", "match"),
    [
        ({}, "string", "paths or properties"),
        ({"paths": [], "properties": []}, "string", "paths or properties"),
        ({"properties": ["nope"]}, "string", "nope"),
        ({"properties": ["evidence_ref"]}, "float", "string"),
        ({"properties": ["not-an-identifier"]}, "string", "identifier"),
    ],
)
def test_invalid_property_sources_are_refused(evidence_edges: dict, prop_type: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        _spec(evidence_edges, prop_type=prop_type)
