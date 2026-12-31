#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [deployment-receipt, release, lowering, sync, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Lower deployment receipts, release listings and declared deployment profiles into ``sync`` batches.

Offline and deterministic: recorded files in, ordered ``{entity_type, batch}`` payloads and an account of what was not
lowered out. It sends nothing.

    python tools/lower_deployment_receipts.py --index INDEX.jsonl --out OUT_DIR [--root DIR]

``INDEX.jsonl`` holds one JSON object per recorded input; every path is under ``--root``::

    {"kind": "receipt-artifact", "path": "<an unpacked receipts artifact>"}
    {"kind": "receipt-artifact", "path": "<its name>", "expired": true}
    {"kind": "release-listing", "path": "<file>"}
    {"kind": "profile", "path": "<deployment.yaml>", "release_contract": "<release.json, optional>",
     "repository": "<owner>/<name>", "revision": "<commit>", "committed_at": "<that commit's time>"}

A release listing is ``{"repository", "observed_at", "complete", "releases": [...]}``. Each release is GitHub's own
object with ``tag_commit_sha``, the commit its tag names, beside it. ``complete`` is true only when every page was read.

Rules, each one tested in ``tests/unit/test_lower_deployment_receipts.py``:

* A receipt is read only when its own digest verifies; one that does not is refused by name, and so is the whole run.
* Every node is immutable under its key and every edge under its ``evidence_ref``. What is current is read from the
  newest observation when the question is asked (``DECLARED``, ``RELEASED``, ``DEPLOYED``), so neither the order nor the
  repetition of the inputs, nor a late load of an older run, can change an answer.
* Only a passing deployment or a passing rollback makes its own image the deployed one. Any other receipt records an
  attempt. What it left behind is open, unless the producer's observation of the same receipt states it. Observations
  that disagree are all kept, and leave it open.
* The deployment producer also writes a rollback receipt when it recovers a failed first deployment. That one names no
  ``previous_release`` and carries the failed release's own image, so it makes nothing current.
* ``previous_release`` of a deployment receipt is the release to return to, which is not always the one that ran. It is
  not lowered. In a rollback receipt it is the release that the rollback ended.
* A receipt that is missing or expired gives no row and ends nothing. A draft is not a release.
* A newer profile of a repository ends every target it no longer declares, also those of a product it no longer names,
  because a profile is read whole. A newer listing ends a release it no longer lists only when it was read to its last
  page, or when it shows the same tag with other content. A deployed commit is matched to live releases only.
* That no release matches needs a complete listing, at least as new as the deployment and newer than every listing that
  showed a release of the commit. Otherwise the match is not known.
* A profile's hosts, addresses, keys and commands, and a receipt's steps and error texts, are not lowered.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.lower_topology_packets import MAX_BATCH, canonical, sha256
from tools.path_policy import PathPolicyError, resolve_existing_file_under_root, resolve_root, resolve_under_root

SCHEMA = "l9-facts.release-lower/v1"
DEPLOYMENT, ROLLBACK = "l9.deployment-receipt/v1", "l9.rollback-receipt/v1"
PROFILE_SCHEMA = "l9.deployment-profile/v2"
RELEASE_SCHEMA = "l9.release/v1"
SUCCEEDED = frozenset({"PASS", "PASS_WITH_FINDINGS"})
STATUSES = SUCCEEDED | {"BLOCKED", "FAIL", "UNKNOWN"}
COMPLETE, PARTIAL = "complete", "partial"
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "repositories": ("Repository", "repository_id"),
    "source-commits": ("SourceCommit", "commit_id"),
    "deployment-targets": ("DeploymentTarget", "target_id"),
    "deployment-receipts": ("DeploymentReceipt", "receipt_ref"),
    "outcome-observations": ("OutcomeObservation", "observation_id"),
    "deployment-profiles": ("DeploymentProfile", "profile_id"),
    "release-listings": ("ReleaseListing", "listing_id"),
    "product-releases": ("ProductRelease", "release_id"),
}
EDGE_TYPES = {  # entity_type -> relationship type; what an observation holds is sent before the edge that makes it count
    "made-current": "MADE_CURRENT",
    "attempted": "ATTEMPTED",
    "rolled-back-from": "ROLLED_BACK_FROM",
    "recorded-for": "RECORDED_FOR",
    "observes": "OBSERVES",
    "tags-commit": "TAGS_COMMIT",
    "lists": "LISTS",
    "listing-of": "LISTING_OF",
    "declares": "DECLARES",
    "profile-in": "PROFILE_IN",
}
_COMMIT = re.compile(r"[a-f0-9]{40}")
_IMAGE = re.compile(r"\S+@sha256:[a-f0-9]{64}")
_NAME = re.compile(r"[a-z][a-z0-9-]{1,63}")
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
_VERSION = re.compile(r"v\d+\.\d")

# ── The three questions, for one $product_id ─────────────────────────────
# ``status`` is read from the stored observations. confirmed: the newest observation of the subject states the fact.
# unconfirmed: it was observed, and the newest observation neither states nor ends it. retired: ``ended_by`` ended it.

DECLARED = """
MATCH (r:Repository)<-[:PROFILE_IN]-(p:DeploymentProfile {product_id: $product_id})-[d:DECLARES]->(t:DeploymentTarget)
WITH r, t, p, d ORDER BY p.observed_at DESC, p.profile_id DESC
WITH r, t, collect({profile: p, ref: d.evidence_ref})[0] AS last
OPTIONAL MATCH (r)<-[:PROFILE_IN]-(newer:DeploymentProfile) WHERE newer.observed_at > last.profile.observed_at
WITH t, last, newer ORDER BY newer.observed_at, newer.profile_id
WITH t, last, collect(newer.profile_id)[0] AS ended_by
WITH t, last, ended_by ORDER BY ended_by IS NOT NULL, last.profile.observed_at DESC
WITH t, collect({last: last, ended_by: ended_by})[0] AS best
RETURN t.environment AS environment,
       CASE WHEN best.ended_by IS NULL THEN 'confirmed' ELSE 'retired' END AS status,
       best.last.profile.revision AS revision, best.last.profile.observed_at AS observed_at,
       best.last.ref AS evidence_ref, best.ended_by AS ended_by
ORDER BY environment
"""

RELEASED = """
MATCH (:DeploymentProfile {product_id: $product_id})-[:PROFILE_IN]->(r:Repository)<-[:LISTING_OF]-(l:ReleaseListing)
WITH DISTINCT r, l ORDER BY l.observed_at DESC, l.listing_id DESC
WITH r, collect(l) AS listings
UNWIND listings AS listing
MATCH (listing)-[s:LISTS]->(release:ProductRelease)
WITH listings, release, collect({listing: listing, ref: s.evidence_ref})[0] AS last
WITH release, last, [l IN listings WHERE l.observed_at > last.listing.observed_at] AS newer
WITH release, last, newer, [l IN newer WHERE l.coverage = 'complete'
     OR EXISTS { (l)-[:LISTS]->(:ProductRelease {release_ref: release.release_ref}) }] AS whole
RETURN release.version AS version, release.release_ref AS release_ref, release.commit_sha AS commit_sha,
       release.prerelease AS prerelease, release.published_at AS published_at,
       CASE WHEN size(newer) = 0 THEN 'confirmed' WHEN size(whole) > 0 THEN 'retired' ELSE 'unconfirmed' END AS status,
       last.listing.observed_at AS observed_at, last.listing.coverage AS coverage, last.ref AS evidence_ref,
       CASE WHEN size(whole) = 0 THEN null ELSE whole[-1].listing_id END AS ended_by
ORDER BY published_at DESC, release_ref
"""

DEPLOYED = """
MATCH (t:DeploymentTarget {product_id: $product_id})
OPTIONAL MATCH (t)<-[:RECORDED_FOR]-(r:DeploymentReceipt)
OPTIONAL MATCH (r)<-[:OBSERVES]-(o:OutcomeObservation)
WITH t, r, collect(DISTINCT o.outcome) AS stated
WITH t, r, CASE size(stated) WHEN 0 THEN 'unknown' WHEN 1 THEN stated[0] ELSE 'disagreed' END AS outcome
ORDER BY r.observed_at DESC, r.receipt_ref DESC
WITH t, collect(r) AS receipts, collect({receipt: r, outcome: outcome}) AS told
WITH t, receipts, [r IN receipts WHERE r.makes_current][0] AS held,
     [x IN told WHERE x.receipt.makes_current OR x.outcome <> 'no_effect'][0] AS last
WITH t, receipts, held, last.receipt AS telling, last.outcome AS outcome
OPTIONAL MATCH (held)-[m:MADE_CURRENT]->(c:SourceCommit)
OPTIONAL MATCH (c)<-[:TAGS_COMMIT]-(release:ProductRelease)<-[:LISTS]-(seen:ReleaseListing)-[:LISTING_OF]->(r:Repository)
WITH t, receipts, held, telling, outcome, m, c, release, r, max(seen.observed_at) AS seen
WITH t, receipts, held, telling, outcome, m, c, release, EXISTS {
       MATCH (r)<-[:LISTING_OF]-(newer:ReleaseListing) WHERE newer.observed_at > seen AND (newer.coverage = 'complete'
       OR EXISTS { (newer)-[:LISTS]->(:ProductRelease {release_ref: release.release_ref}) }) } AS ended
WITH t, receipts, held, telling, outcome, m, c, collect(CASE WHEN NOT ended THEN release END) AS releases,
     collect(CASE WHEN ended THEN release.release_ref END) AS ended_release_refs
RETURN t.environment AS environment,
       CASE WHEN held IS NULL THEN 'not_observed'
            WHEN telling = held AND outcome <> 'disagreed' THEN 'confirmed'
            WHEN outcome = 'rolled_back' AND telling.restored_image_ref = held.image_ref THEN 'confirmed'
            ELSE 'unconfirmed' END AS status,
       c.commit_sha AS commit_sha, held.image_ref AS image_ref, held.kind AS kind, held.observed_at AS observed_at,
       m.evidence_ref AS evidence_ref,
       [x IN releases | x.version] AS versions, [x IN releases | x.release_ref] AS release_refs, ended_release_refs,
       CASE WHEN held IS NULL THEN null
            WHEN size(releases) > 0 THEN 'matched'
            WHEN EXISTS { (:DeploymentProfile {product_id: $product_id})-[:PROFILE_IN]->(:Repository)
                          <-[:LISTING_OF]-(l:ReleaseListing)
                          WHERE l.coverage = 'complete' AND l.observed_at >= held.observed_at AND NOT EXISTS {
                            (c)<-[:TAGS_COMMIT]-(:ProductRelease)<-[:LISTS]-(later:ReleaseListing)
                            WHERE later.observed_at >= l.observed_at } } THEN 'no_matching_release'
            ELSE 'not_known' END AS release_match,
       receipts[0].receipt_ref AS newest_receipt, receipts[0].status AS newest_receipt_status
ORDER BY environment
"""


class LoweringError(ValueError):
    """The recorded inputs cannot be lowered as given."""


def newest_release(released: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest published release of ``RELEASED``'s rows that is neither ended nor a pre-release."""
    live = (row for row in released if row["status"] != "retired" and not row["prerelease"])
    return max(live, key=lambda row: (row["published_at"], row["release_ref"]), default=None)


def _differences_of(row: dict[str, Any], stated: dict[str, str], newest: dict[str, Any] | None) -> list[str]:
    declared = stated.get(row["environment"]) == "confirmed"
    if row["status"] == "not_observed":
        return ["declared_and_no_deployment_observed"] if declared else []
    found = []
    if not stated:
        found.append("declaration_not_known")
    elif not declared:
        found.append("deployed_and_not_declared")
    if row["release_match"] == "no_matching_release":
        found.append("deployed_commit_matches_no_release")
    elif row["release_match"] == "not_known":
        found.append("release_match_not_known")
    elif newest and row["versions"] and newest["release_ref"] not in row["release_refs"]:
        found.append("deployed_is_not_the_newest_release")
    return found


def differences(
    declared: list[dict[str, Any]], released: list[dict[str, Any]], deployed: list[dict[str, Any]]
) -> list[dict[str, str]]:
    """Where the three answers differ or cannot be compared, per environment. It names what differs and never why."""
    stated = {row["environment"]: row["status"] for row in declared}
    newest = newest_release(released)
    return [
        {"environment": row["environment"], "difference": name}
        for row in deployed
        for name in _differences_of(row, stated, newest)
    ]


def _time(value: Any, where: str) -> str:
    """One fixed-width UTC form, so that the stored text sorts as the time does."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise LoweringError(f"{where}: not an ISO-8601 time: {value!r}") from exc
    if moment.tzinfo is None:
        raise LoweringError(f"{where}: the time needs a UTC offset: {value!r}")
    return moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _match(form: re.Pattern[str], value: Any, where: str) -> str:
    if not isinstance(value, str) or not form.fullmatch(value):
        raise LoweringError(f"{where}: unexpected value {value!r}")
    return value


def _object(data: bytes, where: str) -> dict[str, Any]:
    try:
        document = json.loads(data)
    except ValueError as exc:
        raise LoweringError(f"{where}: not JSON") from exc
    if not isinstance(document, dict):
        raise LoweringError(f"{where}: not a JSON object")
    return document


def verify_receipt(document: dict[str, Any], where: str) -> str:
    """The receipt's digest, or a refusal that names the receipt."""
    computed = sha256(canonical({key: value for key, value in document.items() if key != "receipt_digest"}))
    if document.get("receipt_digest") != computed:
        raise LoweringError(
            f"{where}: receipt {document.get('receipt_digest')} does not verify, its content is {computed}"
        )
    return computed


def observed_receipt(observation: dict[str, Any], digests: set[str], where: str) -> str:
    """The digest of the receipt, of the same artifact, that a verified observation is about."""
    event = observation.get("event")
    if not isinstance(event, dict) or observation.get("event_digest") != sha256(canonical(event)):
        raise LoweringError(f"{where}: the observation's digest does not verify")
    named = {ref.get("digest") for ref in event.get("evidence_refs", []) if ref.get("kind") == "receipt"}
    if len(named) != 1 or not named <= digests:
        raise LoweringError(f"{where}: the observation names no receipt of its own artifact")
    return str(named.pop())


def _restored_image(receipt: dict[str, Any]) -> str | None:
    """The image that a failed deployment's automatic rollback states it restored."""
    for step in receipt.get("steps") or []:
        restored = (step.get("details") or {}).get("rollback")
        if step.get("kind") == "rollback" and isinstance(restored, dict) and restored.get("status") == "PASS":
            image = restored.get("restored_image_ref")
            return image if isinstance(image, str) else None
    return None


@dataclass
class Facts:
    """Rows by key, and the account of what gave none."""

    nodes: dict[str, dict[str, dict[str, Any]]] = field(default_factory=lambda: {t: {} for t in NODE_TYPES})
    edges: dict[str, dict[str, dict[str, Any]]] = field(default_factory=lambda: {t: {} for t in EDGE_TYPES})
    read: Counter[str] = field(default_factory=Counter)
    not_lowered: Counter[str] = field(default_factory=Counter)

    def node(self, entity_type: str, row: dict[str, Any]) -> str:
        key = str(row[NODE_TYPES[entity_type][1]])
        if self.nodes[entity_type].setdefault(key, row) != row:
            raise LoweringError(f"{key}: two inputs describe it differently")
        return key

    def edge(self, entity_type: str, ends: tuple[str, str], evidence: str, source: str, **extra: Any) -> None:
        ref = f"{evidence}/{EDGE_TYPES[entity_type]}" + (f"/{extra.pop('part')}" if "part" in extra else "")
        row = {
            "from_id": ends[0],
            "to_id": ends[1],
            "evidence_ref": ref,
            "source_ref": source,
            "confidence": 1.0,
            "assertion_status": "observed",
            "polarity": "positive",
        }
        self.edges[entity_type][ref] = row | extra

    def repository(self, name: Any, where: str) -> str:
        slug = _match(_SLUG, name, f"{where}: repository")
        for known in self.nodes["repositories"]:
            if known.casefold() == f"repo:{slug}".casefold() and known != f"repo:{slug}":
                raise LoweringError(f"{where}: {slug} is spelled differently elsewhere ({known})")
        return self.node("repositories", {"repository_id": f"repo:{slug}"})

    def commit(self, sha: Any, where: str) -> str:
        value = _match(_COMMIT, sha, f"{where}: commit")
        return self.node("source-commits", {"commit_id": f"commit:{value}", "commit_sha": value})

    def target(self, product: Any, environment: Any, where: str) -> str:
        product = _match(_NAME, product, f"{where}: project_id")
        environment = _match(_NAME, environment, f"{where}: environment")
        row = {"target_id": f"target:{product}/{environment}", "product_id": product, "environment": environment}
        return self.node("deployment-targets", row)

    def receipt(self, document: dict[str, Any], where: str) -> None:
        digest = verify_receipt(document, where)
        self.read["receipts"] += 1
        schema, status, previous = document.get("schema"), document.get("status"), document.get("previous_release")
        if schema not in (DEPLOYMENT, ROLLBACK):
            self.not_lowered[f"receipt {schema}"] += 1
            return
        if status not in STATUSES:
            raise LoweringError(f"{where}: receipt {digest} has the unknown status {status!r}")
        kind = "deployment"
        if schema == ROLLBACK:
            kind = "rollback" if previous else "first_deploy_recovery"
        current = status in SUCCEEDED and kind != "first_deploy_recovery"
        target = self.target(document.get("project_id"), document.get("environment"), where)
        commit = self.commit(document.get("source_commit_sha"), where)
        ref = f"receipt:{digest}"
        row = {
            "receipt_ref": ref,
            "kind": kind,
            "status": status,
            "makes_current": current,
            "image_ref": _match(_IMAGE, document.get("image_ref"), f"{where}: image_ref"),
            "started_at": _time(document.get("started_at"), where),
            "observed_at": _time(document.get("completed_at"), where),
        }
        restored = None if current else _restored_image(document)
        self.node("deployment-receipts", row | ({"restored_image_ref": restored} if restored else {}))
        source = f"deployment-producer:{kind if kind == 'deployment' else 'rollback'}-receipt-v1/{digest.removeprefix('sha256:')}"
        self.edge("recorded-for", (ref, target), ref, source)
        self.edge("made-current" if current else "attempted", (ref, commit), ref, source)
        if current and kind == "rollback" and isinstance(previous, dict):
            ended = self.commit(previous.get("source_commit_sha"), f"{where}: previous_release")
            self.edge("rolled-back-from", (ref, ended), ref, source)

    def receipt_artifact(self, directory: Path, root: Path) -> None:
        digests = set()
        for path in sorted((directory / "ledger").rglob("*.json")):
            where = path.relative_to(directory).as_posix()
            document = _object(resolve_existing_file_under_root(path, root, option=where).read_bytes(), where)
            self.receipt(document, where)
            digests.add(str(document["receipt_digest"]))
        self.not_lowered["artifact without a receipt"] += not digests
        observation = directory / "latest" / "observation.json"
        if observation.is_file():
            where = f"{directory.name}/latest/observation.json"
            data = resolve_existing_file_under_root(observation, root, option=where).read_bytes()
            document = _object(data, where)
            receipt = f"receipt:{observed_receipt(document, digests, where)}"
            row = {"observation_id": f"observation:{document['event_digest']}"}
            observed = self.node("outcome-observations", row | {"outcome": str(document["event"].get("outcome_kind"))})
            if receipt in self.nodes["deployment-receipts"]:
                self.edge("observes", (observed, receipt), observed, f"deployment-producer:{observed}")

    def release_listing(self, document: dict[str, Any], where: str) -> None:
        repository = self.repository(document.get("repository"), where)
        slug = repository.removeprefix("repo:")
        releases = document.get("releases")
        if not isinstance(releases, list) or not isinstance(document.get("complete"), bool):
            raise LoweringError(f"{where}: a listing states releases and whether it is complete")
        rows = []
        for item in releases:
            self.read["releases"] += 1
            if item.get("draft") is not False or not item.get("published_at"):
                self.not_lowered["draft release"] += 1
                continue
            tag = str(item["tag_name"])
            row: dict[str, Any] = {
                "release_ref": f"{slug}@{tag}",
                "version": tag[1:] if _VERSION.match(tag) else tag,
                "tag": tag,
                "prerelease": bool(item.get("prerelease")),
                "published_at": _time(item["published_at"], f"{where}: {tag}"),
            }
            if item.get("tag_commit_sha"):
                row["commit_sha"] = _match(_COMMIT, item["tag_commit_sha"], f"{where}: {tag}: tag_commit_sha")
            else:
                self.not_lowered["release without its tag's commit"] += 1
            # The content is part of the key: a moved tag or an edited release is another record, never a rewrite.
            rows.append({"release_id": f"release:{slug}@{tag}#{sha256(canonical(row))[7:23]}"} | row)
        head = {
            "repository_id": repository,
            "observed_at": _time(document.get("observed_at"), where),
            "coverage": COMPLETE if document["complete"] else PARTIAL,
        }
        stated = sorted({row["release_id"] for row in rows})
        listing = f"listing:{slug}#{sha256(canonical({**head, 'releases': stated}))[7:23]}"
        self.node("release-listings", {"listing_id": listing, **head})
        self.edge("listing-of", (listing, repository), listing, f"github-releases:{slug}")
        for row in rows:
            release = self.node("product-releases", row)
            source = f"github-release:{row['release_ref']}"
            self.edge("lists", (listing, release), listing, source, part=release.partition("@")[2])
            if "commit_sha" in row:
                self.edge("tags-commit", (release, self.commit(row["commit_sha"], where)), release, source)

    def profile(self, data: bytes, contract: bytes | None, entry: dict[str, Any], where: str) -> None:
        document = yaml.safe_load(data)
        if not isinstance(document, dict) or document.get("schema") != PROFILE_SCHEMA:
            raise LoweringError(f"{where}: not an {PROFILE_SCHEMA} profile")
        repository = self.repository(entry.get("repository"), where)
        slug = repository.removeprefix("repo:")
        project, targets = document.get("project"), document.get("targets")
        if not isinstance(project, dict) or not isinstance(targets, dict) or not targets:
            raise LoweringError(f"{where}: the profile names no project or no target")
        if str(project.get("repository")).casefold() != slug.casefold():
            raise LoweringError(f"{where}: the profile is not {slug}'s own")
        revision = _match(_COMMIT, entry.get("revision"), f"{where}: revision")
        profile = f"profile:{slug}@{revision}"
        row = {
            "profile_id": profile,
            "product_id": _match(_NAME, project.get("id"), f"{where}: project.id"),
            "repository_id": repository,
            "revision": revision,
            "observed_at": _time(entry.get("committed_at"), where),
            "coverage": COMPLETE,
            "content_sha256": sha256(data),
        }
        if contract is not None:
            release = _object(contract, f"{where}: release contract")
            if release.get("schema") != RELEASE_SCHEMA:
                raise LoweringError(f"{where}: the release contract is not {RELEASE_SCHEMA}")
            row |= {"release_adapter": str(release["adapter"]), "version_authority": str(release["version_authority"])}
        self.read["profiles"] += 1
        self.node("deployment-profiles", row)
        source = f"git:{slug}@{revision}:.l9/deployment.yaml"
        self.edge("profile-in", (profile, repository), profile, source, source_revision=revision)
        for environment in targets:
            target = self.target(row["product_id"], environment, where)
            extra = {"part": environment, "source_revision": revision, "assertion_status": "reported"}
            self.edge("declares", (profile, target), profile, f"{source}#targets.{environment}", **extra)

    def payloads(self) -> list[dict[str, Any]]:
        out = []
        for entity_type, by_key in [*self.nodes.items(), *self.edges.items()]:
            rows = [by_key[key] for key in sorted(by_key)]
            out += [
                {"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)
            ]
        return out


def _read_entry(facts: Facts, entry: dict[str, Any], line: str, root: Path) -> None:
    kind, where = entry.get("kind"), str(entry.get("path", ""))
    if not where:
        raise LoweringError(f"{line} names no path")
    if kind == "receipt-artifact" and entry.get("expired") is True:
        facts.not_lowered["expired artifact"] += 1
    elif kind == "receipt-artifact":
        directory = resolve_under_root(where, root, option=line)
        if not directory.is_dir():
            raise LoweringError(f"{line}: {where} is not a directory")
        facts.receipt_artifact(directory, root)
    elif kind == "release-listing":
        path = resolve_existing_file_under_root(where, root, option=line)
        facts.release_listing(_object(path.read_bytes(), where), where)
    elif kind == "profile":
        path = resolve_existing_file_under_root(where, root, option=line)
        contract = entry.get("release_contract")
        if contract is not None:
            contract = resolve_existing_file_under_root(contract, root, option="release_contract").read_bytes()
        facts.profile(path.read_bytes(), contract, entry, where)
    else:
        raise LoweringError(f"{line}: unknown kind {kind!r}")


def read_index(index: Path, root: Path) -> Facts:
    facts = Facts()
    for number, text in enumerate(index.read_text(encoding="utf-8").splitlines(), start=1):
        if text.strip():
            line = f"index line {number}"
            _read_entry(facts, _object(text.encode(), line), line, root)
    return facts


def lower(index: Path, root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ordered ``{entity_type, batch}`` payloads, and the account of the run."""
    facts = read_index(index, root)
    payloads = facts.payloads()
    counts = {NODE_TYPES[t][0]: len(rows) for t, rows in facts.nodes.items() if rows}
    counts |= {EDGE_TYPES[t]: len(rows) for t, rows in facts.edges.items() if rows}
    account = {
        "schema": SCHEMA,
        "read": dict(sorted(facts.read.items())),
        "counts": counts,
        "not_lowered": {name: count for name, count in sorted(facts.not_lowered.items()) if count},
        "content_sha256": sha256(canonical(payloads)),
    }
    return payloads, account


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower deployment receipts, releases and profiles into sync batches")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one recorded input per line")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl and account.json")
    parser.add_argument("--root", default=".", help="Every path must stay under it (default: working directory)")
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
        payloads, account = lower(resolve_existing_file_under_root(args.index, root, option="--index"), root)
    except (LoweringError, PathPolicyError, OSError, KeyError, yaml.YAMLError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "batches.jsonl").write_bytes(b"".join(canonical(payload) + b"\n" for payload in payloads))
    (out / "account.json").write_bytes(canonical(account) + b"\n")
    print(canonical(account).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
