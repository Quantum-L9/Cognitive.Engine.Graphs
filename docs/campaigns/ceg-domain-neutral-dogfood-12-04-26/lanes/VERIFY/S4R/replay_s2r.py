"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, replay]
owner: engine-team
status: active
--- /L9_META ---

S4-R entry condition (S4R-PREREG §2): the verifier materializes the S2R snapshot at the repaired
CEG revision, replays it, and checks each repair's acceptance outcome before any arm runs.

It imports no lane helper. The inputs are S2R batches.jsonl and manifest.jsonl, plus the pack spec
at the runtime's pinned path. The engine entry points are the system under test. The run flag set
is the one recorded in protocol.jsonl. Every other flag keeps its default.

Usage, from the runtime (CEG at the GO sha), with Neo4j Enterprise reachable:
  L9_VERIFY_NEO4J_URI=bolt://localhost:17687 L9_VERIFY_NEO4J_PASSWORD=... \\
    uv run python <this file> <S2R dir> <pack spec> <out.json>
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

TENANT = "l9-org-r"
DIRECTIONS = ("executable_now", "strategic_unblock")
VOLATILE = ("query_id", "execution_time_ms")
FLAGS = (  # protocol.jsonl "run_flags": the S4 flags plus R1, R3 and R4
    "match_consumer_knownness_missing_evidence_enabled",
    "match_consumer_evidence_refs_enabled",
    "match_gate_exclusion_diagnostics_enabled",
    "match_consumer_weighted_contribution_enabled",
    "match_gate_blocking_nodes_enabled",
    "match_edge_evidence_refs_enabled",
    "match_dimension_evidence_edges_enabled",
    "match_evaluation_coordinates_enabled",
)
ID_PROPS = {
    "Objective": "objective_id",
    "Repository": "repository_id",
    "Capability": "capability_id",
    "Contract": "contract_id",
    "Finding": "finding_id",
    "Decision": "decision_id",
    "Intervention": "intervention_id",
}
REF = re.compile(r"^[a-z0-9_.-]+:[^\s]+$")


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[1:]]


def lowered_refs(payloads: list[dict[str, Any]]) -> set[str]:
    """Every namespaced ref the lowering wrote: edge evidence refs and node record refs."""
    refs: set[str] = set()
    for p in payloads:
        for row in p["batch"]:
            refs.update(v for k, v in row.items() if k.endswith("evidence_ref") and isinstance(v, str))
    return {r for r in refs if REF.match(r)}


async def read_back(drv: Any) -> dict[str, dict[str, str]]:
    nodes: dict[str, str] = {}
    recs, _, _ = await drv.execute_query("MATCH (n) RETURN labels(n) AS l, properties(n) AS p", database_=TENANT)
    for r in recs:
        (label,) = r["l"]
        p = dict(r["p"])
        nodes[f"{label}|{p[ID_PROPS[label]]}"] = sha(canonical(p))
    edges: dict[str, str] = {}
    recs, _, _ = await drv.execute_query(
        "MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, labels(a) AS al, properties(a) AS ap, "
        "labels(b) AS bl, properties(b) AS bp",
        database_=TENANT,
    )
    for r in recs:
        (fl,), (tl,) = r["al"], r["bl"]
        p = dict(r["p"])
        key = f"{r['t']}|{r['ap'][ID_PROPS[fl]]}|{r['bp'][ID_PROPS[tl]]}|{p.get('evidence_ref')}"
        edges[key] = sha(canonical(p))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


def rows(resp: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["candidate"]["intervention_id"]: r for r in resp["candidates"]}


def blocking(row: dict[str, Any]) -> list[str]:
    return sorted(
        n.get("node_id")
        for g in row.get("failed_gates") or []
        if isinstance(g, dict)
        for n in g.get("blocking_nodes") or []
    )


def acceptance(ev: dict[str, Any], again: dict[str, Any], refs: set[str]) -> dict[str, Any]:
    """Each repair's acceptance outcome (S4R-PREREG §2), observed, never assumed."""
    ex, su = rows(ev["executable_now"]), rows(ev["strategic_unblock"])
    r3 = []
    for d in DIRECTIONS:
        for cid, row in rows(ev[d]).items():
            if not row.get("eligible"):
                continue
            known = [k for k, v in (row.get("dimension_known") or {}).items() if v]
            cited = {
                c.get("feature_id"): c.get("evidence_refs") or []
                for c in row.get("feature_contributions") or []
                if isinstance(c, dict)
            }
            r3.append(
                {
                    "direction": d,
                    "candidate": cid,
                    "row_refs": row.get("evidence_refs") or [],
                    "known_dimensions": known,
                    "uncited": [k for k in known if not cited.get(k)],
                    "unresolved": sorted({r for k in known for r in cited.get(k, []) if r not in refs}),
                }
            )
    coords = {d: ev[d].get("evaluation") or {} for d in DIRECTIONS}
    return {
        "R1": {
            "C1_blocking_nodes": blocking(ex["C1"]),
            "C3_blocking_nodes": blocking(ex["C3"]),
            "met": "DQ-3" in blocking(ex["C1"]) and "DN-D1" in blocking(ex["C3"]),
        },
        "R2": {
            "C3_reach_known": su["C3"]["dimension_known"]["downstream_reach"],
            "met": su["C3"]["dimension_known"]["downstream_reach"] is False,
        },
        "R3": {
            "rows": r3,
            "met": bool(r3) and all(x["row_refs"] and not x["uncited"] and not x["unresolved"] for x in r3),
        },
        "R4": {
            "coordinates": coords,
            "weights_used": {d: (ev[d].get("scoring_meta") or {}).get("weights_used") for d in DIRECTIONS},
            "evaluation_id_deterministic": all(
                coords[d].get("evaluation_id")
                and coords[d].get("evaluation_id") == (again[d].get("evaluation") or {}).get("evaluation_id")
                for d in DIRECTIONS
            ),
            "rows_identical_on_repeat": all(ev[d]["candidates"] == again[d]["candidates"] for d in DIRECTIONS),
            "met": all(
                coords[d].get("served_revision")
                and coords[d].get("spec_digest")
                and (ev[d].get("scoring_meta") or {}).get("weights_used")
                for d in DIRECTIONS
            ),
        },
    }


async def evaluate() -> dict[str, Any]:
    from engine.handlers import handle_match

    out = {}
    for d in DIRECTIONS:
        resp = await handle_match(TENANT, {"query": {"objective_id": "OBJ-1"}, "match_direction": d, "top_n": 10})
        out[d] = {k: v for k, v in resp.items() if k not in VOLATILE}
    return out


def prepare(s2r: Path, spec: Path) -> tuple[list[Any], list[Any], dict[str, Any], Path]:
    """Inputs, their digests, and a domains root holding only the pack spec under its tenant."""
    payloads, manifest = jsonl(s2r / "batches.jsonl"), jsonl(s2r / "manifest.jsonl")
    raw = {name: (s2r / name).read_bytes() for name in ("batches.jsonl", "manifest.jsonl")}
    report: dict[str, Any] = {
        "inputs": {
            "batches_sha256": sha(raw["batches.jsonl"]),
            "manifest_sha256": sha(raw["manifest.jsonl"]),
            "spec_sha256": sha(spec.read_bytes()),
            "per_batch_match": all(
                m["sha256"] == sha(canonical(p)) for m, p in zip(manifest[1:-1], payloads, strict=True)
            ),
            "manifest_content_digest": sha(canonical(manifest[-1]["content"])),
        },
        "flags": list(FLAGS),
    }
    root = Path(tempfile.mkdtemp(prefix="s4r-root-"))
    (root / TENANT).mkdir()
    shutil.copy(spec, root / TENANT / "spec.yaml")
    return payloads, manifest, report, root


async def main(s2r: Path, spec: Path) -> dict[str, Any]:
    from neo4j import AsyncGraphDatabase

    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    payloads, manifest, report, root = prepare(s2r, spec)
    for k, v in {
        "neo4j_uri": os.environ["L9_VERIFY_NEO4J_URI"],
        "neo4j_username": "neo4j",
        "neo4j_password": os.environ["L9_VERIFY_NEO4J_PASSWORD"],
        "domains_root": root,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        **dict.fromkeys(FLAGS, True),
    }.items():
        setattr(settings, k, v)
    drv = AsyncGraphDatabase.driver(
        os.environ["L9_VERIFY_NEO4J_URI"], auth=("neo4j", os.environ["L9_VERIFY_NEO4J_PASSWORD"])
    )
    await drv.execute_query(f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", database_="system")
    get_state().reset()
    life = GraphLifecycle()
    await life.startup()
    try:
        report["sync"] = [(await handle_sync(TENANT, p)).get("status") for p in payloads]
        content = await read_back(drv)
        report["readback_equals_manifest"] = content == manifest[-1]["content"]
        report["readback_counts"] = [len(content["nodes"]), len(content["edges"])]
        replay = [await handle_sync(TENANT, p) for p in payloads]
        report["replay"] = {
            "created": sum(r.get("created_count", 0) for r in replay),
            "readback_unchanged": await read_back(drv) == content,
        }
        ev, again = await evaluate(), await evaluate()
        report["digests"] = {d: sha(canonical(ev[d])) for d in DIRECTIONS}
        report["acceptance"] = acceptance(ev, again, lowered_refs(payloads))
        report["responses"] = ev
    finally:
        await life.shutdown()
        await drv.close()
    return report


if __name__ == "__main__":
    result = asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
