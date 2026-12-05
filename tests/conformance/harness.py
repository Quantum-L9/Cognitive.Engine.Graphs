"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, conformance, harness]
owner: engine-team
status: active
--- /L9_META ---

Harness controls and observations declared in contracts/CEG_HARNESS_SURFACE.yaml.

None is a Gate action, and none grants one. The observations only read: the declared registration,
the tenant graph (the D-5 write effects) and the packet store. The control flips one declared
settings flag. None carries business logic or copies engine code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]

# The only flag a subject action's declared outcome depends on: `score` refuses while it is off
# (SCE-W1 D-4, D-5; engine/config/settings.py `remote_score_enabled`).
SETTABLE_FLAGS = frozenset({"remote_score_enabled"})


def gate_registration() -> dict[str, Any]:
    """The Gate-advertised actions (engine/spec.yaml) and every registered action (ACTION_HANDLERS)."""
    from engine.handlers import ACTION_HANDLERS

    spec = yaml.safe_load((ROOT / "engine/spec.yaml").read_text(encoding="utf-8"))
    return {"advertised": list(spec["node"]["actions"]), "registered": sorted(ACTION_HANDLERS)}


def set_feature_flag(request: dict[str, Any]) -> dict[str, Any]:
    """Set one declared boolean flag on the engine settings; returns the previous and new value."""
    from engine.config.settings import settings

    flag, value = request["flag"], request["value"]
    if flag not in SETTABLE_FLAGS or not isinstance(value, bool):
        msg = f"undeclared flag or non-boolean value: {flag!r}={value!r}"
        raise ValueError(msg)
    previous = getattr(settings, flag)
    setattr(settings, flag, value)
    return {"flag": flag, "previous": previous, "value": value}


async def _graph(cypher: str, tenant: str) -> list[dict[str, Any]]:
    from engine.state import get_state

    return list(await get_state().graph_driver.execute_query(cypher, database=tenant))


async def sync_effect(request: dict[str, Any]) -> dict[str, Any]:
    """Node counts by label and relationship counts by type in the tenant graph (D-5 sync: upsert)."""
    tenant = request["tenant"]
    nodes = await _graph("MATCH (n) UNWIND labels(n) AS name RETURN name, count(*) AS n", tenant)
    edges = await _graph("MATCH ()-[r]->() RETURN type(r) AS name, count(*) AS n", tenant)
    return {
        "tenant": tenant,
        "nodes": {r["name"]: r["n"] for r in nodes},
        "relationships": {r["name"]: r["n"] for r in edges},
    }


async def outcomes_effect(request: dict[str, Any]) -> dict[str, Any]:
    """RESULTED_IN edges in the tenant graph (D-5 outcomes: outcome node and RESULTED_IN edge)."""
    tenant = request["tenant"]
    rows = await _graph("MATCH ()-[r:RESULTED_IN]->(o) RETURN count(r) AS edges, count(DISTINCT o) AS nodes", tenant)
    return {"tenant": tenant, "resulted_in_edges": rows[0]["edges"], "outcome_nodes": rows[0]["nodes"]}


async def resolve_effect(request: dict[str, Any]) -> dict[str, Any]:
    """RESOLVED_FROM edges in the tenant graph (D-5 resolve: RESOLVED_FROM edge)."""
    tenant = request["tenant"]
    rows = await _graph("MATCH ()-[r:RESOLVED_FROM]->() RETURN count(r) AS edges", tenant)
    return {"tenant": tenant, "resolved_from_edges": rows[0]["edges"]}


async def packet_pair(request: dict[str, Any]) -> dict[str, Any]:
    """Packets the registration wrapper persisted for one trace (D-5: request/response pair).

    Reads packet_store through the engine's PacketStore pool; it needs PACKET_STORE_DSN.
    """
    from engine.packet.packet_store import get_packet_store

    pool = await get_packet_store().get_pool()
    async with pool.acquire() as conn:
        count = await conn.fetchval("SELECT count(*) FROM packet_store WHERE trace_id = $1", request["trace_id"])
    return {"trace_id": request["trace_id"], "packets": count}
