"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-interventions, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-ITV: the design pack ``l9-interventions`` on Neo4j Enterprise, loaded
through the engine's own ``sync`` action and asked through ``match``, beside ``l9-ops`` and PlasticOS. All statements are
synthetic. The tests of missing values and of evidence turn on existing answer settings (``ANSWER_SETTINGS``); every
other test runs with the engine's defaults.
"""

from __future__ import annotations

import itertools
import json
import shutil
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.plasticos_lines import facility_row, line
from tests.unit.test_l9_interventions_pack import (
    DAY_1,
    DAY_2,
    DAY_3,
    OBJECTIVE,
    TENANT,
    Rows,
    batches,
    blocks,
    intervention,
    needs,
    stated,
)

pytestmark = pytest.mark.integration

OPS, OTHER = "l9-ops", "plasticos"
NOW, UNBLOCK = "executable_now", "strategic_unblock"
ANSWER_SETTINGS = {
    "match_consumer_knownness_missing_evidence_enabled": True,
    "match_consumer_weighted_contribution_enabled": True,
    "match_dimension_evidence_edges_enabled": True,
    "match_dimension_evidence_edges_limit": 100,
    "match_knownness_coverage_enabled": True,
    "match_knownness_abstain_enabled": True,
    "match_knownness_max_unknown_weight": 0.0,
}
FULL = {"readiness": 0.8, "estimated_effort": 40.0}


@pytest.fixture
async def driver(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root that holds this pack, ``l9-ops`` and PlasticOS."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    async def empty() -> None:
        for tenant in (TENANT, OPS, OTHER):
            cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
            await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")

    for tenant in (TENANT, OPS, OTHER):
        (tmp_path / tenant).mkdir()
        shutil.copy(DESIGN_PACKS_ROOT / tenant / "spec.yaml", tmp_path / tenant / "spec.yaml")
    await empty()
    for name, key in (("neo4j_uri", "uri"), ("neo4j_username", "user"), ("neo4j_password", "password")):
        monkeypatch.setattr(settings, name, neo4j_container[key])
    monkeypatch.setattr(settings, "domains_root", tmp_path)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)
    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", True)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    yield graph_driver
    await lifecycle.shutdown()
    get_state().reset()
    await empty()  # the container is shared by the whole session


@pytest.fixture
def answer_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    for name, value in ANSWER_SETTINGS.items():
        monkeypatch.setattr(settings, name, value)


async def _load(rows: Rows, *, stop_after: int | None = None) -> int:
    """Sync the rows; how many edges that created."""
    from engine.handlers import handle_sync

    created = 0
    for payload in batches(rows)[:stop_after]:
        result = await handle_sync(TENANT, payload)
        assert result.get("status") == "success", result
        created += result.get("created_count", 0)
    return created


async def _rows(direction: str) -> list[dict[str, Any]]:
    from engine.handlers import handle_match

    request = {"query": {"objective_id": OBJECTIVE}, "match_direction": direction, "top_n": 50}
    return (await handle_match(TENANT, request))["candidates"]


async def _named(direction: str) -> list[str]:
    return sorted(row["candidate"]["intervention_id"] for row in await _rows(direction))


async def _row(name: str, direction: str = UNBLOCK) -> dict[str, Any]:
    (row,) = [row for row in await _rows(direction) if row["candidate"]["intervention_id"] == name]
    return row


async def _reach(name: str = "a") -> float | None:
    row = await _row(name)
    return row["dimension_scores"]["downstream_reach"] if row["dimension_known"]["downstream_reach"] else None


async def _day(name: str = "a") -> str:
    return str((await _row(name))["candidate"]["stated_at"])[:10]


async def _content(graph: Any, database: str) -> list[str]:
    """Everything the database holds: nodes, and edges with their ends."""
    nodes = "MATCH (n) RETURN labels(n) AS t, properties(n) AS p, null AS a, null AS b"
    edges = "MATCH (a)-[r]->(b) RETURN [type(r)] AS t, properties(r) AS p, properties(a) AS a, properties(b) AS b"
    rows = await graph.execute_query(cypher=f"{nodes} UNION ALL {edges}", parameters={}, database=database)
    return sorted(json.dumps(dict(row), sort_keys=True, default=str) for row in rows)


async def test_an_undecided_decision_keeps_an_intervention_out_of_executable_now_only(driver: Any) -> None:
    await _load([*intervention("a", DAY_1, decisions=("d1",), **FULL), *stated("decision", "d1", "undecided", DAY_1)])
    assert await _named(NOW) == []
    assert await _named(UNBLOCK) == ["a"]
    await _load(stated("decision", "d1", "decided", DAY_2))
    assert await _named(NOW) == ["a"]
    assert await _named(UNBLOCK) == ["a"]


async def test_a_decision_counts_only_when_its_newest_statement_says_decided(driver: Any) -> None:
    await _load(intervention("a", DAY_1, decisions=("d1", "d2"), **FULL))
    await _load(stated("decision", "d1", "decided", DAY_1))
    assert await _named(NOW) == []  # nothing is stated about d2
    await _load(stated("decision", "d2", "decided", DAY_2))
    assert await _named(NOW) == ["a"]
    await _load(stated("decision", "d2", "undecided", DAY_1))  # an older statement that arrives late
    assert await _named(NOW) == ["a"]
    await _load(stated("decision", "d2", "undecided", DAY_2))  # two statements of one time contradict each other
    assert await _named(NOW) == []
    await _load(stated("decision", "d2", "undecided", DAY_3))
    assert await _named(NOW) == []
    assert (await _row("a"))["dimension_known"]["readiness"] is False


async def test_an_open_finding_blocks_and_only_a_newer_statement_closes_or_reopens_it(driver: Any) -> None:
    await _load([*intervention("a", DAY_1, findings=("f1",), **FULL), *needs("c2", "c1"), *needs("c3", "c2")])
    assert await _reach() is None  # nobody stated that the finding is open, or what it blocks
    await _load(stated("finding", "f1", "open", DAY_2))
    assert await _reach() is None
    await _load(blocks("f1", "c1"))
    assert await _reach() == pytest.approx(3 / 5)  # c1, and c2 and c3 that need it
    await _load(stated("finding", "f1", "closed", DAY_1))  # older: closes nothing
    assert await _reach() == pytest.approx(3 / 5)
    await _load(stated("finding", "f1", "closed", DAY_3))
    assert await _reach() == 0.0  # a value: it is stated that nothing is blocked any more
    await _load(stated("finding", "f1", "open", DAY_2))  # the older one again: reopens nothing
    assert await _reach() == 0.0
    await _load(stated("finding", "f1", "open", DAY_3))  # one time, two states: not known
    assert await _reach() is None
    closing = (
        "MATCH (:Finding)-[s:FINDING_STATED_CLOSED]->(r) RETURN r.stated_at AS at, s.evidence_ref AS ref ORDER BY at"
    )
    held = await driver.execute_query(cypher=closing, parameters={}, database=TENANT)
    assert [str(row["at"])[:10] for row in held] == [DAY_1[:10], DAY_3[:10]]
    assert all(row["ref"].startswith("synthetic:finding-f1-closed-") for row in held)


async def test_a_later_proposal_replaces_the_earlier_one_as_a_whole(driver: Any) -> None:
    first = intervention("a", DAY_1, decisions=("d1",), capabilities=("c1",), **FULL)
    second = intervention("a", DAY_2, capabilities=("c1",), estimated_effort=10.0)
    await _load(first)
    assert await _named(NOW) == []
    await _load(second)
    assert await _named(NOW) == ["a"]  # the later one needs no decision
    row = await _row("a")
    assert await _day() == DAY_2[:10]
    assert row["dimension_known"]["readiness"] is False  # not carried over from the first
    assert await _load(first) == 0
    assert await _day() == DAY_2[:10]
    await _load(
        intervention("a", DAY_2, readiness=0.1)
    )  # another proposal of the same time: both shown, none executable
    assert await _named(UNBLOCK) == ["a", "a"]
    assert await _named(NOW) == []


async def _withdraw(rows: Rows, monkeypatch: pytest.MonkeyPatch) -> None:
    """End the last edge of the rows, with the engine's two withdrawal settings on."""
    from engine.config.settings import settings
    from engine.handlers import handle_sync

    for name in ("relationship_withdrawal_enabled", "withdrawn_edges_excluded_enabled"):
        monkeypatch.setattr(settings, name, True)
    kind, edge = rows[-1]
    row = {key: edge[key] for key in ("from_id", "to_id", "evidence_ref")} | {"op": "withdraw", "evidence_version": 1}
    row |= {"relationship_type": kind.replace("-", "_").upper(), "reason": "source_invalidated"}
    reply = await handle_sync(TENANT, {"entity_type": kind, "batch": [row]})
    assert [item["outcome"] for item in reply["relationship_rows"]] == ["withdrawn"]


@pytest.mark.parametrize("how", ["denied", "withdrawn"])
async def test_an_edge_that_is_denied_or_withdrawn_states_nothing(
    driver: Any, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    async def undo(rows: Rows) -> None:
        if how == "denied":
            await _load([*rows[:-1], (rows[-1][0], {**rows[-1][1], "polarity": "negative"})])
        else:
            await _load(rows)
            await _withdraw(rows, monkeypatch)

    await _load([*intervention("a", DAY_1, findings=("f1",), **FULL), *stated("finding", "f1", "open", DAY_1)])
    await _load([*blocks("f1", "c1"), *needs("c2", "c1")])
    await undo(stated("finding", "f1", "closed", DAY_2))
    await undo(needs("c3", "c1"))
    await undo(blocks("f1", "c9"))
    await undo(intervention("a", DAY_3))  # the link of a later proposal to its intervention
    assert await _reach() == pytest.approx(2 / 4)  # c1 and c2, as before
    assert await _day() == DAY_1[:10]


async def test_times_are_compared_as_instants_and_an_unreadable_one_is_refused(driver: Any) -> None:
    from engine.handlers import ValidationError

    later = "2026-12-01T04:00:00-05:00"  # an hour after DAY_1, and before it as text
    await _load([*intervention("a", DAY_1, findings=("f1",), readiness=0.1), *blocks("f1", "c1")])
    await _load([*stated("finding", "f1", "open", DAY_1), *stated("finding", "f1", "closed", later)])
    await _load(intervention("a", later, decisions=("d1",), findings=("f1",), readiness=0.2))
    assert await _reach() == 0.0
    assert (await _row("a"))["candidate"]["readiness"] == 0.2
    for unreadable in ("yesterday", "2026-12-02T08:00:00", ""):  # the second names no offset
        with pytest.raises(ValidationError, match="stated_at"):
            await _load(stated("decision", "d1", "decided", unreadable))
        assert await _named(NOW) == []


def _story() -> list[Rows]:
    return [
        [*intervention("a", DAY_1, decisions=("d1",), findings=("f1",), **FULL), *blocks("f1", "c1")],
        [*intervention("a", DAY_2, decisions=("d1",), findings=("f1",), readiness=0.5, estimated_effort=20.0)],
        [*stated("finding", "f1", "open", DAY_1), *stated("decision", "d1", "undecided", DAY_1)],
        [*stated("finding", "f1", "closed", DAY_2), *stated("decision", "d1", "decided", DAY_2)],
    ]


async def test_any_order_and_any_repeat_leave_the_same_graph_and_answers(driver: Any) -> None:
    seen = []
    for order in itertools.permutations(_story()):
        await driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
        for rows in order:
            await _load(rows)
        content = await _content(driver, TENANT)
        assert await _load(order[0]) == 0
        assert await _content(driver, TENANT) == content
        answers = [[(r["candidate"], r["score"], r["dimension_known"]) for r in await _rows(d)] for d in (NOW, UNBLOCK)]
        seen.append((content, answers))
    assert all(entry == seen[0] for entry in seen)
    assert [len(rows) for rows in seen[0][1]] == [1, 1]


async def test_a_load_that_stops_anywhere_shows_no_half_proposal(driver: Any) -> None:
    """A stopped load leaves the earlier proposal in force, or the later one with everything that belongs to it."""
    earlier = intervention("a", DAY_1, capabilities=("c1",), **FULL)
    later = intervention("a", DAY_2, decisions=("d1",), findings=("f1",), capabilities=("c2",), **FULL)
    for stop in range(1, len(batches(later)) + 1):
        await driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
        await _load(earlier)
        await _load(later, stop_after=stop)
        whole = stop == len(batches(later))
        assert await _named(NOW) == ([] if whole else ["a"]), stop
        assert await _day() == (DAY_2 if whole else DAY_1)[:10], stop


async def test_a_proposal_with_a_missing_edge_has_no_reach_and_is_not_executable(driver: Any) -> None:
    rows = intervention("a", DAY_1, decisions=("d1",), capabilities=("c1", "c2"), **FULL)
    lost = ("intervention-needs-decision", "intervention-proposes-capability")
    await _load([row for row in rows if row[0] not in lost])
    assert await _named(NOW) == []
    known = (await _row("a"))["dimension_known"]
    assert (known["downstream_reach"], known["readiness"], known["effort_efficiency"]) == (False, False, True)


@pytest.mark.usefixtures("answer_settings")
@pytest.mark.parametrize(
    ("missing", "statement"),
    [
        ("readiness", {"estimated_effort": 40.0}),
        ("effort_efficiency", {"readiness": 0.8}),
        ("downstream_reach", {**FULL, "reach_stated": False}),
        ("readiness", {"readiness": 1.5, "estimated_effort": 40.0}),
        ("effort_efficiency", {"readiness": 0.8, "estimated_effort": 101.0}),
    ],
)
async def test_a_missing_value_is_named_and_never_counts_as_zero(
    driver: Any, missing: str, statement: dict[str, Any]
) -> None:
    zero = {"readiness": 0.0, "estimated_effort": 100.0}
    await _load([*intervention("partial", DAY_1, **statement), *intervention("zeros", DAY_1, **zero)])
    for direction in (NOW, UNBLOCK):
        partial, zeros = await _row("partial", direction), await _row("zeros", direction)
        assert partial["missing_evidence"] == [missing]
        assert missing not in {item["feature_id"] for item in partial["feature_contributions"]}
        assert (partial["rank"], partial["abstained"]) == (None, "insufficient_evidence")
        assert partial["known_weight_fraction"] < 1.0
        # Stated zeros are values: this one is ranked although it scores nothing.
        assert (zeros["rank"], zeros["score"], zeros["missing_evidence"]) == (1, 0.0, [])


@pytest.mark.usefixtures("answer_settings")
async def test_no_intervention_stays_a_candidate_with_and_without_values(driver: Any) -> None:
    await _load([*intervention("a", DAY_1, capabilities=("c1",), **FULL)])
    await _load(intervention("none", DAY_1, kind="no_intervention", reach_stated=False))
    for direction in (NOW, UNBLOCK):
        assert await _named(direction) == ["a", "none"]
        row = await _row("none", direction)
        assert row["rank"] is None
        assert sorted(row["missing_evidence"]) == ["downstream_reach", "effort_efficiency", "readiness"]
    await _load(intervention("none", DAY_2, kind="no_intervention", readiness=1.0, estimated_effort=0.0))
    for direction in (NOW, UNBLOCK):
        assert await _named(direction) == ["a", "none"]
        assert (await _row("none", direction))["rank"] is not None


@pytest.mark.usefixtures("answer_settings")
async def test_every_score_names_the_statements_it_was_computed_from(driver: Any) -> None:
    await _load([*stated("finding", "f1", "open", DAY_1), *blocks("f1", "c1"), *needs("c2", "c1")])
    await _load(
        [
            *stated("decision", "d1", "decided", DAY_1),
            *stated("finding", "unrelated", "open", DAY_1),
            *blocks("unrelated", "c9"),
        ]
    )
    await _load(intervention("a", DAY_1, decisions=("d1",), findings=("f1",), **FULL))
    row = await _row("a", NOW)
    cited = {item["feature_id"]: item["evidence_refs"] for item in row["feature_contributions"]}
    weighted = {"downstream_reach", "readiness", "effort_efficiency"}
    assert weighted <= set(cited)
    record = row["candidate"]["record_evidence_ref"]
    assert all(record in cited[name] for name in weighted)
    assert cited["effort_efficiency"] == [record]
    assert any(ref.startswith("synthetic:decision-d1-decided-") for ref in cited["readiness"])
    for part in ("synthetic:finding-f1-open-", "synthetic:blocks/", "synthetic:needs/"):
        assert any(ref.startswith(part) for ref in cited["downstream_reach"]), part
    assert not [ref for refs in cited.values() for ref in refs if "unrelated" in ref]


async def test_plasticos_and_l9_ops_are_equal_before_and_after(driver: Any) -> None:
    from engine.handlers import ValidationError, handle_match, handle_sync

    batch = [facility_row(n, [line(f"{n}1", mfi_min=0.3, mfi_max=float(n))], lat=39.0, lon=-98.0) for n in (1, 2)]
    result = await handle_sync(OTHER, {"entity_type": "facilities", "batch": batch})
    assert result.get("status") == "success", result

    async def answers() -> list[tuple[Any, ...]]:
        query = {"polymer_type": "HDPE", "form": "REGRIND", "lat": 39.0, "lon": -98.0}
        request = {"query": query, "match_direction": "supply_opportunity_to_buyer_facility", "top_n": 50}
        response = await handle_match(OTHER, request)
        return [(row["candidate"], row["score"], row["dimension_scores"]) for row in response["candidates"]]

    before = await answers()
    held = {tenant: await _content(driver, tenant) for tenant in (OTHER, OPS)}
    assert len(before) == 2
    rows = [row for part in _story() for row in part] + needs("c2", "c1")
    rows += intervention("b", DAY_1, capabilities=("c1",), **FULL)
    await _load(rows)
    assert await _named(UNBLOCK) == ["a", "b"]
    assert await answers() == before
    for tenant in (OTHER, OPS):  # neither pack accepts any of these facts
        for payload in batches(rows):
            with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
                await handle_sync(tenant, payload)
        assert await _content(driver, tenant) == held[tenant]
