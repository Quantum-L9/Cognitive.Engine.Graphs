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
import functools
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
import numpy as np
from engine.config.schema import KGEBeamSearchSpec
from engine.config.settings import settings
from engine.kge.compound_e3d import CompoundE3D
from engine.kge.parked import require_unparked
from engine.kge.transformations import Flip, Hyperplane, Rotation, Scale, Transformation3D, Translation

logger = logging.getLogger(__name__)

@dataclass
class CascadeVariant:
    head_ops: list[str]
    tail_ops: list[str]
    val_mrr: float = 0.0
    param_count: int = 0
    def __post_init__(self) -> None:
        if not (0.0 <= self.val_mrr <= 1.0):
            raise ValueError(f"CascadeVariant.val_mrr must be in [0, 1], got {self.val_mrr}")
        if self.param_count < 0:
            raise ValueError(f"CascadeVariant.param_count must be >= 0, got {self.param_count}")

class PruneStrategy(StrEnum):
    SCORE_THRESHOLD = "score_threshold"
    DIVERSITY = "diversity"
    CONSTRAINT = "constraint"
    COMBINED = "combined"

@functools.total_ordering
@dataclass
class BeamCandidate:
    transformation_id: str
    transformation_type: str
    params: dict[str, float]
    score: float
    depth: int
    parent_id: str | None = None
    chain: list = field(default_factory=list)
    def ops(self):
        if self.chain:
            return list(self.chain)
        if self.transformation_type == "identity":
            return []
        return [(self.transformation_type, dict(self.params))]
    def __lt__(self, other) -> bool:
        return (-self.score, self.transformation_id) < (-other.score, other.transformation_id)
    def to_dict(self):
        return {"id": self.transformation_id, "type": self.transformation_type, "params": self.params,
                "score": float(self.score), "depth": self.depth, "parent_id": self.parent_id,
                "chain": [{"type": t, "params": p} for t, p in self.ops()]}

class _CascadeTransformation(Transformation3D):
    def __init__(self, ops) -> None:
        self.ops = list(ops)
    def apply(self, embedding):
        out = embedding
        for op in self.ops:
            out = op.apply(out)
        return out
    def inverse(self):
        return _CascadeTransformation([op.inverse() for op in reversed(self.ops)])
    def to_dict(self):
        return {"type": "cascade", "ops": [op.to_dict() for op in self.ops]}

@dataclass
class BeamSearchConfig:
    beam_width: int = 10
    max_depth: int = 3
    prune_strategy: PruneStrategy = PruneStrategy.COMBINED
    score_threshold: float = 0.3
    diversity_threshold: float = 0.8
    constraint_validators: list[Callable[[Transformation3D], bool]] = field(default_factory=list)
    log_pruned: bool = True
    @classmethod
    def from_spec(cls, spec):
        if spec is None:
            return cls.from_spec(KGEBeamSearchSpec())
        return cls(beam_width=spec.beamwidth, max_depth=spec.maxdepth)

class BeamSearchEngine:
    def __init__(self, model: CompoundE3D, config: BeamSearchConfig) -> None:
        require_unparked("KGE beam search")
        self.model = model
        self.config = config
        self.search_history: list = []
        self.pruned_candidates: list = []
        self._next_id = 0

    def _gen_id(self) -> str:
        self._next_id += 1
        return f"var_{self._next_id:04d}"

    def _score_candidate(self, transformation, entity_ids=None) -> float:
        import warnings
        rng = np.random.default_rng(0)
        if not self.model._entity_embeddings:
            warnings.warn("_score_candidate: no model embeddings available. Returning random score (bootstrap only — not for production).", RuntimeWarning, stacklevel=2)
            return float(rng.uniform(0.0, 0.3))
        sample_ids = entity_ids or list(self.model._entity_embeddings.keys())[:100]
        if not sample_ids:
            return float(rng.uniform(0.0, 0.3))
        quality_scores = []
        for eid in sample_ids:
            emb = self.model._entity_embeddings.get(eid)
            if emb is None:
                continue
            transformed = transformation.apply(emb)
            diff = np.linalg.norm(transformed - emb)
            quality_scores.append(1.0 / (1.0 + diff))
        quality_score = float(np.mean(quality_scores)) if quality_scores else 0.5
        constraint_score = 1.0
        for validator in self.config.constraint_validators:
            try:
                if not validator(transformation):
                    constraint_score *= 0.5
            except Exception:
                constraint_score *= 0.7
        return float(quality_score * constraint_score)

    def _stopping_criterion(self, beam, gamma: float = 0.005, max_params=None) -> bool:
        if len(beam) < 2:
            return False
        best = beam[0]
        second = beam[1]
        if best.param_count <= second.param_count:
            return False
        delta_mrr = best.val_mrr - second.val_mrr
        delta_params = best.param_count - second.param_count
        efficiency = delta_mrr / max(delta_params, 1)
        if max_params is not None and best.param_count >= max_params:
            return True
        return efficiency < gamma

    def _generate_successors(self, candidate):
        successors = []
        transform_factories = [("rotation", self._make_rotation_variants), ("scale", self._make_scale_variants),
            ("translation", self._make_translation_variants), ("flip", self._make_flip_variants), ("hyperplane", self._make_hyperplane_variants)]
        parent_ops = candidate.ops()
        parent_txs = [self._build_transformation(t, p) for t, p in parent_ops]
        for tx_type, factory in transform_factories:
            for params in factory():
                tx = self._build_transformation(tx_type, params)
                score = self._score_candidate(self._compose([*parent_txs, tx]))
                successors.append(BeamCandidate(transformation_id=self._gen_id(), transformation_type=tx_type, params=params, score=score,
                    depth=candidate.depth + 1, parent_id=candidate.transformation_id, chain=[*parent_ops, (tx_type, dict(params))]))
        return successors

    def _make_rotation_variants(self):
        variants = []
        for angle in [15, 30, 45, 60, 90]:
            for axis in [(1, 0, 0), (0, 1, 0), (0, 0, 1)]:
                variants.append({"angle": float(angle), "axis_x": float(axis[0]), "axis_y": float(axis[1]), "axis_z": float(axis[2])})
        return variants
    def _make_scale_variants(self):
        return [{"factor": f} for f in [0.5, 0.75, 1.25, 1.5, 2.0]]
    def _make_translation_variants(self):
        variants = []
        for delta in [0.1, 0.25, 0.5]:
            for axis_idx in range(3):
                offset = [0.0, 0.0, 0.0]
                offset[axis_idx] = delta
                variants.append({"offset_x": offset[0], "offset_y": offset[1], "offset_z": offset[2]})
        return variants
    def _make_flip_variants(self):
        return [{"axis": float(axis)} for axis in [0, 1, 2]]
    def _make_hyperplane_variants(self):
        variants = []
        for a, b, c in [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1)]:
            for d in [-1.0, -0.5, 0.0, 0.5, 1.0]:
                variants.append({"a": float(a), "b": float(b), "c": float(c), "d": float(d)})
        return variants

    def _build_transformation(self, tx_type, params):
        if tx_type == "rotation":
            return Rotation(angle=params["angle"], axis=(params["axis_x"], params["axis_y"], params["axis_z"]))
        if tx_type == "scale":
            return Scale(factor=params["factor"])
        if tx_type == "translation":
            return Translation(offset=(params["offset_x"], params["offset_y"], params["offset_z"]))
        if tx_type == "flip":
            return Flip(axis=int(params["axis"]))
        if tx_type == "hyperplane":
            return Hyperplane(normal=(params["a"], params["b"], params["c"]), d=params["d"])
        raise ValueError(f"Unknown transformation type: {tx_type}")

    def _prune_candidates(self, candidates):
        if self.config.prune_strategy == PruneStrategy.SCORE_THRESHOLD:
            return self._prune_by_threshold(candidates)
        if self.config.prune_strategy == PruneStrategy.DIVERSITY:
            return self._prune_by_diversity(candidates)
        if self.config.prune_strategy == PruneStrategy.CONSTRAINT:
            return self._prune_by_constraint(candidates)
        candidates = self._prune_by_threshold(candidates)
        candidates = self._prune_by_diversity(candidates)
        candidates = self._prune_by_constraint(candidates)
        return candidates

    def _prune_by_threshold(self, candidates):
        kept, pruned = [], []
        for c in candidates:
            (kept if c.score >= self.config.score_threshold else pruned).append(c)
        if self.config.log_pruned and pruned:
            self.pruned_candidates.extend(pruned)
        return kept

    def _prune_by_diversity(self, candidates):
        if not candidates:
            return candidates
        sorted_cands = sorted(candidates, key=lambda c: -c.score)
        kept = [sorted_cands[0]]
        pruned = []
        for candidate in sorted_cands[1:]:
            min_sim = min(self._candidate_similarity(candidate, k) for k in kept)
            if min_sim < self.config.diversity_threshold:
                kept.append(candidate)
            else:
                pruned.append(candidate)
        if self.config.log_pruned and pruned:
            self.pruned_candidates.extend(pruned)
        return kept

    def _prune_by_constraint(self, candidates):
        if not self.config.constraint_validators:
            return candidates
        kept, pruned = [], []
        for candidate in candidates:
            tx = self._composed_transformation(candidate)
            valid = all(v(tx) for v in self.config.constraint_validators)
            (kept if valid else pruned).append(candidate)
        if self.config.log_pruned and pruned:
            self.pruned_candidates.extend(pruned)
        return kept

    def _composed_transformation(self, candidate):
        return self._compose([self._build_transformation(t, p) for t, p in candidate.ops()])

    @staticmethod
    def _compose(txs):
        return txs[0] if len(txs) == 1 else _CascadeTransformation(txs)

    @staticmethod
    def _candidate_similarity(a, b) -> float:
        ops_a, ops_b = a.ops(), b.ops()
        if len(ops_a) != len(ops_b) or any(ta != tb for (ta, _), (tb, _) in zip(ops_a, ops_b, strict=True)):
            return 0.0
        params_a = {f"{i}:{k}": v for i, (_, p) in enumerate(ops_a) for k, v in p.items()}
        params_b = {f"{i}:{k}": v for i, (_, p) in enumerate(ops_b) for k, v in p.items()}
        return BeamSearchEngine._param_similarity(params_a, params_b)

    @staticmethod
    def _param_similarity(params1, params2) -> float:
        all_keys = set(params1.keys()) | set(params2.keys())
        if not all_keys:
            return 1.0
        distances = [(params1.get(k, 0.0) - params2.get(k, 0.0)) ** 2 for k in all_keys]
        return float(1.0 / (1.0 + np.sqrt(sum(distances))))

    def search(self):
        self.search_history = []
        self.pruned_candidates = []
        if not settings.kge_enabled:
            logger.warning("BeamSearchEngine.search skipped — kge_enabled=False")
            return {"variants": [], "status": "skipped", "reason": "kge_enabled=False"}
        if self.model is None:
            raise ValueError("BeamSearch: config.model must be set before running search.")
        initial = BeamCandidate(transformation_id=self._gen_id(), transformation_type="identity", params={}, score=1.0, depth=0)
        beam = [initial]
        depth_levels = {0: [initial]}
        for depth in range(1, self.config.max_depth + 1):
            all_successors = []
            for candidate in beam:
                all_successors.extend(self._generate_successors(candidate))
            all_successors.sort(key=lambda c: -c.score)
            pruned_successors = self._prune_candidates(all_successors)
            beam = pruned_successors[: self.config.beam_width]
            depth_levels[depth] = beam
            self.search_history.append({"depth": depth, "generated": len(all_successors), "after_pruning": len(pruned_successors),
                "beam_size": len(beam), "top_score": beam[0].score if beam else 0.0})
        return {"variants": [c.to_dict() for c in beam],
            "depth_levels": {d: [c.to_dict() for c in cands] for d, cands in depth_levels.items()},
            "pruned": [c.to_dict() for c in self.pruned_candidates], "audit_trail": self.search_history,
            "search_config": {"beam_width": self.config.beam_width, "max_depth": self.config.max_depth,
                "prune_strategy": self.config.prune_strategy.value, "score_threshold": self.config.score_threshold}}
