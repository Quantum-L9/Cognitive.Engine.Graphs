"""KGE qualification harness library (scratch; not repository code).

Pure NumPy. No new embedding architecture, no new tensor framework. Every model
under test is either an existing CEG class driven through its public/private
surface at CEG main, or a deterministic graph heuristic used as a baseline.

Sections
  1. Fixture identity      canonical hashing of triples/splits
  2. Temporal splits       chronological train/valid/test with leakage checks
  3. Candidate policies    uniform / filtered / type-compatible candidate sets
  4. Ranking metrics       filtered rank, MRR, Hits@k, Recall@k, Precision@k
  5. Calibration metrics   Brier, log loss, ECE, reliability bins
  6. Uncertainty           seeded bootstrap CI and paired bootstrap
  7. Baselines             popularity, relation-popularity, common neighbours,
                           Adamic-Adar (heuristics CEG's GDS co-occurrence approximates)
  8. Receipt               evidence-bound result envelope
  9. CEG checkout          validated CEG_ROOT and its revision, read with no shell

Ties are ranked pessimistically-optimistic average ("realistic" rank) so a
constant scorer cannot look good. Unknown is never coerced to a negative label:
labels come only from observed later events; an unobserved pair is "unknown".
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

Triple = tuple[str, str, str]


# ---------------------------------------------------------------- 1. identity
def canonical_digest(obj: Any) -> str:
    """sha256 over canonical JSON (sorted keys, no whitespace)."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=list).encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def triples_digest(triples: Iterable[Triple]) -> str:
    return canonical_digest(sorted(tuple(t) for t in triples))


# ---------------------------------------------------------------- 2. splits
@dataclass(frozen=True)
class TimedTriple:
    head: str
    relation: str
    tail: str
    t: int  # event time (ordinal day); the only ordering authority

    def triple(self) -> Triple:
        return (self.head, self.relation, self.tail)


@dataclass(frozen=True)
class TemporalSplit:
    train: tuple[Triple, ...]
    valid: tuple[Triple, ...]
    test: tuple[Triple, ...]
    train_cutoff: int
    valid_cutoff: int
    dropped_repeats: int
    dropped_unseen_entities: int
    digest: str


def chronological_split(
    events: Sequence[TimedTriple],
    train_cutoff: int,
    valid_cutoff: int,
    *,
    drop_repeats: bool = True,
    require_seen_entities: bool = True,
) -> TemporalSplit:
    """Split by event time only.

    train : t <= train_cutoff
    valid : train_cutoff < t <= valid_cutoff
    test  : t > valid_cutoff
    Leakage controls:
      * a later event that restates an earlier (h, r, t) is a repeat, not a
        discovery, and is dropped from valid/test (drop_repeats);
      * valid/test events whose head or tail never appears at or before the
        split's own cutoff are dropped and counted (transductive models cannot
        score them; cold-start is reported as its own slice, never silently).
    """
    if not train_cutoff < valid_cutoff:
        msg = "train_cutoff must precede valid_cutoff"
        raise ValueError(msg)
    ordered = sorted(events, key=lambda e: (e.t, e.head, e.relation, e.tail))
    train = [e.triple() for e in ordered if e.t <= train_cutoff]
    seen_triples = set(train)
    train_entities = {x for h, _, t in train for x in (h, t)}
    valid: list[Triple] = []
    test: list[Triple] = []
    repeats = unseen = 0
    for e in ordered:
        if e.t <= train_cutoff:
            continue
        tr = e.triple()
        if drop_repeats and tr in seen_triples:
            repeats += 1
            continue
        if require_seen_entities and (e.head not in train_entities or e.tail not in train_entities):
            unseen += 1
            continue
        (valid if e.t <= valid_cutoff else test).append(tr)
        seen_triples.add(tr)
    digest = canonical_digest(
        {"train": sorted(train), "valid": sorted(valid), "test": sorted(test), "c": [train_cutoff, valid_cutoff]}
    )
    return TemporalSplit(tuple(train), tuple(valid), tuple(test), train_cutoff, valid_cutoff, repeats, unseen, digest)


def assert_no_leakage(split: TemporalSplit, events: Sequence[TimedTriple]) -> None:
    """Fail closed if any train triple's first occurrence is after train_cutoff."""
    first: dict[Triple, int] = {}
    for e in events:
        first[e.triple()] = min(first.get(e.triple(), e.t), e.t)
    late = [tr for tr in split.train if first[tr] > split.train_cutoff]
    if late:
        msg = f"leakage: {len(late)} train triples first occur after train_cutoff"
        raise AssertionError(msg)
    overlap = set(split.train) & (set(split.valid) | set(split.test))
    if overlap:
        msg = f"leakage: {len(overlap)} triples in both train and evaluation"
        raise AssertionError(msg)


# ---------------------------------------------------------------- 3. candidates
@dataclass(frozen=True)
class RelationDomain:
    """Declared head/tail entity types per relation (type-compatible candidates)."""

    head_type: str
    tail_type: str


def candidate_tails(
    head: str,
    relation: str,
    true_tail: str,
    entities: Sequence[str],
    *,
    policy: str,
    known: set[Triple] | None = None,
    entity_type: Mapping[str, str] | None = None,
    domains: Mapping[str, RelationDomain] | None = None,
) -> list[str]:
    """Candidate set for ranking the true tail.

    uniform          : every entity (raw protocol, inflated by false negatives)
    filtered         : every entity minus other known-true tails (Bordes 2013)
    type_compatible  : filtered and restricted to the relation's tail type
    The true tail is always included exactly once.
    """
    if policy not in {"uniform", "filtered", "type_compatible"}:
        msg = f"unknown policy {policy!r}"
        raise ValueError(msg)
    pool = list(entities)
    if policy in {"filtered", "type_compatible"}:
        if known is None:
            msg = "filtered policies need the known-positive set"
            raise ValueError(msg)
        pool = [e for e in pool if e == true_tail or (head, relation, e) not in known]
    if policy == "type_compatible":
        if entity_type is None or domains is None or relation not in domains:
            msg = f"type_compatible needs a declared domain for relation {relation!r}"
            raise ValueError(msg)
        want = domains[relation].tail_type
        pool = [e for e in pool if e == true_tail or entity_type.get(e) == want]
    if true_tail not in pool:
        pool.append(true_tail)
    return sorted(set(pool))


# ---------------------------------------------------------------- 4. ranking
def realistic_rank(scores: Mapping[str, float], target: str) -> float:
    """1-based rank of target, ties averaged. Higher score = better.

    Non-finite scores rank last (a NaN is never a win)."""
    s_t = scores[target]
    if not math.isfinite(s_t):
        return float(len(scores))
    vals = np.array([v if math.isfinite(v) else -np.inf for v in scores.values()], dtype=np.float64)
    greater = int(np.sum(vals > s_t))
    equal = int(np.sum(vals == s_t))  # includes target
    return greater + (equal + 1) / 2.0


@dataclass
class RankingReport:
    n: int
    mrr: float
    hits: dict[int, float]
    mean_rank: float
    ranks: list[float] = field(repr=False)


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


def recall_precision_at_k(
    ranked: Sequence[str], relevant: set[str], k: int
) -> tuple[float, float]:
    """Recall@k and Precision@k for one query. Precision counts only observed
    later positives; unobserved items are unknown, so Precision is a lower bound."""
    top = list(ranked[:k])
    hit = sum(1 for x in top if x in relevant)
    recall = hit / len(relevant) if relevant else float("nan")
    precision = hit / k if k else float("nan")
    return recall, precision


# ---------------------------------------------------------------- 5. calibration
def _validate_probs(p: Sequence[float], y: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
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
    bins = reliability_bins(p, y, n_bins)
    n = sum(b["n"] for b in bins)
    return float(sum(b["n"] / n * abs(b["mean_p"] - b["frac_pos"]) for b in bins if b["n"]))


def fit_platt_numpy(d: Sequence[float], y: Sequence[int], iters: int = 100) -> tuple[float, float, bool]:
    """Reference Platt fit by damped Newton on P = sigmoid(-(a*d - b)).

    Used only to cross-check CompoundE3D.calibrate_platt (SciPy L-BFGS-B) in a
    witness; it is not proposed as a replacement. Returns (alpha, beta, converged).
    """
    da = np.asarray(d, dtype=np.float64)
    _, ya = _validate_probs(np.full(da.shape, 0.5), y)
    if not np.all(np.isfinite(da)):
        msg = "distances must be finite"
        raise ValueError(msg)
    w = np.array([1.0, 0.0])  # z = -a*d + b
    x = np.stack([-da, np.ones_like(da)], axis=1)

    def nll(wv: np.ndarray) -> float:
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
        while t > 1e-8:  # backtracking: accept only a decrease
            cand = w - t * step
            fc = nll(cand)
            if fc <= f:
                break
            t *= 0.5
        else:
            return float(w[0]), float(w[1]), False
        w, f_prev, f = cand, f, fc
        if abs(f_prev - f) < 1e-12 * max(1.0, abs(f)) or float(np.max(np.abs(t * step))) < 1e-10:
            return float(w[0]), float(w[1]), True
    return float(w[0]), float(w[1]), False


# ---------------------------------------------------------------- 6. uncertainty
def bootstrap_ci(
    values: Sequence[float], stat: Callable[[np.ndarray], float] = np.mean, *, n_boot: int = 2000,
    alpha: float = 0.05, seed: int = 0,
) -> tuple[float, float, float]:
    v = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, v.size, size=(n_boot, v.size))
    boots = np.array([stat(v[i]) for i in idx])
    return float(stat(v)), float(np.quantile(boots, alpha / 2)), float(np.quantile(boots, 1 - alpha / 2))


def paired_bootstrap_delta(
    a: Sequence[float], b: Sequence[float], *, n_boot: int = 2000, seed: int = 0
) -> dict[str, float]:
    """Mean(a - b) over the same queries, 95% CI and one-sided P(delta <= 0)."""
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


# ---------------------------------------------------------------- 7. baselines
class GraphBaselines:
    """Deterministic heuristics over the train graph only (no future edges)."""

    def __init__(self, train: Sequence[Triple]) -> None:
        self.tail_pop: Counter[str] = Counter(t for _, _, t in train)
        self.rel_tail_pop: dict[str, Counter[str]] = defaultdict(Counter)
        self.nbrs: dict[str, set[str]] = defaultdict(set)
        for h, r, t in train:
            self.rel_tail_pop[r][t] += 1
            self.nbrs[h].add(t)
            self.nbrs[t].add(h)

    def popularity(self, head: str, relation: str, tail: str) -> float:
        return float(self.tail_pop.get(tail, 0))

    def relation_popularity(self, head: str, relation: str, tail: str) -> float:
        return float(self.rel_tail_pop[relation].get(tail, 0))

    def common_neighbours(self, head: str, relation: str, tail: str) -> float:
        # two-hop: neighbours of head's neighbours that touch tail
        two_hop = set().union(*(self.nbrs[n] for n in self.nbrs.get(head, ()))) if self.nbrs.get(head) else set()
        return float(len(self.nbrs.get(tail, set()) & (self.nbrs.get(head, set()) | two_hop)))

    def adamic_adar(self, head: str, relation: str, tail: str) -> float:
        hs = self.nbrs.get(head, set())
        total = 0.0
        for n in hs:
            for m in self.nbrs.get(n, ()):  # head - n - m, m adjacent to tail?
                if tail in self.nbrs.get(m, ()):
                    deg = len(self.nbrs[m])
                    total += 1.0 / math.log(deg + 1.0)
        return total


# ---------------------------------------------------------------- evaluation
def evaluate_scorer(
    score: Callable[[str, str, str], float],
    queries: Sequence[Triple],
    entities: Sequence[str],
    *,
    policy: str,
    known: set[Triple],
    entity_type: Mapping[str, str] | None = None,
    domains: Mapping[str, RelationDomain] | None = None,
    ks: Sequence[int] = (1, 3, 10),
) -> RankingReport:
    ranks = []
    for h, r, t in queries:
        cands = candidate_tails(
            h, r, t, entities, policy=policy, known=known, entity_type=entity_type, domains=domains
        )
        scores = {c: float(score(h, r, c)) for c in cands}
        ranks.append(realistic_rank(scores, t))
    return ranking_report(ranks, ks)


# ---------------------------------------------------------------- 8. receipt
def environment_identity() -> dict[str, str]:
    import numpy

    ident = {"python": sys.version.split()[0], "platform": platform.platform(), "numpy": numpy.__version__}
    try:
        import scipy

        ident["scipy"] = scipy.__version__
    except ModuleNotFoundError:
        ident["scipy"] = "absent"
    return ident


def receipt(**fields: Any) -> dict[str, Any]:
    body = {"schema": "l9.kge-qualification-receipt.v0-candidate", "environment": environment_identity(), **fields}
    body["receipt_digest"] = canonical_digest({k: v for k, v in body.items() if k != "receipt_digest"})
    return body


def as_dict(rep: RankingReport) -> dict[str, Any]:
    d = asdict(rep)
    d.pop("ranks", None)
    return d


# ---------------------------------------------------------------- 9. CEG checkout
_GIT_OBJECT_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def resolve_ceg_root(raw: str) -> Path:
    """Validate the CEG_ROOT environment value before it reaches sys.path or git.

    CEG_ROOT is caller-controlled. It must name an existing absolute directory
    holding CEG's ``engine`` package, so module resolution can only pick up a
    real checkout, and the value is never interpreted by a shell.
    """
    if not raw or "\x00" in raw:
        msg = "CEG_ROOT must be a non-empty path without NUL bytes"
        raise ValueError(msg)
    path = Path(raw)
    if not path.is_absolute():
        msg = f"CEG_ROOT must be an absolute path: {raw!r}"
        raise ValueError(msg)
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        msg = f"CEG_ROOT does not exist: {raw!r}"
        raise ValueError(msg) from exc
    if not resolved.is_dir():
        msg = f"CEG_ROOT is not a directory: {raw!r}"
        raise ValueError(msg)
    if not (resolved / "engine").is_dir():
        msg = f"CEG_ROOT is not a CEG checkout (no engine/ package): {raw!r}"
        raise ValueError(msg)
    return resolved


def ceg_revision(root: Path) -> str:
    """HEAD of the checkout at ``root``, read through an argument vector (no shell).

    Returns ``"UNKNOWN"`` when git cannot answer; never a guessed value.
    """
    proc = subprocess.run(  # noqa: S603 - fixed argv, validated path, no shell
        ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    sha = proc.stdout.strip()
    if proc.returncode != 0 or not _GIT_OBJECT_ID.fullmatch(sha):
        return "UNKNOWN"
    return sha
