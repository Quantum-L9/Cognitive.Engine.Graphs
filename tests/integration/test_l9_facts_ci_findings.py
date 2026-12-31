"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, ci-findings, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-CIF: CI findings on Neo4j Enterprise, loaded through the engine's own
``sync`` action under a fact-definition pack that is separate from ``l9-ops``, with every flag at its default. Proven
here: what is broken now and which failures share a workflow, one finding over two nights, no effect of the order in
which nights are loaded, a replay that creates nothing, and equal PlasticOS answers before and after. All reads are
synthetic and pass through the real lowering.
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.plasticos_lines import facility_row, line
from tests.unit.test_lower_ci_findings import (
    ALPHA,
    BETA,
    FACTS,
    GAMMA,
    NIGHT_1,
    NIGHT_2,
    NIGHT_3,
    OWN,
    SHARED_WORKFLOW,
    alert,
    closed,
    failing,
    full_reads,
    read,
    run_item,
    scan,
    world,
)
from tools import lower_ci_findings as ci

pytestmark = pytest.mark.integration

TENANT, OTHER = "l9-ci-facts", "plasticos"


@pytest.fixture
async def driver(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root that holds this lane's pack and the PlasticOS pack."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    for tenant, pack in ((TENANT, FACTS / TENANT), (OTHER, DESIGN_PACKS_ROOT / OTHER)):
        (tmp_path / tenant).mkdir()
        shutil.copy(pack / "spec.yaml", tmp_path / tenant / "spec.yaml")
        cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")
    monkeypatch.setattr(settings, "neo4j_uri", neo4j_container["uri"])
    monkeypatch.setattr(settings, "neo4j_username", neo4j_container["user"])
    monkeypatch.setattr(settings, "neo4j_password", neo4j_container["password"])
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
    for tenant in (TENANT, OTHER):  # the container is shared by the whole session
        cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")


async def _load(documents: list[dict[str, Any]]) -> int:
    """Lower and sync; how many edges it created."""
    from engine.handlers import handle_sync

    created = 0
    for payload in ci.lower(documents)[0]:
        result = await handle_sync(TENANT, payload)
        assert result.get("status") == "success", result
        created += result.get("created_count", 0)
    return created


async def _match(direction: str, **query: str) -> list[dict[str, Any]]:
    from engine.handlers import handle_match

    response = await handle_match(TENANT, {"query": query, "match_direction": direction, "top_n": 50})
    return [row["candidate"] for row in response["candidates"]]


async def _failing() -> list[str]:
    return sorted(row["repository_id"] for row in await _match("open_failures", kind="failing_job"))


async def _shared() -> list[str]:
    return [row["workflow_id"] for row in await _match("shared_workflows", kind="workflow")]


async def _content(graph: Any, database: str = TENANT) -> tuple[list[str], list[str]]:
    """Everything the database holds: nodes, and edges with their ends."""
    nodes = "MATCH (n) RETURN labels(n) AS l, properties(n) AS p"
    edges = "MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, properties(a) AS a, properties(b) AS b"
    held = []
    for cypher in (nodes, edges):
        rows = await graph.execute_query(cypher=cypher, parameters={}, database=database)
        held.append(sorted(ci.canonical(dict(row)).decode() for row in rows))
    return held[0], held[1]


async def test_three_open_failures_and_the_workflow_that_two_of_them_share(driver: Any) -> None:
    await _load(world())
    assert await _failing() == [f"repo:{name}" for name in (ALPHA, BETA, GAMMA)]
    assert await _shared() == [SHARED_WORKFLOW]
    on_it = await _match("failures_on_workflow", workflow_id=SHARED_WORKFLOW)
    assert sorted(row["repository_id"] for row in on_it) == [f"repo:{ALPHA}", f"repo:{BETA}"]
    alone = await _match("failures_on_workflow", workflow_id=f"workflow:{GAMMA}/{OWN}")
    assert [row["repository_id"] for row in alone] == [f"repo:{GAMMA}"]


async def test_one_failure_on_two_nights_is_one_node_that_says_since_when(driver: Any) -> None:
    await _load([failing(ALPHA, 1, NIGHT_1)])
    await _load([failing(ALPHA, 1, NIGHT_2)])
    since = (
        "MATCH (f:JobFailure)-[:OPEN_AT]->(o:CiObservation) MATCH (f)-[:RECORDED_AS]->(r:CiRecord) "
        "RETURN f.item_key AS key, min(o.observed_at) AS first, max(o.observed_at) AS last, min(r.opened_at) AS opened"
    )
    rows = await driver.execute_query(cypher=since, parameters={}, database=TENANT)
    assert [(r["first"], r["last"], r["opened"]) for r in rows] == [(NIGHT_1, NIGHT_2, "2026-12-20T08:00:00Z")]
    assert rows[0]["key"] in run_item(ALPHA, 1)["body"]


async def test_nights_loaded_in_any_order_or_twice_leave_the_same_graph(driver: Any) -> None:
    old, new = world(NIGHT_1), [read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1))]), *world(NIGHT_2)[1:]]
    await _load(old)
    await _load(new)
    forward = await _content(driver)
    assert await _failing() == [f"repo:{BETA}", f"repo:{GAMMA}"]
    assert await _shared() == []  # one repository is left on it
    assert await _load(old) == 0  # a late replay of the older night
    assert await _content(driver) == forward

    await driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    await _load(new)
    await _load(old)
    assert await _content(driver) == forward
    assert await _failing() == [f"repo:{BETA}", f"repo:{GAMMA}"]

    await _load([failing(ALPHA, 1, NIGHT_3)])  # it came back
    assert await _failing() == [f"repo:{name}" for name in (ALPHA, BETA, GAMMA)]
    assert await _shared() == [SHARED_WORKFLOW]


async def test_a_failure_that_moved_to_another_workflow_is_not_on_the_first_one(driver: Any) -> None:
    await _load(world(NIGHT_1))
    await _load([failing(ALPHA, 1, NIGHT_2, called="synthetic-org/shared-ci/.github/workflows/other.yml@v1")])
    on_it = await _match("failures_on_workflow", workflow_id=SHARED_WORKFLOW)
    assert [row["repository_id"] for row in on_it] == [f"repo:{BETA}"]
    assert await _shared() == []


async def test_a_scanner_finding_closes_only_on_a_complete_scan(driver: Any) -> None:
    async def still_open() -> int:
        return len(await _match("open_scanner_findings", kind="scanner_finding"))

    def fixed(at: str, **lists: Any) -> dict[str, Any]:
        return read(ALPHA, at, alerts=[alert(ALPHA, state="fixed", fixed_at="2026-12-29T09:06:00Z")], **lists)

    await _load([read(ALPHA, NIGHT_1, alerts=[alert(ALPHA)])])
    assert await still_open() == 1
    await _load([fixed(NIGHT_2)])
    assert await still_open() == 1
    await _load([fixed(NIGHT_3, scans=[scan(ALPHA, "python", day=29)])])
    assert await still_open() == 0


async def test_the_graph_tells_a_confirmed_failure_from_an_unconfirmed_one(driver: Any) -> None:
    """Read from stored edges and observations, never from a score."""
    await _load(world(NIGHT_1))
    await _load([failing(ALPHA, 1, NIGHT_2), read(BETA, NIGHT_2, items=[])])
    unconfirmed = (
        "MATCH (f:JobFailure)-[:OPEN_AT|CLOSED_AT|SET_ASIDE_AT]->(o:CiObservation) WITH f, max(o.observed_at) AS last "
        "WHERE EXISTS { MATCH (n:CiObservation {repository_id: f.repository_id, source: 'remediation-items'}) "
        "WHERE n.observed_at > last } RETURN f.repository_id AS repository, last"
    )
    rows = await driver.execute_query(cypher=unconfirmed, parameters={}, database=TENANT)
    assert [(row["repository"], row["last"]) for row in rows] == [(f"repo:{BETA}", NIGHT_1)]
    assert f"repo:{BETA}" in await _failing()  # last stated open: nothing shows that it ended


async def test_three_kinds_of_fact_are_three_labels(driver: Any) -> None:
    await _load(full_reads())
    kinds = "MATCH (n) WHERE n.kind IS NOT NULL RETURN DISTINCT labels(n) AS l, n.kind AS k ORDER BY k"
    rows = await driver.execute_query(cypher=kinds, parameters={}, database=TENANT)
    assert [(row["l"], row["k"]) for row in rows] == [
        (["JobFailure"], "failing_job"),
        (["ScannerFinding"], "scanner_finding"),
        (["SuiteRun"], "suite_run"),
        (["CiWorkflow"], "workflow"),
    ]


async def test_plasticos_answers_are_equal_before_and_after(driver: Any) -> None:
    from engine.handlers import ValidationError, handle_match, handle_sync

    batch = [facility_row(n, [line(f"{n}1", mfi_min=0.3, mfi_max=float(n))], lat=39.0, lon=-98.0) for n in (1, 2)]
    result = await handle_sync(OTHER, {"entity_type": "facilities", "batch": batch})
    assert result.get("status") == "success", result

    async def answers() -> list[tuple[Any, ...]]:
        query = {"polymer_type": "HDPE", "form": "REGRIND", "lat": 39.0, "lon": -98.0}
        request = {"query": query, "match_direction": "supply_opportunity_to_buyer_facility", "top_n": 50}
        response = await handle_match(OTHER, request)
        return [(row["candidate"], row["score"], row["dimension_scores"]) for row in response["candidates"]]

    before, held = await answers(), await _content(driver, OTHER)
    assert len(before) == 2
    documents = full_reads()
    await _load(documents)
    assert await answers() == before
    assert await _content(driver, OTHER) == held
    for payload in ci.lower(documents)[0]:  # the PlasticOS pack accepts none of these facts
        with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
            await handle_sync(OTHER, payload)
    assert await _content(driver, OTHER) == held
