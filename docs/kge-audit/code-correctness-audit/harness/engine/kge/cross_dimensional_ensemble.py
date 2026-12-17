"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
--- /L9_META ---
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

from engine.kge.parked import require_unparked

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class DimensionalScore:
    dimension_name: str
    score: float
    weight: float
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class CrossDimensionalResult:
    final_score: float
    confidence: float
    pass_1_score: float
    pass_2_score: float
    contributions: dict[str, float]
    iteration_count: int = 2

class CrossDimensionalEnsemble:
    def __init__(self, propagation_depth: int = 2) -> None:
        require_unparked("KGE cross-dimensional ensemble")
        if not 1 <= propagation_depth <= 5:
            raise ValueError(f"propagation_depth must be 1-5 (got {propagation_depth}). HGKR paper shows L>3 causes overfitting.")
        self._depth = propagation_depth
    def fuse(self, dimensional_scores, query_context=None):
        if not dimensional_scores:
            return CrossDimensionalResult(final_score=0.0, confidence=0.0, pass_1_score=0.0, pass_2_score=0.0, contributions={}, iteration_count=0)
        query_context = query_context or {}
        pass_1_score = self._static_fusion(dimensional_scores)
        contributions = {ds.dimension_name: ds.score * ds.weight for ds in dimensional_scores}
        current_score = pass_1_score
        for _iteration in range(1, self._depth):
            attention_weights = self._compute_context_attention(dimensional_scores, query_context, current_score)
            current_score = self._attention_fusion(dimensional_scores, attention_weights)
            for ds in dimensional_scores:
                attn_w = attention_weights.get(ds.dimension_name, ds.weight)
                contributions[ds.dimension_name] = ds.score * attn_w
        confidence = self._compute_confidence(dimensional_scores)
        return CrossDimensionalResult(final_score=max(0.0, min(1.0, current_score)), confidence=confidence, pass_1_score=pass_1_score,
            pass_2_score=current_score, contributions=contributions, iteration_count=self._depth)
    def _static_fusion(self, scores) -> float:
        total_weight = sum(ds.weight for ds in scores)
        if total_weight == 0:
            return 0.0
        weighted_sum = sum(ds.score * ds.weight for ds in scores)
        return weighted_sum / total_weight
    def _compute_context_attention(self, scores, query_context, current_fused_score):
        if not scores:
            return {}
        raw_attention: dict[str, float] = {}
        for ds in scores:
            distance = abs(ds.score - current_fused_score)
            raw_attention[ds.dimension_name] = -distance
        max_val = max(raw_attention.values()) if raw_attention else 0.0
        exp_values = {name: math.exp(val - max_val) for name, val in raw_attention.items()}
        total_exp = sum(exp_values.values())
        if total_exp == 0:
            uniform = 1.0 / len(scores) if scores else 0.0
            return {ds.dimension_name: uniform for ds in scores}
        return {name: exp_val / total_exp for name, exp_val in exp_values.items()}
    def _attention_fusion(self, scores, attention_weights) -> float:
        weighted_sum = sum(ds.score * attention_weights.get(ds.dimension_name, ds.weight) for ds in scores)
        total_weight = sum(attention_weights.values())
        return weighted_sum / total_weight if total_weight > 0 else 0.0
    def _compute_confidence(self, scores) -> float:
        if len(scores) < 2:
            return 1.0 if scores else 0.0
        values = [ds.score for ds in scores]
        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        std_dev = math.sqrt(variance)
        confidence = max(0.0, 1.0 - 2.0 * std_dev)
        return round(confidence, 4)
