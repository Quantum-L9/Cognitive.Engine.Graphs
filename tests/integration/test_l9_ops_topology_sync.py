"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, topology-packet, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-OPERATIONALIZATION-01 slice 1: materialize the batches lowered from the real published
Topology Packets (``docs/campaigns/l9-domain-operationalization-01-12-26-26/slice-1``) on Neo4j
Enterprise through the engine handlers (strict boot ``init_schema``, node ``sync``, relationship
``sync``), then read the ``l9-ops`` graph back by content. Every node and edge must equal
``manifest.jsonl``, a replay must create nothing, and the PlasticOS tenant served beside it must
neither receive nor accept any of it.

Slice 3, a measured refresh: the next real publication (``slice-3``) synced on top of the first. Under
default flags each re-stated fact gains a parallel edge and ``match`` answers the same; the existing
relationship-evidence withdrawal contract, both flags on, leaves only the newer packet's edges live.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tools import lower_topology_packets as lowering

pytestmark = pytest.mark.integration

TENANT = lowering.TENANT
OTHER = "plasticos"
EVIDENCE = Path(__file__).resolve().parents[2] / "docs/campaigns/l9-domain-operationalization-01-12-26-26/slice-1"
REFRESH = EVIDENCE.parent / "slice-3"
ID_PROPS = dict(lowering.NODE_TYPES.values())


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


@pytest.fixture
async def driver(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root holding the l9-ops and PlasticOS packs (strict ``init_schema`` at boot)."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    for tenant in (TENANT, OTHER):
        (tmp_path / tenant).mkdir()
        shutil.copy(DESIGN_PACKS_ROOT / tenant / "spec.yaml", tmp_path / tenant / "spec.yaml")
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
    # The container is shared by the whole session. This boot left the PlasticOS pack's strict constraints in the
    # `plasticos` database, and every later test that seeds a partial Facility there was refused by them.
    for tenant in (TENANT, OTHER):
        cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")


async def _materialize(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    results = []
    for payload in payloads:
        result = await handle_sync(TENANT, payload)
        assert result.get("status") == "success", result
        results.append(result)
    return results


async def _read_back(graph: Any) -> dict[str, dict[str, str]]:
    """Content of the whole l9-ops database, keyed like ``lowering.expected_content``."""
    nodes: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS l, properties(n) AS p", parameters={}, database=TENANT
    ):
        (label,) = rec["l"]
        key = f"{label}|{rec['p'][ID_PROPS[label]]}"
        assert key not in nodes, f"duplicate node {key}"
        nodes[key] = lowering.sha256(lowering.canonical(rec["p"]))
    edges: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, labels(a) AS al, "
        "properties(a) AS ap, labels(b) AS bl, properties(b) AS bp",
        parameters={},
        database=TENANT,
    ):
        (from_label,), (to_label,) = rec["al"], rec["bl"]
        from_id, to_id = rec["ap"][ID_PROPS[from_label]], rec["bp"][ID_PROPS[to_label]]
        key = f"{rec['t']}|{from_id}|{to_id}|{rec['p'].get('evidence_ref')}"
        assert key not in edges, f"duplicate edge {key}"
        edges[key] = lowering.sha256(lowering.canonical(rec["p"]))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


async def _count(graph: Any, database: str) -> int:
    rows = await graph.execute_query(cypher="MATCH (n) RETURN count(n) AS n", parameters={}, database=database)
    return int(rows[0]["n"])


async def test_published_packets_materialize_read_back_and_replay(driver: Any) -> None:
    payloads = _jsonl(EVIDENCE / "batches.jsonl")
    expected = _jsonl(EVIDENCE / "manifest.jsonl")[-1]["content"]
    assert expected == lowering.expected_content(payloads)

    await _materialize(payloads)
    assert await _read_back(driver) == expected

    edge_rows = sum(len(p["batch"]) for p in payloads if p["entity_type"] in lowering.EDGE_TYPES)
    replay = await _materialize(payloads)
    assert sum(r.get("created_count", 0) for r in replay) == 0
    assert sum(r.get("replayed_count", 0) for r in replay) == edge_rows
    assert await _read_back(driver) == expected


async def test_the_plasticos_tenant_neither_receives_nor_accepts_l9_rows(driver: Any) -> None:
    from engine.handlers import ValidationError, handle_sync

    payloads = _jsonl(EVIDENCE / "batches.jsonl")
    await _materialize(payloads)
    assert await _count(driver, OTHER) == 0
    strays = await driver.execute_query(
        cypher="MATCH (n) WHERE n._tenant IS NULL OR n._tenant <> $t RETURN count(n) AS n",
        parameters={"t": TENANT},
        database=TENANT,
    )
    assert strays[0]["n"] == 0
    before = await _read_back(driver)
    for payload in payloads:  # the PlasticOS pack declares none of these endpoints: every batch is refused
        with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
            await handle_sync(OTHER, payload)
    assert await _count(driver, OTHER) == 0
    assert await _read_back(driver) == before


async def test_capability_providers_returns_exactly_the_repositories_that_provide_the_kind(driver: Any) -> None:
    from engine.handlers import handle_match

    payloads = _jsonl(EVIDENCE / "batches.jsonl")
    await _materialize(payloads)
    kinds = {
        r["capability_id"]: r.get("capability_kind") for p in payloads[:2] for r in p["batch"] if "capability_id" in r
    }
    provides = [r for p in payloads if p["entity_type"] == "provides" for r in p["batch"]]
    for kind in sorted({k for k in kinds.values() if k}):
        expected = {r["from_id"] for r in provides if kinds[r["to_id"]] == kind}
        request = {"query": {"capability_kind": kind}, "match_direction": "capability_providers", "top_n": 50}
        response = await handle_match(TENANT, request)
        returned = [row["candidate"]["repository_id"] for row in response["candidates"]]
        assert sorted(set(returned)) == sorted(expected), kind
        assert len(returned) == len(set(returned)), kind


# ── Slice 3: the second real publication on top of the first ─────────────


async def _match_all(kinds: list[str]) -> dict[str, list[tuple[Any, ...]]]:
    """Per capability kind, the ranked answer: repository, score and dimension scores."""
    from engine.handlers import handle_match

    out = {}
    for kind in kinds:
        request = {"query": {"capability_kind": kind}, "match_direction": "capability_providers", "top_n": 50}
        response = await handle_match(TENANT, request)
        rows = response["candidates"]
        assert response["total_candidates"] == len(rows)
        out[kind] = [(r["candidate"]["repository_id"], r["score"], r["dimension_scores"]) for r in rows]
    return out


async def _cited() -> set[str]:
    """Every evidence_ref the match answers cite, all kinds (the citation flags are on in the caller)."""
    from engine.handlers import handle_match

    refs: set[str] = set()
    for kind in KINDS:
        request = {"query": {"capability_kind": kind}, "match_direction": "capability_providers", "top_n": 50}
        for row in (await handle_match(TENANT, request))["candidates"]:
            refs |= {ref for part in row["feature_contributions"] for ref in part["evidence_refs"]}
    return refs


async def _edges(graph: Any) -> dict[str, dict[str, Any]]:
    """Every stored edge's properties by evidence_ref, with its fact under ``_fact``."""
    rows = await graph.execute_query(
        cypher="MATCH (a:Repository)-[r]->(b) RETURN properties(r) AS p, type(r) AS t, a.repository_id AS f, "
        "coalesce(b.capability_id, b.repository_id) AS o",
        parameters={},
        database=TENANT,
    )
    edges = {row["p"]["evidence_ref"]: {**row["p"], "_fact": (row["t"], row["f"], row["o"])} for row in rows}
    assert len(edges) == len(rows)
    return edges


def _parallel(edges: dict[str, dict[str, Any]], edge_type: str) -> dict[int, int]:
    """How many facts of one type hold how many edges: ``{edges per fact: facts}``."""
    return dict(
        sorted(Counter(Counter(e["_fact"] for e in edges.values() if e["_fact"][0] == edge_type).values()).items())
    )


KINDS = ["command", "http-route", "library-export"]


async def test_a_second_publication_updates_nodes_and_accumulates_edges_without_moving_match(driver: Any) -> None:
    first, second = _jsonl(EVIDENCE / "batches.jsonl"), _jsonl(REFRESH / "batches.jsonl")
    old, new = (_jsonl(run / "manifest.jsonl")[-1]["content"] for run in (EVIDENCE, REFRESH))
    assert sorted({r["capability_kind"] for r in first[1]["batch"]}) == KINDS
    await _materialize(first)
    before = await _match_all(KINDS)
    assert {kind: len(rows) for kind, rows in before.items()} == {"command": 8, "http-route": 4, "library-export": 2}
    assert _parallel(await _edges(driver), "PROVIDES") == {1: 57}

    results = {r["entity_type"]: r for r in await _materialize(second)}
    assert (results["provides"]["created_count"], results["provides"]["replayed_count"]) == (37, 20)
    assert (results["depends-on"]["created_count"], results["depends-on"]["replayed_count"]) == (5, 0)
    stored = await _read_back(driver)
    # Nodes: the same 14 repositories and 57 capabilities, every property now the later run's.
    assert stored["nodes"] == new["nodes"]
    assert len(stored["nodes"]) == 71
    # Edges: the union of both runs, nothing rewritten.
    assert stored["edges"] == {**old["edges"], **new["edges"]}
    edges = await _edges(driver)
    assert len(edges) == 104
    assert _parallel(edges, "PROVIDES") == {1: 20, 2: 37}
    assert _parallel(edges, "DEPENDS_ON") == {4: 1, 6: 1}
    # Both dimensions count distinct ids and candidates collapse per repository: no score moves, no duplicate row.
    assert await _match_all(KINDS) == before


async def test_withdrawing_superseded_evidence_leaves_one_live_edge_per_provided_capability(
    driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import ValidationError, handle_sync

    first, second = _jsonl(EVIDENCE / "batches.jsonl"), _jsonl(REFRESH / "batches.jsonl")
    withdrawals = lowering.superseded_withdrawals(first, second)
    withdrawn = {row["evidence_ref"] for p in withdrawals for row in p["batch"]}
    assert {p["entity_type"]: len(p["batch"]) for p in withdrawals} == {"provides": 37, "depends-on": 5}
    await _materialize(first)
    expected_match = await _match_all(KINDS)
    await _materialize(second)
    accumulated = await _edges(driver)
    with pytest.raises(ValidationError):  # default flags: a withdrawal row is refused, nothing is written
        await handle_sync(TENANT, withdrawals[0])
    assert await _edges(driver) == accumulated
    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    stale = await _cited()  # citations are where accumulation shows: superseded packets are cited
    assert (len(stale), len(stale & withdrawn)) == (56, 20)  # at most 10 per dimension, the default limit

    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    monkeypatch.setattr(settings, "withdrawn_edges_excluded_enabled", True)
    outcomes = [row["outcome"] for r in await _materialize(withdrawals) for row in r["relationship_rows"]]
    assert outcomes == ["withdrawn"] * 42

    after = await _edges(driver)
    assert after.keys() == accumulated.keys()  # nothing is deleted
    assert {ref for ref, edge in after.items() if edge.get("_withdrawn")} == withdrawn
    for ref, edge in after.items():
        marks = {"_withdrawn", "_withdrawn_version", "_withdrawn_reason", "_withdrawn_at", "evidence_version"}
        assert {k: v for k, v in edge.items() if k not in marks} == accumulated[ref]
    live = {ref: edge for ref, edge in after.items() if ref not in withdrawn}
    assert live.keys() == {r["evidence_ref"] for p in second[2:] for r in p["batch"]}
    assert _parallel(live, "PROVIDES") == {1: 57}
    assert _parallel(live, "DEPENDS_ON") == {2: 1, 3: 1}  # the newer packet's own evidence rows, 5 for 2 facts
    assert await _match_all(KINDS) == expected_match
    cited = await _cited()
    assert len(cited) == 46
    assert not cited & withdrawn

    # Replay: the withdrawals and the later run change nothing.
    replay = [row["outcome"] for r in await _materialize(withdrawals) for row in r["relationship_rows"]]
    assert replay == ["withdrawal_not_newer"] * 42
    assert sum(r.get("created_count", 0) for r in await _materialize(second)) == 0
    assert await _edges(driver) == after
    # A late replay of the first run cannot bring a withdrawn edge back: its batch is refused.
    with pytest.raises(ValidationError):
        await handle_sync(TENANT, first[2])
    assert await _edges(driver) == after
