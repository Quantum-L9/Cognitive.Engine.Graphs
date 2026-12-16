"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, pareto, calibration, predecessor-parity]
owner: engine-team
status: active
--- /L9_META ---

Numerical predecessor parity: the Pareto front, front ranks, Pareto weight
discovery and KS drift statistics stay bit-identical to ``main`` at
``8eaa484`` for every pinned case (``tests/fixtures/numerical_golden.py``).

A change that is meant to alter one of these outputs ships behind a flag and
is tested on its own; it never edits this fixture.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.fixtures.numerical_golden import GOLDEN_PATH, PINNED_REVISION, SCHEMA, case_params, output_record, run_case

pytestmark = pytest.mark.unit

_DOCUMENT: dict[str, Any] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
_CASES: list[dict[str, Any]] = _DOCUMENT["cases"]


def test_fixture_is_pinned_to_the_predecessor() -> None:
    assert _DOCUMENT["schema"] == SCHEMA
    assert _DOCUMENT["source"]["revision"] == PINNED_REVISION


def test_case_list_is_unchanged() -> None:
    """The builder's case list is the fixture's, case for case (append-only)."""
    assert [case["params"] for case in _CASES] == case_params()


@pytest.mark.parametrize(
    "case",
    _CASES,
    ids=[f"{c['params']['kind']}-{c['params']['seed']}" for c in _CASES],
)
def test_output_matches_predecessor_exactly(case: dict[str, Any]) -> None:
    input_digest, output = run_case(case["params"])
    assert input_digest == case["input_sha256"], "case inputs drifted; the builder changed"
    record = output_record(output)
    if "value" in case["output"]:
        assert record.get("value") == case["output"]["value"]
    assert record["sha256"] == case["output"]["sha256"]
