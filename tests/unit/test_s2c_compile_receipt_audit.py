"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, audit, campaign, ceg-domain-neutral-dogfood, s2c]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD: independent audit of lane S2c (PR #669), compile receipt.

Audit notes: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2/AUDIT.md.
The auditor owns this file. The lane builder must not edit, move or delete it.
Each failing test is one finding. Fix the cause the test names; never weaken the test.

The auditor's independent replay reproduced the packet, both SHA256SUMS, the extract and
three arm-ii outputs byte for byte. These checks cover the two claims that did not hold.

* R1. ``arm-ii/claims-ceg-conflicted.summary.jsonl`` records ``filtered_claims_sha256`` without
  recording what it is a digest of (ownership filter, record order, serialization). The
  auditor reproduced the exact 5227-claim set, but no canonical serialization yields the
  recorded digest, so the evidence cannot be independently checked (L9-EVIDENCE-001). The
  extract MANIFEST shows the required shape: it names its ``canonicalization``.
* R2. F2 says the divergence comes from *ignored* working-tree contents and changes only the
  ``paths-omitted`` diagnostic count. An *untracked* file is ingested as a new artifact
  (CEG 1265 -> 1266 artifacts, ``semantic_hash`` ``f9ea0738...`` -> ``06721ee2...``), so a
  packet claiming ``git:<sha>`` can carry content that revision does not hold. The reported
  finding must state that, so its owner is told what the evidence shows.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

S2 = Path(__file__).resolve().parents[2] / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2"
CONFLICTED = S2 / "arm-ii/claims-ceg-conflicted.summary.jsonl"
RECEIPT = S2 / "COMPILE-RECEIPT.md"
ARTIFACT_INGESTED = re.compile(
    r"\bartifacts?\b.{0,80}\b(ingest\w*|added|new)\b|\b(ingest\w*|added|new)\b.{0,80}\bartifacts?\b"
)


def _records(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert "_l9_meta" in json.loads(lines[0])
    return [json.loads(line) for line in lines[1:]]


def test_r1_conflicted_claims_digest_names_what_it_digests() -> None:
    header = _records(CONFLICTED)[0]
    assert "filtered_claims_sha256" in header
    named = [key for key in header if "canonicalization" in key]
    assert named, (
        "R1: filtered_claims_sha256 does not record its input (ownership filter, record order and "
        f"serialization), so it cannot be independently reproduced; header keys: {sorted(header)}"
    )
    definition = " ".join(str(header[key]) for key in named)
    assert "order" in definition or "sort" in definition, definition


def _finding(text: str, label: str) -> str:
    match = re.search(rf"^- \*\*{re.escape(label)}:.*$", text, flags=re.M)
    assert match, label
    return match.group(0)


def test_r2_f2_reports_that_untracked_files_enter_the_packet_as_artifacts() -> None:
    f2 = _finding(RECEIPT.read_text(encoding="utf-8"), "F2")
    message = (
        "R2: F2 reports only ignored contents and a diagnostic-count change; an untracked file is "
        f"ingested as a new artifact under the git:<sha> revision claim: {f2[:200]}"
    )
    assert "untracked" in f2, message
    assert ARTIFACT_INGESTED.search(f2), message
