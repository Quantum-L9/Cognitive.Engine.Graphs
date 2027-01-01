"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, semantic-compiler, contract-impact, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND-3: the rows of ``tools/lower_contract_impact.py`` through the engine's
own ``sync`` action into Neo4j, under a pack of their own, then the ``subgraph`` action for what a contract change
touches and ``match`` for its direct users. The PlasticOS tenant served beside it answers as before. Every product is invented.
"""

from __future__ import annotations

import itertools
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.integration

TENANT, OTHER = impact.TENANT, "plasticos"
PACKS = {
    TENANT: Path(__file__).resolve().parents[1] / "fixtures/l9_facts/contracts/pack/spec.yaml",
    OTHER: DESIGN_PACKS_ROOT / OTHER / "spec.yaml",
}
V1, V2 = syn.CONTRACT_V1, syn.CONTRACT_V2


@pytest.fixture
async def graph(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root with this lane's pack and the PlasticOS pack; both databases start and end empty."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    async def empty() -> None:
        for tenant in PACKS:
            cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
            await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")

    root = tmp_path / "packs"
    for tenant, spec in PACKS.items():
        (root / tenant).mkdir(parents=True)
        shutil.copy(spec, root / tenant / "spec.yaml")
    await empty()
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": root,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        "subgraph_read_enabled": True,
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    yield graph_driver
    await lifecycle.shutdown()
    get_state().reset()
    await empty()


Lowered = tuple[list[dict[str, Any]], dict[str, Any]]


@pytest.fixture
def lowered(tmp_path: Path) -> Any:
    """``lowered((body, time), ...)``: one run of the tool over those documents."""
    count = itertools.count()

    def run(*documents: tuple[dict[str, Any], str]) -> Lowered:
        root = tmp_path / f"run-{next(count)}"
        root.mkdir()
        store = syn.Store(root)
        for body, at in documents:
            store.add(body, at)
        return impact.lower(store.documents())

    return run


async def _load(payloads: list[dict[str, Any]]) -> int:
    from engine.handlers import handle_sync

    created = 0
    for payload in payloads:
        result = await handle_sync(TENANT, payload)
        assert result.get("status") == "success", result
        created += result.get("created_count", 0)
    return created


KEPT = ("product_id", "path", "path_digests", "observed_at", "evidence_refs", "status")


async def _whole(contract: str, max_hops: int = impact.GRAPH_HOPS) -> dict[str, Any]:
    from engine.handlers import handle_subgraph

    return await impact.ask_graph(contract, lambda request: handle_subgraph(TENANT, request), max_hops)


async def _ask(contract: str) -> list[dict[str, Any]]:
    """The graph's answer in the shape of the tool's: one row per path, in the same order."""
    answer = await _whole(contract)
    assert (answer["bound_reached"], answer["cut"]) == (False, False)
    return [{k: row[k] for k in KEPT} for row in answer["touched"]]


async def _direct_uses(contract: str) -> list[tuple[str, float]]:
    """``match``: each direct use, and whether the newest observation of its product still states it."""
    from engine.handlers import handle_match

    request = {"query": {"contract_id": contract}, "match_direction": "direct_contract_users", "top_n": 100}
    rows = (await handle_match(TENANT, request))["candidates"]
    return [(r["candidate"]["product_id"], r["dimension_scores"]["stated_by_newest_observation"]) for r in rows]


async def _direct_users(contract: str) -> dict[str, float]:
    """The same by product, for products that use it through one provider."""
    rows = await _direct_uses(contract)
    assert len(dict(rows)) == len(rows)
    return dict(rows)


def _expected(run: Lowered, contract: str) -> list[dict[str, Any]]:
    return [{k: row[k] for k in KEPT} for row in impact.answer(*run, contract)["touched"]]


async def _content(graph: Any) -> tuple[list[Any], list[Any]]:
    nodes = await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS l, properties(n) AS p", parameters={}, database=TENANT
    )
    edges = await graph.execute_query(
        cypher="MATCH ()-[r]->() RETURN type(r) AS t, properties(r) AS p", parameters={}, database=TENANT
    )
    return tuple(sorted(impact.canonical(dict(row)) for row in rows) for rows in (nodes, edges))  # type: ignore[return-value]


FIRST_LOAD = [
    (body, syn.FIRST)
    for body in (
        syn.PROVIDER,
        syn.DIRECT,
        syn.THROUGH,
        syn.WEATHER,
        syn.UNRELATED,
        syn.closure(syn.DIRECT),
        syn.receipt(syn.DIRECT),
    )
]


async def test_the_graph_names_exactly_the_products_a_change_touches_each_with_its_path(
    graph: Any, lowered: Any
) -> None:
    run = lowered(*FIRST_LOAD)
    await _load(run[0])
    rows = await _ask(V1)
    assert [(r["product_id"], r["path"]) for r in rows] == [
        ("example/portal", ["example/portal", "example/shop", "example/pricing", V1]),
        ("example/shop", ["example/shop", "example/pricing", V1]),
    ]
    assert rows == _expected(run, V1)
    assert [r["product_id"] for r in await _ask(syn.OTHER_CONTRACT)] == ["example/garden"]
    assert await _ask(V2) == []

    # The same documents again: no node, no edge and no property moves.
    before = await _content(graph)
    assert await _load(run[0]) == 0
    assert await _content(graph) == before


async def test_a_new_version_touches_only_its_own_consumers(graph: Any, lowered: Any) -> None:
    second = syn.package("example/pricing", offers=[V2], build="2")
    kiosk = syn.package("example/kiosk", syn.record(second, V2))
    run = lowered(*FIRST_LOAD, (second, syn.LATER), (kiosk, syn.LATER))
    await _load(run[0])
    assert [r["product_id"] for r in await _ask(V2)] == ["example/kiosk"]
    assert [r["product_id"] for r in await _ask(V1)] == ["example/portal", "example/shop"]


async def test_an_older_compilation_loaded_last_does_not_replace_a_newer_one(graph: Any, lowered: Any) -> None:
    dropped = syn.package("example/shop", build="2")
    newer, older = lowered((dropped, syn.LATER)), lowered((syn.PROVIDER, syn.FIRST), (syn.DIRECT, syn.FIRST))
    await _load(newer[0])
    await _load(older[0])
    (row,) = await _ask(V1)
    assert (row["status"], row["observed_at"]) == ("unconfirmed", syn.FIRST)
    backwards = await _content(graph)

    # A later compilation that states it again: one row, confirmed, with the later time.
    again = lowered((syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="3"), syn.LAST))
    await _load(again[0])
    (row,) = await _ask(V1)
    assert (row["status"], row["observed_at"]) == ("confirmed", syn.LAST)
    everything = await _content(graph)

    for database_run in ((older, newer), (again, older, newer)):
        await graph.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
        for run in database_run:
            await _load(run[0])
        assert await _content(graph) == (backwards if len(database_run) == 2 else everything)


async def test_which_is_newer_is_told_within_one_second_across_loads(graph: Any, lowered: Any) -> None:
    early, late = "2026-12-28T00:00:00.100000Z", "2026-12-28T00:00:00.900000Z"
    again = syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="2")
    dropped = syn.package("example/portal", build="2")
    order = [
        lowered((dropped, late), (again, late)),
        lowered((syn.PROVIDER, early), (syn.DIRECT, early), (syn.THROUGH, early)),
    ]
    for payloads, _ in order:  # the newer ones first
        await _load(payloads)
    rows = {r["product_id"]: (r["status"], r["observed_at"]) for r in await _ask(V1)}
    assert rows == {"example/shop": ("confirmed", late), "example/portal": ("unconfirmed", early)}


async def test_of_two_builds_at_one_time_only_what_both_state_has_a_status(graph: Any, lowered: Any) -> None:
    using = [syn.package("example/shop", syn.record(syn.PROVIDER, V1), build=build) for build in "23"]
    without = syn.package("example/shop", build="4")
    documents = [(syn.PROVIDER, syn.FIRST), *((body, syn.LATER) for body in using)]
    for document in documents:
        await _load(lowered(document)[0])
    assert [r["status"] for r in await _ask(V1)] == ["confirmed", "confirmed"]
    assert await _ask(V1) == _expected(lowered(*documents), V1)
    assert await _direct_users(V1) == {"example/shop": 1.0}
    await _load(lowered((without, syn.LATER))[0])
    assert [r["status"] for r in await _ask(V1)] == [None, None]
    assert await _ask(V1) == _expected(lowered(*documents, (without, syn.LATER)), V1)
    assert await _direct_users(V1) == {"example/shop": 0.5}


async def test_two_builds_at_one_time_with_different_providers_state_two_uses(graph: Any, lowered: Any) -> None:
    """The product uses the contract either way, and of neither provider is it known that the newer build uses it."""
    rival = syn.package("example/rates", offers=[V1])
    other = syn.package("example/shop", syn.record(rival, V1), build="2")
    run = lowered(*((body, syn.FIRST) for body in (syn.PROVIDER, rival, syn.DIRECT, other)))
    await _load(run[0])
    rows = await _ask(V1)
    assert rows == _expected(run, V1)
    assert {(r["path"][1], r["status"]) for r in rows} == {("example/pricing", None), ("example/rates", None)}
    assert await _direct_uses(V1) == [("example/shop", 0.5), ("example/shop", 0.5)]


ORDER = "example.contract/order@1"


async def test_a_lower_layer_that_arrives_last_completes_the_answer(graph: Any, lowered: Any) -> None:
    """Every document in a load of its own, the consumer first: the answer is that of one load of all."""
    documents = [(body, syn.FIRST) for body in (syn.THROUGH, syn.DIRECT, syn.PROVIDER)]
    await _load(lowered(documents[0])[0])
    assert await _ask(V1) == []
    for document in documents[1:]:
        await _load(lowered(document)[0])
    assert await _ask(V1) == _expected(lowered(*documents), V1)


async def test_one_observation_is_stored_once_when_its_documents_arrive_in_two_loads(graph: Any, lowered: Any) -> None:
    documents = [(syn.DIRECT, syn.FIRST), (syn.closure(syn.DIRECT), syn.FIRST)]
    for document in documents:
        await _load(lowered(document)[0])
    split = await _content(graph)
    (row,) = await _ask(V1)
    assert [ref.split(":")[0] for ref in row["evidence_refs"]] == ["closure", "package-manifest"]
    await graph.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    await _load(lowered(*documents)[0])
    assert await _content(graph) == split


async def test_an_answer_says_when_its_bound_was_reached(
    graph: Any, lowered: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "subgraph_max_hops", 4)
    kiosk_order = "example.contract/portal@1"
    portal = syn.package("example/portal", syn.record(syn.DIRECT, ORDER), offers=[kiosk_order])
    kiosk = syn.package("example/kiosk", syn.record(portal, kiosk_order))
    for body in (syn.PROVIDER, syn.DIRECT, portal, kiosk):
        await _load(lowered((body, syn.FIRST))[0])
    near, whole = await _whole(V1, 2), await _whole(V1, 4)
    assert [r["product_id"] for r in near["touched"]] == ["example/portal", "example/shop"]
    assert (near["bound_reached"], near["max_bindings"]) == (True, 2)
    assert [r["status"] for r in near["touched"]] == ["confirmed", "confirmed"]  # their own links were read
    assert [r["product_id"] for r in whole["touched"]] == ["example/kiosk", "example/portal", "example/shop"]
    assert whole["bound_reached"] is False
    assert "not observed" in whole["outside"]


async def test_an_answer_says_when_a_read_was_cut(graph: Any, lowered: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    users = [syn.package(f"example/user-{n}", syn.record(syn.PROVIDER, V1)) for n in range(3)]
    await _load(lowered((syn.PROVIDER, syn.FIRST), *((body, syn.FIRST) for body in users))[0])
    assert (await _whole(V1))["cut"] is False
    monkeypatch.setattr(settings, "subgraph_result_cap", 2)
    assert (await _whole(V1))["cut"] is True


async def test_a_status_that_cannot_be_known_is_not_given(
    graph: Any, lowered: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The newest observation may be the one a cut read left out, or may not be loaded yet."""
    from engine.config.settings import settings

    builds = [(syn.package("example/shop", build=str(n)), f"2026-12-30T00:00:0{n}Z") for n in range(3)]
    payloads, _ = lowered((syn.PROVIDER, syn.FIRST), (syn.DIRECT, syn.FIRST), *builds)
    await _load([p for p in payloads if p["entity_type"] != "observation-of"])
    unread = await _whole(V1)
    assert (unread["touched"], unread["without_observation"]) == ([], ["example/shop"])

    await _load(payloads)
    whole = await _whole(V1)
    assert [r["status"] for r in whole["touched"]] == ["unconfirmed"]
    assert whole["without_observation"] == []
    monkeypatch.setattr(settings, "subgraph_result_cap", 3)
    cut = await _whole(V1)
    assert cut["cut"] is True
    assert [r["status"] for r in cut["touched"]] == [None]


async def test_match_names_every_direct_user_whichever_load_brought_it(graph: Any, lowered: Any) -> None:
    """A newer statement of another product never hides this one, and a consumer two steps away is no direct user."""
    kiosk = syn.package("example/kiosk", syn.record(syn.PROVIDER, V1))
    await _load(lowered(*FIRST_LOAD)[0])
    await _load(lowered((kiosk, syn.LATER))[0])
    assert await _direct_users(V1) == {"example/kiosk": 1.0, "example/shop": 1.0}
    await _load(lowered((syn.package("example/shop", build="2"), syn.LATER))[0])
    assert await _direct_users(V1) == {"example/kiosk": 1.0, "example/shop": 0.0}
    again = syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="3")
    await _load(lowered((again, syn.LAST))[0])
    assert await _direct_users(V1) == {"example/kiosk": 1.0, "example/shop": 1.0}


async def test_a_node_is_found_through_the_product_manifest_it_names(graph: Any, lowered: Any) -> None:
    stated = syn.product_manifest("example/node", None, syn.record(syn.DIRECT, "example.contract/order@1"))
    documents = [(body, syn.FIRST) for body in (syn.PROVIDER, syn.DIRECT, stated, syn.node(stated))]
    payloads, account = lowered(*documents)
    await _load(payloads)
    rows = {r["product_id"]: r for r in await _ask(V1)}
    told = {r["product_id"]: r for r in impact.answer(payloads, account, V1)["touched"]}
    assert set(rows) == set(told) == {"example/node", "example/shop"}
    for key in ("path", "path_digests", "status", "evidence_refs"):
        assert rows["example/node"][key] == told["example/node"][key]


async def test_an_unmet_requirement_adds_nothing_to_the_graphs_answer(graph: Any, lowered: Any) -> None:
    need = {"capability_ref": syn.capability(V1), "contract_refs": [V1]}
    stated = syn.product_manifest("example/shop", [need])
    package = syn.package("example/shop", needs=stated["manifest_digest"])
    payloads, account = lowered((package, syn.FIRST), (stated, syn.FIRST))
    await _load(payloads)
    assert await _ask(V1) == []
    assert account["covers"][0]["unmet_requirements"] == [need]


async def test_a_receipt_is_stored_on_its_exact_package_with_its_own_grade(graph: Any, lowered: Any) -> None:
    await _load(lowered(*FIRST_LOAD)[0])
    rows = await graph.execute_query(
        cypher="MATCH (r:ConformanceReceipt)-[:ATTESTS]->(p:CompiledPackage) "
        "RETURN p.manifest_digest AS package, r.evidence_grade AS grade, r.authority_admitted AS admitted",
        parameters={},
        database=TENANT,
    )
    package = impact.sha256(impact.canonical(syn.DIRECT))
    assert [dict(r) for r in rows] == [{"package": package, "grade": syn.REHEARSAL, "admitted": False}]


async def test_plasticos_answers_the_same_before_and_after(graph: Any, lowered: Any) -> None:
    from engine.handlers import ValidationError, handle_match, handle_sync

    def facility(name: str, tolerance: float) -> dict[str, Any]:
        line = {"code": "PET", "line_id": f"{name}-pet"}
        row = {"facility_id": f"res.partner:{name}", "name": name, "contamination_tolerance": tolerance}
        return row | {"direction": "in", "form": "PELLET", "processed_polymers": [line]}

    batch = [facility("tolerant", 0.10), facility("steady", 0.08), facility("strict", 0.01)]
    seeded = await handle_sync(OTHER, {"entity_type": "facilities", "batch": batch})
    assert seeded["status"] == "success"
    request = {
        "query": {"polymer_type": "PET", "contamination_pct": 0.04},
        "match_direction": "supply_opportunity_to_buyer_facility",
        "top_n": 10,
    }

    async def ranked() -> list[dict[str, Any]]:
        return list((await handle_match(OTHER, dict(request)))["candidates"])

    before = await ranked()
    assert len(before) == 2
    payloads, _ = lowered(*FIRST_LOAD)
    await _load(payloads)
    assert await _ask(V1)
    assert await ranked() == before
    for payload in payloads:  # the PlasticOS pack declares none of these endpoints
        with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
            await handle_sync(OTHER, payload)
    assert await ranked() == before
