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

S4-R blind scoring (S4R-PREREG §3). This reuses S4/blind.py unchanged and overrides only the seed
and the directory, so S4 evidence is never edited. `relabel` writes S4R/blind.jsonl (seed, opaque
answers, sealed map) from S4R/runs.jsonl before any scoring. `unblind` maps S4R/scores.jsonl back
to arms.
"""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = "ceg-dn-dogfood-s4r-v1-blind"  # S4R-PREREG §3, fixed before any run

_spec = importlib.util.spec_from_file_location("s4_blind", HERE.parent / "S4" / "blind.py")
if _spec is None or _spec.loader is None:
    raise ImportError("S4/blind.py not found")
s4 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s4)
s4.HERE, s4.SEED = HERE, SEED

if __name__ == "__main__":
    {"relabel": s4.relabel, "unblind": s4.unblind}[sys.argv[1]]()
