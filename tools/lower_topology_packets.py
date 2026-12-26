#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [topology-packet, lowering, sync, l9-ops, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

Lower accepted Topology Packets into native ``sync`` batches for the ``l9-ops`` design pack.

L9-DOMAIN-OPERATIONALIZATION-01 slice 1. Pure and deterministic: accepted Topology Packet bundles
(packet type ``l9.topology`` 1.2.0, the directories ``topology_query.py bundle`` returns) plus the
publication that delivered each one in, ordered ``{entity_type, batch}`` payloads and a receipt out.
It sends nothing: the batches are what a caller hands to the engine's ``sync`` action.

    python tools/lower_topology_packets.py --index INDEX.jsonl --bundle-root DIR --out OUT_DIR

``INDEX.jsonl`` holds one JSON object per bundle (a line carrying only ``_l9_meta`` is skipped)::

    {"unit": "<owner>/<name>", "bundle": "<directory under --bundle-root>",
     "manifest_digest": "sha256:...",
     "publication": {"run_id": 123, "published_at": "2026-12-26T00:58:23Z", "oci_ref": "..."}}

Rules, each one tested in ``tests/unit/test_lower_topology_packets.py``:

* A bundle is read only when its ``manifest.json`` digest is the one its publication recorded, every
  payload file read has the hash the manifest lists, and the packet's own validation passed.
* Ids are the packet's own: ``repo:<owner>/<name>`` and ``capability:<kind>:<hash>``. No repository
  is named in this file; whatever the supplied packets describe is lowered.
* Lowered: one Repository per repository record, ``PROVIDES`` from ``EXPOSES`` / ``IMPLEMENTS`` edges
  that reach a capability, with that Capability, and ``DEPENDS_ON`` between repositories only where
  the packet carries a ``DEPENDS_ON`` edge whose target is a repository described by a supplied
  packet. An artifact's edge belongs to the repository that owns the artifact.
* Every edge row satisfies the relationship-evidence row contract
  (``engine/sync/generator.py`` ``_REQUIRED_ROW_KEYS``) and carries ``source_revision``, the git
  revision of the packet input the source repository was read at.
* ``evidence_ref`` is ``topology:<packet id>/<edge id>``. It names the packet because the generator
  refuses a reused ``evidence_ref`` whose evidence differs: an unchanged edge of a later revision is
  a new assertion, never a rewrite of the stored one.
* Observation time is the publishing run's time. A packet's ``created_at`` is fixed at the epoch
  and is never used; a publication time equal to it is refused.
* Everything not lowered is counted by kind, and lowered plus not-lowered edges equal the edges read.
* Absence is not retirement. A repository, capability or edge a packet no longer carries produces
  no row and no withdrawal here.

The mapping (``COMPILED_EDGE``, ``LEVEL_CONFIDENCE``, ``is_test_path``) is the one the frozen
CEG-DOMAIN-NEUTRAL-DOGFOOD S2 lowering used (``tests/fixtures/design_packs/l9-org/s2-snapshot/lower.py``),
restated here so that fixture stays untouched; the unit test pins the two as equal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

TENANT = "l9-ops"
SCHEMA = "l9-ops.topology-lower/v1"
PACKET_TYPE = "l9.topology"
PACKET_VERSION = "1.2.0"
MAX_BATCH = 500  # engine/sync/generator.py MAX_RELATIONSHIP_BATCH
MAX_EVIDENCE_REF = 256  # engine/sync/generator.py MAX_EVIDENCE_REF_LENGTH
MAX_SOURCE_REF = 512  # engine/sync/generator.py MAX_SOURCE_REF_LENGTH
EVIDENCE_SCHEMA = "ceg.relationship_evidence.v1"
LEVEL_CONFIDENCE = {"high": 0.9, "medium": 0.6, "low": 0.3}  # Topology confidence level -> [0, 1]
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "repositories": ("Repository", "repository_id"),
    "capabilities": ("Capability", "capability_id"),
}
EDGE_TYPES = {"provides": "PROVIDES", "depends-on": "DEPENDS_ON"}  # entity_type -> relationship type
# Topology edge type -> (target id prefix, node type, edge type), as the frozen S2 lowering.
COMPILED_EDGE = {
    "EXPOSES": ("capability:", "capabilities", "provides"),
    "IMPLEMENTS": ("capability:", "capabilities", "provides"),
}
DEPENDENCY_EDGE = "DEPENDS_ON"
REPOSITORY_PREFIX = "repo:"
TEST_SEGMENTS = frozenset({"test", "tests"})
READ_PAYLOADS = ("repository_records", "capability_records", "artifact_records", "edge_records", "evidence")
EPOCH = "1970-01-01T00:00:00Z"
NO_RETIREMENT = (
    "Absence is not retirement: a repository, capability or edge that a supplied packet does not carry "
    "produces no row and no withdrawal. This run emits no withdrawal rows."
)


class LoweringError(ValueError):
    """The supplied bundles or publications cannot be lowered as given."""


def is_test_path(path: str) -> bool:
    """A test file or fixture: evidence about the subject's tests, not the subject (S2c F4, audit B1)."""
    parts = path.split("/")
    return bool(TEST_SEGMENTS & set(parts[:-1])) or parts[-1].startswith("test_")


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Bundle:
    """One verified Topology Packet bundle and the publication that delivered it."""

    unit: str
    manifest_digest: str
    packet: dict[str, Any]
    publication: dict[str, Any]
    payloads: dict[str, Any]
    payload_counts: dict[str, int]
    payload_sha256: dict[str, str]

    @property
    def packet_id(self) -> str:
        return str(self.packet["packet_id"])


def _published_at(publication: dict[str, Any], created_at: Any, unit: str) -> str:
    value = publication.get("published_at")
    if not isinstance(value, str) or not value:
        raise LoweringError(f"{unit}: publication.published_at is required (the publishing run's time)")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise LoweringError(f"{unit}: publication.published_at is not ISO-8601: {value!r}") from exc
    if moment.tzinfo is None:
        raise LoweringError(f"{unit}: publication.published_at needs a UTC offset: {value!r}")
    if value in (created_at, EPOCH) or moment.timestamp() == 0:
        raise LoweringError(f"{unit}: publication.published_at is the packet's fixed created_at, not a publication")
    return value


def load_bundle(directory: Path, entry: dict[str, Any]) -> Bundle:
    """Read one bundle, refusing it unless it is the accepted packet its publication recorded."""
    unit = str(entry.get("unit", ""))
    publication = entry.get("publication")
    if not unit or not isinstance(publication, dict) or publication.get("run_id") in (None, ""):
        raise LoweringError(f"index entry needs unit and publication.run_id: {entry!r}")
    manifest_bytes = (directory / "manifest.json").read_bytes()
    if sha256(manifest_bytes) != entry.get("manifest_digest"):
        raise LoweringError(
            f"{unit}: manifest.json is {sha256(manifest_bytes)}, its publication recorded {entry.get('manifest_digest')}"
        )
    listed = {f["path"]: f["content_hash"] for f in json.loads(manifest_bytes)["files"]}

    def read(path: str) -> bytes:
        data = (directory / path).read_bytes()
        if listed.get(path) != sha256(data):
            raise LoweringError(f"{unit}: {path} is not the file its manifest lists")
        return data

    packet = json.loads(read("packet.json"))
    if packet.get("packet_type") != PACKET_TYPE or packet.get("packet_version") != PACKET_VERSION:
        raise LoweringError(f"{unit}: not an {PACKET_TYPE} {PACKET_VERSION} packet")
    if (packet.get("validation") or {}).get("status") != "passed":
        raise LoweringError(f"{unit}: the packet's validation did not pass, so it is not an accepted packet")
    published_at = _published_at(publication, packet.get("created_at"), unit)
    payloads: dict[str, Any] = {}
    counts: dict[str, int] = {}
    digests: dict[str, str] = {}
    for name, path in sorted(packet["payload_refs"].items()):
        data = read(path)
        if packet["payload_hashes"].get(name) != sha256(data):
            raise LoweringError(f"{unit}: payload {name} is not the one the packet names")
        records = json.loads(data)
        counts[name] = len(records)
        if name in READ_PAYLOADS:
            payloads[name], digests[name] = records, sha256(data)
    missing = sorted(set(READ_PAYLOADS) - set(payloads))
    if missing:
        raise LoweringError(f"{unit}: the packet carries no {missing} payload")
    kept = {"run_id": str(publication["run_id"]), "published_at": published_at}
    if publication.get("oci_ref"):
        kept["oci_ref"] = str(publication["oci_ref"])
    return Bundle(unit, str(entry["manifest_digest"]), packet, kept, payloads, counts, digests)


def read_index(index: Path, bundle_root: Path) -> list[Bundle]:
    bundles = []
    root = bundle_root.resolve()
    for line in index.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line) if line.strip() else {"_l9_meta": {}}
        if set(entry) == {"_l9_meta"}:
            continue
        directory = (root / str(entry.get("bundle", ""))).resolve()
        if not directory.is_relative_to(root) or not directory.is_dir():
            raise LoweringError(f"bundle must be a directory under --bundle-root: {entry.get('bundle')!r}")
        bundles.append(load_bundle(directory, entry))
    if not bundles:
        raise LoweringError(f"{index} names no bundle")
    return bundles


def _kind(entity: str) -> str:
    return entity.split(":", 1)[0]


def _provenance(bundle: Bundle) -> dict[str, str]:
    return {
        "packet_id": bundle.packet_id,
        "publication_run_id": bundle.publication["run_id"],
        "observed_at": bundle.publication["published_at"],
        "source_class": "compiled",
    }


def _capability_row(capability_id: str, record: dict[str, Any] | None, edge_id: str, bundle: Bundle) -> dict[str, Any]:
    row: dict[str, Any] = {"capability_id": capability_id}
    parts = capability_id.split(":")
    if len(parts) == 3 and parts[1]:
        row["capability_kind"] = parts[1]
    if record is None:  # the edge names a capability the packet has no record for: the id is all that is known
        return row | _provenance(bundle) | {"record_ref": f"topology:{bundle.packet_id}:edge-records#{edge_id}"}
    row |= {k: record[k] for k in ("name", "description") if isinstance(record.get(k), str) and record[k]}
    return (
        row
        | _provenance(bundle)
        | {"record_ref": f"topology:{bundle.packet_id}:capability-records#{sha256(canonical(record))}"}
    )


def _source_ref(bundle: Bundle, source: dict[str, Any]) -> str:
    line = source.get("line_number")
    return f"topology:{bundle.packet_id}:{source['source_path']}" + ("" if line is None else f":{line}")


class _Lowering:
    """Accumulates rows and the account of what was not lowered, over every supplied bundle."""

    def __init__(self, bundles: list[Bundle]) -> None:
        self.bundles = sorted(bundles, key=lambda b: (b.packet_id, b.unit))
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in NODE_TYPES}
        self.edges: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in EDGE_TYPES}
        self.skipped: dict[str, int] = {}
        self.edges_read = 0
        self.revisions: dict[str, str] = {}
        self.capabilities_without_provides = 0

    def skip(self, edge: dict[str, Any], reason: str = "") -> None:
        key = f"{edge['edge_type']} {_kind(edge['source_id'])}->{_kind(edge['target_id'])}"
        key += f" ({reason})" if reason else ""
        self.skipped[key] = self.skipped.get(key, 0) + 1

    def repositories(self) -> None:
        for bundle in self.bundles:
            inputs = {
                ref.get("subject_id"): ref.get("source_revision")
                for ref in bundle.packet["inputs"]["repository_model_packets"]
            }
            for record in bundle.payloads["repository_records"]:
                rid, revision = record["repository_id"], record.get("source_revision")
                if rid in self.revisions:
                    raise LoweringError(f"{rid} is described by more than one supplied packet; supply one")
                if not rid.startswith(REPOSITORY_PREFIX) or not revision or inputs.get(rid) != revision:
                    raise LoweringError(f"{bundle.unit}: {rid} has no source revision matching its packet input")
                self.revisions[rid] = revision
                ref = f"topology:{bundle.packet_id}:repository-records#{sha256(canonical(record))}"
                self.nodes["repositories"][rid] = (
                    {"repository_id": rid, "revision": revision} | _provenance(bundle) | {"record_ref": ref}
                )

    def edge_rows(self, bundle: Bundle) -> None:
        owner = {a["artifact_id"]: a["repository_id"] for a in bundle.payloads["artifact_records"]}
        evidence = {e["evidence_id"]: e for e in bundle.payloads["evidence"]}
        records = {c["capability_id"]: c for c in bundle.payloads["capability_records"]}
        provided: set[str] = set()
        for edge in sorted(bundle.payloads["edge_records"], key=lambda e: e["edge_id"]):
            self.edges_read += 1
            kind, target = edge["edge_type"], edge["target_id"]
            prefix, _, edge_kind = COMPILED_EDGE.get(kind, ("", "", ""))
            if kind == DEPENDENCY_EDGE and target.startswith(REPOSITORY_PREFIX):
                prefix, edge_kind = REPOSITORY_PREFIX, "depends-on"
            if not prefix or not target.startswith(prefix):
                self.skip(edge)
                continue
            source_id = edge["source_id"]
            repository = source_id if source_id.startswith(REPOSITORY_PREFIX) else owner.get(source_id)
            row = self._edge_row(bundle, edge, repository or "", evidence, edge_kind)
            if row is None:
                continue
            if edge_kind == "provides":
                provided.add(target)
                self.nodes["capabilities"].setdefault(
                    target, _capability_row(target, records.get(target), edge["edge_id"], bundle)
                )
            self.edges[edge_kind][row["evidence_ref"]] = row
        self.capabilities_without_provides += len(set(records) - provided)

    def _edge_row(
        self, bundle: Bundle, edge: dict[str, Any], repository: str, evidence: dict[str, Any], edge_kind: str
    ) -> dict[str, Any] | None:
        target = edge["target_id"]
        confidence = edge.get("confidence") or {}
        sources = [evidence[ref]["source_ref"] for ref in edge["evidence_refs"] if ref in evidence]
        cited = [s for s in sources if s.get("source_path") and not is_test_path(s["source_path"])]
        reason = ""
        if repository not in self.revisions:
            reason = "source repository not described by a supplied packet"
        elif edge_kind == "depends-on" and target not in self.revisions:
            reason = "target repository not described by a supplied packet"
        elif edge_kind == "depends-on" and target == repository:
            reason = "self dependency"
        elif confidence.get("conflict_status") != "none":
            reason = "conflicting evidence"
        elif confidence.get("level") not in LEVEL_CONFIDENCE:
            reason = "unmapped confidence level"
        elif not sources:
            reason = "no resolvable evidence"
        elif not cited:
            reason = "test-only evidence"
        if reason:
            self.skip(edge, reason)
            return None
        evidence_ref = f"topology:{bundle.packet_id}/{edge['edge_id']}"
        source_ref = _source_ref(bundle, cited[0])
        if len(evidence_ref) > MAX_EVIDENCE_REF or len(source_ref) > MAX_SOURCE_REF:
            self.skip(edge, "reference longer than the row contract allows")
            return None
        inferred = (edge.get("properties") or {}).get("basis") == "inferred"
        return {
            "from_id": repository,
            "to_id": target,
            "evidence_ref": evidence_ref,
            "source_ref": source_ref,
            "confidence": LEVEL_CONFIDENCE[confidence["level"]],
            "assertion_status": "inferred" if inferred else "observed",
            "polarity": "positive",
            "source_revision": self.revisions[repository],
        }

    def payloads(self) -> list[dict[str, Any]]:
        out = []
        for entity_type, rows_by_id in [*self.nodes.items(), *self.edges.items()]:
            rows = [rows_by_id[key] for key in sorted(rows_by_id)]
            out += [
                {"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)
            ]
        return out


def lower(bundles: list[Bundle]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return ``(payloads, account)``: ordered ``{entity_type, batch}`` payloads and what was not lowered."""
    work = _Lowering(bundles)
    work.repositories()
    for bundle in work.bundles:
        work.edge_rows(bundle)
    payloads = work.payloads()
    lowered = {t: len(rows) for t, rows in work.edges.items()}
    kinds: dict[str, int] = {}
    for bundle in work.bundles:
        for name, count in bundle.payload_counts.items():
            if name not in ("repository_records", "edge_records", "capability_records"):
                kinds[name] = kinds.get(name, 0) + count
    account = {
        "edges_read": work.edges_read,
        "edges_lowered": lowered,
        "edges_not_lowered": dict(sorted(work.skipped.items())),
        "capability_records_without_a_lowered_provides": work.capabilities_without_provides,
        "payload_records_not_lowered": dict(sorted(kinds.items())),
    }
    if sum(lowered.values()) + sum(work.skipped.values()) != work.edges_read:
        raise LoweringError("edge accounting does not balance")  # every edge read is lowered or counted
    return payloads, account


def expected_content(payloads: list[dict[str, Any]], tenant: str = TENANT) -> dict[str, dict[str, str]]:
    """Expected stored content: node ``label|id`` and edge ``TYPE|from|to|evidence_ref`` -> property digest."""
    nodes: dict[str, str] = {}
    edges: dict[str, str] = {}
    for payload in payloads:
        for row in payload["batch"]:
            if payload["entity_type"] in NODE_TYPES:
                label, id_prop = NODE_TYPES[payload["entity_type"]]
                nodes[f"{label}|{row[id_prop]}"] = sha256(canonical({**row, "_tenant": tenant}))
                continue
            stored = {k: v for k, v in row.items() if k not in ("from_id", "to_id")}
            stored |= {"_tenant": tenant, "_subject_ref": row["from_id"], "_object_ref": row["to_id"]}
            stored["_evidence_schema"] = EVIDENCE_SCHEMA
            key = f"{EDGE_TYPES[payload['entity_type']]}|{row['from_id']}|{row['to_id']}|{row['evidence_ref']}"
            edges[key] = sha256(canonical(stored))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


def manifest_rows(bundles: list[Bundle], payloads: list[dict[str, Any]], account: dict[str, Any]) -> list[dict]:
    """The receipt: header (inputs, counts, what was not lowered), one digest per batch, stored content."""
    content = expected_content(payloads)
    counts: dict[str, int] = {}
    for key in [*content["nodes"], *content["edges"]]:
        counts[key.split("|", 1)[0]] = counts.get(key.split("|", 1)[0], 0) + 1
    inputs = [
        {
            "unit": b.unit,
            "manifest_digest": b.manifest_digest,
            "packet_id": b.packet_id,
            "packet_type": b.packet["packet_type"],
            "packet_version": b.packet["packet_version"],
            "semantic_hash": b.packet["semantic_hash"],
            "artifact_hash": b.packet["artifact_hash"],
            "producer": b.packet["producer"],
            "publication": b.publication,
            "repositories": sorted(
                ({"repository_id": r["repository_id"], "source_revision": r["source_revision"]}
                 for r in b.payloads["repository_records"]),
                key=lambda r: r["repository_id"],
            ),
            "payload_sha256": b.payload_sha256,
        }
        for b in sorted(bundles, key=lambda b: (b.unit, b.packet_id))
    ]  # fmt: skip
    head = {
        "schema": SCHEMA,
        "tenant": TENANT,
        "inputs": inputs,
        "counts": dict(sorted(counts.items())),
        "not_lowered": account,
        "withdrawals_emitted": 0,
        "retirement": NO_RETIREMENT,
        "evidence_ref_rule": "topology:<packet id>/<edge id>",
        "observation_time": "publication.published_at (the publishing run); packet created_at is never used",
    }
    batches = [
        {"batch": i, "entity_type": p["entity_type"], "rows": len(p["batch"]), "sha256": sha256(canonical(p))}
        for i, p in enumerate(payloads)
    ]
    return [head, *batches, {"content": content, "content_sha256": sha256(canonical(content))}]


def render_receipt(rows: list[dict]) -> str:
    """The receipt as Markdown, derived only from the manifest rows."""
    head, tail = rows[0], rows[-1]
    account = head["not_lowered"]
    lines = [
        "<!-- L9_META",
        "l9_schema: 1",
        "origin: engine-specific",
        "engine: graph",
        "layer: [docs]",
        "tags: [campaign, l9-domain-operationalization-01, evidence, slice-1]",
        "owner: engine-team",
        "status: active",
        "/L9_META -->",
        "",
        "# Lowering receipt: accepted Topology Packets to `l9-ops` sync batches",
        "",
        "Generated by `tools/lower_topology_packets.py` from `manifest.jsonl`. Do not edit by hand.",
        "",
        f"- Stored content digest: `{tail['content_sha256']}`",
        f"- Withdrawals emitted: {head['withdrawals_emitted']}. {head['retirement']}",
        f"- Observation time: {head['observation_time']}.",
        f"- `evidence_ref`: `{head['evidence_ref_rule']}`.",
        "",
        "## Inputs",
        "",
        "| Unit | Repository | Source revision | Packet | Bundle manifest | Publishing run | Published at |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in head["inputs"]:
        pub = item["publication"]
        lines += [
            f"| {item['unit']} | `{repo['repository_id']}` | `{repo['source_revision']}` | `{item['packet_id']}` "
            f"| `{item['manifest_digest']}` | {pub['run_id']} | {pub['published_at']} |"
            for repo in item["repositories"]
        ]
    lines += ["", "## Lowered", "", "| Stored | Count |", "|---|---|"]
    lines += [f"| {label} | {count} |" for label, count in head["counts"].items()]
    lines += ["", "## Not lowered", "", f"Edges read: {account['edges_read']}. Lowered: "]
    lines[-1] += ", ".join(f"{count} {kind}" for kind, count in sorted(account["edges_lowered"].items())) + "."
    lines += ["", "| Edge kind (reason) | Count |", "|---|---|"]
    lines += [f"| {kind} | {count} |" for kind, count in account["edges_not_lowered"].items()]
    lines += [
        "",
        (
            "Capability records with no lowered `PROVIDES` edge (no Capability row): "
            f"{account['capability_records_without_a_lowered_provides']}."
        ),
        "",
        "| Packet payload never lowered | Records |",
        "|---|---|",
    ]
    lines += [f"| {name} | {count} |" for name, count in account["payload_records_not_lowered"].items()]
    return "\n".join(lines) + "\n"


def write_jsonl(path: Path, rows: list[dict]) -> None:
    meta = {"l9_schema": 1, "origin": "engine-specific", "engine": "graph", "layer": ["docs"],
            "tags": ["campaign", "l9-domain-operationalization-01", "evidence", "slice-1"], "owner": "engine-team",
            "status": "active"}  # fmt: skip
    lines = [json.dumps({"_l9_meta": meta}), *(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower accepted Topology Packets into l9-ops sync batches")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one bundle and its publication per line")
    parser.add_argument("--bundle-root", type=Path, required=True, help="Directory the index's bundle paths are under")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl, manifest.jsonl, receipt")
    args = parser.parse_args(argv)
    try:
        bundles = read_index(args.index, args.bundle_root)
        payloads, account = lower(bundles)
    except (LoweringError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    rows = manifest_rows(bundles, payloads, account)
    args.out.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out / "batches.jsonl", payloads)
    write_jsonl(args.out / "manifest.jsonl", rows)
    (args.out / "LOWER-RECEIPT.md").write_text(render_receipt(rows), encoding="utf-8")
    print(json.dumps({"counts": rows[0]["counts"], "content_sha256": rows[-1]["content_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
