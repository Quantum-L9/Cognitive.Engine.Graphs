"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, gates, edge-predicates]
owner: engine-team
status: active
--- /L9_META ---

ADR-114. Edge predicates that compare the matched relationship with the request.

`equals_param` compares one relationship property with a query field;
`contains_param` asks whether a query field lies between two number properties.
The spec here is test-only: the synthetic orbital pack with a specification on
its STOCKS relationship. Shipped packs keep the Cypher they compiled to before.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from engine.compliance.prohibited_factors import ProhibitedFactorValidator, ProhibitedFactorViolationError
from engine.config.schema import DomainSpec, EdgePredicateSpec
from engine.config.settings import settings
from engine.gates.compiler import GateCompiler

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DIRECTION = "window_to_depot"
GATE = "grade_line_gate"
EQUALS: dict[str, Any] = {"property": "phase", "equals_param": "phase"}
CONTAINS: dict[str, Any] = {"property_min": "temp_min", "property_max": "temp_max", "contains_param": "burn_temp"}


def _raw(*predicates: dict[str, Any], nullbehavior: str = "fail") -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((FIXTURES / "domains" / "orbital-logistics" / "spec.yaml").read_bytes())
    stocks = next(edge for edge in raw["ontology"]["edges"] if edge["type"] == "STOCKS")
    stocks["properties"] = [
        {"name": "phase", "type": "string"},
        {"name": "temp_min", "type": "float"},
        {"name": "temp_max", "type": "float"},
    ]
    raw["queryschema"]["fields"] += [
        {"name": "grade_code", "type": "string"},
        {"name": "phase", "type": "string"},
        {"name": "burn_temp", "type": "float"},
    ]
    raw["gates"] = [
        {
            "name": GATE,
            "type": "traversal",
            "edgetype": "STOCKS",
            "tonode": "PropellantGrade",
            "candidateprop": "grade_code",
            "queryparam": "grade_code",
            "nullbehavior": nullbehavior,
            "edgepredicates": list(predicates),
        }
    ]
    return raw


def _spec(*predicates: dict[str, Any], **kwargs: Any) -> DomainSpec:
    return DomainSpec.model_validate(_raw(*predicates, **kwargs))


# ── Compiled form ────────────────────────────────────────────────────────────


def test_both_forms_bind_the_one_relationship_the_gate_matches() -> None:
    compiler = GateCompiler(_spec(EQUALS, CONTAINS, {"property": "phase", "present": True}))

    where = compiler.compile_all_gates(DIRECTION)

    assert where == (
        "(($grade_code IS NOT NULL AND (EXISTS { MATCH (candidate)-[rel:STOCKS]->(t:PropellantGrade)"
        " WHERE t.grade_code = $grade_code"
        " AND ($phase IS NULL OR rel.phase = $phase)"
        " AND ($burn_temp IS NULL OR ((rel.temp_min IS NULL OR rel.temp_min <= $burn_temp)"
        " AND (rel.temp_max IS NULL OR $burn_temp <= rel.temp_max)))"
        f" AND rel.phase IS NOT NULL AND rel.phase <> $gate_{GATE}_edge2blank" + " })))"
    )
    # The query fields are referenced by name; the compiler binds no value for them.
    assert compiler.last_query_params == {f"gate_{GATE}_edge2blank": ""}


def test_a_null_query_field_is_reported_and_never_a_gate_operand() -> None:
    """`nullbehavior: fail` rejects a request without grade_code, not one without phase or burn_temp."""
    compiler = GateCompiler(_spec(EQUALS, CONTAINS))

    where = compiler.compile_all_gates(DIRECTION)

    assert where.count("IS NOT NULL") == 1
    assert "$grade_code IS NOT NULL" in where
    assert set(compiler.last_null_checked_params[GATE]) == {"grade_code", "phase", "burn_temp"}
    assert compiler.last_null_fail_candidate_props == {}
    resolved: dict[str, object] = {"grade_code": "LOX", "phase": None, "burn_temp": None}
    assert compiler.validate_gates(resolved, match_direction=DIRECTION, reject_unbound=True) == []


def test_a_match_that_omits_the_fields_binds_them_as_null() -> None:
    from engine.config.loader import DomainPackLoader
    from engine.handlers import handle_match, init_dependencies
    from engine.state import get_state

    calls: list[tuple[str, dict[str, Any]]] = []

    class Driver:
        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
            calls.append((cypher, parameters))
            return []

    class Loader(DomainPackLoader):
        def load_domain(self, domain_id: str, *args: Any, **kwargs: Any) -> DomainSpec:
            return _spec(EQUALS, CONTAINS)

    get_state().reset()
    init_dependencies(Driver(), Loader(str(FIXTURES / "domains")))
    try:
        asyncio.run(
            handle_match(
                "orbital-logistics",
                {"query": {"grade_code": "LOX", "burn_temp": 0.731}, "match_direction": DIRECTION, "top_n": 5},
            )
        )
    finally:
        get_state().reset()

    [(cypher, parameters)] = [call for call in calls if "LIMIT $top_n" in call[0]]
    assert "rel.temp_min <= $burn_temp" in cypher
    assert "0.731" not in cypher
    assert parameters["burn_temp"] == 0.731
    assert parameters["phase"] is None


def test_line_identity_off_compiles_no_edge_predicate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "buyer_line_identity_enabled", False)
    compiler = GateCompiler(_spec(EQUALS, CONTAINS))

    where = compiler.compile_all_gates(DIRECTION)

    assert "$phase" not in where
    assert "$burn_temp" not in where
    assert compiler.last_null_checked_params == {GATE: ("grade_code",)}


# ── Refusals ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "predicate",
    [
        {"property": "phase"},
        {"property": "phase", "equals": "liquid", "equals_param": "phase"},
        {"property": "phase", "present": True, "equals_param": "phase"},
        {**CONTAINS, "equals_param": "phase"},
        {**CONTAINS, "property": "phase"},
        {"property_min": "temp_min", "contains_param": "burn_temp"},
        {"property_max": "temp_max", "contains_param": "burn_temp"},
        {"property": "phase", "contains_param": "burn_temp"},
        {"equals_param": "phase"},
        {**EQUALS, "property_min": "temp_min"},
    ],
)
def test_a_predicate_that_is_not_exactly_one_form_is_refused(predicate: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="edge predicate"):
        EdgePredicateSpec.model_validate(predicate)


@pytest.mark.parametrize(
    ("predicate", "reason"),
    [
        ({**EQUALS, "equals_param": "colour"}, "parameter colour is not a declared query field"),
        ({**CONTAINS, "contains_param": "colour"}, "parameter colour is not a declared query field"),
        ({**EQUALS, "property": "colour"}, "property colour is not declared on edge STOCKS"),
        ({**CONTAINS, "property_min": "low"}, "property low is not declared on edge STOCKS"),
        ({**CONTAINS, "property_max": "high"}, "property high is not declared on edge STOCKS"),
        ({**CONTAINS, "property_min": "phase"}, "bound phase requires a number property of edge STOCKS"),
        ({**CONTAINS, "property_max": "phase"}, "bound phase requires a number property of edge STOCKS"),
        ({**CONTAINS, "contains_param": "phase"}, "parameter phase requires a number query field"),
    ],
)
def test_undeclared_or_mistyped_names_are_refused_at_load_and_at_compile(
    predicate: dict[str, Any], reason: str
) -> None:
    raw = _raw(predicate)
    with pytest.raises(ValidationError, match=reason):
        DomainSpec.model_validate(raw)

    spec = _spec(EQUALS)
    spec.gates[0].edgepredicates = [EdgePredicateSpec.model_validate(predicate)]
    compiler = GateCompiler(spec)
    with pytest.raises(ValueError, match=reason):
        compiler.compile_all_gates(DIRECTION)


HOSTILE = "x} RETURN 1 //"


@pytest.mark.parametrize(
    ("predicate", "key"),
    [
        (EQUALS, "property"),
        (EQUALS, "equals_param"),
        (CONTAINS, "property_min"),
        (CONTAINS, "property_max"),
        (CONTAINS, "contains_param"),
    ],
)
def test_a_declared_name_that_is_not_an_identifier_never_reaches_cypher(predicate: dict[str, Any], key: str) -> None:
    raw = _raw({**predicate, key: HOSTILE})
    stocks = next(edge for edge in raw["ontology"]["edges"] if edge["type"] == "STOCKS")
    stocks["properties"].append({"name": HOSTILE, "type": "float"})
    raw["queryschema"]["fields"].append({"name": HOSTILE, "type": "float"})
    with pytest.raises(ValueError, match="(?i)label|identifier|invalid"):
        GateCompiler(DomainSpec.model_validate(raw)).compile_all_gates(DIRECTION)


@pytest.mark.parametrize(
    ("predicate", "blocked", "via"),
    [
        (EQUALS, "PHASE", "edgepredicates.property"),
        ({**EQUALS, "property": "temp_min"}, "phase", "edgepredicates.equals_param"),
        (CONTAINS, "temp_min", "edgepredicates.property_min"),
        (CONTAINS, "temp_max", "edgepredicates.property_max"),
        (CONTAINS, "burn_temp", "edgepredicates.contains_param"),
        ({"property": "phase", "equals": "liquid"}, "phase", "edgepredicates.property"),
    ],
)
def test_a_prohibited_factor_is_refused_in_every_edge_predicate_name(
    predicate: dict[str, Any], blocked: str, via: str
) -> None:
    raw = _raw(predicate)
    raw["compliance"] = {"prohibitedfactors": {"enabled": True, "blockedfields": [blocked]}}
    spec = DomainSpec.model_validate(raw)
    validator = ProhibitedFactorValidator(spec)
    with pytest.raises(ProhibitedFactorViolationError, match=via):
        validator.validate_gate(spec.gates[0])


# ── Shipped packs compile as before ──────────────────────────────────────────

# Per shipped pack: its gates before ADR-114, and the sha256 of their [Cypher, bound
# literals] compiled by the engine before ADR-114. A gate a pack adds later is not
# listed; a pack that changes a listed gate updates its entry in the same change.
BEFORE_ADR_114: dict[str, tuple[str, str]] = {
    "action_graph/action-proof/spec.yaml": (
        "available context_property correct_context correct_target no_terms_required target_property terms_confirmed terms_eligibility",
        "29bb775ba68c810c8824d3d896715cef4d440f3ad18c5a3c81a84b7c5f3f96cf",
    ),
    "design_packs/aios-god-agent/spec.yaml": (
        "capability_match execution_time_limit",
        "4e4ba65b2986b301b9b5154f482489d613a9c0a0b13a82f65a24795df8ae23a7",
    ),
    "design_packs/executive-assistant/spec.yaml": (
        "availability_check deadline_feasibility skill_match utilization_gate",
        "1155f5059843de736b23a7c8fc122a807569f91102660a4eeb284c7abf9e505b",
    ),
    "design_packs/freight-matching/spec.yaml": (
        "availability_window equipment_match weight_capacity",
        "6c41060d32a6b27558dc112cc1ed7bf07218714e4764d2a2224b776b9fbdaf13",
    ),
    "design_packs/healthcare-referral/spec.yaml": (
        "accepts_new_patients distance_max panel_capacity",
        "504eefffc64963ee399d261d84261830966683041b28d5cba7db1efafb66768f",
    ),
    "design_packs/idea-portfolio/spec.yaml": (
        "active_only exclude_self",
        "b9dad5786f17a18fac73386f0bbd13cd4c998ce6f6a43b166f0345024f06e21a",
    ),
    "design_packs/l9-org-r/spec.yaml": (
        "advances_objective objective_property required_decisions_decided",
        "3a8bdf0f57b3dd11316557cc84b9544a04f5617d96a31d2d96a572135790c2eb",
    ),
    "design_packs/l9-org/spec.yaml": (
        "advances_objective objective_property required_decisions_decided",
        "3a8bdf0f57b3dd11316557cc84b9544a04f5617d96a31d2d96a572135790c2eb",
    ),
    "design_packs/legal-discovery/spec.yaml": (
        "jurisdiction_match privilege_filter temporal_relevance",
        "e66f0fcb77f18b9c37ad07d70f0bc6bc983badce42fb74356f8571a7e06b8543",
    ),
    "design_packs/mortgage-brokerage/spec.yaml": (
        "creditscore_min dti_max loanamount_range loanpurpose_match ltv_max va_eligibility",
        "fed5ec53ab64c1a043b70198e537e28eea1164bc6371ffecb98d118a5c42769c",
    ),
    "design_packs/plasticos/spec.yaml": (
        "active_supply_available active_supply_polymer active_supply_volume contamination_threshold density_range exclusion_check food_grade_check fulfills_polymer_gate mfi_range polymer_capability_gate",
        "1f2e374346ecd8caaad2e9aa9790d72398023898db8d3c6f11d7038ca56a4c26",
    ),
    "design_packs/repo-as-agent/spec.yaml": (
        "capacity_check code_ownership",
        "2b520257e3abcd98b0de514444222f74f630e86be68fca41832acdf92ad775fb",
    ),
    "design_packs/research-agent/spec.yaml": (
        "code_availability dataset_availability publication_freshness",
        "1165b882c0087df6ce208466b0ee36535eeee6635f4fb8eadcabdb91c8ce6631",
    ),
    "design_packs/roofing-company/spec.yaml": (
        "availability_date capacity_check emergency_availability insurance_license service_area specialty_match",
        "eec8778275566bdc1a860031ad206317420d91eb3540c6080dfc8568858d479c",
    ),
    "domains/cheese-aging/spec.yaml": (
        "turnover_window washed_rind_only",
        "316db5df77776e0cd013eb3329579214a1afba029060693b25c61c348c5ecbc9",
    ),
    "domains/orbital-logistics/spec.yaml": (
        "enough_ports hazmat_capable",
        "8669af0b73a5af2336e6742f62132273d89454717c2f8de8c9bcd470ea83e3a6",
    ),
    "match_profile/match-profile/spec.yaml": (
        "approvals_granted serves_goal",
        "d9eef2c0ddd0d9a4b8252ef93326df2f7781c9349e650865f764da64237afd22",
    ),
    "test_only_packs/plasticos/spec.yaml": (
        "active_supply_available active_supply_polymer active_supply_volume contamination_threshold density_range exclusion_check food_grade_check fulfills_polymer_gate mfi_range polymer_capability_gate",
        "1f2e374346ecd8caaad2e9aa9790d72398023898db8d3c6f11d7038ca56a4c26",
    ),
    "test_only_packs/synthneutral/spec.yaml": (
        "kind_capability_gate load_threshold",
        "7a711bdbfd1bd618b7e5887438c8d4ea4dd6aa6f58e2bd627545ad9be066cccc",
    ),
    "two_writer_packs/twowriter/spec.yaml": (
        "kind_capability_gate",
        "2f8d5111f7880f2c8aa5224e284aad2b9ae006f765088a52042df172bcc1c9f2",
    ),
}


@pytest.mark.parametrize("relative", sorted(BEFORE_ADR_114))
def test_a_shipped_pack_compiles_byte_identically(relative: str) -> None:
    names, digest = BEFORE_ADR_114[relative]
    spec = DomainSpec.model_validate(yaml.safe_load((FIXTURES / relative).read_bytes()))
    gates = {gate.name: gate for gate in spec.gates}
    compiled = []
    for name in names.split():
        compiler = GateCompiler(spec)
        compiled.append([compiler.compile(gates[name]), compiler.last_query_params])
    assert hashlib.sha256(json.dumps(compiled, sort_keys=True).encode()).hexdigest() == digest
