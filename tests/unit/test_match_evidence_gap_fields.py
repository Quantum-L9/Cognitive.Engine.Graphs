"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, evidence-gaps, feature-flags, golden]
owner: engine-team
status: active
--- /L9_META ---

WP2.1 (``match_evidence_gap_fields_enabled``): field-level evidence gaps on match rows, without a graph.

* The flag is a bool, default off, documented.
* Flag off, ``handle_match`` sends the same Cypher and parameters and returns the same response as
  main ``a10544c`` did, byte for byte (``MAIN_TRANSCRIPT``, taken on that commit before the change).
* Flag on, the only difference is the ``evidence_gaps`` key on each row.
* The entries: a missing dimension's stored property, a PASS gate that passed on a null, a FAIL gate
  that failed on a null (excluded rows), a null request field; never a present value, never a gate
  that failed on a known value; a source that is not a plain stored property is not researchable.

Fixtures: two synthetic packs (read only) served from a temporary root, and a fake graph driver that
records every query and answers the ranking and the exclusion query with fixed rows.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec, GateSpec, ManagedByType
from engine.config.settings import Settings, settings
from engine.gates.compiler import GateCompiler
from engine.handlers import handle_match, init_dependencies
from engine.health.evidence_gaps import (
    DimensionRead,
    EvidenceGapPlan,
    build_evidence_gap_plan,
    researchable_properties,
    row_evidence_gaps,
)
from engine.models.payloads import EvidenceGap, MatchCandidate
from engine.scoring.assembler import ScoringAssembler
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT
from tests.fixtures.match_response_contract import _PAYLOADS, draft_response_validator

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = REPO / "docs" / "FEATURE_GATES.md"
FLAG = "match_evidence_gap_fields_enabled"
DIAGNOSTICS = "match_gate_exclusion_diagnostics_enabled"
VOLATILE = ("query_id", "execution_time_ms")
SYNTHNEUTRAL = "synthneutral"
ORBITAL = "orbital-logistics"

SCENARIOS: dict[str, dict[str, Any]] = {
    # A PASS threshold gate on candidate.max_load / $load, a FAIL traversal gate, a lognormalized
    # dimension on max_load and a communitymatch dimension on region. The request sends no `load`.
    SYNTHNEUTRAL: {
        "pack": REPO / "tests" / "fixtures" / "test_only_packs" / SYNTHNEUTRAL / "spec.yaml",
        "request": {
            "query": {"kind_code": "K1"},
            "match_direction": "request_to_station",
            "top_n": 10,
            "weights": {"w_load": 0.5, "w_region": 0.5},
        },
        "ranked": [
            {
                "candidate": {"station_id": "S1", "title": "One", "max_load": 300.0, "region": "north"},
                "score": 0.66,
                "dimension_scores": {"load_headroom": 0.82, "region_fit": 0.5},
                "dimension_known": {"load_headroom": True, "region_fit": True},
                "absent_sources": [],
            },
            {
                "candidate": {"station_id": "S2", "title": "Two"},
                "score": 0.25,
                "dimension_scores": {"load_headroom": 0.0, "region_fit": 0.5},
                "dimension_known": {"load_headroom": False, "region_fit": False},
                "absent_sources": ["load_headroom", "region_fit"],
            },
        ],
        "excluded": [{"candidate": {"station_id": "S3", "title": "Three", "max_load": 10.0}, "failed": [1]}],
    },
    # Two FAIL gates on candidate properties (boolean accepts_hazmat, threshold docking_ports >=
    # $min_ports) and two dimensions (reliability, docking_ports).
    ORBITAL: {
        "pack": SYNTHETIC_DOMAINS_ROOT / ORBITAL / "spec.yaml",
        "request": {"query": {"min_ports": 4}, "match_direction": "window_to_depot", "top_n": 10},
        "ranked": [
            {
                "candidate": {"depot_id": "D1", "docking_ports": 6, "accepts_hazmat": True},
                "score": 0.2,
                "dimension_scores": {"depot_reliability": 0.0, "port_capacity": 0.66},
                "dimension_known": {"depot_reliability": False, "port_capacity": True},
                "absent_sources": ["depot_reliability"],
            },
        ],
        "excluded": [
            {"candidate": {"depot_id": "D2", "accepts_hazmat": True, "reliability": 0.9}, "failed": [1]},
            {
                "candidate": {"depot_id": "D3", "docking_ports": 1, "accepts_hazmat": True, "reliability": 0.4},
                "failed": [1],
            },
            {"candidate": {"depot_id": "D4", "docking_ports": 2}, "failed": [0, 1]},
        ],
    },
}

# sha256 of the canonical JSON transcript (every query and parameter map, then the response) that
# main a10544c produced for each (pack, exclusion diagnostics) before this flag existed.
MAIN_TRANSCRIPT = {
    (SYNTHNEUTRAL, False): "f3a039693fcc93261d6a697515745b31bc33999416e92774bc317acd5b09d585",
    (SYNTHNEUTRAL, True): "7a0e4054ae511d98e5327064b078266b3e3703888eb3bcbf5cb4e834f38cb2e3",
    (ORBITAL, False): "37a2ef7e0cd31bae7bc8c9a5f5bfeb4d6e1b048a378ed7f98a7d246d09597fda",
    (ORBITAL, True): "6a8e90b0ad9b7aa283220b6f0fcf658e368bae824c57722d79134a690e3ff563",
}


class _RecordingDriver:
    """Records each query; answers the ranking and exclusion queries with the scenario's rows."""

    def __init__(self, scenario: dict[str, Any]) -> None:
        self.scenario = scenario
        self.calls: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append({"cypher": cypher, "parameters": list(parameters.items()), "database": database})
        if "AS per_row" in cypher:
            return copy.deepcopy(self.scenario["excluded"])
        if "LIMIT $top_n" in cypher:
            return copy.deepcopy(self.scenario["ranked"])
        return []


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=False, separators=(",", ":"), ensure_ascii=False, default=repr).encode()


async def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pack: str, *, flag: bool, diagnostics: bool
) -> dict[str, Any]:
    """One ``handle_match``: ``{"calls": every query sent, "response": the response without volatile keys}``."""
    scenario = SCENARIOS[pack]
    monkeypatch.setattr(settings, FLAG, flag)
    monkeypatch.setattr(settings, DIAGNOSTICS, diagnostics)
    root = tmp_path / f"packs-{flag}-{diagnostics}"
    (root / pack).mkdir(parents=True)
    shutil.copy(scenario["pack"], root / pack / "spec.yaml")
    driver = _RecordingDriver(scenario)
    init_dependencies(driver, DomainPackLoader(str(root)))  # type: ignore[arg-type]
    response = await handle_match(pack, copy.deepcopy(scenario["request"]))
    return {"calls": driver.calls, "response": {k: v for k, v in response.items() if k not in VOLATILE}}


def _gaps(transcript: dict[str, Any], id_property: str) -> dict[str, list[dict[str, Any]]]:
    return {row["candidate"][id_property]: row["evidence_gaps"] for row in transcript["response"]["candidates"]}


def _spec(pack: str) -> DomainSpec:
    path: Path = SCENARIOS[pack]["pack"]
    return DomainPackLoader(config_path=str(path.parents[1])).load_domain(pack)


# ── The flag ──────────────────────────────────────────────────────────────────


def test_the_flag_is_a_bool_that_defaults_off_and_is_documented_once_in_a_table() -> None:
    field = Settings.model_fields[FLAG]
    assert (field.annotation, field.default) == (bool, False)
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and f"`{FLAG}`" in line
    ]
    assert len(rows) == 1
    assert f"`{FLAG.upper()}`" in rows[0]
    assert "| `False` |" in rows[0]


# ── Flag off is main; flag on only adds the key ───────────────────────────────


@pytest.mark.parametrize(("pack", "diagnostics"), sorted(MAIN_TRANSCRIPT))
async def test_flag_off_is_byte_identical_to_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pack: str, diagnostics: bool
) -> None:
    transcript = await _run(tmp_path, monkeypatch, pack, flag=False, diagnostics=diagnostics)
    assert hashlib.sha256(_canonical(transcript)).hexdigest() == MAIN_TRANSCRIPT[(pack, diagnostics)]
    assert not any("evidence_gaps" in row for row in transcript["response"]["candidates"])


@pytest.mark.parametrize(("pack", "diagnostics"), sorted(MAIN_TRANSCRIPT))
async def test_flag_on_only_adds_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pack: str, diagnostics: bool
) -> None:
    off = await _run(tmp_path, monkeypatch, pack, flag=False, diagnostics=diagnostics)
    on = await _run(tmp_path, monkeypatch, pack, flag=True, diagnostics=diagnostics)
    assert on["calls"] == off["calls"]  # no query added, no Cypher or parameter changed
    rows = on["response"]["candidates"]
    assert all("evidence_gaps" in row for row in rows)
    stripped = [{k: v for k, v in row.items() if k != "evidence_gaps"} for row in rows]
    assert _canonical({**on["response"], "candidates": stripped}) == _canonical(off["response"])


async def test_the_flag_needs_the_match_consumer_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_consumer_contract_enabled", False)
    transcript = await _run(tmp_path, monkeypatch, SYNTHNEUTRAL, flag=True, diagnostics=True)
    assert not any("evidence_gaps" in row for row in transcript["response"]["candidates"])


# ── The entries ───────────────────────────────────────────────────────────────

LOAD_REQUEST_GAP = {
    "field": "load",
    "owner": "query",
    "node_label": "Request",
    "source": "gate",
    "source_ids": ["load_threshold"],
    "gate_critical": True,
    "priority_score": 1010.0,
    "researchable": True,
}
REGION_GAP = {
    "field": "region",
    "owner": "candidate",
    "node_label": "Station",
    "source": "dimension",
    "source_ids": ["region_fit"],
    "gate_critical": False,
    "priority_score": 10.0,  # region_fit declares defaultweight 0.0
    "researchable": False,  # communitymatch: a community assignment is not a research request
}
RELIABILITY_GAP = {
    "field": "reliability",
    "owner": "candidate",
    "node_label": "OrbitalDepot",
    "source": "dimension",
    "source_ids": ["depot_reliability"],
    "gate_critical": False,
    "priority_score": 40.0,  # 0.6 * 50 + 10
    "researchable": True,
}


async def test_ranked_rows_list_missing_dimension_fields_null_passed_gates_and_null_request_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gaps = _gaps(await _run(tmp_path, monkeypatch, SYNTHNEUTRAL, flag=True, diagnostics=True), "station_id")
    # S1 stores max_load and region: nothing of its own is missing. `load` was not sent, so the
    # PASS gate load_threshold constrained no row: the same request-side entry on every row.
    assert gaps["S1"] == [LOAD_REQUEST_GAP]
    # S2 stores neither. max_load is read by the gate (it passed on the null) and by load_headroom:
    # one merged entry, gate first. 1000 + 0.5 * 50 + 10.
    assert gaps["S2"] == [
        {
            "field": "max_load",
            "owner": "candidate",
            "node_label": "Station",
            "source": "gate",
            "source_ids": ["load_threshold", "load_headroom"],
            "gate_critical": True,
            "priority_score": 1035.0,
            "researchable": True,
        },
        LOAD_REQUEST_GAP,
        REGION_GAP,
    ]
    # S3 was excluded by the traversal gate: a missing path, not a field. Its max_load is known.
    assert gaps["S3"] == [LOAD_REQUEST_GAP, REGION_GAP]


async def test_excluded_rows_tell_a_null_that_failed_a_gate_from_a_known_value_that_failed_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transcript = await _run(tmp_path, monkeypatch, ORBITAL, flag=True, diagnostics=True)
    gaps = _gaps(transcript, "depot_id")
    assert gaps["D1"] == [RELIABILITY_GAP]  # ranked: only its unscored dimension
    # D2 has no docking_ports: enough_ports (FAIL) failed on the null. 1000 + 0.3 * 50 + 10.
    assert gaps["D2"] == [
        {
            "field": "docking_ports",
            "owner": "candidate",
            "node_label": "OrbitalDepot",
            "source": "gate",
            "source_ids": ["enough_ports", "port_capacity"],
            "gate_critical": True,
            "priority_score": 1025.0,
            "researchable": True,
        }
    ]
    # D3 failed enough_ports on a known value (1 < 4), and its reliability is stored: no gap at all.
    assert gaps["D3"] == []
    # D4 failed both gates: hazmat_capable on a null, enough_ports on a known value (2 < 4).
    assert gaps["D4"] == [
        {
            "field": "accepts_hazmat",
            "owner": "candidate",
            "node_label": "OrbitalDepot",
            "source": "gate",
            "source_ids": ["hazmat_capable"],
            "gate_critical": True,
            "priority_score": 1010.0,
            "researchable": True,
        },
        RELIABILITY_GAP,
    ]
    for row in transcript["response"]["candidates"]:
        if row["eligible"] is False:
            assert set(row["candidate"]) == {"depot_id"}  # still the identity alone: names, never values
        MatchCandidate.model_validate(row)


# ── row_evidence_gaps on a hand-built plan ────────────────────────────────────


def _plan(*dimensions: DimensionRead, researchable: frozenset[str] = frozenset({"a", "b"})) -> EvidenceGapPlan:
    return EvidenceGapPlan(
        candidate_label="Node",
        dimensions=dimensions,
        null_pass_props={"pass_gate": ("a",)},
        null_fail_props={"fail_gate": ("b",)},
        researchable_candidate_fields=researchable,
    )


def test_a_present_value_is_never_listed() -> None:
    plan = _plan(DimensionRead("d", 0.4, ("a", "b"), False))
    node = {"a": 0, "b": False}  # a known zero and a known false are values
    assert row_evidence_gaps(plan, node, missing_dimensions=["d"], failed_gates=["fail_gate"]) == []
    # A dimension that is missing while its stored source is present (an unusable value, or a
    # missing required evidence reference) lists nothing either.
    assert row_evidence_gaps(plan, node, missing_dimensions=["d"]) == []


def test_a_row_without_a_readable_node_judges_no_candidate_property() -> None:
    request_gap = {**LOAD_REQUEST_GAP}
    plan = EvidenceGapPlan(
        "Node", (DimensionRead("d", 0.4, ("a",), False),), {"pass_gate": ("a",)}, {}, frozenset({"a"}), (request_gap,)
    )
    listed = row_evidence_gaps(plan, None, missing_dimensions=["d"])
    assert listed == [LOAD_REQUEST_GAP]  # an unread property is not a missing one
    assert listed[0] is not request_gap
    assert listed[0]["source_ids"] is not request_gap["source_ids"]  # rows never share a list


def test_a_dimension_that_is_not_missing_lists_nothing() -> None:
    plan = EvidenceGapPlan("Node", (DimensionRead("d", 0.4, ("a",), False),), {}, {}, frozenset({"a"}))
    assert row_evidence_gaps(plan, {}, missing_dimensions=[]) == []
    assert [g["field"] for g in row_evidence_gaps(plan, {}, missing_dimensions=["d"])] == ["a"]


def test_a_fail_gate_lists_its_null_property_only_when_it_failed() -> None:
    plan = _plan()
    assert row_evidence_gaps(plan, {"a": 1}, missing_dimensions=[]) == []
    (gap,) = row_evidence_gaps(plan, {"a": 1}, missing_dimensions=[], failed_gates=["fail_gate"])
    assert (gap["field"], gap["source"], gap["source_ids"], gap["gate_critical"]) == ("b", "gate", ["fail_gate"], True)


def test_dimensions_reading_one_field_merge_and_their_weights_add() -> None:
    plan = EvidenceGapPlan(
        "Node",
        (DimensionRead("d1", 0.2, ("a",), False), DimensionRead("d2", 0.3, ("a", "c"), False)),
        {},
        {},
        frozenset({"a", "c"}),
    )
    first, second = row_evidence_gaps(plan, {}, missing_dimensions=["d1", "d2"])
    assert (first["field"], first["source_ids"], first["priority_score"]) == ("a", ["d1", "d2"], 35.0)
    assert (second["field"], second["source_ids"], second["priority_score"]) == ("c", ["d2"], 25.0)


def test_a_dimension_without_a_stored_candidate_property_is_one_unresearchable_entry() -> None:
    plan = EvidenceGapPlan(
        "Node", (DimensionRead("alias", 0.2, (), True), DimensionRead("custom", 0.1, (), True)), {}, {}, frozenset()
    )
    assert row_evidence_gaps(plan, {}, missing_dimensions=["alias", "custom"]) == [
        {
            "field": None,
            "owner": "candidate",
            "node_label": "Node",
            "source": "dimension",
            "source_ids": ["alias", "custom"],
            "gate_critical": False,
            "priority_score": pytest.approx(25.0),
            "researchable": False,
        }
    ]
    assert row_evidence_gaps(plan, {}, missing_dimensions=["alias"])[0]["source_ids"] == ["alias"]
    # A row the gates excluded was never scored: nothing shows that this evidence is missing.
    assert row_evidence_gaps(plan, {}, missing_dimensions=None) == []


def test_a_graph_computed_or_undeclared_property_is_not_researchable() -> None:
    computed = DimensionRead("community", 0.2, ("a",), True)
    assert row_evidence_gaps(_plan(computed), {"b": 1}, missing_dimensions=["community"])[0]["researchable"] is True
    # ...because pass_gate also reads `a` as a plain value. Without a gate reader it is not:
    alone = EvidenceGapPlan("Node", (computed,), {}, {}, frozenset({"a"}))
    assert row_evidence_gaps(alone, {}, missing_dimensions=["community"])[0]["researchable"] is False
    undeclared = EvidenceGapPlan("Node", (DimensionRead("d", 0.2, ("a",), False),), {}, {}, frozenset())
    assert row_evidence_gaps(undeclared, {}, missing_dimensions=["d"])[0]["researchable"] is False


def test_researchable_properties_are_declared_and_not_computed() -> None:
    spec = _spec(ORBITAL)
    plain = researchable_properties(spec, "OrbitalDepot")
    assert {"docking_ports", "reliability", "accepts_hazmat"} <= plain
    assert researchable_properties(spec, "NoSuchLabel") == frozenset()
    assert researchable_properties(spec, None) == frozenset()
    node = next(n for n in spec.ontology.nodes if n.label == "OrbitalDepot")
    managed = [
        p.model_copy(update={"managedby": ManagedByType.GDS}) if p.name == "reliability" else p for p in node.properties
    ]
    nodes = [n.model_copy(update={"properties": managed}) if n is node else n for n in spec.ontology.nodes]
    job = spec.gdsjobs[0].model_copy(update={"writeproperty": "docking_ports"})
    changed = spec.model_copy(
        update={"ontology": spec.ontology.model_copy(update={"nodes": nodes}), "gdsjobs": [job, *spec.gdsjobs[1:]]}
    )
    assert researchable_properties(changed, "OrbitalDepot") == plain - {"reliability", "docking_ports"}


def test_the_plan_reads_the_compilers_and_the_request() -> None:
    spec = _spec(SYNTHNEUTRAL)
    direction = "request_to_station"
    compiler = GateCompiler(spec)
    compiler.compile_all_gates(direction)
    assembler = ScoringAssembler(spec)

    def plan(query: dict[str, Any]) -> EvidenceGapPlan:
        return build_evidence_gap_plan(
            spec,
            assembler,
            compiler,
            candidate_label="Station",
            match_direction=direction,
            active_dimensions=["load_headroom", "region_fit"],
            resolved_query=query,
        )

    built = plan({"kind_code": "K1", "load": 5.0})
    assert built.dimensions == (
        DimensionRead("load_headroom", 0.5, ("max_load",), False),
        DimensionRead("region_fit", 0.0, ("region",), True),
    )
    assert built.null_pass_props == {"load_threshold": ("max_load",)}
    assert built.null_fail_props == {}
    assert built.query_gaps == ()  # every null-checked request field has a value
    # `load` is declared on the query entity Request; `kind_code` is null-checked by the FAIL gate.
    assert [(g["field"], g["source_ids"]) for g in plan({}).query_gaps] == [
        ("load", ["load_threshold"]),
        ("kind_code", ["kind_capability_gate"]),
    ]
    # A direction without a query entity names no node to carry a request field.
    unnamed = spec.model_copy(update={"matchentities": spec.matchentities.model_copy(update={"queryentity": []})})
    assert (
        build_evidence_gap_plan(
            unnamed,
            assembler,
            compiler,
            candidate_label="Station",
            match_direction=direction,
            active_dimensions=[],
            resolved_query={},
        ).query_gaps
        == ()
    )


# ── What the gate compiler records ────────────────────────────────────────────


@pytest.mark.parametrize("operands_from_predicate", [True, False], ids=["operands", "legacy"])
def test_the_compiler_records_fail_properties_and_null_checked_parameters(
    monkeypatch: pytest.MonkeyPatch, operands_from_predicate: bool
) -> None:
    monkeypatch.setattr(settings, "gate_null_operands_from_predicate", operands_from_predicate)
    orbital = GateCompiler(_spec(ORBITAL))
    orbital.compile_all_gates("window_to_depot")
    assert orbital.last_null_fail_candidate_props == {
        "hazmat_capable": ("accepts_hazmat",),
        "enough_ports": ("docking_ports",),
    }
    assert orbital.last_null_checked_params == {"enough_ports": ("min_ports",)}
    assert orbital.last_null_pass_candidate_props == {}
    neutral = GateCompiler(_spec(SYNTHNEUTRAL))
    neutral.compile_all_gates("request_to_station")
    # The traversal gate's candidateprop is the target node's property: never a candidate field.
    assert neutral.last_null_fail_candidate_props == {}
    assert neutral.last_null_checked_params == {
        "load_threshold": ("load",),
        "kind_capability_gate": ("kind_code",),
    }
    neutral.compile_all_gates("not_a_direction")
    assert (neutral.last_null_fail_candidate_props, neutral.last_null_checked_params) == ({}, {})


@pytest.mark.parametrize("logic", ["AND", "OR"])
def test_a_fail_subgate_is_not_recorded_as_failing_its_composite(monkeypatch: pytest.MonkeyPatch, logic: str) -> None:
    monkeypatch.setattr(settings, "gate_null_operands_from_predicate", True)
    spec = _spec(ORBITAL)
    composite = GateSpec(name="ports_or_hazmat", type="composite", logic=logic, subgates=["enough_ports"])
    compiler = GateCompiler(spec.model_copy(update={"gates": [*spec.gates, composite]}))
    compiler.compile_all_gates("window_to_depot")
    # Whether the composite fails does not follow from one FAIL subgate: only the plain gate is listed.
    assert compiler.last_null_fail_candidate_props == {"hazmat_capable": ("accepts_hazmat",)}
    assert compiler.last_null_checked_params == {"ports_or_hazmat": ("min_ports",)}


# ── The response contract ─────────────────────────────────────────────────────


def _example_row(**extra: Any) -> dict[str, Any]:
    payload = json.loads((_PAYLOADS / "examples" / "match-response.json").read_text(encoding="utf-8"))
    return {**payload["candidates"][0], **extra}


def _example_with(row: dict[str, Any]) -> dict[str, Any]:
    payload = json.loads((_PAYLOADS / "examples" / "match-response.json").read_text(encoding="utf-8"))
    return {**payload, "candidates": [row]}


def test_the_key_is_optional_in_the_model_and_the_draft_schema() -> None:
    assert MatchCandidate.model_validate(_example_row()).evidence_gaps is None
    assert "evidence_gaps" not in MatchCandidate.model_validate(_example_row()).model_dump()
    no_field = {**REGION_GAP, "field": None}
    row = _example_row(evidence_gaps=[LOAD_REQUEST_GAP, REGION_GAP, no_field])
    assert MatchCandidate.model_validate(row).model_dump()["evidence_gaps"] == row["evidence_gaps"]
    validator = draft_response_validator()
    assert list(validator.iter_errors(_example_with(row))) == []
    assert list(validator.iter_errors(_example_with(_example_row(evidence_gaps=[])))) == []


@pytest.mark.parametrize(
    "defect",
    [
        {"owner": "traversal"},
        {"source": "rule"},
        {"source_ids": []},
        {"gate_critical": None},
        {"extra": 1},
    ],
    ids=["owner", "source", "no-reader", "gate-critical", "unknown-key"],
)
def test_a_malformed_entry_is_refused_by_the_model_and_the_draft_schema(defect: dict[str, Any]) -> None:
    entry = {**LOAD_REQUEST_GAP, **defect}
    with pytest.raises(ValueError):
        EvidenceGap.model_validate(entry)
    assert not draft_response_validator().is_valid(_example_with(_example_row(evidence_gaps=[entry])))


def test_an_entry_without_a_field_is_never_researchable() -> None:
    with pytest.raises(ValueError, match="not researchable"):
        EvidenceGap.model_validate({**LOAD_REQUEST_GAP, "field": None})
    assert EvidenceGap.model_validate({**REGION_GAP, "field": None}).field is None
