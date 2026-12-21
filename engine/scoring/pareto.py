"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [scoring]
tags: [pareto, multi-objective, scoring]
owner: engine-team
status: active
--- /L9_META ---

Pareto-optimal scoring utilities for multi-objective candidate filtering
and Dirichlet-sampled weight discovery.

Planned extensions (post-MVP):
- Tchebycheff scalarisation (replaces simple additive weighting)
- Adaptive Dirichlet concentration (replaces uniform alpha=1)
- Graph-space diversity metric
- Two-level hierarchy for multi-objective optimization
- Entropy-as-uncertainty signal (Shannon entropy computed but not used as uncertainty)
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


# ── Data structures ──────────────────────────────────────────────────────────


@dataclass
class ParetoCandidate:
    """A single candidate with per-dimension scores."""

    candidate_id: str
    dimension_scores: dict[str, float]
    weighted_score: float = 0.0
    is_dominated: bool = False


@dataclass
class ParetoFront:
    """Result of a Pareto dominance computation."""

    non_dominated: list[ParetoCandidate]
    dominated: list[ParetoCandidate]
    dimension_names: list[str]
    front_size: int = 0

    def __post_init__(self) -> None:
        self.front_size = len(self.non_dominated)


@dataclass
class WeightVector:
    """A single weight configuration with evaluated objective scores."""

    weights: dict[str, float]
    ndcg_score: float = 0.0
    diversity_score: float = 0.0
    coverage_score: float = 0.0


# ── Dominance check ─────────────────────────────────────────────────────────


_MINIMIZE = "minimize"


def _finite_score(value: object) -> float | None:
    """A comparable score, or None when the value is missing or not finite.

    ``NaN`` and infinities compare false in both directions, so a candidate
    whose only "advantage" is ``NaN`` used to share the front with a strictly
    better finite candidate. A non-finite value is not a score. A bool is a
    0/1 magnitude, matching the previous numeric comparison.
    """
    if isinstance(value, bool):
        value = float(value)
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _dominates(
    a: dict[str, float],
    b: dict[str, float],
    dims: list[str],
    directions: Mapping[str, str] | None = None,
) -> bool:
    """Strict Pareto dominance: A dominates B iff A[i] >= B[i] for all dims
    and A[i] > B[i] for at least one dim.

    RU-019 / CEG-COR-026: ``directions`` maps a dimension to ``"minimize"`` or
    ``"maximize"``. A minimised dimension is compared on negated values; any
    dimension not mapped to ``"minimize"`` (including ``directions=None``) is
    maximised, so existing callers are unchanged.

    A non-finite component loses to a finite one and never counts as a win.
    Two non-finite components on the same dimension are a tie on that dimension.
    A missing key stays ``0.0``, the historical fill.
    """
    at_least_one_strict = False
    for d in dims:
        outcome = _dominance_on_dimension(a, b, d, directions)
        if outcome is None:
            return False
        if outcome:
            at_least_one_strict = True
    return at_least_one_strict


def _oriented_scores(
    a: dict[str, float],
    b: dict[str, float],
    dim: str,
    directions: Mapping[str, str] | None,
) -> tuple[float | None, float | None]:
    """Finite scores for one dimension, negated when that dimension is minimised."""
    va = _finite_score(a.get(dim, 0.0))
    vb = _finite_score(b.get(dim, 0.0))
    if directions is not None and directions.get(dim) == _MINIMIZE:
        if va is not None:
            va = -va
        if vb is not None:
            vb = -vb
    return va, vb


def _dominance_on_dimension(
    a: dict[str, float],
    b: dict[str, float],
    dim: str,
    directions: Mapping[str, str] | None,
) -> bool | None:
    """Per-dimension dominance: True if A is strictly better, False if tied, None if A loses."""
    va, vb = _oriented_scores(a, b, dim, directions)
    if va is None and vb is None:
        return False
    if va is None:
        return None
    if vb is None:
        return True
    if va < vb:
        return None
    return va > vb


# ── Core Pareto front computation ────────────────────────────────────────────


def _front_dimensions(candidates: list[ParetoCandidate], dimension_names: list[str] | None) -> list[str]:
    """The dimensions dominance compares, independent of candidate order.

    SC-004: under ``pareto_front_declared_dimensions_enabled`` the declared
    ``dimension_names`` when given, else the sorted union of every candidate's
    keys. Off: ``candidates[0]``'s keys, the historical (order-dependent) choice.
    """
    from engine.config.settings import settings

    if not settings.pareto_front_declared_dimensions_enabled:
        return sorted(candidates[0].dimension_scores.keys())
    if dimension_names is not None:
        return list(dict.fromkeys(dimension_names))
    keys: set[str] = set()
    for cand in candidates:
        keys.update(cand.dimension_scores.keys())
    return sorted(keys)


def compute_pareto_front(
    candidates: list[ParetoCandidate],
    directions: Mapping[str, str] | None = None,
    *,
    dimension_names: list[str] | None = None,
) -> ParetoFront:
    """Compute the rank-0 Pareto front via O(n² · d) pairwise dominance.

    Parameters
    ----------
    candidates : list[ParetoCandidate]
        Candidates with populated ``dimension_scores``.
    directions : Mapping[str, str] | None
        Optional per-dimension ``"minimize"`` / ``"maximize"``. ``None``
        (default) maximises every dimension.
    dimension_names : list[str] | None
        SC-004: the dimensions to compare (the declared objectives / active
        dimensions). ``None`` compares the union of every candidate's keys.
        A key a candidate lacks keeps the historical ``0.0`` fill.

    Returns
    -------
    ParetoFront
        Partitioned into non-dominated and dominated sets.
    """
    if not candidates:
        return ParetoFront(
            non_dominated=[],
            dominated=[],
            dimension_names=[],
            front_size=0,
        )

    dims = _front_dimensions(candidates, dimension_names)
    dominated_flags = _pairwise_dominated_flags(candidates, dims, directions)
    non_dominated, dominated_list = _partition_by_dominance(candidates, dominated_flags)
    return ParetoFront(
        non_dominated=non_dominated,
        dominated=dominated_list,
        dimension_names=dims,
    )


def _pairwise_dominated_flags(
    candidates: list[ParetoCandidate],
    dims: list[str],
    directions: Mapping[str, str] | None,
) -> list[bool]:
    """Mark each candidate dominated by any other under ``_dominates``."""
    n = len(candidates)
    dominated_flags = [False] * n
    for i in range(n):
        if dominated_flags[i]:
            continue
        for j in range(n):
            if i == j or dominated_flags[j]:
                continue
            if _dominates(
                candidates[j].dimension_scores,
                candidates[i].dimension_scores,
                dims,
                directions,
            ):
                dominated_flags[i] = True
                candidates[i].is_dominated = True
                break
    return dominated_flags


def _partition_by_dominance(
    candidates: list[ParetoCandidate],
    dominated_flags: list[bool],
) -> tuple[list[ParetoCandidate], list[ParetoCandidate]]:
    """Split candidates into non-dominated and dominated lists, resetting the flag on the front."""
    non_dominated: list[ParetoCandidate] = []
    dominated_list: list[ParetoCandidate] = []
    for idx, cand in enumerate(candidates):
        if dominated_flags[idx]:
            dominated_list.append(cand)
        else:
            cand.is_dominated = False
            non_dominated.append(cand)
    return non_dominated, dominated_list


def non_dominated_ranks(
    vectors: list[dict[str, float]],
    dims: list[str],
    directions: Mapping[str, str] | None = None,
) -> list[int]:
    """Front rank of every vector: 0 for the non-dominated set, 1 for the set
    non-dominated once rank 0 is removed, and so on (fast non-dominated sort).

    SI-06 (``pareto_precut_enabled``): one pairwise pass, O(n² · d) time and
    O(n²) worst-case memory, so callers bound ``n``. Every vector must carry
    every dimension in ``dims``: a missing value is never invented here.
    """
    dominates, dominated_count = _domination_graph(vectors, dims, directions)
    return _peel_fronts(dominates, dominated_count)


def _domination_graph(
    vectors: list[dict[str, float]],
    dims: list[str],
    directions: Mapping[str, str] | None,
) -> tuple[list[list[int]], list[int]]:
    """For each vector, the indices it dominates and the count dominating it."""
    n = len(vectors)
    dominated_count = [0] * n
    dominates: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if _dominates(vectors[i], vectors[j], dims, directions):
                dominates[i].append(j)
                dominated_count[j] += 1
            elif _dominates(vectors[j], vectors[i], dims, directions):
                dominates[j].append(i)
                dominated_count[i] += 1
    return dominates, dominated_count


def _peel_fronts(dominates: list[list[int]], dominated_count: list[int]) -> list[int]:
    """Assign front ranks by repeatedly removing the current non-dominated set."""
    remaining = list(dominated_count)
    ranks = [0] * len(remaining)
    current = [i for i, count in enumerate(remaining) if count == 0]
    rank = 0
    while current:
        following: list[int] = []
        for i in current:
            ranks[i] = rank
            for j in dominates[i]:
                remaining[j] -= 1
                if remaining[j] == 0:
                    following.append(j)
        current = following
        rank += 1
    return ranks


# ── Weight discovery via Dirichlet sampling ──────────────────────────────────


def _shannon_entropy(weights: dict[str, float]) -> float:
    """Normalised Shannon entropy of a weight distribution."""
    vals = np.array(list(weights.values()), dtype=np.float64)
    vals = vals[vals > 0]
    if len(vals) <= 1:
        return 0.0
    total = vals.sum()
    if total == 0:
        return 0.0
    p = vals / total
    # float() of a numpy float64 reduction over a float64 array: cannot raise.
    raw_h = -float(np.sum(p * np.log(p)))
    max_h = math.log(len(vals))
    if max_h == 0:
        return 0.0
    return raw_h / max_h


def _coverage(weights: dict[str, float], threshold: float = 0.05) -> float:
    """Fraction of dimensions with weight > threshold."""
    if not weights:
        return 0.0
    above = sum(1 for v in weights.values() if v > threshold)
    return above / len(weights)


def _dcg(relevances: list[float], k: int | None = None) -> float:
    """Discounted cumulative gain."""
    # Not a singleton: ``k`` is a local default for an optional argument.
    if k is None:
        k = len(relevances)
    total = 0.0
    for i, rel in enumerate(relevances[:k]):
        total += rel / math.log2(i + 2)
    return total


def _ndcg(relevances: list[float]) -> float:
    """Normalised DCG."""
    if not relevances:
        return 0.0
    dcg_val = _dcg(relevances)
    ideal = _dcg(sorted(relevances, reverse=True))
    if ideal == 0:
        return 0.0
    return dcg_val / ideal


def _evaluate_weight_vector(
    w: dict[str, float],
    outcome_history: list[dict[str, Any]] | None,
    ema_alpha: float,
    directions: Mapping[str, str] | None = None,
) -> tuple[float, float, float]:
    """Return (ndcg_score, diversity_score, coverage_score) for a weight vector.

    RU-024 / CEG-COR-031: NDCG measures how well ``w`` ranks the outcomes that
    were selected. Outcomes are ordered by their scalarised score under ``w``
    (descending; ties keep history order), each carries the selection label as
    its relevance (1.0 selected, 0.0 not), and NDCG = DCG(that order) /
    DCG(ideal order). Sorting the relevances themselves, as before, made every
    vector score 1.0. An empty history, or one with no selected outcome, scores
    0.0. ``ema_alpha`` is retained for signature compatibility; the binary label
    does not down-weight non-selected outcomes further.

    NUM-DIR: ``directions`` maps a dimension to ``"minimize"`` / ``"maximize"``.
    A minimised dimension contributes its negated score, so a lower value ranks
    higher, as in ``_dominates``. ``None`` maximises every dimension.
    """
    del ema_alpha
    diversity = _shannon_entropy(w)
    coverage = _coverage(w)

    if not outcome_history:
        return 0.0, diversity, coverage

    ranked: list[tuple[float, float]] = []  # (scalarised score, relevance label)
    for outcome in outcome_history:
        raw_scores = outcome.get("dimension_scores", {})
        dim_scores = raw_scores if isinstance(raw_scores, dict) else {}
        was_selected: bool = outcome.get("was_selected", False)
        scalarised = 0.0
        for dim, raw in dim_scores.items():
            number = _finite_score(raw)
            if number is None:
                continue
            if directions is not None and directions.get(dim) == _MINIMIZE:
                number = -number
            scalarised += w.get(dim, 0.0) * number
        ranked.append((scalarised, 1.0 if was_selected else 0.0))

    ranked.sort(key=lambda pair: pair[0], reverse=True)  # stable for ties
    ndcg_val = _ndcg([relevance for _, relevance in ranked])
    return ndcg_val, diversity, coverage


def discover_pareto_weights(
    dimension_names: list[str],
    current_weights: dict[str, float],
    outcome_history: list[dict[str, Any]] | None = None,
    n_samples: int = 50,
    seed: int = 42,
    *,
    directions: Mapping[str, str] | None = None,
) -> list[WeightVector]:
    """Discover Pareto-non-dominated weight vectors via Dirichlet sampling.

    Parameters
    ----------
    dimension_names : list[str]
        Names of scoring dimensions.
    current_weights : dict[str, float]
        Baseline weight vector (always included as sample[0]).
    outcome_history : list[dict] | None
        Past outcome dicts with ``dimension_scores`` and ``was_selected``.
    n_samples : int
        Number of weight vectors to sample (including baseline).
    seed : int
        RNG seed for reproducibility.
    directions : Mapping[str, str] | None
        NUM-DIR: per-dimension ``"minimize"`` / ``"maximize"`` used when a
        weight vector ranks the outcome history. ``None`` maximises all.

    Returns
    -------
    list[WeightVector]
        Pareto-non-dominated weight vectors sorted by ``ndcg_score`` desc.
    """
    if not dimension_names:
        return []

    all_samples = _dirichlet_weight_samples(dimension_names, current_weights, n_samples, seed)
    ema_alpha = 0.1

    weight_vectors: list[WeightVector] = []
    for row in all_samples:
        # ``row`` is a float64 ndarray row (Dirichlet samples + normalised baseline).
        w = {dim: float(row[i]) for i, dim in enumerate(dimension_names)}
        ndcg_val, div_val, cov_val = _evaluate_weight_vector(w, outcome_history, ema_alpha, directions)
        weight_vectors.append(
            WeightVector(
                weights=w,
                ndcg_score=ndcg_val,
                diversity_score=div_val,
                coverage_score=cov_val,
            )
        )

    front = _non_dominated_weight_vectors(weight_vectors)
    front.sort(key=lambda wv: wv.ndcg_score, reverse=True)
    n_total = len(weight_vectors)

    n_front = len(front)
    pct_pruned = round((1.0 - n_front / n_total) * 100, 1) if n_total else 0.0
    logger.info(
        "Pareto weight discovery: %d/%d vectors on front (%.1f%% pruned)",
        n_front,
        n_total,
        pct_pruned,
    )

    return front


def _dirichlet_weight_samples(
    dimension_names: list[str],
    current_weights: dict[str, float],
    n_samples: int,
    seed: int,
) -> np.ndarray:
    """Baseline weight row plus ``n_samples - 1`` Dirichlet samples."""
    rng = np.random.default_rng(seed)
    k = len(dimension_names)
    alpha = np.ones(k, dtype=np.float64)
    raw_samples = rng.dirichlet(alpha, size=max(n_samples - 1, 0))
    baseline_arr = np.array(
        [current_weights.get(d, 1.0 / k) for d in dimension_names],
        dtype=np.float64,
    )
    bsum = baseline_arr.sum()
    if bsum > 0:
        baseline_arr /= bsum
    else:
        baseline_arr = np.ones(k, dtype=np.float64) / k
    return np.vstack([baseline_arr.reshape(1, -1), raw_samples])


def _weight_vector_dominates(left: WeightVector, right: WeightVector) -> bool:
    """True when ``left`` is at least as good as ``right`` on every objective and strictly better on one."""
    objectives = ("ndcg_score", "diversity_score", "coverage_score")
    all_geq = True
    any_strict = False
    for obj in objectives:
        a_val = getattr(left, obj)
        b_val = getattr(right, obj)
        if a_val < b_val:
            all_geq = False
            break
        if a_val > b_val:
            any_strict = True
    return all_geq and any_strict


def _non_dominated_weight_vectors(weight_vectors: list[WeightVector]) -> list[WeightVector]:
    """Pareto-filter on (ndcg, diversity, coverage) — all maximised."""
    n_total = len(weight_vectors)
    dominated_flags = [False] * n_total
    for i in range(n_total):
        if dominated_flags[i]:
            continue
        for j in range(n_total):
            if i == j or dominated_flags[j]:
                continue
            if _weight_vector_dominates(weight_vectors[j], weight_vectors[i]):
                dominated_flags[i] = True
                break
    return [wv for idx, wv in enumerate(weight_vectors) if not dominated_flags[idx]]
