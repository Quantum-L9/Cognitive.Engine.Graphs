"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
--- /L9_META ---

HARNESS STUB - not repository code. _dominates re-stated from the documented rule
(non-finite loses to finite, two non-finite tie, missing key -> 0.0, all maximised)."""
import math


def _fin(v):
    return v if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) else None
def _dominates(a, b, dims, directions=None):
    ge_all, gt_any = True, False
    for d in dims:
        x, y = _fin(a.get(d,0.0)), _fin(b.get(d,0.0))
        x = -math.inf if x is None else x; y = -math.inf if y is None else y
        if x < y: ge_all = False
        if x > y: gt_any = True
    return ge_all and gt_any
