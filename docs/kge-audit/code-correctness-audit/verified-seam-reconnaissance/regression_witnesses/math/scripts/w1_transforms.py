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

MATH witness 1: transformation primitives (read-only; imports repo code)."""
import sys, warnings, math
sys.path.insert(0, "/home/user/Cognitive.Engine.Graphs")
import numpy as np
from engine.kge.transformations import Rotation, Scale, Translation, Flip, Hyperplane, Shear, LinearMap3D
from engine.kge.beam_search import _CascadeTransformation

rng = np.random.default_rng(12345)
def rt(T, x):
    return float(np.max(np.abs(T.inverse().apply(T.apply(x)) - x)))
def blockmat(T):
    return np.column_stack([T.apply(e) for e in np.eye(3)])

res = {}
for dim in (3, 9, 256, 10):
    x = rng.normal(size=dim)
    ops = {
        "rot": Rotation(37.0, (1.0, 2.0, -0.5)),
        "rot_zero_axis": Rotation(37.0, (0.0, 0.0, 0.0)),
        "scale": Scale(2.5), "trans": Translation((0.3, -1.0, 2.0)),
        "flip0": Flip(0), "flip2": Flip(2),
        "hyp_d0": Hyperplane((1.0, 1.0, 0.0), 0.0), "hyp_d": Hyperplane((0.0, 0.0, 2.0), 2.0),
        "shear": Shear(0.4, -0.2, 0.1, 0.7, -0.3, 0.5),
    }
    res[dim] = {k: rt(v, x) for k, v in ops.items()}
    cas = _CascadeTransformation(list(ops.values()))
    res[dim]["cascade_all"] = rt(cas, x)
print("ROUNDTRIP max|T^-1(T(x))-x| per dim:")
for d, r in res.items():
    print(" dim", d, {k: f"{v:.2e}" for k, v in r.items()})

# composition order: cascade(ops)[x] == opsN(...ops0(x))
x = rng.normal(size=9)
a, b = Rotation(30, (0, 1, 0)), Translation((1, 2, 3))
print("COMPOSE cascade==b(a(x)):", np.allclose(_CascadeTransformation([a, b]).apply(x), b.apply(a.apply(x))),
      " order matters (a∘b != b∘a):", not np.allclose(a.apply(b.apply(x)), b.apply(a.apply(x))))

# orthonormality / determinants
for ang in (0, 37, 90, 180, 359.9, 1e6):
    M = blockmat(Rotation(ang, (1.0, 2.0, -0.5)))
    print(f"ROT angle={ang}: det={np.linalg.det(M):+.12f} ||M^TM-I||={np.max(np.abs(M.T@M-np.eye(3))):.2e}")
for ax in (0, 1, 2):
    print(f"FLIP axis={ax}: det={np.linalg.det(blockmat(Flip(ax))):+.3f}")
Mh = blockmat(Hyperplane((1.0, 2.0, 3.0), 0.0))
print(f"HYPERPLANE d=0: det={np.linalg.det(Mh):+.6f} orthogonal={np.allclose(Mh.T@Mh, np.eye(3))}")

# Flip axis out of range / negative (no validation)
x = np.arange(1.0, 10.0)
for ax in (3, -1, 5):
    try:
        y = Flip(ax).apply(x)
        print(f"FLIP axis={ax}: accepted, flipped indices={list(np.where(y != x)[0])}")
    except Exception as e:
        print(f"FLIP axis={ax}: raised {type(e).__name__}: {e}")

# Hyperplane: docstring says plane ax+by+cz=d; code normalizes n but not d
h = Hyperplane((0.0, 0.0, 2.0), 2.0)
p_on_doc_plane = np.array([5.0, -3.0, 1.0])  # satisfies 2z=2
print("HYPERPLANE normal=(0,0,2),d=2: point on documented plane 2z=2", p_on_doc_plane,
      "-> maps to", h.apply(p_on_doc_plane), "(a reflection must fix it)")
print("   fixed plane actually z =", h.apply(np.array([0.0, 0.0, 2.0])))

# Scale edge cases
for f in (0.0, -1.0, float("nan"), float("inf"), 1e-320, 1e308):
    try:
        s = Scale(f)
        try:
            inv = s.inverse()
            x = np.array([1.0, 2.0, 3.0])
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                print(f"SCALE {f}: accepted; inverse factor={inv.factor}; roundtrip={inv.apply(s.apply(x))}")
        except Exception as e:
            print(f"SCALE {f}: accepted, inverse() raised {type(e).__name__}: {e}")
    except Exception as e:
        print(f"SCALE {f}: rejected {type(e).__name__}")

# Shear singular
s = Shear(shxy=1.0, shyx=1.0)
print("SHEAR det:", np.linalg.det(s._matrix()))
try:
    s.inverse(); print("SHEAR singular inverse: returned")
except Exception as e:
    print("SHEAR singular inverse: raised", type(e).__name__, e)

# Large/small magnitude stability
for mag in (1e-300, 1e-12, 1e12, 1e150):
    x = rng.normal(size=9) * mag
    r = Rotation(37, (1, 2, -0.5))
    rel = np.max(np.abs(r.inverse().apply(r.apply(x)) - x)) / mag
    ratio = np.linalg.norm(r.apply(x)) / np.linalg.norm(x)
    print(f"STABILITY mag={mag:g}: rot roundtrip rel err={rel:.2e}, norm ratio={ratio:.15f}")

# Dimension not divisible by 3: which ops touch the trailing coordinates?
x = np.ones(10)
for name, T in (("rot", Rotation(90, (0, 0, 1))), ("scale", Scale(2.0)), ("trans", Translation((1, 1, 1))),
                ("flip0", Flip(0)), ("hyp", Hyperplane((1, 0, 0), 0)), ("shear", Shear(shxy=1.0))):
    print(f"DIM10 {name}: trailing coord x[9] 1.0 -> {T.apply(x)[9]}")
# Rotation on dim<3
print("DIM2 rotation:", Rotation(90, (0, 0, 1)).apply(np.array([1.0, 2.0])))
