"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, evidence, s2c]
owner: engine-team
status: active
--- /L9_META ---

Lane S2c: bounded, deterministic extract of a compiled Topology Packet.

Reads a Topology Packet bundle (``l9-topology compile-packet`` output) and writes
the CEG-plus-immediate-dependency repository records and edge records, with
their source hashes and per-record content digests.

Usage::

    python3 extract.py <topology-bundle-dir> <out-dir>

Bounding rules (lane decision, recorded in COMPILE-RECEIPT.md):

* Each output file is a JSON object with an ``_l9_meta`` header (C-18) and, for
  record files, a ``records`` list.
* Repository records: one per subject repository, every field kept except the
  ``artifact_ids`` list, which is replaced by its count and a digest.
* Edge records: every edge whose source or target belongs to a subject
  repository, except ``CONTAINS``. Each edge is kept whole and carries the
  source locations of its evidence (path, line, content hash, packet).
* ``CONTAINS`` edges (repository -> its own artifacts) are summarized per
  repository by count and digests.

Every kept record carries ``record_sha256``: the SHA-256 of the canonical JSON
(sorted keys, no whitespace, UTF-8) of the record exactly as it appears in the
packet, so each one can be checked against any recompiled packet.

The script reads only; it never writes inside the bundle. Same packet in,
byte-identical extract out.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SUBJECTS = (
    "repo:Quantum-L9/Cognitive.Engine.Graphs",
    "repo:Quantum-L9/Constellation.Gate",
    "repo:Quantum-L9/Enrichment.Inference.Engine",
    "repo:Quantum-L9/l9-constellation-topology",
    "repo:Quantum-L9/l9-meta-injector",
)
SUMMARIZED_EDGE_TYPE = "CONTAINS"
# C-18 header carried by every emitted file (docs/contracts/L9_META_HEADERS.md).
L9_META = {
    "l9_schema": 1,
    "origin": "engine-specific",
    "engine": "graph",
    "layer": ["docs"],
    "tags": ["campaign", "ceg-domain-neutral-dogfood", "evidence", "s2c"],
    "owner": "engine-team",
    "status": "active",
}


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def digest_ids(ids: list[str]) -> str:
    return sha256("\n".join(sorted(ids)).encode())


def load(bundle: Path, name: str) -> Any:
    return json.loads((bundle / "payload" / f"{name}.json").read_text(encoding="utf-8"))


def sorted_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: sorted_keys(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        return [sorted_keys(v) for v in value]
    return value


def write(path: Path, value: dict[str, Any]) -> str:
    # Body keys are sorted for determinism; the header keeps the C-18 schema field order.
    value = {"_l9_meta": L9_META, **sorted_keys(value)}
    data = json.dumps(value, indent=1, ensure_ascii=False).encode() + b"\n"
    path.write_bytes(data)
    return sha256(data)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        sys.stderr.write(__doc__ or "")
        return 2
    bundle, out = Path(argv[1]), Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)

    manifest_in = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    packet = json.loads((bundle / "packet.json").read_text(encoding="utf-8"))
    repositories = load(bundle, "repository-records")
    edges = load(bundle, "edge-records")
    artifacts = load(bundle, "artifact-records")
    evidence = {e["evidence_id"]: e for e in load(bundle, "evidence")}

    owner = {a["artifact_id"]: a["repository_id"] for a in artifacts}

    def repo_of(entity: str) -> str | None:
        return entity if entity.startswith("repo:") else owner.get(entity)

    repo_out = []
    for record in sorted(repositories, key=lambda r: r["repository_id"]):
        if record["repository_id"] not in SUBJECTS:
            continue
        kept = {k: v for k, v in record.items() if k != "artifact_ids"}
        kept["artifact_ids"] = {
            "count": len(record["artifact_ids"]),
            "sha256_sorted_newline_joined": digest_ids(record["artifact_ids"]),
        }
        kept["record_sha256"] = sha256(canonical(record))
        repo_out.append(kept)
    missing = sorted(set(SUBJECTS) - {r["repository_id"] for r in repo_out})
    if missing:
        sys.stderr.write(f"subject repositories absent from packet: {missing}\n")
        return 3

    edge_out = []
    contains: dict[str, dict[str, list[str]]] = {s: {"ids": [], "digests": []} for s in SUBJECTS}
    for edge in sorted(edges, key=lambda e: e["edge_id"]):
        touched = {repo_of(edge["source_id"]), repo_of(edge["target_id"])} & set(SUBJECTS)
        if not touched:
            continue
        record_digest = sha256(canonical(edge))
        if edge["edge_type"] == SUMMARIZED_EDGE_TYPE:
            for repo in touched:
                contains[repo]["ids"].append(edge["edge_id"])
                contains[repo]["digests"].append(record_digest)
            continue
        kept = dict(edge)
        kept["record_sha256"] = record_digest
        kept["source_repository_id"] = repo_of(edge["source_id"])
        kept["target_repository_id"] = repo_of(edge["target_id"])
        kept["evidence_sources"] = [
            evidence[ref]["source_ref"] if ref in evidence else {"evidence_id": ref, "unresolved": True}
            for ref in edge["evidence_refs"]
        ]
        edge_out.append(kept)

    contains_out = {
        repo: {
            "edge_type": SUMMARIZED_EDGE_TYPE,
            "count": len(v["ids"]),
            "edge_ids_sha256": digest_ids(v["ids"]),
            "record_sha256s_sha256": digest_ids(v["digests"]),
        }
        for repo, v in sorted(contains.items())
    }

    files = {
        "repository-records.json": write(out / "repository-records.json", {"records": repo_out}),
        "edge-records.json": write(out / "edge-records.json", {"records": edge_out}),
        "contains-summary.json": write(out / "contains-summary.json", contains_out),
    }
    manifest = {
        "schema": "ceg-dogfood.s2c.extract/v1",
        "source_packet": {
            "packet_id": packet["packet_id"],
            "semantic_hash": packet["semantic_hash"],
            "packet_type": manifest_in["packet_type"],
            "packet_version": manifest_in["packet_version"],
        },
        "source_payload_sha256": {
            name: sha256((bundle / "payload" / f"{name}.json").read_bytes())
            for name in ("repository-records", "edge-records", "artifact-records", "evidence")
        },
        "subjects": list(SUBJECTS),
        "canonicalization": "record_sha256 = sha256(json.dumps(record, sort_keys=True, "
        "separators=(',', ':'), ensure_ascii=False).encode())",
        "counts": {
            "repository_records": len(repo_out),
            "edge_records_kept": len(edge_out),
            "contains_edges_summarized": sum(v["count"] for v in contains_out.values()),
        },
        "records": {
            "repository": {r["repository_id"]: r["record_sha256"] for r in repo_out},
            "edge": {e["edge_id"]: e["record_sha256"] for e in edge_out},
        },
        "files": files,
    }
    write(out / "MANIFEST.json", manifest)
    sys.stdout.write(json.dumps(manifest["counts"]) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
