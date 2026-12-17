"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [benchmark, joint-selection, milp, manual]
owner: engine-team
status: active
--- /L9_META ---

MATH-BUILD PR-2: the joint-selection provider (SciPy MILP) against the default
method (the query's own cut, the first ``top_n`` by score) on hard and
adversarial instances.

Manual: lives outside ``tests/`` (never collected), needs the optional ``solver``
extra, and never runs in CI; ``tests/unit/test_joint_selection_bench.py`` runs one
small slice. Every number it writes is measured in that run; nothing is modeled.

The instances are at the provider level (``engine.scoring.joint_selection.Problem``):
some carry pairwise interactions, which the ``handle_match`` seam never supplies
(the CTO's Q1 answer: no J unless the data evidences one). Each row says which.

Usage::

    python -m tools.bench.joint_selection_bench --time-limit 2 --json <out.json> --markdown <out.md>
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.scoring import joint_selection as js

SEED = 20261217


def _cands(
    rnd: random.Random,
    n: int,
    util: Callable[[int, dict[str, float]], float],
    budgets: list[str],
    *,
    lo: float = 1.0,
    hi: float = 9.0,
) -> list[js.Candidate]:
    out = []
    for i in range(n):
        cost = {b: round(rnd.uniform(lo, hi), 3) for b in budgets}
        out.append(js.Candidate(id=f"c{i:03d}", utility=round(util(i, cost), 6), cost=cost))
    return out


def _limits(cands: list[js.Candidate], budgets: list[str], frac: float) -> dict[str, float]:
    return {b: round(frac * sum(c.cost[b] for c in cands), 3) for b in budgets}


def instances(seed: int = SEED) -> list[tuple[str, bool, js.Problem]]:
    """(family, uses_interactions, problem). Seeded: a rerun builds the same set."""
    rnd = random.Random(seed)
    out: list[tuple[str, bool, js.Problem]] = []
    # 1. correlated knapsack, two budgets: utility tracks cost (classically hard for branch and bound)
    c = _cands(rnd, 120, lambda i, cost: cost["b1"] + 5.0 + rnd.uniform(-0.05, 0.05), ["b1", "b2"])
    out.append(
        (
            "correlated_knapsack_2budget",
            False,
            js.Problem(candidates=c, budgets=_limits(c, ["b1", "b2"], 0.22), max_selected=40),
        )
    )
    # 2. tight three-budget knapsack
    c = _cands(rnd, 80, lambda i, cost: rnd.uniform(1, 10), ["b1", "b2", "b3"])
    out.append(
        (
            "tight_3budget",
            False,
            js.Problem(candidates=c, budgets=_limits(c, ["b1", "b2", "b3"], 0.10), max_selected=20),
        )
    )
    # 3. many near-ties under a budget
    c = _cands(rnd, 60, lambda i, cost: 1.0 + rnd.uniform(-1e-7, 1e-7), ["b1"])
    out.append(("near_ties_budget", False, js.Problem(candidates=c, budgets=_limits(c, ["b1"], 0.2), max_selected=15)))
    # 4. negative-interaction trap: the top scorers are mutual substitutes
    c = _cands(rnd, 40, lambda i, cost: 10.0 - 0.1 * i, [])
    trap = [js.Interaction(a=c[i].id, b=c[j].id, value=-6.0) for i in range(8) for j in range(i + 1, 8)]
    out.append(("negative_trap", True, js.Problem(candidates=c, interactions=trap, max_selected=8)))
    # 5. prerequisite chains (length 5) with one budget
    c = _cands(rnd, 50, lambda i, cost: rnd.uniform(1, 10), ["b1"])
    chains = [(c[i].id, c[i - 1].id) for i in range(50) if i % 5]
    out.append(
        (
            "prerequisite_chains",
            False,
            js.Problem(candidates=c, budgets=_limits(c, ["b1"], 0.3), prerequisites=chains, max_selected=20),
        )
    )
    # 6. dense signed interactions (provider-level only)
    c = _cands(rnd, 45, lambda i, cost: rnd.gauss(3, 3), ["b1"])
    dense = [
        js.Interaction(a=c[i].id, b=c[j].id, value=round(rnd.gauss(0, 2), 6))
        for i in range(45)
        for j in range(i + 1, 45)
        if rnd.random() < 0.5
    ]
    out.append(
        (
            "dense_interactions",
            True,
            js.Problem(candidates=c, interactions=dense, budgets=_limits(c, ["b1"], 0.3), max_selected=15),
        )
    )
    return out


def run_one(family: str, uses_j: bool, p: js.Problem, time_limit: float) -> dict[str, Any]:
    ids = [c.id for c in sorted(p.candidates, key=lambda c: (-(c.utility or 0.0), c.id))]
    k = p.max_selected if p.max_selected is not None else len(ids)
    t0 = time.perf_counter()
    default = ids[:k]  # the default method: the first top_n by score, constraints unseen
    default_s = time.perf_counter() - t0
    dchk = js.check(p, default)
    t0 = time.perf_counter()
    chosen, rec = js.select_or_fallback(p, default, time_limit=time_limit)
    milp_s = time.perf_counter() - t0
    mchk = js.check(p, chosen)
    solver = rec.get("solver", {})
    return {
        "class": "measured",
        "family": family,
        "interactions": uses_j,
        "n": len(p.candidates),
        "pairs": len(p.interactions),
        "budgets": len(p.budgets),
        "top_n": k,
        "default_feasible": dchk["feasible"],
        "default_objective": dchk["objective"],
        "milp_method": rec["method"],
        "fallback_reason": rec["fallback_reason"],
        "milp_feasible": mchk["feasible"],
        "milp_objective": mchk["objective"],
        "nodes": solver.get("nodes"),
        "gap": solver.get("gap"),
        "default_latency_s": default_s,
        "milp_latency_s": milp_s,
    }


def _md_row(r: dict[str, Any]) -> str:
    gap = "-" if r["gap"] is None else f"{r['gap']:.2e}"
    reason = r["fallback_reason"] or "-"
    return (
        f"| {r['family']} | {'yes' if r['interactions'] else 'no'} | {r['n']} | {r['top_n']} | "
        f"{r['default_feasible']} | {r['default_objective']:.4f} | {r['milp_method']} ({reason}) | "
        f"{r['milp_objective']:.4f} | {r['nodes']} | {gap} | {1e3 * r['default_latency_s']:.3f} | "
        f"{1e3 * r['milp_latency_s']:.1f} |\n"
    )


REPO_ROOT = Path(__file__).resolve().parents[2]


def _output_path(raw: str, suffix: str) -> Path:
    """An output file inside this repository or the system temp directory, with the expected suffix.

    Refuses path traversal: the resolved path must stay under an allowed root.
    """
    import tempfile

    path = Path(raw).expanduser().resolve()
    roots = (REPO_ROOT, Path(tempfile.gettempdir()).resolve())
    if not any(path.is_relative_to(r) for r in roots):
        msg = f"output {raw!r} resolves outside {[str(r) for r in roots]}"
        raise SystemExit(msg)
    if path.suffix != suffix:
        msg = f"output {raw!r} must end in {suffix}"
        raise SystemExit(msg)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--time-limit", type=float, default=2.0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--json", required=True)
    ap.add_argument("--markdown")
    a = ap.parse_args()
    a.json = _output_path(a.json, ".json")
    a.markdown = _output_path(a.markdown, ".md") if a.markdown else None
    import numpy as np
    import scipy

    rows = []
    for family, uses_j, p in instances():
        runs = [run_one(family, uses_j, p, a.time_limit) for _ in range(a.reps)]
        row = runs[0] | {
            "milp_latency_s": statistics.median(r["milp_latency_s"] for r in runs),
            "default_latency_s": statistics.median(r["default_latency_s"] for r in runs),
            "reps": a.reps,
        }
        rows.append(row)
    env = {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "platform": platform.platform(),
        "time_limit_s": a.time_limit,
        "seed": SEED,
    }
    meta = {
        "l9_schema": 1,
        "origin": "engine-specific",
        "engine": "graph",
        "layer": ["docs"],
        "tags": ["campaign", "cg-drain-12-16", "evidence", "math-build-ceg", "benchmark"],
        "owner": "engine-team",
        "status": "active",
    }
    # one row per line: valid JSON that stays reviewable as a diff
    body = ",\n".join(f"    {json.dumps(r)}" for r in rows)
    a.json.write_text(
        f'{{\n  "_l9_meta": {json.dumps(meta)},\n  "class": "measured",\n'
        f'  "environment": {json.dumps(env)},\n  "rows": [\n{body}\n  ]\n}}\n'
    )
    if a.markdown:
        head = (
            "| family | J | n | top_n | default feasible | default obj | MILP method (reason) | MILP obj | "
            "nodes | gap | default ms | MILP ms |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        )
        a.markdown.write_text(head + "".join(_md_row(r) for r in rows))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
