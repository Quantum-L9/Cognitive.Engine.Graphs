"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-facts, releases, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criteria for ``tools/lower_deployment_receipts.py`` (lane DIX-REL-1). Every input is synthetic.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.releases import synthetic as syn
from tools import lower_deployment_receipts as lowering

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
LATER = "2031-01-07T10:00:00Z"
PRIVATE_NAME_SHA256 = "b083cba929f363f69be63b09ecd5c07fd47bd6e7bac567359f1d5c907ecde38e"
LANE_FILES = (
    "docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/lanes/DIX-REL-1.md",
    "tests/fixtures/l9_facts/releases/pack/l9-facts-releases/spec.yaml",
    "tests/fixtures/l9_facts/releases/synthetic.py",
    "tests/integration/test_l9_facts_releases.py",
    "tests/unit/test_lower_deployment_receipts.py",
    "tools/lower_deployment_receipts.py",
)


def _facts_or_refusal(recorder: syn.Recorder, **how: bool) -> Any:
    try:
        return lowering.lower(recorder.index(**how), recorder.root)[0]
    except lowering.LoweringError:
        return "refused"


def test_two_observations_of_one_receipt_give_the_same_facts_in_any_order(tmp_path: Path) -> None:
    """Criterion 4. Both observations verify and name the same receipt; which line comes last must not decide."""
    failed = syn.receipt(syn.C110, LATER, status="FAIL", steps=[syn.restored_step(syn.C100)])
    recorder = syn.first_example(tmp_path)
    recorder.artifact(failed, observed=syn.observation(failed, "unknown"))
    recorder.artifact(failed, observed=syn.observation(failed, "rolled_back"))
    assert _facts_or_refusal(recorder, backwards=True) == _facts_or_refusal(recorder)


def test_a_receipt_that_passed_with_findings_makes_its_release_current(tmp_path: Path) -> None:
    """The lane document says that synthetic receipts cover this status; no other test holds one."""
    recorder = syn.Recorder(tmp_path).artifact(syn.receipt(syn.C100, LATER, status="PASS_WITH_FINDINGS"))
    payloads, _ = lowering.lower(recorder.index(), tmp_path)
    (row,) = next(p["batch"] for p in payloads if p["entity_type"] == "deployment-receipts")
    assert (row["status"], row["makes_current"]) == ("PASS_WITH_FINDINGS", True)
    assert "made-current" in {p["entity_type"] for p in payloads}


@pytest.mark.parametrize("name", LANE_FILES)
def test_no_file_of_the_lane_names_a_private_repository(name: str) -> None:
    """This repository is public. The name is held here as a digest only."""
    words = re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", (ROOT / name).read_text(encoding="utf-8").lower())
    assert PRIVATE_NAME_SHA256 not in {hashlib.sha256(word.encode()).hexdigest() for word in words}
