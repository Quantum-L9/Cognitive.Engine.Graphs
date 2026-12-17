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

Regression witnesses for the KGE code-correctness audit (baseline c2093da).

Every test asserts the EXPECTED behaviour and is expected to FAIL on the baseline.
Imports use the real repository paths, so the file runs unmodified in a checkout
(place under tests/unit/ with the conftest fixture, or reuse the repo's _unparked fixture).
"""
import warnings
import numpy as np
import pytest
from engine.config.settings import settings
from engine.kge.beam_search import BeamCandidate, BeamSearchConfig, BeamSearchEngine, PruneStrategy
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.cross_dimensional_ensemble import CrossDimensionalEnsemble, DimensionalScore
from engine.kge.ensemble import (EnsembleController, FusionStrategy, MixtureOfExpertsEnsemble,
    RankAggregationEnsemble, RankAggregationMethod, VariantScore, WeightedDistributionScore)
from engine.kge.parked import ParkedSubsystemError
from engine.kge.pareto_ensemble import ParetoEnsembleController
from engine.kge.transformations import Flip, Hyperplane, Rotation, Scale

TRIPLES = [(f"h{i}", "R", f"t{i}") for i in range(6)]

def _model(dim=6, n=10, seed=3):
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=dim))
    rng = np.random.default_rng(seed)
    m._entity_embeddings = {f"e{i}": rng.normal(size=dim) for i in range(n)}
    return m

# ---- KGE-001 ---------------------------------------------------------------
def test_kge_001_diversity_prunes_duplicate_when_another_kept_candidate_differs():
    eng = BeamSearchEngine(_model(), BeamSearchConfig(diversity_threshold=0.8))
    a = BeamCandidate("a", "scale", {"factor": 0.5}, score=0.9, depth=1)
    b = BeamCandidate("b", "flip", {"axis": 0.0}, score=0.85, depth=1)
    dup = BeamCandidate("dup", "scale", {"factor": 0.5}, score=0.8, depth=1)
    kept = eng._prune_by_diversity([a, b, dup])
    assert [c.transformation_id for c in kept] == ["a", "b"]

# ---- KGE-002 ---------------------------------------------------------------
def test_kge_002_candidate_score_consults_model_triple_scoring(monkeypatch):
    m = _model()
    calls = {"n": 0}
    orig = m._distance
    def spy(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)
    monkeypatch.setattr(m, "_distance", spy)
    BeamSearchEngine(m, BeamSearchConfig())._score_candidate(Scale(factor=1.5))
    assert calls["n"] > 0, "beam score never consults CompoundE3D triple scoring"

# ---- KGE-003 ---------------------------------------------------------------
def test_kge_003_search_on_model_without_embeddings_is_not_a_silent_empty_success():
    eng = BeamSearchEngine(CompoundE3D(CompoundE3DConfig(embedding_dim=6)), BeamSearchConfig(max_depth=1))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            result = eng.search()
        except (ValueError, RuntimeError):
            return
    assert result.get("status") not in (None, "completed") or result["variants"], result.get("status")

# ---- KGE-004 ---------------------------------------------------------------
def test_kge_004_training_is_reproducible_for_identical_inputs():
    out = []
    for _ in range(2):
        m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
        m.train(list(TRIPLES), epochs=2)
        out.append(m._entity_embeddings["h0"].copy())
    assert np.array_equal(out[0], out[1])

# ---- KGE-005 ---------------------------------------------------------------
def test_kge_005_epochs_zero_runs_zero_epochs():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6, max_epochs=7))
    assert m.train(list(TRIPLES), epochs=0)["epochs"] == 0

# ---- KGE-006 ---------------------------------------------------------------
def test_kge_006_training_on_no_triples_does_not_report_a_trained_model():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    result = m.train([], epochs=1)
    assert result["status"] != "completed" and m._trained is False

# ---- KGE-007 ---------------------------------------------------------------
def test_kge_007_exact_triple_scores_one():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    v = np.arange(6, dtype=np.float64)
    m._entity_embeddings = {"h": v.copy(), "t": v.copy()}
    m._relation_embeddings = {"R": np.zeros(6)}
    m._trained = True
    assert m._distance("h", "R", "t") == 0.0
    assert m.score_triple("h", "R", "t") == pytest.approx(1.0)

# ---- KGE-008 ---------------------------------------------------------------
def test_kge_008_empty_candidate_list_ranks_nothing():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    m.train(list(TRIPLES), epochs=1)
    assert m.predict_tail("h0", "R", candidates=[]) == []

# ---- KGE-009 ---------------------------------------------------------------
@pytest.mark.parametrize("dim", [256])
def test_kge_009_reflection_agrees_with_flip_at_contract_dimension(dim):
    x = np.random.default_rng(0).normal(size=dim)
    assert np.allclose(Hyperplane(normal=(1.0, 0.0, 0.0), d=0.0).apply(x), Flip(axis=0).apply(x))

# ---- KGE-010 ---------------------------------------------------------------
def test_kge_010_rotation_of_integer_vector_is_not_truncated():
    out = Rotation(angle=45.0, axis=(0.0, 0.0, 1.0)).apply(np.array([1, 0, 0]))
    assert np.allclose(out, [np.sqrt(0.5), np.sqrt(0.5), 0.0])

# ---- KGE-011 ---------------------------------------------------------------
def test_kge_011_flip_axis_is_validated_on_construction():
    with pytest.raises(ValueError):
        Flip(axis=5)

def test_kge_011_scale_rejects_nan():
    with pytest.raises(ValueError):
        Scale(factor=float("nan"))

def test_kge_011_transformations_round_trip_through_from_dict():
    assert hasattr(Rotation, "from_dict")

# ---- KGE-013 ---------------------------------------------------------------
def test_kge_013_zero_weight_dimension_does_not_move_the_fused_score():
    r = CrossDimensionalEnsemble(2).fuse([DimensionalScore("a", 1.0, 1.0), DimensionalScore("b", 0.0, 0.0)])
    assert r.final_score == pytest.approx(1.0)

# ---- KGE-014 ---------------------------------------------------------------
def test_kge_014_duplicate_dimension_names_are_rejected_or_stay_in_range():
    try:
        r = CrossDimensionalEnsemble(2).fuse([DimensionalScore("a", 1.0, 0.5), DimensionalScore("a", 1.0, 0.5)])
    except ValueError:
        return
    assert 0.0 <= r.pass_2_score <= 1.0

# ---- KGE-016 ---------------------------------------------------------------
def test_kge_016_mixture_of_experts_agrees_with_single_variant_path_for_identical_variants():
    ctrl = EnsembleController()
    one = ctrl.predict([VariantScore("v1", "r", 0.9, 0.5)], strategy=FusionStrategy.MIXTURE_EXPERTS)
    two = ctrl.predict([VariantScore("v1", "r", 0.9, 0.5), VariantScore("v2", "r", 0.9, 0.5)], strategy=FusionStrategy.MIXTURE_EXPERTS)
    assert two.final_score == pytest.approx(one.final_score)

# ---- KGE-017 ---------------------------------------------------------------
@pytest.mark.parametrize("method", [RankAggregationMethod.CONDORCET, RankAggregationMethod.KEMENY])
def test_kge_017_unimplemented_rank_method_is_refused_not_relabelled_borda(method):
    scores = [VariantScore("a", "r", 0.9), VariantScore("b", "r", 0.2), VariantScore("c", "r", 0.4)]
    with pytest.raises(ValueError):
        RankAggregationEnsemble(method).fuse(scores)

# ---- KGE-018 ---------------------------------------------------------------
def test_kge_018_disabled_kge_does_not_put_zero_scores_on_the_pareto_front(monkeypatch):
    ctrl = ParetoEnsembleController()
    monkeypatch.setattr(settings, "kge_enabled", False)
    res = ctrl.predict_pareto([VariantScore("a", "r", 0.9), VariantScore("b", "r", 0.8)])
    assert res.pareto_front == []

# ---- KGE-020 ---------------------------------------------------------------
def test_kge_020_single_variant_decision_is_audited():
    ctrl = EnsembleController()
    ctrl.predict([VariantScore("v1", "r", 0.9)])
    assert len(ctrl.get_audit_log()) == 1

# ---- KGE-021 ---------------------------------------------------------------
def test_kge_021_degenerate_wds_parameters_are_rejected_with_value_error():
    with pytest.raises(ValueError):
        WeightedDistributionScore(weights={"a": 0.0, "b": 0.0}).fuse([VariantScore("a", "r", 0.9), VariantScore("b", "r", 0.1)])

# ---- KGE-022 ---------------------------------------------------------------
def test_kge_022_unknown_candidate_never_scores_high_against_icp():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    m.train(list(TRIPLES), epochs=1)
    m.build_icp_centroid(["h0", "h1"])
    m.calibrate_platt([1.0, 2.0, 3.0, 4.0], [0, 0, 1, 1])
    try:
        s = m.score_against_icp("not_an_entity", "R")
    except (ValueError, KeyError):
        return
    assert s == 0.0

# ---- KGE-023 ---------------------------------------------------------------
def test_kge_023_calibration_rejects_non_finite_distances():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            m.calibrate_platt([0.5, float("inf"), 2.0], [1, 0, 0])
        except ValueError:
            return
    assert np.isfinite(m._platt_alpha) and np.isfinite(m._platt_beta)
    pytest.fail("non-finite validation distance accepted without error")

# ---- KGE-029 ---------------------------------------------------------------
def test_kge_029_training_relations_restrict_what_is_trained():
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6, training_relations=["A"]))
    m.train([("x", "A", "y"), ("x", "B", "z")], epochs=1)
    assert "B" not in m._relation_embeddings

# ---- KGE-030 ---------------------------------------------------------------
def test_kge_030_scoring_mode_is_a_config_field():
    assert CompoundE3DConfig(scoring_mode="head").scoring_mode == "head"

# ---- KGE-031 ---------------------------------------------------------------
def test_kge_031_documented_writeback_exists():
    assert hasattr(CompoundE3D, "write_to_graph")

# ---- KGE-033 ---------------------------------------------------------------
def test_kge_033_reparked_instance_refuses_to_train(monkeypatch):
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    monkeypatch.setattr(settings, "parked_subsystems_enabled", False)
    with pytest.raises(ParkedSubsystemError):
        m.train(list(TRIPLES), epochs=1)

# ---- KGE-037 ---------------------------------------------------------------
def test_kge_037_icp_scoring_does_not_expose_synthetic_entity_to_concurrent_readers(monkeypatch):
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=6))
    m.train(list(TRIPLES), epochs=1)
    m.build_icp_centroid(["h0"])
    seen = {}
    orig = m._distance
    def reentrant(h, r, t):
        seen["keys"] = set(m._entity_embeddings)   # what any other reader observes mid-call
        return orig(h, r, t)
    monkeypatch.setattr(m, "_distance", reentrant)
    m.score_against_icp("h1", "R")
    assert "__ICP_CENTROID__" not in seen["keys"]
