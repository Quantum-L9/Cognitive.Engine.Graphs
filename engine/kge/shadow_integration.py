"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, shadow]
owner: engine-team
status: active
--- /L9_META ---

Qualification-only KGE shadow integration contracts.

The contract binds every observational comparison to tenant, model, spec, and
snapshot identity. Shadow predictions remain evidence and can never replace the
primary result. This module performs no graph writes, score writeback, model
persistence, feature-gate changes, or activation.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from engine.shadow.compare import RankedCandidate, ShadowComparison, emit_shadow_comparison


class ShadowIntegrationError(ValueError):
    """A shadow comparison failed its identity or activation contract."""


@dataclass(frozen=True)
class ScoreContext:
    tenant: str
    model_id: str
    spec_digest: str
    graph_snapshot_fingerprint: str

    def __post_init__(self) -> None:
        if not all((self.tenant, self.model_id, self.spec_digest, self.graph_snapshot_fingerprint)):
            raise ShadowIntegrationError("tenant, model_id, spec_digest, and graph snapshot are required")


@dataclass(frozen=True)
class PredictionRecord:
    candidate_id: str
    score: float
    rank: int


@dataclass(frozen=True)
class EvidenceRecord:
    """Shadow output retained as evidence, never as an asserted prediction."""

    source: str
    model_id: str
    context: ScoreContext
    comparison: ShadowComparison

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "ceg.kge-shadow-evidence/v1",
            "source": self.source,
            "model_id": self.model_id,
            "context": {
                "tenant": self.context.tenant,
                "model_id": self.context.model_id,
                "spec_digest": self.context.spec_digest,
                "graph_snapshot_fingerprint": self.context.graph_snapshot_fingerprint,
            },
            "comparison": self.comparison.to_dict(),
            "prediction_promotion": "forbidden",
        }


@dataclass(frozen=True)
class ShadowRunReceipt:
    packet_id: str
    context: ScoreContext
    observational: bool = True
    replaces_primary: bool = False
    rollback_ready: bool = True
    prediction_count: int = 0
    evidence_count: int = 0
    evidence_digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "ceg.kge-shadow-run-receipt/v1",
            "packet_id": self.packet_id,
            "context": {
                "tenant": self.context.tenant,
                "model_id": self.context.model_id,
                "spec_digest": self.context.spec_digest,
                "graph_snapshot_fingerprint": self.context.graph_snapshot_fingerprint,
            },
            "observational": self.observational,
            "replaces_primary": self.replaces_primary,
            "rollback_ready": self.rollback_ready,
            "prediction_count": self.prediction_count,
            "evidence_count": self.evidence_count,
            "evidence_digest": self.evidence_digest,
            "production_activation": "disabled",
        }


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def run_observational_shadow(
    *,
    packet_id: str,
    context: ScoreContext,
    primary: Sequence[PredictionRecord],
    shadow: Sequence[PredictionRecord],
    score_epsilon: float = 1e-9,
) -> tuple[ShadowRunReceipt, EvidenceRecord]:
    """Compare supplied rankings without mutating or promoting either side."""
    if not packet_id:
        raise ShadowIntegrationError("packet_id is required")
    if score_epsilon < 0:
        raise ShadowIntegrationError("score_epsilon must be non-negative")

    def convert(rows: Sequence[PredictionRecord]) -> list[RankedCandidate]:
        return [RankedCandidate(row.candidate_id, row.score, row.rank) for row in rows]

    comparison = emit_shadow_comparison(
        packet_id=packet_id,
        primary=convert(primary),
        shadow=convert(shadow),
        score_epsilon=score_epsilon,
    )
    if comparison.replaces_primary:
        raise ShadowIntegrationError("shadow comparison cannot replace primary predictions")
    evidence = EvidenceRecord(
        source="kge_shadow",
        model_id=context.model_id,
        context=context,
        comparison=comparison,
    )
    evidence_digest = _digest(evidence.to_dict())
    receipt = ShadowRunReceipt(
        packet_id=packet_id,
        context=context,
        prediction_count=len(primary),
        evidence_count=len(comparison.mismatches),
        evidence_digest=evidence_digest,
    )
    return receipt, evidence


def rollback_shadow(receipt: ShadowRunReceipt) -> dict[str, Any]:
    """Return a deterministic no-write rollback receipt for observational evidence."""
    if not receipt.rollback_ready:
        raise ShadowIntegrationError("shadow rollback contract is not ready")
    return {
        "schema": "ceg.kge-shadow-rollback/v1",
        "packet_id": receipt.packet_id,
        "tenant": receipt.context.tenant,
        "model_id": receipt.context.model_id,
        "action": "discard_shadow_evidence_only",
        "primary_predictions_untouched": True,
        "graph_writes": 0,
        "production_activation": "disabled",
    }


__all__ = [
    "EvidenceRecord",
    "PredictionRecord",
    "ScoreContext",
    "ShadowIntegrationError",
    "ShadowRunReceipt",
    "rollback_shadow",
    "run_observational_shadow",
]
