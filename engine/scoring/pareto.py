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
import numpy.typing as npt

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


# NUM-N2: the block of rows compared against every row at once. Peak extra
# memory is ``_DOMINANCE_BLOCK * n * d`` booleans plus the ``n * n`` result.
_DOMINANCE_BLOCK = 256


def _encode_objectives(
    rows: list[dict[str, Any]],
    dims: list[str],
    directions: Mapping[str, str] | None,
) -> npt.NDArray[np.float64]:
    """Rows as an ``n x d`` matrix on which plain ``>=`` / ``>`` is ``_dominates``.

    Each value goes through ``_finite_score`` with ``_dominates``'s ``0.0`` fill
    for a missing key; a minimised dimension is negated; a non-finite or
    non-numeric value becomes ``-inf``. ``-inf`` loses to every finite value and
    ties with another ``-inf``, which is exactly how ``_dominates`` treats a
    non-finite component, so the encoding is exact (no tolerance).
    """
    matrix = np.empty((len(rows), len(dims)), dtype=np.float64)
    for col, dim in enumerate(dims):
        negate = directions is not None and directions.get(dim) == _MINIMIZE
        for row_idx, row in enumerate(rows):
            number = _finite_score(row.get(dim, 0.0))
            if number is None:
                matrix[row_idx, col] = -math.inf
            else:
                matrix[row_idx, col] = -number if negate else number
    return matrix


def _dominance_matrix(matrix: npt.NDArray[np.float64]) -> npt.NDArray[np.bool_]:
    """``D[i, j]`` is True iff row ``i`` strictly Pareto-dominates row ``j``.

    Computed in row blocks so memory stays bounded; all objectives maximised.
    """
    n = matrix.shape[0]
    dominance = np.zeros((n, n), dtype=np.bool_)
    for start in range(0, n, _DOMINANCE_BLOCK):
        block = matrix[start : start + _DOMINANCE_BLOCK, None, :]
        all_geq = np.all(block >= matrix[None, :, :], axis=2)
        any_gt = np.any(block > matrix[None, :, :], axis=2)
        dominance[start : start + _DOMINANCE_BLOCK] = all_geq & any_gt
    return dominance


def _dominated_mask(matrix: npt.NDArray[np.float64]) -> npt.NDArray[np.bool_]:
    """``mask[j]`` is True iff some row strictly Pareto-dominates row ``j``.

    The rank-0 front only needs one bit per row, so no ``n x n`` matrix is built.
    Rows are visited in order and a row already known to be dominated is skipped,
    as the pairwise loop does. Each visited row costs one ``O(n * d)`` pass that
    marks it if anything dominates it and marks every row it dominates. Strict
    dominance is transitive, so a skipped row cannot dominate a row that some
    visited row does not also dominate, and the mask is exact. Memory is
    ``O(n * d)``; on fronts that dominate most rows, few rows are visited.
    """
    n = matrix.shape[0]
    dominated = np.zeros(n, dtype=np.bool_)
    for i in range(n):
        if dominated[i]:
            continue
        geq = matrix >= matrix[i]
        gt = matrix > matrix[i]
        # Rows that dominate i: >= everywhere and > somewhere.
        if np.any(np.all(geq, axis=1) & np.any(gt, axis=1)):
            dominated[i] = True
        # Rows that i dominates: <= everywhere and < somewhere.
        dominated |= ~np.any(gt, axis=1) & ~np.all(geq, axis=1)
    return dominated


def compute_pareto_front(
    candidates: list[ParetoCandidate],
    directions: Mapping[str, str] | None = None,
    *,
    dimension_names: list[str] | None = None,
) -> ParetoFront:
    """Compute the rank-0 Pareto front.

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
        Partitioned into non-dominated and dominated sets, each in input order.

    NUM-N2: a candidate is dominated iff some other candidate dominates it
    under ``_dominates``; the result is identical to the pairwise loop.
    ``_dominated_mask`` keeps the loop's skip of known-dominated rows and
    builds no ``n x n`` matrix, so the ordinary path stays ``O(n * d)`` memory.
    """
    if not candidates:
        return ParetoFront(
            non_dominated=[],
            dominated=[],
            dimension_names=[],
            front_size=0,
        )

    dims = _front_dimensions(candidates, dimension_names)
    matrix = _encode_objectives([c.dimension_scores for c in candidates], dims, directions)
    dominated_flags = _dominated_mask(matrix)
    non_dominated: list[ParetoCandidate] = []
    dominated_list: list[ParetoCandidate] = []
    for idx, cand in enumerate(candidates):
        if dominated_flags[idx]:
            cand.is_dominated = True
            dominated_list.append(cand)
        else:
            cand.is_dominated = False
            non_dominated.append(cand)
    return ParetoFront(
        non_dominated=non_dominated,
        dominated=dominated_list,
        dimension_names=dims,
    )


def _partition_by_dominance(
    candidates: list[ParetoCandidate],
    dominated_flags: list[bool],
) -> tuple[list[ParetoCandidate], list[ParetoCandidate]]:
    """Split candidates into non-dominated and dominated lists, resetting the flag on the front."""
    non_dominated: list[ParetoCandidate] = []
    dominated_list: list[ParetoCandidate] = []
    for idx, cand in enumerate(candidates):
        if dominated_flags[idx]:
            cand.is_dominated = True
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

    SI-06 (``pareto_precut_enabled``): O(n² · d) time and O(n²) memory, so
    callers bound ``n``. Every vector must carry every dimension in ``dims``: a
    missing value is never invented here. NUM-N2: the pairwise dominance is
    one vectorised matrix shared with ``compute_pareto_front``.
    """
    n = len(vectors)
    if n == 0:
        return []
    dominance = _dominance_matrix(_encode_objectives(list(vectors), dims, directions))
    remaining = dominance.sum(axis=0)
    ranks = np.full(n, -1, dtype=np.int64)
    current = np.flatnonzero(remaining == 0)
    rank = 0
    while current.size:
        ranks[current] = rank
        remaining = remaining - dominance[current].sum(axis=0)
        current = np.flatnonzero((remaining == 0) & (ranks < 0))
        rank += 1
    return [int(r) for r in ranks]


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


# NUM-N3: weight vectors scored per chunk, so the outcome-by-vector matrices
# stay bounded (``m * _WEIGHT_CHUNK`` float64 each).
_WEIGHT_CHUNK = 256


def _batch_ndcg(
    samples: npt.NDArray[np.float64],
    dimension_names: list[str],
    outcome_history: list[dict[str, Any]],
    directions: Mapping[str, str] | None,
) -> list[float]:
    """NDCG of every weight vector (row of ``samples``), bit-identical to
    ``_evaluate_weight_vector``.

    Exactness: each outcome's score is accumulated term by term in that
    outcome's own key order (one IEEE multiply and add per term, the order
    the scalar loop uses); a skipped term (non-finite value, unknown key) adds
    nothing. Ties keep history order (stable sort), and DCG is a sequential
    cumulative sum of the same ``1 / log2(i + 2)`` discounts. A vector whose
    scores are not all finite is scored by the scalar path instead.
    """
    k = len(dimension_names)
    column = {dim: i for i, dim in enumerate(dimension_names)}  # last wins, as in the weight dict
    terms = [_outcome_terms(outcome, column, k, directions) for outcome in outcome_history]
    relevance = np.array(
        [1.0 if outcome.get("was_selected", False) else 0.0 for outcome in outcome_history], dtype=np.float64
    )
    term_col, term_val, term_on = _term_matrices(terms, k)
    m = len(outcome_history)
    discount = np.array([1.0 / math.log2(i + 2) for i in range(m)], dtype=np.float64)
    ideal = _dcg(sorted(relevance.tolist(), reverse=True))

    scores_out: list[float] = []
    for start in range(0, samples.shape[0], _WEIGHT_CHUNK):
        chunk = samples[start : start + _WEIGHT_CHUNK]
        scalarised = _scalarise(chunk, term_col, term_val, term_on)
        order = np.argsort(-scalarised, axis=0, kind="stable")
        dcg = np.add.accumulate(relevance[order] * discount[:, None], axis=0)[-1] if m else np.zeros(chunk.shape[0])
        finite = np.isfinite(scalarised).all(axis=0)
        for offset in range(chunk.shape[0]):
            if not finite[offset]:
                w = {dim: float(chunk[offset, i]) for i, dim in enumerate(dimension_names)}
                scores_out.append(_evaluate_weight_vector(w, outcome_history, 0.1, directions)[0])
            else:
                scores_out.append(0.0 if ideal == 0 else float(dcg[offset]) / ideal)
    return scores_out


def _outcome_terms(
    outcome: dict[str, Any],
    column: Mapping[str, int],
    k: int,
    directions: Mapping[str, str] | None,
) -> list[tuple[int, float]]:
    """One outcome's ``(weight column, signed value)`` terms in its own key order.

    A non-finite or non-numeric value adds nothing (skipped, as the scalar loop
    does); a key outside the weight dimensions maps to column ``k``, the zero
    weight.
    """
    raw_scores = outcome.get("dimension_scores", {})
    dim_scores = raw_scores if isinstance(raw_scores, dict) else {}
    row_terms: list[tuple[int, float]] = []
    for dim, raw in dim_scores.items():
        number = _finite_score(raw)
        if number is None:
            continue
        if directions is not None and directions.get(dim) == _MINIMIZE:
            number = -number
        row_terms.append((column.get(dim, k), number))
    return row_terms


def _term_matrices(
    terms: list[list[tuple[int, float]]], k: int
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float64], npt.NDArray[np.bool_]]:
    """Pad per-outcome terms into ``(outcome, position)`` column, value and presence matrices."""
    width = max((len(t) for t in terms), default=0)
    term_col = np.full((len(terms), width), k, dtype=np.int64)  # column k is the zero weight
    term_val = np.zeros((len(terms), width), dtype=np.float64)
    term_on = np.zeros((len(terms), width), dtype=np.bool_)
    for row_idx, row_terms in enumerate(terms):
        for pos, (col, number) in enumerate(row_terms):
            term_col[row_idx, pos] = col
            term_val[row_idx, pos] = number
            term_on[row_idx, pos] = True
    return term_col, term_val, term_on


def _scalarise(
    chunk: npt.NDArray[np.float64],
    term_col: npt.NDArray[np.int64],
    term_val: npt.NDArray[np.float64],
    term_on: npt.NDArray[np.bool_],
) -> npt.NDArray[np.float64]:
    """Every outcome's weighted score under every vector of ``chunk``: ``(outcome, vector)``.

    Terms are added position by position, so each outcome's sum follows its own
    key order with one multiply and one add per term, exactly as the scalar loop.
    """
    weights = np.vstack([chunk.T, np.zeros((1, chunk.shape[0]), dtype=np.float64)])  # (k + 1, c)
    scalarised = np.zeros((term_col.shape[0], chunk.shape[0]), dtype=np.float64)
    for pos in range(term_col.shape[1]):
        contribution = weights[term_col[:, pos], :] * term_val[:, pos, None]
        scalarised = np.where(term_on[:, pos, None], scalarised + contribution, scalarised)
    return scalarised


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

    all_samples = np.vstack([baseline_arr.reshape(1, -1), raw_samples])

    # NUM-N3: NDCG for every vector at once (bit-identical to the scalar
    # _evaluate_weight_vector); diversity and coverage stay per vector.
    ndcg_scores = (
        _batch_ndcg(all_samples, dimension_names, outcome_history, directions)
        if outcome_history
        else [0.0] * all_samples.shape[0]
    )
    weight_vectors: list[WeightVector] = []
    for row, ndcg_val in zip(all_samples, ndcg_scores, strict=True):
        # ``row`` is a float64 ndarray row (Dirichlet samples + normalised baseline).
        w = {dim: float(row[i]) for i, dim in enumerate(dimension_names)}
        weight_vectors.append(
            WeightVector(
                weights=w,
                ndcg_score=ndcg_val,
                diversity_score=_shannon_entropy(w),
                coverage_score=_coverage(w),
            )
        )

    # Pareto-filter on (ndcg, diversity, coverage) — all maximised (NUM-N2:
    # the shared rank-0 mask, no n x n matrix; every objective is finite)
    n_total = len(weight_vectors)
    objective_matrix = np.array(
        [[wv.ndcg_score, wv.diversity_score, wv.coverage_score] for wv in weight_vectors],
        dtype=np.float64,
    ).reshape(n_total, 3)
    dominated_flags = _dominated_mask(objective_matrix)

    front = [wv for idx, wv in enumerate(weight_vectors) if not dominated_flags[idx]]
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
