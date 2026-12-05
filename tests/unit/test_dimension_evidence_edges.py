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

GR-EVREF option B (F-S4-5, S4-R R3) without a graph: the per-dimension ``evidence_edges``
declaration, its flag and cap, the optional ``evidence_refs_dropped`` key of a feature
contribution, and the Cypher that collects a dimension's edge evidence. Real-Neo4j witnesses:
``tests/integration/test_dimension_evidence_edges.py``.
"""

from __future__ import annotations

import copy
from pathlib import Path

import jsonschema
import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec, ScoringDimensionSpec
from engine.config.settings import Settings
from engine.handlers import _dimension_evidence_query
from engine.models.payloads import FeatureContribution
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = REPO / "docs" / "FEATURE_GATES.md"
SCHEMA = REPO / "contracts" / "payloads" / "match-response.schema.yaml"
REACH_EDGES = {
    # Mirrors downstream_reach: an open finding the candidate resolves, the capability it blocks and
    # its dependents within three hops; or a capability it delivers and its dependents.
    "paths": [
        [
            {"type": "RESOLVES", "direction": "out", "to_label": "Finding", "where": {"finding_state": "open"}},
            {"type": "BLOCKS", "direction": "out", "to_label": "Capability"},
            {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
        ],
        [
            {"type": "DELIVERS", "direction": "out", "to_label": "Capability"},
            {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
        ],
    ]
}


def _raw() -> dict:
    return yaml.safe_load((DESIGN_PACKS_ROOT / "l9-org" / "spec.yaml").read_text(encoding="utf-8"))


def _with_reach_edges(evidence_edges: dict) -> DomainSpec:
    raw = _raw()
    for dimension in raw["scoring"]["dimensions"]:
        if dimension["name"] == "downstream_reach":
            dimension["evidence_edges"] = copy.deepcopy(evidence_edges)
    return DomainSpec.model_validate(raw)


def test_flag_defaults_off_and_is_documented_once_in_the_table() -> None:
    field = Settings.model_fields["match_dimension_evidence_edges_enabled"]
    assert field.annotation is bool
    assert field.default is False
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and "`match_dimension_evidence_edges_enabled`" in line
    ]
    assert len(rows) == 1
    assert "`MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED`" in rows[0]
    assert "| `False` |" in rows[0]


def test_cap_is_bounded() -> None:
    assert Settings.model_fields["match_dimension_evidence_edges_limit"].default == 10
    for bad in (0, 101):
        with pytest.raises(ValueError, match="match_dimension_evidence_edges_limit"):
            Settings(match_dimension_evidence_edges_limit=bad)


def test_evidence_edges_is_optional_and_admitted_on_a_dimension() -> None:
    assert ScoringDimensionSpec.model_fields["evidence_edges"].default is None
    assert DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("l9-org") is not None
    spec = _with_reach_edges(REACH_EDGES)
    (reach,) = [d for d in spec.scoring.dimensions if d.name == "downstream_reach"]
    assert reach.evidence_edges is not None
    first, second = reach.evidence_edges.paths
    assert [(step.type, step.direction, step.to_label) for step in first] == [
        ("RESOLVES", "out", "Finding"),
        ("BLOCKS", "out", "Capability"),
        ("DEPENDS_ON", "in", "Capability"),
    ]
    assert first[0].where == {"finding_state": "open"}
    assert (first[2].min_hops, first[2].max_hops) == (0, 3)
    assert [step.type for step in second] == ["DELIVERS", "DEPENDS_ON"]


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"paths": [[{"type": "NOT_DECLARED", "direction": "out"}]]}, "NOT_DECLARED"),
        ({"paths": [[{"type": "RESOLVES", "direction": "sideways"}]]}, "direction"),
        ({"paths": [[{"type": "RESOLVES", "direction": "out", "max_hops": 0}]]}, "max_hops"),
        ({"paths": [[{"type": "RESOLVES", "direction": "out", "min_hops": 2, "max_hops": 1}]]}, "min_hops"),
        ({"paths": [[{"type": "DEPENDS_ON", "direction": "in", "max_hops": 6}] * 2]}, "max_hop_hard_cap"),
        ({"paths": []}, "paths"),
        ({"paths": [[]]}, "at least one step"),
        ({"paths": [[{"type": "RESOLVES", "direction": "out", "x": 1}]]}, "x"),
        ({"paths": [[{"type": "A-B", "direction": "out"}]]}, "type"),
        ({"paths": [[{"type": "RESOLVES", "direction": "out", "where": {"finding_state": "open"}}]]}, "to_label"),
        ({"paths": [[{"type": "RESOLVES", "direction": "out", "to_label": "Nope"}]]}, "Nope"),
        (
            {"paths": [[{"type": "RESOLVES", "direction": "out", "to_label": "Finding", "where": {"nope": 1}}]]},
            "nope",
        ),
    ],
)
def test_invalid_declarations_are_refused(change: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        _with_reach_edges(change)


def test_feature_contribution_dropped_count_is_optional_in_model_and_contract() -> None:
    assert FeatureContribution(feature_id="f", contribution=0.1).evidence_refs_dropped is None
    entry = {"feature_id": "f", "contribution": 0.1, "evidence_refs": ["a:b"], "evidence_refs_dropped": 2}
    assert FeatureContribution.model_validate(entry).model_dump(exclude_none=True) == entry
    with pytest.raises(ValueError):
        FeatureContribution.model_validate({**entry, "evidence_refs_dropped": -1})
    schema = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    item = schema["properties"]["candidates"]["items"]["properties"]["feature_contributions"]["items"]
    assert "evidence_refs_dropped" not in item["required"]
    props = {**item["properties"], "evidence_refs": {"type": "array"}}
    jsonschema.validate(entry, {**item, "properties": props})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**entry, "evidence_refs_dropped": -1}, {**item, "properties": props})


def test_the_query_matches_each_declared_path_in_order() -> None:
    spec = _with_reach_edges(REACH_EDGES)
    built = _dimension_evidence_query(spec, "Intervention", "intervention_id", ["downstream_reach", "readiness"])
    assert built is not None
    cypher, params = built
    assert "UNWIND $ev_ids AS cid" in cypher
    assert "MATCH (candidate:Intervention {intervention_id: cid})" in cypher
    # Each declared path is one pattern, steps in order, with the dimension's own filter bound.
    assert (
        "MATCH p = (candidate)-[:RESOLVES]->(n0:Finding)-[:BLOCKS]->(n1:Capability)"
        "<-[:DEPENDS_ON*0..3]-(n2:Capability) WHERE n0.finding_state = $ev_d0_p0_s0_0"
    ) in cypher
    assert "MATCH p = (candidate)-[:DELIVERS]->(n0:Capability)<-[:DEPENDS_ON*0..3]-(n1:Capability)" in cypher
    assert params == {"ev_d0_p0_s0_0": "open"}
    assert " UNION " in cypher
    # Deduplicated, ordered, validated against a bound pattern, capped by a bound limit.
    assert "WITH DISTINCT ref WHERE ref IS NOT NULL" in cypher
    assert "ORDER BY ref" in cypher
    assert "=~ $ev_pattern" in cypher
    assert "[..$ev_cap]" in cypher
    # Only the declaring dimension is queried; a dimension without evidence_edges gets nothing.
    assert "downstream_reach:" in cypher
    assert "readiness" not in cypher
    assert "'" not in cypher  # no quoted value is interpolated


def test_no_declaring_dimension_builds_no_query() -> None:
    spec = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("l9-org")
    assert _dimension_evidence_query(spec, "Intervention", "intervention_id", ["downstream_reach"]) is None


@pytest.mark.parametrize(("edge_refs", "missing"), [([], ["downstream_reach"]), (["controlled:r:1"], [])])
def test_required_edge_only_evidence_is_missing_when_empty(edge_refs: list[str], missing: list[str]) -> None:
    """Codex P2 on #690: a required catalog entry with no property is judged on its edge evidence."""
    from engine.handlers import _attach_match_consumer_fields

    raw = _raw()
    for dimension in raw["scoring"]["dimensions"]:
        if dimension["name"] == "downstream_reach":
            dimension["evidence_edges"] = copy.deepcopy(REACH_EDGES)
    raw["feature_catalog"] = [
        {"feature_id": "downstream_reach", "owner": "engine", "scoring_dimension": "downstream_reach"}
    ]
    spec = DomainSpec.model_validate(raw)
    row = {"candidate": {"intervention_id": "C1"}, "score": 0.25, "dimension_scores": {"downstream_reach": 0.5}}
    _attach_match_consumer_fields(
        [row],
        id_property="intervention_id",
        active_dimensions=["downstream_reach"],
        normalized=False,
        domain_spec=spec,
        query={},
        candidate_label="Intervention",
        dimension_evidence={"C1": {"downstream_reach": {"refs": edge_refs, "dropped": 2}}},
    )
    (contribution,) = row["feature_contributions"]
    assert contribution["evidence_refs"] == edge_refs
    assert contribution["evidence_refs_dropped"] == 2
    assert row["missing_evidence"] == missing
