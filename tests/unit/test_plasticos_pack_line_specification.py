"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, edge-predicate, line-specification]
owner: engine-team
status: active
--- /L9_META ---

PlasticOS pack 1.8.0: a capability line carries its specification, and a match reads it.

* the line item, the ``PROCESSES`` edge and ``edgeproperties`` declare the same line facts;
* ``line_specification_gate`` compares them with the load on one relationship;
* every field a line producer sends is admitted, whatever the pack declares;
* the pack grants match and sync to its own tenant.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import DomainSpec, SyncEndpointSpec
from engine.gates.compiler import GateCompiler
from engine.handlers import ValidationError, _enforce_capability
from engine.sync.row_contract import SyncRowContract
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.plasticos_lines import LINE_FACTS, facility_row, full_line

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PACKS = {
    "design": DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml",
    "test-only": FIXTURES / "test_only_packs" / "plasticos" / "spec.yaml",
}
DIRECTION = "supply_opportunity_to_buyer_facility"


@pytest.fixture(params=sorted(PACKS))
def spec(request: pytest.FixtureRequest) -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(PACKS[request.param].read_text(encoding="utf-8")))


def _facilities(spec: DomainSpec) -> SyncEndpointSpec:
    assert spec.sync is not None
    return next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/facilities")


def _types(properties: list[Any]) -> dict[str, str]:
    return {prop.name: prop.type.value for prop in properties}


def test_a_line_fact_has_one_type_on_the_item_the_edge_and_the_request(spec: DomainSpec) -> None:
    """An ``equals_param`` whose two sides differ in type loads and then matches nothing."""
    facility = next(node for node in spec.ontology.nodes if node.label == "Facility")
    lines = next(prop for prop in facility.properties if prop.name == "processed_polymers")
    assert lines.items is not None
    item = _types(lines.items.properties or [])
    edge = _types(next(edge for edge in spec.ontology.edges if edge.type == "PROCESSES").properties)
    child = (_facilities(spec).childsync or [])[0]
    assert {name: item.get(name) for name in LINE_FACTS} == LINE_FACTS
    assert {name: edge.get(name) for name in LINE_FACTS} == LINE_FACTS
    assert set(LINE_FACTS) <= set(child.edgeproperties or [])

    query = {field.name: field for field in spec.queryschema.fields}
    gate = next(gate for gate in spec.gates if gate.name == "line_specification_gate")
    compared = [predicate for predicate in gate.edgepredicates or [] if predicate.query_param() is not None]
    assert [predicate.query_param() for predicate in compared] == ["form", "mfi", "density"]
    for predicate in compared:
        field = query[predicate.query_param() or ""]
        assert field.required is False
        assert {edge[name] for name in predicate.edge_properties()} == {field.type.value}


def test_the_specification_is_read_on_the_line_that_accepts_the_polymer(spec: DomainSpec) -> None:
    compiler = GateCompiler(spec)
    gates = {gate.name: gate for gate in spec.gates}
    names = list(gates)
    assert names.index("polymer_capability_gate") < names.index("line_specification_gate")
    assert gates["line_specification_gate"].matchdirections == [DIRECTION]

    where = compiler.compile(gates["line_specification_gate"])

    assert where.count("EXISTS {") == 1
    for clause in (
        "t.code = $polymer_type",
        "rel.direction = $gate_line_specification_gate_edge0",
        "rel.form IS NOT NULL AND rel.form <> $gate_line_specification_gate_edge1blank",
        "($form IS NULL OR rel.form = $form)",
        "(rel.mfi_min IS NULL OR rel.mfi_min <= $mfi) AND (rel.mfi_max IS NULL OR $mfi <= rel.mfi_max)",
        "($density IS NULL OR ((rel.density_min IS NULL OR rel.density_min <= $density)",
        "AND (rel.density_max IS NULL OR $density <= rel.density_max))",
    ):
        assert clause in where
    assert compiler.last_query_params["gate_line_specification_gate_edge0"] == "in"


@pytest.mark.parametrize("whole_numbers", [False, True], ids=["float", "whole number"])
def test_no_field_a_line_producer_sends_refuses_the_row(spec: DomainSpec, whole_numbers: bool) -> None:
    """One wrongly typed declared value refuses a whole batch, so every field is sent with its real type."""
    line = full_line("101")
    if whole_numbers:  # JSON may carry 4.0 as 4
        line = {name: int(value) if isinstance(value, float) else value for name, value in line.items()}
    contract = SyncRowContract.from_spec(spec, _facilities(spec))
    batch = [facility_row(11, [line], approved_research_fields="capacity_tons_month,food_grade_certified")]

    assert contract.defects(batch, refuse_undeclared=False) == []

    [row], dropped = contract.project(batch)
    [stored] = row["children"]["processed_polymers"]
    assert {name: stored[name] for name in LINE_FACTS} == {name: line[name] for name in LINE_FACTS}
    assert row["node"]["approved_research_fields"] == "capacity_tons_month,food_grade_certified"
    declared = {"code", "line_id", "direction", "provenance", *LINE_FACTS}
    assert {key.removeprefix("processed_polymers[].") for key in dropped} == set(line) - declared


def test_a_mistyped_line_fact_is_named_in_the_refusal(spec: DomainSpec) -> None:
    contract = SyncRowContract.from_spec(spec, _facilities(spec))
    batch = [facility_row(11, [{**full_line("101"), "mfi_max": "0.8"}])]
    [defect] = contract.defects(batch, refuse_undeclared=False)
    assert "mfi_max" in defect


def test_the_pack_grants_match_and_sync_to_its_own_tenant(spec: DomainSpec, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "capability_auth_enabled", True)
    monkeypatch.setattr(settings, "l9_env", "production")
    for action in ("match", "sync"):
        _enforce_capability("plasticos", action, spec)
        with pytest.raises(ValidationError, match="lacks capability"):
            _enforce_capability("another-tenant", action, spec)


async def test_a_load_that_omits_the_fields_binds_null_and_lists_them_as_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gaps a caller reads keep their contract: one entry per omitted field, naming each gate that reads it."""
    from engine.config.loader import DomainPackLoader
    from engine.config.settings import settings
    from engine.handlers import handle_match, init_dependencies
    from engine.models.payloads import EvidenceGap
    from engine.state import get_state

    monkeypatch.setattr(settings, "match_evidence_gap_fields_enabled", True)
    calls: list[dict[str, Any]] = []

    class Driver:
        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
            calls.append(parameters)
            return []

    get_state().reset()
    init_dependencies(Driver(), DomainPackLoader(str(DESIGN_PACKS_ROOT)))
    try:
        response = await handle_match(
            "plasticos",
            {"query": {"polymer_type": "HDPE"}, "match_direction": DIRECTION, "top_n": 5},
        )
    finally:
        get_state().reset()

    [parameters] = [call for call in calls if "top_n" in call]
    assert {name: parameters[name] for name in ("form", "mfi", "density")} == dict.fromkeys(("form", "mfi", "density"))
    listed = [EvidenceGap.model_validate(gap) for gap in response["query_evidence_gaps"]]
    assert {gap.owner for gap in listed} == {"query"}
    gaps = {gap.field: gap.source_ids for gap in listed}
    assert gaps["form"] == ["line_specification_gate"]
    assert gaps["mfi"] == ["mfi_range", "line_specification_gate"]
    assert gaps["density"] == ["density_range", "line_specification_gate"]
