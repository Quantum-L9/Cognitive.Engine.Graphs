"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, docs, census, m2-close, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit (M2-CLOSE, PR #663 @ 8b14b420): every test id the close-out cites must resolve (SPEC C-1).

CENSUS.md and CLOSE.md cite tests as ``path::name`` and, after a full path, as a bare ``::name`` that
continues the last path named. The M2-P02 final status line cites
``tests/integration/m2_retraction/test_retraction_real_graph.py::…`` and then
``::test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback``, which by that
convention names a node in the retraction file. The test is defined in
``tests/integration/m2_first_proof/test_first_proof_real_graph.py``, so the cited id does not resolve.

This test reads repository files only.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CAMPAIGN = REPO / "docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26"
CITED = re.compile(r"`(tests/[\w/.]+\.py)?(::\w+)?`")


@pytest.mark.parametrize("doc", ["CENSUS.md", "CLOSE.md"])
def test_every_cited_test_id_resolves(doc: str) -> None:
    text = (CAMPAIGN / doc).read_text(encoding="utf-8")
    last: str | None = None
    unresolved: list[str] = []
    for match in CITED.finditer(text):
        path, node = match.group(1), match.group(2)
        if path:
            last = path
        target = path or last
        if target is None or (not path and not node):
            continue
        file = REPO / target
        if not file.exists():
            unresolved.append(target)
            continue
        if node and not re.search(rf"def {re.escape(node[2:])}\b", file.read_text(encoding="utf-8")):
            unresolved.append(f"{target}{node}")
    assert unresolved == [], f"{doc} cites test ids that do not resolve: {unresolved}"
