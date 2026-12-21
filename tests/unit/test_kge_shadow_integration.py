"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge]
owner: engine-team
status: active
--- /L9_META ---
"""

from __future__ import annotations

import pytest

from engine.kge.shadow_integration import (
    PredictionRecord,
    ScoreContext,
    ShadowIntegrationError,
    rollback_shadow,
    run_observational_shadow,
)

pytestmark = pytest.mark.unit


def context() -> ScoreContext:
    return ScoreContext(
        tenant="tenant-a",
        model_id="kge-model-1",
        spec_digest="sha256:spec",
        graph_snapshot_fingerprint="sha256:snapshot",
    )


def rows(score_a: float = 0.9) -> list[PredictionRecord]:
    return [PredictionRecord("a", score_a, 1), PredictionRecord("b", 0.4, 2)]


def test_shadow_is_observational_and_keeps_prediction_and_evidence_separate() -> None:
    receipt, evidence = run_observational_shadow(
        packet_id="pkt-1",
        context=context(),
        primary=rows(),
        shadow=rows(0.8),
    )
    assert receipt.observational is True
    assert receipt.replaces_primary is False
    assert receipt.rollback_ready is True
    assert receipt.prediction_count == 2
    assert receipt.evidence_count == 1
    payload = evidence.to_dict()
    assert payload["prediction_promotion"] == "forbidden"
    assert payload["context"]["tenant"] == "tenant-a"
    assert payload["comparison"]["primary"][0]["score"] == 0.9
    assert payload["comparison"]["shadow"][0]["score"] == 0.8


def test_shadow_receipt_and_rollback_are_deterministic_and_no_write() -> None:
    receipt, _ = run_observational_shadow(packet_id="pkt-2", context=context(), primary=rows(), shadow=rows())
    rollback = rollback_shadow(receipt)
    assert rollback["action"] == "discard_shadow_evidence_only"
    assert rollback["primary_predictions_untouched"] is True
    assert rollback["graph_writes"] == 0
    assert rollback["production_activation"] == "disabled"
    assert receipt.to_dict()["evidence_digest"].startswith("sha256:")


def test_shadow_requires_complete_context_and_packet_identity() -> None:
    with pytest.raises(ShadowIntegrationError, match="model_id"):
        ScoreContext("tenant-a", "", "sha256:spec", "sha256:snapshot")
    with pytest.raises(ShadowIntegrationError, match="packet_id"):
        run_observational_shadow(packet_id="", context=context(), primary=rows(), shadow=rows())
    with pytest.raises(ShadowIntegrationError, match="non-negative"):
        run_observational_shadow(packet_id="pkt", context=context(), primary=rows(), shadow=rows(), score_epsilon=-1)


def test_shadow_comparison_never_promotes_extra_candidates() -> None:
    receipt, evidence = run_observational_shadow(
        packet_id="pkt-3",
        context=context(),
        primary=rows(),
        shadow=rows() + [PredictionRecord("c", 0.2, 3)],
    )
    assert receipt.replaces_primary is False
    assert any(item["mismatch_class"] == "extra" for item in evidence.to_dict()["comparison"]["mismatches"])
