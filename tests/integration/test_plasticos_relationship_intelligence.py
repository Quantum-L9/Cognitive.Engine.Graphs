"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, relationship, observed-association, gds, louvain, communitymatch, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D witness on a real Neo4j with GDS: closed-load relationships on the PlasticOS pack,
from sync to community to match score.

The pack is the shipped PlasticOS design pack plus the relationship mapping of EIE
gate G3 (``tests/fixtures/plasticos_relationship_mapping.py``). Every step goes
through the engine's own entry points: ``handle_sync`` for facilities and for the
relationship rows EIE sends, the pack's own ``louvain_community`` job, and
``handle_match``. Flags are the staging set of the lane: tenant-scoped projection,
expiry filter, qualified evidence only, singleton as unknown, and the association
key required.

Graph (tenant ``plasticos`` unless noted; ids are ``res.partner:<n>``):

* 101, 102  supplier sites (pickup). No PET line, so never candidates.
* 201, 202  buyers with trade history: 101 -> 201, 102 -> 201, 101 -> 202, 102 -> 202.
* 301       cold-start buyer, no relationship, near the request, strong credit.
* 302       cold-start buyer, no relationship, the same evidence as 201.
* 303       buyer whose only relationship is negative evidence (101 -> 303).
* 901, 902  another tenant's facilities in the same database, 901 -> 902 and 901 -> 201.

Recorded, not assumed (ACCEPTANCE R11-R13 of the EIE III/IV pack):

* R11  the relationship reaches its consumer: the trading facilities share one
  community and a buyer in it scores the pack's ``bias`` (0.92) on ``community_match``.
* R12  no community spans tenants.
* R13  a facility with no qualified relationship is a one-member community and
  scores 0.5 (unknown) with ``communitymatch_singleton_as_unknown_enabled``; with
  that flag off it scores 0.2. Negative evidence joins nobody.
* Cold start: with equal evidence the historical partner leads by the bounded
  community term only; a better-placed new buyer outranks the historical partner.

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.gds.scheduler import GDSScheduler
from engine.handlers import handle_match, handle_sync, init_dependencies
from engine.state import get_state
from tests.fixtures.plasticos_relationship_mapping import (
    PLASTICOS,
    RELATIONSHIP_ENTITY_TYPE,
    facility_ref,
    observed_row,
    write_mapped_pack,
)

pytestmark = pytest.mark.integration

BUYER_DIRECTION = "supply_opportunity_to_buyer_facility"
OTHER_TENANT = "another-tenant"
STAGING_FLAGS = (
    "relationship_sync_enabled",
    "observed_association_required",
    "gds_tenant_scoped_projection_enabled",
    "gds_projection_evidence_filter_enabled",
    "gds_projection_qualified_evidence_enabled",
    "communitymatch_singleton_as_unknown_enabled",
)
NEAR = {"lat": 40.0, "lon": -75.0}
FAR = {"lat": 34.0, "lon": -118.0}
SUPPLIERS = (101, 102)
HISTORICAL = (201, 202)
COLD_START_STRONG = 301
COLD_START_EQUAL = 302
NEGATIVE_ONLY = 303
BIAS = 0.92
UNKNOWN = 0.5
MISMATCH = 0.2
COMMUNITY_WEIGHT = 0.1


def _supplier(record: int) -> dict[str, Any]:
    return {"facility_id": facility_ref(record), "name": f"Supplier site {record}"}


def _buyer(record: int, *, credit: float, place: dict[str, float]) -> dict[str, Any]:
    return {
        "facility_id": facility_ref(record),
        "name": f"Buyer {record}",
        "contamination_tolerance": 0.10,
        "credit_score": credit,
        "direction": "in",
        "form": "PELLET",
        "processed_polymers": [{"code": "PET", "line_id": f"line-{record}"}],
        **place,
    }


FACILITIES = [
    *(_supplier(record) for record in SUPPLIERS),
    *(_buyer(record, credit=40.0, place=FAR) for record in HISTORICAL),
    _buyer(COLD_START_STRONG, credit=95.0, place=NEAR),
    _buyer(COLD_START_EQUAL, credit=40.0, place=FAR),
    _buyer(NEGATIVE_ONLY, credit=40.0, place=FAR),
]
RELATIONSHIPS = [
    *(observed_row(supplier, buyer) for supplier in SUPPLIERS for buyer in HISTORICAL),
    observed_row(SUPPLIERS[0], NEGATIVE_ONLY, polarity="negative"),
]
FOREIGN_GRAPH = """
MATCH (shared:Facility {facility_id: $shared})
CREATE (x:Facility {facility_id: $x1, _tenant: $tenant}), (y:Facility {facility_id: $x2, _tenant: $tenant})
CREATE (x)-[:TRANSACTED_WITH {_tenant: $tenant, polarity: 'positive', assertion_status: 'observed'}]->(y)
CREATE (x)-[:TRANSACTED_WITH {_tenant: $tenant, polarity: 'positive', assertion_status: 'observed'}]->(shared)
"""


async def _wipe(driver: Any) -> None:
    await driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=PLASTICOS)


@pytest_asyncio.fixture
async def world(
    graph_driver: Any, plasticos_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[Any, None]:
    for flag in STAGING_FLAGS:
        monkeypatch.setattr(settings, flag, True)
    loader = DomainPackLoader(config_path=str(write_mapped_pack(tmp_path)))
    await _wipe(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, loader)
    yield loader.load_domain(PLASTICOS)
    await _wipe(graph_driver)
    get_state().reset()


async def _communities(driver: Any) -> dict[str, tuple[str, Any]]:
    rows = await driver.execute_query(
        "MATCH (f:Facility) RETURN f.facility_id AS id, f._tenant AS tenant, f.community_id AS community",
        database=PLASTICOS,
    )
    return {row["id"]: (row["tenant"], row["community"]) for row in rows}


async def _match(query_community: Any) -> dict[int, dict[str, Any]]:
    result = await handle_match(
        PLASTICOS,
        {
            "query": {"polymer_type": "PET", "contamination_pct": 0.04, "community_id": query_community, **NEAR},
            "match_direction": BUYER_DIRECTION,
            "top_n": 10,
        },
    )
    by_record: dict[int, dict[str, Any]] = {}
    for rank, row in enumerate(result["candidates"], start=1):
        record = int(row["candidate"]["facility_id"].split(":")[1])
        by_record[record] = {
            "rank": rank,
            "score": float(row["score"]),
            "community_match": float(row["dimension_scores"]["community_match"]),
        }
    return by_record


def _render(title: str, table: dict[int, dict[str, Any]]) -> str:
    lines = [f"[{title}]", "| facility | rank | score | community_match |", "|---|---|---|---|"]
    lines += [
        f"| res.partner:{record} | {row['rank']} | {row['score']:.4f} | {row['community_match']:g} |"
        for record, row in sorted(table.items(), key=lambda item: item[1]["rank"])
    ]
    return "\n".join(lines)


@pytest.mark.asyncio
async def test_closed_load_relationships_reach_communities_and_scores_without_penalising_cold_start(
    world: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = world
    synced = await handle_sync(PLASTICOS, {"entity_type": "facilities", "batch": FACILITIES})
    assert synced["status"] == "success", synced
    linked = await handle_sync(PLASTICOS, {"entity_type": RELATIONSHIP_ENTITY_TYPE, "batch": RELATIONSHIPS})
    assert linked["status"] == "success", linked
    replayed = await handle_sync(PLASTICOS, {"entity_type": RELATIONSHIP_ENTITY_TYPE, "batch": RELATIONSHIPS})
    assert replayed["status"] == "success", replayed
    [edges] = await graph_driver.execute_query(
        "MATCH (:Facility)-[r:TRANSACTED_WITH]->(:Facility) RETURN count(r) AS n", database=PLASTICOS
    )
    assert edges["n"] == len(RELATIONSHIPS)  # one edge per ordered pair; the replay wrote nothing
    await graph_driver.execute_write(
        cypher=FOREIGN_GRAPH,
        parameters={
            "shared": facility_ref(HISTORICAL[0]),
            "x1": facility_ref(901),
            "x2": facility_ref(902),
            "tenant": OTHER_TENANT,
        },
        database=PLASTICOS,
    )

    before = await _match(1)
    job = next(job for job in spec.gdsjobs if job.name == "louvain_community")
    result = await GDSScheduler(spec, graph_driver).execute_job(job)
    assert result["status"] == "success", result
    assert result["qualified_evidence"] is True
    assert result["tenants"] == 2

    found = await _communities(graph_driver)
    community = {int(ref.split(":")[1]): value for ref, (_tenant, value) in found.items()}
    trading = {community[record] for record in (*SUPPLIERS, *HISTORICAL)}
    assert len(trading) == 1  # R11: the relationship shaped one trading community
    (trading_community,) = trading
    for loner in (COLD_START_STRONG, COLD_START_EQUAL, NEGATIVE_ONLY):
        assert community[loner] is not None
        assert community[loner] != trading_community  # no relationship, or negative evidence only
    assert len({community[r] for r in (COLD_START_STRONG, COLD_START_EQUAL, NEGATIVE_ONLY)}) == 3
    own = {value for _ref, (tenant, value) in found.items() if tenant == PLASTICOS}
    foreign = {value for _ref, (tenant, value) in found.items() if tenant == OTHER_TENANT}
    assert foreign
    assert own.isdisjoint(foreign)  # R12: no community spans tenants

    after = await _match(trading_community)
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", False)
    legacy = await _match(trading_community)
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", True)
    with capsys.disabled():
        sys.stdout.write(
            "\n"
            + "\n".join(
                (
                    _render("before Louvain", before),
                    _render("after Louvain, staging flags", after),
                    _render("after Louvain, singleton flag off (R13 delta)", legacy),
                )
            )
            + "\n"
        )

    candidates = {*HISTORICAL, COLD_START_STRONG, COLD_START_EQUAL, NEGATIVE_ONLY}
    assert set(before) == set(after) == set(legacy) == candidates  # suppliers have no PET line
    assert {row["community_match"] for row in before.values()} == {UNKNOWN}
    for record in HISTORICAL:
        assert after[record]["community_match"] == pytest.approx(BIAS)  # R11
    for record in (COLD_START_STRONG, COLD_START_EQUAL, NEGATIVE_ONLY):
        assert after[record]["community_match"] == pytest.approx(UNKNOWN)  # R13: unknown, not a mismatch
        assert legacy[record]["community_match"] == pytest.approx(MISMATCH)  # R13: the delta the flag removes

    # Equal evidence: the historical partner leads, by the community term and nothing else.
    lead = after[HISTORICAL[0]]["score"] - after[COLD_START_EQUAL]["score"]
    assert lead == pytest.approx(COMMUNITY_WEIGHT * (BIAS - UNKNOWN), abs=1e-6)
    assert after[COLD_START_EQUAL]["score"] == pytest.approx(after[NEGATIVE_ONLY]["score"])
    # A better-placed new buyer outranks every historical partner.
    assert after[COLD_START_STRONG]["rank"] == 1
    assert all(after[COLD_START_STRONG]["score"] > after[record]["score"] for record in HISTORICAL)
