"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-org, ceg-domain-neutral-dogfood, s2]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2: materialize the lowered snapshot on Neo4j Enterprise through the
engine handlers (``init_schema``, node ``sync``, relationship ``sync``), then read the graph back
by content. Every node's label, id and stored properties, and every edge's type, endpoints,
``evidence_ref`` and stored properties, must equal ``manifest.jsonl`` exactly. A replay must
leave the content unchanged and create no edge.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.integration

PACK = DESIGN_PACKS_ROOT / "l9-org"
SNAPSHOT = PACK / "s2-snapshot"
_SPEC = importlib.util.spec_from_file_location("l9_org_s2_lower", SNAPSHOT / "lower.py")
assert _SPEC is not None
assert _SPEC.loader is not None
lower = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(lower)
ID_PROPS = dict(lower.NODE_TYPES.values())


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


@pytest.fixture
async def driver(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot the engine over a domains root holding only l9-org (the D8 path, as test_boot_init_schema).

    D8 boot runs the strict ``init_schema`` (uniqueness on declared sync identities only). The
    best-effort ``admin init_schema`` name heuristic would add UNIQUE on ``Decision.decided`` and
    ``Intervention.objective_id`` and refuse this snapshot (LOWER-RECEIPT finding L1).
    """
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{lower.TENANT}` WAIT", parameters={}, database="system"
    )
    (tmp_path / lower.TENANT).mkdir()
    shutil.copy(PACK / "spec.yaml", tmp_path / lower.TENANT / "spec.yaml")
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


async def _materialize(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    results = []
    for payload in payloads:
        result = await handle_sync(lower.TENANT, payload)
        assert result.get("status") == "success", result
        results.append(result)
    return results


async def _read_back(graph: Any) -> dict[str, dict[str, str]]:
    """Content of the tenant's graph, keyed like ``lower.expected_content``."""
    params = {"t": lower.TENANT}
    nodes: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS l, properties(n) AS p",
        parameters=params,
        database=lower.TENANT,
    ):
        (label,) = rec["l"]
        key = f"{label}|{rec['p'][ID_PROPS[label]]}"
        assert key not in nodes, f"duplicate node {key}"
        nodes[key] = lower.sha256(lower.canonical(rec["p"]))
    edges: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, labels(a) AS al, "
        "properties(a) AS ap, labels(b) AS bl, properties(b) AS bp",
        parameters=params,
        database=lower.TENANT,
    ):
        (from_label,), (to_label,) = rec["al"], rec["bl"]
        from_id, to_id = rec["ap"][ID_PROPS[from_label]], rec["bp"][ID_PROPS[to_label]]
        key = f"{rec['t']}|{from_id}|{to_id}|{rec['p'].get('evidence_ref')}"
        assert key not in edges, f"duplicate edge {key}"
        edges[key] = lower.sha256(lower.canonical(rec["p"]))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


async def test_snapshot_materializes_and_reads_back_by_content(driver: Any) -> None:
    payloads = _jsonl(SNAPSHOT / "batches.jsonl")
    manifest = _jsonl(SNAPSHOT / "manifest.jsonl")
    assert payloads == lower.lower()[0], "batches.jsonl is stale: rerun lower.py"
    for entry, payload in zip(manifest[1:-1], payloads, strict=True):
        assert entry["sha256"] == lower.sha256(lower.canonical(payload))
    expected = manifest[-1]["content"]
    assert expected == lower.expected_content(payloads)

    await _materialize(payloads)
    first = await _read_back(driver)
    assert first == expected

    edge_payloads = [p for p in payloads if p["entity_type"] in lower.EDGE_TYPES]
    replay = await _materialize(payloads)
    assert sum(r.get("created_count", 0) for r in replay) == 0
    assert sum(r.get("replayed_count", 0) for r in replay) == sum(len(p["batch"]) for p in edge_payloads)
    assert await _read_back(driver) == expected
