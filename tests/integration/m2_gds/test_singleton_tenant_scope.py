"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, scoring, communitymatch, tenant-isolation]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY), CTO REMEDIATE 665 item 1, on a real Neo4j 5.18
enterprise: ``communitymatch_singleton_as_unknown_enabled`` counts a candidate's
community peers only within its own ``_tenant``.

Two tenants share community id 7 (ids a native run wrote, or any other source of a
shared id): a1 is tenant ``a``'s only member of 7, while b1 and b2 are tenant ``b``'s.
Scored against another community (9), a1 is a singleton in its tenant and takes the
unknown branch, 0.5. Counting across tenants (b43eacd6) sees three members and scores
it 0.2. Tenant ``b``'s real community is unaffected.

Fails under CEG_REQUIRE_INTEGRATION=1 when Neo4j is unavailable.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.schema import ScoringDimensionSpec
from engine.config.settings import settings
from engine.scoring.assembler import ScoringAssembler

from ._graph import COMMUNITY, facility_spec, rows, write

pytestmark = pytest.mark.integration

DIMENSION = ScoringDimensionSpec(
    name="community",
    source="candidateproperty",
    computation="communitymatch",
    candidateprop=COMMUNITY,
    queryprop="community_id",
    weightkey="w_community",
    defaultweight=0.2,
)


async def _score(driver: Any, fid: str, query_community: int) -> float:
    expression = ScoringAssembler(facility_spec([], scoring=[DIMENSION.model_dump()]))._compile_communitymatch(
        DIMENSION
    )
    found = await rows(
        driver,
        f"MATCH (candidate:Facility {{fid: $fid}}) RETURN {expression} AS score",
        {"fid": fid, "community_id": query_community},
    )
    return float(found[0]["score"])


@pytest.mark.asyncio
@pytest.mark.usefixtures("domain_database", "clean_db")
async def test_singleton_is_counted_within_its_own_tenant(graph_driver: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await write(
        graph_driver,
        "UNWIND $rows AS row CREATE (:Facility {fid: row[0], _tenant: row[1], cluster: row[2]})",
        {"rows": [["a1", "a", 7], ["b1", "b", 7], ["b2", "b", 7]]},
    )

    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", False)
    legacy = await _score(graph_driver, "a1", 9)
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", True)
    singleton = await _score(graph_driver, "a1", 9)
    populated = await _score(graph_driver, "b1", 9)

    assert legacy == 0.2
    assert singleton == 0.5, "tenant b's members made tenant a's singleton look populated"
    assert populated == 0.2  # b1 has a peer in its own tenant: a real mismatch
