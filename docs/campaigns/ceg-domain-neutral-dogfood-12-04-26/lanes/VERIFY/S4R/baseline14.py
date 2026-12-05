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

S4 recomputed on the 14 questions of the S4-R primary verdict (S4R-PREREG §3: Q10 excluded).

It reads S4/scores.jsonl (blind ids), S4/blind.jsonl (sealed map) and S4/ledger.jsonl, all
read-only. It scores with S4/score.py's unchanged per-question F1, then takes the macro mean over
Q1-Q9 and Q11-Q15. It writes one JSON line per run and per arm median to stdout.
"""

import importlib.util
import json
import statistics
import sys
from pathlib import Path

S4 = Path(__file__).resolve().parent.parent / "S4"
Q10 = 9  # zero-based index of Q10


def _load(name: str) -> object:
    spec = importlib.util.spec_from_file_location(f"s4_{name}", S4 / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (S4 / name).read_text(encoding="utf-8").splitlines()[1:]]


def main() -> None:
    score = _load("score").score
    sealed = next(r["sealed_map"] for r in _rows("blind.jsonl") if "sealed_map" in r)
    out: dict[str, list[dict]] = {}
    for r in (r for r in _rows("scores.jsonl") if "run" in r):
        f15, unsup, f1s = score(r["matched"], r["unsupported"])
        f14 = [f for q, f in enumerate(f1s) if q != Q10]
        row = {
            "run": sealed[r["run"]],
            "blind_id": r["run"],
            "correctness_14": round(sum(f14) / len(f14), 4),
            "correctness_15": round(f15, 4),
            "unsupported_14": unsup - r["unsupported"].get("10", 0),
            "q10_f1": round(f1s[Q10], 4),
        }
        out.setdefault(row["run"].split("-")[0], []).append(row)
    for arm in ("i", "ii", "iii", "iv"):
        for row in sorted(out[arm], key=lambda x: x["run"]):
            sys.stdout.write(json.dumps(row, sort_keys=True) + "\n")
        runs = out[arm]
        median = {k: statistics.median(x[k] for x in runs) for k in ("correctness_14", "unsupported_14")}
        span = [min(x["correctness_14"] for x in runs), max(x["correctness_14"] for x in runs)]
        sys.stdout.write(json.dumps({"arm": arm, "median": median, "correctness_14_range": span}) + "\n")


if __name__ == "__main__":
    main()
