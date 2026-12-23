"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, parameter-groups, distance]
owner: engine-team
status: active
--- /L9_META ---

ADR-115 on a real Neo4j, over the PlasticOS design pack (1.9.0): the load's weight limits the
distance to a candidate, and the reply says what was applied.

Rows go through ``handle_sync`` and requests through ``handle_match``.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from tests.fixtures.plasticos_lines import facility_row, line

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTION = "supply_opportunity_to_buyer_facility"
SCHEMA = "plasticos.viability/v2"
ORIGIN = (39.0, -98.0)
METERS_PER_MILE = 1609.344
# The spherical Earth radius Neo4j's haversine uses, in metres.
EARTH_RADIUS_M = 6378140.0
TIERS = [
    {"load_lbs": 12000, "max_miles": 200},
    {"load_lbs": 20000, "max_miles": 300},
    {"load_lbs": 40000, "full_score_miles": 300, "max_miles": 500},
]


@pytest.fixture(autouse=True)
def _groups_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)


async def _sync_at(*miles: float | None) -> None:
    """One site per distance due north of ORIGIN, named after it; None has no coordinates."""
    from engine.handlers import handle_sync

    rows = []
    for site, distance in enumerate(miles, start=1):
        where: dict[str, float] = {}
        if distance is not None:
            degrees = math.degrees(distance * METERS_PER_MILE / EARTH_RADIUS_M)
            where = {"lat": ORIGIN[0] + degrees, "lon": ORIGIN[1]}
        rows.append(facility_row(site, [line(f"{site}1")], name=str(distance), **where))
    await handle_sync("plasticos", {"entity_type": "facilities", "batch": rows})


async def _match(**query: Any) -> tuple[dict[str, float], dict[str, Any]]:
    from engine.handlers import handle_match

    facts = {"polymer_type": "HDPE", "form": "REGRIND", "lat": ORIGIN[0], "lon": ORIGIN[1], **query}
    result = await handle_match("plasticos", {"query": facts, "match_direction": DIRECTION, "top_n": 50})
    scores = {row["candidate"]["name"]: row["dimension_scores"]["geo_proximity"] for row in result["candidates"]}
    return scores, result["parameter_groups"]["viability"]


async def test_a_12000_lb_load_returns_nobody_beyond_200_miles(design_pack_deps: None) -> None:
    await _sync_at(10, 199, 201, 1000)

    names, report = await _match(quantity_per_load_lbs=12000, viability={"schema": SCHEMA, "tiers": TIERS})

    assert set(names) == {"10", "199"}
    assert report["outcome"] == "applied"
    assert report["evaluated"] == {"load_lbs": 12000, "max_miles": 200, "full_score_miles": 200}


@pytest.mark.parametrize(
    ("load", "inside", "outside"),
    [
        (5000, 199, 201),  # lighter than the lightest tier: the lightest tier
        (16000, 249, 251),  # half way between two tiers
        (20000, 299, 301),
        (30000, 399, 401),
        (40000, 499, 501),
        (60000, 499, 501),  # heavier than the heaviest tier: the heaviest tier
    ],
)
async def test_the_limit_follows_the_weight(design_pack_deps: None, load: int, inside: int, outside: int) -> None:
    await _sync_at(inside, outside)

    names, report = await _match(quantity_per_load_lbs=load)

    assert set(names) == {str(inside)}
    assert report["outcome"] == "defaulted"


async def test_without_a_weight_or_a_location_nobody_is_removed_and_the_reply_says_so(design_pack_deps: None) -> None:
    await _sync_at(10, 1000)

    names, report = await _match()
    assert set(names) == {"10", "1000"}
    assert (report["outcome"], report["reason"]) == ("refused", "load_weight_absent")
    assert report["load_weight_absent"] is True

    names, report = await _match(quantity_per_load_lbs=12000, lat=None, lon=None)
    assert set(names) == {"10", "1000"}
    assert (report["outcome"], report["reason"]) == ("refused", "origin_absent")
    assert report["load_weight_absent"] is False


async def test_a_site_without_coordinates_stays_in_and_is_counted(design_pack_deps: None) -> None:
    await _sync_at(10, 1000, None)

    names, report = await _match(quantity_per_load_lbs=12000)

    assert set(names) == {"10", "None"}
    assert names["None"] == 0.0
    assert report["outcome"] == "defaulted"
    assert report["adjustments"] == [
        "1 of 2 returned candidates has no coordinates and was kept without a distance check"
    ]


async def test_a_site_beyond_the_limit_is_named_when_exclusions_are_reported(
    design_pack_deps: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_match

    monkeypatch.setattr(settings, "match_gate_exclusion_diagnostics_enabled", True)
    await _sync_at(199, 201)

    facts = {"polymer_type": "HDPE", "lat": ORIGIN[0], "lon": ORIGIN[1], "quantity_per_load_lbs": 12000}
    result = await handle_match("plasticos", {"query": facts, "match_direction": DIRECTION, "top_n": 50})

    [kept, excluded] = result["candidates"]
    assert [row["candidate"]["facility_id"] for row in (kept, excluded)] == ["res.partner:1", "res.partner:2"]
    assert [gate["gate_id"] for gate in excluded["failed_gates"]] == ["load_distance_limit"]


async def test_the_distance_score_is_full_to_the_plateau_and_zero_at_the_limit(design_pack_deps: None) -> None:
    await _sync_at(10, 299, 400, 499)

    scores, report = await _match(quantity_per_load_lbs=40000)

    assert report["evaluated"] == {"load_lbs": 40000, "max_miles": 500, "full_score_miles": 300}
    assert scores["10"] == scores["299"] == 1.0
    assert scores["400"] == pytest.approx(0.5, abs=1e-6)
    assert scores["499"] == pytest.approx(0.005, abs=1e-6)


@pytest.mark.parametrize(
    ("start", "end", "miles"),
    [
        ((40.7128, -74.0060), (34.0522, -118.2437), 2446),  # New York, Los Angeles
        ((41.8781, -87.6298), (29.7604, -95.3698), 940),  # Chicago, Houston
        ((32.7767, -96.7970), (29.7604, -95.3698), 225),  # Dallas, Houston
    ],
)
async def test_the_database_measures_known_city_pairs_in_metres(
    graph_driver: Any, start: tuple[float, float], end: tuple[float, float], miles: float
) -> None:
    [row] = await graph_driver.execute_query(
        "RETURN point.distance(point({latitude: $a, longitude: $b}), point({latitude: $c, longitude: $d})) AS metres",
        parameters={"a": start[0], "b": start[1], "c": end[0], "d": end[1]},
        database="neo4j",
    )
    assert row["metres"] / METERS_PER_MILE == pytest.approx(miles, rel=0.005)
