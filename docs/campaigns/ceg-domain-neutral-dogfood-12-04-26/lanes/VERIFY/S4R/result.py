"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, evidence]
owner: engine-team
status: active
--- /L9_META ---

S4-R result arithmetic (S4R-PREREG sections 3-4). Every input is read-only, and nothing is re-scored.

Inputs:
- S4R/blind.jsonl, which holds the committed sealed-map digest;
- S4R/sealed_map.jsonl, which must match that digest;
- S4R/scores.jsonl, the builder's blind scores as merged on main (#701);
- S4R/ledger.jsonl, the harness meter;
- S4R/baseline14.jsonl, S4 recomputed on the same 14 questions;
- S4/scores.jsonl and S4/blind.jsonl, for M3's per-question S4 values.

Per-question F1 comes from S4/score.py, unchanged. Correctness is the macro mean over Q1-Q9 and
Q11-Q15 (primary); the 15-question mean is reported as a secondary figure.

Thresholds (PREREG section 4, S4R-PREREG section 4), applied to the medians:
- equal: |delta correctness| <= 0.05 and unsupported not higher;
- beats: delta >= 0.10, unsupported not higher, and no cost greater beyond the 5 % tolerance;
- cost branch, when equal: tokens <= 0.70x, and tool calls and wall time <= 1.05x;
- inconclusive: the min-max correctness ranges overlap by more than 0.10.

Writes one JSON line per run, per arm and per comparison, then the verdict, M1-M3 and the S4
comparison, to stdout.
"""

import hashlib
import importlib.util
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
S4 = HERE.parent / "S4"
Q10 = 9
ARMS = ("i", "ii", "iii", "iv")
COMPARISONS = (("claim", "iii", "i"), ("claim", "iii", "ii"), ("replacement", "iii", "ii"), ("incremental", "iv", "ii"))


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[1:]]


def scorer():  # S4/score.py's score function, loaded unchanged
    spec = importlib.util.spec_from_file_location("s4_score", S4 / "score.py")
    if spec is None or spec.loader is None:
        raise ImportError("S4/score.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.score


def sealed_map() -> dict[str, str]:
    text = (HERE / "sealed_map.jsonl").read_text(encoding="utf-8")
    committed = next(r["sealed_map_sha256"] for r in rows(HERE / "blind.jsonl") if "sealed_map_sha256" in r)
    actual = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    if actual != committed:
        msg = f"sealed map {actual} differs from the committed digest {committed}"
        raise ValueError(msg)
    return json.loads(text.splitlines()[1])["sealed_map"]


def fraction(text: str) -> float:
    num, den = text.split("/")
    return int(num) / int(den)


def per_run() -> list[dict]:
    score, sealed = scorer(), sealed_map()
    ledger = {r["run"]: r for r in rows(HERE / "ledger.jsonl")}
    out = []
    for r in (r for r in rows(HERE / "scores.jsonl") if "run" in r):
        c15, _, f1s = score(r["matched"], r["unsupported"])
        f14 = [f for q, f in enumerate(f1s) if q != Q10]
        run = sealed[r["run"]]
        out.append(
            {
                "run": run,
                "arm": run.split("-")[0],
                "blind_id": r["run"],
                "correctness_14": sum(f14) / len(f14),
                "correctness_15": c15,
                "unsupported_14": sum(v for q, v in r["unsupported"].items() if q != "10"),
                "q10_f1": f1s[Q10],
                "f1": f1s,
                "order_agreement": fraction(r["order_agreement"]),
                "tokens": ledger[run]["tokens"],
                "tool_calls": ledger[run]["tool_uses"],
                "wall_s": ledger[run]["duration_ms"] / 1000,
            }
        )
    return sorted(out, key=lambda x: (ARMS.index(x["arm"]), x["run"]))


def summarise(runs: list[dict]) -> dict[str, dict]:
    arms = {}
    for arm in ARMS:
        xs = [x for x in runs if x["arm"] == arm]
        arms[arm] = {
            k: {
                "median": statistics.median(x[k] for x in xs),
                "min": min(x[k] for x in xs),
                "max": max(x[k] for x in xs),
            }
            for k in (
                "correctness_14",
                "correctness_15",
                "unsupported_14",
                "q10_f1",
                "order_agreement",
                "tokens",
                "tool_calls",
                "wall_s",
            )
        }
        arms[arm]["f1_median"] = [statistics.median(x["f1"][q] for x in xs) for q in range(15)]
    return arms


def compare(x: dict, y: dict) -> dict:
    cx, cy = x["correctness_14"], y["correctness_14"]
    delta = cx["median"] - cy["median"]
    overlap = min(cx["max"], cy["max"]) - max(cx["min"], cy["min"])
    unsup_ok = x["unsupported_14"]["median"] <= y["unsupported_14"]["median"]
    ratio = {k: x[k]["median"] / y[k]["median"] for k in ("tokens", "tool_calls", "wall_s")}
    cost_not_greater = all(r <= 1.05 for r in ratio.values())
    equal = abs(delta) <= 0.05 and unsup_ok
    beats = delta >= 0.10 and unsup_ok and cost_not_greater
    cost_branch = equal and ratio["tokens"] <= 0.70 and ratio["tool_calls"] <= 1.05 and ratio["wall_s"] <= 1.05
    if overlap > 0.10:
        verdict = "inconclusive"
    elif beats:
        verdict = "beats"
    elif cost_branch:
        verdict = "equal correctness, cost-reduction threshold met"
    else:
        verdict = "no demonstrated advantage"
    return {
        "delta_correctness_14": delta,
        "range_overlap": overlap,
        "unsupported_not_higher": unsup_ok,
        "cost_ratio": ratio,
        "equal": equal,
        "beats": beats,
        "verdict": verdict,
    }


def s4_iii_f1() -> list[float]:
    score = scorer()
    sealed = next(r["sealed_map"] for r in rows(S4 / "blind.jsonl") if "sealed_map" in r)
    f1s = [
        score(r["matched"], r["unsupported"])[2]
        for r in rows(S4 / "scores.jsonl")
        if "run" in r and sealed[r["run"]].startswith("iii-")
    ]
    return [statistics.median(f[q] for f in f1s) for q in range(15)]


def main() -> None:
    runs = per_run()
    arms = summarise(runs)
    for run in runs:
        sys.stdout.write(json.dumps({"kind": "run", **run}, sort_keys=True) + "\n")
    for arm, values in arms.items():
        sys.stdout.write(json.dumps({"kind": "arm", "arm": arm, **values}, sort_keys=True) + "\n")
    results = {}
    for name, x, y in COMPARISONS:
        results[(name, x, y)] = compare(arms[x], arms[y])
        sys.stdout.write(
            json.dumps({"kind": "comparison", "name": name, "x": x, "y": y, **results[(name, x, y)]}, sort_keys=True)
            + "\n"
        )
    leverage = results[("claim", "iii", "i")]["beats"] and results[("claim", "iii", "ii")]["beats"]
    s4 = s4_iii_f1()
    q13, q4, q12 = 12, 3, 11
    mechanism = {
        "M1": {"iii_q13": arms["iii"]["f1_median"][q13], "i_q13": arms["i"]["f1_median"][q13]},
        "M2": {"iii_order_agreement": arms["iii"]["order_agreement"]["median"], "threshold": 2 / 3},
        "M3": {
            "iii_q4": arms["iii"]["f1_median"][q4],
            "s4_iii_q4": s4[q4],
            "iii_q12": arms["iii"]["f1_median"][q12],
            "s4_iii_q12": s4[q12],
        },
    }
    mechanism["M1"]["holds"] = mechanism["M1"]["iii_q13"] >= mechanism["M1"]["i_q13"]
    mechanism["M2"]["median_holds"] = mechanism["M2"]["iii_order_agreement"] >= 2 / 3 - 1e-9
    mechanism["M3"]["holds"] = mechanism["M3"]["iii_q4"] >= s4[q4] and mechanism["M3"]["iii_q12"] >= s4[q12]
    baseline = {r["arm"]: r["median"]["correctness_14"] for r in rows(HERE / "baseline14.jsonl") if "arm" in r}
    sys.stdout.write(json.dumps({"kind": "mechanism", **mechanism}, sort_keys=True) + "\n")
    sys.stdout.write(
        json.dumps(
            {
                "kind": "s4_comparison",
                "s4_median_correctness_14": baseline,
                "s4r_median_correctness_14": {a: arms[a]["correctness_14"]["median"] for a in ARMS},
            },
            sort_keys=True,
        )
        + "\n"
    )
    sys.stdout.write(
        json.dumps(
            {"kind": "verdict", "claim_rule": "leverage demonstrated" if leverage else "no demonstrated leverage"}
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
