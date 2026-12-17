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

MATH witness 2: hand-written SGD gradients vs central finite differences."""
import copy
import math
import sys

sys.path.insert(0, "/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/math/scripts")
import numpy as np
from _unpark import unpark

from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.parked import ParkedSubsystemError
from engine.kge.transformations import Rotation, Scale

# 0. parked refusal (before un-park)
try:
    CompoundE3D(CompoundE3DConfig(embedding_dim=9)); print("PARK: constructed while parked (unexpected)")
except ParkedSubsystemError as e:
    print("PARK: refused ->", type(e).__name__)
unpark()

def build(dim, seed, angle=23.0, factor=1.3, ops=True):
    rng = np.random.default_rng(seed)
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=dim, learning_rate=1e-6))
    for e in ["h", "t", "n"]:
        m._entity_embeddings[e] = rng.normal(size=dim)
    m._relation_embeddings["r"] = rng.normal(size=dim)
    if ops:
        ax = rng.normal(size=3); ax /= np.linalg.norm(ax)
        m._head_ops["r"] = [Rotation(angle, tuple(float(a) for a in ax)), Scale(factor)]
        m._tail_ops["r"] = []
    return m

def loss(m, h="h", t="t", n="n"):
    return m._distance(h, "r", t) - m._distance(h, "r", n)  # margin constant drops

def fd(m, getter, setter, eps=1e-6, **kw):
    base = getter(m)
    g = np.zeros_like(np.atleast_1d(np.asarray(base, dtype=float)))
    flat = np.atleast_1d(np.asarray(base, dtype=float)).copy()
    for i in range(flat.size):
        for sgn in (+1, -1):
            v = flat.copy(); v[i] += sgn * eps
            mm = copy.deepcopy(m); setter(mm, v if np.ndim(base) else v[0])
            g[i] += sgn * loss(mm, **kw)
        g[i] /= 2 * eps
    return g

def analytic(m, **kw):
    lr = m.config.learning_rate
    mm = copy.deepcopy(m)
    mm._margin_sgd_step(kw.get("h", "h"), "r", kw.get("t", "t"), kw.get("n", "n"))
    out = {}
    for e in set(kw.get(k, k) for k in ("h", "t", "n")):
        out[e] = (m._entity_embeddings[e] - mm._entity_embeddings[e]) / lr
    out["rel"] = (m._relation_embeddings["r"] - mm._relation_embeddings["r"]) / lr
    if "r" in m._head_ops:
        out["angle_rad"] = (math.radians(m._head_ops["r"][0].angle) - math.radians(mm._head_ops["r"][0].angle)) / lr
        out["factor"] = (m._head_ops["r"][1].factor - mm._head_ops["r"][1].factor) / lr
    return out

def ent_get(e): return lambda m: m._entity_embeddings[e]
def ent_set(e):
    def s(m, v): m._entity_embeddings[e] = np.asarray(v, dtype=float)
    return s

for label, dim, ops, kw in (("compound dim9", 9, True, {}), ("compound dim10 (trailing coord)", 10, True, {}),
                            ("transE fallback dim9", 9, False, {}),
                            ("compound aliased neg==head", 9, True, {"n": "h"})):
    m = build(dim, 7, ops=ops)
    a = analytic(m, **kw)
    num = {}
    for e in set(kw.get(k, k) for k in ("h", "t", "n")):
        num[e] = fd(m, ent_get(e), ent_set(e), **kw)
    num["rel"] = fd(m, lambda m: m._relation_embeddings["r"],
                    lambda m, v: m._relation_embeddings.__setitem__("r", np.asarray(v, float)), **kw)
    if ops:
        def ga(m): return math.radians(m._head_ops["r"][0].angle)
        def sa(m, v): m._head_ops["r"][0] = Rotation(math.degrees(v), m._head_ops["r"][0].axis)
        def gf(m): return m._head_ops["r"][1].factor
        def sf(m, v): m._head_ops["r"][1] = Scale(v)
        num["angle_rad"] = fd(m, ga, sa, **kw)
        num["factor"] = fd(m, gf, sf, **kw)
    worst = {k: float(np.max(np.abs(np.atleast_1d(a[k]) - num[k]))) for k in num}
    print(f"GRAD {label}: max|analytic-FD| =", {k: f"{v:.1e}" for k, v in worst.items()})
