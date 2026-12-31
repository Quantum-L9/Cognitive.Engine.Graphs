#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [deployment-receipt, lowering, sync, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Lower deployment receipts into ``sync`` batches: what was deployed, and what runs in which environment.

Offline and deterministic: recorded files in, ordered ``{entity_type, batch}`` payloads and an account of what was not
lowered out. It sends nothing.

    python tools/lower_deployment_receipts.py --index INDEX.jsonl --out OUT_DIR [--root DIR]

``INDEX.jsonl`` holds one JSON object per recorded input; every path is under ``--root``::

    {"kind": "receipt-artifact", "path": "<an unpacked receipts artifact of l9-deploy>"}
    {"kind": "receipt-artifact", "path": "<its name>", "expired": true}

Rules, each one tested in ``tests/unit/test_lower_deployment_receipts.py``:

* A receipt is read only when its own digest verifies; one that does not is refused by name, and so is the whole run.
* Every node is immutable under its key and every edge under its ``evidence_ref``. What is current is read from the
  newest observation when the question is asked (``DEPLOYED``), so neither the order nor the
  repetition of the inputs, nor a late load of an older run, can change an answer.
* Only a passing deployment or a passing rollback makes its own image the deployed one. Any other receipt records an
  attempt. What it left behind is open, unless the producer's observation of the same receipt states it.
* l9-deploy also writes a rollback receipt when it recovers a failed first deployment. That one names no
  ``previous_release`` and carries the failed release's own image, so it makes nothing current.
* ``previous_release`` of a deployment receipt is the release to return to, which is not always the one that ran. It is
  not lowered. In a rollback receipt it is the release that the rollback ended.
* A receipt that is missing or expired gives no row and ends nothing.
* A receipt's steps and error texts are not lowered.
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

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.lower_topology_packets import MAX_BATCH, canonical, sha256
from tools.path_policy import PathPolicyError, resolve_existing_file_under_root, resolve_root, resolve_under_root

SCHEMA = "l9-facts.release-lower/v1"
DEPLOYMENT, ROLLBACK = "l9.deployment-receipt/v1", "l9.rollback-receipt/v1"
SUCCEEDED = frozenset({"PASS", "PASS_WITH_FINDINGS"})
STATUSES = SUCCEEDED | {"BLOCKED", "FAIL", "UNKNOWN"}
NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "source-commits": ("SourceCommit", "commit_id"),
    "deployment-targets": ("DeploymentTarget", "target_id"),
    "deployment-receipts": ("DeploymentReceipt", "receipt_ref"),
}
EDGE_TYPES = {  # entity_type -> relationship type
    "recorded-for": "RECORDED_FOR",
    "made-current": "MADE_CURRENT",
    "attempted": "ATTEMPTED",
    "rolled-back-from": "ROLLED_BACK_FROM",
}
_COMMIT = re.compile(r"[a-f0-9]{40}")
_IMAGE = re.compile(r"\S+@sha256:[a-f0-9]{64}")
_NAME = re.compile(r"[a-z][a-z0-9-]{1,63}")

# ── The question, for one $product_id ─────────────────────────────
# ``status`` is read from the stored observations. confirmed: the newest observation of the subject states the fact.
# unconfirmed: it was observed, and the newest observation neither states nor ends it.

DEPLOYED = """
MATCH (t:DeploymentTarget {product_id: $product_id})
OPTIONAL MATCH (t)<-[:RECORDED_FOR]-(r:DeploymentReceipt)
WITH t, r ORDER BY r.observed_at DESC, r.receipt_ref DESC
WITH t, collect(DISTINCT r) AS receipts
WITH t, receipts, [r IN receipts WHERE r.makes_current][0] AS held
WITH t, receipts, held,
     [r IN receipts WHERE r.makes_current OR coalesce(r.stated_outcome, 'unknown') <> 'no_effect'][0] AS telling
OPTIONAL MATCH (held)-[m:MADE_CURRENT]->(c:SourceCommit)
RETURN t.environment AS environment,
       CASE WHEN held IS NULL THEN 'not_observed'
            WHEN telling = held THEN 'confirmed'
            WHEN telling.stated_outcome = 'rolled_back' AND telling.restored_image_ref = held.image_ref THEN 'confirmed'
            ELSE 'unconfirmed' END AS status,
       c.commit_sha AS commit_sha, held.image_ref AS image_ref, held.kind AS kind, held.observed_at AS observed_at,
       m.evidence_ref AS evidence_ref,
       receipts[0].receipt_ref AS newest_receipt, receipts[0].status AS newest_receipt_status
ORDER BY environment
"""


class LoweringError(ValueError):
    """The recorded inputs cannot be lowered as given."""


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


def stated_outcome(observation: dict[str, Any], digests: set[str], where: str) -> tuple[str, str]:
    """``(receipt digest, outcome)`` as the producer observed it, for a receipt of the same artifact."""
    event = observation.get("event")
    if not isinstance(event, dict) or observation.get("event_digest") != sha256(canonical(event)):
        raise LoweringError(f"{where}: the observation's digest does not verify")
    named = {ref.get("digest") for ref in event.get("evidence_refs", []) if ref.get("kind") == "receipt"}
    if len(named) != 1 or not named <= digests:
        raise LoweringError(f"{where}: the observation names no receipt of its own artifact")
    return named.pop(), str(event.get("outcome_kind"))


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
    outcomes: dict[str, str] = field(default_factory=dict)
    read: Counter[str] = field(default_factory=Counter)
    not_lowered: Counter[str] = field(default_factory=Counter)

    def node(self, entity_type: str, row: dict[str, Any]) -> str:
        key = str(row[NODE_TYPES[entity_type][1]])
        if self.nodes[entity_type].setdefault(key, row) != row:
            raise LoweringError(f"{key}: two inputs describe it differently")
        return key

    def edge(self, entity_type: str, ends: tuple[str, str], evidence: str, source: str) -> None:
        ref = f"{evidence}/{EDGE_TYPES[entity_type]}"
        row = {
            "from_id": ends[0],
            "to_id": ends[1],
            "evidence_ref": ref,
            "source_ref": source,
            "confidence": 1.0,
            "assertion_status": "observed",
            "polarity": "positive",
        }
        self.edges[entity_type][ref] = row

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
            "unknowns_stated": len(document.get("unknowns") or []),
        }
        restored = None if current else _restored_image(document)
        self.node("deployment-receipts", row | ({"restored_image_ref": restored} if restored else {}))
        source = f"l9-deploy:{kind if kind == 'deployment' else 'rollback'}-receipt-v1/{digest.removeprefix('sha256:')}"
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
            digest, outcome = stated_outcome(_object(data, where), digests, where)
            self.outcomes[f"receipt:{digest}"] = outcome

    def payloads(self) -> list[dict[str, Any]]:
        for ref, outcome in self.outcomes.items():
            if ref in self.nodes["deployment-receipts"]:
                self.nodes["deployment-receipts"][ref]["stated_outcome"] = outcome
        out = []
        for entity_type, by_key in [*self.nodes.items(), *self.edges.items()]:
            rows = [by_key[key] for key in sorted(by_key)]
            out += [
                {"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)
            ]
        return out


def read_index(index: Path, root: Path) -> Facts:
    facts = Facts()
    for number, line in enumerate(index.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        entry = _object(line.encode(), f"index line {number}")
        kind, where = entry.get("kind"), str(entry.get("path", ""))
        if not where:
            raise LoweringError(f"index line {number} names no path")
        if kind == "receipt-artifact" and entry.get("expired") is True:
            facts.not_lowered["expired artifact"] += 1
        elif kind == "receipt-artifact":
            directory = resolve_under_root(where, root, option=f"index line {number}")
            if not directory.is_dir():
                raise LoweringError(f"index line {number}: {where} is not a directory")
            facts.receipt_artifact(directory, root)
        else:
            raise LoweringError(f"index line {number}: unknown kind {kind!r}")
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
    parser = argparse.ArgumentParser(description="Lower deployment receipts into sync batches")
    parser.add_argument("--index", type=Path, required=True, help="JSON Lines: one recorded input per line")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl and account.json")
    parser.add_argument("--root", default=".", help="Every path must stay under it (default: working directory)")
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
        payloads, account = lower(resolve_existing_file_under_root(args.index, root, option="--index"), root)
    except (LoweringError, PathPolicyError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "batches.jsonl").write_bytes(b"".join(canonical(payload) + b"\n" for payload in payloads))
    (out / "account.json").write_bytes(canonical(account) + b"\n")
    print(canonical(account).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
