"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, gds, louvain, node-similarity, withdrawal, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

CEG-COMMUNITY-NATIVE on Neo4j with GDS. The withdrawal settings are per process, so PlasticOS gets them with
``l9-ops``. Over the PlasticOS design pack and a graph whose groups are not clearly separated, the community job and
the answers that use it are the same with them off and on, until a trade of PlasticOS itself is withdrawn.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from engine.config.settings import settings
from engine.gds.node_similarity import LIVE_PROJECT_CYPHER, PROJECT_CYPHER
from engine.gds.scheduler import GDSScheduler
from tests.conftest import _create_database
from tests.fixtures.plasticos_lines import facility_row, line

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

FLAGS = ("relationship_withdrawal_enabled", "withdrawn_edges_excluded_enabled")
PLASTICOS, L9_OPS = "plasticos", "l9-ops"
SITES, TRADES = 60, 90
COMMUNITIES = "louvain_community"
DIRECTION = "supply_opportunity_to_buyer_facility"
NATIVE, FILTERED = "CALL gds.graph.project(", "WITH gds.graph.project("


def _row(one: str, other: str, ref: str, **more: Any) -> dict[str, Any]:
    row = {"from_id": one, "to_id": other, "evidence_ref": ref, "source_ref": "synthetic", "confidence": 0.9}
    return row | {"assertion_status": "observed", "polarity": "positive"} | more


def _withdrawal(edge_type: str, row: dict[str, Any], version: int) -> dict[str, Any]:
    kept = {key: row[key] for key in ("from_id", "to_id", "evidence_ref")}
    return {"relationship_type": edge_type, **kept, "evidence_version": version, "op": "withdraw"} | {
        "reason": "source_invalidated"
    }


def _trades(seed: int) -> list[dict[str, Any]]:
    """Random pairs: many groupings of nearly the same modularity, so the form of the projection decides."""
    chance = random.Random(seed)
    pairs: set[tuple[int, int]] = set()
    while len(pairs) < TRADES:
        one, other = sorted(chance.sample(range(1, SITES + 1), 2))
        pairs.add((one, other))
    return [_row(f"res.partner:{a}", f"res.partner:{b}", f"odoo:load:{a}-{b}") for a, b in sorted(pairs)]


async def _sync(tenant: str, entity_type: str, batch: list[dict[str, Any]]) -> dict[str, Any]:
    from engine.handlers import handle_sync

    return await handle_sync(tenant, {"entity_type": entity_type, "batch": batch})


async def _seed(seed: int) -> list[dict[str, Any]]:
    sites = [
        facility_row(n, [line(str(n), code="PP" if n % 4 == 0 else "HDPE")], capacity_tons_month=float(n % 7))
        for n in range(1, SITES + 1)
    ]
    trades = _trades(seed)
    await _sync(PLASTICOS, "polymerfamilies", [{"code": "HDPE"}, {"code": "PP"}])
    await _sync(PLASTICOS, "facilities", sites)
    await _sync(PLASTICOS, "transacted-with", trades)
    return trades


class _Noting:
    """The graph driver, keeping each statement; ``after`` may act once a statement holding a text has run."""

    def __init__(self, driver: Any) -> None:
        self.driver, self.statements = driver, []  # type: ignore[var-annotated]
        self.after: tuple[str, Any] | None = None

    async def execute_query(self, cypher: str, *args: Any, **kwargs: Any) -> Any:
        self.statements.append(cypher)
        found = await self.driver.execute_query(cypher, *args, **kwargs)
        if self.after is not None and self.after[0] in cypher:
            act, self.after = self.after[1], None
            await act()
        return found

    def forms(self) -> list[str]:
        return [form for s in self.statements for form in (NATIVE, FILTERED) if form in s]


async def _job(driver: Any, loader: Any, name: str = COMMUNITIES) -> list[str]:
    """Run one job of the pack; the forms of projection it used, in order."""
    spec = loader.load_domain(PLASTICOS)
    noting = driver if isinstance(driver, _Noting) else _Noting(driver)
    (job,) = [j for j in spec.gdsjobs if j.name == name]
    result = await GDSScheduler(spec, noting).execute_job(job)
    assert result["status"] == "success", result
    left = await driver.execute_query("CALL gds.graph.list() YIELD graphName AS g RETURN g", {}, database=PLASTICOS)
    assert not left
    return noting.forms()


async def _read(driver: Any, cypher: str) -> list[dict[str, Any]]:
    return await driver.execute_query(cypher, parameters={}, database=PLASTICOS)


async def _communities(driver: Any) -> dict[str, int]:
    found = await _read(driver, "MATCH (f:Facility) RETURN f.facility_id AS f, f.community_id AS c")
    assert len(found) == SITES
    return {row["f"]: row["c"] for row in found}


async def _answers(communities: dict[str, int]) -> list[list[tuple[str, float, Any]]]:
    """For a request from each of five sites: who is ranked, in order, with score and dimensions."""
    from engine.handlers import handle_match

    out = []
    for site in range(1, SITES, 12):
        query = {"polymer_type": "HDPE", "community_id": communities[f"res.partner:{site}"]}
        answer = await handle_match(PLASTICOS, {"query": query, "match_direction": DIRECTION, "top_n": 50})
        out.append([(r["candidate"]["facility_id"], r["score"], r["dimension_scores"]) for r in answer["candidates"]])
        assert len({row[2]["community_match"] for row in out[-1]}) > 1  # the community tells candidates apart
    return out


def _set(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, on)


@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_the_settings_change_no_group_score_or_order(
    design_pack_deps: None, design_pack_loader: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    await _seed(seed)
    runs = []
    for on in (False, True, False):  # the third run shows that the job itself repeats
        _set(monkeypatch, on)
        forms = await _job(graph_driver, design_pack_loader)
        groups = await _communities(graph_driver)
        runs.append((forms, groups, await _answers(groups)))
    off, on_run, again = runs
    assert off == again
    assert on_run[1] == off[1]  # the same id on every site
    assert on_run[2] == off[2]  # the same rows, scores and order
    assert on_run[0] == off[0] == [NATIVE]


async def test_only_a_withdrawn_trade_of_plasticos_moves_its_job(
    design_pack_deps: None, design_pack_loader: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(monkeypatch, True)
    trades = await _seed(1)
    await _job(graph_driver, design_pack_loader)
    before = await _communities(graph_driver)

    await _create_database(graph_driver, L9_OPS)
    ids = [f"repo:synthetic-org/{name}" for name in ("alpha", "beta")]
    observed = {"packet_id": "packet:1", "publication_run_id": "1", "observed_at": "2026-12-26T00:00:00Z"}
    try:
        await _sync(L9_OPS, "repositories", [{"repository_id": i, "source_class": "compiled", **observed} for i in ids])
        use = _row(*ids, "topology:packet:1/edge:1", evidence_version=1)
        await _sync(L9_OPS, "depends-on", [use])
        await _sync(L9_OPS, "depends-on", [_withdrawal("DEPENDS_ON", use, 2)])
        withdrawn = "MATCH ()-[r]->() WHERE r._withdrawn RETURN count(r) AS n"
        assert (await graph_driver.execute_query(withdrawn, {}, database=L9_OPS))[0]["n"] == 1
        assert await _job(graph_driver, design_pack_loader) == [NATIVE]
        assert await _communities(graph_driver) == before
    finally:
        await graph_driver.execute_query("MATCH (n) DETACH DELETE n", {}, database=L9_OPS)

    # A withdrawn relation of PlasticOS that the job does not project leaves it alone as well.
    await _read(graph_driver, "MATCH ()-[r:PROCESSES]->() WITH r LIMIT 1 SET r._withdrawn = true")
    assert await _job(graph_driver, design_pack_loader) == [NATIVE]

    # Every trade of one site withdrawn: it stands alone, so none of them was counted.
    site = trades[0]["from_id"]
    own = [t for t in trades if site in (t["from_id"], t["to_id"])]
    await _sync(PLASTICOS, "transacted-with", [_withdrawal("TRANSACTED_WITH", own[0], 2)])
    assert await _job(graph_driver, design_pack_loader) == [FILTERED]
    await _sync(PLASTICOS, "transacted-with", [_withdrawal("TRANSACTED_WITH", t, 2) for t in own[1:]])
    assert await _job(graph_driver, design_pack_loader) == [FILTERED]
    after = await _communities(graph_driver)
    assert list(after.values()).count(after[site]) == 1


async def test_a_withdrawal_during_the_run_is_not_counted(
    design_pack_deps: None, design_pack_loader: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It lands between the first answer and the native projection, or right after that."""
    _set(monkeypatch, True)
    trades = await _seed(1)
    site = trades[0]["from_id"]

    async def withdraw() -> None:
        own = [t for t in trades if site in (t["from_id"], t["to_id"])]
        await _sync(PLASTICOS, "transacted-with", [_withdrawal("TRANSACTED_WITH", t, 2) for t in own])

    noting = _Noting(graph_driver)
    noting.after = ("AS withdrawn", withdraw)
    assert await _job(noting, design_pack_loader) == [NATIVE, FILTERED]
    after = await _communities(graph_driver)
    assert list(after.values()).count(after[site]) == 1


async def test_node_similarity_keeps_its_native_projection_by_the_same_rule(
    design_pack_deps: None, design_pack_loader: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "gds_node_similarity_enabled", True)
    await _seed(1)
    written = "MATCH (a)-[r:SIMILAR_TO]->(b) RETURN a.facility_id AS a, b.facility_id AS b, r.similarity AS s"

    async def run(driver: Any) -> tuple[list[str], list[tuple[Any, ...]]]:
        forms = await _job(driver, design_pack_loader, "facility_similarity")
        return forms, sorted(tuple(row.values()) for row in await _read(graph_driver, written))

    _set(monkeypatch, False)
    off = await run(graph_driver)
    assert off[1]
    _set(monkeypatch, True)
    assert await run(graph_driver) == off

    gone = f"res.partner:{SITES}"
    withdraw = f"MATCH (:Facility {{facility_id: '{gone}'}})-[r:PROCESSES]->() SET r._withdrawn = true"

    async def act() -> None:
        await _read(graph_driver, withdraw)

    noting = _Noting(graph_driver)
    noting.after = ("AS withdrawn", act)
    forms, pairs = await run(noting)
    assert forms == [NATIVE, FILTERED]
    assert PROJECT_CYPHER in noting.statements
    assert LIVE_PROJECT_CYPHER in noting.statements
    assert pairs
    assert not [pair for pair in pairs if gone in pair]
    assert (await run(graph_driver))[0] == [FILTERED]


async def test_a_trade_stated_again_brings_the_native_form_and_the_same_groups_back(
    design_pack_deps: None, design_pack_loader: Any, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer statement of the withdrawn trade ends the filtered form; no group is left changed."""
    _set(monkeypatch, True)
    trades = await _seed(1)
    assert await _job(graph_driver, design_pack_loader) == [NATIVE]
    before = await _communities(graph_driver)
    await _sync(PLASTICOS, "transacted-with", [_withdrawal("TRANSACTED_WITH", trades[0], 2)])
    assert await _job(graph_driver, design_pack_loader) == [FILTERED]
    await _sync(PLASTICOS, "transacted-with", [trades[0] | {"evidence_version": 3}])
    assert await _job(graph_driver, design_pack_loader) == [NATIVE]
    assert await _communities(graph_driver) == before
