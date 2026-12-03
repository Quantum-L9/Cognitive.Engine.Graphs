"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, docs, census, m2-l0, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit findings (M2-L0, PR #654 @ 31d6162a): census evidence must back its claims.

CENSUS.md states that its test ids "witness the behaviour". Two claims do not hold
against the lane base:

1. The M2-P02 row "Inference rule stops firing ('no-findings path retains accepted
   metadata')" cites
   ``tests/unit/test_graph_inference_trigger.py::test_real_change_resends_and_a_return_to_the_accepted_value_retires_pending``.
   That test never reaches the ``no_findings`` decision: its last evaluation is an
   ``emit`` whose status is ``accepted``. It is the roadmap's named failure witness, so
   the cited test must actually exercise ``no_findings`` (or the row must say it is
   source-only, without a test witness).
2. The M2-P06 section calls the admin ``retry: true`` path "the only production caller
   of ``retry_pending``". ``engine/feedback/graph_inference_trigger.py`` (the deferred
   watcher) also calls ``retry_pending``.

Both tests read only repository files; neither runs the engine.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CENSUS = REPO / "docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md"
NO_FINDINGS_ROW = "| Inference rule stops firing"
TEST_ID = re.compile(r"`(tests/[\w/.]+\.py)::(\w+)`")


def _test_body(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    start = re.search(rf"^(?:async )?def {re.escape(name)}\b", source, re.MULTILINE)
    assert start is not None, f"{path.name}::{name} does not exist"
    rest = source[start.end() :]
    end = re.search(r"^(?:@|async def |def |class )", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def test_p02_no_findings_row_cites_a_test_that_reaches_no_findings() -> None:
    rows = [line for line in CENSUS.read_text(encoding="utf-8").splitlines() if line.startswith(NO_FINDINGS_ROW)]
    assert len(rows) == 1, "CENSUS.md must keep exactly one P02 'Inference rule stops firing' row"
    cited = TEST_ID.findall(rows[0])
    if not cited:
        assert "source-only" in rows[0] or "no test" in rows[0], (
            "the row cites no test id, so it must say its evidence is source-only"
        )
        return
    for rel, name in cited:
        body = _test_body(REPO / rel, name)
        assert "no_findings" in body or "NO_FINDINGS" in body, (
            f"{rel}::{name} is cited as the witness for the no-findings path but never "
            "exercises or asserts the no_findings decision"
        )


def test_p06_retry_pending_caller_claim_matches_the_engine() -> None:
    callers = []
    for path in sorted((REPO / "engine").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"\bretry_pending\(", line) and not re.search(r"\bdef retry_pending\(", line):
                callers.append(f"{path.relative_to(REPO)}:{number}")
    text = " ".join(CENSUS.read_text(encoding="utf-8").split())  # the census wraps prose across lines
    if len(callers) > 1:
        assert "only production caller of `retry_pending`" not in text, (
            f"CENSUS.md says the admin retry is the only production caller of retry_pending; callers: {callers}"
        )
