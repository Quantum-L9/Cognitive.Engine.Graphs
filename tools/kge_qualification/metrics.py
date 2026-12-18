"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, metrics, calibration]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification metrics: ranking, calibration and paired uncertainty.

Pure NumPy. These are the metrics CEG lacks (existing_capability_reuse_matrix.yaml):
NDCG, KS drift and quantile CIs stay where they live (engine/scoring/calibration.py,
engine/scoring/pareto.py, tools/release_benchmark.py) and are not re-implemented here.

* Ranks are "realistic": ties averaged, non-finite scores last, so a constant
  scorer sits mid-rank and a NaN never wins.
* Calibration metrics refuse non-finite probabilities and non-binary labels:
  unknown is not a label.
* ``fit_platt_reference`` cross-checks ``CompoundE3D.calibrate_platt``; it is not
  a second calibration provider (see additional_findings.yaml NF-01).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


def realistic_rank(scores: Mapping[str, float], target: str) -> float:
    """1-based rank of ``target`` (higher score is better), ties averaged, non-finite last."""
    s_t = scores[target]
    if not math.isfinite(s_t):
        return float(len(scores))
    vals = np.array([v if math.isfinite(v) else -np.inf for v in scores.values()], dtype=np.float64)
    greater = int(np.sum(vals > s_t))
    equal = int(np.sum(vals == s_t))  # includes the target
    return greater + (equal + 1) / 2.0


@dataclass
class RankingReport:
    n: int
    mrr: float
    hits: dict[int, float]
    mean_rank: float
    ranks: list[float] = field(repr=False)

    def summary(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("ranks")
        return d


def ranking_report(ranks: Sequence[float], ks: Sequence[int] = (1, 3, 10)) -> RankingReport:
    r = np.asarray(ranks, dtype=np.float64)
    if r.size == 0:
        return RankingReport(0, float("nan"), {k: float("nan") for k in ks}, float("nan"), [])
    return RankingReport(
        n=int(r.size),
        mrr=float(np.mean(1.0 / r)),
        hits={k: float(np.mean(r <= k)) for k in ks},
        mean_rank=float(np.mean(r)),
        ranks=[float(x) for x in r],
    )


def _validate_probs(p: Sequence[float], y: Sequence[int]) -> tuple[FloatArray, FloatArray]:
    pa = np.asarray(p, dtype=np.float64)
    ya = np.asarray(y, dtype=np.float64)
    if pa.shape != ya.shape or pa.size == 0:
        msg = "probabilities and labels must be non-empty and equal length"
        raise ValueError(msg)
    if not np.all(np.isfinite(pa)) or np.any((pa < 0) | (pa > 1)):
        msg = "probabilities must be finite and in [0, 1]"
        raise ValueError(msg)
    if not np.all(np.isin(ya, (0.0, 1.0))):
        msg = "labels must be 0/1 (unknown is not a label)"
        raise ValueError(msg)
    return pa, ya


def brier(p: Sequence[float], y: Sequence[int]) -> float:
    pa, ya = _validate_probs(p, y)
    return float(np.mean((pa - ya) ** 2))


def log_loss(p: Sequence[float], y: Sequence[int], eps: float = 1e-12) -> float:
    pa, ya = _validate_probs(p, y)
    pa = np.clip(pa, eps, 1 - eps)
    return float(-np.mean(ya * np.log(pa) + (1 - ya) * np.log(1 - pa)))


def reliability_bins(p: Sequence[float], y: Sequence[int], n_bins: int = 10) -> list[dict[str, float]]:
    pa, ya = _validate_probs(p, y)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.clip(np.digitize(pa, edges[1:-1], right=True), 0, n_bins - 1)
    out = []
    for b in range(n_bins):
        m = idx == b
        out.append(
            {
                "lo": float(edges[b]),
                "hi": float(edges[b + 1]),
                "n": int(m.sum()),
                "mean_p": float(pa[m].mean()) if m.any() else float("nan"),
                "frac_pos": float(ya[m].mean()) if m.any() else float("nan"),
            }
        )
    return out


def ece(p: Sequence[float], y: Sequence[int], n_bins: int = 10) -> float:
    """Expected calibration error over equal-width bins."""
    bins = reliability_bins(p, y, n_bins)
    n = sum(b["n"] for b in bins)
    return float(sum(b["n"] / n * abs(b["mean_p"] - b["frac_pos"]) for b in bins if b["n"]))


def fit_platt_reference(d: Sequence[float], y: Sequence[int], iters: int = 100) -> tuple[float, float, bool]:
    """Platt fit of P = sigmoid(-(alpha*d - beta)) by Newton with backtracking.

    Returns (alpha, beta, converged). Refuses non-finite distances, non-binary
    labels and a single class.
    """
    da = np.asarray(d, dtype=np.float64)
    _, ya = _validate_probs(np.full(da.shape, 0.5), y)
    if not np.all(np.isfinite(da)):
        msg = "distances must be finite"
        raise ValueError(msg)
    if ya.min() == ya.max():
        msg = "both classes must be present"
        raise ValueError(msg)
    w = np.array([1.0, 0.0])  # z = -alpha*d + beta
    x = np.stack([-da, np.ones_like(da)], axis=1)

    def nll(wv: FloatArray) -> float:
        z = x @ wv
        return float(np.sum(np.logaddexp(0.0, z) - ya * z))

    f = nll(w)
    for _ in range(iters):
        z = x @ w
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -500, 500)))
        g = x.T @ (p - ya)
        h = x.T @ (x * (p * (1 - p))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(h, g)
        t = 1.0
        cand, fc = w, f
        while t > 1e-8:  # accept only a decrease
            cand = w - t * step
            fc = nll(cand)
            if fc <= f:
                break
            t *= 0.5
        else:
            return float(w[0]), float(w[1]), False
        f_prev = f
        w, f = cand, fc
        if abs(f_prev - f) < 1e-12 * max(1.0, abs(f)) or float(np.max(np.abs(t * step))) < 1e-10:
            return float(w[0]), float(w[1]), True
    return float(w[0]), float(w[1]), False


def bootstrap_ci(
    values: Sequence[float],
    stat: Callable[[FloatArray], float] = lambda a: float(np.mean(a)),
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple[float, float, float]:
    """(statistic, lower, upper) by seeded percentile bootstrap."""
    v = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, v.size, size=(n_boot, v.size))
    boots = np.array([stat(v[i]) for i in idx])
    return float(stat(v)), float(np.quantile(boots, alpha / 2)), float(np.quantile(boots, 1 - alpha / 2))


def paired_bootstrap_delta(
    a: Sequence[float], b: Sequence[float], *, n_boot: int = 2000, seed: int = 0
) -> dict[str, float]:
    """Mean(a - b) over the same queries, 95% CI and one-sided P(delta <= 0)."""
    if len(a) != len(b) or not a:
        msg = "paired samples must be non-empty and equal length"
        raise ValueError(msg)
    da = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, da.size, size=(n_boot, da.size))
    boots = da[idx].mean(axis=1)
    return {
        "delta": float(da.mean()),
        "ci_lo": float(np.quantile(boots, 0.025)),
        "ci_hi": float(np.quantile(boots, 0.975)),
        "p_not_better": float(np.mean(boots <= 0.0)),
    }


def auc(scores: Mapping[str, float], labels: Mapping[str, int]) -> float:
    """Mann-Whitney AUC, ties counted half, non-finite scores lowest. NaN when a class is empty."""
    fix = [(-math.inf if not math.isfinite(scores[k]) else scores[k], labels[k]) for k in labels]
    pos = np.array([s for s, y in fix if y == 1])
    neg = np.array([s for s, y in fix if y == 0])
    if pos.size == 0 or neg.size == 0:
        return float("nan")
    wins = (pos[:, None] > neg[None, :]).sum() + 0.5 * (pos[:, None] == neg[None, :]).sum()
    return float(wins / (pos.size * neg.size))


def auc_ci(
    scores: Mapping[str, float], labels: Mapping[str, int], *, n_boot: int = 1000, seed: int = 0
) -> tuple[float, float]:
    """Percentile bootstrap CI of the AUC, resampling labelled items."""
    keys = sorted(labels)
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        samp = [keys[i] for i in rng.integers(0, len(keys), len(keys))]
        lab = {f"{k}#{j}": labels[k] for j, k in enumerate(samp)}
        sco = {f"{k}#{j}": scores[k] for j, k in enumerate(samp)}
        a = auc(sco, lab)
        if not math.isnan(a):
            vals.append(a)
    if not vals:
        return (float("nan"), float("nan"))
    return float(np.quantile(vals, 0.025)), float(np.quantile(vals, 0.975))
