"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, l9-org, ceg-domain-neutral-dogfood, s3]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S3: the frozen S2 snapshot and the FIRST-PROOF §5 witness variants.

``base()`` is ``s2-snapshot/batches.jsonl`` exactly. Each variant is that snapshot with one named
change, applied in memory; the snapshot files are never edited. W3 and W7 are **controlled**
variants: they test the mechanism and are not evidence about the real snapshot.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

PACK = Path(__file__).resolve().parents[1]
SNAPSHOT = PACK / "s2-snapshot"
TENANT = "l9-org"
OBJECTIVE = "OBJ-1"
DIRECTIONS = ("executable_now", "strategic_unblock")
FLAGS = (  # FIRST-PROOF §5: on in tests only
    "match_consumer_knownness_missing_evidence_enabled",
    "match_consumer_evidence_refs_enabled",
    "match_gate_exclusion_diagnostics_enabled",
    "match_consumer_weighted_contribution_enabled",
)
VOLATILE = ("query_id", "execution_time_ms")  # PREREG §2.2: excluded from "identical"
# W2: a fact outside every traversal. No gate, traversal step or scoring expression reaches Repository.
W2_REPOSITORY = "Quantum-L9/l9-meta-injector"
# W3 (controlled): three capabilities that depend on the one C1 unblocks, so C1's reach exceeds C2's.
W3_DEPENDENTS = ("ceg:outcome-evaluation", "ceg:impact-analysis", "ceg:adaptive-inference")
W3_UPSTREAM = "ceg:relationship-evidence-withdrawal"


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def base() -> list[dict[str, Any]]:
    lines = (SNAPSHOT / "batches.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    return [json.loads(line) for line in lines]


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for p in payloads if p["entity_type"] == entity_type for row in p["batch"]]


def _edge(from_id: str, to_id: str) -> dict[str, Any]:
    ref = f"controlled:W3:DEPENDS_ON:{from_id}->{to_id}"
    return {"from_id": from_id, "to_id": to_id, "evidence_ref": ref, "source_ref": "controlled:s3-w3",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


def variant(name: str) -> list[dict[str, Any]]:
    """The base snapshot with the named witness change."""
    payloads = copy.deepcopy(base())
    if name == "base":
        return payloads
    if name == "w1":  # DQ-3 undecided -> decided (contested, LOWER-RECEIPT L5)
        (dq3,) = [r for r in _rows(payloads, "decisions") if r["decision_id"] == "DQ-3"]
        dq3["decided"] = True
    elif name == "w2":
        (repo,) = [r for r in _rows(payloads, "repositories") if r["repository_id"] == W2_REPOSITORY]
        repo["revision"] = "git:w2-irrelevant"
    elif name == "w3":
        payloads.append({"entity_type": "depends-on", "batch": [_edge(d, W3_UPSTREAM) for d in W3_DEPENDENTS]})
    elif name == "w6":  # same facts; rows reversed in every batch, edge batches reversed (nodes stay first)
        nodes = [p for p in payloads if "evidence_ref" not in p["batch"][0]]
        edges = [p for p in payloads if "evidence_ref" in p["batch"][0]]
        payloads = [{**p, "batch": p["batch"][::-1]} for p in nodes + edges[::-1]]
    elif name == "w7":  # controlled: no candidate has positive known reach, readiness or effort evidence
        payloads = [p for p in payloads if p["entity_type"] not in ("resolves", "delivers")]
    else:
        raise ValueError(name)
    return payloads


def normalized(response: dict[str, Any]) -> dict[str, Any]:
    """The match response without the fields PREREG §2.2 excludes from identity."""
    return {k: v for k, v in response.items() if k not in VOLATILE}
