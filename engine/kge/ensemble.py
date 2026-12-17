"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, ensemble, aggregation]
owner: engine-team
status: active
--- /L9_META ---

Ensemble Methods for CompoundE3D Fusion.

Implements Weighted Distribution Score (WDS) fusion + rank aggregation
to combine multiple KGE variants for improved triple classification accuracy
and robustness across diverse knowledge graph structures.

Consumes:
- engine.config.schema.KGEEnsembleSpec (strategy, cypherweight, kgeweight)
- engine.config.settings.settings (kge_enabled, kge_confidence_threshold)
- engine.scoring.assembler (output kge_score consumed by _compile_kge)

**Frontier Patterns:** Anthropic Constitutional AI (ensemble validation),
OpenAI GPT (temperature-based weighting), DeepMind (mixture of experts).

**Invariants:**
- Ensemble weights sum to 1.0 (probability distribution)
- All variant scores normalized to [0, 1] before fusion
- Rank aggregation is consistent (no tie-breaking artifacts)
- Fallback strategies handle missing scores gracefully
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.config.schema import KGEEnsembleSpec
from engine.config.settings import settings
from engine.kge.errors import KGEConfigurationError

logger = logging.getLogger(__name__)

# Error message raised when an ensemble is asked to fuse an empty score list.
NO_SCORES_MSG = "No scores provided"


class FusionStrategy(StrEnum):
    """Ensemble fusion strategies.

    Maps to KGEEnsembleSpec.strategy values in domain packs.
    """

    WEIGHTED_MEAN = "weightedaverage"
    MEDIAN = "median"
    MAX = "max"
    RANK_AGGREGATION = "rankaggregation"
    MIXTURE_EXPERTS = "mixtureofexperts"


class RankAggregationMethod(StrEnum):
    """Rank aggregation methods."""

    BORDA = "borda"
    CONDORCET = "condorcet"
    KEMENY = "kemeny"
    PLURALITY = "plurality"


@dataclass
class VariantScore:
    """Score from a single KGE variant."""

    variant_id: str
    variant_type: str
    score: float  # [0, 1]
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
    """Result of ensemble prediction.

    ``final_score`` is the fused value written to Neo4j as ``kge_score``
    and read by ``engine.scoring.assembler._compile_kge()``.
    """

    final_score: float
    component_scores: list[VariantScore]
    weights: dict[str, float]
    fusion_strategy: str
    rank: int | None = None
    explanation: str = ""


# ======================================================================
# Abstract base
# ======================================================================


class VariantEnsemble(ABC):
    """Abstract base for ensemble strategies."""

    @abstractmethod
    def fuse(self, scores: list[VariantScore]) -> EnsembleResult:
        """Fuse variant scores into single prediction."""

    @abstractmethod
    def explain(self, result: EnsembleResult) -> str:
        """Generate human-readable explanation."""


# ======================================================================
# Weighted Distribution Score (WDS)
# ======================================================================


class WeightedDistributionScore(VariantEnsemble):
    """Weighted Distribution Score (WDS) Ensemble.

    Formula::

        WDS = sum(w_i * s_i * c_i) / sum(w_i * c_i)

    where w_i = weight, s_i = score, c_i = confidence.
    """

    def __init__(
        self,
        weights: dict[str, float] | None = None,
        temperature: float = 1.0,
    ) -> None:
        self.weights = weights or {}
        self.temperature = temperature
        if not np.isfinite(temperature) or temperature <= 0:
            raise KGEConfigurationError("WDS temperature must be finite and > 0")
        for variant_id, weight in self.weights.items():
            if not np.isfinite(weight) or weight < 0:
                raise KGEConfigurationError(f"WDS weight for {variant_id!r} must be finite and >= 0")
        if self.weights and sum(self.weights.values()) <= 0:
            raise KGEConfigurationError("WDS weights must sum to a positive value")

    def fuse(self, scores: list[VariantScore]) -> EnsembleResult:
        if not scores:
            raise ValueError(NO_SCORES_MSG)

        normalized = [
            VariantScore(
                variant_id=s.variant_id,
                variant_type=s.variant_type,
                score=float(np.clip(s.score, 0.0, 1.0)),
                confidence=float(np.clip(s.confidence, 0.0, 1.0)),
                metadata=s.metadata,
            )
            for s in scores
        ]

        # Resolve weights
        w: dict[str, float] = {}
        for s in normalized:
            w[s.variant_id] = self.weights.get(s.variant_id, 1.0 / len(normalized))
        total = sum(w.values())
        if total <= 0 or not np.isfinite(total):
            raise KGEConfigurationError("WDS resolved weights must sum to a positive finite value")
        w = {k: v / total for k, v in w.items()}

        weighted_sum = 0.0
        conf_sum = 0.0
        for s in normalized:
            wi = w[s.variant_id]
            ci = s.confidence ** (1.0 / self.temperature)
            weighted_sum += wi * s.score * ci
            conf_sum += wi * ci

        final = weighted_sum / conf_sum if conf_sum > 0 else float(np.mean([s.score for s in normalized]))

        result = EnsembleResult(
            final_score=final,
            component_scores=normalized,
            weights=w,
            fusion_strategy="weightedaverage",
        )
        result.explanation = self.explain(result)
        return result

    def explain(self, result: EnsembleResult) -> str:
        top_3 = sorted(result.weights.items(), key=lambda x: -x[1])[:3]
        lines = [f"WDS Ensemble: final_score={result.final_score:.4f}"]
        for vid, wt in top_3:
            lines.append(f"  - {vid}: weight={wt:.4f}")
        return "\n".join(lines)


# ======================================================================
# Rank Aggregation
# ======================================================================


class RankAggregationEnsemble(VariantEnsemble):
    """Rank Aggregation Ensemble (Borda / Plurality).

    RU-112 / CEG-COR-048 (DEC-44): the fused value is a function of the
    variant scores. Variants are ranked by score (best first, rank 0):

    - BORDA (and the fallback for methods without their own rule):
      ``weight_i = (n - rank_i) / sum(1..n)``, ``final = sum(weight_i * s_i)``
      — a Borda-weighted mean, in [0, 1].
    - PLURALITY: the top-ranked variant's score (weight 1.0, others 0.0).

    ``EnsembleResult.weights`` reports the weights actually used.
    """

    def __init__(self, method: RankAggregationMethod = RankAggregationMethod.BORDA) -> None:
        self.method = method

    def fuse(self, scores: list[VariantScore]) -> EnsembleResult:
        if not scores:
            raise ValueError(NO_SCORES_MSG)

        ranked = sorted(scores, key=lambda s: -s.score)

        if self.method == RankAggregationMethod.PLURALITY:
            final, weights, explanation = self._plurality(ranked)
        elif self.method == RankAggregationMethod.BORDA:
            final, weights, explanation = self._borda_count(ranked)
        else:
            raise KGEConfigurationError(f"Rank aggregation method {self.method.value!r} is not implemented")

        return EnsembleResult(
            final_score=min(1.0, max(0.0, final)),
            component_scores=ranked,
            weights=weights,
            fusion_strategy=self.method.value,
            rank=1,
            explanation=explanation,
        )

    def _borda_count(self, ranked: list[VariantScore]) -> tuple[float, dict[str, float], str]:
        """Borda-weighted mean of the ranked variant scores."""
        n = len(ranked)
        total_pts = n * (n + 1) // 2
        weights: dict[str, float] = {}
        final = 0.0
        for rank_position, variant in enumerate(ranked):
            weight = (n - rank_position) / total_pts
            weights[variant.variant_id] = weights.get(variant.variant_id, 0.0) + weight
            final += weight * variant.score
        explanation = (
            f"Borda Count: final_score={final:.4f}, top_variant={ranked[0].variant_id}, points={n}/{total_pts}"
        )
        return final, weights, explanation

    def _rrf_score(
        self,
        ranked_lists: list[list[str]],
        k: int = 60,
    ) -> dict[str, float]:
        """Reciprocal Rank Fusion (Cormack et al., 2009).

        Aggregates multiple ranked candidate lists into a single score.
        Superior to Borda on DB100K/YAGO3-10 per CompoundE3D paper §4.3.

        Args:
            ranked_lists: Each inner list is a ranking of entity IDs, best first.
            k: RRF constant (default 60, standard in IR).

        Returns:
            Dict mapping entity_id → RRF score (higher = better).
        """
        scores: dict[str, float] = {}
        for ranked in ranked_lists:
            for rank_position, entity_id in enumerate(ranked):
                scores[entity_id] = scores.get(entity_id, 0.0) + 1.0 / (k + rank_position + 1)
        # Normalize to [0, 1]
        if scores:
            max_s = max(scores.values())
            if max_s > 0:
                scores = {e: v / max_s for e, v in scores.items()}
        return scores

    def _plurality(self, ranked: list[VariantScore]) -> tuple[float, dict[str, float], str]:
        """Top-ranked variant's score; the winner carries all the weight."""
        winner = ranked[0]
        weights = {s.variant_id: 0.0 for s in ranked}
        weights[winner.variant_id] = 1.0
        return winner.score, weights, (f"Plurality: winner={winner.variant_id}, score={winner.score:.4f}")

    def explain(self, result: EnsembleResult) -> str:
        return result.explanation


# ======================================================================
# Mixture of Experts
# ======================================================================


class MixtureOfExpertsEnsemble(VariantEnsemble):
    """Mixture of Experts (MoE) with Gated Weighting.

    Each variant = "expert" scored by competency.
    Soft routing: all experts contribute, weighted by gate logits.
    """

    def __init__(
        self,
        num_experts: int = 3,
        learnable_gates: bool = False,
    ) -> None:
        self.num_experts = num_experts
        self.learnable_gates = learnable_gates

    def compute_entropy_confidence(self, gate_weights: npt.NDArray[np.float64]) -> float:
        """Ensemble confidence from gating entropy (Eq. 21 in KGE briefing).

        confidence = 1 - H(g(x)) / log(k)
        When one expert dominates → confidence → 1.0
        When uniform (maximum uncertainty) → confidence → 0.0

        Args:
            gate_weights: Softmax-normalized gating distribution, shape (k,).

        Returns:
            Scalar confidence in [0, 1].
        """
        import math

        k = len(gate_weights)
        if k <= 1:
            return 1.0
        # Clip for numerical stability
        p = np.clip(gate_weights, 1e-9, 1.0)
        p = p / p.sum()
        entropy = -np.sum(p * np.log(p))
        max_entropy = math.log(k)
        confidence = 1.0 - (entropy / max_entropy)
        return float(max(0.0, min(1.0, confidence)))

    def fuse(self, scores: list[VariantScore]) -> EnsembleResult:
        if not scores:
            raise ValueError(NO_SCORES_MSG)

        competencies = np.array([s.score * s.confidence for s in scores])
        gate_logits = competencies / (1.0 + 1e-8)
        gate_weights = np.exp(gate_logits) / np.sum(np.exp(gate_logits))

        # Competency controls routing; final_score keeps the same score
        # semantics as WDS and identity paths (KGE-016).
        final = float(np.clip(np.dot(gate_weights, np.array([s.score for s in scores])), 0.0, 1.0))

        weights = {s.variant_id: float(w) for s, w in zip(scores, gate_weights, strict=False)}

        top_3 = sorted(zip(scores, gate_weights, strict=False), key=lambda x: -x[0].score)[:3]
        lines = [f"MoE Ensemble: final_score={final:.4f}"]
        for s, w in top_3:
            lines.append(f"  - {s.variant_id}: gate_weight={w:.4f}")

        return EnsembleResult(
            final_score=final,
            component_scores=scores,
            weights=weights,
            fusion_strategy="mixtureofexperts",
            explanation="\n".join(lines),
        )

    def explain(self, result: EnsembleResult) -> str:
        return result.explanation


# ======================================================================
# Meta-Controller
# ======================================================================


class EnsembleController:
    """Meta-controller for orchestrating ensemble strategies.

    Responsibilities:
    - Route to appropriate ensemble strategy
    - Validate scores against settings.kge_confidence_threshold
    - Log ensemble decisions for audit
    - Provide fallback on error
    - Map to/from KGEEnsembleSpec in domain packs
    """

    def __init__(self, spec: KGEEnsembleSpec | None = None) -> None:
        self.strategies: dict[FusionStrategy, VariantEnsemble] = {
            FusionStrategy.WEIGHTED_MEAN: WeightedDistributionScore(),
            FusionStrategy.RANK_AGGREGATION: RankAggregationEnsemble(),
            FusionStrategy.MIXTURE_EXPERTS: MixtureOfExpertsEnsemble(),
        }
        self.audit_log: list[dict[str, Any]] = []
        self._spec = spec

    @classmethod
    def from_spec(cls, spec: KGEEnsembleSpec | None) -> EnsembleController:
        """Construct from domain-pack KGEEnsembleSpec."""
        return cls(spec=spec)

    def _accepted_strategies(self) -> str:
        return ", ".join(s.value for s in self.strategies)

    def _resolve_strategy(self, strategy: FusionStrategy | str) -> FusionStrategy:
        """Return the implemented strategy named by ``strategy`` or raise.

        RU-124 / CEG-COR-111 (DEC-46 option 1): the code spellings
        (``FusionStrategy`` values) are authoritative; an unknown name or an
        enum member without an implementation is rejected, never silently
        replaced by the weighted mean.
        """
        try:
            resolved = FusionStrategy(strategy)
        except ValueError:
            msg = f"Unknown ensemble strategy {strategy!r}; accepted values: {self._accepted_strategies()}"
            raise ValueError(msg) from None
        if resolved not in self.strategies:
            msg = (
                f"Ensemble strategy {resolved.value!r} has no implementation; "
                f"accepted values: {self._accepted_strategies()}"
            )
            raise ValueError(msg)
        return resolved

    @property
    def default_strategy(self) -> FusionStrategy:
        """Default fusion strategy from domain-pack spec (WDS when no spec).

        Raises:
            ValueError: ``spec.strategy`` is not an implemented strategy.
        """
        if self._spec:
            return self._resolve_strategy(self._spec.strategy)
        return FusionStrategy.WEIGHTED_MEAN

    def predict(
        self,
        scores: list[VariantScore],
        strategy: FusionStrategy | None = None,
    ) -> EnsembleResult:
        """Predict using ensemble.

        Args:
            scores: Per-variant scores.
            strategy: Override fusion strategy (defaults to spec or WDS).

        Returns:
            EnsembleResult with final_score ready for kge_score writeback.

        Raises:
            ValueError: no scores, or the requested / configured strategy is
                unknown or has no implementation (RU-124).
        """
        if not settings.kge_enabled:
            logger.warning("EnsembleController.predict refused — kge_enabled=False")
            result = EnsembleResult(
                final_score=0.0,
                component_scores=[],
                weights={},
                fusion_strategy="disabled",
                explanation="kge_enabled=False",
            )
            self._audit("disabled", result, scores)
            return result

        if not scores:
            self._audit("rejected_empty", None, scores)
            raise ValueError("No scores to ensemble")

        resolved_strategy = self._resolve_strategy(strategy) if strategy is not None else self.default_strategy

        # Filter below confidence threshold
        threshold = settings.kge_confidence_threshold
        valid_scores = [s for s in scores if s.confidence >= threshold]
        if not valid_scores:
            self._audit("rejected_below_threshold", None, scores)
            raise KGEConfigurationError(
                f"All {len(scores)} scores are below confidence threshold {threshold:.2f}"
            )

        if len(valid_scores) == 1:
            single = valid_scores[0]
            result = EnsembleResult(
                final_score=single.score,
                component_scores=valid_scores,
                weights={single.variant_id: 1.0},
                fusion_strategy="identity",
                explanation=f"Single variant: {single.variant_id}",
            )
            self._audit("identity", result, valid_scores)
            return result

        impl = self.strategies[resolved_strategy]

        try:
            result = impl.fuse(valid_scores)
        # broad-except retained (#642): a fusion plug-in failure falls back to the mean (parked module)
        except Exception as e:
            logger.exception("Ensemble fusion failed, falling back to mean")
            mean_score = float(np.mean([s.score for s in valid_scores]))
            weights = {s.variant_id: 1.0 / len(valid_scores) for s in valid_scores}
            result = EnsembleResult(
                final_score=mean_score,
                component_scores=valid_scores,
                weights=weights,
                fusion_strategy="fallback_mean",
                explanation=f"Fallback to mean due to error: {e!s}",
            )
            self._audit("fallback_mean", result, valid_scores)
            return result

        self._audit(resolved_strategy.value, result, valid_scores)

        return result

    def _audit(
        self,
        decision: str,
        result: EnsembleResult | None,
        scores: list[VariantScore],
    ) -> None:
        """Record refusals, identities, fallbacks, and successes alike (KGE-020)."""
        self.audit_log.append(
            {
                "strategy": decision,
                "num_variants": len(scores),
                "final_score": None if result is None else result.final_score,
                "fusion_strategy": None if result is None else result.fusion_strategy,
                "component_scores": [
                    {"id": s.variant_id, "score": s.score, "confidence": s.confidence} for s in scores
                ],
            }
        )

    def get_audit_log(self) -> list[dict[str, Any]]:
        """Return audit log of all ensemble predictions."""
        return self.audit_log
