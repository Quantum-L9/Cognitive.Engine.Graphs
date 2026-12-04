"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, gds, louvain, scoring, communitymatch, p-12]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY) L8-3, EIE P-12: communitymatch for a facility
with transaction history vs an edgeless facility, before and after Louvain, with
and without a query community, on a real Neo4j 5.18 enterprise with GDS 2.6.

Graph (one tenant ``a``): t1..t4 transact with each other (community A), u1..u4
likewise (community B), e1 has no relationship at all. The score is the
compiled ``communitymatch`` expression of ``engine/scoring/assembler.py``
evaluated in Cypher on the stored node, with the shipped defaults (binary
match, undeclared ``bias`` → 1.5 before the dimension clamp). ``Q`` is the query's
``community_id``: absent, community A, or community B.

The table this test asserts is the one recorded in
``docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L8/EVIDENCE.md``;
``pytest -s`` prints it. Reproduce: see that file.

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from engine.config.schema import ScoringDimensionSpec
from engine.config.settings import settings
from engine.gds.scheduler import GDSScheduler
from engine.scoring.assembler import ScoringAssembler

from ._graph import COMMUNITY, communities, facility_spec, link, louvain_job, rows, seed_facilities

pytestmark = pytest.mark.integration

QUERY_PROP = "community_id"
DIMENSION = ScoringDimensionSpec(
    name="community",
    source="candidateproperty",
    computation="communitymatch",
    candidateprop=COMMUNITY,
    queryprop=QUERY_PROP,
    weightkey="w_community",
    defaultweight=0.2,
)
CANDIDATES = {"transacting": "t1", "edgeless": "e1"}
QUERIES = ("none", "A", "B")


async def _seed(driver: Any) -> None:
    clusters = {"t": [f"t{i}" for i in range(1, 5)], "u": [f"u{i}" for i in range(1, 5)]}
    await seed_facilities(driver, [(f, "a") for members in clusters.values() for f in members] + [("e1", "a")])
    await link(driver, [(x, y, "a") for members in clusters.values() for x in members for y in members if x < y])


async def _score(driver: Any, fid: str, query_community: Any) -> float:
    spec = facility_spec([], scoring=[DIMENSION.model_dump()])
    expression = ScoringAssembler(spec)._compile_communitymatch(DIMENSION)
    found = await rows(
        driver,
        f"MATCH (candidate:Facility {{fid: $fid}}) RETURN {expression} AS score",
        {"fid": fid, QUERY_PROP: query_community},
    )
    return float(found[0]["score"])


async def _table(driver: Any) -> dict[tuple[str, str], float]:
    found = await communities(driver)
    query = {"none": None, "A": found["t1"][1], "B": found["u1"][1]}
    return {(kind, q): await _score(driver, fid, query[q]) for kind, fid in CANDIDATES.items() for q in QUERIES}


def _render(state: str, table: dict[tuple[str, str], float]) -> str:
    lines = [
        f"| {state} | {kind} | " + " | ".join(f"{table[kind, q]:g}" for q in QUERIES) + " |" for kind in CANDIDATES
    ]
    return "\n".join(lines)


async def _run_louvain(driver: Any) -> None:
    job = louvain_job()
    result = await GDSScheduler(facility_spec([job]), driver).execute_job(job)
    assert result["status"] == "success", result


# Legacy expression (no flag of this lane on). Columns: Q absent, Q = A, Q = B.
BEFORE = {("transacting", q): 0.5 for q in QUERIES} | {("edgeless", q): 0.5 for q in QUERIES}
AFTER_LEGACY = {
    ("transacting", "none"): 0.5,
    ("transacting", "A"): 1.5,  # its own community: bias (clamped to 1.0 in the dimension)
    ("transacting", "B"): 0.2,  # another real community
    ("edgeless", "none"): 0.5,
    ("edgeless", "A"): 0.2,  # P-12: the singleton community scores as a mismatch, not unknown
    ("edgeless", "B"): 0.2,
}
# communitymatch_singleton_as_unknown_enabled on: the singleton takes the unknown branch;
# a transacting facility's real match and mismatch are unchanged.
AFTER_SINGLETON_UNKNOWN = AFTER_LEGACY | {("edgeless", "A"): 0.5, ("edgeless", "B"): 0.5}


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
@pytest.mark.parametrize("tenant_scoped", [False, True], ids=["native-projection", "tenant-scoped-projection"])
async def test_p12_communitymatch_edgeless_vs_transacting(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tenant_scoped: bool
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", tenant_scoped)
    await _seed(graph_driver)

    before = await _table(graph_driver)
    await _run_louvain(graph_driver)
    after = await _table(graph_driver)
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", True)
    after_singleton = await _table(graph_driver)
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", False)
    found = await communities(graph_driver)

    with capsys.disabled():
        sys.stdout.write(
            f"\n[{'tenant-scoped' if tenant_scoped else 'native'} projection]\n"
            + "\n".join(
                (
                    _render("before Louvain", before),
                    _render("after Louvain", after),
                    _render("after Louvain, singleton flag on", after_singleton),
                )
            )
            + "\n"
        )
    assert len({found[f"t{i}"][1] for i in range(1, 5)}) == 1
    assert len({found["t1"][1], found["u1"][1], found["e1"][1]}) == 3  # e1 is its own singleton community
    assert before == BEFORE
    assert after == AFTER_LEGACY
    assert after_singleton == AFTER_SINGLETON_UNKNOWN
