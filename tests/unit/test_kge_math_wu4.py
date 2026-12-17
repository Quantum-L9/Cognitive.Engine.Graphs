"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, math]
owner: engine-team
status: active
--- /L9_META ---

KGE math repairs, closure condition 4 of CEG-KGE-UNPARK (work unit WU-4).

- MATH-12: Hyperplane reflects through the documented plane a*x + b*y + c*z = d.
- MATH-06: negatives are two-sided and filtered (never a known positive).
- MATH-07: score_triple's documented range is the range it returns.
"""

from __future__ import annotations

import math
from unittest.mock import patch

import numpy as np
import pytest

from engine.config.settings import settings
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.transformations import Hyperplane


@pytest.fixture(autouse=True)
def _unparked(monkeypatch: pytest.MonkeyPatch) -> None:
    """CEG-KGE-PARK: prove the parked mechanism under an explicit un-park."""
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)


def _model(dim: int = 6) -> CompoundE3D:
    return CompoundE3D(CompoundE3DConfig(embedding_dim=dim, max_epochs=1))


# --- MATH-12 -------------------------------------------------------------------


@pytest.mark.unit
class TestHyperplaneDocumentedPlane:
    def test_point_on_documented_plane_is_fixed_for_non_unit_normal(self) -> None:
        """(5, -3, 1) lies on 2z = 2; the audit saw it moved to (5, -3, 3)."""
        hp = Hyperplane(normal=(0.0, 0.0, 2.0), d=2.0)
        np.testing.assert_allclose(hp.apply(np.array([5.0, -3.0, 1.0])), [5.0, -3.0, 1.0], atol=1e-12)

    def test_reflection_through_documented_plane(self) -> None:
        """The origin reflects through z = 1 to (0, 0, 2)."""
        hp = Hyperplane(normal=(0.0, 0.0, 2.0), d=2.0)
        np.testing.assert_allclose(hp.apply(np.zeros(3)), [0.0, 0.0, 2.0], atol=1e-12)

    def test_scaled_normal_and_offset_give_the_same_plane(self) -> None:
        """(n, d) and (k*n, k*d) name one plane, so they reflect identically."""
        v = np.array([0.3, -1.2, 2.5, 4.0, 0.1, -0.7])
        a = Hyperplane(normal=(1.0, 1.0, 1.0), d=0.5).apply(v)
        b = Hyperplane(normal=(3.0, 3.0, 3.0), d=1.5).apply(v)
        np.testing.assert_allclose(a, b, atol=1e-12)

    def test_still_self_inverse_with_offset(self) -> None:
        hp = Hyperplane(normal=(1.0, 1.0, 1.0), d=-1.0)
        v = np.array([1.0, 2.0, 3.0])
        np.testing.assert_allclose(hp.apply(hp.apply(v)), v, atol=1e-12)


# --- MATH-06 -------------------------------------------------------------------

_ENTITIES = [f"e{i}" for i in range(8)]


@pytest.mark.unit
class TestFilteredTwoSidedNegatives:
    def test_negative_is_never_a_known_positive_or_the_original(self) -> None:
        known = {("e0", "R", f"e{j}") for j in range(1, 6)} | {(f"e{j}", "R", "e1") for j in range(2, 5)}
        rng = np.random.default_rng(7)
        for _ in range(500):
            neg = CompoundE3D._corrupt(("e0", "R", "e1"), entities=_ENTITIES, known=known, rng=rng)
            assert neg is not None
            neg_h, neg_t = neg
            assert (neg_h, neg_t) != ("e0", "e1")
            assert (neg_h, "R", neg_t) not in known
            assert neg_h == "e0" or neg_t == "e1"  # exactly one side is corrupted

    def test_both_sides_are_corrupted(self) -> None:
        rng = np.random.default_rng(11)
        sides = set()
        for _ in range(200):
            neg = CompoundE3D._corrupt(("e0", "R", "e1"), entities=_ENTITIES, known={("e0", "R", "e1")}, rng=rng)
            assert neg is not None
            sides.add("head" if neg[0] != "e0" else "tail")
        assert sides == {"head", "tail"}

    def test_dense_side_falls_back_to_the_other_side(self) -> None:
        """Every tail corruption is a known positive, so only the head is corrupted."""
        known = {("e0", "R", e) for e in _ENTITIES}
        rng = np.random.default_rng(3)
        for _ in range(100):
            neg = CompoundE3D._corrupt(("e0", "R", "e1"), entities=_ENTITIES, known=known, rng=rng)
            assert neg is not None
            assert neg[1] == "e1"
            assert neg[0] != "e0"

    def test_no_valid_corruption_returns_none(self) -> None:
        ents = ["a", "b"]
        known = {(h, "R", t) for h in ents for t in ents}
        rng = np.random.default_rng(0)
        assert CompoundE3D._corrupt(("a", "R", "b"), entities=ents, known=known, rng=rng) is None

    def test_training_never_uses_a_known_positive_as_negative(self) -> None:
        """Spy on the SGD step during training: no negative is a training triple."""
        triples = [(f"h{i}", "R", f"t{j}") for i in range(4) for j in range(4) if (i + j) % 2 == 0]
        known = set(triples)
        model = _model()
        seen: list[tuple[str, str, str]] = []
        original = model._margin_sgd_step

        def spy(triple: tuple[str, str, str], *, neg_head: str, neg_tail: str) -> None:
            seen.append((neg_head, triple[1], neg_tail))
            original(triple, neg_head=neg_head, neg_tail=neg_tail)

        with patch("engine.kge.compound_e3d.settings") as s, patch.object(model, "_margin_sgd_step", spy):
            s.kge_enabled = True
            model.train(triples, epochs=5)
        assert seen
        assert not any(neg in known for neg in seen)


@pytest.mark.unit
class TestGeneralisedStep:
    """The step for a corrupted head is the gradient of the margin loss."""

    @staticmethod
    def _loss(model: CompoundE3D, triple: tuple[str, str, str], neg: tuple[str, str]) -> float:
        h, r, t = triple
        return model.config.margin + model._distance(h, r, t) - model._distance(neg[0], r, neg[1])

    def test_transe_step_follows_finite_difference_gradient(self) -> None:
        rng = np.random.default_rng(5)
        model = _model()
        for e in ("h", "t", "x"):
            model._entity_embeddings[e] = rng.normal(size=6)
        model._relation_embeddings["R"] = rng.normal(size=6)
        model._trained = True
        lr = model.config.learning_rate
        before = {k: v.copy() for k, v in model._entity_embeddings.items()}
        r_before = model._relation_embeddings["R"].copy()

        eps = 1e-6
        expected: dict[str, np.ndarray] = {}
        for eid in ("h", "t", "x"):
            grad = np.zeros(6)
            for k in range(6):
                for sign in (1, -1):
                    model._entity_embeddings[eid] = before[eid].copy()
                    model._entity_embeddings[eid][k] += sign * eps
                    grad[k] += sign * self._loss(model, ("h", "R", "t"), ("x", "t"))
                model._entity_embeddings[eid] = before[eid].copy()
            expected[eid] = before[eid] - lr * grad / (2 * eps)

        model._margin_sgd_step(("h", "R", "t"), neg_head="x", neg_tail="t")
        for eid in ("h", "t", "x"):
            np.testing.assert_allclose(model._entity_embeddings[eid], expected[eid], atol=1e-6)
        assert not np.allclose(model._relation_embeddings["R"], r_before)

    def test_tail_corruption_matches_the_previous_tail_only_update(self) -> None:
        """neg_head == head reproduces h -= lr*(g - g'), t += lr*g, t' -= lr*g'."""
        rng = np.random.default_rng(9)
        model = _model()
        for e in ("h", "t", "y"):
            model._entity_embeddings[e] = rng.normal(size=6)
        model._relation_embeddings["R"] = rng.normal(size=6)
        h = model._entity_embeddings["h"].copy()
        r = model._relation_embeddings["R"].copy()
        t = model._entity_embeddings["t"].copy()
        y = model._entity_embeddings["y"].copy()
        lr = model.config.learning_rate
        g = (h + r - t) / np.linalg.norm(h + r - t)
        g2 = (h + r - y) / np.linalg.norm(h + r - y)
        model._margin_sgd_step(("h", "R", "t"), neg_head="h", neg_tail="y")
        np.testing.assert_allclose(model._entity_embeddings["h"], h - lr * (g - g2), atol=1e-12)
        np.testing.assert_allclose(model._entity_embeddings["t"], t + lr * g, atol=1e-12)
        np.testing.assert_allclose(model._entity_embeddings["y"], y - lr * g2, atol=1e-12)
        np.testing.assert_allclose(model._relation_embeddings["R"], r - lr * (g - g2), atol=1e-12)


# --- MATH-07 -------------------------------------------------------------------


@pytest.mark.unit
class TestScoreTripleRange:
    def test_score_never_exceeds_sigmoid_margin(self) -> None:
        model = _model()
        with patch("engine.kge.compound_e3d.settings") as s:
            s.kge_enabled = True
            model.train([("a", "R", "b"), ("b", "R", "c"), ("c", "R", "a")], epochs=3)
        bound = 1.0 / (1.0 + math.exp(-model.config.margin))
        for h in "abc":
            for t in "abc":
                assert 0.0 < model.score_triple(h, "R", t) <= bound + 1e-12

    def test_docstring_states_the_returned_range(self) -> None:
        doc = CompoundE3D.score_triple.__doc__ or ""
        assert "sigmoid(margin)" in doc
        assert "not ``[0, 1]``" in doc
