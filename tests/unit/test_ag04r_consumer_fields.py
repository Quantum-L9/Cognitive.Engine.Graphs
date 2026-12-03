"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, consumer-contract, feature-flags, ag-04r]
owner: engine-team
status: active
--- /L9_META ---

AG-04R: the consumer-field repair flags (R5) and their effect on
``_attach_match_consumer_fields`` without a graph. Real-Neo4j witnesses live in
``tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import Settings, settings

pytestmark = pytest.mark.unit

FLAGS = ("match_consumer_knownness_missing_evidence_enabled", "match_consumer_weighted_contribution_enabled")
FEATURE_GATES = Path(__file__).resolve().parents[2] / "docs" / "FEATURE_GATES.md"


@pytest.mark.parametrize("name", FLAGS)
def test_r5_flag_is_a_bool_that_defaults_off(name: str) -> None:
    field = Settings.model_fields[name]
    assert field.annotation is bool
    assert field.default is False


@pytest.mark.parametrize("name", FLAGS)
def test_r5_flag_is_documented_in_feature_gates(name: str) -> None:
    text = FEATURE_GATES.read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if f"`{name}`" in line]
    assert len(rows) == 1, name
    assert f"`{name.upper()}`" in rows[0]
    assert "| `False` |" in rows[0]


def _rows() -> list[dict[str, Any]]:
    return [
        {
            "candidate": {"action_id": "known"},
            "score": 0.3,
            "dimension_scores": {"utility": 0.6, "fit": 0.0},
            "dimension_known": {"utility": True, "fit": True},
            "absent_sources": [],
        },
        {
            "candidate": {"action_id": "unknown-fit"},
            "score": 0.2,
            "dimension_scores": {"utility": 0.4, "fit": 0.0},
            "dimension_known": {"utility": True, "fit": False},
            "absent_sources": [],
        },
    ]


def _attach(rows: list[dict[str, Any]], weights: dict[str, float]) -> list[dict[str, Any]]:
    from engine.handlers import _attach_match_consumer_fields

    spec: Any = type(
        "Spec", (), {"ontology": type("O", (), {"nodes": []})(), "queryschema": type("Q", (), {"fields": []})()}
    )()
    _attach_match_consumer_fields(
        rows,
        id_property="action_id",
        active_dimensions=["utility", "fit"],
        normalized=False,
        domain_spec=spec,
        query={},
        candidate_label="Action",
        effective_weights=weights,
    )
    return rows


def _contributions(row: dict[str, Any]) -> list[tuple[str, float]]:
    return [(c["feature_id"], c["contribution"]) for c in row["feature_contributions"]]


WEIGHTS = {"utility": 0.5, "fit": 0.5}


def test_flags_off_keep_the_previous_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FLAGS:
        monkeypatch.setattr(settings, name, False)
    known, unknown = _attach(_rows(), WEIGHTS)
    assert _contributions(known) == [("utility", 0.6), ("fit", 0.0)]
    assert _contributions(unknown) == [("utility", 0.4), ("fit", 0.0)]  # GAP-1 characterization
    assert unknown["missing_evidence"] == []


def test_gap_1_flag_lists_an_unknown_dimension_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[0], True)
    monkeypatch.setattr(settings, FLAGS[1], False)
    known, unknown = _attach(_rows(), WEIGHTS)
    assert _contributions(known) == [("utility", 0.6), ("fit", 0.0)]  # a known zero stays evidence
    assert known["missing_evidence"] == []
    assert _contributions(unknown) == [("utility", 0.4)]
    assert unknown["missing_evidence"] == ["fit"]


def test_gap_5_flag_weights_each_contribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[0], False)
    monkeypatch.setattr(settings, FLAGS[1], True)
    rows = _rows()
    raw = copy.deepcopy([row["dimension_scores"] for row in rows])
    known, unknown = _attach(rows, WEIGHTS)
    assert _contributions(known) == [("utility", pytest.approx(0.3)), ("fit", 0.0)]
    assert sum(c for _, c in _contributions(known)) == pytest.approx(known["score"])
    assert [known["dimension_scores"], unknown["dimension_scores"]] == raw  # raw values untouched


def test_gap_5_a_dimension_without_an_effective_weight_contributes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[1], True)
    (known, _unknown) = _attach(_rows(), {"utility": 0.5})
    assert _contributions(known) == [("utility", pytest.approx(0.3)), ("fit", 0.0)]
