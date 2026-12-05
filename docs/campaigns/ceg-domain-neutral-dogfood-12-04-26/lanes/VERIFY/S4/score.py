"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
--- /L9_META ---

Verifier scoring per QUESTIONS.md §3 (precision/recall/F1 per question, macro mean)."""

import json
import sys
from pathlib import Path

K = [5, 2, 4, 5, 4, 3, 6, 3, 2, 4, 3, 4, 3, 5, 1]


def score(matched, unsup):
    f1s = []
    for q, k in enumerate(K):
        m = matched[q]
        u = unsup.get(str(q + 1), 0)
        r = m / k
        p = m / (m + u) if (m + u) else 0.0
        f1s.append(2 * p * r / (p + r) if (p + r) else 0.0)
    return sum(f1s) / len(f1s), sum(unsup.values()), f1s


if __name__ == "__main__":
    with Path(sys.argv[1]).open(encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    for r in (row for row in rows if "run" in row):
        c, u, f = score(r["matched"], r["unsupported"])
        sys.stdout.write(f"{r['run']} {round(c, 4)} {u} {[round(x, 2) for x in f]}\n")
