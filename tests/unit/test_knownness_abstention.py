"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, knownness, gr-known]
owner: engine-team
status: active
--- /L9_META ---

GR-KNOWN (F-S4-2) without a graph: the flags and their bound, the optional response keys, and how
``_apply_knownness`` reports the Cypher's knownness columns. Real-Neo4j witnesses:
``tests/integration/test_knownness_abstention.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import Settings
from engine.handlers import _apply_knownness
from engine.models.payloads import MatchCandidate

pytestmark = pytest.mark.unit

FEATURE_GATES = Path(__file__).resolve().parents[2] / "docs" / "FEATURE_GATES.md"
FLAGS = ("match_knownness_coverage_enabled", "match_knownness_abstain_enabled")


@pytest.mark.parametrize("name", FLAGS)
def test_flag_defaults_off_and_is_documented_once_in_the_table(name: str) -> None:
    field = Settings.model_fields[name]
    assert field.annotation is bool
    assert field.default is False
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and f"`{name}`" in line
    ]
    assert len(rows) == 1, name
    assert f"`{name.upper()}`" in rows[0]
    assert "| `False` |" in rows[0]


def test_max_unknown_weight_is_bounded() -> None:
    assert Settings.model_fields["match_knownness_max_unknown_weight"].default == 0.4
    for bad in (-0.1, 1.1):
        with pytest.raises(ValueError, match="match_knownness_max_unknown_weight"):
            Settings(match_knownness_max_unknown_weight=bad)


def _row(**extra: Any) -> dict[str, Any]:
    return {
        "entity_ref": "l9-org:C1",
        "eligible": True,
        "score": 0.1667,
        "score_scale": "0_to_1",
        "rank": 1,
        "failed_gates": [],
        "feature_contributions": [],
        "missing_evidence": [],
        **extra,
    }


def test_the_response_keys_are_optional_and_bounded() -> None:
    assert MatchCandidate.model_validate(_row()).known_weight_fraction is None
    dumped = MatchCandidate.model_validate(_row()).model_dump()
    assert "known_weight_fraction" not in dumped  # absent on the wire unless its flag is on
    assert "abstained" not in dumped
    row = _row(known_weight_fraction=0.5, abstained="insufficient_evidence", eligible=False, rank=None)
    assert MatchCandidate.model_validate(row).abstained == "insufficient_evidence"
    out_of_range = _row(known_weight_fraction=1.5)
    with pytest.raises(ValueError):
        MatchCandidate.model_validate(out_of_range)
    unknown_reason = _row(abstained="other")
    with pytest.raises(ValueError):
        MatchCandidate.model_validate(unknown_reason)


def test_abstained_rows_leave_the_ranking_and_ranked_rows_renumber() -> None:
    rows = [
        _row(rank=1, known_weight_fraction=0.75, knownness_abstained=False),
        _row(rank=2, known_weight_fraction=0.5, knownness_abstained=True),
    ]
    _apply_knownness(rows, coverage=False, abstain=True)
    assert rows[0]["rank"] == 1
    assert "known_weight_fraction" not in rows[0]
    assert "knownness_abstained" not in rows[0]
    assert rows[1] == _row(eligible=False, rank=None, abstained="insufficient_evidence")


def test_coverage_keeps_the_fraction_and_changes_no_rank() -> None:
    rows = [_row(rank=1, known_weight_fraction=0.75), _row(rank=2, known_weight_fraction=None)]
    _apply_knownness(rows, coverage=True, abstain=False)
    assert rows[0]["known_weight_fraction"] == 0.75
    assert "known_weight_fraction" not in rows[1]  # not computable: absent, never null
    assert [r["rank"] for r in rows] == [1, 2]
