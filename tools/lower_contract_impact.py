#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [semantic-compiler, contract-impact, lowering, sync, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Lower the dependency records of the Semantic Compiler into ``sync`` batches: which compiled package uses which contract
of which other package, at which digest, and when that was published.

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND-1. Offline and deterministic: files in, ordered
``{entity_type, batch}`` payloads and an account out. It sends nothing.

    python tools/lower_contract_impact.py --index INDEX.jsonl --root DIR --out OUT_DIR

``INDEX.jsonl`` holds one JSON object per document (a line carrying only ``_l9_meta`` is skipped)::

    {"schema": "<one of READERS>", "path": "<file under --root>", "digest": "sha256:...",
     "publication": {"run_id": "...", "published_at": "2026-12-31T00:00:00Z", "source_revision": "<optional>"}}

Rules, each one tested in ``tests/unit/test_lower_contract_impact.py``:

* The producers decide. A record of ``consumed_packages`` says that one compiled package consumes another by named
  contracts, at a manifest digest. This file joins such records by that digest and by nothing else: it resolves no
  requirement, reads no source text and compares no names. A contract is its exact reference, so two versions are two.
* A document is read only when its schema is known and its digest, taken as its producer takes it, is the one the
  index states. Anything else is refused by name and nothing is written.
* The producers state no time. The publication's time orders two compilations of a product, so a late rebuild of old
  source counts as newer. The source revision, where it is stated, is shown beside that time; it orders nothing.
* Every stored node is immutable: what can change between two compilations is a new node. Load order therefore
  cannot matter, and an older compilation cannot replace a newer one. Which compilation is current is read
  from the stored observations of the product.
* Nothing is retired. A required product whose package was not given leaves no record, so a missing record is unknown.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.lower_topology_packets import MAX_BATCH, canonical, sha256, write_jsonl
from tools.path_policy import (
    PathPolicyError,
    resolve_existing_file_under_root,
    resolve_root,
    resolve_under_root,
)

TENANT = "l9-contract-impact"
SCHEMA = "l9-contract-impact.lower/v1"
EVIDENCE_TAG = "dix-fnd"
PACKAGE = "l9.semantic-compiler.package-artifact-manifest/v1"
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "compiled-products": ("CompiledProduct", "product_id"),
    "semantic-contracts": ("SemanticContract", "contract_id"),
    "compiled-packages": ("CompiledPackage", "manifest_digest"),
    "compilation-observations": ("CompilationObservation", "observation_id"),
}
EDGE_TYPES = {  # entity_type -> relationship type
    "observation-of": "OBSERVATION_OF",
    "compiled-to": "COMPILED_TO",
    "bound-to": "BOUND_TO",
    "uses-contract": "USES_CONTRACT",
    "offers-contract": "OFFERS_CONTRACT",
}
# The row contract asks for a number. The digest was checked, so the document says this; it is not a likelihood.
ATTESTED = 1.0
LIMITS = (
    (
        "The producers state no build time. The newest observation is the one published last, so a late rebuild of old "
        "source counts as newer. source_revisions shows the revision where a document or its publication states it."
    ),
    "A record names direct packages only. The next layer is known only where that package's own manifest was supplied.",
    (
        "A required product whose package was not given to the compiler has no record, and the package manifest does not "
        "say so. Whether a compilation has such a requirement is unknown."
    ),
    (
        "The compiler accepts two providers of one contract and one shared package at two digests. Every record is kept as "
        "stated; neither case is resolved or pointed out here."
    ),
    "node-build, implementation-build and repo-contracts take no consumed packages, so their products state none.",
    "Compiler records do not cover version pins, workflows, templates or copied files that refer to a contract.",
)
OUTSIDE = (
    "Only the compilations under covers were read. A product outside them is not observed; that does not say that "
    "the change leaves it unaffected."
)


class ImpactError(ValueError):
    """The supplied documents cannot be lowered as given."""


@dataclass(frozen=True)
class Document:
    """One verified input file and the publication that delivered it."""

    schema: str
    path: str
    digest: str
    body: dict[str, Any]
    run_id: str
    published_at: str
    source_revision: str = ""

    @property
    def ref(self) -> str:
        return f"{_KIND[self.schema]}:{self.digest}"


# ── Reading ──────────────────────────────────────────────────────────────────


def _without(body: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k not in keys}


def _package_digest(body: dict[str, Any], _raw: bytes) -> list[str]:
    emission = body["emission"]
    if emission["record_digest"] != sha256(canonical(_without(emission, "record_digest"))):
        return ["emission.record_digest does not verify"]
    return [sha256(canonical(body))]


# Schema -> (how its text is parsed, every digest that must be the one the index states). Each rule is its producer's.
READERS: dict[str, tuple[Callable[[bytes], Any], Callable[[dict[str, Any], bytes], list[str]]]] = {
    PACKAGE: (yaml.safe_load, _package_digest),
}
_KIND = {
    PACKAGE: "package-manifest",
}


def _published(publication: Any, name: str) -> tuple[str, str]:
    """``(run_id, UTC time)`` of the publication, in one spelling per moment."""
    if not isinstance(publication, dict) or publication.get("run_id") in (None, ""):
        raise ImpactError(f"{name}: publication.run_id is required")
    value = publication.get("published_at")
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise ImpactError(f"{name}: publication.published_at is not ISO-8601: {value!r}") from exc
    if moment.tzinfo is None:
        raise ImpactError(f"{name}: publication.published_at needs a UTC offset: {value!r}")
    return str(publication["run_id"]), moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_document(root: Path, entry: dict[str, Any]) -> Document:
    """Read one file, refusing it unless its schema is known and its digest is the one the index states."""
    name, schema, stated = str(entry.get("path")), entry.get("schema"), entry.get("digest")
    if not isinstance(schema, str) or schema not in READERS:
        raise ImpactError(f"{name}: unknown schema {schema!r}; known are {sorted(READERS)}")
    raw = resolve_existing_file_under_root(name, root, option="path").read_bytes()
    parse, digests = READERS[schema]
    try:
        body = parse(raw)
        if not isinstance(body, dict) or body.get("schema") != schema:
            found = body.get("schema") if isinstance(body, dict) else type(body).__name__
            raise ImpactError(f"{name}: the index says {schema}, the file says {found!r}")
        computed = digests(body, raw)
    except (yaml.YAMLError, UnicodeDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise ImpactError(f"{name}: not a readable {schema}: {type(exc).__name__} {exc}") from exc
    if not isinstance(stated, str) or set(computed) != {stated}:
        raise ImpactError(f"{name}: digest does not verify: the index states {stated}, the file gives {computed}")
    run_id, published_at = _published(entry.get("publication"), name)
    revision = str(entry["publication"].get("source_revision") or "")
    return Document(schema, name, stated, body, run_id, published_at, revision)


def read_index(index: Path, root: Path) -> list[Document]:
    entries = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines() if line.strip()]
    documents = [load_document(root, entry) for entry in entries if set(entry) != {"_l9_meta"}]
    if not documents:
        raise ImpactError(f"{index} names no document")
    return documents


# ── What the documents state ─────────────────────────────────────────────────


@dataclass(frozen=True, order=True)
class Contract:
    """A contract by its exact reference. ``digest`` is stated for a behavior contract only."""

    ref: str
    kind: str  # "surface" or "behavior", as the record names it
    digest: str = ""


@dataclass(frozen=True, order=True)
class Record:
    """One ``consumed_packages`` record: a package, at a digest, and the contracts it is used by."""

    product: str
    manifest_digest: str
    capabilities: tuple[tuple[str, tuple[Contract, ...]], ...]

    @property
    def contracts(self) -> list[Contract]:
        return sorted({c for _, contracts in self.capabilities for c in contracts})


@dataclass
class Compiled:
    """What one package manifest states."""

    product: str
    records: tuple[Record, ...]
    offers: tuple[Contract, ...]
    properties: dict[str, Any]


def _contracts(surface: dict[str, Any]) -> tuple[Contract, ...]:
    behavior = surface.get("behavior_contract_ref")
    named = [Contract(surface["contract_ref"], "surface")]
    if behavior:
        named.append(Contract(behavior, "behavior", surface.get("behavior_contract_digest") or ""))
    return tuple(named)


def _records(stated: list[dict[str, Any]] | None) -> tuple[Record, ...]:
    return tuple(
        sorted(
            Record(
                record["product_ref"],
                record["manifest_digest"],
                tuple(
                    (c["capability_ref"], tuple(sorted(x for s in c["surfaces"] for x in _contracts(s))))
                    for c in record["capabilities"]
                ),
            )
            for record in stated or []
        )
    )


def _identity(value: Any) -> str:
    """A key that follows from *value*: its digest without the algorithm's name."""
    return sha256(canonical(value)).partition(":")[2]


def _revisions(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    """The source revisions stated for each observation, by its id."""
    found: dict[str, set[str]] = {}
    for edge in edges:
        found.setdefault(edge["from_id"], set()).update({edge["source_revision"]} if "source_revision" in edge else ())
    return {key: sorted(value) for key, value in found.items()}


def _set(value: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in value.items() if v not in (None, "")}


def _source(document: Document, pointer: str) -> str:
    return f"{document.schema}@{document.digest}#{pointer}"


class _Lowering:
    """Accumulates rows, and the account of what the documents leave unknown."""

    def __init__(self, documents: list[Document]) -> None:
        self.documents = sorted(documents, key=lambda d: (d.digest, d.published_at, d.run_id, d.source_revision))
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in NODE_TYPES}
        self.edges: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in EDGE_TYPES}
        self.compiled: dict[str, Compiled] = {}

    # rows ---------------------------------------------------------------------

    def node(self, entity_type: str, row: dict[str, Any]) -> str:
        """Store a node. Its properties follow from its id, so two statements of one never differ, only add."""
        key = str(row[NODE_TYPES[entity_type][1]])
        stored = self.nodes[entity_type].setdefault(key, {})
        differs = sorted(k for k in stored.keys() & row.keys() if stored[k] != row[k])
        if differs:
            raise ImpactError(f"{entity_type} {key}: two documents state a different {differs}")
        stored.update(row)
        return key

    def edge(
        self,
        entity_type: str,
        ends: tuple[str, str],
        document: Document,
        pointer: str,
        *,
        revision: str = "",
    ) -> None:
        """Store an edge. *revision* belongs to one publication, so only an edge of an observation may carry it."""
        identity = _identity([entity_type, *ends, pointer])
        row = {
            "from_id": ends[0],
            "to_id": ends[1],
            "evidence_ref": f"{document.ref}/{entity_type}/{identity}",
            "source_ref": _source(document, pointer),
            "confidence": ATTESTED,
            "assertion_status": "observed",
            "polarity": "positive",
        }
        row |= _set({"source_revision": revision})
        if self.edges[entity_type].setdefault(row["evidence_ref"], row) != row:
            raise ImpactError(f"{document.path}: one publication names two source revisions for {document.digest}")

    # reading the documents ----------------------------------------------------

    def collect(self) -> None:
        for document in self.documents:
            body = document.body
            try:
                emission = body["emission"]
                surfaces = emission.get("public_programmatic_surfaces") or []
                self.compiled[document.digest] = Compiled(
                    body["product_ref"],
                    _records(body.get("consumed_packages")),
                    tuple(sorted({c for s in surfaces for c in _contracts(s)})),
                    _set(
                        {
                            "authority_revision": body["authority_revision"],
                            "target_binding": body["target_binding"],
                            "binding_admission": body["binding_admission"],
                            "compiler_version": emission.get("compiler_version"),
                        }
                    ),
                )
            except (KeyError, TypeError, AttributeError) as exc:
                raise ImpactError(f"{document.path}: not a complete {document.schema}: {exc!r}") from exc

    # facts of the packages ----------------------------------------------------

    def packages(self) -> None:
        for digest, compiled in sorted(self.compiled.items()):
            self._package_node(compiled.product, digest, compiled.properties)
            for record in compiled.records:
                self._package_node(record.product, record.manifest_digest, {})
        for document in self.documents:
            compiled = self.compiled[document.digest]
            self._bindings(document, compiled)
            self._offers(document, compiled)

    def _bindings(self, document: Document, compiled: Compiled) -> None:
        for record in compiled.records:
            pointer = f"consumed_packages/{record.product}"
            self.edge("bound-to", (document.digest, record.manifest_digest), document, pointer)
            for contract in record.contracts:
                self.node("semantic-contracts", {"contract_id": contract.ref})
                self.edge("uses-contract", (document.digest, contract.ref), document, f"{pointer}/{contract.kind}")

    def _offers(self, document: Document, compiled: Compiled) -> None:
        for contract in compiled.offers:
            self.node("semantic-contracts", {"contract_id": contract.ref})
            pointer = f"emission/public_programmatic_surfaces/{contract.kind}"
            self.edge("offers-contract", (document.digest, contract.ref), document, pointer)

    def _package_node(self, product: str, digest: str, properties: dict[str, Any]) -> None:
        self.node("compiled-products", {"product_id": product})
        self.node("compiled-packages", {"manifest_digest": digest, "product_id": product, **properties})

    # observations -------------------------------------------------------------

    def observations(self) -> None:
        moments: dict[tuple[str, str], str] = {}
        for document in self.documents:
            digest = document.digest
            compiled = self.compiled[digest]
            if moments.setdefault((compiled.product, document.published_at), digest) != digest:
                raise ImpactError(
                    f"{document.path}: two compilations of {compiled.product} are published at "
                    f"{document.published_at}, so which is newer is not stated"
                )
            stated = [compiled.product, digest, document.run_id, document.published_at]
            observation = {
                "observation_id": "observation:" + _identity(stated),
                "product_id": compiled.product,
                "manifest_digest": digest,
                "publication_run_id": document.run_id,
                "observed_at": document.published_at,
                "observed_epoch": int(datetime.fromisoformat(document.published_at).timestamp()),
            }
            identity = self.node("compilation-observations", observation)
            of = (identity, compiled.product)
            self.edge("observation-of", of, document, "product_ref", revision=document.source_revision)
            self.edge("compiled-to", (identity, digest), document, "manifest_digest")

    # what stays unknown --------------------------------------------------------

    def coverage(self) -> list[dict[str, Any]]:
        """Each compilation that was read, in the order of its publication."""
        out = []
        revisions = _revisions(list(self.edges["observation-of"].values()))
        for observation in sorted(
            self.nodes["compilation-observations"].values(),
            key=lambda o: (o["product_id"], o["observed_epoch"], o["observation_id"]),
        ):
            out.append(
                {k: observation[k] for k in ("product_id", "manifest_digest", "observed_at", "publication_run_id")}
                | {
                    "source_revisions": revisions.get(observation["observation_id"], []),
                }
            )
        return out

    def payloads(self) -> list[dict[str, Any]]:
        out = []
        for entity_type, rows in [*self.nodes.items(), *self.edges.items()]:
            ordered = [rows[key] for key in sorted(rows)]
            out += [
                {"entity_type": entity_type, "batch": ordered[i : i + MAX_BATCH]}
                for i in range(0, len(ordered), MAX_BATCH)
            ]
        return out


def lower(documents: list[Document]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return ``(payloads, account)``: ordered ``{entity_type, batch}`` payloads and what they cover and leave open."""
    work = _Lowering(documents)
    work.collect()
    work.packages()
    work.observations()
    payloads = work.payloads()
    names = {t: label for t, (label, _) in NODE_TYPES.items()} | EDGE_TYPES
    counts: dict[str, int] = {}
    for payload in payloads:
        name = names[payload["entity_type"]]
        counts[name] = counts.get(name, 0) + len(payload["batch"])
    inputs = {
        (d.ref, d.published_at, d.run_id): {
            "schema": d.schema,
            "digest": d.digest,
            "run_id": d.run_id,
            "published_at": d.published_at,
        }
        for d in work.documents
    }
    account = {
        "schema": SCHEMA,
        "tenant": TENANT,
        "inputs": [inputs[key] for key in sorted(inputs)],
        "counts": dict(sorted(counts.items())),
        "covers": work.coverage(),
        "limits": list(LIMITS),
        "outside": OUTSIDE,
        "retirement": "Nothing is withdrawn. A missing record is unknown, never an end.",
        "content_sha256": sha256(canonical(payloads)),
    }
    return payloads, account


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower compiler dependency records")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one document per line")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl and account.jsonl")
    parser.add_argument("--root", default=".", help="Every path must stay under it (default: working directory)")
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
        documents = read_index(resolve_existing_file_under_root(args.index, root, option="--index"), root)
        payloads, account = lower(documents)
    except (ImpactError, PathPolicyError, OSError, json.JSONDecodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    write_jsonl(out / "batches.jsonl", payloads, EVIDENCE_TAG)
    write_jsonl(out / "account.jsonl", [account], EVIDENCE_TAG)
    print(json.dumps({"counts": account["counts"], "content_sha256": account["content_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
