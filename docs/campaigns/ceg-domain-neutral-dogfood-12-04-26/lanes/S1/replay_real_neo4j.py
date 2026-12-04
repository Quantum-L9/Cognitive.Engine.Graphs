"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, lane-s1, evidence, replay]
owner: engine-team
status: active
--- /L9_META ---

S1 replay: the l9-org pack on a disposable real Neo4j (lane evidence, not a test).

Starts a throwaway ``neo4j:5.18-enterprise`` testcontainer, serves the exact pack
bytes from a temporary pack root, writes a five-capability toy graph through
native ``sync`` only (nodes, then relationship evidence), and prints the
``match`` rows of both directions before and after one decision changes. Nothing
outside the container is written. Run from the repository root:

    PYTHONPATH=. uv run python docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/replay_real_neo4j.py

The toy facts are illustrative synthetic rows, not the S2 snapshot and not a
graph-derived evaluation of C0-C3.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

PACK = Path("tests/fixtures/design_packs/l9-org/spec.yaml")
TENANT = "l9-org"
FLAGS = ("match_consumer_knownness_missing_evidence_enabled", "match_gate_exclusion_diagnostics_enabled")


def _edge(from_id: str, to_id: str, ref: str) -> dict[str, Any]:
    return {
        "from_id": from_id,
        "to_id": to_id,
        "evidence_ref": ref,
        "source_ref": "campaign:s1-replay",
        "confidence": 1.0,
        "assertion_status": "reported",
        "polarity": "positive",
    }


async def _run(uri: str) -> dict[str, Any]:
    from engine.config.loader import DomainPackLoader
    from engine.config.settings import settings
    from engine.graph.driver import GraphDriver
    from engine.handlers import handle_match, handle_sync, init_dependencies
    from engine.state import get_state

    for flag in FLAGS:
        setattr(settings, flag, True)
    # The testcontainers Neo4j image default; a throwaway container, never a real credential.
    driver = GraphDriver(uri=uri, username="neo4j", password="password")  # noqa: S106
    await driver.connect()
    await driver.execute_query(
        cypher=f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )
    root = Path(tempfile.mkdtemp())
    (root / TENANT).mkdir()
    shutil.copy(PACK, root / TENANT / "spec.yaml")
    get_state().reset()
    init_dependencies(driver, DomainPackLoader(config_path=str(root)))

    async def sync(entity_type: str, batch: list[dict[str, Any]]) -> None:
        result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
        if result.get("status") not in ("ok", "success"):
            raise RuntimeError(json.dumps(result, default=str))

    async def match(direction: str) -> list[dict[str, Any]]:
        payload = {"query": {"objective_id": "obj-1"}, "match_direction": direction, "top_n": 10}
        response = await handle_match(TENANT, payload)
        return [
            {
                "intervention_id": row["candidate"]["intervention_id"],
                "score": row.get("score"),
                "dimension_scores": row.get("dimension_scores"),
                "dimension_known": row.get("dimension_known"),
            }
            for row in response["candidates"]
        ]

    await sync("objectives", [{"objective_id": "obj-1"}])
    await sync("capabilities", [{"capability_id": f"cap-{x}"} for x in "abcde"])
    await sync(
        "findings",
        [{"finding_id": "f-1", "finding_state": "open"}, {"finding_id": "f-2", "finding_state": "closed"}],
    )
    await sync("decisions", [{"decision_id": "dq-3", "decided": False}])
    await sync(
        "interventions",
        [
            {
                "intervention_id": "C0",
                "objective_id": "obj-1",
                "intervention_kind": "no_intervention",
                "readiness": 1.0,
                "estimated_effort": 0.0,
            },
            {
                "intervention_id": "C1",
                "objective_id": "obj-1",
                "intervention_kind": "change",
                "readiness": 0.6,
                "estimated_effort": 40.0,
            },
            {
                "intervention_id": "C2",
                "objective_id": "obj-1",
                "intervention_kind": "change",
                "readiness": 0.8,
                "estimated_effort": 20.0,
            },
            # C3 resolves only a closed finding: it unblocks nothing (AUDIT A1).
            {
                "intervention_id": "C3",
                "objective_id": "obj-1",
                "intervention_kind": "change",
                "readiness": 0.8,
                "estimated_effort": 20.0,
            },
        ],
    )
    # cap-d -> cap-c -> cap-b -> cap-a (each depends on the next); cap-e stands alone.
    # f-1 (open) and f-2 (closed) both block cap-a.
    await sync(
        "depends-on", [_edge("cap-b", "cap-a", "d1"), _edge("cap-c", "cap-b", "d2"), _edge("cap-d", "cap-c", "d3")]
    )
    await sync("blocks", [_edge("f-1", "cap-a", "b1")])
    await sync("blocks", [_edge("f-2", "cap-a", "b2")])
    await sync("resolves", [_edge("C1", "f-1", "r1"), _edge("C3", "f-2", "r2")])
    await sync("delivers", [_edge("C2", "cap-e", "v1")])
    await sync("requires-decision", [_edge("C1", "dq-3", "q1")])

    observed = {
        "strategic_unblock": await match("strategic_unblock"),
        "executable_now": await match("executable_now"),
    }
    await sync("decisions", [{"decision_id": "dq-3", "decided": True}])
    observed["executable_now_after_dq3_decided"] = await match("executable_now")
    await driver.close()
    return observed


def main() -> None:
    from testcontainers.neo4j import Neo4jContainer

    container = Neo4jContainer(image="neo4j:5.18-enterprise")
    container.with_env("NEO4J_ACCEPT_LICENSE_AGREEMENT", "yes")
    container.start()
    try:
        observed = asyncio.run(_run(container.get_connection_url()))
        sys.stdout.write(json.dumps(observed, indent=1, default=str) + "\n")
    finally:
        container.stop()


if __name__ == "__main__":
    main()
