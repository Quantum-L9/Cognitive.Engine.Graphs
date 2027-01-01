"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, parameter-groups]
owner: engine-team
status: active
--- /L9_META ---

PlasticOS pack 1.9.0 (ADR-115): the load's weight limits the distance to a facility.

The match itself runs on a real Neo4j in tests/integration/test_viability.py.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.config.tier_table import interpolate
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

SUPPLY = "supply_opportunity_to_buyer_facility"
DEMAND = "buyer_demand_to_supply_opportunity"
MILE = 1609.344
SCHEMA = "plasticos.viability/v2"
TIERS = [
    {"load_lbs": 12000, "max_miles": 200},
    {"load_lbs": 20000, "max_miles": 300},
    {"load_lbs": 40000, "full_score_miles": 300, "max_miles": 500},
]
APPLIED = [{**tier, "full_score_miles": tier.get("full_score_miles", tier["max_miles"])} for tier in TIERS]
# A match request with every key its producer sends today. The weight on the nested profile is the
# material's usual load, not this load.
PRODUCER_QUERY: dict[str, Any] = {
    "polymer_type": "HDPE",
    "form": "PELLET",
    "color": "NAT",
    "quantity_per_load_lbs": 12000.0,
    "contamination_pct": 2.5,
    "mfi": 0.8,
    "lat": 35.0,
    "lon": -80.0,
    "source_type": "PCR",
    "intake_id": 42,
    "supplier_partner_id": 99,
    "mode": "strict",
    "material_profile": {"polymer_type": "HDPE", "form": "REGRIND", "quantity_per_load_lbs": 38000.0},
    "location": {"basis": "site", "lat": 34.5, "lon": -81.25},
    "viability": {"schema": SCHEMA, "tiers": TIERS},
}
OPTIONAL_OUTPUT = (
    "match_consumer_contract_enabled",
    "match_evidence_gap_fields_enabled",
    "match_gate_exclusion_diagnostics_enabled",
    "match_null_pass_gate_marker_enabled",
    "match_edge_evidence_refs_enabled",
)


def _with_the_1_8_0_contamination_score(target: Path) -> Path:
    """The served pack with the one score pack 1.10.0 changed put back as 1.8.0 declared it."""
    data = yaml.safe_load((DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml").read_text(encoding="utf-8"))
    [score] = [d for d in data["scoring"]["dimensions"] if d["name"] == "contamination_tolerance_score"]
    assert score.pop("expression")
    score.update(computation="inverselinear", candidateprop="contamination_tolerance", minvalue=0.0, maxvalue=100.0)
    (target / "plasticos").mkdir()
    (target / "plasticos" / "spec.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return target


def _match(
    query: dict[str, Any], direction: str = SUPPLY, packs: Path = DESIGN_PACKS_ROOT
) -> tuple[list[Any], dict[str, Any]]:
    from engine.handlers import handle_match, init_dependencies
    from engine.state import get_state

    calls: list[Any] = []
    node = {"facility_id": "res.partner:1", "name": "A", "lat": None, "opportunity_id": "o:1"}

    class Driver:
        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
            calls.append([cypher, parameters, database])
            row = {"candidate": dict(node), "score": 0.5, "dimension_scores": {}, "absent_sources": []}
            return [row] if len(calls) == 1 else []

    get_state().reset()
    init_dependencies(Driver(), DomainPackLoader(str(packs)))
    try:
        payload = {"query": copy.deepcopy(query), "match_direction": direction, "top_n": 5}
        response = asyncio.run(handle_match("plasticos", payload))
    finally:
        get_state().reset()
    return calls, response


def _viability(query: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    calls, response = _match(query)
    return calls[0][1], response["parameter_groups"]["viability"]


@pytest.fixture
def groups_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)
    # Founder decision D1 (2026-12-31): feedback ships on, so a match first reads learned
    # DimensionWeights and calls[0] is no longer the match statement. These tests pin the
    # viability behaviour in isolation, so feedback stays off here.
    monkeypatch.setattr(settings, "feedback_enabled", False)


def test_the_pack_holds_the_agreed_table_and_bounds() -> None:
    [group] = DomainPackLoader(str(DESIGN_PACKS_ROOT)).load_domain("plasticos").parametergroups
    assert (group.name, group.schemaid, group.tiers, group.maxtiers) == ("viability", SCHEMA, TIERS, 8)
    assert {name: (bound.min, bound.max) for name, bound in group.bounds.items()} == {
        "load_lbs": (1000, 80000),
        "max_miles": (0, 1500),
        "full_score_miles": (0, 1500),
    }
    limits = {load: interpolate(group, APPLIED, load) for load in (500, 12000, 16000, 20000, 30000, 40000, 80000)}
    assert limits == {
        500: (200, 200),
        12000: (200, 200),
        16000: (250, 250),
        20000: (300, 300),
        30000: (400, 300),
        40000: (500, 300),
        80000: (500, 300),
    }


@pytest.mark.usefixtures("groups_on")
def test_a_request_as_its_producer_sends_it_is_understood() -> None:
    parameters, report = _viability(PRODUCER_QUERY)

    assert (parameters["lat"], parameters["lon"]) == (35.0, -80.0)
    assert parameters["pg_viability_limit"] == pytest.approx(200 * MILE)
    assert report == {
        "schema": SCHEMA,
        "outcome": "applied",
        "applied_tiers": APPLIED,
        "evaluated": {"load_lbs": 12000.0, "max_miles": 200, "full_score_miles": 200},
        "load_weight_absent": False,
        "adjustments": ["1 of 1 returned candidates has no coordinates and was kept without a distance check"],
        "reason": None,
    }


@pytest.mark.usefixtures("groups_on")
@pytest.mark.parametrize(
    ("left_out", "changes", "outcome", "reason", "limited"),
    [
        # The site's position arrives only inside `location`.
        (("lat", "lon"), {}, "applied", None, True),
        # Only a postal code is known: there is no position to measure from.
        (("lat", "lon"), {"location": {"basis": "lead", "postal_code": "28202"}}, "refused", "origin_absent", False),
        (("lat", "lon", "location"), {}, "refused", "origin_absent", False),
        # The usual load on the nested profile does not stand in for this load's weight.
        (("quantity_per_load_lbs",), {}, "refused", "load_weight_absent", False),
        (("viability",), {}, "defaulted", None, True),
    ],
)
def test_what_each_kind_of_request_gets(
    left_out: tuple[str, ...], changes: dict[str, Any], outcome: str, reason: str | None, limited: bool
) -> None:
    query = {key: value for key, value in {**PRODUCER_QUERY, **changes}.items() if key not in left_out}
    parameters, report = _viability(query)
    assert (report["outcome"], report["reason"]) == (outcome, reason)
    assert report["load_weight_absent"] is (reason == "load_weight_absent")
    assert (parameters["pg_viability_limit"] is not None) is limited


@pytest.mark.parametrize(
    ("direction", "optional_output", "digest"),
    [
        (SUPPLY, False, "c292fe4d94a86aba9073b4b703ca6c5308c4eada112f2529424780b5a0bed8ac"),
        (SUPPLY, True, "c8d0e9083695381d9302a457f41619e8797d0dbc5d942e4ef8917f08cddfbcab"),
        (DEMAND, False, "993160482a3a6eb153286ca07bf59c82370017d252547bd7c02c4540e5b982ed"),
        (DEMAND, True, "b47db9aea8504c13069afc6e5d5441451edc419ec5cb0b1a410af677489796d4"),
    ],
)
def test_off_the_match_is_byte_for_byte_that_of_pack_1_8_0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, direction: str, optional_output: bool, digest: str
) -> None:
    """Every statement, its parameters and the answer; the digests were taken on pack 1.8.0 before ADR-115.

    Pack 1.10.0 changed one score on purpose; with that score put back, everything else is still 1.8.0's bytes.
    """
    assert settings.match_parameter_groups_enabled is False
    # Founder decision D1 (2026-12-31): feedback ships on; with it on, an extra
    # DimensionWeight read precedes the match and the bytes are no longer pack 1.8.0's.
    # Pin it off so this stays a byte-for-byte equivalence check on the match itself.
    # (Verified 2026-12-31: with feedback off, all four digests below reproduce exactly;
    # pack 1.11.1's counterfactual/decision_arbitration sections change no match bytes.)
    monkeypatch.setattr(settings, "feedback_enabled", False)
    for name in OPTIONAL_OUTPUT:
        monkeypatch.setattr(settings, name, optional_output)
    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", False)
    calls, response = _match(PRODUCER_QUERY, direction, _with_the_1_8_0_contamination_score(tmp_path))
    stable = {key: value for key, value in response.items() if key not in {"query_id", "match_id", "execution_time_ms"}}
    recorded = json.dumps([calls, stable], sort_keys=True, default=str)
    assert hashlib.sha256(recorded.encode()).hexdigest() == digest
