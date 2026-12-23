"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, parameter-groups, georadius]
owner: engine-team
status: active
--- /L9_META ---

ADR-115. A pack can declare a tier table that turns a value of the request into a distance limit.

This covers the declaration: what loads, what is refused, and the table's checks.
Nothing applies the table to a match yet.

The spec is test-only: the synthetic orbital pack with one parameter group, one georadius gate and
one geodecay dimension.
"""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from engine.compliance.prohibited_factors import ProhibitedFactorValidator, ProhibitedFactorViolationError
from engine.config.schema import DomainSpec, GateType, gates_in_force
from engine.config.tier_table import TierTableError, check_tiers
from engine.gates.compiler import GateCompiler
from engine.gates.registry import GateRegistry

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DIRECTION = "window_to_depot"
SCHEMA = "orbital.reach/v1"
TIERS = [{"mass_kg": 100, "max_km": 200}, {"mass_kg": 200, "full_km": 300, "max_km": 500}]
GROUP: dict[str, Any] = {
    "name": "reach",
    "schemaid": SCHEMA,
    "matchdirections": [DIRECTION],
    "keyparam": "payload_mass_kg",
    "keymember": "mass_kg",
    "limitmember": "max_km",
    "plateaumember": "full_km",
    "limitunit": "kilometer",
    "originlat": "lat",
    "originlon": "lon",
    "originfallback": "pad",
    "maxtiers": 3,
    "bounds": {
        "mass_kg": {"min": 10, "max": 1000},
        "max_km": {"min": 0, "max": 1500},
        "full_km": {"min": 0, "max": 1500},
    },
    "tiers": TIERS,
}
GATE: dict[str, Any] = {
    "name": "within_reach",
    "type": "georadius",
    "candidateprop": "lat",
    "candidateprop_lon": "lon",
    "parametergroup": "reach",
}
DIMENSION: dict[str, Any] = {
    "name": "closeness",
    "source": "candidateproperty",
    "computation": "geodecay",
    "candidateprop": "lat",
    "queryprop": "lat",
    "candidateprop_lon": "lon",
    "queryprop_lon": "lon",
    "decayconstant": 1000.0,
    "parametergroup": "reach",
    "weightkey": "w_closeness",
    "defaultweight": 0.1,
}


def _raw(*, group: bool = True) -> dict[str, Any]:
    path = ROOT / "tests" / "fixtures" / "domains" / "orbital-logistics" / "spec.yaml"
    raw: dict[str, Any] = yaml.safe_load(path.read_bytes())
    raw["queryschema"]["fields"] += [{"name": "lat", "type": "float"}, {"name": "lon", "type": "float"}]
    dimension = copy.deepcopy(DIMENSION)
    if group:
        raw["parametergroups"] = [copy.deepcopy(GROUP)]
        raw["gates"].append(dict(GATE))
    else:
        del dimension["parametergroup"]
    raw["scoring"]["dimensions"].append(dimension)
    return raw


def _spec(**kwargs: Any) -> DomainSpec:
    return DomainSpec.model_validate(_raw(**kwargs))


# ── The table ────────────────────────────────────────────────────────────────


GOOD = {"mass_kg": 100, "max_km": 50}


def test_a_valid_table_is_taken_as_sent_and_its_plateau_defaults_to_the_limit() -> None:
    assert check_tiers(_spec().parametergroups[0], [GOOD]) == ([{**GOOD, "full_km": 50}], [])


def test_values_outside_the_bounds_are_clamped_and_reported() -> None:
    table = [{"mass_kg": 5, "max_km": 100}, {"mass_kg": 5000, "max_km": 9000, "full_km": -1}]
    applied, adjustments = check_tiers(_spec().parametergroups[0], table)
    assert applied == [
        {"mass_kg": 10, "max_km": 100, "full_km": 100},
        {"mass_kg": 1000, "max_km": 1500, "full_km": 0},
    ]
    assert adjustments == [
        {"tier": 0, "field": "mass_kg", "requested": 5, "applied": 10, "bound": "min"},
        {"tier": 1, "field": "mass_kg", "requested": 5000, "applied": 1000, "bound": "max"},
        {"tier": 1, "field": "max_km", "requested": 9000, "applied": 1500, "bound": "max"},
        {"tier": 1, "field": "full_km", "requested": -1, "applied": 0, "bound": "min"},
    ]


@pytest.mark.parametrize(
    ("tiers", "reason"),
    [
        ([{**GOOD, "ful_km": 40}], "schema_mismatch"),
        ([], "tier_count"),
        ([{"mass_kg": n, "max_km": 50} for n in (10, 20, 30, 40)], "tier_count"),
        (GOOD, "tier_count"),
        ([{"mass_kg": 100}], "member_missing"),
        ([7], "member_missing"),
        ([{"mass_kg": "100", "max_km": 50}], "member_invalid_type"),
        ([{"mass_kg": True, "max_km": 50}], "member_invalid_type"),
        ([{"mass_kg": 100, "max_km": float("nan")}], "member_invalid_type"),
        ([{**GOOD, "full_km": None}], "member_invalid_type"),
        ([GOOD, GOOD], "load_not_increasing"),
        # Two loads below the bound clamp to the same value.
        ([{"mass_kg": 1, "max_km": 5}, {"mass_kg": 2, "max_km": 6}], "load_not_increasing"),
        ([{**GOOD, "full_km": 51}], "full_score_exceeds_max"),
        ([GOOD, {"mass_kg": 200, "max_km": 49}], "max_miles_decreasing"),
    ],
)
def test_an_invalid_table_is_refused_with_one_reason(tiers: Any, reason: str) -> None:
    with pytest.raises(TierTableError, match=f"^{reason}$"):
        check_tiers(_spec().parametergroups[0], tiers)


# ── The gate ─────────────────────────────────────────────────────────────────


def test_the_gate_compiles_against_the_groups_parameters() -> None:
    spec = _spec()
    distance = (
        "point.distance(point({latitude: candidate.lat, longitude: candidate.lon}),"
        " point({latitude: $lat, longitude: $lon}))"
    )
    predicate = f"$pg_reach_limit IS NULL OR candidate.lon IS NULL OR {distance} <= $pg_reach_limit"
    assert GateCompiler(spec).compile(spec.gates[-1]) == f"(candidate.lat IS NULL OR ({predicate}))"
    assert GateRegistry.get_gate_class(GateType.GEORADIUS)(spec.gates[-1], spec).compile() == predicate


def test_a_gate_that_fails_on_null_excludes_a_candidate_without_coordinates() -> None:
    raw = _raw()
    raw["gates"][-1]["nullbehavior"] = "fail"
    spec = DomainSpec.model_validate(raw)
    where = GateCompiler(spec).compile(spec.gates[-1])
    assert where.startswith("(candidate.lat IS NOT NULL AND candidate.lon IS NOT NULL AND (")


# ── The match ────────────────────────────────────────────────────────────────


def _match(spec: DomainSpec, query: dict[str, Any], rows: list[Any]) -> tuple[Any, Any]:
    from engine.config.loader import DomainPackLoader
    from engine.handlers import handle_match, init_dependencies
    from engine.state import get_state

    calls: list[tuple[str, dict[str, Any]]] = []

    class Driver:
        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[Any]:
            calls.append((cypher, parameters))
            return copy.deepcopy(rows)

    class Loader(DomainPackLoader):
        def load_domain(self, domain_id: str, *args: Any, **kwargs: Any) -> DomainSpec:
            return spec

    get_state().reset()
    init_dependencies(Driver(), Loader(str(ROOT / "tests" / "fixtures" / "domains")))
    try:
        payload = {"query": query, "match_direction": DIRECTION, "top_n": 5}
        response = asyncio.run(handle_match("orbital-logistics", payload))
    finally:
        get_state().reset()
    volatile = {"query_id", "match_id", "execution_time_ms"}
    return calls, {key: value for key, value in response.items() if key not in volatile}


def _row(name: str, **node: Any) -> dict[str, Any]:
    return {"candidate": {"depot_id": name, **node}, "score": 0.5, "dimension_scores": {}, "absent_sources": []}


def test_a_pack_that_declares_the_table_matches_exactly_as_without_it() -> None:
    """Loaded and checked, never half applied: same statement, same parameters, same answer."""
    query = {"lat": 40.0, "lon": -90.0, "payload_mass_kg": 100, "reach": {"schema": SCHEMA, "tiers": [GOOD]}}
    rows = [_row("a", lat=1.0, lon=1.0), _row("b")]
    without = _match(_spec(group=False), query, rows)
    assert _match(_spec(), query, rows) == without
    assert "pg_reach" not in str(without)
    assert "parameter_groups" not in without[1]


def test_readers_of_the_gates_in_force_skip_it() -> None:
    assert [gate.name for gate in gates_in_force(_spec())] == ["hazmat_capable", "enough_ports"]


# ── Admission ────────────────────────────────────────────────────────────────


def _group(**changes: Any) -> Any:
    return lambda raw: raw["parametergroups"][0].update(changes)


def _gate(**changes: Any) -> Any:
    return lambda raw: raw["gates"][-1].update(changes)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_group(tiers=[{"mass_kg": 5, "max_km": 5}]), "lie outside bounds"),
        (_group(tiers=[GOOD, GOOD]), "load_not_increasing"),
        (_group(bounds={}), "exactly the three members"),
        (_group(keymember="max_km"), "exactly the three members"),
        (_group(limitunit="furlong"), "limitunit"),
        (_group(keyparam="a b"), "identifiers"),
        (_group(originlat="min_port"), "number query fields"),
        (_group(matchdirections=["elsewhere"]), "undeclared match direction"),
        (_group(unit="km"), "Extra inputs"),
        (_group(bounds={**GROUP["bounds"], "max_km": {"min": 5, "max": 1}}), "min <= max"),
        (lambda raw: raw["parametergroups"].append(GROUP), "Duplicate parameter group"),
        (lambda raw: raw["gates"].pop(), "no georadius gate enforces it"),
        (_gate(parametergroup="other"), "undeclared parameter group"),
        (_gate(queryparam="lat"), "not queryparam"),
        (_gate(candidateprop_lon="depot_id"), "not number properties"),
        (_gate(type="threshold"), "belong to a georadius gate"),
        (
            lambda raw: raw["gates"].append(
                {"name": "either", "type": "composite", "logic": "OR", "subgates": ["within_reach"]}
            ),
            "cannot be a subgate",
        ),
        (lambda raw: raw["scoring"]["dimensions"][0].update(parametergroup="reach"), "needs geodecay"),
        (lambda raw: raw["scoring"]["dimensions"][-1].update(parametergroup="other"), "a declared group"),
    ],
)
def test_a_pack_the_engine_cannot_enforce_is_refused(change: Any, message: str) -> None:
    raw = _raw()
    change(raw)
    with pytest.raises(ValidationError, match=message):
        DomainSpec.model_validate(raw)


@pytest.mark.parametrize("blocked", ["payload_mass_kg", "lon", "pad"])
def test_a_blocked_field_cannot_drive_the_limit(blocked: str) -> None:
    raw = _raw()
    raw["compliance"] = {"prohibitedfactors": {"enabled": True, "blockedfields": [blocked]}}
    spec = DomainSpec.model_validate(raw)
    with pytest.raises(ProhibitedFactorViolationError):
        ProhibitedFactorValidator(spec).validate_gate(spec.gates[-1])
