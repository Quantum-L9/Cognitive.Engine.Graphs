"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, replay]
owner: engine-team
status: active
--- /L9_META ---

VERIFY independent replay of S2 materialization and S3 evaluation (lanes/VERIFY/REPLAY.md).

Written by the verifier; it imports no lane helper (no witness.py, no lower.py). Inputs are the
recorded snapshot files and lanes/S3/REPRODUCTION.json. Engine entry points are the system under
test: GraphLifecycle (boot + init_schema), handle_sync, handle_match, handle_admin get_domain.

Usage (CEG checkout root, Neo4j Enterprise reachable):
  L9_VERIFY_NEO4J_URI=bolt://localhost:17687 L9_VERIFY_NEO4J_PASSWORD=... uv run python <this file> <out.json> [order_seed]
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path.cwd()
LANES = ROOT / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes"
PACK = ROOT / "tests/fixtures/design_packs/l9-org"
SNAP = PACK / "s2-snapshot"
RECORD = json.loads((LANES / "S3/REPRODUCTION.json").read_text(encoding="utf-8"))
TENANT = RECORD["tenant"]


def canon(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canon(value)).hexdigest()


def file_sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[1:]]


def input_checks(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    """Recorded inputs: file digests against the reproduction record, and per-batch manifest digests."""
    checks: dict[str, Any] = {
        "manifest_sha256": [file_sha(SNAP / "manifest.jsonl"), RECORD["snapshot_manifest_sha256"]],
        "batches_sha256": [file_sha(SNAP / "batches.jsonl"), RECORD["snapshot_batches_sha256"]],
        "pack_spec_sha256": [file_sha(PACK / "spec.yaml"), RECORD["pack_spec_sha256"]],
    }
    manifest = jsonl(SNAP / "manifest.jsonl")
    per_batch = []
    for m in (m for m in manifest if "batch" in m and "sha256" in m):
        p = payloads[m["batch"]]
        # Try the plausible canonical forms; record which (if any) matches.
        forms = {"batch_list": sha(p["batch"]), "payload": sha(p)}
        per_batch.append(
            {
                "batch": m["batch"],
                "entity_type": p["entity_type"],
                "manifest": m["sha256"],
                "rows": [len(p["batch"]), m["rows"]],
                "matching_form": [k for k, v in forms.items() if v == m["sha256"]],
            }
        )
    checks["per_batch"] = per_batch
    return checks


class Cleaner:
    """Strips '_'-prefixed engine bookkeeping and remembers which keys it removed."""

    def __init__(self) -> None:
        self.excluded: set[str] = set()

    def __call__(self, p: dict[str, Any]) -> dict[str, Any]:
        self.excluded.update(k for k in p if k.startswith("_"))
        return {k: v for k, v in p.items() if not k.startswith("_")}


def readback_summary(read_nodes: list[Any], read_edges: list[Any], excluded: set[str]) -> dict[str, Any]:
    by_label: dict[str, list[Any]] = {}
    for n in read_nodes:
        by_label.setdefault("|".join(n["labels"]), []).append(n["props"])
    by_type: dict[str, list[Any]] = {}
    for e in read_edges:
        by_type.setdefault(e["type"], []).append({k: e[k] for k in ("props", "from", "to")})
    summary = {
        "excluded_keys": sorted(excluded),
        "node_counts": {k: len(v) for k, v in sorted(by_label.items())},
        "edge_counts": {k: len(v) for k, v in sorted(by_type.items())},
        "node_digests": {k: sha(sorted(v, key=canon)) for k, v in sorted(by_label.items())},
        "edge_digests": {k: sha(sorted(v, key=canon)) for k, v in sorted(by_type.items())},
    }
    summary["overall"] = sha([summary["node_digests"], summary["edge_digests"]])
    return summary


def containment_missing(read_nodes: list[Any], read_edges: list[Any]) -> list[dict[str, Any]]:
    """Every batch row must be stored verbatim; an edge row also on its exact endpoints.

    A node row matches a stored node carrying all its scalar fields. An edge row matches a stored
    edge carrying all its scalar fields whose source node carries ``from_id`` and whose target node
    carries ``to_id`` as a property value, so a relationship wired to the wrong nodes is missing.
    """
    missing = []
    for p in jsonl(SNAP / "batches.jsonl"):
        for row in p["batch"]:
            want = {k: v for k, v in row.items() if k not in ("from_id", "to_id") and not isinstance(v, dict)}
            if "from_id" in row:
                found = any(
                    all(e["props"].get(k) == v for k, v in want.items())
                    and row["from_id"] in e["from"]["props"].values()
                    and row["to_id"] in e["to"]["props"].values()
                    for e in read_edges
                )
            else:
                found = any(all(n["props"].get(k) == v for k, v in want.items()) for n in read_nodes)
            if not found:
                missing.append({"entity_type": p["entity_type"], "row": row})
    return missing


EDGE_QUERY = (
    "MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, "
    "labels(a) AS la, properties(a) AS a, labels(b) AS lb, properties(b) AS b"
)


def edge_record(r: Any, clean: Cleaner) -> dict[str, Any]:
    """An edge with its type, its properties and both endpoints (labels and properties)."""
    return {
        "type": r["t"],
        "props": clean(dict(r["p"])),
        "from": {"labels": sorted(r["la"]), "props": clean(dict(r["a"]))},
        "to": {"labels": sorted(r["lb"]), "props": clean(dict(r["b"]))},
    }


def configure(settings: Any) -> dict[str, Any]:
    """Point the engine at the verifier's Neo4j and a pack root holding only l9-org; flags as recorded."""
    tmp = Path(tempfile.mkdtemp(prefix="verify-root-"))
    shutil.copytree(PACK, tmp / TENANT, ignore=shutil.ignore_patterns("s2-*", "s3-*"))
    for name, value in {
        "neo4j_uri": os.environ["L9_VERIFY_NEO4J_URI"],
        "neo4j_username": "neo4j",
        "neo4j_password": os.environ["L9_VERIFY_NEO4J_PASSWORD"],
        "domains_root": tmp,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        **dict.fromkeys(RECORD["flags"], True),
    }.items():
        setattr(settings, name, value)
    return {k: getattr(settings, k) for k in RECORD["flags"]}


def insertion_order(
    payloads: list[dict[str, Any]], seed: int | None
) -> tuple[list[dict[str, Any]], list[int], list[int]]:
    node_idx = [i for i, p in enumerate(payloads) if not p["batch"] or "from_id" not in p["batch"][0]]
    edge_idx = [i for i in range(len(payloads)) if i not in node_idx]
    if seed is not None:  # W6-style insertion order permutation, nodes before edges
        rnd = random.Random(seed)
        rnd.shuffle(node_idx)
        rnd.shuffle(edge_idx)
        payloads = [dict(p, batch=list(reversed(p["batch"]))) for p in payloads]
    return payloads, node_idx, edge_idx


async def evaluate(handle_match: Any) -> dict[str, Any]:
    """Evaluation from the recorded requests, digest by the recorded rule."""
    excl = set(RECORD["identity_excludes"])
    out = {}
    for direction, request in RECORD["requests"].items():
        resp = await handle_match(TENANT, json.loads(json.dumps(request)))
        norm = {k: v for k, v in resp.items() if k not in excl}
        out[direction] = {
            "digest": sha(norm),
            "recorded": RECORD["result_sha256"][direction],
            "weights_used": resp.get("scoring_meta", {}).get("weights_used"),
            "response": norm,
        }
    return out


async def main(seed: int | None) -> dict[str, Any]:
    from neo4j import AsyncGraphDatabase

    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_admin, handle_match, handle_sync
    from engine.state import get_state

    payloads = jsonl(SNAP / "batches.jsonl")
    report: dict[str, Any] = {"checks": input_checks(payloads), "flags_set": configure(settings)}

    drv = AsyncGraphDatabase.driver(
        os.environ["L9_VERIFY_NEO4J_URI"], auth=("neo4j", os.environ["L9_VERIFY_NEO4J_PASSWORD"])
    )
    await drv.execute_query(f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", database_="system")
    get_state().reset()
    life = GraphLifecycle()
    await life.startup()
    try:
        payloads, node_idx, edge_idx = insertion_order(payloads, seed)
        report["insertion_order"] = {"seed": seed, "nodes": node_idx, "edges": edge_idx}
        report["sync"] = [
            {"batch": i, "status": (await handle_sync(TENANT, payloads[i])).get("status")} for i in node_idx + edge_idx
        ]

        # Content read-back (outside the engine), properties without '_' bookkeeping.
        clean = Cleaner()
        nodes, _, _ = await drv.execute_query("MATCH (n) RETURN labels(n) AS l, properties(n) AS p", database_=TENANT)
        edges, _, _ = await drv.execute_query(
            EDGE_QUERY,
            database_=TENANT,
        )
        read_nodes = sorted([{"labels": sorted(r["l"]), "props": clean(dict(r["p"]))} for r in nodes], key=canon)
        read_edges = sorted([edge_record(r, clean) for r in edges], key=canon)
        report["readback"] = readback_summary(read_nodes, read_edges, clean.excluded)
        report["row_containment_missing"] = containment_missing(read_nodes, read_edges)

        # Coordinates: served revision; a failure is recorded, never hidden.
        try:
            report["served"] = await handle_admin(TENANT, {"subaction": "get_domain", "domain_id": TENANT})
        except Exception as exc:
            report["served"] = {"error": repr(exc)}

        report["evaluation"] = await evaluate(handle_match)

        # Idempotence: replay every edge batch; the read-back must be identical.
        for i in edge_idx:
            await handle_sync(TENANT, payloads[i])
        edges2, _, _ = await drv.execute_query(EDGE_QUERY, database_=TENANT)
        again = sorted([edge_record(r, clean) for r in edges2], key=canon)
        report["idempotent_edges"] = {"equal": sha(again) == sha(read_edges), "count": [len(again), len(read_edges)]}
    finally:
        await life.shutdown()
        await drv.close()
    return report


if __name__ == "__main__":
    result = asyncio.run(main(int(sys.argv[2]) if len(sys.argv) > 2 else None))
    Path(sys.argv[1]).write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
