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

from tests.fixtures.numerical_golden import GOLDEN_PATH, PINNED_REVISION, SCHEMA, case_id, case_params, pinned_record

pytestmark = pytest.mark.unit

_DOCUMENT: dict[str, Any] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
_CASES: dict[str, str] = _DOCUMENT["cases"]
_PARAMS: list[dict[str, Any]] = case_params()


def test_fixture_is_pinned_to_the_predecessor() -> None:
    assert _DOCUMENT["schema"] == SCHEMA
    assert _DOCUMENT["source"]["revision"] == PINNED_REVISION


def test_case_list_is_unchanged() -> None:
    """The builder's case list is the fixture's, case for case and in order (append-only)."""
    assert [case_id(params) for params in _PARAMS] == list(_CASES)


@pytest.mark.parametrize("params", _PARAMS, ids=[case_id(p) for p in _PARAMS])
def test_output_matches_predecessor_exactly(params: dict[str, Any]) -> None:
    expected_input, expected_output = _CASES[case_id(params)].split(":")
    actual_input, actual_output = pinned_record(params).split(":")
    assert actual_input == expected_input, "case inputs drifted; the builder changed"
    assert actual_output == expected_output, "output differs from the predecessor at 8eaa484"
