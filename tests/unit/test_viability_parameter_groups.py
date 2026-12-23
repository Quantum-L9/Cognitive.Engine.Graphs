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

ADR-115. A pack's tier table limits the distance to a candidate by a value of the request.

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
from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError

from engine.compliance.prohibited_factors import ProhibitedFactorValidator, ProhibitedFactorViolationError
from engine.config.schema import DomainSpec, GateType
from engine.config.settings import Settings, settings
from engine.config.tier_table import TierTableError, check_request, interpolate
from engine.gates.compiler import GateCompiler
from engine.gates.registry import GateRegistry
from engine.models.payloads import ParameterGroupReport
from engine.traversal.parameter_groups import resolve_parameter_groups

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DIRECTION = "window_to_depot"
SCHEMA = "orbital.reach/v1"
LIMIT, PLATEAU = "pg_reach_limit", "pg_reach_plateau"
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


@pytest.fixture
def groups_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)


def _report(query: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    resolved, reports = resolve_parameter_groups(_spec(), query, DIRECTION)
    return resolved, reports["reach"]


HERE = {"lat": 40.0, "lon": -90.0}


# ── The table ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("mass", "limit", "plateau"),
    [(1, 200, 200), (100, 200, 200), (150, 350, 250), (200, 500, 300), (9000, 500, 300)],
)
def test_the_limit_is_interpolated_and_the_end_tiers_hold_beyond_the_table(
    mass: float, limit: float, plateau: float
) -> None:
    resolved, report = _report({**HERE, "payload_mass_kg": mass})

    assert report["evaluated"] == {"mass_kg": mass, "max_km": limit, "full_km": plateau}
    assert (resolved[LIMIT], resolved[PLATEAU]) == (limit * 1000, plateau * 1000)


def test_the_limit_never_falls_as_the_key_rises() -> None:
    group = _spec().parametergroups[0]
    tiers = [{"mass_kg": 10, "max_km": 0.1, "full_km": 0.1}, {"mass_kg": 13, "max_km": 0.3, "full_km": 0.2}]
    limits = [interpolate(group, tiers, 9 + step / 100)[0] for step in range(500)]
    assert limits == sorted(limits)
    assert (limits[0], limits[-1]) == (0.1, 0.3)


def test_a_request_table_is_used_and_reported() -> None:
    tiers = [{"mass_kg": 100, "max_km": 50}]
    _resolved, report = _report({**HERE, "payload_mass_kg": 100, "reach": {"schema": SCHEMA, "tiers": tiers}})
    assert report == {
        "schema": SCHEMA,
        "outcome": "applied",
        "applied_tiers": [{"mass_kg": 100, "max_km": 50, "full_km": 50}],
        "evaluated": {"mass_kg": 100, "max_km": 50, "full_km": 50},
        "load_weight_absent": False,
        "adjustments": [],
        "reason": None,
    }


def test_a_request_without_a_table_gets_the_packs() -> None:
    _resolved, report = _report({**HERE, "payload_mass_kg": 100, "reach": None})
    assert (report["outcome"], report["reason"], report["adjustments"]) == ("defaulted", None, [])
    assert report["applied_tiers"][0] == {"mass_kg": 100, "max_km": 200, "full_km": 200}


def test_values_outside_the_bounds_are_clamped_and_reported() -> None:
    tiers = [{"mass_kg": 5, "max_km": 100}, {"mass_kg": 5000, "max_km": 9000, "full_km": -1}]
    _resolved, report = _report({**HERE, "payload_mass_kg": 1000, "reach": {"schema": SCHEMA, "tiers": tiers}})
    assert (report["outcome"], report["reason"]) == ("clamped", None)
    assert report["evaluated"] == {"mass_kg": 1000, "max_km": 1500, "full_km": 0}
    assert report["adjustments"] == [
        {"tier": 0, "field": "mass_kg", "requested": 5, "applied": 10, "bound": "min"},
        {"tier": 1, "field": "mass_kg", "requested": 5000, "applied": 1000, "bound": "max"},
        {"tier": 1, "field": "max_km", "requested": 9000, "applied": 1500, "bound": "max"},
        {"tier": 1, "field": "full_km", "requested": -1, "applied": 0, "bound": "min"},
    ]


def _table(*tiers: Any) -> dict[str, Any]:
    return {"schema": SCHEMA, "tiers": list(tiers)}


GOOD = {"mass_kg": 100, "max_km": 50}


@pytest.mark.parametrize(
    ("request_value", "reason"),
    [
        ("reach", "schema_mismatch"),
        ({"schema": "other/v1", "tiers": [GOOD]}, "schema_mismatch"),
        ({"tiers": [GOOD]}, "schema_mismatch"),
        (_table({**GOOD, "ful_km": 40}), "schema_mismatch"),
        (_table(), "tier_count"),
        (_table(*({"mass_kg": n, "max_km": 50} for n in (10, 20, 30, 40))), "tier_count"),
        ({"schema": SCHEMA, "tiers": GOOD}, "tier_count"),
        (_table({"mass_kg": 100}), "member_missing"),
        (_table(7), "member_missing"),
        (_table({"mass_kg": "100", "max_km": 50}), "member_invalid_type"),
        (_table({"mass_kg": True, "max_km": 50}), "member_invalid_type"),
        (_table({"mass_kg": 100, "max_km": float("nan")}), "member_invalid_type"),
        (_table({**GOOD, "full_km": None}), "member_invalid_type"),
        (_table(GOOD, GOOD), "load_not_increasing"),
        # Two loads below the bound clamp to the same value.
        (_table({"mass_kg": 1, "max_km": 5}, {"mass_kg": 2, "max_km": 6}), "load_not_increasing"),
        (_table({**GOOD, "full_km": 51}), "full_score_exceeds_max"),
        (_table(GOOD, {"mass_kg": 200, "max_km": 49}), "max_miles_decreasing"),
    ],
)
def test_an_invalid_table_falls_back_to_the_packs_and_says_why(request_value: Any, reason: str) -> None:
    _resolved, report = _report({**HERE, "payload_mass_kg": 100, "reach": request_value})
    assert (report["outcome"], report["reason"]) == ("refused", reason)
    assert report["evaluated"] == {"mass_kg": 100, "max_km": 200, "full_km": 200}
    assert report["applied_tiers"][0]["max_km"] == 200


# ── No limit ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mass", [None, 0, -5, "100", True, float("nan"), float("inf")])
def test_without_a_usable_key_value_no_limit_applies(mass: Any) -> None:
    resolved, report = _report({**HERE, "payload_mass_kg": mass})
    assert (resolved[LIMIT], resolved[PLATEAU]) == (None, None)
    assert (report["outcome"], report["reason"]) == ("refused", "load_weight_absent")
    assert report["load_weight_absent"] is True
    assert report["applied_tiers"] == []
    assert set(report["evaluated"].values()) == {None}
    assert report["adjustments"] == ["no distance limit applied: the request carries no load weight"]


@pytest.mark.parametrize(
    "where", [{}, {"lat": 40.0}, {"lat": 91.0, "lon": 0.0}, {"pad": {"postal_code": "1"}}, {"pad": "x"}]
)
def test_without_an_origin_no_limit_applies(where: dict[str, Any]) -> None:
    resolved, report = _report({**where, "payload_mass_kg": 100})
    assert resolved[LIMIT] is None
    assert (report["outcome"], report["reason"]) == ("refused", "origin_absent")
    assert report["load_weight_absent"] is False
    assert report["evaluated"] == {"mass_kg": 100, "max_km": None, "full_km": None}


def test_the_origin_falls_back_to_the_declared_object_and_never_replaces_a_position() -> None:
    pad = {"lat": 10.0, "lon": 20.0}
    resolved, report = _report({"payload_mass_kg": 100, "pad": pad, "lat": None})
    assert (resolved["lat"], resolved["lon"], report["outcome"]) == (10.0, 20.0, "defaulted")
    resolved, _ = _report({**HERE, "payload_mass_kg": 100, "pad": pad})
    assert (resolved["lat"], resolved["lon"]) == (40.0, -90.0)


def test_a_request_cannot_set_the_resolved_parameters() -> None:
    resolved, _ = _report({**HERE, LIMIT: 9e9, PLATEAU: 9e9})
    assert (resolved[LIMIT], resolved[PLATEAU]) == (None, None)


def test_a_direction_the_group_does_not_cover_binds_null_and_reports_nothing() -> None:
    resolved, reports = resolve_parameter_groups(_spec(), {**HERE, "payload_mass_kg": 100}, "another")
    assert (resolved[LIMIT], reports) == (None, {})


# ── Compiled form ────────────────────────────────────────────────────────────

DISTANCE = (
    "point.distance(point({latitude: candidate.lat, longitude: candidate.lon}),"
    " point({latitude: $lat, longitude: $lon}))"
)


@pytest.mark.usefixtures("groups_on")
def test_the_gate_and_the_score_read_the_resolved_parameters() -> None:
    from engine.scoring.assembler import ScoringAssembler

    spec = _spec()
    compiler = GateCompiler(spec)
    assert compiler.compile_all_gates(DIRECTION).endswith(
        f" AND ((candidate.lat IS NULL OR (${LIMIT} IS NULL OR candidate.lon IS NULL OR {DISTANCE} <= ${LIMIT})))"
    )
    assert compiler.last_null_pass_candidate_props == {"within_reach": ("lat", "lon")}
    assert GateRegistry.get_gate_class(GateType.GEORADIUS)(spec.gates[-1], spec).compile() in compiler.compile(
        spec.gates[-1]
    )
    clause, _ = ScoringAssembler(spec).assemble_scoring_clause(DIRECTION, {})
    assert (
        f"CASE WHEN ${LIMIT} IS NULL THEN 1.0 / (1.0 + {DISTANCE} / 1000.0) WHEN {DISTANCE} <= ${PLATEAU} THEN 1.0 "
        f"WHEN {DISTANCE} >= ${LIMIT} THEN 0.0 ELSE (${LIMIT} - {DISTANCE}) / (${LIMIT} - ${PLATEAU}) END"
    ) in clause


def test_a_gate_that_fails_on_null_excludes_a_candidate_without_coordinates() -> None:
    raw = _raw()
    raw["gates"][-1]["nullbehavior"] = "fail"
    spec = DomainSpec.model_validate(raw)
    where = GateCompiler(spec).compile(spec.gates[-1])
    assert where.startswith("(candidate.lat IS NOT NULL AND candidate.lon IS NOT NULL AND (")


# ── The match ────────────────────────────────────────────────────────────────


def _match(
    monkeypatch: pytest.MonkeyPatch, spec: DomainSpec, query: dict[str, Any], rows: list[Any]
) -> tuple[Any, Any]:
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

    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", False)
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


QUERY = {**HERE, "payload_mass_kg": 100, "reach": {"schema": SCHEMA, "tiers": [GOOD]}}


def test_off_the_query_its_parameters_and_the_answer_are_as_without_the_group(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings.model_fields["match_parameter_groups_enabled"].default is False
    rows = [_row("a", lat=1.0, lon=1.0), _row("b")]
    without = _match(monkeypatch, _spec(group=False), QUERY, rows)
    assert _match(monkeypatch, _spec(), QUERY, rows) == without
    assert "parameter_groups" not in without[1]


@pytest.mark.usefixtures("groups_on")
def test_the_answer_reports_the_group_and_counts_what_was_not_measured(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row("a", lat=1.0, lon=1.0), _row("b"), _row("c", lat=1.0)]
    calls, response = _match(monkeypatch, _spec(), QUERY, rows)
    [(cypher, parameters)] = calls
    assert (parameters[LIMIT], parameters[PLATEAU]) == (50000.0, 50000.0)
    assert f"${LIMIT}" in cypher
    report = response["parameter_groups"]["reach"]
    assert report["outcome"] == "applied"
    assert report["adjustments"] == [
        "2 of 3 returned candidates have no coordinates and were kept without a distance check"
    ]
    _assert_published(report)
    # Nothing is said about coordinates when no limit was applied to anyone.
    _calls, response = _match(monkeypatch, _spec(), HERE, rows)
    report = response["parameter_groups"]["reach"]
    assert report["adjustments"] == ["no distance limit applied: the request carries no load weight"]
    _assert_published(report)


def _assert_published(report: dict[str, Any]) -> None:
    schema = yaml.safe_load((ROOT / "contracts" / "payloads" / "match-response.schema.yaml").read_text())
    Draft202012Validator(schema["properties"]["parameter_groups"]["additionalProperties"]).validate(report)
    TypeAdapter(ParameterGroupReport).validate_python(report, strict=True)


@pytest.mark.parametrize("groups_on", [False, True])
def test_admission_lists_exactly_the_parameters_a_match_binds(monkeypatch: pytest.MonkeyPatch, groups_on: bool) -> None:
    """Listed while off, a pack that names one itself would load and then fail every match."""
    from engine.config.loader import _bindable_parameters

    monkeypatch.setattr(settings, "match_parameter_groups_enabled", groups_on)
    [(_cypher, parameters)] = _match(monkeypatch, _spec(), QUERY, [])[0]
    assert {name for name in parameters if name.startswith("pg_")} == ({LIMIT, PLATEAU} if groups_on else set())
    assert {name for name in _bindable_parameters(_spec()) if name.startswith("pg_")} == (
        {LIMIT, PLATEAU} if groups_on else set()
    )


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


def test_a_refused_table_names_its_reason_as_an_error() -> None:
    with pytest.raises(TierTableError, match="^tier_count$"):
        check_request(_spec().parametergroups[0], _table())
