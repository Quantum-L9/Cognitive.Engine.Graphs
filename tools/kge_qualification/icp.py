"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, icp]
owner: engine-team
status: active
--- /L9_META ---

ICP centroid qualification run (E3; ICP_qualification_plan.yaml).

Usage (offline; the operator un-parks this process only)::

    KGE_ENABLED=true PARKED_SUBSYSTEMS_ENABLED=true PYTHONHASHSEED=0 \\
      python -m tools.kge_qualification.icp --dataset <dataset.json> --out <receipt.json>

The dataset must carry ``labels.converted`` (and ``labels.segment`` for the
per-segment scenarios). Scenarios:

* I1 global: seeds = even-indexed converted accounts in TRAIN; label = converted;
* I2 per segment: seeds = even-indexed non-outlier converted of segment s;
  label = converted and in segment s;
* I3 outliers: rank of each labelled outlier under every scorer;
* I4 leverage: leave-one-out centroid displacement; is its argmax an outlier;
* I5 cold start: what the shipped ``score_against_icp`` returns for accounts
  absent from TRAIN (NF-03: today a finite 0.0, indistinguishable from a poor match).

Scorers: ``kge_icp`` (shipped ``score_against_icp``), ``kge_cosine`` and
``transe_cosine`` (cosine to the centroid, no relation), and the deterministic
``activity`` (TRAIN degree on the target relation) and ``profile_cos`` (cosine of
the target-relation tail-count vector to the seed mean, no embedding).

Exit codes: 0 receipt written; 2 refused. A measurement, not a value claim.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from tools.kge_qualification import adapter
from tools.kge_qualification.dataset import Dataset, load
from tools.kge_qualification.metrics import auc, auc_ci, realistic_rank
from tools.kge_qualification.receipt import receipt
from tools.kge_qualification.splits import LeakageError, assert_no_leakage, chronological_split
from tools.path_policy import resolve_existing_file_under_root, resolve_root, resolve_under_root

CLAIM_SCOPE = "measurement on the named dataset only; no predictive or commercial value claim"


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-12))


def run(ds: Dataset, *, seed: int, epochs: int, dim: int, lr: float, margin: float) -> dict[str, Any]:
    adapter.require_offline_unpark()
    if not ds.labels.converted:
        msg = "dataset carries no labels.converted; the ICP run has nothing to measure"
        raise ValueError(msg)
    split = chronological_split(ds.events, ds.train_cutoff, ds.valid_cutoff)
    assert_no_leakage(split, ds.events)
    rel = ds.target_relation
    accounts = sorted({h for h, r, _ in split.train if r == rel})
    converted = set(ds.labels.converted)
    outliers = set(ds.labels.outliers)
    absent = sorted(c for c in set(ds.labels.late) | converted if c not in set(accounts))

    tails: dict[str, Counter[str]] = defaultdict(Counter)
    for h, r, t in split.train:
        if r == rel:
            tails[h][t] += 1
    vocab = {p: i for i, p in enumerate(sorted({t for c in tails.values() for t in c}))}

    def tail_vector(c: str) -> np.ndarray:
        v = np.zeros(len(vocab))
        for p, n in tails[c].items():
            v[vocab[p]] = n
        return v

    models = {}
    for kind in adapter.MODEL_KINDS:
        m = adapter.build_model(kind, dim=dim, lr=lr, margin=margin, max_epochs=epochs)
        adapter.train(m, split.train, seed=seed, epochs=epochs)
        models[kind] = m
    ce, te = models["compound_e3d"], models["transe"]

    def scenario(seeds: list[str], label: Callable[[str], bool]) -> dict[str, Any]:
        cands = [c for c in accounts if c not in set(seeds)]
        labels = {c: int(label(c)) for c in cands}
        ce_cent = ce.build_icp_centroid(list(seeds))
        te_cent = te.build_icp_centroid(list(seeds))
        seed_mean = np.mean([tail_vector(s) for s in seeds], axis=0)
        scorers = {
            "kge_icp": {c: float(ce.score_against_icp(c, rel)) for c in cands},
            "kge_cosine": {c: _cosine(ce._entity_embeddings[c], ce_cent) for c in cands},
            "transe_cosine": {c: _cosine(te._entity_embeddings[c], te_cent) for c in cands},
            "activity": {c: float(sum(tails[c].values())) for c in cands},
            "profile_cos": {c: _cosine(tail_vector(c), seed_mean) for c in cands},
        }
        out: dict[str, Any] = {
            "n_seeds": len(seeds),
            "n_candidates": len(cands),
            "n_pos": sum(labels.values()),
            "scorers": {},
        }
        for name, sc in scorers.items():
            lo, hi = auc_ci(sc, labels)
            out["scorers"][name] = {
                "auc": auc(sc, labels),
                "auc_ci95": [lo, hi],
                "nonfinite": sum(1 for v in sc.values() if not math.isfinite(v)),
                "outlier_ranks": {o: realistic_rank(sc, o) for o in sorted(outliers) if labels.get(o) == 1},
            }
        emb = np.stack([ce._entity_embeddings[s] for s in seeds])
        full = emb.mean(axis=0)
        disp = {
            s: float(np.linalg.norm(np.delete(emb, i, axis=0).mean(axis=0) - full)) if len(seeds) > 1 else float("nan")
            for i, s in enumerate(seeds)
        }
        top = max(disp, key=lambda k: disp[k])
        out["loo_centroid_displacement"] = {
            "max": disp[top],
            "median": float(np.median(list(disp.values()))),
            "argmax": top,
            "argmax_is_outlier": top in outliers,
        }
        return out

    conv_train = sorted(c for c in accounts if c in converted)
    global_seeds = conv_train[::2]
    if not global_seeds:
        msg = "no converted account is present in TRAIN"
        raise ValueError(msg)
    results: dict[str, Any] = {"I1_global": scenario(global_seeds, lambda c: c in converted)}
    for s in sorted(set(ds.labels.segment.values())):
        seg_seeds = sorted(c for c in conv_train if ds.labels.segment.get(c) == s and c not in outliers)[::2]
        if seg_seeds:
            results[f"I2_segment_{s}"] = scenario(
                seg_seeds, lambda c, s=s: c in converted and ds.labels.segment.get(c) == s
            )

    ce.build_icp_centroid(global_seeds)
    cold: dict[str, Any] = {}
    for c in absent:
        try:
            v = float(ce.score_against_icp(c, rel))
        except (KeyError, ValueError, RuntimeError) as exc:  # NF-03 repaired: UnknownKGEEntityError(KeyError)
            cold[c] = {"refused": type(exc).__name__}
        else:
            cold[c] = {"score": v, "finite": math.isfinite(v)}
    results["I5_cold_start"] = {
        "absent_from_train": absent,
        "platt_alpha": float(ce._platt_alpha),
        "platt_beta": float(ce._platt_beta),
        "results": cold,
    }
    return receipt(
        experiment="E3-icp",
        claim_scope=CLAIM_SCOPE,
        dataset={"name": ds.name, "digest": ds.digest, "target_relation": rel},
        split={"digest": split.digest, "train_accounts": len(accounts)},
        hyperparameters={"dim": dim, "lr": lr, "margin": margin, "epochs": epochs, "seed": seed},
        results=results,
    )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ICP centroid qualification run (offline).")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=".", help="Allowed root for --dataset and --out (default: current directory)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--dim", type=int, default=12)
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--margin", type=float, default=1.0)
    args = ap.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
        ds = load(resolve_existing_file_under_root(args.dataset, root, option="--dataset"))
        rec = run(ds, seed=args.seed, epochs=args.epochs, dim=args.dim, lr=args.lr, margin=args.margin)
    except (adapter.ParkedForQualificationError, LeakageError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    out.write_text(json.dumps(rec, indent=2, sort_keys=True), encoding="utf-8")
    for name, v in rec["results"].items():
        if "scorers" in v:
            print(name, "  ".join(f"{n}={d['auc']:.3f}" for n, d in v["scorers"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
