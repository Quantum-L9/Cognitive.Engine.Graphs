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
"""

from __future__ import annotations

import json
import shutil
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
