"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, l9-facts, releases, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

SYNTHETIC recorded inputs for ``tools/lower_deployment_receipts.py``: an invented owner, product, commits and digests, in
the shape their producer writes them. Receipts and observations carry real digests of their own content, so the
tool's verification runs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.lower_topology_packets import canonical, sha256

PACK_ROOT = Path(__file__).resolve().parent / "pack"
TENANT = "l9-facts-releases"
PRODUCT, OWNER_REPO = "widget-press", "example-org/widget-press"
C100, C110, C120, STRAY = "1" * 40, "2" * 40, "3" * 40, "e" * 40


def image(commit: str) -> str:
    return f"ghcr.io/{OWNER_REPO}@{sha256(commit.encode())}"


def receipt(
    commit: str, completed_at: str, *, status: str = "PASS", kind: str = "deployment", **changes: Any
) -> dict[str, Any]:
    """One receipt with a digest of its own content. ``changes`` replace fields before the digest is taken."""
    body = {
        "schema": f"l9.{kind}-receipt/v1",
        "receipt_id": f"synthetic-{commit[:4]}-{completed_at}",
        "request_id": f"request-{completed_at}",
        "project_id": PRODUCT,
        "environment": "production",
        "status": status,
        "started_at": completed_at,
        "completed_at": completed_at,
        "source_commit_sha": commit,
        "image_ref": image(commit),
        "plan_digest": sha256(completed_at.encode()),
        "previous_release": None,
        "steps": [],
        "artifacts": [],
        "unknowns": [] if status == "PASS" else ["database state was not automatically rolled back"],
        **changes,
    }
    return {**body, "receipt_digest": sha256(canonical(body))}


def rollback(to: str, ended: str, completed_at: str, **changes: Any) -> dict[str, Any]:
    previous = {"source_commit_sha": ended, "image_ref": image(ended)}
    return receipt(to, completed_at, kind="rollback", previous_release=previous, **changes)


def restored_step(commit: str) -> dict[str, Any]:
    """The last step of a failed deployment whose automatic rollback put ``commit``'s image back."""
    details = {"error": "synthetic failure", "rollback": {"status": "PASS", "restored_image_ref": image(commit)}}
    return {"step_id": "transaction-failure", "kind": "rollback", "status": "FAIL", "details": details}


def observation(of: dict[str, Any], outcome: str) -> dict[str, Any]:
    evidence = [{"kind": "receipt", "digest": of["receipt_digest"]}, {"kind": "commit", "ref": OWNER_REPO}]
    event = {"event_type": "outcome", "outcome_kind": outcome, "evidence_refs": evidence}
    return {"event": event, "event_digest": sha256(canonical(event))}


class Recorder:
    """Writes recorded inputs and the index that names them, as an operator's recording would."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.entries: list[dict[str, Any]] = []

    def _write(self, name: str, text: str) -> str:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return name

    def artifact(self, *receipts: dict[str, Any], observed: dict[str, Any] | None = None) -> Recorder:
        name = f"artifact-{len(self.entries)}"
        (self.root / name).mkdir()
        for item in receipts:
            slug = item["schema"].removeprefix("l9.").replace("/", "-")
            hexdigest = item["receipt_digest"].removeprefix("sha256:")
            self._write(f"{name}/ledger/{slug}/2031/01/{hexdigest}.json", json.dumps(item, indent=2))
        if observed is not None:
            self._write(f"{name}/latest/observation.json", json.dumps(observed))
        self.entries.append({"kind": "receipt-artifact", "path": name})
        return self

    def index(self, *extra: dict[str, Any], backwards: bool = False, twice: bool = False) -> Path:
        entries = [*self.entries, *extra] * (2 if twice else 1)
        entries = entries[::-1] if backwards else entries
        path = self.root / f"index-{backwards}-{twice}-{len(entries)}.jsonl"
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        return path


def first_example(root: Path) -> Recorder:
    """One product whose production environment runs the commit ``C100``."""
    return Recorder(root).artifact(receipt(C100, "2031-01-02T10:00:00.5Z"))
