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

MATH witness 3: scoring contract, determinism, config usage, edge inputs, learning control."""
import math
import sys

sys.path.insert(0, "/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/math/scripts")
from _unpark import unpark

unpark()
import numpy as np

import engine.kge.compound_e3d as ce
from engine.config import settings as sm
from engine.config.schema import KGESpec
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig

_real_rng = np.random.default_rng
def seeded(seed):
    class P:  # patch only the module-level np used by compound_e3d.train
        def __getattr__(self, k): return getattr(np, k)
    p = P(); p.random = type("R", (), {"default_rng": staticmethod(lambda *a, **k: _real_rng(seed))})()
    return p

def train(cfg, triples, seed=None, epochs=None):
    m = CompoundE3D(cfg)
    if seed is not None:
        orig = ce.np; ce.np = seeded(seed)
        try: info = m.train(triples, epochs=epochs)
        finally: ce.np = orig
    else:
        info = m.train(triples, epochs=epochs)
    return m, info

def emb_vec(m): return np.concatenate([m._entity_embeddings[k] for k in sorted(m._entity_embeddings)])

# --- synthetic graph: 3 clusters x 8 entities; r maps cluster c -> cluster c+1 (any member) ---
C, K = 3, 8
ents = [f"c{c}_{i}" for c in range(C) for i in range(K)]
allt = [(f"c{c}_{i}", "r", f"c{(c+1)%C}_{j}") for c in range(C) for i in range(K) for j in range(K)]
gen = _real_rng(0); idx = gen.permutation(len(allt))
test = [allt[i] for i in idx[:40]]; trainset = [allt[i] for i in idx[40:]]
known = {}
for h, r, t in allt: known.setdefault((h, r), set()).add(t)

def evaluate(m, triples):
    rr, h1, h10 = [], 0, 0
    for h, r, t in triples:
        d_true = m._distance(h, r, t)
        rank = 1 + sum(1 for e in ents if e not in known[(h, r)] and m._distance(h, r, e) < d_true)
        rr.append(1 / rank); h1 += rank <= 1; h10 += rank <= 10
    n = len(triples)
    return dict(MRR=round(float(np.mean(rr)), 4), H1=round(h1 / n, 3), H10=round(h10 / n, 3))
# random-rank expectation for filtered ranking: candidates = 24 - 8 known + 1 = 17
print("RANDOM baseline expected filtered MRR ≈", round(float(np.mean([1/k for k in range(1, 18)])), 4), "H10≈", round(10/17, 3))

for seed in (1, 2, 3):
    base, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.0, margin=1.0), trainset, seed=seed, epochs=1)
    m, info = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05, margin=1.0), trainset, seed=seed, epochs=100)
    print(f"LEARN seed={seed}: untrained(lr=0) train={evaluate(base, trainset)} heldout={evaluate(base, test)}")
    print(f"LEARN seed={seed}:   trained          train={evaluate(m, trainset)} heldout={evaluate(m, test)} final_loss={info['final_loss']:.4f}")

# --- determinism ---
a, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05), trainset, seed=None, epochs=3)
b, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05), trainset, seed=None, epochs=3)
print("DETERMINISM unseeded two runs identical:", np.array_equal(emb_vec(a), emb_vec(b)))
a, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05), trainset, seed=9, epochs=3)
b, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05), trainset, seed=9, epochs=3)
print("DETERMINISM seeded (patched rng) two runs identical:", np.array_equal(emb_vec(a), emb_vec(b)),
      "| score_triple equal:", a.score_triple(*trainset[0]) == b.score_triple(*trainset[0]))
print("DETERMINISM CompoundE3DConfig has a seed field:", "seed" in CompoundE3DConfig.__dataclass_fields__)

# --- unused config params: identical result under same seed ---
ref, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05), trainset, seed=5, epochs=3)
for name, val in (("regularization", 10.0), ("batch_size", 1), ("negative_sample_size", 1000), ("training_relations", ["other"])):
    cfg = CompoundE3DConfig(embedding_dim=12, learning_rate=0.05); setattr(cfg, name, val)
    m, _ = train(cfg, trainset, seed=5, epochs=3)
    print(f"CONFIG {name}={val!r}: result identical to default -> {np.array_equal(emb_vec(m), emb_vec(ref))}")
for name, val in (("learning_rate", 0.01), ("margin", 3.0)):
    cfg = CompoundE3DConfig(embedding_dim=12, learning_rate=0.05); setattr(cfg, name, val)
    m, _ = train(cfg, trainset, seed=5, epochs=3)
    print(f"CONFIG {name}={val!r}: result identical to default -> {np.array_equal(emb_vec(m), emb_vec(ref))}")
cfg = CompoundE3DConfig.from_kge_spec(KGESpec(embeddingdim=30, trainingrelations=["x"]))
print("CONFIG from_kge_spec:", {k: getattr(cfg, k) for k in ("embedding_dim", "learning_rate", "margin", "max_epochs", "training_relations")})
m, info = train(cfg, [("a", "not_x", "b")], seed=1, epochs=2)
print("CONFIG training_relations=['x'] but trained relation 'not_x':", info["status"], "relations:", list(m._relation_embeddings))

# --- epochs handling ---
m, info = train(CompoundE3DConfig(embedding_dim=6, max_epochs=7), [("a", "r", "b")], seed=1, epochs=0)
print("EPOCHS epochs=0 requested ->", info["epochs"], "epochs run")
m, info = train(CompoundE3DConfig(embedding_dim=6), [("a", "r", "b")], seed=1, epochs=-3)
print("EPOCHS epochs=-3 requested ->", info)

# --- empty / invalid input ---
m, info = train(CompoundE3DConfig(embedding_dim=6), [], seed=1, epochs=5)
print("EMPTY triples ->", info, "| _trained:", m._trained)
for dim in (0, -3):
    try:
        m, info = train(CompoundE3DConfig(embedding_dim=dim), [("a", "r", "b")], seed=1, epochs=1); print(f"DIM {dim} ->", info)
    except Exception as e:
        print(f"DIM {dim} -> raised {type(e).__name__}: {e}")
for dim in (2, 4, 10):
    m, info = train(CompoundE3DConfig(embedding_dim=dim), [("a", "r", "b")], seed=1, epochs=1)
    print(f"DIM {dim} (not %3) -> {info['status']} (no validation)")
try:
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6)); print("BAD triple ->", m.train([("a", "r")], epochs=1))
except Exception as e:
    print("BAD triple shape -> raised", type(e).__name__)
object.__setattr__(sm.settings, "kge_enabled", False)
m = CompoundE3D(CompoundE3DConfig(embedding_dim=6)); print("KGE_DISABLED ->", m.train([("a", "r", "b")]))
object.__setattr__(sm.settings, "kge_enabled", True)

# --- negative sampling: unfiltered, tail-only ---
m = CompoundE3D(CompoundE3DConfig(embedding_dim=6, learning_rate=0.0))
calls = []
orig = m._margin_sgd_step
seen_neg = []
orig_dist = m._distance
def spy(h, r, t):
    seen_neg.append((h, r, t)); return orig_dist(h, r, t)
m._distance = spy
ce.np = seeded(3)
try: m.train(trainset, epochs=5)
finally: ce.np = np
negs = seen_neg[1::2]; poss = seen_neg[0::2]
false_neg = sum(1 for (h, r, t) in negs if t in known[(h, r)])
heads_changed = sum(1 for (p, n) in zip(poss, negs) if p[0] != n[0])
print(f"NEGSAMPLE: {len(negs)} negatives, {false_neg} are true triples ({false_neg/len(negs):.1%}), head ever corrupted: {heads_changed>0}")

# --- scoring contract ---
m, _ = train(CompoundE3DConfig(embedding_dim=12, learning_rate=0.05, margin=1.0), trainset, seed=1, epochs=50)
h, r, t = trainset[0]
s_true = m.score_triple(h, r, t); s_far = m.score_triple(h, r, "c%d_0" % ((int(h[1]) + 2) % 3))
print(f"SCORE direction: true={s_true:.4f} wrong-cluster={s_far:.4f} (higher=better: {s_true > s_far})")
m._entity_embeddings["X"] = m._head_ops[r][1].apply(m._head_ops[r][0].apply(m._entity_embeddings[h])) + m._relation_embeddings[r]
print(f"SCORE at distance 0: {m.score_triple(h, r, 'X'):.4f} (docstring: [0,1], 1=best); sup = 1/(1+e^-margin) = {1/(1+math.exp(-1)):.4f}")
m.config.margin = 50.0
print(f"SCORE margin=50, d=0: {m.score_triple(h, r, 'X'):.6f}; d=5: computed {1/(1+math.exp(5-50)):.6f}")
m.config.margin = 1.0
print("SCORE unknown tail ->", m.score_triple(h, r, "nope"), "| unknown relation ->", m.score_triple(h, "zz", t))
print("SCORE untrained ->", CompoundE3D(CompoundE3DConfig(embedding_dim=6)).score_triple("a", "r", "b"))
print("PREDICT candidates=[] -> returns", len(m.predict_tail(h, r, candidates=[], top_k=100)), "results (all entities)")
print("CONFIG has scoring_mode field:", "scoring_mode" in CompoundE3DConfig.__dataclass_fields__, "| any non-empty tail cascade:", any(m._tail_ops.values()))
m.build_icp_centroid([t])
print(f"ICP Platt uncalibrated: score_against_icp(head) = {m.score_against_icp(h, r):.4f} (alpha=1,beta=0 => <=0.5 always)")
