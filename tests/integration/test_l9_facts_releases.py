"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-facts, releases, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-REL: what runs in which environment, read from receipts on a real graph.

Synthetic inputs (``tests/fixtures/l9_facts/releases/synthetic.py``) are lowered by ``tools/lower_deployment_receipts.py``,
loaded through the engine's own ``sync`` action into a tenant with its own pack, and read back with the tool's
``DEPLOYED`` question. No engine flag is switched on. Beside it PlasticOS answers one match before and after the load.
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.l9_facts.releases import synthetic as syn
from tests.fixtures.plasticos_lines import facility_row, line
from tools import lower_deployment_receipts as lowering

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

OTHER = "plasticos"


@pytest.fixture
async def graph(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root holding this lane's pack and the PlasticOS pack, each with an empty database."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    packs = tmp_path / "packs"
    for tenant, source in ((syn.TENANT, syn.PACK_ROOT), (OTHER, DESIGN_PACKS_ROOT)):
        (packs / tenant).mkdir(parents=True)
        shutil.copy(source / tenant / "spec.yaml", packs / tenant / "spec.yaml")
        await _empty_database(graph_driver, tenant)
    monkeypatch.setattr(settings, "neo4j_uri", neo4j_container["uri"])
    monkeypatch.setattr(settings, "neo4j_username", neo4j_container["user"])
    monkeypatch.setattr(settings, "neo4j_password", neo4j_container["password"])
    monkeypatch.setattr(settings, "domains_root", packs)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)
    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", True)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    yield graph_driver
    await lifecycle.shutdown()
    get_state().reset()
    for tenant in (syn.TENANT, OTHER):  # the container is shared by the session: leave no strict constraint behind
        await _empty_database(graph_driver, tenant)


async def _empty_database(graph: Any, name: str) -> None:
    await graph.execute_query(cypher=f"CREATE OR REPLACE DATABASE `{name}` WAIT", parameters={}, database="system")


async def _load(index: Path) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    payloads, _ = lowering.lower(index, index.parent)
    results = []
    for payload in payloads:
        results.append(await handle_sync(syn.TENANT, payload))
        assert results[-1].get("status") == "success", results[-1]
    return results


async def _deployed(graph: Any) -> list[dict[str, Any]]:
    rows = await graph.execute_query(
        cypher=lowering.DEPLOYED, parameters={"product_id": syn.PRODUCT}, database=syn.TENANT
    )
    return [dict(row) for row in rows]


async def _production(graph: Any) -> dict[str, Any]:
    return next(row for row in await _deployed(graph) if row["environment"] == "production")


async def _content(graph: Any) -> list[Any]:
    """Every stored node and edge of the tenant, by content."""
    nodes = await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS l, properties(n) AS p", parameters={}, database=syn.TENANT
    )
    edges = await graph.execute_query(
        cypher="MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p", parameters={}, database=syn.TENANT
    )
    return sorted(repr((r.get("l") or r.get("t"), sorted(r["p"].items()))) for r in [*nodes, *edges])


@pytest.fixture
def folder(tmp_path: Path) -> Callable[[str], Path]:
    def make(name: str) -> Path:
        path = tmp_path / name
        path.mkdir()
        return path

    return make


async def test_a_passing_deployment_is_what_runs(graph: Any, folder: Callable[[str], Path]) -> None:
    assert await _deployed(graph) == []  # no receipt: nothing was observed, and nothing says "not deployed"
    await _load(syn.first_example(folder("run")).index())
    (row,) = await _deployed(graph)
    assert (row["environment"], row["commit_sha"], row["status"]) == ("production", syn.C100, "confirmed")
    digest = syn.receipt(syn.C100, "2031-01-02T10:00:00.5Z")["receipt_digest"]
    assert row["evidence_ref"] == f"receipt:{digest}/MADE_CURRENT"
    assert row["observed_at"] == "2031-01-02T10:00:00.500000Z"


@pytest.mark.parametrize("status", ["FAIL", "BLOCKED", "UNKNOWN"])
async def test_a_receipt_that_did_not_pass_leaves_what_ran_before(
    graph: Any, folder: Callable[[str], Path], status: str
) -> None:
    recorder = syn.first_example(folder("run"))
    await _load(recorder.artifact(syn.receipt(syn.C110, "2031-01-07T10:00:00Z", status=status)).index())
    row = await _production(graph)
    assert (row["commit_sha"], row["status"], row["newest_receipt_status"]) == (syn.C100, "unconfirmed", status)


async def test_a_stated_outcome_keeps_the_release_confirmed(graph: Any, folder: Callable[[str], Path]) -> None:
    """The producer's own observation closes the outcome; a restored image has to be the one that ran."""
    recorder = syn.first_example(folder("run"))
    blocked = syn.receipt(syn.C110, "2031-01-07T10:00:00Z", status="BLOCKED")
    await _load(recorder.artifact(blocked, observed=syn.observation(blocked, "no_effect")).index())
    assert (await _production(graph))["status"] == "confirmed"

    other = syn.receipt(syn.C110, "2031-01-07T11:00:00Z", status="FAIL", steps=[syn.restored_step(syn.C120)])
    await _load(recorder.artifact(other, observed=syn.observation(other, "rolled_back")).index())
    assert (await _production(graph))["status"] == "unconfirmed"

    failed = syn.receipt(syn.C110, "2031-01-07T12:00:00Z", status="FAIL", steps=[syn.restored_step(syn.C100)])
    await _load(recorder.artifact(failed, observed=syn.observation(failed, "rolled_back")).index())
    row = await _production(graph)
    assert (row["commit_sha"], row["status"]) == (syn.C100, "confirmed")


async def test_a_no_effect_receipt_does_not_close_an_earlier_open_one(
    graph: Any, folder: Callable[[str], Path]
) -> None:
    recorder = syn.first_example(folder("run")).artifact(syn.receipt(syn.C110, "2031-01-07T10:00:00Z", status="FAIL"))
    blocked = syn.receipt(syn.C110, "2031-01-07T11:00:00Z", status="BLOCKED")
    await _load(recorder.artifact(blocked, observed=syn.observation(blocked, "no_effect")).index())
    assert (await _production(graph))["status"] == "unconfirmed"


async def test_a_rollback_moves_its_own_environment_only(graph: Any, folder: Callable[[str], Path]) -> None:
    recorder = syn.first_example(folder("run"))
    recorder.artifact(syn.receipt(syn.C110, "2031-01-06T10:00:00Z"))
    recorder.artifact(syn.receipt(syn.C110, "2031-01-06T09:00:00Z", environment="staging"))
    rolled_back = syn.rollback(syn.C100, syn.C110, "2031-01-07T10:00:00Z")
    await _load(recorder.artifact(rolled_back).index())
    rows = {row["environment"]: row for row in await _deployed(graph)}
    production, staging = rows["production"], rows["staging"]
    assert (production["commit_sha"], production["kind"], production["status"]) == (syn.C100, "rollback", "confirmed")
    assert production["image_ref"] == rolled_back["image_ref"]
    assert (staging["commit_sha"], staging["kind"], staging["status"]) == (syn.C110, "deployment", "confirmed")
    ended = await graph.execute_query(
        cypher="MATCH (r:DeploymentReceipt)-[:ROLLED_BACK_FROM]->(c) RETURN r.receipt_ref AS r, c.commit_sha AS c",
        parameters={},
        database=syn.TENANT,
    )
    assert [(row["r"], row["c"]) for row in ended] == [(f"receipt:{rolled_back['receipt_digest']}", syn.C110)]


async def test_a_recovered_first_deployment_makes_nothing_current(graph: Any, folder: Callable[[str], Path]) -> None:
    """l9-deploy records that recovery as a passing rollback receipt with the failed release's own image."""
    recorder = syn.Recorder(folder("run")).artifact(syn.receipt(syn.C100, "2031-01-02T10:00:00Z", status="FAIL"))
    await _load(recorder.artifact(syn.receipt(syn.C100, "2031-01-02T11:00:00Z", kind="rollback")).index())
    row = await _production(graph)
    assert (row["status"], row["commit_sha"]) == ("not_observed", None)


async def test_order_repetition_and_late_loads_change_nothing(graph: Any, folder: Callable[[str], Path]) -> None:
    old = syn.first_example(folder("old"))
    new = syn.first_example(folder("new"))
    blocked = syn.receipt(syn.C120, "2031-01-08T10:00:00Z", status="BLOCKED")
    new.artifact(syn.receipt(syn.C110, "2031-01-07T10:00:00.25Z")).artifact(
        syn.receipt(syn.C100, "2031-01-07T10:00:00Z")
    )
    new.artifact(blocked, observed=syn.observation(blocked, "no_effect"))
    await _load(new.index())
    before, answer = await _content(graph), await _deployed(graph)
    assert (await _production(graph))["commit_sha"] == syn.C110  # a quarter of a second later, not text order
    assert (await _production(graph))["status"] == "confirmed"

    old.artifact(blocked)  # an earlier recording of the same receipt, without the producer's observation
    for index in (old.index(), new.index(backwards=True), new.index(twice=True)):
        results = await _load(index)
        assert sum(result.get("created_count", 0) for result in results) == 0
        assert await _content(graph) == before
        assert await _deployed(graph) == answer


async def test_missing_and_expired_receipts_end_nothing(graph: Any, folder: Callable[[str], Path]) -> None:
    await _load(syn.first_example(folder("first")).index())
    before = await _deployed(graph)
    later = syn.Recorder(folder("later"))
    await _load(later.index({"kind": "receipt-artifact", "path": "deployment-receipts-1", "expired": True}))
    assert await _deployed(graph) == before


async def test_plasticos_answers_the_same_before_and_after(graph: Any, folder: Callable[[str], Path]) -> None:
    from engine.handlers import ValidationError, handle_match, handle_sync

    rows = [facility_row(1, [line("11")], name="A"), facility_row(2, [line("21", form="FILM")], name="B")]
    await handle_sync(OTHER, {"entity_type": "facilities", "batch": rows})
    request = {
        "query": {"polymer_type": "HDPE", "form": "REGRIND"},
        "match_direction": "supply_opportunity_to_buyer_facility",
        "top_n": 50,
    }

    async def answer() -> Any:
        return (await handle_match(OTHER, request))["candidates"]

    before = await answer()
    assert [row["candidate"]["name"] for row in before] == ["A"]
    index = syn.first_example(folder("run")).index()
    await _load(index)
    assert await answer() == before
    for payload in lowering.lower(index, index.parent)[0]:  # and it accepts none of these facts
        with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
            await handle_sync(OTHER, payload)
    assert await answer() == before
