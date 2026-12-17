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

Controls: behaviour the audit verified as CORRECT on the baseline. Expected to PASS."""
import numpy as np
import pytest

from engine.config.schema import KGESpec
from engine.config.settings import settings
from engine.kge.beam_search import BeamSearchConfig, BeamSearchEngine, _CascadeTransformation
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.cross_dimensional_ensemble import CrossDimensionalEnsemble
from engine.kge.pareto_ensemble import ParetoEnsembleController
from engine.kge.parked import ParkedSubsystemError, construct_compound_e3d, is_parked_model, require_unparked
from engine.kge.transformations import Flip, Hyperplane, Rotation, Scale, Shear, Translation


def test_parking_refuses_every_entry_point_by_default(monkeypatch):
    monkeypatch.setattr(settings, "parked_subsystems_enabled", False)
    for build in (lambda: CompoundE3D(CompoundE3DConfig()), lambda: BeamSearchEngine(None, BeamSearchConfig()),
                  ParetoEnsembleController, CrossDimensionalEnsemble, lambda: construct_compound_e3d(KGESpec())):
        with pytest.raises(ParkedSubsystemError):
            build()
    assert is_parked_model("CompoundE3D")

@pytest.mark.parametrize("value", [1, "true", "True", None, 0])
def test_only_literal_true_unparks(monkeypatch, value):
    monkeypatch.setattr(settings, "parked_subsystems_enabled", value)
    with pytest.raises(ParkedSubsystemError):
        require_unparked("CompoundE3D")

@pytest.mark.parametrize("dim", [3, 6, 8, 256])
def test_inverses_compose_to_identity(dim):
    x = np.random.default_rng(1).normal(size=dim)
    ops = [Rotation(37.0, (0.3, 0.5, 0.81)), Scale(1.7), Translation((0.1, -0.2, 0.3)), Flip(1),
           Hyperplane((1.0, 2.0, -1.0), 0.4), Shear(0.2, 0.1, -0.3, 0.05, 0.0, 0.4)]
    for op in ops:
        assert np.allclose(op.inverse().apply(op.apply(x)), x)
    cascade = _CascadeTransformation(ops)
    assert np.allclose(cascade.inverse().apply(cascade.apply(x)), x)

def test_rotation_preserves_block_norms():
    x = np.random.default_rng(2).normal(size=9)
    y = Rotation(73.0, (1.0, 1.0, 0.2)).apply(x)
    assert np.allclose(np.linalg.norm(x.reshape(3, 3), axis=1), np.linalg.norm(y.reshape(3, 3), axis=1))

@pytest.mark.parametrize("dim", [6, 8, 256])
def test_cascade_gradients_match_finite_differences(dim):
    rng = np.random.default_rng(7)
    ops = [Rotation(20.0, (0.3, 0.5, 0.81)), Scale(1.3)]
    x, up = rng.normal(size=dim), rng.normal(size=dim)
    f = lambda o, v: float(np.dot(up, _CascadeTransformation(o).apply(v)))
    gx, (ga, gf) = CompoundE3D._cascade_backward(ops, x, up)
    eps = 1e-6
    num = np.array([(f(ops, x + eps * np.eye(dim)[i]) - f(ops, x - eps * np.eye(dim)[i])) / (2 * eps) for i in range(dim)])
    d = np.degrees(eps)
    na = (f([Rotation(20.0 + d, ops[0].axis), ops[1]], x) - f([Rotation(20.0 - d, ops[0].axis), ops[1]], x)) / (2 * eps)
    nf = (f([ops[0], Scale(1.3 + eps)], x) - f([ops[0], Scale(1.3 - eps)], x)) / (2 * eps)
    assert np.allclose(gx, num, atol=1e-5) and ga == pytest.approx(na, abs=1e-5) and gf == pytest.approx(nf, abs=1e-5)

def test_margin_training_separates_true_from_corrupted_tails(monkeypatch):
    real = np.random.default_rng
    monkeypatch.setattr(np.random, "default_rng", lambda *a, **k: real(1234))
    m = CompoundE3D(CompoundE3DConfig(embedding_dim=16, learning_rate=0.05))
    m.train([(f"h{i}", "R", f"t{i}") for i in range(20)], epochs=200)
    wins = sum(m.score_triple(f"h{i}", "R", f"t{i}") > m.score_triple(f"h{i}", "R", f"t{j}") for i in range(20) for j in range(20) if i != j)
    assert wins / 380 >= 0.90

def test_train_does_not_reorder_caller_list():
    t = [(f"h{i}", "R", f"t{i}") for i in range(30)]; o = list(t)
    CompoundE3D(CompoundE3DConfig(embedding_dim=6)).train(t, epochs=2)
    assert t == o
