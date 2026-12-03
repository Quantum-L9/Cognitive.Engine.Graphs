"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2-l5a, gates, null-semantics, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit finding (M2-L5A, PR #658 @ a79a84c6): the "compiled WHERE is unchanged" witness is a tautology.

SPEC L5A-2 requires a *test* that, with ``match_null_pass_gate_marker_enabled`` off, the response is
byte-identical to ``main``, and the change is in ``engine/gates/compiler.py``, which builds the WHERE
clause every match runs. ``tests/unit/test_m2_p04_knownness.py::test_recording_does_not_change_the_compiled_where_clause``
compiles the same spec twice with the same (changed) compiler and compares the two results, so it
would pass whatever the change did to the clause. No test compares against ``main``.

The auditor compiled every fixture pack's gates per direction on ``main`` (13eb75c6) and at the lane
head: all 19 pack/direction clauses and bound parameters are byte-identical, so the behaviour holds.
The witness must say so. ``main``'s synthneutral clause, for pinning, is ``MAIN_SYNTHNEUTRAL_WHERE``
below (default settings, direction ``request_to_station``).

This test reads repository files only.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
BUILDER = REPO / "tests/unit/test_m2_p04_knownness.py"
WITNESS = "test_recording_does_not_change_the_compiled_where_clause"
MAIN_SYNTHNEUTRAL_WHERE = (
    "((candidate.max_load IS NULL OR $load IS NULL OR (candidate.max_load >= $load))) AND "
    "(($kind_code IS NOT NULL AND (EXISTS { MATCH (candidate)-[rel:HANDLES]->(t:Kind) "
    "WHERE t.code = $kind_code AND rel.direction = $gate_kind_capability_gate_edge0 })))"
)


def _body(source: str, name: str) -> str:
    start = re.search(rf"^def {re.escape(name)}\b", source, re.MULTILINE)
    assert start is not None, f"{name} does not exist"
    rest = source[start.end() :]
    end = re.search(r"^(?:@|async def |def |class )", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def test_the_unchanged_where_witness_compares_against_a_main_baseline() -> None:
    body = _body(BUILDER.read_text(encoding="utf-8"), WITNESS)
    executable = "\n".join(line.split("#", 1)[0] for line in body.splitlines())
    compilations = len(re.findall(r"\.compile_all_gates\(", executable))
    pinned = "MATCH (candidate)-[rel:HANDLES]->(t:Kind)" in executable or "candidate.max_load >= $load" in executable
    assert pinned or compilations < 2, (
        f"{WITNESS} compares two compilations by the same changed compiler ({compilations} calls) and pins no "
        "main baseline, so it cannot detect a change to the compiled WHERE clause (SPEC L5A-2)"
    )
