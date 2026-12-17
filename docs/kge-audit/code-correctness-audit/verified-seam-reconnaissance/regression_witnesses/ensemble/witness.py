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

Scratch-only witnesses for engine/kge beam search + ensembles (CEG c2093da0).

Run from the repo root (read-only) with:
  cd /home/user/Cognitive.Engine.Graphs && .venv/bin/python -W ignore \
     /tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/ensemble/witness.py
The park is bypassed ONLY in this process by setting the in-memory settings
object; no repo file or config is touched.
"""

from __future__ import annotations

import json
import math
import sys
import warnings

import numpy as np

sys.path.insert(0, ".")
from engine.config import settings as settings_module  # noqa: E402

S = settings_module.settings
object.__setattr__(S, "parked_subsystems_enabled", True)
object.__setattr__(S, "kge_enabled", True)

from engine.kge.beam_search import (  # noqa: E402
    BeamCandidate,
    BeamSearchConfig,
    BeamSearchEngine,
    CascadeVariant,
    PruneStrategy,
    _CascadeTransformation,
)
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig  # noqa: E402
from engine.kge.cross_dimensional_ensemble import CrossDimensionalEnsemble, DimensionalScore  # noqa: E402
from engine.kge.ensemble import (  # noqa: E402
    EnsembleController,
    FusionStrategy,
    MixtureOfExpertsEnsemble,
    RankAggregationEnsemble,
    RankAggregationMethod,
    VariantScore,
    WeightedDistributionScore,
)
from engine.kge.pareto_ensemble import ParetoEnsembleController, _weight_entropy  # noqa: E402
from engine.kge.transformations import Flip, Rotation, Scale  # noqa: E402
from engine.scoring.pareto import ParetoCandidate, compute_pareto_front  # noqa: E402

OUT: dict[str, object] = {}


def rec(key: str, value: object) -> None:
    OUT[key] = value
    print(f"[{key}] {value}")


def model_with(embs: dict[str, np.ndarray]) -> CompoundE3D:
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=next(iter(embs.values())).shape[0]))
    m._entity_embeddings = {k: v.astype(np.float64) for k, v in embs.items()}
    return m


rng = np.random.default_rng(7)
DIM = 6
N = 40
heads = {f"h{i}": rng.normal(size=DIM) for i in range(N)}
TRUE = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0))  # the synthetic relation
tails = {f"t{i}": TRUE.apply(heads[f"h{i}"]) for i in range(N)}
model = model_with({**heads, **tails})

# ---------------- A1: objective rewards identity over the true relation op
eng = BeamSearchEngine(model, BeamSearchConfig())
ids = list(heads)
s_identity = eng._score_candidate(_CascadeTransformation([]), ids)
s_true = eng._score_candidate(TRUE, ids)
s_flipflip = eng._score_candidate(_CascadeTransformation([Flip(0), Flip(0)]), ids)
rec("A1_identity_score", s_identity)
rec("A1_true_relation_op_score", s_true)
rec("A1_flip_flip_noop_score", s_flipflip)


# ---------------- A2: MRR of each depth-1 grid op vs its objective score
def mrr(tx) -> float:
    tail_ids = list(tails)
    tail_mat = np.stack([tails[t] for t in tail_ids])
    rr = []
    for i, h in enumerate(ids):
        pred = tx.apply(heads[h])
        d = np.linalg.norm(tail_mat - pred, axis=1)
        rank = 1 + int(np.sum(d < d[i]))
        rr.append(1.0 / rank)
    return float(np.mean(rr))


root = BeamCandidate("root", "identity", {}, 1.0, 0)
eng2 = BeamSearchEngine(model, BeamSearchConfig())
succ = eng2._generate_successors(root)
rows = []
for c in succ:
    tx = eng2._composed_transformation(c)
    rows.append((c.transformation_type, c.params, c.score, mrr(tx)))
scores = np.array([r[2] for r in rows])
mrrs = np.array([r[3] for r in rows])
best_obj = max(rows, key=lambda r: r[2])
best_mrr = max(rows, key=lambda r: r[3])
rec("A2_n_depth1_candidates", len(rows))
rec("A2_identity_baseline_mrr", mrr(_CascadeTransformation([])))
rec("A2_true_op_mrr", mrr(TRUE))
rec("A2_objective_best", {"type": best_obj[0], "params": best_obj[1], "score": best_obj[2], "mrr": best_obj[3]})
rec("A2_mrr_best", {"type": best_mrr[0], "params": best_mrr[1], "score": best_mrr[2], "mrr": best_mrr[3]})
rec("A2_spearman_objective_vs_mrr", float(np.corrcoef(np.argsort(np.argsort(scores)), np.argsort(np.argsort(mrrs)))[0, 1]))

# ---------------- A3: full search -> what the beam keeps at depth 2/3
eng3 = BeamSearchEngine(model, BeamSearchConfig(beam_width=5, max_depth=3))
res = eng3.search()
for d in (1, 2, 3):
    top = res["depth_levels"][d][:3]
    rec(f"A3_depth{d}_top3", [(round(c["score"], 4), [o["type"] for o in c["chain"]], [o["params"] for o in c["chain"]]) for c in top])
final_top = res["variants"][0]
ft = eng3._composed_transformation(
    BeamCandidate("x", final_top["type"], final_top["params"], final_top["score"], 3,
                  chain=[(o["type"], o["params"]) for o in final_top["chain"]])
)
rec("A3_final_top_variant_mrr", mrr(ft))
rec("A3_final_top_is_noop", bool(np.allclose(ft.apply(heads["h0"]), heads["h0"])))
rec("A3_result_keys", sorted(res.keys()))

# ---------------- A4: termination / edge cases
for bw, md in ((0, 3), (1, 3), (-1, 1), (10, 0), (10, -2)):
    e = BeamSearchEngine(model, BeamSearchConfig(beam_width=bw, max_depth=md))
    r = e.search()
    rec(f"A4_bw{bw}_md{md}", {"n_variants": len(r["variants"]), "status": r.get("status"),
                             "variant_types": [v["type"] for v in r["variants"]][:3],
                             "audit": [(a["depth"], a["after_pruning"], a["beam_size"]) for a in r["audit_trail"]]})
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    empty = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    e = BeamSearchEngine(empty, BeamSearchConfig())
    r = e.search()
    rec("A4_no_embeddings", {"n_variants": len(r["variants"]), "status": r.get("status"),
                            "n_pruned": len(r["pruned"]),
                            "distinct_scores": sorted({round(p["score"], 6) for p in r["pruned"]}),
                            "warnings": len(w)})

# A5: validator that raises: scored path swallows, prune path propagates
def boom(_tx):
    raise RuntimeError("validator boom")

e = BeamSearchEngine(model, BeamSearchConfig(constraint_validators=[boom], max_depth=1))
try:
    e.search()
    rec("A5_raising_validator", "no exception")
except RuntimeError as exc:
    rec("A5_raising_validator", f"propagated RuntimeError: {exc}")

# A6: _stopping_criterion is self-consistent but never called by search()
cv = [CascadeVariant(["Scaling"], [], 0.5, 10), CascadeVariant([], [], 0.49, 2)]
rec("A6_stopping_criterion_value", e._stopping_criterion(cv))

# A7: CompoundE3D operators untouched by search (selection discarded)
m2 = model_with({**heads, **tails})
m2._head_ops["r"] = [Rotation(0.0), Scale(1.0)]
before = [op.to_dict() for op in m2._head_ops["r"]]
BeamSearchEngine(m2, BeamSearchConfig(max_depth=2)).search()
rec("A7_head_ops_unchanged_after_search", before == [op.to_dict() for op in m2._head_ops["r"]])

# A8: kge disabled -> typed skip
object.__setattr__(S, "kge_enabled", False)
rec("A8_kge_disabled_search", BeamSearchEngine(model, BeamSearchConfig()).search())
ctrl = EnsembleController()
rd = ctrl.predict([VariantScore("a", "x", 0.9), VariantScore("b", "x", 0.8)])
rec("A8_kge_disabled_predict", {"final": rd.final_score, "strategy": rd.fusion_strategy})
pr = ParetoEnsembleController().predict_pareto([VariantScore("a", "x", 0.9), VariantScore("b", "x", 0.8)])
rec("D3_pareto_with_kge_disabled", {"n_all": len(pr.all_results), "n_front": len(pr.pareto_front),
                                    "strategies": [r.fusion_strategy for r in pr.pareto_front],
                                    "accuracy_pick": pr.select_by_priority("accuracy").final_score})
object.__setattr__(S, "kge_enabled", True)

# ---------------- B: ensembles
moe = MixtureOfExpertsEnsemble(num_experts=99)
r = moe.fuse([VariantScore("a", "x", 1.0, 0.5), VariantScore("b", "x", 1.0, 0.5)])
rec("B1_moe_all_scores_1_conf_0.5_final", r.final_score)
r = moe.fuse([VariantScore("a", "x", 1.0, 1.0), VariantScore("b", "x", 0.0, 1.0)])
rec("B2_moe_gate_weights_extreme_experts", r.weights)
r = moe.fuse([VariantScore("a", "x", 0.9, 1.0), VariantScore("b", "x", 0.9, 0.0)])
rec("B3_moe_zero_conf_expert_weight", r.weights)

wds = WeightedDistributionScore()
r = wds.fuse([VariantScore("a", "x", 0.9, 1.0), VariantScore("b", "x", 0.1, 0.0)])
rec("B4_wds_zero_conf_expert_excluded", {"final": r.final_score, "reported_weights": r.weights})
r = wds.fuse([VariantScore("a", "x", 0.9, 0.0), VariantScore("b", "x", 0.1, 0.0)])
rec("B5_wds_all_conf_zero_fallback_mean", r.final_score)
try:
    WeightedDistributionScore(weights={"a": 0.0, "b": 0.0}).fuse([VariantScore("a", "x", 0.9), VariantScore("b", "x", 0.1)])
    rec("B6_wds_zero_weights", "no exception")
except ZeroDivisionError as exc:
    rec("B6_wds_zero_weights", f"ZeroDivisionError: {exc}")
r = WeightedDistributionScore(weights={"a": 2.0, "b": -1.0}).fuse([VariantScore("a", "x", 0.2), VariantScore("b", "x", 0.9)])
rec("B7_wds_negative_weight_final", r.final_score)
r = WeightedDistributionScore(weights={"a": 10.0}).fuse([VariantScore("a", "x", 0.0), VariantScore("b", "x", 1.0)])
rec("B8_wds_partial_weights_mixed_scale", {"final": r.final_score, "weights": r.weights})
r = WeightedDistributionScore().fuse([VariantScore("a", "x", 0.0), VariantScore("a", "x", 1.0), VariantScore("b", "x", 1.0)])
rec("B9_wds_duplicate_id", {"final": r.final_score, "weights": r.weights, "weights_sum": sum(r.weights.values())})

# temperature 0 through controller -> silent fallback_mean
ctrl = EnsembleController()
ctrl.strategies[FusionStrategy.WEIGHTED_MEAN] = WeightedDistributionScore(temperature=0.0)
r = ctrl.predict([VariantScore("a", "x", 0.9, 0.9), VariantScore("b", "x", 0.1, 0.9)])
rec("B10_controller_fusion_error", {"final": r.final_score, "strategy": r.fusion_strategy, "expl": r.explanation, "audit_len": len(ctrl.audit_log)})

# Borda ties and unimplemented methods
r1 = RankAggregationEnsemble().fuse([VariantScore("a", "x", 0.5), VariantScore("b", "x", 0.5), VariantScore("c", "x", 0.1)])
r2 = RankAggregationEnsemble().fuse([VariantScore("b", "x", 0.5), VariantScore("a", "x", 0.5), VariantScore("c", "x", 0.1)])
rec("B11_borda_tie_final_equal", (r1.final_score, r2.final_score))
rec("B11_borda_tie_weights_order_dependent", (r1.weights, r2.weights))
sc = [VariantScore("a", "x", 0.9), VariantScore("b", "x", 0.3), VariantScore("c", "x", 0.1)]
rec("B12_condorcet_kemeny_equal_borda",
    [RankAggregationEnsemble(m).fuse(sc).final_score for m in RankAggregationMethod])
rec("B12_borda_vs_mean", (RankAggregationEnsemble().fuse(sc).final_score, float(np.mean([s.score for s in sc]))))
rec("B13_rrf_standalone", RankAggregationEnsemble()._rrf_score([["e1", "e2"], ["e2", "e1"], ["e2", "e3"]]))

ctrl = EnsembleController()
r = ctrl.predict([VariantScore("a", "x", 0.9, 0.1), VariantScore("b", "x", 0.2, 0.1)])
rec("B14_all_below_conf_threshold_uses_all", {"final": r.final_score, "strategy": r.fusion_strategy})
r = ctrl.predict([VariantScore("a", "x", 0.9, 0.9), VariantScore("b", "x", 0.2, 0.1)])
rec("B15_low_conf_variant_filtered_single_identity", {"final": r.final_score, "strategy": r.fusion_strategy})
for bad in ("median", "max", "nope"):
    try:
        EnsembleController().predict(sc, strategy=bad)  # type: ignore[arg-type]
        rec(f"B16_strategy_{bad}", "accepted")
    except ValueError as exc:
        rec(f"B16_strategy_{bad}", f"ValueError: {exc}")

# ---------------- C: cross-dimensional
cde = CrossDimensionalEnsemble(propagation_depth=2)
ra = cde.fuse([DimensionalScore("good", 0.9, 1.0), DimensionalScore("disabled", 0.0, 0.0)])
rec("C1_weight0_dimension_affects_final", {"pass1": ra.pass_1_score, "final": ra.final_score, "contrib": ra.contributions})
rb = cde.fuse([DimensionalScore("good", 0.9, 1.0), DimensionalScore("disabled", 0.0, 0.0)],
              {"domain_id": "x", "active_dimensions": ["good"], "match_direction": "a"})
rec("C2_query_context_ignored", ra.final_score == rb.final_score)
rw1 = cde.fuse([DimensionalScore("a", 0.9, 0.9), DimensionalScore("b", 0.1, 0.1)])
rw2 = cde.fuse([DimensionalScore("a", 0.9, 0.1), DimensionalScore("b", 0.1, 0.9)])
rec("C3_opposite_weights_final", (rw1.pass_1_score, rw1.final_score, rw2.pass_1_score, rw2.final_score))
rd = cde.fuse([DimensionalScore("a", 1.0, 1.0), DimensionalScore("a", 1.0, 1.0), DimensionalScore("b", 0.0, 1.0)])
rec("C4_duplicate_dimension_names", {"pass1": rd.pass_1_score, "pass2_raw": rd.pass_2_score, "final": rd.final_score, "contrib": rd.contributions})
re_ = cde.fuse([DimensionalScore("a", 5.0, 1.0), DimensionalScore("b", -3.0, 1.0)])
rec("C5_out_of_range_scores_accepted", {"pass1": re_.pass_1_score, "final": re_.final_score, "conf": re_.confidence})
rn = cde.fuse([DimensionalScore("a", 0.9, 1.0), DimensionalScore("b", 0.1, -0.999)])
rec("C6_near_zero_total_weight", {"pass1": rn.pass_1_score, "final": rn.final_score})
rem = cde.fuse([])
rec("C7_empty", rem)
r1d = CrossDimensionalEnsemble(propagation_depth=1).fuse([DimensionalScore("a", 0.9, 0.5), DimensionalScore("b", 0.1, 0.5)])
rec("C8_depth1_pass2_equals_pass1", (r1d.pass_1_score, r1d.pass_2_score, r1d.iteration_count))
for bad in (0, 6):
    try:
        CrossDimensionalEnsemble(propagation_depth=bad)
        rec(f"C9_depth_{bad}", "accepted")
    except ValueError:
        rec(f"C9_depth_{bad}", "ValueError")

# ---------------- D: Pareto ensemble
pc = ParetoEnsembleController()
p = pc.predict_pareto([VariantScore("a", "x", 0.9, 0.9), VariantScore("b", "x", 0.4, 0.8), VariantScore("c", "x", 0.2, 0.7)])
objs = [(r.fusion_strategy, round(r.final_score, 4), round(min(v.confidence for v in r.component_scores), 4), round(_weight_entropy(r), 4)) for r in p.all_results]
rec("D1_pareto_objectives", objs)
rec("D1_front", [r.fusion_strategy for r in p.pareto_front])
cands = [ParetoCandidate(candidate_id=r.fusion_strategy, dimension_scores={"final_score": o[1], "min_confidence": o[2], "weight_entropy": o[3]}) for r, o in zip(p.all_results, objs)]
shared = compute_pareto_front(cands, None, dimension_names=["final_score", "min_confidence", "weight_entropy"])
rec("D2_shared_kernel_front_same", sorted(c.candidate_id for c in shared.non_dominated) == sorted(r.fusion_strategy for r in p.pareto_front))
# fallback-mean result enters the front as if a real strategy
pc2 = ParetoEnsembleController()
pc2.strategies[FusionStrategy.MIXTURE_EXPERTS] = WeightedDistributionScore(temperature=0.0)
p2 = pc2.predict_pareto([VariantScore("a", "x", 0.9, 0.9), VariantScore("b", "x", 0.4, 0.8)])
rec("D4_fallback_in_pareto", [(r.fusion_strategy, round(r.final_score, 4)) for r in p2.all_results])
p3 = pc.predict_pareto([VariantScore("a", "x", 0.9, 0.9)])
rec("D5_single_variant_pareto", {"n_all": len(p3.all_results), "front": [r.fusion_strategy for r in p3.pareto_front]})

# Platt calibration: scipy import + optimizer-failure handling
for label, d, y in (("D6_platt_nan_input", [float("nan"), 1.0, 2.0], [1, 0, 0]), ("D7_platt_separable", [0.1, 0.2, 5.0, 6.0], [1, 1, 0, 0])):
    cm = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    try:
        cm.calibrate_platt(d, y)
        rec(label, {"alpha": cm._platt_alpha, "beta": cm._platt_beta})
    except Exception as exc:  # witness only
        rec(label, f"{type(exc).__name__}: {exc}")

with open("/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/ensemble/witness_output.json", "w") as fh:
    json.dump(OUT, fh, indent=1, default=str)
