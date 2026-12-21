"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [scoring]
tags: [joint-selection, milp, optional-provider]
owner: engine-team
status: active
--- /L9_META ---

engine/scoring/joint_selection.py
Optional joint-selection provider (binary MILP on ``scipy.optimize.milp``).

Default off (``joint_selection_enabled``). SciPy is the optional ``solver``
extra and is imported only inside :func:`solve`; nothing at module level
needs it. Semantics are ported from the qualified offline harness
(Cursor-Governance docs/campaigns/cg-drain-12-16/evidence/MATH-QS/):

* maximise ``sum u_i x_i + sum J_ij y_ij`` with binary ``x``/``y`` and all three
  conjunction inequalities (``y <= x_i``, ``y <= x_j``, ``y >= x_i + x_j - 1``)
  whatever the sign of ``J``; budgets, cardinality, exclusions,
  prerequisites (``x_i <= x_j``), forced (``x_i = 1``), ineligible (``x_i = 0``);
* input is validated before any solve; missing evidence is never zero: an
  unknown utility or eligibility is held out (known-only solve) and a pair
  with unknown ``J`` may not be co-selected; the frontier gives the flip
  threshold ``V - B`` per unknown utility;
* every optimum within the tie tolerance is enumerated; an independent
  checker re-prices the selection from the original problem;
* a failure is never an empty success: :func:`select_or_fallback` returns the
  caller's default selection plus a machine-readable reason.
"""

from __future__ import annotations

import importlib
import logging
import math
import time
from enum import StrEnum
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

OBJ_ABS_TOL = 1e-6  # HiGHS default absolute MIP gap; milp exposes only mip_rel_gap (set 0)
TIE_REL_TOL = 1e-9
_HIGHS_INFEASIBLE = "HiGHS Status 8"  # true infeasibility (SciPy 1.18.1 also maps "Model error" to status 2)
_HIGHS_SOLUTION_LIMIT = "HiGHS Status 16"  # node limit (SciPy 1.18.1 reports status 4, not 1)
_INTEGRAL_TOL = 1e-6


class FallbackReason(StrEnum):
    SCIPY_ABSENT = "scipy_absent"
    TIME_LIMIT = "time_limit"
    INFEASIBLE = "infeasible"
    SOLVER_ERROR = "solver_error"
    CHECKER_REJECTED = "checker_rejected"
    INVALID_INPUT = "invalid_input"
    EMPTY_INPUT = "empty_input"


class JointSelectionInputError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


class Interval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lo: float | None = None
    hi: float | None = None


class Candidate(BaseModel):
    """``utility``/``eligible`` None means the evidence is missing, never zero/false."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    utility: float | None
    utility_interval: Interval | None = None
    eligible: bool | None = True
    cost: dict[str, float] = Field(default_factory=dict)


class Interaction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    a: str
    b: str
    value: float | None


class Problem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    candidates: list[Candidate]
    interactions: list[Interaction] = Field(default_factory=list)
    budgets: dict[str, float] = Field(default_factory=dict)
    min_selected: int = Field(default=0, ge=0)
    max_selected: int | None = Field(default=None, ge=0)
    exclusions: list[list[str]] = Field(default_factory=list)
    prerequisites: list[tuple[str, str]] = Field(default_factory=list)  # (item, requires)
    forced: list[str] = Field(default_factory=list)


def _finite(value: float | None, where: str) -> None:
    if value is not None and not math.isfinite(value):
        raise JointSelectionInputError("NON_FINITE", where)


def _validate_budgets(p: Problem) -> None:
    for name, limit in p.budgets.items():
        _finite(limit, f"budget {name}")
        if limit < 0:
            raise JointSelectionInputError("NEGATIVE_BUDGET", name)


def _validate_candidate(c: Candidate, budgets: dict[str, float], forced: set[str]) -> None:
    _finite(c.utility, f"{c.id}.utility")
    if c.utility_interval is not None:
        _finite(c.utility_interval.lo, f"{c.id}.interval")
        _finite(c.utility_interval.hi, f"{c.id}.interval")
    if c.id in forced and (c.utility is None or c.eligible is None):
        raise JointSelectionInputError("MISSING_FORCED_EVIDENCE", c.id)
    if set(c.cost) - set(budgets):
        raise JointSelectionInputError("DANGLING_REFERENCE", f"{c.id}.cost names no budget")
    for name in budgets:
        if name not in c.cost:
            raise JointSelectionInputError("MISSING_COST", f"{c.id} has no {name} cost")
        _finite(c.cost[name], f"{c.id}.cost.{name}")
        if c.cost[name] < 0:
            raise JointSelectionInputError("NEGATIVE_COST", f"{c.id}.{name}")


def _validate_interactions(p: Problem, known: set[str]) -> None:
    pairs: dict[frozenset[str], float | None] = {}
    for q in p.interactions:
        _finite(q.value, f"J({q.a},{q.b})")
        if q.a not in known or q.b not in known:
            raise JointSelectionInputError("DANGLING_REFERENCE", f"J({q.a},{q.b})")
        if q.a == q.b:
            raise JointSelectionInputError("SELF_PAIR", q.a)
        key = frozenset((q.a, q.b))
        if key in pairs:
            code = "DUPLICATE_PAIR" if pairs[key] == q.value else "DUPLICATE_PAIR_CONTRADICTORY"
            raise JointSelectionInputError(code, f"J({q.a},{q.b})")
        pairs[key] = q.value


def _validate_refs(p: Problem, known: set[str]) -> None:
    refs = [x for g in p.exclusions for x in g] + [x for t in p.prerequisites for x in t] + p.forced
    if dangling := [x for x in refs if x not in known]:
        raise JointSelectionInputError("DANGLING_REFERENCE", f"{sorted(set(dangling))}")
    if any(len(set(g)) != len(g) or len(g) < 2 for g in p.exclusions) or len(set(p.forced)) != len(p.forced):
        raise JointSelectionInputError("DUPLICATE_REFERENCE", "exclusion group or forced list")


def validate(p: Problem) -> list[str]:
    """Reject bad input before any solve. Returns the canonical (sorted) id order."""
    ids = [c.id for c in p.candidates]
    if len(set(ids)) != len(ids):
        raise JointSelectionInputError("DUPLICATE_ID", "candidate ids repeat")
    known = set(ids)
    forced = set(p.forced)
    _validate_budgets(p)
    for c in p.candidates:
        _validate_candidate(c, p.budgets, forced)
    _validate_interactions(p, known)
    _validate_refs(p, known)
    if p.max_selected is not None and p.min_selected > p.max_selected:
        raise JointSelectionInputError("BAD_CARDINALITY", "min_selected > max_selected")
    return sorted(ids)


def check(p: Problem, selection: list[str]) -> dict[str, Any]:
    """Independent checker: walks the original problem records, builds no matrices."""
    sel = set(selection)
    by_id = {c.id: c for c in p.candidates}
    bad: list[str] = [f"unknown id {s}" for s in sel if s not in by_id]
    bad += [f"{s} ineligible" for s in sel if s in by_id and by_id[s].eligible is False]
    unknown = [s for s in sel if s in by_id and (by_id[s].eligible is None or by_id[s].utility is None)]
    bad += [f"{s} unknown evidence" for s in unknown]
    # known terms only: a missing utility or interaction is never priced as zero evidence
    terms: list[float] = [u for s in sel if s in by_id and (u := by_id[s].utility) is not None]
    terms += [v for q in p.interactions if q.a in sel and q.b in sel and (v := q.value) is not None]
    use: dict[str, float | None] = dict.fromkeys(p.budgets)
    if not unknown:
        spent = {n: math.fsum(by_id[s].cost[n] for s in sel if s in by_id) for n in p.budgets}
        bad += [f"budget {n}" for n, v in spent.items() if v > p.budgets[n] + 1e-9 * max(1.0, p.budgets[n])]
        for name, amount in spent.items():
            use[name] = amount
    hi = len(p.candidates) if p.max_selected is None else p.max_selected
    if not p.min_selected <= len(sel) <= hi:
        bad.append("cardinality")
    bad += [f"exclusion {g}" for g in p.exclusions if len(sel & set(g)) > 1]
    bad += [f"{i} requires {j}" for i, j in p.prerequisites if i in sel and j not in sel]
    bad += [f"forced {f}" for f in p.forced if f not in sel]
    return {"feasible": not bad, "violations": bad, "objective": math.fsum(terms), "resource_use": use}


def _load_milp() -> tuple[Any, Any, Any]:
    opt = importlib.import_module("scipy.optimize")
    return opt.milp, opt.Bounds, opt.LinearConstraint


def _constraint_matrix(rows: list[tuple[dict[int, float], float, float]], nv: int) -> np.ndarray:
    matrix = np.zeros((len(rows), nv))
    for r, (coef, _, _) in enumerate(rows):
        for col, value in coef.items():
            matrix[r, col] = value
    return matrix


def _map_milp_status(status_code: int, message: str) -> str:
    if status_code == 0:
        return "optimal"
    if status_code == 1 or (status_code == 4 and _HIGHS_SOLUTION_LIMIT in message):
        return "limit"
    if status_code == 2 and _HIGHS_INFEASIBLE in message:
        return "infeasible"
    return "error"


def _integral_solution(x: np.ndarray | None) -> bool:
    if x is None or not np.all(np.isfinite(x)):
        return False
    return not bool(np.any(np.abs(x - np.rint(x)) > _INTEGRAL_TOL))


class _Model:
    """Known-only model: unknown utility/eligibility fixed out unless forced; unknown-J pair not co-selected."""

    def __init__(self, p: Problem, order: list[str], *, force: str | None = None, ablate_lower: bool = False):
        self.p, self.order = p, order
        idx = {cid: k for k, cid in enumerate(order)}
        by_id = {c.id: c for c in p.candidates}
        forced = set(p.forced) | ({force} if force else set())
        out = {c.id for c in p.candidates if c.eligible is False or c.eligible is None or c.utility is None}
        n = len(order)
        utilities: list[float] = []
        for cid in order:
            utility = by_id[cid].utility
            if utility is None:
                if cid not in out:
                    msg = f"unknown utility for selectable candidate {cid}"
                    raise JointSelectionInputError("MISSING_FORCED_EVIDENCE", msg)
                utilities.append(0.0)
            else:
                utilities.append(utility)
        self.u = np.array(utilities)
        self.ys = sorted(
            (idx[q.a], idx[q.b], q.value) if idx[q.a] < idx[q.b] else (idx[q.b], idx[q.a], q.value)
            for q in p.interactions
            if q.value is not None and q.a not in out and q.b not in out
        )
        rows: list[tuple[dict[int, float], float, float]] = []
        for k, (i, j, _) in enumerate(self.ys):
            rows += [({n + k: 1, i: -1}, -np.inf, 0), ({n + k: 1, j: -1}, -np.inf, 0)]
            if not ablate_lower:
                rows.append(({i: 1, j: 1, n + k: -1}, -np.inf, 1))
        for name, limit in sorted(p.budgets.items()):
            rows.append(({idx[cid]: by_id[cid].cost[name] for cid in order}, -np.inf, limit))
        hi = n if p.max_selected is None else p.max_selected
        rows.append((dict.fromkeys(range(n), 1.0), p.min_selected, hi))
        rows += [({idx[x]: 1 for x in g}, -np.inf, 1) for g in p.exclusions]
        rows += [({idx[i]: 1, idx[j]: -1}, -np.inf, 0) for i, j in p.prerequisites]
        rows += [
            ({idx[q.a]: 1, idx[q.b]: 1}, -np.inf, 1)
            for q in p.interactions
            if q.value is None and not {q.a, q.b} <= forced
        ]
        known_forced = {f for f in forced if by_id[f].utility is not None and by_id[f].eligible is not None}
        rows += [({idx[f]: 1}, 1, 1) for f in sorted(known_forced)]
        rows += [({idx[x]: 1}, 0, 0) for x in sorted(out)]
        self.rows, self.nv = rows, n + len(self.ys)
        self.c = -np.concatenate([self.u, np.array([J for _, _, J in self.ys])])

    def run(self, extra: list[tuple[dict[int, float], float, float]], time_limit: float) -> dict[str, Any]:
        milp, bounds, linear = _load_milp()
        rows = self.rows + extra
        started = time.perf_counter()
        res = milp(
            c=self.c,
            integrality=np.ones(self.nv),
            bounds=bounds(np.zeros(self.nv), np.ones(self.nv)),
            constraints=linear(
                _constraint_matrix(rows, self.nv),
                [lo for _, lo, _ in rows],
                [hi for _, _, hi in rows],
            ),
            options={"presolve": True, "mip_rel_gap": 0.0, "time_limit": time_limit},
        )
        message = str(res.message)
        x = None if res.x is None else np.asarray(res.x, dtype=float)
        status = _map_milp_status(int(res.status), message)
        if status == "optimal" and not _integral_solution(x):
            status = "error"
        selected = [self.order[k] for k in range(len(self.order)) if x is not None and x[k] > 0.5]
        dual = getattr(res, "mip_dual_bound", None)
        return {
            "status": status,
            "selection": selected if status == "optimal" else None,
            "message": message,
            "elapsed_s": time.perf_counter() - started,
            "nodes": getattr(res, "mip_node_count", None),
            "gap": getattr(res, "mip_gap", None),
            "objective_incumbent": None if res.fun is None else -float(res.fun),
            "objective_upper_bound": None if dual is None else -float(dual),
        }


def solve(p: Problem, *, time_limit: float = 1.0, max_optima: int = 16, ablate_lower: bool = False) -> dict[str, Any]:
    """Solve, verify and enumerate ties. Returns a result dict with ``status`` and, on
    success, ``selection`` (first optimum in canonical id order) and ``optima``."""
    try:
        order = validate(p)
    except JointSelectionInputError as exc:
        return {"status": "invalid_input", "error_code": exc.code, "selection": None}
    if not order:
        return {"status": "empty_input", "selection": None}
    try:
        _load_milp()
    except ImportError:
        return {"status": "scipy_absent", "selection": None}
    model = _Model(p, order, ablate_lower=ablate_lower)
    first = model.run([], time_limit)
    out: dict[str, Any] = {"solver": {k: v for k, v in first.items() if k != "selection"}}
    if first["status"] != "optimal":
        return {**out, "status": first["status"], "selection": None}
    checked = check(p, first["selection"])
    incumbent = first["objective_incumbent"]
    mismatch = incumbent is None or abs(checked["objective"] - incumbent) > OBJ_ABS_TOL * max(
        1.0, abs(incumbent or 0.0)
    )
    if not checked["feasible"] or mismatch:
        return {**out, "status": "checker_rejected", "selection": None, "check": checked}
    optima, best = {tuple(first["selection"]): checked["objective"]}, checked["objective"]
    idx = {cid: k for k, cid in enumerate(order)}
    cuts: list[tuple[dict[int, float], float, float]] = []
    last = set(first["selection"])
    while len(optima) < max_optima:
        # no-good cut on the last optimum found, plus an objective floor at the tie tolerance
        cuts.append(({k: (1 if order[k] in last else -1) for k in range(len(order))}, -np.inf, len(last) - 1))
        floor = (
            {k: -model.c[k] for k in range(model.nv) if model.c[k]},
            best - TIE_REL_TOL * max(1.0, abs(best)),
            np.inf,
        )
        nxt = model.run([floor, *cuts], time_limit)
        if nxt["status"] != "optimal":
            break
        verified = check(p, nxt["selection"])
        if not verified["feasible"]:
            return {**out, "status": "checker_rejected", "selection": None, "check": verified}
        optima[tuple(nxt["selection"])] = verified["objective"]
        best = max(best, verified["objective"])
        last = set(nxt["selection"])
    tol = TIE_REL_TOL * max(1.0, abs(best))
    ranked = sorted((list(s) for s, v in optima.items() if v >= best - tol), key=lambda s: [idx[x] for x in s])
    return {
        **out,
        "status": "optimal",
        "selection": ranked[0],
        "optima": ranked,
        "objective": best,
        "check": check(p, ranked[0]),
        "frontier": _frontier(p, order, best, time_limit),
    }


def _classify_unknown(threshold: float | None, interval: Interval, status: str) -> str:
    if threshold is None:
        return "never_selectable" if status == "infeasible" else "not_evaluated"
    if interval.lo is None and interval.hi is None:
        return "threshold_only"
    if interval.hi is not None and interval.hi < threshold:
        return "known_only_robust"
    if interval.hi is not None and interval.hi == threshold:
        return "known_only_robust_tie_at_upper"
    if interval.lo is not None and interval.lo > threshold:
        return "flip_robust"
    return "conditional"


def _frontier(p: Problem, order: list[str], v0: float, time_limit: float) -> list[dict[str, Any]]:
    """Per unknown utility: flip threshold V - B (B = best with it forced in at utility 0)."""
    rows = []
    for candidate in p.candidates:
        if candidate.utility is not None or candidate.eligible is False or candidate.id in p.forced:
            continue
        zero = p.model_copy(
            update={
                "candidates": [
                    item.model_copy(update={"utility": 0.0}) if item.id == candidate.id else item
                    for item in p.candidates
                ]
            }
        )
        result = _Model(zero, order, force=candidate.id).run([], time_limit)
        best = check(zero, result["selection"])["objective"] if result["status"] == "optimal" else None
        threshold = None if best is None else v0 - best
        interval = candidate.utility_interval or Interval()
        rows.append(
            {
                "id": candidate.id,
                "flip_threshold": threshold,
                "classification": _classify_unknown(threshold, interval, result["status"]),
            }
        )
    return rows


_REASON = {
    "scipy_absent": FallbackReason.SCIPY_ABSENT,
    "limit": FallbackReason.TIME_LIMIT,
    "infeasible": FallbackReason.INFEASIBLE,
    "error": FallbackReason.SOLVER_ERROR,
    "checker_rejected": FallbackReason.CHECKER_REJECTED,
    "invalid_input": FallbackReason.INVALID_INPUT,
    "empty_input": FallbackReason.EMPTY_INPUT,
}


def select_or_fallback(
    p: Problem, default_selection: list[str], *, time_limit: float = 1.0
) -> tuple[list[str], dict[str, Any]]:
    """MILP selection when it succeeds and verifies; else the caller's default plus a reason."""
    try:
        res = solve(p, time_limit=time_limit)
    except Exception as exc:  # solver raised: never an empty success
        res = {"status": "error", "selection": None, "exception": type(exc).__name__}
    if res["status"] == "optimal" and res["selection"] is not None:
        return list(res["selection"]), {"method": "milp", "fallback_reason": None, **res}
    return list(default_selection), {"method": "default", "fallback_reason": str(_REASON[res["status"]]), **res}


def _utility_from_score(score: Any) -> float | None:
    if score is None:
        return None
    if isinstance(score, bool) or not isinstance(score, int | float):
        raise JointSelectionInputError("NON_NUMERIC_SCORE", type(score).__name__)
    value = float(score)
    _finite(value, "score")
    return value


def _rows_fallback(
    rows: list[dict[str, Any]], ids: list[str], top_n: int, reason: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    kept = list(rows[:top_n])
    record = {
        "method": "default",
        "fallback_reason": reason,
        "status": reason,
        "pool_size": len(rows),
        "top_n": top_n,
        "selected_ids": ids[:top_n],
        "default_ids": ids[:top_n],
        "objective": None,
        "solver": {"elapsed_s": None, "nodes": None, "gap": None, "message": None},
    }
    logger.info("joint_selection %s", record)
    return kept, record


def select_rows(
    rows: list[dict[str, Any]], *, id_key: str, top_n: int, time_limit: float
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """handle_match seam: ``rows`` is the bounded pool in the query's own order.

    Utility is the row's composite ``score`` (a None score is missing evidence,
    held out), cardinality is ``top_n``. The default is the query's own cut,
    ``rows[:top_n]``; the kept rows stay in pool order. The match response
    schema is unchanged: the record goes to the log only.
    """
    ids = [str((r.get("candidate") or {}).get(id_key, k)) for k, r in enumerate(rows)]
    try:
        problem = Problem(
            candidates=[
                Candidate(id=i, utility=_utility_from_score(r.get("score"))) for i, r in zip(ids, rows, strict=True)
            ],
            max_selected=top_n,
        )
    except (JointSelectionInputError, TypeError, ValueError):
        return _rows_fallback(rows, ids, top_n, str(FallbackReason.INVALID_INPUT))
    chosen, rec = select_or_fallback(problem, ids[:top_n], time_limit=time_limit)
    keep = set(chosen)
    kept = [r for i, r in zip(ids, rows, strict=True) if i in keep][:top_n]
    record = {
        "method": rec["method"],
        "fallback_reason": rec["fallback_reason"],
        "status": rec["status"],
        "pool_size": len(rows),
        "top_n": top_n,
        "selected_ids": [i for i in ids if i in keep][:top_n],
        "default_ids": ids[:top_n],
        "objective": check(problem, list(keep))["objective"],
        "solver": {k: rec.get("solver", {}).get(k) for k in ("elapsed_s", "nodes", "gap", "message")},
    }
    logger.info("joint_selection %s", record)
    return kept, record
