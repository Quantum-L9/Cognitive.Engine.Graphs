#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [semantic-compiler, conformance, contract-impact, lowering, sync, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Lower the dependency records of the Semantic Compiler, and conformance receipts, into native ``sync`` batches that
answer: which products does a change to this contract touch, by which path, and how well is each link supported?

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lanes DIX-FND-1 to DIX-FND-3. Offline and deterministic: files in, ordered
``{entity_type, batch}`` payloads and an account out. It sends nothing.

    python tools/lower_contract_impact.py --index INDEX.jsonl --root DIR --out OUT_DIR [--contract REF ...]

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
  cannot matter, and an older compilation cannot replace a newer one. Which statement is current is read from the
  stored observations of the product.
* Nothing is retired. A required product whose package was not given leaves no record, so a missing record is unknown.
* A receipt is evidence about one exact subject. Its grade is kept as stated and it adds no dependency.
* An unmet requirement of a product manifest is shown in the account and the answer. It is never a stored link, and it
  names a capability and a contract, never the product that might provide them.
* A node manifest states what the node offers, and not what it was built against. That is in the product manifest
  whose digest the node manifest names, so a node has links only when that very product manifest was supplied and
  carries the records. Otherwise the answer says that its dependencies were not read, never that it has none.
* A relation between products that a product manifest declares is shown with its consumer and contract. It is a
  declaration and carries no digest, so it is never a stored link.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
NODE = "l9.semantic-compiler.node-artifact-manifest/v1"
PRODUCT = "l9.product-manifest/v1"
CLOSURE = "l9.conformance-closure/v3"
RECEIPTS = tuple(f"l9-conformance/conformance-receipt@{n}" for n in range(1, 6))
RECEIPT_IDENTITY = "l9-conformance/receipt:"
CANONICAL_GRADE = "canonical"
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "compiled-products": ("CompiledProduct", "product_id"),
    "semantic-contracts": ("SemanticContract", "contract_id"),
    "compiled-packages": ("CompiledPackage", "manifest_digest"),
    "compilation-observations": ("CompilationObservation", "observation_id"),
    "dependence-statements": ("DependenceStatement", "statement_id"),
    "conformance-receipts": ("ConformanceReceipt", "receipt_id"),
}
EDGE_TYPES = {  # entity_type -> relationship type
    "observation-of": "OBSERVATION_OF",
    "compiled-to": "COMPILED_TO",
    "bound-to": "BOUND_TO",
    "uses-contract": "USES_CONTRACT",
    "offers-contract": "OFFERS_CONTRACT",
    "on-contract": "ON_CONTRACT",
    "stated-by": "STATED_BY",
    "attests": "ATTESTS",
}
# The row contract asks for a number. The digest was checked, so the document says this; it is not a likelihood.
ATTESTED = 1.0
GRAPH_HOPS = 3  # bindings one graph answer follows; the engine's own default bound (subgraph_max_hops)
MICROSECOND_DIGITS = 6
NODE_OFFERS = {"behavior": "behavior_contracts", "action": "actions", "port": "bound"}  # kind -> where it is stated
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
LIMITS = (
    (
        "The producers state no build time. The newest observation is the one published last, so a late rebuild of old "
        "source counts as newer. source_revisions shows the revision where a document or its publication states it."
    ),
    "A record names direct packages only. The next layer is known only where that package's own manifest was supplied.",
    (
        "A requirement whose package was not given to the compiler has no record. unmet_requirements lists it from the "
        "product manifest; null means that no product manifest says. No package seen holds for that build only: it does "
        "not say that the product is broken or that no package exists."
    ),
    (
        "The compiler accepts two providers of one contract and one shared package at two digests. Both are listed under "
        "irregularities, not resolved here."
    ),
    "node-build, implementation-build and repo-contracts take no consumed packages, so their products state none.",
    "Compiler records do not cover version pins, workflows, templates or copied files that refer to a contract.",
)
_NO_RECORDS = 4  # its place in LIMITS
NODE_LIMIT = (  # replaces it where a node manifest was supplied
    "A node-build records its consumed packages in the product manifest, from compiler 0.27.0 on. dependencies_not_read "
    "names the nodes whose records were not read: each may use any contract. No document of implementation-build or "
    "repo-contracts that is read here states consumed packages."
)
NOT_READ = "dependencies not read"
NOT_A_LINK = "stated in a product manifest, not used as a link"
PROVIDE_TO = "provide_to"  # the one relation that names the consumer; every other names what is consumed
OUTSIDE = (
    "Only the compilations under covers were read. A product outside them is not observed; that does not say that "
    "the change leaves it unaffected."
)


OUTSIDE_GRAPH = (
    "Only compilations loaded into this graph were read. A product that is not named is not observed; that does not say "
    "that the change leaves it unaffected. Unmet requirements and unread layers are in the tool's account."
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


def _node_digest(body: dict[str, Any], _raw: bytes) -> list[str]:
    return [sha256(canonical(body))]  # its manifest_digest is not its own: it names the product manifest


def _product_digest(body: dict[str, Any], _raw: bytes) -> list[str]:
    return [sha256(canonical(_without(body, "manifest_digest"))), body["manifest_digest"]]


def _closure_digest(_body: dict[str, Any], raw: bytes) -> list[str]:
    return [sha256(raw)]


def _receipt_digest(body: dict[str, Any], _raw: bytes) -> list[str]:
    computed = sha256(canonical(_without(body, "receipt_identity", "receipt_digest")))
    return [computed, body["receipt_digest"], str(body["receipt_identity"]).removeprefix(RECEIPT_IDENTITY)]


# Schema -> (how its text is parsed, every digest that must be the one the index states). Each rule is its producer's.
READERS: dict[str, tuple[Callable[[bytes], Any], Callable[[dict[str, Any], bytes], list[str]]]] = {
    PACKAGE: (yaml.safe_load, _package_digest),
    NODE: (yaml.safe_load, _node_digest),
    PRODUCT: (yaml.safe_load, _product_digest),
    CLOSURE: (json.loads, _closure_digest),
    **dict.fromkeys(RECEIPTS, (json.loads, _receipt_digest)),
}
_KIND = {
    PACKAGE: "package-manifest",
    NODE: "node-manifest",
    PRODUCT: "product-manifest",
    CLOSURE: "closure",
    **dict.fromkeys(RECEIPTS, "conformance-receipt"),
}


def _published(publication: Any, name: str) -> tuple[str, str]:
    """``(run_id, UTC time)`` of the publication, in one spelling per moment."""
    if not isinstance(publication, dict) or publication.get("run_id") in (None, ""):
        raise ImpactError(f"{name}: publication.run_id is required")
    value = publication.get("published_at")
    fraction = str(value).replace(",", ".").partition(".")[2]
    if len(fraction) - len(fraction.lstrip("0123456789")) > MICROSECOND_DIGITS:  # read, it would be cut without a word
        raise ImpactError(f"{name}: publication.published_at is finer than a microsecond: {value!r}")
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise ImpactError(f"{name}: publication.published_at is not ISO-8601: {value!r}") from exc
    if moment.tzinfo is None:
        raise ImpactError(f"{name}: publication.published_at needs a UTC offset: {value!r}")
    return str(publication["run_id"]), moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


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
    except (yaml.YAMLError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise ImpactError(f"{name}: not a readable {schema}: {type(exc).__name__} {exc}") from exc
    if not isinstance(stated, str) or set(computed) != {stated}:
        raise ImpactError(f"{name}: digest does not verify: the index states {stated}, the file gives {computed}")
    run_id, published_at = _published(entry.get("publication"), name)
    revisions = {str(r) for r in (entry["publication"].get("source_revision"), body.get("source_revision")) if r}
    if len(revisions) > 1:
        raise ImpactError(f"{name}: the publication and the file name different source revisions: {sorted(revisions)}")
    return Document(schema, name, stated, body, run_id, published_at, "".join(revisions))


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
    kind: str  # "surface" or "behavior", as the record names it; a node also offers an "action" or a "port"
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


@dataclass(frozen=True, order=True)
class Route:
    """How a contract is reached: the products from the first binding on, and the digest each was bound at."""

    products: tuple[str, ...]
    digests: tuple[str, ...]


@dataclass
class Compiled:
    """What is known of one compiled package. ``records`` is None until a document states them."""

    product: str
    records: tuple[Record, ...] | None = None
    offers: tuple[Contract, ...] = ()
    product_manifest: str = ""
    properties: dict[str, Any] = field(default_factory=dict)
    needs: Document | None = None
    node: bool = False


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


def _declared(document: Document, product: str) -> list[dict[str, Any]]:
    """The product relations that a product manifest declares, each with its consumer, its provider and its contracts.

    ``requires`` holds the contracts that the manifest requires without saying of which product.
    """
    needs = (document.body.get("capabilities") or {}).get("requires") or []
    requires = sorted({ref for n in needs if isinstance(n, dict) for ref in n.get("contract_refs") or []})
    rows = []
    for entry in (document.body.get("relationships") or {}).get("products") or []:
        stated = entry if isinstance(entry, dict) else {"product_ref": entry}
        other, relation = stated.get("product_ref") or stated.get("ref"), stated.get("relation")
        consumer, provider = (other, product) if relation == PROVIDE_TO else (product, other)
        named = stated.get("contract_refs") or stated.get("contract_ref") or []
        rows.append(
            {
                "consumer": consumer,
                "provider": provider,
                "relation": relation,
                "contract_refs": sorted({named} if isinstance(named, str) else set(named)),
                "requires": requires if consumer == product else [],
                "stated_by": document.ref,
            }
        )
    return rows


def _identity(value: Any) -> str:
    """A key that follows from *value*: its digest without the algorithm's name."""
    return sha256(canonical(value)).partition(":")[2]


def _revisions(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    """The source revisions stated for each observation or statement, by its id."""
    found: dict[str, set[str]] = {}
    for edge in edges:
        found.setdefault(edge["from_id"], set()).update({edge["source_revision"]} if "source_revision" in edge else ())
    return {key: sorted(value) for key, value in found.items()}


def _evidence(links: list[dict[str, Any]]) -> dict[str, set[str]]:
    """The documents that state what a package was compiled against, by the package's digest."""
    found: dict[str, set[str]] = {}
    for link in links:
        found.setdefault(link["from_id"], set()).add(link["evidence_ref"].split("/")[0])
    return found


def _set(value: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in value.items() if v not in (None, "")}


def _source(document: Document, pointer: str) -> str:
    return f"{document.schema}@{document.digest}#{pointer}"


class _Lowering:
    """Accumulates rows, and the account of what the documents leave unknown."""

    def __init__(self, documents: list[Document]) -> None:
        order = {schema: n for n, schema in enumerate(READERS)}
        self.documents = sorted(documents, key=lambda d: (order[d.schema], d.digest, d.published_at, d.run_id))
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in NODE_TYPES}
        self.edges: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in EDGE_TYPES}
        self.compiled: dict[str, Compiled] = {}
        self.reached: dict[str, dict[tuple[Contract, str], Route]] = {}
        self.unmatched: list[str] = []
        self.declared: dict[str, dict[str, Any]] = {}
        self.receipts_without_package: list[str] = []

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
        status: str = "observed",
        revision: str = "",
    ) -> None:
        """Store an edge. *revision* belongs to one publication, so only an edge of an observation may carry it."""
        identity = _identity([entity_type, *ends, pointer])
        row: dict[str, Any] = {
            "from_id": ends[0],
            "to_id": ends[1],
            "evidence_ref": f"{document.ref}/{entity_type}/{identity}",
            "source_ref": _source(document, pointer),
            "confidence": ATTESTED,
            "assertion_status": status,
            "polarity": "positive",
        }
        row |= _set({"source_revision": revision})
        if self.edges[entity_type].setdefault(row["evidence_ref"], row) != row:
            raise ImpactError(f"{document.path}: one publication names two source revisions for {document.digest}")

    # reading the documents ----------------------------------------------------

    def _state(self, document: Document, digest: str, product: str, records: tuple[Record, ...]) -> Compiled:
        """What *document* says of the package at *digest*; two documents must repeat the same records."""
        known = self.compiled.setdefault(digest, Compiled(product))
        if known.product != product or known.node or known.records not in (None, records):
            raise ImpactError(f"{document.path}: states other consumed packages for {digest} than its manifest")
        known.records = records
        return known

    def collect(self) -> None:
        for document in self.documents:
            body = document.body
            try:
                if document.schema == PACKAGE:
                    self._package(document, body)
                elif document.schema == NODE:
                    self._node(document, body)
                elif document.schema == CLOSURE:
                    records = _records(body["consumed_packages"])
                    self._state(document, body["package"]["manifest_digest"], body["product_ref"], records)
            except (KeyError, TypeError, AttributeError) as exc:
                raise ImpactError(f"{document.path}: not a complete {document.schema}: {exc!r}") from exc
        for document in self.documents:
            if document.schema == PRODUCT:
                self._requirements(document)

    def _package(self, document: Document, body: dict[str, Any]) -> None:
        known = self._state(document, document.digest, body["product_ref"], _records(body.get("consumed_packages")))
        surfaces = body["emission"].get("public_programmatic_surfaces") or []
        known.offers = tuple(sorted({c for s in surfaces for c in _contracts(s)}))
        known.product_manifest = body["manifest_digest"]
        known.properties = _set(
            {
                "authority_revision": body["authority_revision"],
                "target_binding": body["target_binding"],
                "binding_admission": body["binding_admission"],
                "compiler_version": body["emission"].get("compiler_version"),
            }
        )

    def _node(self, document: Document, body: dict[str, Any]) -> None:
        """A node by its own manifest. Its records stay None until the product manifest that it names is read."""
        offers = {Contract(c["ref"], "behavior", c["digest"]) for c in body["behavior_contracts"]}
        offers |= {Contract(ref, "action") for ref in body["actions"]}
        offers |= {Contract(port["port_ref"], "port") for port in body["bound"]}
        properties = {k: body[k] for k in ("authority_revision", "target_binding")}
        known = Compiled(body["product_ref"], None, tuple(sorted(offers)), body["manifest_digest"], properties)
        known.node = True
        self.compiled[document.digest] = known

    def _requirements(self, document: Document) -> None:
        """Attach a product manifest to the packages and nodes whose own manifest names its digest."""
        matched = [c for c in self.compiled.values() if c.product_manifest == document.digest]
        if not matched:
            self.unmatched.append(document.ref)
        try:
            written = (document.body.get("provenance") or {}).get("consumed_packages")
            stated = _records(written)
            product = document.body["product"]["id"]
            declared = _declared(document, product)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ImpactError(f"{document.path}: not a complete {document.schema}: {exc!r}") from exc
        for compiled in matched:
            if compiled.node and compiled.product == product:
                compiled.records = None if written is None else stated  # absent is not the same as none
            elif (compiled.product, compiled.records) != (product, stated):
                raise ImpactError(f"{document.path}: states other consumed packages than the package compiled from it")
            compiled.needs = document
        used = {(r.product, c.ref) for compiled in matched for r in compiled.records or () for c in r.contracts}
        for row in declared:
            self._relation(row, used)

    def _relation(self, row: dict[str, Any], used: set[tuple[str, str]]) -> None:
        """Keep a declared relation, unless the records of the same build already are the link it declares."""
        if row["relation"] != PROVIDE_TO:
            linked = {ref for provider, ref in used if provider == row["provider"]}
            left = [ref for ref in row["contract_refs"] if ref not in linked]
            if linked and not left:
                return
            row = row | {"contract_refs": left}
        self.declared[canonical(row).decode()] = row

    # facts of the packages ----------------------------------------------------

    def packages(self) -> None:
        for digest, compiled in sorted(self.compiled.items()):
            self._package_node(compiled.product, digest, compiled.properties)
            for record in compiled.records or ():
                self._package_node(record.product, record.manifest_digest, {})
        for document in self.documents:
            if document.schema not in (PACKAGE, NODE, CLOSURE):
                continue
            digest = self._subject(document)
            compiled = self.compiled[digest]
            self._bindings(document, digest, compiled)
            if document.schema != CLOSURE:
                self._offers(document, digest, compiled)

    @staticmethod
    def _stating(document: Document, compiled: Compiled) -> tuple[Document, str]:
        """The document that holds the records, and where: for a node the product manifest that it names."""
        if compiled.node and compiled.needs:
            return compiled.needs, "provenance/consumed_packages"
        return document, "consumed_packages"

    def _bindings(self, document: Document, digest: str, compiled: Compiled) -> None:
        document, where = self._stating(document, compiled)
        for record in compiled.records or ():
            pointer = f"{where}/{record.product}"
            self.edge("bound-to", (digest, record.manifest_digest), document, pointer)
            for contract in record.contracts:
                self.node("semantic-contracts", {"contract_id": contract.ref})
                self.edge("uses-contract", (digest, contract.ref), document, f"{pointer}/{contract.kind}")

    def _offers(self, document: Document, digest: str, compiled: Compiled) -> None:
        for contract in compiled.offers:
            self.node("semantic-contracts", {"contract_id": contract.ref})
            pointer = f"emission/public_programmatic_surfaces/{contract.kind}"
            if compiled.node:
                pointer = NODE_OFFERS[contract.kind]
            self.edge("offers-contract", (digest, contract.ref), document, pointer)

    def _package_node(self, product: str, digest: str, properties: dict[str, Any]) -> None:
        self.node("compiled-products", {"product_id": product})
        self.node("compiled-packages", {"manifest_digest": digest, "product_id": product, **properties})

    @staticmethod
    def _subject(document: Document) -> str:
        return document.digest if document.schema != CLOSURE else str(document.body["package"]["manifest_digest"])

    # observations and what they state about contracts --------------------------

    def observations(self) -> None:
        for document in self.documents:
            if document.schema not in (PACKAGE, NODE, CLOSURE):
                continue
            digest = self._subject(document)
            compiled = self.compiled[digest]
            stated = [compiled.product, digest, document.run_id, document.published_at]
            micros = (datetime.fromisoformat(document.published_at) - EPOCH) // timedelta(microseconds=1)
            observation = {
                "observation_id": "observation:" + _identity(stated),
                "product_id": compiled.product,
                "manifest_digest": digest,
                "publication_run_id": document.run_id,
                "observed_at": document.published_at,
                "observed_epoch": micros // 1_000_000,
                "observed_micros": micros,  # the stated time in full; the order goes by this
            }
            identity = self.node("compilation-observations", observation)
            of = (identity, compiled.product)
            self.edge("observation-of", of, document, "product_ref", revision=document.source_revision)
            self.edge("compiled-to", (identity, digest), document, "manifest_digest")
            self._statements(observation, document)

    def _statements(self, observation: dict[str, Any], document: Document) -> None:
        for (contract, _), route in sorted(self.routes(observation["manifest_digest"]).items()):
            self._statement(observation, contract, route, document)

    def _statement(self, observation: dict[str, Any], contract: Contract, route: Route, document: Document) -> None:
        products = [observation["product_id"], *route.products]
        digests = [observation["manifest_digest"], *route.digests]
        fact = [products[0], contract.ref, contract.kind, *products[1:2]]
        body = {
            "fact_id": "dependence:" + _identity(fact),
            "product_id": products[0],
            "contract_id": contract.ref,
            "contract_kind": contract.kind,
            "path": [*products, contract.ref],
            "path_digests": digests,
            "bindings": len(route.products),
            "observed_at": observation["observed_at"],
            "observed_epoch": observation["observed_epoch"],
            "observed_micros": observation["observed_micros"],
        } | _set({"contract_digest": contract.digest})
        self.node("semantic-contracts", {"contract_id": contract.ref})
        identity = "statement:" + _identity([observation["observation_id"], body])
        # The key names no document: a manifest and a closure of one observation state one fact. The edges name them.
        self.node("dependence-statements", {"statement_id": identity, **body})
        status = "observed" if len(route.products) == 1 else "inferred"  # more than one: joined by digest
        stating, where = self._stating(document, self.compiled[digests[0]])
        self.edge("on-contract", (identity, contract.ref), stating, "contract_ref", status=status)
        by = (identity, observation["observation_id"])
        self.edge("stated-by", by, stating, where, status=status, revision=document.source_revision)

    def routes(self, digest: str) -> dict[tuple[Contract, str], Route]:
        """Every contract the package at *digest* rests on, per direct package it is reached through: the shortest way.

        A digest covers the digests below it, so the walk ends.
        """
        if digest in self.reached:
            return self.reached[digest]
        found: dict[tuple[Contract, str], Route] = {}
        known = self.compiled.get(digest)
        for record in (known.records or ()) if known else ():
            ways = [(contract, Route((), ())) for contract in record.contracts]
            ways += [(contract, route) for (contract, _), route in self.routes(record.manifest_digest).items()]
            for contract, below in ways:
                route = Route((record.product, *below.products), (record.manifest_digest, *below.digests))
                held = found.get((contract, record.product))
                if held is None or (len(route.products), route) < (len(held.products), held):
                    found[contract, record.product] = route
        self.reached[digest] = found
        return found

    # what stays unknown --------------------------------------------------------

    @staticmethod
    def _unmet(compiled: Compiled) -> list[dict[str, Any]] | None:
        """What the product manifest requires and no record of the same build answers; None where nothing says."""
        capabilities = compiled.needs.body.get("capabilities") if compiled.needs else None
        if not isinstance(capabilities, dict):
            return None
        held = {(cap, c.ref) for r in compiled.records or () for cap, contracts in r.capabilities for c in contracts}
        unmet = []
        for need in capabilities.get("requires") or []:
            entry = need if isinstance(need, dict) else {"capability_ref": need}
            capability, named = str(entry.get("capability_ref")), entry.get("contract_refs") or []
            missing = sorted(str(ref) for ref in named if (capability, ref) not in held)
            if missing or (not named and capability not in {cap for cap, _ in held}):
                unmet.append({"capability_ref": capability, "contract_refs": missing})
        return unmet

    def _unread(self, compiled: Compiled) -> str:
        """Why the dependencies of a node were not read; empty where they were, or where it is no node."""
        if not compiled.node or compiled.records is not None:
            return ""
        named = compiled.product_manifest
        if compiled.needs:
            return f"product manifest {named} holds no consumed_packages: an older compiler, or no package was given"
        others = sorted(
            d.digest for d in self.documents if d.schema == PRODUCT and d.body["product"]["id"] == compiled.product
        )
        if others:
            return f"join refused: the node names product manifest {named}, supplied for this product: {others}"
        return f"product manifest {named} was not supplied"

    def _below(self, digest: str) -> set[tuple[str, str]]:
        """``(product, digest)`` of every package under *digest* that a supplied document names."""
        found: set[tuple[str, str]] = set()
        waiting = [digest]
        while waiting:
            known = self.compiled.get(waiting.pop())
            for record in (known.records or ()) if known else ():
                if (record.product, record.manifest_digest) not in found:
                    found.add((record.product, record.manifest_digest))
                    waiting.append(record.manifest_digest)
        return found

    def coverage(self) -> list[dict[str, Any]]:
        """Each compilation that was read, with what its documents leave unknown."""
        out = []
        revisions = _revisions(list(self.edges["observation-of"].values()))
        for observation in sorted(
            self.nodes["compilation-observations"].values(),
            key=lambda o: (o["product_id"], o["observed_micros"], o["observation_id"]),
        ):
            digest = observation["manifest_digest"]
            compiled = self.compiled[digest]
            below = self._below(digest)
            out.append(
                {k: observation[k] for k in ("product_id", "manifest_digest", "observed_at", "publication_run_id")}
                | {
                    "source_revisions": revisions.get(observation["observation_id"], []),
                    "unmet_requirements": self._unmet(compiled),
                    "layers_not_read": [
                        {"product_id": p, "manifest_digest": d} for p, d in sorted(below) if d not in self.compiled
                    ],
                    "irregularities": self._irregularities(compiled, below),
                }
                | _set({"dependencies_not_read": self._unread(compiled)})
            )
        return out

    @staticmethod
    def _irregularities(compiled: Compiled, below: set[tuple[str, str]]) -> list[dict[str, Any]]:
        providers: dict[str, set[str]] = {}
        for record in compiled.records or ():
            for contract in record.contracts:
                providers.setdefault(contract.ref, set()).add(record.product)
        digests: dict[str, set[str]] = {}
        for product, digest in below:
            digests.setdefault(product, set()).add(digest)
        return [
            {"kind": "one_contract_from_two_providers", "contract_id": ref, "providers": sorted(names)}
            for ref, names in sorted(providers.items())
            if len(names) > 1
        ] + [
            {"kind": "one_package_at_two_digests", "product_id": product, "manifest_digests": sorted(found)}
            for product, found in sorted(digests.items())
            if len(found) > 1
        ]

    # receipts -----------------------------------------------------------------

    def receipts(self) -> None:
        for document in self.documents:
            if document.schema not in RECEIPTS:
                continue
            body = document.body
            try:
                subject, coordinates = body["exact_subject_ref"], body["governing_coordinates"]
                authority = coordinates["canonical_authority"]
                package = (subject.get("package") or {}).get("manifest_digest")
                row = {
                    "receipt_id": body["receipt_identity"],
                    "receipt_schema": document.schema,
                    "product_id": subject["product_ref"],
                    "subject_digest": sha256(canonical(subject)),
                    "package_digest": package,
                    "source_revision": subject["implementation"]["source_revision"],
                    "bound_source_digest": subject["implementation"]["bound_source_digest"],
                    "evidence_grade": body["evidence_grade"],
                    "overall_verdict": body["observation_or_outcome"]["overall_verdict"],
                    "authority_revision": f"{authority['repository']}@{authority['revision']}",
                    "authority_admitted": authority["admitted"],
                    "closure_digest": (coordinates.get("conformance_closure") or {}).get("digest"),
                    "emitted_at": body["emitted_at"],
                }
            except (KeyError, TypeError, AttributeError) as exc:
                raise ImpactError(f"{document.path}: not a complete {document.schema}: {exc!r}") from exc
            self.node("conformance-receipts", _set(row))
            if not package:  # @1 to @3 name no compiled package, and nothing here guesses which one it was
                self.receipts_without_package.append(row["receipt_id"])
                continue
            self._package_node(row["product_id"], package, {})
            self.edge("attests", (row["receipt_id"], package), document, "exact_subject_ref/package")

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
    work.receipts()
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
    limits = list(LIMITS)
    if any(d.schema == NODE for d in documents):
        limits[_NO_RECORDS] = NODE_LIMIT
    relations = [work.declared[key] for key in sorted(work.declared)]
    account = {
        "schema": SCHEMA,
        "tenant": TENANT,
        "inputs": [inputs[key] for key in sorted(inputs)],
        "counts": dict(sorted(counts.items())),
        "covers": work.coverage(),
        "product_manifests_of_no_supplied_package": sorted(set(work.unmatched)),
        "receipts_naming_no_package": sorted(set(work.receipts_without_package)),
        "limits": limits,
        "outside": OUTSIDE,
        "retirement": "Nothing is withdrawn. A missing record is unknown, never an end.",
        "content_sha256": sha256(canonical(payloads)),
    } | ({"product_relations": {"note": NOT_A_LINK, "stated": relations}} if relations else {})
    return payloads, account


# ── The answer ───────────────────────────────────────────────────────────────


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for payload in payloads if payload["entity_type"] == entity_type for row in payload["batch"]]


def _conformance(receipts: list[dict[str, Any]], package: str) -> list[dict[str, Any]]:
    """The receipts about exactly this package, each with its grade as stated."""
    kept = ("receipt_id", "evidence_grade", "overall_verdict", "authority_admitted", "emitted_at")
    return [
        {k: r[k] for k in kept} | {"canonical": r["evidence_grade"] == CANONICAL_GRADE}
        for r in sorted(receipts, key=lambda r: (r["emitted_at"], r["receipt_id"]))
        if r.get("package_digest") == package
    ]


Newest = tuple[int, set[str]]  # a time, and the packages published at it


def _newest(observations: list[dict[str, Any]]) -> dict[str, Newest]:
    """The newest packages of each product: more than one when two builds state the same time."""
    found: dict[str, Newest] = {}
    for seen in sorted(observations, key=lambda o: o["observed_micros"]):
        micros, packages = found.get(seen["product_id"], (seen["observed_micros"], set()))
        same = packages if micros == seen["observed_micros"] else set()
        found[seen["product_id"]] = (seen["observed_micros"], same | {seen["manifest_digest"]})
    return found


def _status(micros: int, stating: set[str], newest: Newest) -> str | None:
    """None, not known: of builds published at one time only some are *stating* it, and none is known as the newer."""
    if micros < newest[0]:
        return "unconfirmed"
    return "confirmed" if newest[1] <= stating else None


def _offers(payloads: list[dict[str, Any]], contract: str, newest: dict[str, Newest]) -> list[dict[str, Any]]:
    """The packages of each product that offered *contract* last, in the words of ``touched``: two for two at one time."""
    offering = {e["from_id"] for e in _rows(payloads, "offers-contract") if e["to_id"] == contract}
    seen = [o for o in _rows(payloads, "compilation-observations") if o["manifest_digest"] in offering]
    last = _newest(seen)
    packages = {
        (o["product_id"], o["manifest_digest"]): o for o in seen if o["observed_micros"] == last[o["product_id"]][0]
    }
    return [
        {k: o[k] for k in ("product_id", "manifest_digest", "observed_at")}
        | {"status": _status(o["observed_micros"], offering, newest[product])}
        for (product, _), o in sorted(packages.items())
    ]


def _relations(payloads: list[dict[str, Any]], account: dict[str, Any], contract: str) -> list[dict[str, Any]]:
    """The declared relations that may be about *contract*.

    One that names no contract is left out only when its provider is known to offer contracts and not this one.
    ``contract_ref`` is None where the manifest does not name the contract at all.
    """
    products = {p["manifest_digest"]: p["product_id"] for p in _rows(payloads, "compiled-packages")}
    offers: dict[str, set[str]] = {}
    for edge in _rows(payloads, "offers-contract"):
        offers.setdefault(products[edge["from_id"]], set()).add(edge["to_id"])
    found = []
    for row in account.get("product_relations", {}).get("stated", []):
        if contract not in (row["contract_refs"] or offers.get(row["provider"]) or {contract}):
            continue
        where = "relationships" if row["contract_refs"] else None
        if where is None and contract in row["requires"]:
            where = "capabilities.requires"
        found.append(
            {"note": NOT_A_LINK, "consumer": row["consumer"], "contract_ref": contract if where else None}
            | {"contract_stated_in": where}
            | {k: row[k] for k in ("provider", "relation", "stated_by")}
        )
    return found


def answer(payloads: list[dict[str, Any]], account: dict[str, Any], contract: str) -> dict[str, Any]:
    """What a change to *contract* touches, as far as the supplied compilations say.

    ``confirmed``: the newest observation of the product states it. ``unconfirmed``: an older one does and the newest
    does not; nothing shows that it ended. None: not known, because two builds are published at the newest time and only
    one of them states it, or because the dependencies of a newest node were not read.
    """
    not_read = [
        {k: c[k] for k in ("product_id", "manifest_digest", "observed_at")}
        | {"note": NOT_READ, "reason": c["dependencies_not_read"]}
        for c in account["covers"]
        if "dependencies_not_read" in c
    ]
    unread = {row["manifest_digest"] for row in not_read}
    relations = _relations(payloads, account, contract)
    newest = _newest(_rows(payloads, "compilation-observations"))
    stated = [s for s in _rows(payloads, "dependence-statements") if s["contract_id"] == contract]
    latest: dict[str, int] = {}
    stating: dict[str, set[str]] = {}
    for statement in stated:
        latest[statement["fact_id"]] = max(latest.get(statement["fact_id"], 0), statement["observed_micros"])
        stating.setdefault(statement["fact_id"], set()).add(statement["path_digests"][0])
    receipts = _rows(payloads, "conformance-receipts")
    revisions = _revisions(_rows(payloads, "stated-by"))
    evidence = _evidence(_rows(payloads, "bound-to"))
    kept = ("product_id", "contract_kind", "path", "path_digests", "bindings", "observed_at")
    touched = [
        {k: s[k] for k in kept}
        | {
            "evidence_refs": sorted(evidence[s["path_digests"][0]]),
            "source_revisions": revisions[s["statement_id"]],
            "status": None
            if newest[s["product_id"]][0] > s["observed_micros"] and newest[s["product_id"]][1] & unread
            else _status(s["observed_micros"], stating[s["fact_id"]], newest[s["product_id"]]),
            "provider": s["path"][-2],
            "conformance": _conformance(receipts, s["path_digests"][0]),
        }
        for s in stated
        if s["observed_micros"] == latest[s["fact_id"]]
    ]
    return {
        "contract_id": contract,
        "touched": sorted(touched, key=lambda t: (t["product_id"], t["bindings"], t["path"], t["path_digests"])),
        "offered_by": _offers(payloads, contract, newest),
        "required_with_no_package_seen": [
            {k: c[k] for k in ("product_id", "manifest_digest", "observed_at")}
            | {"capability_ref": need["capability_ref"]}
            for c in account["covers"]
            for need in c["unmet_requirements"] or []
            if contract in need["contract_refs"]
        ],
        "contract_observed": any(c["contract_id"] == contract for c in _rows(payloads, "semantic-contracts")),
        "covers": account["covers"],
        "outside": account["outside"],
        "limits": account["limits"],
    } | {k: v for k, v in (("dependencies_not_read", not_read), ("product_relations", relations)) if v}


# ── The same question to the graph ───────────────────────────────────────────

Read = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class _Stored(_Lowering):
    """The packages above one contract, rebuilt from the links the graph holds, whichever runs loaded them."""

    def __init__(self) -> None:
        super().__init__([])
        self.products: dict[str, str] = {}
        self.evidence: dict[str, set[str]] = {}

    def bind(self, package: str, provider: str, contracts: tuple[Contract, ...] = ()) -> None:
        known = self.compiled.setdefault(package, Compiled(self.products[package], ()))
        record = Record(self.products[provider], provider, (("", contracts),))
        known.records = tuple(sorted({*(known.records or ()), record}))

    def rows(
        self, contract: str, observations: list[dict[str, Any]], *, whole: bool, linked: bool
    ) -> list[dict[str, Any]]:
        """Per direct package of one product, the last observations that state it, judged by the newest.

        The status is None, not known, where a partial read may hide the answer. Of observations that are not *whole* the
        newest may be missing. Without every link (*linked*) the newest may state it by a way that was not read.
        """
        (newest,) = _newest(observations).values()
        ways = {o["manifest_digest"]: self.routes(o["manifest_digest"]) for o in observations}
        found: dict[tuple[Contract, str], list[dict[str, Any]]] = {}
        for seen in sorted(observations, key=lambda o: (o["observed_micros"], o["observation_id"])):
            digest = seen["manifest_digest"]
            for fact, route in ways[digest].items():
                status = _status(seen["observed_micros"], {d for d, way in ways.items() if fact in way}, newest)
                known = whole and (linked or status == "confirmed")
                row = {
                    "product_id": seen["product_id"],
                    "contract_kind": fact[0].kind,
                    "path": [seen["product_id"], *route.products, contract],
                    "path_digests": [digest, *route.digests],
                    "bindings": len(route.products),
                    "observed_at": seen["observed_at"],
                    "evidence_refs": sorted(self.evidence.get(digest, ())),
                    "status": status if known else None,
                }
                same = [r for r in found.get(fact, []) if r["observed_at"] == seen["observed_at"]]
                found[fact] = [*same, row]
        return [row for rows in found.values() for row in rows]


async def ask_graph(contract: str, read: Read, max_hops: int = GRAPH_HOPS) -> dict[str, Any]:
    """What a change to *contract* touches, from the stored links alone. *read* is the engine's ``subgraph`` action.

    A product's own document always writes its direct use of a contract and its bindings. Those links are joined here by
    digest, so it does not matter which documents one run held. ``bound_reached`` and ``cut`` say when the reading is
    partial: at the last hop more can follow, and a read returns a limited number of rows. Then products may be missing,
    and a status that is not ``confirmed`` is not known.
    """
    reads = []

    async def links(label: str, key: str, edge_types: list[str], hops: int) -> dict[str, Any]:
        asked = {"subject_label": label, "subject_id": key, "edge_types": edge_types}
        reads.append(await read({**asked, "direction": "in", "max_hops": hops}))
        return reads[-1]

    direct = await links("SemanticContract", contract, ["ON_CONTRACT"], 1)
    above = await links("SemanticContract", contract, ["BOUND_TO", "USES_CONTRACT"], max_hops)
    stored = _Stored()
    stored.products = {n["id"]: n["properties"]["product_id"] for n in above["nodes"]}
    stored.evidence = _evidence(
        [{"from_id": e["from"]["id"], "evidence_ref": e["evidence_ref"]} for e in above["edges"]]
    )
    for statement in (n["properties"] for n in direct["nodes"]):
        if statement["bindings"] == 1:
            package, provider = statement["path_digests"]
            stored.products |= {package: statement["path"][0], provider: statement["path"][1]}
            stored.bind(package, provider, (Contract(contract, statement["contract_kind"]),))
    for edge in above["edges"]:
        if edge["type"] == "BOUND_TO":
            stored.bind(edge["from"]["id"], edge["to"]["id"])
    bound_reached = any(n["hop"] == max_hops for n in above["nodes"])
    linked = not (bound_reached or any(flag for r in (direct, above) for flag in r["truncated"].values()))
    touched: list[dict[str, Any]] = []
    without: list[str] = []
    for product in sorted({known.product for known in stored.compiled.values()}):
        observed = await links("CompiledProduct", product, ["OBSERVATION_OF"], 1)
        if observed["nodes"]:
            whole = not any(observed["truncated"].values())
            seen = [n["properties"] for n in observed["nodes"]]
            touched += stored.rows(contract, seen, whole=whole, linked=linked)
        else:
            without.append(product)
    return {
        "contract_id": contract,
        "touched": sorted(touched, key=lambda t: (t["product_id"], t["bindings"], t["path"], t["path_digests"])),
        "max_bindings": max_hops,
        "bound_reached": bound_reached,
        "cut": any(flag for response in reads for flag in response["truncated"].values()),
        "without_observation": without,  # linked to the contract, and no publication of them is loaded
        "outside": OUTSIDE_GRAPH,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower compiler dependency records and conformance receipts")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one document per line")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl, account and answers")
    parser.add_argument("--contract", action="append", default=[], help="Also answer for this contract (repeatable)")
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
    if args.contract:
        answers = [answer(payloads, account, contract) for contract in args.contract]
        write_jsonl(out / "answers.jsonl", answers, EVIDENCE_TAG)
    print(json.dumps({"counts": account["counts"], "content_sha256": account["content_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
