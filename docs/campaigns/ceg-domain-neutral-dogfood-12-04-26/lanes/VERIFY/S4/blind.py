"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, blind-scoring]
owner: engine-team
status: active
--- /L9_META ---

QUESTIONS.md section 3 blind scoring. `relabel` shuffles runs.jsonl with a fixed seed into opaque ids,
strips the citations and the SOURCES section that name an arm's tools, and writes blind.jsonl (seed,
answers, sealed map) before any scoring. `unblind` maps blind-scores.jsonl (scored with the
unchanged score.py) back to arms via the map.
"""

import hashlib
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = "ceg-dn-dogfood-s4-v1-blind"  # fixed and committed before scoring
ARM_TAG = re.compile(
    r"\[(?:ceg-match|topology|pack-spec)[^\]]*\]|\[repo:[^\]]*runtime[^\]]*\]"
    r"|;\s*(?:ceg-match|topology|pack-spec):[^\];]*"
)


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[1:]]


def relabel() -> None:
    runs = rows(HERE / "runs.jsonl")
    order = list(range(len(runs)))
    random.Random(int(hashlib.sha256(SEED.encode()).hexdigest(), 16)).shuffle(order)
    head = (HERE / "runs.jsonl").read_text(encoding="utf-8").splitlines()[0]
    lines = [head, json.dumps({"seed": SEED})]
    sealed = {}
    for n, i in enumerate(order):
        bid = f"B{n + 1:02d}"
        sealed[bid] = runs[i]["run"]
        text = ARM_TAG.sub("[…]", runs[i]["answer"].split("\nSOURCES")[0])
        lines.append(json.dumps({"blind_id": bid, "answer": text}, ensure_ascii=False))
    lines.append(json.dumps({"sealed_map": sealed}, sort_keys=True))
    (HERE / "blind.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def unblind() -> None:
    sealed = next(r["sealed_map"] for r in rows(HERE / "blind.jsonl") if "sealed_map" in r)
    for r in (r for r in rows(HERE / "blind-scores.jsonl") if "run" in r):
        sys.stdout.write(json.dumps({**r, "blind_id": r["run"], "run": sealed[r["run"]]}, sort_keys=True) + "\n")


if __name__ == "__main__":
    {"relabel": relabel, "unblind": unblind}[sys.argv[1]]()
