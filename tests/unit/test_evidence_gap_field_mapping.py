"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, health, scoring, evidence-gaps, field-mapping]
owner: engine-team
status: active
--- /L9_META ---

WP2.1: the dimension -> field mapping and the priority arithmetic behind ``evidence_gaps``.

* ``ScoringAssembler.dimension_source`` is the resolution ``_source_missing_predicate`` compiles
  (the one ``absent_sources`` reports), for every dimension of every fixture pack.
* Health credits a dimension's weight to its declared ``candidateprop``
  (``dimension_scoring_field``). MEASURED against the compiler's resolution over every pack under
  ``tests/fixtures/design_packs`` and ``tests/fixtures/domains``: they agree for 49 of 60
  dimensions. The 11 differences are ``KNOWN_DIFFERENCES``; health-assess output is deliberately
  left as it is (the EIE sweep consumes it), so this test pins the list instead of removing it.
  A new difference fails here until it is listed and understood.
* ``gap_priority_score`` is the arithmetic ``prioritize_gaps_v2`` always used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import ComputationType, DomainSpec
from engine.health.domain_field_mapper import build_field_map, dimension_scoring_field
from engine.health.field_health import FieldHealth
from engine.health.gap_prioritizer import gap_priority_score, prioritize_gaps_v2
from engine.scoring.assembler import DimensionSource, ScoringAssembler
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT, SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.unit


def _pack_files() -> list[Path]:
    """Every YAML under the two roots that is a domain pack (the s2 snapshot's record file is not)."""
    found = []
    for root in (DESIGN_PACKS_ROOT, SYNTHETIC_DOMAINS_ROOT):
        for path in sorted(root.rglob("*.yaml")):
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "domain" in raw and "scoring" in raw:
                found.append(path)
    return found


PACKS = _pack_files()


def _pack_id(path: Path) -> str:
    return path.parent.name if path.name == "spec.yaml" else path.stem


def _spec(path: Path) -> DomainSpec:
    return DomainSpec(**yaml.safe_load(path.read_text(encoding="utf-8")))


def _compiler_fields(source: DimensionSource) -> tuple[str, ...]:
    """The stored candidate properties the compiler reads; none when the source is not on the candidate."""
    return source.properties if source.owner == "candidate" else ()


# (pack, dimension) -> (the field health credits, the candidate fields the compiler reads).
KNOWN_DIFFERENCES: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = {
    # A secondary property the compiler also reads: geodecay's longitude, weightedrate's confidence.
    ("freight-matching", "deadhead_distance"): (("currentlat",), ("currentlat", "currentlon")),
    ("plasticos", "geo_proximity"): (("lat",), ("lat", "lon")),
    ("plasticos", "active_supply_geo"): (("lat",), ("lat", "lon")),
    ("_template", "proximity_score"): (("lat",), ("lat", "lon")),
    ("_template", "success_rate_score"): (("success_rate_90d",), ("success_rate_90d", "confidence")),
    # No candidateprop declared: the compiler reads its default property, health credits nothing.
    ("legal-discovery", "temporal_proximity"): ((), ("last_activity_date",)),
    ("research-agent", "recency"): ((), ("last_activity_date",)),
    ("roofing-company", "capacity_utilization"): ((), ("value",)),
    ("roofing-company", "price_competitiveness"): ((), ("price_per_unit",)),
    # A candidateprop the compiler does not read on the candidate: a customcypher expression, and a
    # traversalalias whose property lives on the alias node. Health still credits it.
    ("mortgage-brokerage", "approval_rate"): (("approvalratepct",), ()),
    ("_template", "category_match_score"): (("relevance_score",), ()),
}


def test_every_fixture_pack_is_measured() -> None:
    assert len(PACKS) == 16, [str(p) for p in PACKS]
    assert {_pack_id(p) for p in PACKS} >= {"plasticos", "orbital-logistics", "cheese-aging", "_template"}


def test_health_and_the_compiler_map_a_dimension_to_different_fields_only_where_listed() -> None:
    differences: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = {}
    measured = 0
    for path in PACKS:
        spec = _spec(path)
        assembler = ScoringAssembler(spec)
        for dim in spec.scoring.dimensions:
            measured += 1
            credited = dimension_scoring_field(dim)
            health = (credited,) if credited else ()
            compiler = _compiler_fields(assembler.dimension_source(dim))
            if health != compiler:
                differences[(_pack_id(path), dim.name)] = (health, compiler)
    assert differences == KNOWN_DIFFERENCES
    assert (measured, measured - len(differences)) == (60, 49)


@pytest.mark.parametrize("path", PACKS, ids=_pack_id)
def test_dimension_source_is_the_missing_predicate_the_compiler_tests(path: Path) -> None:
    spec = _spec(path)
    assembler = ScoringAssembler(spec)
    for dim in spec.scoring.dimensions:
        source = assembler.dimension_source(dim)
        predicate = assembler._source_missing_predicate(dim, include_confidence=True)
        if not source.properties:
            assert predicate is None, dim.name
            continue
        assert predicate == " OR ".join(f"{source.owner}.{prop} IS NULL" for prop in source.properties), dim.name


def _dimension(computation: str, **fields: Any) -> Any:
    from engine.config.schema import ScoringDimensionSpec

    return ScoringDimensionSpec(
        name="d", source="candidateproperty", computation=computation, weightkey="w_d", defaultweight=0.1, **fields
    )


@pytest.mark.parametrize(
    ("computation", "fields", "expected"),
    [
        ("candidateproperty", {"candidateprop": "rating"}, DimensionSource("candidate", ("rating",), False)),
        ("lognormalized", {}, DimensionSource("candidate", ("value",), False)),  # the compiler default
        (
            "geodecay",
            {"candidateprop": "lat", "candidateprop_lon": "lng"},
            DimensionSource("candidate", ("lat", "lng"), False),
        ),
        ("geodecay", {"candidateprop": "lat"}, DimensionSource("candidate", (), False)),  # longitude undeclared
        (
            "weightedrate",
            {"candidateprop": "rate", "queryprop": "trust"},
            DimensionSource("candidate", ("rate", "trust"), False),
        ),
        ("communitymatch", {"candidateprop": "community_id"}, DimensionSource("candidate", ("community_id",), True)),
        ("communitymatch", {}, DimensionSource("candidate", (), True)),  # community property undeclared
        ("traversalalias", {"alias": "cat"}, DimensionSource("cat", ("score",), True)),
        ("traversalalias", {}, DimensionSource(None, (), True)),
        ("kge", {"candidateprop": "kge_score"}, DimensionSource("candidate", ("kge_score",), True)),
        ("customcypher", {"expression": "1.0", "candidateprop": "rating"}, DimensionSource(None, (), True)),
        ("community_bridge", {}, DimensionSource(None, (), True)),
    ],
    ids=[
        "plain",
        "default-property",
        "geodecay",
        "geodecay-no-longitude",
        "weightedrate",
        "community",
        "community-undeclared",
        "alias",
        "alias-missing",
        "kge",
        "customcypher",
        "community-bridge",
    ],
)
def test_dimension_source_by_computation(computation: str, fields: dict[str, Any], expected: DimensionSource) -> None:
    spec = _spec(SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml")
    assert ScoringAssembler(spec).dimension_source(_dimension(computation, **fields)) == expected


def test_an_unknown_computation_has_no_source() -> None:
    spec = _spec(SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml")
    double: Any = type("Dim", (), {"computation": "not-a-computation", "name": "d", "candidateprop": "x"})()
    assert ScoringAssembler(spec).dimension_source(double) == DimensionSource(None, (), True)


def test_every_computation_is_classified() -> None:
    """A new computation must be placed: graph-computed, or a plain stored source."""
    plain = {
        ComputationType.GEODECAY,
        ComputationType.LOGNORMALIZED,
        ComputationType.INVERSELINEAR,
        ComputationType.CANDIDATEPROPERTY,
        ComputationType.WEIGHTEDRATE,
        ComputationType.PRICEALIGNMENT,
        ComputationType.TEMPORALPROXIMITY,
    }
    assert plain.isdisjoint(ScoringAssembler._GRAPH_COMPUTED_SOURCE)
    assert plain | ScoringAssembler._GRAPH_COMPUTED_SOURCE == set(ComputationType)


# ── Health keeps its own rule and its own numbers ─────────────────────────────


def test_health_credits_the_declared_candidateprop() -> None:
    assert dimension_scoring_field(_dimension("candidateproperty", candidateprop="rating")) == "rating"
    assert dimension_scoring_field(_dimension("lognormalized")) == ""
    # A customcypher dimension's candidateprop is still credited: health's rule, unchanged.
    assert dimension_scoring_field(_dimension("customcypher", expression="1.0", candidateprop="rating")) == "rating"
    spec = _spec(SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml")
    weights = {name: meta.scoring_weight for name, meta in build_field_map(spec, "OrbitalDepot").fields.items()}
    assert (weights["reliability"], weights["docking_ports"], weights["lat"]) == (0.6, 0.3, 0.0)


@pytest.mark.parametrize(
    ("gate_critical", "unlock", "weight", "staleness", "expected"),
    [
        (False, 0.0, 0.0, None, 10.0),
        (True, 0.0, 0.0, None, 1010.0),
        (False, 0.0, 0.5, None, 35.0),
        (True, 2.0, 0.5, 0, 1235.0),
        (False, 0.0, 0.0, 365, 0.0),
        (False, 0.0, 0.0, 73, 8.0),
    ],
)
def test_gap_priority_score_is_the_documented_arithmetic(
    gate_critical: bool, unlock: float, weight: float, staleness: int | None, expected: float
) -> None:
    score = gap_priority_score(
        is_gate_critical=gate_critical, unlock_score=unlock, scoring_weight=weight, staleness_days=staleness
    )
    assert score == pytest.approx(expected)
    # The expression prioritize_gaps_v2 inlined before the extraction, term for term.
    assert score == (1000 if gate_critical else 0) + (unlock * 100) + (weight * 50) + (
        (365 - (staleness or 0)) / 365 * 10
    )


def test_health_ranks_with_the_shared_arithmetic() -> None:
    spec = _spec(SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml")
    gaps = [
        FieldHealth(field_name="docking_ports", is_populated=False, is_gate_critical=True, scoring_weight=0.3),
        FieldHealth(field_name="reliability", is_populated=False, scoring_weight=0.6, staleness_days=73),
        FieldHealth(field_name="lat", is_populated=True),
    ]
    targets = prioritize_gaps_v2(gaps, spec)
    assert [(t.field_name, t.priority_score) for t in targets] == [
        ("docking_ports", 1025.0),
        ("reliability", pytest.approx(38.0)),
    ]
    rules = [{"rule_id": "r1", "input_fields": ["reliability"], "output_field": "docking_ports"}]
    unlocked = {t.field_name: t for t in prioritize_gaps_v2(gaps, spec, inference_rules=rules)}
    # docking_ports is read by one gate (1.0) and weighted 0.3: unlock_score 1.3.
    assert unlocked["reliability"].priority_score == pytest.approx(38.0 + 130.0)
    assert unlocked["reliability"].unlocks_rules == ["r1"]
