"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, audit, m2-l9, ceg-domain-neutral-dogfood]
owner: engine-team
status: active
--- /L9_META ---

Independent audit of PR #666 (M2-L9, relationship-evidence withdrawal contract v1), approved by the
CTO on 2026-12-04. The auditor owns this file, and the builder does not edit it.

D19. ``lanes/M2-L9/SPEC.md`` states that contract v1 "is admitted on both sides". It names the
CEG CTO and "the EIE operator ruled EIE D19 = A on 2026-12-04 at about 23:00 EST". That time was
later than when the claim was audited (2026-12-04, about 17:00 ET). No D19 record exists on EIE
main at the campaign-pinned ``856901f``. The campaign records on main (dogfood CENSUS §A,
M2B-CLOSE:41, VERIFY PREREG F8) still record DQ-3, the joint wire-form decision this contract is,
as open. An admission claim is evidence only when it cites a committed record. This check fails
while the SPEC asserts the admission without one. It is satisfied either by citing the record
coordinate (``<owner>/<repo>@<40-hex sha>:<path>``) or by stating the admission as pending. The
PR stays held for operator decisions D7 and D8 either way.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SPEC = (
    Path(__file__).resolve().parents[2]
    / "docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L9/SPEC.md"
)
ADMISSION_CLAIM = re.compile(r"admitted on both sides|D19\s*=\s*A", re.IGNORECASE)
RECORD_COORDINATE = re.compile(r"Quantum-L9/[A-Za-z0-9._-]+@[0-9a-f]{40}:\S+")


def _paragraphs(text: str) -> list[str]:
    return [" ".join(block.split()) for block in re.split(r"\n\s*\n", text)]


def test_d19_admission_claim_cites_a_committed_record() -> None:
    claims = [p for p in _paragraphs(SPEC.read_text(encoding="utf-8")) if ADMISSION_CLAIM.search(p)]
    uncited = [p[:160] for p in claims if not RECORD_COORDINATE.search(p)]
    assert uncited == [], (
        "D19: SPEC asserts contract v1 admission (EIE D19 = A) without a committed record coordinate; "
        f"the claimed ruling time postdates the audit and no D19 record exists on EIE 856901f: {uncited}"
    )


# M1 (audit of #666 at 8cf44d5, 2026-12-05). The admission lines cite the EIE acceptance record at
# d912ea48, an intermediate head of EIE #558. EIE #558 merged with the record at 079566f7 (EIE main
# eae69ce), and that version changed its authority paragraph. It now says "No D17 ruling is recorded
# in EIE or CEG ... This record relies on the ownership instruction alone". Yet #666's
# CONTRACT-V1-RECONCILIATION §8 still says "ruling D17 = B names EIE as the owner of this
# acceptance". CEG's own DECISION-RECONCILIATION-D15-D19 records D17 as NEVER ASKED. An admission
# line must cite the record as admitted and claim no ruling that record disclaims.

M2_L9 = SPEC.parent
ADMISSION_FILES = (
    M2_L9 / "CONTRACT-V1-RECONCILIATION.md",
    M2_L9 / "SPEC.md",
    M2_L9 / "EVIDENCE.md",
    Path(__file__).resolve().parents[2] / "docs/FEATURE_GATES.md",
)
ADMITTED_RECORD_REV = "079566f7"
SUPERSEDED_RECORD_REV = "d912ea48"
D17_RULING = re.compile(r"D17\s*=\s*B", re.IGNORECASE)


def test_m1_admission_lines_cite_the_admitted_eie_record_and_no_disclaimed_ruling() -> None:
    texts = {path.name: path.read_text(encoding="utf-8") for path in ADMISSION_FILES}
    stale = sorted(name for name, text in texts.items() if SUPERSEDED_RECORD_REV in text)
    ruling = sorted(name for name, text in texts.items() if D17_RULING.search(text))
    assert stale == [], f"M1: admission lines cite the superseded EIE record revision {SUPERSEDED_RECORD_REV}: {stale}"
    assert ruling == [], f"M1: admission lines claim a D17 = B ruling the admitted EIE record disclaims: {ruling}"
    assert ADMITTED_RECORD_REV in texts["CONTRACT-V1-RECONCILIATION.md"], (
        f"M1: CONTRACT-V1-RECONCILIATION §8 does not cite the admitted EIE record revision {ADMITTED_RECORD_REV}"
    )
