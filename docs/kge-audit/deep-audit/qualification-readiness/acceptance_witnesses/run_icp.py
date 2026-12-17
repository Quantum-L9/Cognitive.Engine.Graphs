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

Experiment 3 dry run: ICP centroid qualification on the synthetic fixture.

Scratch only. Same invocation as run_qualification.py.

Predeclared (ICP_qualification_plan.yaml):
  I1 global ICP: seeds = even-indexed converted accounts in TRAIN; candidates =
     every other TRAIN customer; label = converted. AUC + bootstrap CI.
  I2 per-segment ICP: seeds = even-indexed converted of segment s (outlier
     excluded from seeds); label = converted AND segment s.
  I3 outlier handling: rank of the off-segment converters under each scorer.
  I4 seed leverage: centroid displacement when each seed is dropped (LOO).
  I5 cold-start: late customers absent from TRAIN -> score_against_icp
     behaviour (KGE-022 / NF-03) recorded, not hidden.
Scorers:
  kge_icp        CompoundE3D.score_against_icp(c, 'buys')  (shipped path)
  kge_cosine     cosine(candidate embedding, centroid)       (no relation)
  transe_cosine  same with the TransE configuration
  activity       TRAIN out-degree                           (deterministic)
  profile_cos    cosine of product-count vector to seed mean  (deterministic
                 centroid with no embedding: the incumbent to beat)
The planted conversion signal is partly activity (+4 buys), so 'activity' is
EXPECTED to be strong. Harness proof only; not a value claim.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "experimental_fixtures"))
CEG_ROOT = os.environ.get("CEG_ROOT", "/home/user/Cognitive.Engine.Graphs")
sys.path.insert(0, CEG_ROOT)

import numpy as np  # noqa: E402

import kge_adapter as ka  # noqa: E402
import qual_lib as q  # noqa: E402
import synthetic_commerce as sc  # noqa: E402

HYPER = {"dim": 12, "lr": 0.05, "margin": 1.0}


def auc(scores: dict[str, float], labels: dict[str, int]) -> float:
    """Mann-Whitney AUC with ties counted half. NaN scores rank last."""
    pos = [scores[k] for k in labels if labels[k] == 1]
    neg = [scores[k] for k in labels if labels[k] == 0]
    if not pos or not neg:
        return float("nan")
    fix = lambda v: -math.inf if (v is None or math.isnan(v)) else v  # noqa: E731
    wins = 0.0
    for p in pos:
        for n in neg:
            a, b = fix(p), fix(n)
            wins += 1.0 if a > b else 0.5 if a == b else 0.0
    return wins / (len(pos) * len(neg))


def auc_ci(scores: dict[str, float], labels: dict[str, int], n_boot: int = 1000, seed: int = 0) -> list[float]:
    rng = np.random.default_rng(seed)
    keys = sorted(labels)
    vals = []
    for _ in range(n_boot):
        samp = [keys[i] for i in rng.integers(0, len(keys), len(keys))]
        lab = {f"{k}#{j}": labels[k] for j, k in enumerate(samp)}
        sco = {f"{k}#{j}": scores[k] for j, k in enumerate(samp)}
        a = auc(sco, lab)
        if not math.isnan(a):
            vals.append(a)
    return [float(np.quantile(vals, 0.025)), float(np.quantile(vals, 0.975))]


def rank_of(scores: dict[str, float], key: str) -> float:
    return q.realistic_rank(scores, key)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-12))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--epochs", type=int, default=40)
    args = ap.parse_args()

    fx = sc.build()
    split = q.chronological_split(fx.events, fx.train_cutoff, fx.valid_cutoff)
    q.assert_no_leakage(split, fx.events)
    train_customers = sorted({h for h, r, _ in split.train if r == "buys"})
    late_absent = sorted(c for c in fx.late_customers if c not in set(train_customers))
    converted = set(fx.converted)
    outliers = set(fx.outliers)

    buys = defaultdict(Counter)
    for h, r, t in split.train:
        if r == "buys":
            buys[h][t] += 1
    products = sorted({t for c in buys.values() for t in c})
    pidx = {p: i for i, p in enumerate(products)}

    def pvec(c: str) -> np.ndarray:
        v = np.zeros(len(products))
        for p, n in buys[c].items():
            v[pidx[p]] = n
        return v

    models = {}
    with ka.scratch_unpark():
        for kind in ("compound_e3d", "transe"):
            m = ka.build_model(kind, max_epochs=args.epochs, **HYPER)
            ka.train(m, split.train, seed=args.seed, epochs=args.epochs)
            models[kind] = m

        def scenario(name: str, seeds: list[str], label_fn) -> dict:  # noqa: ANN001
            cands = [c for c in train_customers if c not in set(seeds)]
            labels = {c: int(label_fn(c)) for c in cands}
            ce = models["compound_e3d"]
            te = models["transe"]
            ce_cent = ce.build_icp_centroid(list(seeds))
            te_cent = te.build_icp_centroid(list(seeds))
            seed_mean = np.mean([pvec(s) for s in seeds], axis=0)
            scorers = {
                "kge_icp": {c: ce.score_against_icp(c, "buys") for c in cands},
                "kge_cosine": {c: cosine(ce._entity_embeddings[c], ce_cent) for c in cands},
                "transe_cosine": {c: cosine(te._entity_embeddings[c], te_cent) for c in cands},
                "activity": {c: float(sum(buys[c].values())) for c in cands},
                "profile_cos": {c: cosine(pvec(c), seed_mean) for c in cands},
            }
            out = {"n_seeds": len(seeds), "n_candidates": len(cands), "n_pos": sum(labels.values()), "scorers": {}}
            for sname, sc_ in scorers.items():
                nonfinite = sum(1 for v in sc_.values() if not math.isfinite(v))
                out["scorers"][sname] = {
                    "auc": auc(sc_, labels),
                    "auc_ci95": auc_ci(sc_, labels),
                    "nonfinite": nonfinite,
                    "outlier_ranks": {
                        o: rank_of(sc_, o) for o in sorted(outliers) if o in sc_ and labels.get(o) == 1
                    },
                }
            # I4 leverage: centroid displacement on dropping each seed (CompoundE3D embeddings)
            emb = np.stack([ce._entity_embeddings[s] for s in seeds])
            full = emb.mean(axis=0)
            disp = {}
            for i, s in enumerate(seeds):
                rest = np.delete(emb, i, axis=0)
                disp[s] = float(np.linalg.norm(rest.mean(axis=0) - full)) if len(rest) else float("nan")
            out["loo_centroid_displacement"] = {
                "max": max(disp.values()),
                "median": float(np.median(list(disp.values()))),
                "argmax": max(disp, key=disp.get),
                "argmax_is_outlier": max(disp, key=disp.get) in outliers,
            }
            return out

        conv_train = sorted(c for c in train_customers if c in converted)
        global_seeds = conv_train[::2]
        results = {"I1_global": scenario("global", global_seeds, lambda c: c in converted)}
        for s in range(3):
            seg_conv = sorted(c for c in conv_train if fx.segment[c] == s and c not in outliers)
            seeds = seg_conv[::2]
            results[f"I2_segment_{s}"] = scenario(
                f"seg{s}", seeds, lambda c, s=s: c in converted and fx.segment[c] == s
            )

        # I5 cold-start: late customers absent from TRAIN
        ce = models["compound_e3d"]
        ce.build_icp_centroid(global_seeds)
        cold = {}
        for c in late_absent:
            try:
                v = ce.score_against_icp(c, "buys")
                cold[c] = {"score": v, "finite": math.isfinite(v)}
            except Exception as exc:  # noqa: BLE001  # scratch witness: record whatever the shipped path does
                cold[c] = {"raised": type(exc).__name__}
        results["I5_cold_start"] = {
            "late_absent_from_train": late_absent,
            "platt_alpha": ce._platt_alpha,
            "platt_beta": ce._platt_beta,
            "results": cold,
        }

    rec = q.receipt(
        experiment="E3_icp_dry_run",
        fixture={"name": "synthetic_commerce", "digest": fx.digest},
        seed=args.seed,
        epochs=args.epochs,
        hyper=HYPER,
        results=results,
        caveat="planted fixture; conversion is partly activity-driven by construction; not a value claim",
    )
    Path(args.out).write_text(json.dumps(rec, indent=2, sort_keys=True, default=float))
    for k, v in results.items():
        if "scorers" in v:
            line = "  ".join(f"{n}={d['auc']:.3f}" for n, d in v["scorers"].items())
            print(f"{k:14s} {line}  lev_outlier={v['loo_centroid_displacement']['argmax_is_outlier']}")
    print("cold:", json.dumps(results["I5_cold_start"]["results"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
