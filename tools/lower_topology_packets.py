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
(packet type ``l9.topology`` 1.2.0, 1.3.0 or 1.4.0, the directories ``topology_query.py bundle`` returns) plus the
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
* A packet from 1.3.0 on writes each payload in Topology's compact encoding. The hash is checked on the file's bytes,
  then Topology's own decoder (``tools/vendor/l9_constellation_topology``, a pinned copy) gives back the same
  records a 1.2.0 packet carries and checks them against the digest the payload records. Decoded records share values and are only read here.
* A 1.4.0 packet also states, per repository and per extractor family, how much of the source was read
  (``scope_coverage_records``, Topology ADR-0076). ``manifest.jsonl`` keeps that statement beside the packet that made it.
  Only ``--reconcile`` withdraws on it, and an older packet's manifest entry says nothing about coverage.
  A statement bound to no source tree is kept as ``partial``, never ``complete``, and nothing is withdrawn on it.
* Ids are the packet's own: ``repo:<owner>/<name>`` and ``capability:<kind>:<hash>``. No repository
  is named in this file; whatever the supplied packets describe is lowered.
* Lowered: one Repository per repository record, ``PROVIDES`` from ``EXPOSES`` / ``IMPLEMENTS`` edges
  that reach a capability, with that Capability, and ``DEPENDS_ON`` between repositories only where
  the packet carries a ``DEPENDS_ON`` edge whose target is a repository described by a supplied
  packet. An artifact's edge belongs to the repository that owns the artifact.
* ``DEPENDS_ON`` also comes from Topology's claims (``DEPENDENCY_CLAIMS``): a package taken from another
  repository, a workflow or action of it that is run, a checkout of it whose code a later step runs, or a file of it that
  code downloads or the repository carries a copy of. Topology states these with file
  and line but draws no edge. The claim must name a repository a supplied packet describes, and passes the
  same evidence rules as an edge. ``evidence_ref`` then names the claim. Each also gives a RepositoryReference
  record: who names whom, the kind, the file and line, and the revision. A bare checkout gives the record with the
  kind ``checkout_only`` and no ``DEPENDS_ON``: it shows presence, not use. A later packet that still states it
  updates the record; one that no longer does leaves it behind with the older packet's id, so it shows as not current.
* A dependency that names only a package (``NAMED_DEPENDENCIES``) is linked to the repository whose own manifest
  publishes that name: the same ecosystem, the exact normalized name, and exactly one such repository. The row is
  ``inferred``, because the join is made here. Where the repository states a source for that package, the stated source
  decides. A name that is not linked is counted with the reason (``package_names``).
* Test data, fixtures and stored receipts are no evidence of a dependency. Such statements are counted, not lowered.
* Every edge row satisfies the relationship-evidence row contract
  (``engine/sync/generator.py`` ``_REQUIRED_ROW_KEYS``) and carries ``source_revision``, the git
  revision of the packet input the source repository was read at.
* ``evidence_ref`` is ``topology:<packet id>/<edge id>``. It names the packet because the generator
  refuses a reused ``evidence_ref`` whose evidence differs: an unchanged edge of a later revision is
  a new assertion, never a rewrite of the stored one.
* Observation time is the publishing run's time. A packet's ``created_at`` is fixed at the epoch
  and is never used; a publication time equal to it is refused.
* Everything not lowered is counted by kind, and lowered plus not-lowered edges equal the edges read. The same
  holds for the claims of those predicates that name a described repository other than their own.
* Absence is not retirement. A repository, capability or edge a packet no longer carries produces
  no row, and no withdrawal outside ``--reconcile``.
* ``--previous DIR`` (an earlier run's output) adds ``delta.jsonl``, what moved between the two runs.
  ``--withdraw-superseded`` with it adds ``withdrawals.jsonl``: one relationship-evidence withdrawal
  row (contract v1) for each earlier edge row whose fact, ``(type, from, to)``, a newer packet of the
  same repository states again under new evidence. A fact the newer packet does not state is never
  withdrawn. Both are off by default and change no batch.
* ``--reconcile`` (opt-in; needs ``RELATIONSHIP_WITHDRAWAL_ENABLED``, ``WITHDRAWN_EDGES_EXCLUDED_ENABLED`` and
  ``SYNC_STALE_ROW_GUARD_ENABLED`` on in the engine that receives it) is the one mode that may retire a fact on its absence, by Topology's rule and no
  other (ADR-0041 gate 1, ADR-0078). See ``reconcile``. Send ``batches.jsonl`` in order, then ``withdrawals.jsonl``
  in order, and finish a run, or send it again in full, before the next one is lowered.

The mapping (``COMPILED_EDGE``, ``LEVEL_CONFIDENCE``, ``is_test_path``) is the one the frozen
CEG-DOMAIN-NEUTRAL-DOGFOOD S2 lowering used (``tests/fixtures/design_packs/l9-org/s2-snapshot/lower.py``),
restated here so that fixture stays untouched; the unit test pins the two as equal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.path_policy import (
    PathPolicyError,
    resolve_existing_file_under_root,
    resolve_root,
    resolve_under_root,
)
from tools.vendor.l9_constellation_topology.compact_payload import (
    CompactPayloadError,
    DecodeContext,
    decode_compact_payload,
)

TENANT = "l9-ops"
SCHEMA = "l9-ops.topology-lower/v1"
PACKET_TYPE = "l9.topology"
# Accepted packet version -> whether its payload files are compact, as Topology's ``uses_compact_payloads`` says.
PACKET_VERSIONS = {"1.2.0": False, "1.3.0": True, "1.4.0": True}
COVERAGE = "scope_coverage_records"
COMPLETE, PARTIAL = "complete", "partial"  # Topology's words for how much of a scope was read.
COVERAGE_VERSIONS = frozenset({"1.4.0"})  # Always declares the domain, empty or not; an older packet never does.
MAX_BATCH = 500  # engine/sync/generator.py MAX_RELATIONSHIP_BATCH
MAX_EVIDENCE_REF = 256  # engine/sync/generator.py MAX_EVIDENCE_REF_LENGTH
MAX_SOURCE_REF = 512  # engine/sync/generator.py MAX_SOURCE_REF_LENGTH
EVIDENCE_SCHEMA = "ceg.relationship_evidence.v1"
LEVEL_CONFIDENCE = {"high": 0.9, "medium": 0.6, "low": 0.3}  # Topology confidence level -> [0, 1]
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "repositories": ("Repository", "repository_id"),
    "capabilities": ("Capability", "capability_id"),
    "references": ("RepositoryReference", "reference_id"),
}
EDGE_TYPES = {  # entity_type -> relationship type
    "provides": "PROVIDES",
    "depends-on": "DEPENDS_ON",
    "reference-declared-in": "DECLARED_IN",
    "reference-to": "REFERS_TO",
}
# Topology edge type -> (target id prefix, node type, edge type), as the frozen S2 lowering.
COMPILED_EDGE = {
    "EXPOSES": ("capability:", "capabilities", "provides"),
    "IMPLEMENTS": ("capability:", "capabilities", "provides"),
}
DEPENDENCY_EDGE = "DEPENDS_ON"
_SLUG = r"(?P<slug>[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+?)(?:\.git)?"
PRESENCE_KIND = "checkout_only"
# Claim predicate -> the kind of dependency, and the form of its object, from which the repository is read. A closed
# list. Topology owns what a claim means; CEG only joins the units, which a packet of one repository cannot do
# (Topology ADR-0044). Topology's owner confirmed the list on 2026-12-30: the join over units stays here.
DEPENDENCY_CLAIMS = {
    "package.dependency_repository": ("package", re.compile(rf".* -> {_SLUG}")),
    "package.optional_dependency_repository": ("package", re.compile(rf".* -> {_SLUG}")),
    "package.group_dependency_repository": ("package", re.compile(rf".* -> {_SLUG}")),
    # The pack's ``reference_kind`` is a closed list and the engine refuses any other word. A file taken from another
    # repository is the nearest to a package of it; the record's file and line say which it is.
    "source.download_repository": ("package", re.compile(rf"{_SLUG} via (?:releases|archive|contents|artifacts)")),
    "vendored.source_repository": ("package", re.compile(rf".* -> {_SLUG}")),
    "workflow.checkout_executed": (
        "executed_checkout",
        re.compile(rf".*: {_SLUG} via (?:uses-local|working-directory|run|launcher|install)"),
    ),
    "workflow.uses_action": ("action", re.compile(rf"{_SLUG}(?:/[^@]*)?@.+")),
    "workflow.uses_reusable_workflow": ("reusable_workflow", re.compile(rf"{_SLUG}/[^@]*@.+")),
}
# A checkout shows that a repository is present, not that anything uses it (Topology's policy:
# "unknown-not-edge"). It gives a reference record that says so, and never a DEPENDS_ON row.
PRESENCE_CLAIMS = {"workflow.checkout_repository": (PRESENCE_KIND, re.compile(_SLUG))}
# Claim predicate -> the form of its object, from which the package's name is read. These name no repository.
NAMED_DEPENDENCIES = {
    "package.dependency": re.compile(r"(?P<package>\S+)"),
    "package.optional_dependency": re.compile(r".*: (?P<package>\S+)"),
    "package.group_dependency": re.compile(r".*: (?P<package>\S+)"),
}
PUBLISHED_NAME = "package.name"
_SOURCED_PACKAGE = re.compile(rf"(?:.*: )?(?P<package>\S+) -> {_SLUG}")
SOURCED_PACKAGES = frozenset(f"{predicate}_repository" for predicate in NAMED_DEPENDENCIES)
NPM, PYTHON = "npm", "python"
PYTHON_MANIFESTS = frozenset({"pyproject.toml", "setup.py", "setup.cfg", "Pipfile"})
FIXTURE_SEGMENTS = frozenset({"fixture", "fixtures"})  # Topology ADR-0044 rule 4
# A directory of this name holds something about a dependency, not a use of it -> why it is left out.
NO_USE_SEGMENTS = {
    **dict.fromkeys(FIXTURE_SEGMENTS, "fixture evidence"),
    **dict.fromkeys(("testdata", "test-data", "test_data"), "test data"),
    "receipts": "stored receipt",
}
TEST_ONLY = "test-only evidence"
LEFT_OUT = (TEST_ONLY, *dict.fromkeys(NO_USE_SEGMENTS.values()))
REPOSITORY_PREFIX = "repo:"
TEST_SEGMENTS = frozenset({"test", "tests"})
READ_PAYLOADS = (
    "repository_records",
    "capability_records",
    "artifact_records",
    "edge_records",
    "semantic_claims",
    "evidence",
)
EPOCH = "1970-01-01T00:00:00Z"
NO_RETIREMENT = (
    "Absence is not retirement: a repository, capability or edge that a supplied packet does not carry "
    "produces no row and no withdrawal. This run emits no withdrawal rows."
)
DELTA_SCHEMA = "l9-ops.topology-delta/v1"
SUPERSEDED_ONLY = (
    "Absence is not retirement: withdrawals.jsonl names only superseded evidence of facts that a newer packet of the "
    "same repository states again. A fact no supplied packet carries gets no withdrawal."
)
ONLY_IN_PREVIOUS = (
    "Present only in the earlier run means that no packet of the later run states it. The packets carry no retirement "
    "statement, so this does not establish that the fact ended, and nothing here withdraws it."
)
ACCEPTED_SCHEMA = "l9-ops.accepted-evidence/v1"
RECONCILED = (
    "A withdrawal names evidence that a newer packet of the same repository supersedes, or every evidence of a fact "
    "that a complete, comparable and newer observation of its family no longer states. reconciliation.jsonl names the "
    "observation for each. Any other fact the packets do not state stays, unconfirmed."
)
# Within one repository. The two edges of a reference are one fact to a reader, so a stop between them is retired.
WITHDRAWAL_ORDER = ("reference-declared-in", "reference-to", "depends-on", "provides")
WITHDRAWAL_REASON = "source_invalidated"  # engine/sync/generator.py WITHDRAWAL_REASONS, a closed list


class LoweringError(ValueError):
    """The supplied bundles or publications cannot be lowered as given."""


def is_test_path(path: str) -> bool:
    """A test file or fixture: evidence about the subject's tests, not the subject (S2c F4, audit B1)."""
    parts = path.split("/")
    return bool(TEST_SEGMENTS & set(parts[:-1])) or parts[-1].startswith("test_")


def no_use(path: str) -> str:
    """Why a file shows no use of what it names, or "": a test, a fixture, test data or a stored receipt."""
    if is_test_path(path):
        return TEST_ONLY
    return next((NO_USE_SEGMENTS[part] for part in path.split("/")[:-1] if part in NO_USE_SEGMENTS), "")


def package_key(path: str, name: str) -> tuple[str, str] | None:
    """The ecosystem a manifest belongs to and the name as that ecosystem compares it; ``None`` for any other file.

    Python treats runs of ``-``, ``_`` and ``.`` and the case of letters as the same name (PEP 503). npm does not.
    """
    file = path.rsplit("/", 1)[-1]
    if file == "package.json":
        return NPM, name
    if file in PYTHON_MANIFESTS or file.startswith(("requirements", "constraints")):
        return PYTHON, re.sub(r"[-_.]+", "-", name).lower()
    return None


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


def _require_accepted(packet: dict[str, Any], unit: str) -> None:
    if packet.get("packet_type") != PACKET_TYPE or packet.get("packet_version") not in PACKET_VERSIONS:
        raise LoweringError(f"{unit}: not an {PACKET_TYPE} {' or '.join(PACKET_VERSIONS)} packet")
    if (packet.get("validation") or {}).get("status") != "passed":
        raise LoweringError(f"{unit}: the packet's validation did not pass, so it is not an accepted packet")


def _records(data: bytes, packet_version: str, name: str, unit: str, context: DecodeContext) -> list[Any]:
    """One payload file's records, read in the encoding its packet version declares and in no other.

    ``context`` holds the packet's domains decoded so far; the decoder checks the records against their own digest.
    """
    document = json.loads(data)
    if PACKET_VERSIONS[packet_version]:
        try:
            return decode_compact_payload(name, document, context)
        except CompactPayloadError as exc:
            raise LoweringError(f"{unit}: payload {name}: {exc}") from exc
    if not isinstance(document, list):
        raise LoweringError(f"{unit}: payload {name} of a {packet_version} packet is not a list of records")
    return document


def _require_versioned_coverage(packet: dict[str, Any], records: list[Any] | None, unit: str) -> None:
    """A 1.4.0 packet states the coverage of exactly the repositories it read; an older one states none.

    So "read in full" is never assumed for a repository whose packet does not say it.
    """
    version = packet["packet_version"]
    if (version in COVERAGE_VERSIONS) != (records is not None):
        raise LoweringError(f"{unit}: a {version} packet {'omits' if records is None else 'declares'} {COVERAGE}")
    if records is None:
        return
    stated = sorted(record["scope_id"] for record in records)
    read = sorted(item["subject_id"] for item in packet["inputs"]["repository_model_packets"])
    if stated != read:
        raise LoweringError(f"{unit}: {COVERAGE} names {stated}, the packet read {read}")


def _exclusions(record: dict[str, Any]) -> dict[str, Any]:
    """Coverage v2 (Topology ADR-0078): the policy that excluded files on purpose, and how many per family."""
    if record.get("exclusion_policy") is None:
        return {}
    counts = {family["family_id"]: _excluded(family) for family in record["families"]}
    return {"exclusion_policy": record["exclusion_policy"], "files_excluded": counts}


def _excluded(family: dict[str, Any]) -> int | None:
    """The files a family left out on purpose; ``None`` where the producer counts none apart (coverage v1)."""
    excluded = family.get("files_excluded")
    return None if excluded is None else int(excluded["secret_path"])


def _tree(record: dict[str, Any]) -> str | None:
    """The source tree a coverage record is bound to. Topology leaves the key out when the producer bound none."""
    tree = record.get("tracked_tree_oid")
    return None if tree is None else str(tree)


def _status(record: dict[str, Any], stated: str) -> str:
    """A coverage as its producer stated it, but never ``complete`` over no source tree: nobody can check that one."""
    return PARTIAL if stated == COMPLETE and _tree(record) is None else stated


def _coverage_statement(bundle: Bundle) -> dict[str, Any]:
    """The packet's coverage per repository and family (``_status``), or nothing for an older packet."""
    if COVERAGE not in bundle.payloads:
        return {}
    statement = [
        {
            "repository_id": record["scope_id"],
            "source_packet_id": record["source_packet_id"],
            "coverage_policy": record["coverage_policy"],
            "coverage": _status(record, record["coverage"]),
            "tracked_tree_oid": _tree(record),
            "families": {f["family_id"]: _status(record, f["scope_status"]) for f in record["families"]},
            **_exclusions(record),
        }
        for record in bundle.payloads[COVERAGE]
    ]
    return {"scope_coverage": sorted(statement, key=lambda item: item["repository_id"])}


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
    _require_accepted(packet, unit)
    published_at = _published_at(publication, packet.get("created_at"), unit)
    payloads: dict[str, Any] = {}
    counts: dict[str, int] = {}
    digests: dict[str, str] = {}
    context = DecodeContext()
    # Evidence first: the other domains of a compact packet name it by row number.
    for name, path in sorted(packet["payload_refs"].items(), key=lambda ref: (ref[0] != "evidence", ref[0])):
        data = read(path)
        if packet["payload_hashes"].get(name) != sha256(data):
            raise LoweringError(f"{unit}: payload {name} is not the one the packet names")
        records = _records(data, packet["packet_version"], name, unit, context)
        counts[name] = len(records)
        if name in (*READ_PAYLOADS, COVERAGE):
            payloads[name], digests[name] = records, sha256(data)
    missing = sorted(set(READ_PAYLOADS) - set(payloads))
    if missing:
        raise LoweringError(f"{unit}: the packet carries no {missing} payload")
    _require_versioned_coverage(packet, payloads.get(COVERAGE), unit)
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


def _indexes(bundle: Bundle) -> tuple[dict[str, str], dict[str, Any]]:
    """Artifact id -> the repository that owns it, and evidence id -> its record."""
    owner = {a["artifact_id"]: a["repository_id"] for a in bundle.payloads["artifact_records"]}
    return owner, {e["evidence_id"]: e for e in bundle.payloads["evidence"]}


def _evidence_refusal(confidence: dict[str, Any], sources: list[Any], cited: list[Any]) -> str:
    if confidence.get("conflict_status") != "none":
        return "conflicting evidence"
    if confidence.get("level") not in LEVEL_CONFIDENCE:
        return "unmapped confidence level"
    if not sources:
        return "no resolvable evidence"
    return (
        ""
        if cited
        else next(filter(None, (no_use(s["source_path"]) for s in sources if s.get("source_path"))), TEST_ONLY)
    )


def _named_repository(claim: dict[str, Any], described: dict[str, str]) -> tuple[str, str | None]:
    """The kind of reference a claim makes and the described repository it names, if it names one."""
    kind, form = {**DEPENDENCY_CLAIMS, **PRESENCE_CLAIMS}.get(str(claim.get("predicate")), ("", None))
    named = form.fullmatch(str(claim.get("object"))) if form else None
    return kind, described.get(f"{REPOSITORY_PREFIX}{named['slug']}".casefold()) if named else None


def _subject(claim: dict[str, Any], owner: dict[str, str]) -> str:
    """The repository a claim speaks of: itself, or the one that owns the artifact it speaks of."""
    subject = str(claim.get("subject_id"))
    return subject if subject.startswith(REPOSITORY_PREFIX) else owner.get(subject, "")


def _cited(edge: dict[str, Any], evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """The sources that evidence the edge's subject itself, not its tests."""
    sources = [evidence[ref]["source_ref"] for ref in edge["evidence_refs"] if ref in evidence]
    return [s for s in sources if s.get("source_path") and not is_test_path(s["source_path"])]


def _uses(edge: dict[str, Any], evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """The sources that show the subject using what the edge names."""
    return [s for s in _cited(edge, evidence) if not no_use(s["source_path"])]


def _source_ref(bundle: Bundle, source: dict[str, Any]) -> str:
    line = source.get("line_number")
    return f"topology:{bundle.packet_id}:{source['source_path']}" + ("" if line is None else f":{line}")


class _Packages:
    """Which repository publishes a package name, over every supplied packet, and what became of each name read."""

    def __init__(self) -> None:
        self.publishers: dict[tuple[str, str], set[str]] = {}
        # (repository, package) -> the repositories it states as the source, and the files that state one.
        self.sources: dict[tuple[str, tuple[str, str]], tuple[set[str], set[str]]] = {}
        self.read = 0
        self.linked = 0
        self.not_linked: dict[str, int] = {}

    def learn(self, bundle: Bundle, owner: dict[str, str], evidence: dict[str, Any]) -> None:
        for claim in bundle.payloads["semantic_claims"]:
            if claim.get("predicate") == PUBLISHED_NAME:
                self._learn_name(claim, _subject(claim, owner), evidence)
            elif claim.get("predicate") in SOURCED_PACKAGES:
                self._learn_source(claim, _subject(claim, owner), evidence)

    def _learn_name(self, claim: dict[str, Any], repository: str, evidence: dict[str, Any]) -> None:
        uses = _uses(claim, evidence)
        if _evidence_refusal(claim.get("confidence") or {}, uses, uses):
            return
        for source in uses:
            if key := package_key(source["source_path"], str(claim.get("object"))):
                self.publishers.setdefault(key, set()).add(repository)

    def _learn_source(self, claim: dict[str, Any], repository: str, evidence: dict[str, Any]) -> None:
        named = _SOURCED_PACKAGE.fullmatch(str(claim.get("object")))
        if named is None:
            return
        for path in (source["source_path"] for source in _uses(claim, evidence)):
            if key := package_key(path, named["package"]):
                slugs, files = self.sources.setdefault((repository, key), (set(), set()))
                slugs.add(f"{REPOSITORY_PREFIX}{named['slug']}".casefold())
                files.add(path)

    def resolve(self, claim: dict[str, Any], repository: str, evidence: dict[str, Any]) -> str | None:
        """The one other repository that publishes the package a claim names, or ``None``; counted either way."""
        self.read += 1
        target, reason = self._publisher(claim, repository, evidence)
        if target is None:
            self.not_linked[reason] = self.not_linked.get(reason, 0) + 1
        else:
            self.linked += 1
        return target

    def _publisher(self, claim: dict[str, Any], repository: str, evidence: dict[str, Any]) -> tuple[str | None, str]:
        sources = [evidence[ref]["source_ref"] for ref in claim["evidence_refs"] if ref in evidence]
        uses = _uses(claim, evidence)
        if reason := _evidence_refusal(claim.get("confidence") or {}, sources, uses):
            return None, reason
        named = NAMED_DEPENDENCIES[claim["predicate"]].fullmatch(str(claim.get("object")))
        keys = {package_key(s["source_path"], named["package"]) for s in uses} if named else {None}
        key = keys.pop()
        if keys or key is None:
            return None, "not a Python or npm manifest"
        publishers = self.publishers.get(key, set())
        slugs, files = self.sources.get((repository, key), (set(), set()))
        if files & {s["source_path"] for s in uses}:
            return None, "the same file states its repository"
        if repository in publishers:
            return None, "published by the same repository"
        if not publishers:
            return None, "published by no supplied repository"
        if len(publishers) > 1:
            return None, "published by more than one supplied repository"
        (target,) = publishers
        if slugs and target.casefold() not in slugs:
            return None, "the repository states another source for it"
        return target, ""

    def account(self) -> dict[str, Any]:
        if self.linked + sum(self.not_linked.values()) != self.read:
            raise LoweringError("package name accounting does not balance")
        return {
            "published": len(self.publishers),
            "read": self.read,
            "linked": self.linked,
            "not_linked": dict(sorted(self.not_linked.items())),
        }


class _Lowering:
    """Accumulates rows and the account of what was not lowered, over every supplied bundle."""

    def __init__(self, bundles: list[Bundle]) -> None:
        self.bundles = sorted(bundles, key=lambda b: (b.packet_id, b.unit))
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in NODE_TYPES}
        self.edges: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in EDGE_TYPES}
        self.skipped: dict[str, int] = {}
        self.edges_read = 0
        self.claims_read = 0
        self.claims_lowered = 0
        self.dependency_rows = 0
        self.claims_skipped: dict[str, int] = {}
        self.packages = _Packages()
        self.revisions: dict[str, str] = {}
        self.capabilities_without_provides = 0
        # For ``reconcile``: the repository and the evidence of each row, and the facts read but not lowered.
        self.basis: dict[str, tuple[str, tuple[str, ...]]] = {}
        self.refused: set[tuple[str, str, str]] = set()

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

    def package_names(self) -> None:
        """Read every packet's package names before any dependency: a name is unique only over all of them."""
        for bundle in self.bundles:
            self.packages.learn(bundle, *_indexes(bundle))

    def edge_rows(self, bundle: Bundle) -> None:
        owner, evidence = _indexes(bundle)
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
            row, reason = self._edge_row(bundle, edge, repository or "", evidence, edge_kind)
            if row is None:
                self.skip(edge, reason)
                self.refused.add((edge_kind, repository or "", target))
                continue
            if edge_kind == "provides":
                provided.add(target)
                self.nodes["capabilities"].setdefault(
                    target, _capability_row(target, records.get(target), edge["edge_id"], bundle)
                )
            self.edges[edge_kind][row["evidence_ref"]] = row
            self.basis[row["evidence_ref"]] = (row["from_id"], tuple(edge["evidence_refs"]))
        self.capabilities_without_provides += len(set(records) - provided)
        self.claim_rows(bundle, owner, evidence)

    def claim_rows(self, bundle: Bundle, owner: dict[str, str], evidence: dict[str, Any]) -> None:
        """Reference records and ``DEPENDS_ON`` rows from the claims that name another described repository."""
        described = {rid.casefold(): rid for rid in self.revisions}  # GitHub names ignore case
        places: dict[tuple[str, str, str, str], dict[int, dict[str, Any]]] = {}
        for claim in sorted(bundle.payloads["semantic_claims"], key=lambda c: str(c["claim_id"])):
            kind, target = _named_repository(claim, described)
            repository = _subject(claim, owner)
            if claim.get("predicate") in NAMED_DEPENDENCIES:
                kind, target = "package", self.packages.resolve(claim, repository, evidence)
            if target is None or target == repository:
                continue
            row, cited = self._stated(bundle, {**claim, "target_id": target}, repository, evidence)
            if row is None:
                self.refused.add(("depends-on", repository, target))
                continue
            self.basis[row["evidence_ref"]] = (row["from_id"], tuple(claim["evidence_refs"]))
            if kind != PRESENCE_KIND:
                self.dependency_rows += 1
                self.edges["depends-on"][row["evidence_ref"]] = row
            for source in cited:
                place = (row["from_id"], row["to_id"], kind, source["source_path"])
                places.setdefault(place, {}).setdefault(source.get("line_number") or 0, row)
        for place, lines in places.items():
            for number, line in enumerate(sorted(lines)):
                self._reference(bundle, lines[line], place, number, line)

    def _stated(
        self, bundle: Bundle, claim: dict[str, Any], repository: str, evidence: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """The row of one claim and the lines that evidence it, or ``(None, [])``; counted either way."""
        self.claims_read += 1
        statement = {**claim, "edge_id": claim["claim_id"]}
        if claim["predicate"] in NAMED_DEPENDENCIES:  # the packet states the name, this tool the repository
            statement["properties"] = {"basis": "inferred"}
        row, reason = self._edge_row(bundle, statement, repository, evidence, "depends-on")
        if row is None:
            key = f"{claim['predicate']} ({reason})"
            self.claims_skipped[key] = self.claims_skipped.get(key, 0) + 1
            return None, []
        self.claims_lowered += 1
        return row, _uses(statement, evidence)

    def _reference(
        self, bundle: Bundle, row: dict[str, Any], place: tuple[str, str, str, str], number: int, line: int
    ) -> None:
        """One record per line that names the repository.

        A file's lines are told apart by their order, not by their number, so a line that only moves keeps its
        record. The first one's identity carries no order: it is the one that every earlier load wrote.
        """
        _, _, kind, path = place
        identity = sha256(canonical([*place, number] if number else list(place)))
        reference_id = f"reference:{identity.removeprefix('sha256:')}"
        record = {
            "reference_id": reference_id,
            "declaring_repository_id": row["from_id"],
            "repository_id": row["to_id"],
            "reference_kind": kind,
            "source_path": path,
            "revision": row["source_revision"],
        }
        record |= {"source_line": line} if line else {}
        self.nodes["references"][reference_id] = (
            record | _provenance(bundle) | {"record_ref": row["evidence_ref"].replace("/", ":semantic-claims#", 1)}
        )
        for entity_type, end in (("reference-declared-in", row["from_id"]), ("reference-to", row["to_id"])):
            ref = f"topology:{bundle.packet_id}/{reference_id}#{entity_type}"
            self.edges[entity_type][ref] = {**row, "from_id": reference_id, "to_id": end, "evidence_ref": ref}
            self.basis[ref] = self.basis[row["evidence_ref"]]

    def _endpoint_refusal(self, repository: str, target: str, edge_kind: str) -> str:
        if repository not in self.revisions:
            return "source repository not described by a supplied packet"
        if edge_kind == "depends-on" and target not in self.revisions:
            return "target repository not described by a supplied packet"
        if edge_kind == "depends-on" and target == repository:
            return "self dependency"
        return ""

    def _edge_row(
        self, bundle: Bundle, edge: dict[str, Any], repository: str, evidence: dict[str, Any], edge_kind: str
    ) -> tuple[dict[str, Any] | None, str]:
        """``(row, "")``, or ``(None, reason)`` for an edge or claim the row contract cannot carry."""
        target = edge["target_id"]
        confidence = edge.get("confidence") or {}
        sources = [evidence[ref]["source_ref"] for ref in edge["evidence_refs"] if ref in evidence]
        cited = _uses(edge, evidence) if edge_kind == "depends-on" else _cited(edge, evidence)
        reason = self._endpoint_refusal(repository, target, edge_kind) or _evidence_refusal(confidence, sources, cited)
        if reason:
            return None, reason
        evidence_ref = f"topology:{bundle.packet_id}/{edge['edge_id']}"
        source_ref = _source_ref(bundle, cited[0])
        if len(evidence_ref) > MAX_EVIDENCE_REF or len(source_ref) > MAX_SOURCE_REF:
            return None, "reference longer than the row contract allows"
        inferred = (edge.get("properties") or {}).get("basis") == "inferred"
        row = {
            "from_id": repository,
            "to_id": target,
            "evidence_ref": evidence_ref,
            "source_ref": source_ref,
            "confidence": LEVEL_CONFIDENCE[confidence["level"]],
            "assertion_status": "inferred" if inferred else "observed",
            "polarity": "positive",
            "source_revision": self.revisions[repository],
        }
        return row, ""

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
    work = _read(bundles)
    return work.payloads(), _account(work)


def _read(bundles: list[Bundle]) -> _Lowering:
    work = _Lowering(bundles)
    work.repositories()
    work.package_names()
    for bundle in work.bundles:
        work.edge_rows(bundle)
    return work


def _account(work: _Lowering) -> dict[str, Any]:
    # Rows from a packet's edges only; those from claims are counted beside them.
    lowered = {t: len(work.edges[t]) for t in ("provides", "depends-on")}
    lowered["depends-on"] -= work.dependency_rows
    kinds: dict[str, int] = {}
    for bundle in work.bundles:
        for name, count in bundle.payload_counts.items():
            if name not in ("repository_records", "edge_records", "capability_records"):
                kinds[name] = kinds.get(name, 0) + count
    kinds["semantic_claims"] -= work.claims_lowered
    account = {
        "edges_read": work.edges_read,
        "edges_lowered": lowered,
        "edges_not_lowered": dict(sorted(work.skipped.items())),
        "dependency_claims_read": work.claims_read,
        "dependency_claims_lowered": work.claims_lowered,
        "dependency_claims_not_lowered": dict(sorted(work.claims_skipped.items())),
        "package_names": work.packages.account(),
        "capability_records_without_a_lowered_provides": work.capabilities_without_provides,
        "payload_records_not_lowered": dict(sorted(kinds.items())),
    }
    if sum(lowered.values()) + sum(work.skipped.values()) != work.edges_read:
        raise LoweringError("edge accounting does not balance")  # every edge read is lowered or counted
    return account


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


def _rows_of(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for payload in payloads if payload["entity_type"] == entity_type for row in payload["batch"]]


def _fact(row: dict[str, Any]) -> tuple[str, str]:
    """The logical edge within one relationship type. Edge ids are not used: a Topology edge id covers the
    asserted object (a pinned workflow revision, for one), so it moves while the relation stays."""
    return row["from_id"], row["to_id"]


def superseded_withdrawals(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Withdrawal payloads for the evidence of ``previous`` that ``current`` supersedes.

    A row qualifies only when a newer publication of its source repository states the same fact under other
    evidence. ``evidence_version`` is that publication's time in seconds: deterministic, and later for every
    later publication. Send these after the current batches, so that no fact is ever without a live edge.
    """
    before = {r["repository_id"]: r for r in _rows_of(previous, "repositories")}
    after = {r["repository_id"]: r for r in _rows_of(current, "repositories")}
    # An edge from a RepositoryReference is stated by the repository that declares the reference.
    declaring = {r["reference_id"]: r["declaring_repository_id"] for r in _rows_of(previous, "references")}
    out = []
    for entity_type, edge_type in EDGE_TYPES.items():
        rows = _rows_of(current, entity_type)
        restated, kept = {_fact(r) for r in rows}, {r["evidence_ref"] for r in rows}
        batch = []
        for row in sorted(_rows_of(previous, entity_type), key=lambda r: r["evidence_ref"]):
            if _fact(row) not in restated or row["evidence_ref"] in kept:
                continue
            repository = declaring.get(row["from_id"], row["from_id"])
            published = datetime.fromisoformat(after[repository]["observed_at"])
            if published <= datetime.fromisoformat(before[repository]["observed_at"]):
                raise LoweringError(f"{repository}: the current publication is not newer than the previous one")
            batch.append(
                {
                    "relationship_type": edge_type,
                    "evidence_ref": row["evidence_ref"],
                    "from_id": row["from_id"],
                    "to_id": row["to_id"],
                    "evidence_version": int(published.timestamp()),
                    "op": "withdraw",
                    "reason": WITHDRAWAL_REASON,
                }
            )
        out += [
            {"entity_type": entity_type, "batch": batch[i : i + MAX_BATCH]} for i in range(0, len(batch), MAX_BATCH)
        ]
    return out


def _seconds(published_at: str) -> int:
    """A publication's time as the row contract's ``evidence_version``: later for every later publication."""
    return int(datetime.fromisoformat(published_at).timestamp())


def _statement(record: dict[str, Any]) -> str | None:
    """What one evidence record says of its source, without where: subject, predicate and object."""
    value = record.get("value")
    if not isinstance(value, dict) or None in (record.get("subject_id"), value.get("predicate"), value.get("object")):
        return None
    return sha256(canonical([record["subject_id"], value["predicate"], value["object"]]))


class _Observation:
    """What the newest packet of one repository says, and how much of its source each extractor family read."""

    def __init__(self, bundle: Bundle, repository: str) -> None:
        self.packet_id = bundle.packet_id
        self.publication = bundle.publication
        self.version = _seconds(bundle.publication["published_at"])
        self.evidence = {e["evidence_id"]: e for e in bundle.payloads["evidence"]}
        records = [r for r in bundle.payloads.get(COVERAGE, []) if r["scope_id"] == repository]
        self.coverage: dict[str, Any] | None = records[0] if len(records) == 1 else None

    def head(self) -> dict[str, Any]:
        return {"packet_id": self.packet_id, **self.publication}

    def basis(self, refs: tuple[str, ...]) -> dict[str, Any]:
        """The one family that read all of this evidence, or why none can be named. Never guessed from a kind."""
        record = self.coverage
        if record is None:
            return {"family": None, "because": "the packet that stated it carries no coverage"}
        if _tree(record) is None:
            return {"family": None, "because": "the coverage of the packet that stated it is bound to no source tree"}
        extractors, statements = set(), set()
        for ref in refs:
            found = self.evidence.get(ref) or {}
            value, statement = found.get("value"), _statement(found)
            extractor = value.get("extractor_id") if isinstance(value, dict) else None
            source = (found.get("source_ref") or {}).get("packet_id")
            if not extractor or statement is None or source != record["source_packet_id"]:
                return {"family": None, "because": "its evidence names no extractor of the covered source"}
            extractors.add(extractor)
            statements.add(statement)
        families = [f for f in record["families"] if extractors & set(f["extractor_ids"])]
        if len(families) != 1 or not extractors <= set(families[0]["extractor_ids"]):
            return {"family": None, "because": "its evidence does not belong to exactly one extractor family"}
        family = {
            "family_id": families[0]["family_id"],
            "extractor_ids": sorted(extractors),
            "coverage_policy": record["coverage_policy"],
            "exclusion_policy": record.get("exclusion_policy"),
            "files_excluded": _excluded(families[0]),
        }
        return {"family": family, "statements": sorted(statements)}

    def refusal(self, seen: dict[str, Any]) -> str:
        """Why this observation cannot show that evidence last ``seen`` under a family is gone; "" when it can.

        Topology ADR-0041 gate 1: complete, comparable and later. ADR-0078: the same exclusion policy, and no more
        files excluded than when the fact was last present.
        """
        family, record = seen["family"], self.coverage
        if family is None:
            return str(seen["because"])
        if record is None:
            return "the newest packet carries no coverage"
        if _tree(record) is None:
            return "the newest packet's coverage is bound to no source tree"
        if (record["coverage_policy"], record.get("exclusion_policy")) != (
            family["coverage_policy"],
            family["exclusion_policy"],
        ):
            return "the newest packet was read under another policy"
        now = [f for f in record["families"] if f["family_id"] == family["family_id"]]
        if len(now) != 1 or not set(family["extractor_ids"]) <= set(now[0]["extractor_ids"]):
            return "the extractor that stated it is not in the newest packet's family"
        if now[0]["scope_status"] != COMPLETE:
            return f"the family was read {now[0]['scope_status']}"
        before, after = family["files_excluded"], _excluded(now[0])
        if (before is None) != (after is None) or (before is not None and after is not None and after > before):
            return "more files of the family are excluded than when it was last present"
        return ""


@dataclass
class Reconciliation:
    """One run's rows in sending order, what it withdraws, and the evidence that is live after it."""

    batches: list[dict[str, Any]]
    withdrawals: list[dict[str, Any]]
    accepted: list[dict[str, Any]]
    outcomes: list[dict[str, Any]] = field(default_factory=list)


def accepted_from_batches(batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The accepted evidence of a run made without ``--reconcile``: known, but under no family, so never retirable."""
    repositories = {r["repository_id"]: r for r in _rows_of(batches, "repositories")}
    declaring = {r["reference_id"]: r["declaring_repository_id"] for r in _rows_of(batches, "references")}
    rows: list[dict[str, Any]] = [
        {
            "schema": ACCEPTED_SCHEMA,
            "observations": {
                rid: {"packet_id": r["packet_id"], "run_id": r["publication_run_id"], "published_at": r["observed_at"]}
                for rid, r in sorted(repositories.items())
            },
        }
    ]
    for entity_type in EDGE_TYPES:
        for row in _rows_of(batches, entity_type):
            repository = declaring.get(row["from_id"], row["from_id"])
            seen = {"family": None, "because": "the run that stated it recorded no coverage"}
            rows.append(_accepted(entity_type, row, repository, repositories[repository]["observed_at"], seen))
    return rows


def _accepted(
    entity_type: str, row: dict[str, Any], repository: str, published_at: str, seen: dict[str, Any]
) -> dict[str, Any]:
    kept = {key: row[key] for key in ("from_id", "to_id", "evidence_ref")}
    return {"entity_type": entity_type, **kept, "repository_id": repository, "published_at": published_at, "seen": seen}


def _chunks(entity_type: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)]


def _ordered_batches(work: _Lowering, versions: dict[str, int]) -> list[dict[str, Any]]:
    """Batches in the order that keeps every repository readable when a run stops: its new evidence first, and its
    own row, which makes that packet the current one, last. The first rows only give new edges their endpoint."""
    nodes = {
        kind: [{**rows[key], "sync_version": _seconds(rows[key]["observed_at"])} for key in sorted(rows)]
        for kind, rows in work.nodes.items()
    }
    repositories = nodes["repositories"]
    out = _chunks("repositories", [{key: r[key] for key in ("repository_id", "sync_version")} for r in repositories])
    for entity_type in ("capabilities", "references"):
        out += _chunks(entity_type, nodes[entity_type])
    for entity_type in EDGE_TYPES:
        rows = [work.edges[entity_type][key] for key in sorted(work.edges[entity_type])]
        versioned = [{**r, "evidence_version": versions[work.basis[r["evidence_ref"]][0]]} for r in rows]
        out += _chunks(entity_type, versioned)
    return out + _chunks("repositories", repositories)


def _refuse_older(before: dict[str, Any], now: dict[str, _Observation]) -> None:
    for repository in sorted(before.keys() & now.keys()):
        then, seen = _seconds(before[repository]["published_at"]), now[repository]
        if seen.version < then or (seen.version == then and seen.packet_id != before[repository]["packet_id"]):
            raise LoweringError(f"{repository}: the current publication is not newer than the previous one")


def _judge(
    fact: tuple[str, str, str], rows: list[dict[str, Any]], work: _Lowering, seen: _Observation, stated: set[str]
) -> tuple[str, list[dict[str, Any]]]:
    """Why a fact the newest packet does not carry stays, "" when every evidence of it is shown to be gone; and its
    rows as the next run is to know them."""
    if fact in work.refused or any(stated & set(row["seen"].get("statements", ())) for row in rows):
        # It is present here, under a coverage this tool did not tie to it. So the older one no longer says when it
        # was last present, and nothing is compared with it until the fact is lowered again.
        unknown = {"family": None, "because": "it was last stated in a form that is not lowered"}
        because = "the newest packet still states it, but not in a form that is lowered"
        return because, [row | {"seen": row["seen"] | unknown} for row in rows]
    if any(_seconds(row["published_at"]) >= seen.version for row in rows):
        return "no newer observation", rows
    return next(filter(None, (seen.refusal(row["seen"]) for row in rows)), ""), rows


def _outcome(
    fact: tuple[str, str, str], rows: list[dict[str, Any]], seen: _Observation, outcome: str, because: str
) -> dict[str, Any]:
    """One line of ``reconciliation.jsonl``: what became of a fact and the observation that rests on."""
    out: dict[str, Any] = {
        "outcome": outcome,
        "relationship_type": EDGE_TYPES[fact[0]],
        "from_id": fact[1],
        "to_id": fact[2],
        "evidence_refs": sorted(row["evidence_ref"] for row in rows),
        "observation": seen.head() | {"evidence_version": seen.version},
    }
    if because:
        out["because"] = because
    if outcome == "retired":
        out["families"] = [row["seen"]["family"] for row in rows]
    return out


def _unsent(payloads: list[dict[str, Any]], kept: set[str]) -> list[dict[str, Any]]:
    """The previous run's withdrawals, without evidence that this run states again."""
    out = []
    for payload in payloads:
        batch = [row for row in payload["batch"] if row["evidence_ref"] not in kept]
        if batch:
            out.append({"entity_type": payload["entity_type"], "batch": batch})
    return out


def _withdrawals(ended: list[dict[str, Any]], now: dict[str, _Observation]) -> list[dict[str, Any]]:
    """Withdrawal batches, one repository after the other and each in ``WITHDRAWAL_ORDER``."""
    by_place: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for row in sorted(ended, key=lambda r: r["evidence_ref"]):
        place = (row["repository_id"], WITHDRAWAL_ORDER.index(row["entity_type"]))
        by_place.setdefault(place, []).append(
            {
                "relationship_type": EDGE_TYPES[row["entity_type"]],
                **{key: row[key] for key in ("evidence_ref", "from_id", "to_id")},
                "evidence_version": now[row["repository_id"]].version,
                "op": "withdraw",
                "reason": WITHDRAWAL_REASON,
            }
        )
    out: list[dict[str, Any]] = []
    for (_, kind), rows in sorted(by_place.items()):
        out += _chunks(WITHDRAWAL_ORDER[kind], rows)
    return out


def _still_stated(now: dict[str, _Observation], accepted: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Per repository, what its packet states and this tool does not lower (a conflict, a target nobody describes)."""
    lowered = {s for row in accepted for s in row["seen"].get("statements", ())}
    out = {}
    for repository, seen in now.items():
        found = {_statement(record) for record in seen.evidence.values()}
        out[repository] = {statement for statement in found if statement is not None} - lowered
    return out


def reconcile(
    bundles: list[Bundle], previous: list[dict[str, Any]] | None = None, unsent: list[dict[str, Any]] | None = None
) -> tuple[Reconciliation, dict[str, Any]]:
    """Lower ``bundles`` and settle the evidence ``previous`` left live, per fact ``(type, from, to)``.

    Restated under new evidence: the old evidence is withdrawn. Not stated: every evidence of the fact is withdrawn
    when the repository's newest packet is a complete, comparable and later observation of the one family that stated
    it; otherwise the fact stays live, unconfirmed, and is carried to the next run with what it was last seen under,
    or under no known family when the packet states it in a form that is refused.
    A repository without a packet in this run is carried whole. ``unsent`` are the previous run's withdrawals, sent
    again first in case that run stopped before them; the engine ignores one that is not newer.
    """
    work = _read(bundles)
    holder = {r["repository_id"]: b for b in work.bundles for r in b.payloads["repository_records"]}
    now = {repository: _Observation(bundle, repository) for repository, bundle in holder.items()}
    head, *earlier = previous or [{"observations": {}}]
    _refuse_older(head["observations"], now)
    accepted = [
        _accepted(kind, row, repository, now[repository].publication["published_at"], now[repository].basis(refs))
        for kind, rows in work.edges.items()
        for row in rows.values()
        for repository, refs in [work.basis[row["evidence_ref"]]]
    ]
    kept = {row["evidence_ref"] for row in accepted}
    restated = {(row["entity_type"], row["from_id"], row["to_id"]) for row in accepted}
    stated = _still_stated(now, accepted)  # read but not lowered: that is no absence
    lost: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in earlier:
        if row["evidence_ref"] in kept:
            continue
        if row["repository_id"] not in now:
            accepted.append(row)
        else:
            lost.setdefault((row["entity_type"], row["from_id"], row["to_id"]), []).append(row)
    ended: list[dict[str, Any]] = []
    outcomes: list[dict[str, Any]] = []
    for fact, rows in sorted(lost.items()):
        repository = rows[0]["repository_id"]
        seen = now[repository]
        outcome, because, known = "superseded", "", rows
        if fact not in restated:
            because, known = _judge(fact, rows, work, seen, stated[repository])
            outcome = "unconfirmed" if because else "retired"
        outcomes.append(_outcome(fact, rows, seen, outcome, because))
        (accepted if because else ended).extend(known)
    withdrawals = _unsent(unsent or [], kept) + _withdrawals(ended, now)
    observations = head["observations"] | {repository: seen.head() for repository, seen in now.items()}
    vector = {"schema": ACCEPTED_SCHEMA, "observations": dict(sorted(observations.items()))}
    accepted.sort(key=lambda row: (row["entity_type"], row["evidence_ref"]))
    batches = _ordered_batches(work, {repository: seen.version for repository, seen in now.items()})
    return Reconciliation(batches, withdrawals, [vector, *accepted], outcomes), _account(work)


def delta(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """What moved between two runs' manifests and batches, by kind. ``previous`` / ``current``: ``{manifest, batches}``."""
    old, new = previous["manifest"], current["manifest"]
    units = [{i["unit"]: i["packet_id"] for i in m[0]["inputs"]} for m in (old, new)]
    shared = sorted(units[0].keys() & units[1].keys())
    out: dict[str, Any] = {
        "schema": DELTA_SCHEMA,
        "runs": {
            name: {
                "content_sha256": m[-1]["content_sha256"],
                "publications": sorted({f"{i['publication']['run_id']} {i['publication']['published_at']}" for i in m[0]["inputs"]}),
            }
            for name, m in (("previous", old), ("current", new))
        },
        "units": {
            "moved": {u: {"from": units[0][u], "to": units[1][u]} for u in shared if units[0][u] != units[1][u]},
            "reused": [u for u in shared if units[0][u] == units[1][u]],
            "only_in_current": sorted(units[1].keys() - units[0].keys()),
            "only_in_previous": sorted(units[0].keys() - units[1].keys()),
        },
        "nodes": {},
        "edges": {},
        "only_in_previous_means": ONLY_IN_PREVIOUS,
    }  # fmt: skip
    for entity_type, (label, key) in NODE_TYPES.items():
        a, b = ({r[key]: r for r in _rows_of(run["batches"], entity_type)} for run in (previous, current))
        if not a and not b:  # neither run has the kind
            continue
        changed: dict[str, int] = {}
        for node in a.keys() & b.keys():
            for prop in a[node].keys() | b[node].keys():
                if a[node].get(prop) != b[node].get(prop):
                    changed[prop] = changed.get(prop, 0) + 1
        out["nodes"][label] = {
            "in_both": len(a.keys() & b.keys()),
            "added": sorted(b.keys() - a.keys()),
            "only_in_previous": sorted(a.keys() - b.keys()),
            "properties_changed": dict(sorted(changed.items())),
        }
    withdrawable = superseded_withdrawals(previous["batches"], current["batches"])
    for entity_type, edge_type in EDGE_TYPES.items():
        a_rows, b_rows = _rows_of(previous["batches"], entity_type), _rows_of(current["batches"], entity_type)
        if not a_rows and not b_rows:
            continue
        a_facts, b_facts = {_fact(r) for r in a_rows}, {_fact(r) for r in b_rows}
        a_refs, b_refs = {r["evidence_ref"] for r in a_rows}, {r["evidence_ref"] for r in b_rows}
        out["edges"][edge_type] = {
            "facts_in_both": len(a_facts & b_facts),
            "facts_added": sorted(map(list, b_facts - a_facts)),
            "facts_only_in_previous": sorted(map(list, a_facts - b_facts)),
            "evidence_rows": {
                "previous": len(a_refs),
                "current": len(b_refs),
                "unchanged": len(a_refs & b_refs),
                "new": len(b_refs - a_refs),
                "superseded": len(_rows_of(withdrawable, entity_type)),
            },
        }
    return out


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def manifest_rows(
    bundles: list[Bundle],
    payloads: list[dict[str, Any]],
    account: dict[str, Any],
    withdrawals: int = 0,
    retirement: str | None = None,
) -> list[dict]:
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
            **_coverage_statement(b),
        }
        for b in sorted(bundles, key=lambda b: (b.unit, b.packet_id))
    ]  # fmt: skip
    head = {
        "schema": SCHEMA,
        "tenant": TENANT,
        "inputs": inputs,
        "counts": dict(sorted(counts.items())),
        "not_lowered": account,
        "withdrawals_emitted": withdrawals,
        "retirement": retirement or (SUPERSEDED_ONLY if withdrawals else NO_RETIREMENT),
        "evidence_ref_rule": "topology:<packet id>/<edge id>",
        "observation_time": "publication.published_at (the publishing run); packet created_at is never used",
    }
    batches = [
        {"batch": i, "entity_type": p["entity_type"], "rows": len(p["batch"]), "sha256": sha256(canonical(p))}
        for i, p in enumerate(payloads)
    ]
    return [head, *batches, {"content": content, "content_sha256": sha256(canonical(content))}]


TABLE_RULE = "|---|---|"


def _left_out(account: dict[str, Any]) -> int:
    """Dependency statements of any form that stand only in files that show no use."""
    claims, names = account["dependency_claims_not_lowered"], account["package_names"]["not_linked"]
    return sum(
        count
        for key, count in [*claims.items(), *names.items()]
        if key.endswith((*LEFT_OUT, *(f"{w})" for w in LEFT_OUT)))
    )


def _claim_lines(account: dict[str, Any]) -> list[str]:
    read, lowered = account["dependency_claims_read"], account["dependency_claims_lowered"]
    lines = ["", f"Dependency claims read: {read}. Lowered: {lowered}."]
    if account["dependency_claims_not_lowered"]:
        lines += ["", "| Dependency claim (reason) | Count |", TABLE_RULE]
        lines += [f"| {kind} | {count} |" for kind, count in account["dependency_claims_not_lowered"].items()]
    names = account.get("package_names")
    if names is None:  # a manifest written before package names were read has none
        return lines
    lines += [
        "",
        (
            f"Dependencies that name only a package: {names['read']}. Linked to the one supplied repository that "
            f"publishes the name: {names['linked']}. Package names published: {names['published']}."
        ),
    ]
    if names["not_linked"]:
        lines += ["", "| Package name not linked (reason) | Count |", TABLE_RULE]
        lines += [f"| {reason} | {count} |" for reason, count in names["not_linked"].items()]
    return [
        *lines,
        "",
        f"Dependency statements left out as tests, fixtures, test data or stored receipts: {_left_out(account)}.",
    ]


def render_receipt(rows: list[dict], evidence_tag: str = "slice-1") -> str:
    """The receipt as Markdown, derived only from the manifest rows."""
    head, tail = rows[0], rows[-1]
    account = head["not_lowered"]
    lines = [
        "<!-- L9_META",
        "l9_schema: 1",
        "origin: engine-specific",
        "engine: graph",
        "layer: [docs]",
        f"tags: [campaign, l9-domain-operationalization-01, evidence, {evidence_tag}]",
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
    lines += ["", "## Lowered", "", "| Stored | Count |", TABLE_RULE]
    lines += [f"| {label} | {count} |" for label, count in head["counts"].items()]
    lines += ["", "## Not lowered", "", f"Edges read: {account['edges_read']}. Lowered: "]
    lines[-1] += ", ".join(f"{count} {kind}" for kind, count in sorted(account["edges_lowered"].items())) + "."
    lines += ["", "| Edge kind (reason) | Count |", TABLE_RULE]
    lines += [f"| {kind} | {count} |" for kind, count in account["edges_not_lowered"].items()]
    if "dependency_claims_read" in account:  # a manifest written before claims were read has none
        lines += _claim_lines(account)
    lines += [
        "",
        (
            "Capability records with no lowered `PROVIDES` edge (no Capability row): "
            f"{account['capability_records_without_a_lowered_provides']}."
        ),
        "",
        "| Packet payload never lowered | Records |",
        TABLE_RULE,
    ]
    lines += [f"| {name} | {count} |" for name, count in account["payload_records_not_lowered"].items()]
    return "\n".join(lines) + "\n"


def write_jsonl(path: Path, rows: list[dict], evidence_tag: str = "slice-1") -> None:
    meta = {"l9_schema": 1, "origin": "engine-specific", "engine": "graph", "layer": ["docs"],
            "tags": ["campaign", "l9-domain-operationalization-01", "evidence", evidence_tag], "owner": "engine-team",
            "status": "active"}  # fmt: skip
    lines = [json.dumps({"_l9_meta": meta}), *(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _main_reconcile(args: argparse.Namespace) -> int:
    earlier: list[dict[str, Any]] | None = None
    unsent: list[dict[str, Any]] = []
    try:
        root = resolve_root(args.root)
        index = resolve_existing_file_under_root(args.index, root, option="--index")
        out = resolve_under_root(args.out, root, option="--out")
        if args.previous is not None:
            before = resolve_under_root(args.previous, root, option="--previous")
            if (before / "accepted.jsonl").is_file():
                earlier = _read_jsonl(before / "accepted.jsonl")
                unsent = [] if args.previous_complete else _read_jsonl(before / "withdrawals.jsonl")
            else:
                earlier = accepted_from_batches(_read_jsonl(before / "batches.jsonl"))
        bundles = read_index(index, args.bundle_root)
        run, account = reconcile(bundles, earlier, unsent)
    except (LoweringError, PathPolicyError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    rows = manifest_rows(bundles, run.batches, account, sum(len(p["batch"]) for p in run.withdrawals), RECONCILED)
    out.mkdir(parents=True, exist_ok=True)
    for name, content in (
        ("batches", run.batches),
        ("withdrawals", run.withdrawals),
        ("accepted", run.accepted),
        ("reconciliation", run.outcomes),
        ("manifest", rows),
    ):
        write_jsonl(out / f"{name}.jsonl", content, args.evidence_tag)
    (out / "LOWER-RECEIPT.md").write_text(render_receipt(rows, args.evidence_tag), encoding="utf-8")
    outcomes = {
        name: sum(1 for o in run.outcomes if o["outcome"] == name) for name in ("superseded", "retired", "unconfirmed")
    }
    summary = {"counts": rows[0]["counts"], "content_sha256": rows[-1]["content_sha256"], "outcomes": outcomes}
    print(json.dumps(summary, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower accepted Topology Packets into l9-ops sync batches")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one bundle and its publication per line")
    parser.add_argument("--bundle-root", type=Path, required=True, help="Directory the index's bundle paths are under")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl, manifest.jsonl, receipt")
    parser.add_argument("--evidence-tag", default="slice-1", help="Tag in the outputs' L9_META header")
    parser.add_argument("--previous", type=Path, help="An earlier run's --out directory: also write delta.jsonl")
    parser.add_argument(
        "--withdraw-superseded", action="store_true", help="With --previous: also write withdrawals.jsonl"
    )
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help="Versioned rows, withdrawals.jsonl, accepted.jsonl and reconciliation.jsonl, against --previous if given",
    )
    parser.add_argument(
        "--previous-complete",
        action="store_true",
        help="With --reconcile: the previous run was sent to its end, so do not send its withdrawals again",
    )
    parser.add_argument(
        "--root", default=".", help="--index, --previous and --out must stay under it (default: working directory)"
    )
    args = parser.parse_args(argv)
    if args.withdraw_superseded and args.previous is None:
        parser.error("--withdraw-superseded needs --previous")
    if args.reconcile and args.withdraw_superseded:
        parser.error("--reconcile already withdraws superseded evidence")
    if args.previous_complete and not (args.reconcile and args.previous):
        parser.error("--previous-complete needs --reconcile and --previous")
    if args.reconcile:
        return _main_reconcile(args)
    tag = args.evidence_tag
    change: dict[str, Any] | None = None
    withdrawals: list[dict[str, Any]] = []
    try:
        root = resolve_root(args.root)
        index = resolve_existing_file_under_root(args.index, root, option="--index")
        out = resolve_under_root(args.out, root, option="--out")
        bundles = read_index(index, args.bundle_root)
        payloads, account = lower(bundles)
        if args.previous is not None:
            previous = resolve_under_root(args.previous, root, option="--previous")
            earlier = {name: _read_jsonl(previous / f"{name}.jsonl") for name in ("manifest", "batches")}
            change = delta(earlier, {"manifest": manifest_rows(bundles, payloads, account), "batches": payloads})
            if args.withdraw_superseded:
                withdrawals = superseded_withdrawals(earlier["batches"], payloads)
    except (LoweringError, PathPolicyError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    rows = manifest_rows(bundles, payloads, account, sum(len(p["batch"]) for p in withdrawals))
    out.mkdir(parents=True, exist_ok=True)
    write_jsonl(out / "batches.jsonl", payloads, tag)
    write_jsonl(out / "manifest.jsonl", rows, tag)
    (out / "LOWER-RECEIPT.md").write_text(render_receipt(rows, tag), encoding="utf-8")
    if change is not None:
        write_jsonl(out / "delta.jsonl", [change], tag)
    if args.withdraw_superseded:
        write_jsonl(out / "withdrawals.jsonl", withdrawals, tag)
    print(json.dumps({"counts": rows[0]["counts"], "content_sha256": rows[-1]["content_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
