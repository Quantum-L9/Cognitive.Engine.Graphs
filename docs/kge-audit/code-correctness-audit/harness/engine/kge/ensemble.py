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
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
import numpy as np
from engine.config.schema import KGEEnsembleSpec
from engine.config.settings import settings

logger = logging.getLogger(__name__)
NO_SCORES_MSG = "No scores provided"

class FusionStrategy(StrEnum):
    WEIGHTED_MEAN = "weightedaverage"
    MEDIAN = "median"
    MAX = "max"
    RANK_AGGREGATION = "rankaggregation"
    MIXTURE_EXPERTS = "mixtureofexperts"

class RankAggregationMethod(StrEnum):
    BORDA = "borda"
    CONDORCET = "condorcet"
    KEMENY = "kemeny"
    PLURALITY = "plurality"

@dataclass
class VariantScore:
    variant_id: str
    variant_type: str
    score: float
    confidence: float = 1.0
    metadata: dict[str, Any] | None = None
    def __post_init__(self) -> None:
        if self.metadata is None:
            self.metadata = {}
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"Score must be in [0, 1], got {self.score}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"Confidence must be in [0, 1], got {self.confidence}")

@dataclass
class EnsembleResult:
    final_score: float
    component_scores: list
    weights: dict[str, float]
    fusion_strategy: str
    rank: int | None = None
    explanation: str = ""

class VariantEnsemble(ABC):
    @abstractmethod
    def fuse(self, scores): ...
    @abstractmethod
    def explain(self, result): ...

class WeightedDistributionScore(VariantEnsemble):
    def __init__(self, weights=None, temperature: float = 1.0) -> None:
        self.weights = weights or {}
        self.temperature = temperature
    def fuse(self, scores):
        if not scores:
            raise ValueError(NO_SCORES_MSG)
        normalized = [VariantScore(variant_id=s.variant_id, variant_type=s.variant_type, score=float(np.clip(s.score, 0.0, 1.0)),
            confidence=float(np.clip(s.confidence, 0.0, 1.0)), metadata=s.metadata) for s in scores]
        w: dict[str, float] = {}
        for s in normalized:
            w[s.variant_id] = self.weights.get(s.variant_id, 1.0 / len(normalized))
        total = sum(w.values())
        w = {k: v / total for k, v in w.items()}
        weighted_sum = 0.0
        conf_sum = 0.0
        for s in normalized:
            wi = w[s.variant_id]
            ci = s.confidence ** (1.0 / self.temperature)
            weighted_sum += wi * s.score * ci
            conf_sum += wi * ci
        final = weighted_sum / conf_sum if conf_sum > 0 else float(np.mean([s.score for s in normalized]))
        result = EnsembleResult(final_score=final, component_scores=normalized, weights=w, fusion_strategy="weightedaverage")
        result.explanation = self.explain(result)
        return result
    def explain(self, result) -> str:
        top_3 = sorted(result.weights.items(), key=lambda x: -x[1])[:3]
        lines = [f"WDS Ensemble: final_score={result.final_score:.4f}"]
        for vid, wt in top_3:
            lines.append(f"  - {vid}: weight={wt:.4f}")
        return "\n".join(lines)

class RankAggregationEnsemble(VariantEnsemble):
    def __init__(self, method: RankAggregationMethod = RankAggregationMethod.BORDA) -> None:
        self.method = method
    def fuse(self, scores):
        if not scores:
            raise ValueError(NO_SCORES_MSG)
        ranked = sorted(scores, key=lambda s: -s.score)
        if self.method == RankAggregationMethod.PLURALITY:
            final, weights, explanation = self._plurality(ranked)
        else:
            final, weights, explanation = self._borda_count(ranked)
        return EnsembleResult(final_score=min(1.0, max(0.0, final)), component_scores=ranked, weights=weights,
            fusion_strategy=self.method.value, rank=1, explanation=explanation)
    def _borda_count(self, ranked):
        n = len(ranked)
        total_pts = n * (n + 1) // 2
        weights: dict[str, float] = {}
        final = 0.0
        for rank_position, variant in enumerate(ranked):
            weight = (n - rank_position) / total_pts
            weights[variant.variant_id] = weights.get(variant.variant_id, 0.0) + weight
            final += weight * variant.score
        explanation = f"Borda Count: final_score={final:.4f}, top_variant={ranked[0].variant_id}, points={n}/{total_pts}"
        return final, weights, explanation
    def _rrf_score(self, ranked_lists, k: int = 60):
        scores: dict[str, float] = {}
        for ranked in ranked_lists:
            for rank_position, entity_id in enumerate(ranked):
                scores[entity_id] = scores.get(entity_id, 0.0) + 1.0 / (k + rank_position + 1)
        if scores:
            max_s = max(scores.values())
            if max_s > 0:
                scores = {e: v / max_s for e, v in scores.items()}
        return scores
    def _plurality(self, ranked):
        winner = ranked[0]
        weights = {s.variant_id: 0.0 for s in ranked}
        weights[winner.variant_id] = 1.0
        return winner.score, weights, (f"Plurality: winner={winner.variant_id}, score={winner.score:.4f}")
    def explain(self, result) -> str:
        return result.explanation

class MixtureOfExpertsEnsemble(VariantEnsemble):
    def __init__(self, num_experts: int = 3, learnable_gates: bool = False) -> None:
        self.num_experts = num_experts
        self.learnable_gates = learnable_gates
    def compute_entropy_confidence(self, gate_weights) -> float:
        import math
        k = len(gate_weights)
        if k <= 1:
            return 1.0
        p = np.clip(gate_weights, 1e-9, 1.0)
        p = p / p.sum()
        entropy = -np.sum(p * np.log(p))
        max_entropy = math.log(k)
        confidence = 1.0 - (entropy / max_entropy)
        return float(max(0.0, min(1.0, confidence)))
    def fuse(self, scores):
        if not scores:
            raise ValueError(NO_SCORES_MSG)
        competencies = np.array([s.score * s.confidence for s in scores])
        gate_logits = competencies / (1.0 + 1e-8)
        gate_weights = np.exp(gate_logits) / np.sum(np.exp(gate_logits))
        final = float(np.clip(np.dot(gate_weights, competencies), 0.0, 1.0))
        weights = {s.variant_id: float(w) for s, w in zip(scores, gate_weights, strict=False)}
        top_3 = sorted(zip(scores, gate_weights, strict=False), key=lambda x: -x[0].score)[:3]
        lines = [f"MoE Ensemble: final_score={final:.4f}"]
        for s, w in top_3:
            lines.append(f"  - {s.variant_id}: gate_weight={w:.4f}")
        return EnsembleResult(final_score=final, component_scores=scores, weights=weights, fusion_strategy="mixtureofexperts", explanation="\n".join(lines))
    def explain(self, result) -> str:
        return result.explanation

class EnsembleController:
    def __init__(self, spec=None) -> None:
        self.strategies = {FusionStrategy.WEIGHTED_MEAN: WeightedDistributionScore(),
            FusionStrategy.RANK_AGGREGATION: RankAggregationEnsemble(), FusionStrategy.MIXTURE_EXPERTS: MixtureOfExpertsEnsemble()}
        self.audit_log: list = []
        self._spec = spec
    @classmethod
    def from_spec(cls, spec):
        return cls(spec=spec)
    def _accepted_strategies(self) -> str:
        return ", ".join(s.value for s in self.strategies)
    def _resolve_strategy(self, strategy):
        try:
            resolved = FusionStrategy(strategy)
        except ValueError:
            raise ValueError(f"Unknown ensemble strategy {strategy!r}; accepted values: {self._accepted_strategies()}") from None
        if resolved not in self.strategies:
            raise ValueError(f"Ensemble strategy {resolved.value!r} has no implementation; accepted values: {self._accepted_strategies()}")
        return resolved
    @property
    def default_strategy(self):
        if self._spec:
            return self._resolve_strategy(self._spec.strategy)
        return FusionStrategy.WEIGHTED_MEAN
    def predict(self, scores, strategy=None):
        if not settings.kge_enabled:
            logger.warning("EnsembleController.predict skipped — kge_enabled=False")
            return EnsembleResult(final_score=0.0, component_scores=[], weights={}, fusion_strategy="disabled", explanation="kge_enabled=False")
        if not scores:
            raise ValueError("No scores to ensemble")
        resolved_strategy = self._resolve_strategy(strategy) if strategy is not None else self.default_strategy
        threshold = settings.kge_confidence_threshold
        valid_scores = [s for s in scores if s.confidence >= threshold]
        if not valid_scores:
            logger.warning("All %d scores below confidence threshold %.2f, using all", len(scores), threshold)
            valid_scores = scores
        if len(valid_scores) == 1:
            single = valid_scores[0]
            return EnsembleResult(final_score=single.score, component_scores=valid_scores, weights={single.variant_id: 1.0},
                fusion_strategy="identity", explanation=f"Single variant: {single.variant_id}")
        impl = self.strategies[resolved_strategy]
        try:
            result = impl.fuse(valid_scores)
        except Exception as e:
            logger.exception("Ensemble fusion failed, falling back to mean")
            mean_score = float(np.mean([s.score for s in valid_scores]))
            weights = {s.variant_id: 1.0 / len(valid_scores) for s in valid_scores}
            return EnsembleResult(final_score=mean_score, component_scores=valid_scores, weights=weights,
                fusion_strategy="fallback_mean", explanation=f"Fallback to mean due to error: {e!s}")
        self.audit_log.append({"strategy": resolved_strategy.value, "num_variants": len(valid_scores), "final_score": result.final_score,
            "component_scores": [{"id": s.variant_id, "score": s.score, "confidence": s.confidence} for s in valid_scores]})
        return result
    def get_audit_log(self):
        return self.audit_log
