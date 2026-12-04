"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, l9-org, ceg-domain-neutral-dogfood, s2]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2: lower the S2c snapshot into the l9-org pack's native ``sync`` batches.

Pure and deterministic: the S2c extract (``lanes/S2/extract``) plus ``curated.yaml`` in, the
``{entity_type, batch}`` payloads and the expected stored content of every node and edge out.
Compiled facts are what the Topology packet asserts and the ontology can hold. Repository edges
to packages and work references have no label in the pack and are counted, not lowered. Curated
facts come from campaign records. ``python lower.py`` rewrites ``batches.jsonl`` and ``manifest.jsonl``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
EXTRACT = ROOT / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2/extract"
TENANT = "l9-org"
MAX_BATCH = 500  # engine/sync/generator.py MAX_RELATIONSHIP_BATCH
LEVEL_CONFIDENCE = {"high": 0.9, "medium": 0.6, "low": 0.3}  # Topology confidence level -> [0, 1]
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "objectives": ("Objective", "objective_id"),
    "repositories": ("Repository", "repository_id"),
    "capabilities": ("Capability", "capability_id"),
    "contracts": ("Contract", "contract_id"),
    "findings": ("Finding", "finding_id"),
    "decisions": ("Decision", "decision_id"),
    "interventions": ("Intervention", "intervention_id"),
}
EDGE_TYPES = {  # entity_type -> relationship type, sync order
    "provides": "PROVIDES",
    "declares": "DECLARES",
    "blocks": "BLOCKS",
    "concerns": "CONCERNS",
    "owned-by": "OWNED_BY",
    "resolves": "RESOLVES",
    "requires-decision": "REQUIRES_DECISION",
}
# Topology edge type -> (target id prefix, node type, edge type). Only relations the pack holds with
# the same meaning: Topology GOVERNED_BY (artifact governed by a contract) is not DECLARES (audit B2).
COMPILED_EDGE = {
    "EXPOSES": ("capability:", "capabilities", "provides"),
    "IMPLEMENTS": ("capability:", "capabilities", "provides"),
}
TEST_SEGMENTS = frozenset({"test", "tests"})


def is_test_path(path: str) -> bool:
    """A test file or fixture: evidence about the subject's tests, not the subject (S2c F4, audit B1)."""
    parts = path.split("/")
    return bool(TEST_SEGMENTS & set(parts[:-1])) or parts[-1].startswith("test_")


EDGE_INTERNAL = ("_tenant", "_subject_ref", "_object_ref", "_evidence_schema")


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def _repo(entity: str | None) -> str:
    assert entity, entity
    assert entity.startswith("repo:"), entity
    return entity.removeprefix("repo:")


def _edge_row(from_id: str, to_id: str, ref: str, *, source: str, conf: float, status: str, rev: str | None) -> dict:
    row = {"from_id": from_id, "to_id": to_id, "evidence_ref": ref, "source_ref": source, "confidence": conf}
    row |= {"assertion_status": status, "polarity": "positive"}
    return row | ({"source_revision": rev} if rev else {})


def lower(extract: Path = EXTRACT, curated_path: Path = HERE / "curated.yaml") -> tuple[list[dict], dict]:
    """Return ``(payloads, skipped)``: ordered ``{entity_type, batch}`` payloads and un-lowered edge counts."""
    manifest = _jsonl(extract / "MANIFEST.jsonl")[0]
    packet = manifest["source_packet"]["semantic_hash"]
    nodes: dict[str, dict[str, dict]] = {t: {} for t in NODE_TYPES}
    edges: dict[str, dict[str, dict]] = {t: {} for t in EDGE_TYPES}
    revisions: dict[str, str] = {}
    for rec in _jsonl(extract / "repository-records.jsonl"):
        rid, rev = _repo(rec["repository_id"]), rec["source_revision"]
        revisions[rid] = rev
        nodes["repositories"][rid] = {"repository_id": rid, "revision": rev, "source_class": "compiled"}
        nodes["repositories"][rid]["record_ref"] = f"s2c:repository-records#{rec['record_sha256']}"
    skipped: dict[str, int] = {}
    for rec in _jsonl(extract / "edge-records.jsonl"):
        kind, target = rec["edge_type"], rec["target_id"]
        prefix, node_type, edge_kind = COMPILED_EDGE.get(kind, ("", "", ""))
        if not prefix or not target.startswith(prefix):
            key = f"{kind}->{target.split(':', 1)[0]}"
            skipped[key] = skipped.get(key, 0) + 1
            continue
        sources = [s for s in rec["evidence_sources"] if not is_test_path(s["source_path"])]
        if not sources:
            key = f"{kind}->{target.split(':', 1)[0]} (test-only evidence)"
            skipped[key] = skipped.get(key, 0) + 1
            continue
        rid = _repo(rec["source_repository_id"])
        id_prop = NODE_TYPES[node_type][1]
        nodes[node_type].setdefault(
            target, {id_prop: target, "source_class": "compiled", "record_ref": f"s2c:edge-records#{rec['edge_id']}"}
        )
        src = sources[0]
        source = f"s2c:{packet}:{src['source_path']}:{src.get('line_number')}"
        conf = LEVEL_CONFIDENCE[rec["confidence"]["level"]]
        edges[edge_kind][rec["edge_id"]] = _edge_row(
            rid, target, rec["edge_id"], source=source, conf=conf, status="observed", rev=revisions[rid]
        )
    curated = yaml.safe_load(curated_path.read_text(encoding="utf-8"))
    root = curated["record_root"]
    for node_type, rows in curated["nodes"].items():
        id_prop = NODE_TYPES[node_type][1]
        for entry in rows:
            row = {**entry, "source_class": "curated", "record_ref": f"{root}/{entry['record_ref']}"}
            assert row[id_prop] not in nodes[node_type], row
            nodes[node_type][row[id_prop]] = row
    for edge_type, entries in curated["edges"].items():
        for entry in entries:
            for to_id in entry["to"]:
                ref = f"curated:{EDGE_TYPES[edge_type]}:{entry['from']}->{to_id}"
                row = _edge_row(
                    entry["from"],
                    to_id,
                    ref,
                    source=f"curated:{root}/{entry['record']}",
                    conf=1.0,
                    status="reported",
                    rev=None,
                )
                edges[edge_type][ref] = row
    payloads = []
    for entity_type, rows_by_id in [*nodes.items(), *edges.items()]:
        rows = [rows_by_id[key] for key in sorted(rows_by_id)]
        payloads += [
            {"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)
        ]
    return payloads, dict(sorted(skipped.items()))


def expected_content(payloads: list[dict]) -> dict[str, dict[str, str]]:
    """Expected stored content: node ``label|id`` and edge ``TYPE|from|to|evidence_ref`` -> property digest.

    Interventions sync also writes one ``ADVANCES`` taxonomy edge per row, with no properties.
    """
    nodes: dict[str, str] = {}
    edges: dict[str, str] = {}
    for payload in payloads:
        for row in payload["batch"]:
            if payload["entity_type"] in NODE_TYPES:
                label, id_prop = NODE_TYPES[payload["entity_type"]]
                nodes[f"{label}|{row[id_prop]}"] = sha256(canonical({**row, "_tenant": TENANT}))
                if payload["entity_type"] == "interventions":  # taxonomy edge: no properties, no evidence
                    edges[f"ADVANCES|{row[id_prop]}|{row['objective_id']}|None"] = sha256(canonical({}))
                continue
            stored = {k: v for k, v in row.items() if k not in ("from_id", "to_id")}
            stored |= {"_tenant": TENANT, "_subject_ref": row["from_id"], "_object_ref": row["to_id"]}
            stored["_evidence_schema"] = "ceg.relationship_evidence.v1"
            key = f"{EDGE_TYPES[payload['entity_type']]}|{row['from_id']}|{row['to_id']}|{row['evidence_ref']}"
            edges[key] = sha256(canonical(stored))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


def manifest_rows(payloads: list[dict], skipped: dict) -> list[dict]:
    source = _jsonl(EXTRACT / "MANIFEST.jsonl")[0]
    content = expected_content(payloads)
    counts: dict[str, int] = {}
    for key in [*content["nodes"], *content["edges"]]:
        counts[key.split("|", 1)[0]] = counts.get(key.split("|", 1)[0], 0) + 1
    head = {"schema": "ceg-dogfood.s2.lower/v1", "tenant": TENANT, "source_packet": source["source_packet"]}
    head |= {"source_extract_files": source["files"], "not_lowered": skipped, "counts": dict(sorted(counts.items()))}
    batches = [
        {"batch": i, "entity_type": p["entity_type"], "rows": len(p["batch"]), "sha256": sha256(canonical(p))}
        for i, p in enumerate(payloads)
    ]
    return [head, *batches, {"content": content}]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    meta = {"l9_schema": 1, "origin": "engine-specific", "engine": "graph", "layer": ["test"],
            "tags": ["test", "fixtures", "l9-org", "ceg-domain-neutral-dogfood", "s2"], "owner": "engine-team",
            "status": "active"}  # fmt: skip
    lines = [json.dumps({"_l9_meta": meta}), *(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    payloads, skipped = lower()
    write_jsonl(HERE / "batches.jsonl", payloads)
    write_jsonl(HERE / "manifest.jsonl", manifest_rows(payloads, skipped))


if __name__ == "__main__":
    main()
