"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, link-prediction, calibration]
owner: engine-team
status: active
--- /L9_META ---

KGE link-prediction and calibration qualification run (E1, E2, E4, E9).

Usage (offline; the operator un-parks this process only)::

    KGE_ENABLED=true PARKED_SUBSYSTEMS_ENABLED=true PYTHONHASHSEED=0 \\
      python -m tools.kge_qualification.link_prediction --dataset <dataset.json> \\
      --out <receipt.json> [--seeds 1 2 3] [--epochs 40]

Pre-registered measurement (mathematical_qualification_plan.yaml):

* filtered / type-compatible / uniform tail ranks on the TEST split of the
  dataset's target relation, for the deterministic baselines and the TransE and
  CompoundE3D arms of the existing class;
* the best baseline is chosen on VALID, never on TEST;
* paired bootstrap of per-query reciprocal rank, each KGE arm vs that baseline;
* seed spread; stability diagnostics; wall time;
* calibration: Platt fitted on VALID, scored on TEST (Brier, log loss, ECE).
  Negatives are type-compatible corruptions not known true; in real data those
  are unknown rather than false, so the metric is a lower bound.

Exit codes: 0 receipt written; 2 refused (parked, invalid dataset, leakage).
The receipt is a measurement; it claims no predictive or commercial value.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from typing import Any

import numpy as np

from tools.kge_qualification import adapter
from tools.kge_qualification.baselines import BASELINE_NAMES, GraphBaselines, Scorer, evaluate_scorer
from tools.kge_qualification.dataset import Dataset, load
from tools.kge_qualification.metrics import brier, ece, fit_platt_reference, log_loss, paired_bootstrap_delta
from tools.kge_qualification.receipt import receipt
from tools.kge_qualification.splits import (
    CANDIDATE_POLICIES,
    LeakageError,
    Triple,
    assert_no_leakage,
    chronological_split,
)
from tools.path_policy import resolve_existing_file_under_root, resolve_root, resolve_under_root

PRIMARY_POLICY = "type_compatible"
CLAIM_SCOPE = "measurement on the named dataset only; no predictive or commercial value claim"


def _evaluate_all(
    scorer: Scorer, queries: Sequence[Triple], entities: Sequence[str], known: set[Triple], ds: Dataset
) -> tuple[dict[str, Any], list[float]]:
    per: dict[str, Any] = {}
    primary_rr: list[float] = []
    t0 = time.perf_counter()
    for policy in CANDIDATE_POLICIES:
        rep = evaluate_scorer(
            scorer, queries, entities, policy=policy, known=known, entity_type=ds.entity_type, domains=ds.domains
        )
        per[policy] = rep.summary()
        if policy == PRIMARY_POLICY:
            primary_rr = [1.0 / r for r in rep.ranks]
    per["eval_seconds"] = round(time.perf_counter() - t0, 3)
    return per, primary_rr


def calibration_block(
    model: Any,
    ds: Dataset,
    *,
    valid_q: Sequence[Triple],
    test_q: Sequence[Triple],
    known: set[Triple],
    seed: int,
) -> dict[str, Any]:
    """Platt on VALID, metrics on TEST; records which fit produced the TEST numbers."""
    entities = sorted(ds.entity_type)
    rng = np.random.default_rng(seed + 1000)

    def labelled(queries: Sequence[Triple]) -> tuple[list[float], list[int]]:
        d: list[float] = []
        y: list[int] = []
        for h, r, t in queries:
            d.append(float(model._distance(h, r, t)))
            y.append(1)
            want = ds.domains[r].tail_type
            pool = [e for e in entities if ds.entity_type.get(e) == want and (h, r, e) not in known]
            for e in rng.choice(pool, size=min(3, len(pool)), replace=False) if pool else ():
                d.append(float(model._distance(h, r, str(e))))
                y.append(0)
        return d, y

    dv, yv = labelled(valid_q)
    dt, yt = labelled(test_q)
    block: dict[str, Any] = {
        "valid_n": len(dv),
        "test_n": len(dt),
        "negatives": "type-compatible corruptions not known true (unknown in real data: lower bound)",
    }
    finite_v = all(np.isfinite(dv))
    finite_t = all(np.isfinite(dt))
    if not (finite_v and finite_t) or len(set(yv)) < 2 or len(set(yt)) < 2:
        block["status"] = "refused: non-finite distances or a single class"
        return block
    a_ref, b_ref, converged = fit_platt_reference(dv, yv)
    block["reference_fit"] = {"alpha": a_ref, "beta": b_ref, "converged": converged}
    try:
        adapter.calibrate(model, dv, yv, split_id=f"{ds.digest}:valid", negative_policy="type_compatible_filtered")
    except ModuleNotFoundError as exc:  # NF-01: SciPy is imported by calibrate_platt but undeclared
        block["ceg_calibrate_platt"] = {"status": f"not_run: {exc}"}
        alpha, beta, source = a_ref, b_ref, "reference_fit"
    except ValueError as exc:  # KGE-022/023 repaired: CEG refuses a fit it cannot trust
        block["ceg_calibrate_platt"] = {"status": f"refused: {exc}"}
        alpha, beta, source = a_ref, b_ref, "reference_fit"
    else:
        alpha, beta, source = float(model._platt_alpha), float(model._platt_beta), "ceg_calibrate_platt"
        block["ceg_calibrate_platt"] = {"status": "ran", "alpha": alpha, "beta": beta}
        identity = getattr(model, "calibration_provenance", None)  # NF-02 repaired: the fit's dataset identity
        if isinstance(identity, dict):
            block["ceg_calibrate_platt"]["calibration_provenance"] = dict(identity)
    if source == "reference_fit" and not converged:
        block["status"] = "refused: reference fit did not converge and calibrate_platt did not run"
        return block
    p = [float(1.0 / (1.0 + np.exp(alpha * x - beta))) for x in dt]
    raw = [float(1.0 / (1.0 + np.exp(x - model.config.margin))) for x in dt]  # score_triple mapping (KGE-007)
    block["status"] = "ran"
    block["test_metrics_source"] = source
    block["test"] = {"brier": brier(p, yt), "log_loss": log_loss(p, yt), "ece": ece(p, yt)}
    block["test_uncalibrated_score_triple_mapping"] = {"brier": brier(raw, yt), "ece": ece(raw, yt)}
    return block


def run(ds: Dataset, *, seeds: Sequence[int], epochs: int, dim: int, lr: float, margin: float) -> dict[str, Any]:
    adapter.require_offline_unpark()
    if not seeds:
        msg = "at least one seed is required"
        raise ValueError(msg)
    split = chronological_split(ds.events, ds.train_cutoff, ds.valid_cutoff)
    assert_no_leakage(split, ds.events)
    known = set(split.train) | set(split.valid) | set(split.test)
    entities = sorted({x for h, _, t in split.train for x in (h, t)})
    rel = ds.target_relation
    test_q = [tr for tr in split.test if tr[1] == rel]
    valid_q = [tr for tr in split.valid if tr[1] == rel]
    if not test_q or not valid_q:
        msg = f"no VALID or TEST queries for target relation {rel!r}"
        raise ValueError(msg)

    base = GraphBaselines(split.train)
    results: dict[str, Any] = {}
    rr: dict[str, list[float]] = {}
    valid_mrr: dict[str, float] = {}
    for name in BASELINE_NAMES:
        results[name], rr[name] = _evaluate_all(base.scorer(name), test_q, entities, known, ds)
        valid_mrr[name] = evaluate_scorer(
            base.scorer(name),
            valid_q,
            entities,
            policy=PRIMARY_POLICY,
            known=known,
            entity_type=ds.entity_type,
            domains=ds.domains,
        ).mrr
    best = max(BASELINE_NAMES, key=lambda b: valid_mrr[b])

    hyper = {"dim": dim, "lr": lr, "margin": margin, "epochs": epochs}
    kge_runs: dict[str, list[dict[str, Any]]] = {k: [] for k in adapter.MODEL_KINDS}
    calibration: dict[str, Any] = {}
    for kind in adapter.MODEL_KINDS:
        for seed in seeds:
            model = adapter.build_model(kind, dim=dim, lr=lr, margin=margin, max_epochs=epochs)
            t0 = time.perf_counter()
            status = adapter.train(model, split.train, seed=seed, epochs=epochs)
            train_s = time.perf_counter() - t0
            name = f"{kind}@seed{seed}"
            results[name], rr[name] = _evaluate_all(
                adapter.negative_distance_scorer(model), test_q, entities, known, ds
            )
            kge_runs[kind].append(
                {
                    "seed": seed,
                    "train_seconds": round(train_s, 3),
                    "train_status": status.get("status"),
                    "final_loss": status.get("final_loss"),
                    "parameter_digest": adapter.parameter_digest(model),
                    "diagnostics": adapter.embedding_diagnostics(model),
                    "primary_mrr": results[name][PRIMARY_POLICY]["mrr"],
                }
            )
            if seed == seeds[0]:
                calibration[kind] = calibration_block(model, ds, valid_q=valid_q, test_q=test_q, known=known, seed=seed)

    first = seeds[0]
    comparisons = {
        f"{kind}@seed{seed}_vs_{best}": paired_bootstrap_delta(rr[f"{kind}@seed{seed}"], rr[best])
        for kind in adapter.MODEL_KINDS
        for seed in seeds
    }
    comparisons[f"compound_e3d@seed{first}_vs_transe@seed{first}"] = paired_bootstrap_delta(
        rr[f"compound_e3d@seed{first}"], rr[f"transe@seed{first}"]
    )
    seed_spread = {
        kind: {
            "mrr_min": min(r["primary_mrr"] for r in runs),
            "mrr_max": max(r["primary_mrr"] for r in runs),
            "mrr_std": float(np.std([r["primary_mrr"] for r in runs])),
        }
        for kind, runs in kge_runs.items()
    }
    return receipt(
        experiment="E1-link-prediction",
        claim_scope=CLAIM_SCOPE,
        dataset={"name": ds.name, "digest": ds.digest, "target_relation": rel},
        split={
            "digest": split.digest,
            "train": len(split.train),
            "valid": len(split.valid),
            "test": len(split.test),
            "valid_queries": len(valid_q),
            "test_queries": len(test_q),
            "dropped_repeats": split.dropped_repeats,
            "dropped_unseen_entities": split.dropped_unseen_entities,
            "leakage_check": "pass",
        },
        hyperparameters={**hyper, "seeds": list(seeds)},
        primary_policy=PRIMARY_POLICY,
        best_baseline_on_valid=best,
        baseline_valid_mrr=valid_mrr,
        results=results,
        comparisons=comparisons,
        kge_runs=kge_runs,
        seed_spread=seed_spread,
        calibration=calibration,
    )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="KGE link-prediction and calibration qualification run (offline).")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=".", help="Allowed root for --dataset and --out (default: current directory)")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--dim", type=int, default=12)
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--margin", type=float, default=1.0)
    args = ap.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
        ds = load(resolve_existing_file_under_root(args.dataset, root, option="--dataset"))
        rec = run(ds, seeds=args.seeds, epochs=args.epochs, dim=args.dim, lr=args.lr, margin=args.margin)
    except (adapter.ParkedForQualificationError, LeakageError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    out.write_text(json.dumps(rec, indent=2, sort_keys=True), encoding="utf-8")
    for name, per in sorted(rec["results"].items()):
        print(f"{name:28s} {PRIMARY_POLICY} MRR={per[PRIMARY_POLICY]['mrr']:.3f}")
    print(f"best baseline on VALID: {rec['best_baseline_on_valid']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
