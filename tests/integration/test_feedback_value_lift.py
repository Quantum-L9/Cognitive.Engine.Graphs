"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, feedback, signal-weights]
owner: engine-team
status: active
--- /L9_META ---

Integration — learned weights follow recorded dimension values, not presence (WP4, FEATURE_GATES §36).

Outcomes are written through the real ``handle_outcomes`` handler on the
plasticos design pack (enterprise testcontainer). Every outcome records both
planted dimensions, which is the case that yields lift 1.0 for each of them
under the presence count. With ``signal_weight_value_lift_enabled`` on, the
recalculation reads the stored scores, records a candidate above the baseline
for the dimension whose high scores go with success and below it for the one
whose high scores go with failure, stores the evidence on each
``DimensionWeightChange``, and applies nothing. The last tests prove the hold
of a conflicting dimension inside the statement, with and without auto-apply.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import settings
from engine.feedback.signal_weights import EVIDENCE_PROPERTIES, SignalWeightCalculator

pytestmark = pytest.mark.integration

_TENANT = "plasticos"
_HELPFUL = "geo_proximity"
_HARMFUL = "price_alignment"
_STORED_WEIGHT = 1.3


def _planted(i: int) -> tuple[str, dict[str, float]]:
    """24 outcomes, 12 wins. A win scores high on geo_proximity and low on price_alignment, except one pair."""
    outcome = "success" if i % 2 else "failure"
    predicted_success = (outcome == "success") != (i <= 2)
    high, low = 0.9 - i / 1000, 0.1 + i / 1000
    return outcome, {_HELPFUL: high if predicted_success else low, _HARMFUL: low if predicted_success else high}


def _conflicting(i: int) -> tuple[str, dict[str, float]]:
    """20 outcomes, 10 wins: the upper half of geo_proximity wins more often, yet failures score higher on average.

    Sorted: 2 wins at 0.10, 7 failures at 0.45, 8 wins at 0.55, 3 failures at
    1.0. Median 0.55; 8 of the 11 outcomes at or above it are wins (lift
    1.4545); the win mean is 0.46 and the failure mean 0.615.
    """
    if i <= 2:
        return "success", {_HELPFUL: 0.10}
    if i <= 9:
        return "failure", {_HELPFUL: 0.45}
    if i <= 17:
        return "success", {_HELPFUL: 0.55}
    return "failure", {_HELPFUL: 1.0}


async def _write_outcomes(count: int, planted: Any) -> None:
    from engine.handlers import handle_outcomes

    for i in range(1, count + 1):
        outcome, scores = planted(i)
        result = await handle_outcomes(
            _TENANT,
            {
                "match_id": f"wp4-m{i}",
                "candidate_id": f"wp4-c{i}",
                "outcome": outcome,
                "fingerprint": {
                    "active_dimensions": [_HELPFUL, _HARMFUL],
                    "candidate_count": 3,
                    "dimension_scores": scores,
                },
            },
        )
        assert result["status"] == "recorded"


@pytest.fixture
def domain_spec(plasticos_domain_spec: Any) -> Any:
    """The plasticos design pack's spec: the recorded dimensions are that pack's."""
    return plasticos_domain_spec


@pytest.fixture
async def graph(design_pack_deps, graph_driver, monkeypatch) -> Any:
    """The handler's dependencies, with the feedback loop off so only the outcome write runs."""
    monkeypatch.setattr(settings, "feedback_enabled", False)
    monkeypatch.setattr(settings, "learned_weight_change_record_enabled", True)
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", False)
    assert settings.outcome_schema_unified, "dimension_scores is written only by the unified outcome schema"
    return graph_driver


async def _change_records(graph_driver: Any) -> dict[str, dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (c:DimensionWeightChange {tenant: $tenant}) RETURN properties(c) AS record",
        parameters={"tenant": _TENANT},
        database=_TENANT,
    )
    return {row["record"]["dimension"]: dict(row["record"]) for row in rows}


async def _stored_weights(graph_driver: Any) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant}) RETURN dw.dimension AS dimension, dw.weight AS weight",
        parameters={"tenant": _TENANT},
        database=_TENANT,
    )
    return {row["dimension"]: row["weight"] for row in rows}


async def _seed_weight(graph_driver: Any) -> None:
    await graph_driver.execute_query(
        "CREATE (:DimensionWeight {dimension: $dimension, tenant: $tenant, weight: $weight})",
        parameters={"dimension": _HELPFUL, "tenant": _TENANT, "weight": _STORED_WEIGHT},
        database=_TENANT,
    )


async def test_value_lift_records_evidence_backed_candidates_and_applies_nothing(graph, domain_spec, monkeypatch):
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)
    await _write_outcomes(24, _planted)

    weights = await SignalWeightCalculator(graph, domain_spec).recalculate_weights()

    records = await _change_records(graph)
    baseline = domain_spec.feedbackloop.signal_weights.baseline_weight
    helpful, harmful = records[_HELPFUL], records[_HARMFUL]
    # 11 of the 12 high-scoring outcomes won, against 12 of 24 overall.
    assert helpful["lift"] == pytest.approx(11 / 12 / 0.5, rel=1e-5)
    assert harmful["lift"] == pytest.approx(1 / 12 / 0.5, rel=1e-5)
    assert weights[_HELPFUL] > baseline > weights[_HARMFUL]
    assert helpful["new_weight"] == pytest.approx(weights[_HELPFUL])
    assert harmful["new_weight"] == pytest.approx(weights[_HARMFUL])
    for record in (helpful, harmful):
        assert record["method"] == "value_lift/agresti_coull/v1"
        assert record["applied"] is False
        assert "prior_weight" not in record  # no stored weight: a null prior is an absent property
        assert record["outcome_count"] == 24
        assert record["win_count"] == 12
        assert record["sample_size"] == 12
        assert record["evidence_status"] == "value_lift"
        assert record["evidence_window_size"] == 24
        assert record["evidence_sample_size"] == 24
        assert record["evidence_success_count"] == 12
        assert record["evidence_failure_count"] == 12
        assert record["evidence_group_size"] == 12
        assert record["evidence_group_rule"] == "at_or_above_median"
        assert record["evidence_minimums_met"] is True
        assert record["evidence_conflict"] is False
        assert 0.1 < record["evidence_median"] < 0.9
    assert helpful["evidence_group_success_count"] == 11
    assert harmful["evidence_group_success_count"] == 1
    assert helpful["evidence_discriminability"] > 0 > harmful["evidence_discriminability"]

    # A dimension no outcome recorded is a no-signal candidate; its absent evidence values are absent properties.
    unrecorded = [d.name for d in domain_spec.scoring.dimensions if d.name not in (_HELPFUL, _HARMFUL)]
    assert unrecorded
    for name in unrecorded:
        record = records[name]
        assert record["evidence_status"] == "no_recorded_scores"
        assert record["new_weight"] == pytest.approx(baseline)
        assert record["confidence"] == 0.0
        assert record["evidence_sample_size"] == 0
        assert "evidence_median" not in record
        assert "evidence_discriminability" not in record

    # Candidates only: no weight was written.
    assert await _stored_weights(graph) == {}


async def test_flag_off_twin_reads_presence_and_records_no_evidence(graph, domain_spec, monkeypatch):
    """Today's behaviour on the same outcomes: both dimensions were recorded everywhere, so both lifts are 1.0."""
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", False)
    monkeypatch.setattr(settings, "signal_weight_dimension_scores_enabled", True)
    await _write_outcomes(24, _planted)

    weights = await SignalWeightCalculator(graph, domain_spec).recalculate_weights()

    records = await _change_records(graph)
    for name in (_HELPFUL, _HARMFUL):
        assert records[name]["sample_size"] == 24
        assert records[name]["lift"] == pytest.approx(1.0)
        assert records[name]["method"] == "outcome_lift/agresti_coull/v1"
        assert weights[name] == pytest.approx(1.0)
    assert not [key for record in records.values() for key in record if key.startswith("evidence")]
    assert not [key for record in records.values() for key in record if key in EVIDENCE_PROPERTIES]


async def test_conflicting_evidence_holds_the_stored_weight(graph, domain_spec, monkeypatch):
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)
    await _write_outcomes(20, _conflicting)
    await _seed_weight(graph)

    weights = await SignalWeightCalculator(graph, domain_spec).recalculate_weights()

    record = (await _change_records(graph))[_HELPFUL]
    assert weights[_HELPFUL] == pytest.approx(_STORED_WEIGHT)
    assert record["prior_weight"] == pytest.approx(_STORED_WEIGHT)
    assert record["new_weight"] == pytest.approx(_STORED_WEIGHT)
    assert record["applied"] is False
    assert record["confidence"] == 0.0
    assert record["lift"] == pytest.approx(8 / 11 / 0.5, rel=1e-5)
    assert record["evidence_conflict"] is True
    assert record["evidence_status"] == "evidence_conflict"
    assert record["evidence_discriminability"] == pytest.approx(-0.155)
    assert record["evidence_unqualified_weight"] > 1.0
    assert await _stored_weights(graph) == {_HELPFUL: pytest.approx(_STORED_WEIGHT)}


async def test_auto_apply_does_not_move_a_held_weight(graph, domain_spec, monkeypatch):
    """The operator's switch still applies; a held dimension keeps the weight read under the lock."""
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", True)
    await _write_outcomes(20, _conflicting)
    await _seed_weight(graph)

    await SignalWeightCalculator(graph, domain_spec).recalculate_weights()

    records = await _change_records(graph)
    assert records[_HELPFUL]["applied"] is True
    assert records[_HELPFUL]["prior_weight"] == pytest.approx(_STORED_WEIGHT)
    assert records[_HELPFUL]["new_weight"] == pytest.approx(_STORED_WEIGHT)
    assert records[_HELPFUL]["evidence_conflict"] is True
    stored = await _stored_weights(graph)
    assert stored[_HELPFUL] == pytest.approx(_STORED_WEIGHT)
    # The other dimensions had no stored weight: the applied path writes their (no-signal) baseline, as before.
    baseline = domain_spec.feedbackloop.signal_weights.baseline_weight
    assert all(weight == pytest.approx(baseline) for name, weight in stored.items() if name != _HELPFUL)


@pytest.mark.parametrize("apply", [False, True], ids=["candidate", "applied"])
async def test_a_held_row_takes_the_weight_read_inside_the_statement(graph, domain_spec, monkeypatch, apply: bool):
    """A stale weight computed before the write cannot replace the stored one for a held dimension."""
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", apply)
    await _seed_weight(graph)
    stale = 9.9
    detail = {
        "weight": stale,
        "confidence": 0.0,
        "ci_width": 0.2,
        "lift": 1.4,
        "sample_size": 11,
        "hold": True,
        "evidence": {"evidence_status": "evidence_conflict", "evidence_conflict": True},
    }

    await SignalWeightCalculator(graph, domain_spec)._store_weights({_HELPFUL: detail}, outcome_count=20, win_count=10)

    record = (await _change_records(graph))[_HELPFUL]
    assert record["prior_weight"] == pytest.approx(_STORED_WEIGHT)
    assert record["new_weight"] == pytest.approx(_STORED_WEIGHT)
    assert record["applied"] is apply
    assert await _stored_weights(graph) == {_HELPFUL: pytest.approx(_STORED_WEIGHT)}
