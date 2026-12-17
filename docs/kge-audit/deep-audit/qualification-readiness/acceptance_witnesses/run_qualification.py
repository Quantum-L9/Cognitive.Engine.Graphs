"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
--- /L9_META ---

Experiment 1 dry run: mathematical/runtime qualification on the synthetic fixture.

Usage (scratch only; never from a CEG process):
  PYTHONHASHSEED=0 PYTHONPATH=<scratch>/_deps:<CEG_ROOT> <CEG_ROOT>/.venv/bin/python -I? (no: needs PYTHONPATH)
  python run_qualification.py --out receipt.json [--seeds 1 2 3] [--epochs 40]

What it measures (predeclared; see mathematical_qualification_plan.yaml):
  M1 filtered / type-compatible / uniform link prediction on the TEST split of
     relation 'buys' for: popularity, relation_popularity, adamic_adar,
     TransE (existing class, scoring_mode='tail'), CompoundE3D (default).
  M2 paired bootstrap of per-query reciprocal rank: each KGE model vs the best
     baseline, filtered protocol.
  M3 seed sensitivity: MRR spread over seeds.
  M4 calibration: Platt fit on VALID (SciPy path in CompoundE3D.calibrate_platt
     and NumPy reference), evaluated on TEST (Brier, log loss, ECE). Negatives are
     type-compatible corruptions not known true in the fixture; in real data
     these are UNKNOWN, not negatives, and this metric would be a lower bound.
  M5 stability diagnostics (norms, cosine concentration, scale range, non-finite).
  M6 cost: wall-clock per train and per evaluation.
This is a harness proof on planted structure. It is not a predictive-value claim.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "experimental_fixtures"))
CEG_ROOT = os.environ.get("CEG_ROOT", "/home/user/Cognitive.Engine.Graphs")
sys.path.insert(0, CEG_ROOT)

import kge_adapter as ka  # noqa: E402
import numpy as np  # noqa: E402
import qual_lib as q  # noqa: E402
import synthetic_commerce as sc  # noqa: E402

HYPER = {"dim": 12, "lr": 0.05, "margin": 1.0}
TARGET_RELATION = "buys"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--epochs", type=int, default=40)
    args = ap.parse_args()

    fx = sc.build()
    split = q.chronological_split(fx.events, fx.train_cutoff, fx.valid_cutoff)
    q.assert_no_leakage(split, fx.events)
    known = set(split.train) | set(split.valid) | set(split.test)
    entities = sorted({x for h, _, t in split.train for x in (h, t)})
    test_q = [tr for tr in split.test if tr[1] == TARGET_RELATION]
    valid_q = [tr for tr in split.valid if tr[1] == TARGET_RELATION]

    base = q.GraphBaselines(split.train)
    results: dict[str, dict] = {}
    rr: dict[str, list[float]] = {}

    def run_eval(name: str, scorer) -> None:
        t0 = time.perf_counter()
        per = {}
        for pol in ("uniform", "filtered", "type_compatible"):
            rep = q.evaluate_scorer(
                scorer, test_q, entities, policy=pol, known=known, entity_type=fx.entity_type, domains=fx.domains
            )
            per[pol] = q.as_dict(rep)
            if pol == "filtered":
                rr[name] = [1.0 / r for r in rep.ranks]
        per["eval_seconds"] = round(time.perf_counter() - t0, 3)
        results[name] = per

    for name in ("popularity", "relation_popularity", "adamic_adar"):
        run_eval(name, getattr(base, name))

    kge_runs: dict[str, list[dict]] = {"transe": [], "compound_e3d": []}
    calib: dict[str, dict] = {}
    with ka.scratch_unpark():
        for kind in ("transe", "compound_e3d"):
            for seed in args.seeds:
                model = ka.build_model(kind, max_epochs=args.epochs, **HYPER)
                t0 = time.perf_counter()
                metrics = ka.train(model, split.train, seed=seed, epochs=args.epochs)
                train_s = time.perf_counter() - t0
                name = f"{kind}@seed{seed}"
                run_eval(name, ka.negative_distance_scorer(model))
                kge_runs[kind].append(
                    {
                        "seed": seed,
                        "train_seconds": round(train_s, 3),
                        "train_status": metrics.get("status"),
                        "final_loss": metrics.get("final_loss"),
                        "parameter_digest": ka.parameter_digest(model),
                        "diagnostics": ka.embedding_diagnostics(model),
                        "filtered_mrr": results[name]["filtered"]["mrr"],
                    }
                )
                if seed == args.seeds[0]:
                    calib[kind] = calibration_block(model, fx, valid_q, test_q, known, entities, seed)

    baselines = ["popularity", "relation_popularity", "adamic_adar"]
    best = max(baselines, key=lambda b: results[b]["filtered"]["mrr"])
    comparisons = {}
    for kind in ("transe", "compound_e3d"):
        name = f"{kind}@seed{args.seeds[0]}"
        comparisons[f"{name}_vs_{best}"] = q.paired_bootstrap_delta(rr[name], rr[best])
    comparisons[f"compound_e3d@seed{args.seeds[0]}_vs_transe@seed{args.seeds[0]}"] = q.paired_bootstrap_delta(
        rr[f"compound_e3d@seed{args.seeds[0]}"], rr[f"transe@seed{args.seeds[0]}"]
    )
    seed_spread = {
        k: {
            "mrr_min": min(r["filtered_mrr"] for r in v),
            "mrr_max": max(r["filtered_mrr"] for r in v),
            "mrr_std": float(np.std([r["filtered_mrr"] for r in v])),
        }
        for k, v in kge_runs.items()
    }

    out = q.receipt(
        experiment="E1-math-runtime-dry-run",
        claim_scope="harness proof on planted synthetic structure; no predictive or commercial value claim",
        ceg_revision=subprocess.run(
            ["git", "-C", str(CEG_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        pythonhashseed=os.environ.get("PYTHONHASHSEED", "unset"),
        fixture={"version": fx.version, "digest": fx.digest, "seed": fx.seed},
        split={
            "digest": split.digest,
            "train": len(split.train),
            "valid": len(split.valid),
            "test": len(split.test),
            "test_queries_target_relation": len(test_q),
            "dropped_repeats": split.dropped_repeats,
            "dropped_unseen_entities": split.dropped_unseen_entities,
            "leakage_check": "pass",
        },
        hyperparameters={**HYPER, "epochs": args.epochs, "seeds": args.seeds, "target_relation": TARGET_RELATION},
        results=results,
        best_baseline_filtered=best,
        comparisons=comparisons,
        kge_runs=kge_runs,
        seed_spread=seed_spread,
        calibration=calib,
        parking_note="settings flipped in-memory inside this scratch process only",
    )
    Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True))
    print(json.dumps({k: out[k] for k in ("best_baseline_filtered", "comparisons", "seed_spread")}, indent=2))
    for name, per in sorted(results.items()):
        h = per["filtered"]["hits"]
        print(f"{name:28s} filtered MRR={per['filtered']['mrr']:.3f} H10={h.get(10, h.get('10')):.3f}")
    return 0


def calibration_block(model, fx, valid_q, test_q, known, entities, seed):
    rng = np.random.default_rng(seed + 1000)

    def labelled(queries):
        d, y = [], []
        for h, r, t in queries:
            d.append(float(model._distance(h, r, t)))
            y.append(1)
            pool = [e for e in entities if fx.entity_type.get(e) == fx.domains[r].tail_type and (h, r, e) not in known]
            for e in rng.choice(pool, size=min(3, len(pool)), replace=False):
                d.append(float(model._distance(h, r, str(e))))
                y.append(0)
        return d, y

    dv, yv = labelled(valid_q)
    dt, yt = labelled(test_q)
    block: dict = {
        "valid_n": len(dv),
        "test_n": len(dt),
        "negatives": "type-compatible corruptions, fixture-known false",
    }
    a_np, b_np, conv = q.fit_platt_numpy(dv, yv)
    block["numpy_reference"] = {"alpha": a_np, "beta": b_np, "converged": conv}
    try:
        model.calibrate_platt(dv, yv)
        block["ceg_calibrate_platt"] = {"alpha": model._platt_alpha, "beta": model._platt_beta, "status": "ran"}
        a, b = model._platt_alpha, model._platt_beta
    except ModuleNotFoundError as exc:  # D6: SciPy undeclared
        block["ceg_calibrate_platt"] = {"status": f"refused: {exc}"}
        a, b = a_np, b_np
    p = [1.0 / (1.0 + np.exp(a * x - b)) for x in dt]
    block["test"] = {"brier": q.brier(p, yt), "log_loss": q.log_loss(p, yt), "ece": q.ece(p, yt, 10)}
    raw = [1.0 / (1.0 + np.exp(x - model.config.margin)) for x in dt]  # score_triple mapping (KGE-007)
    block["test_uncalibrated_score_triple_mapping"] = {"brier": q.brier(raw, yt), "ece": q.ece(raw, yt, 10)}
    return block


if __name__ == "__main__":
    raise SystemExit(main())
