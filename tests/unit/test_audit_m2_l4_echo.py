"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2-l4, echo, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit finding (M2-L4, PR #656 @ 22613441): the echo tests do not pin whether the rule re-fires.

SPEC L4-2 requires the derived-echo test to "assert exactly what happens today: whether
``evidence_revision`` changes, whether the rule re-fires, ...". EVIDENCE.md states, for both
the value echo and the derived echo, that "the rule fires again, and its finding is skipped
as ``already_in_graph``" (``engine/feedback/graph_inference_trigger.py:220-222``).

Neither test asserts it. Both assert only ``decision == "no_findings"`` and a changed
``evidence_revision``. ``no_findings`` is also what a rule that did not fire at all yields
(T:343-344), so the tests cannot tell the stated behaviour from its opposite. One way to pin
it: evaluate the stored node with ``trigger.evaluate_entity`` (or read the trigger report) and
assert the ``already_in_graph`` skip for ``infer_geography_from_postal_code``.

This test reads repository files only.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
ECHO = REPO / "tests/integration/m2_echo/test_echo_real_graph.py"
PINNED = (
    "test_p03_value_echo_of_a_ceg_finding_sends_nothing_more",
    "test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support",
)


def _body_without_docstring(source: str, name: str) -> str:
    start = re.search(rf"^async def {re.escape(name)}\b", source, re.MULTILINE)
    assert start is not None, f"{name} does not exist"
    rest = source[start.end() :]
    end = re.search(r"^(?:@|async def |def |class |# ──)", rest, re.MULTILINE)
    body = rest[: end.start()] if end else rest
    return re.sub(r'"""(?:.|\n)*?"""', "", body, count=1)  # the claim must be asserted, not only described


@pytest.mark.parametrize("name", PINNED)
def test_echo_test_pins_that_the_rule_re_fires_and_is_skipped_as_already_in_graph(name: str) -> None:
    code = _body_without_docstring(ECHO.read_text(encoding="utf-8"), name)
    executable = "\n".join(line.split("#", 1)[0] for line in code.splitlines())  # comments are not evidence
    assert "already_in_graph" in executable, (
        f"{name} never asserts the already_in_graph skip, so 'the rule fires again' (EVIDENCE.md, "
        "SPEC L4-2 'whether the rule re-fires') is not pinned: no_findings alone also means the rule did not fire"
    )
