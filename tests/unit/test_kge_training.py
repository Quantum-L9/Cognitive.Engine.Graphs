"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge]
owner: engine-team
status: active
--- /L9_META ---

U3a: CompoundE3D training soundness (KGE code-correctness audit).

KGE-004 determinism, KGE-005/006 refusals, KGE-029 config wiring, KGE-030
scoring mode, KGE-033 call-time refusal, KGE-036 / NF-05 filtered
type-compatible negatives, NF-07 divergence, MATH-10 dimension bound.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from engine.config.schema import KGESpec
from engine.config.settings import settings
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.errors import KGEConfigurationError, KGEDisabledError
from engine.kge.parked import ParkedSubsystemError

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
TRIPLES = [(f"h{i}", "R", f"t{i % 7}") for i in range(30)] + [(f"t{i}", "S", f"h{(i * 3) % 30}") for i in range(7)]


@pytest.fixture(autouse=True)
def _enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "kge_enabled", True)
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)


def _model(**overrides: object) -> CompoundE3D:
    params: dict[str, object] = {"embedding_dim": 6, "learning_rate": 0.05, "margin": 1.0, "max_epochs": 3}
    params.update(overrides)
    return CompoundE3D(CompoundE3DConfig(**params))  # type: ignore[arg-type]


def _parameters(model: CompoundE3D) -> list[float]:
    values: list[float] = []
    for table in (model._entity_embeddings, model._relation_embeddings):
        for key in sorted(table):
            values.extend(table[key].tolist())
    for key in sorted(model._head_ops):
        values.extend(float(v) for op in model._head_ops[key] for v in op.to_dict().values() if isinstance(v, float))
    return values


@pytest.mark.finding("KGE-004")
class TestDeterminism:
    def test_same_seed_same_parameters(self) -> None:
        a, b = _model(seed=5), _model(seed=5)
        a.train(TRIPLES)
        b.train(TRIPLES)
        assert _parameters(a) == _parameters(b)

    def test_different_seed_different_parameters(self) -> None:
        a, b = _model(seed=1), _model(seed=2)
        a.train(TRIPLES)
        b.train(TRIPLES)
        assert _parameters(a) != _parameters(b)

    def test_independent_of_pythonhashseed(self) -> None:
        script = textwrap.dedent(
            """
            import hashlib
            import sys
            from engine.config.settings import settings
            settings.kge_enabled = True
            settings.parked_subsystems_enabled = True
            from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
            triples = [(f"h{i}", "R", f"t{i % 7}") for i in range(30)] + [
                (f"t{i}", "S", f"h{(i * 3) % 30}") for i in range(7)
            ]
            m = CompoundE3D(CompoundE3DConfig(embedding_dim=6, learning_rate=0.05, max_epochs=2, seed=11))
            m.train(triples)
            digest = hashlib.sha256()
            for table in (m._entity_embeddings, m._relation_embeddings):
                for key in sorted(table):
                    digest.update(key.encode())
                    digest.update(table[key].tobytes())
            sys.stdout.write(digest.hexdigest())
            """
        )
        digests = set()
        for hash_seed in ("0", "7"):
            env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": os.pathsep.join([str(REPO), *sys.path])}
            out = subprocess.run(  # noqa: S603 - fixed interpreter and script, no shell
                [sys.executable, "-c", script], capture_output=True, text=True, env=env, cwd=REPO, check=False
            )
            assert out.returncode == 0, out.stderr
            digests.add(out.stdout.strip())
        assert len(digests) == 1


class TestRefusals:
    @pytest.mark.finding("KGE-033")
    def test_disabled_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        model = _model()
        monkeypatch.setattr(settings, "kge_enabled", False)
        with pytest.raises(KGEDisabledError):
            model.train(TRIPLES)
        assert model._trained is False

    @pytest.mark.finding("KGE-033")
    def test_parked_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        model = _model()
        monkeypatch.setattr(settings, "parked_subsystems_enabled", False)
        with pytest.raises(ParkedSubsystemError):
            model.train(TRIPLES)

    @pytest.mark.finding("KGE-006")
    def test_empty_triples(self) -> None:
        model = _model()
        with pytest.raises(KGEConfigurationError, match="no triples"):
            model.train([])
        assert model._trained is False

    @pytest.mark.finding("KGE-005")
    @pytest.mark.parametrize("epochs", [0, -3, True])
    def test_non_positive_epochs(self, epochs: int) -> None:
        model = _model()
        with pytest.raises(KGEConfigurationError, match="epochs"):
            model.train(TRIPLES, epochs=epochs)
        assert model._trained is False

    @pytest.mark.finding("KGE-005")
    def test_none_epochs_means_max_epochs(self) -> None:
        assert _model(max_epochs=2).train(TRIPLES)["epochs"] == 2

    @pytest.mark.finding("KGE-029")
    def test_no_triple_of_a_training_relation(self) -> None:
        model = _model(training_relations=["NOPE"])
        with pytest.raises(KGEConfigurationError, match="training relation"):
            model.train(TRIPLES)


@pytest.mark.finding("KGE-029")
class TestConfigWiring:
    def test_training_relations_filter(self) -> None:
        model = _model(training_relations=["R"])
        result = model.train(TRIPLES)
        assert result["num_triples"] == 30
        assert set(model._relation_embeddings) == {"R"}

    def test_negative_sample_size_is_honoured(self) -> None:
        model = _model(negative_sample_size=4, max_epochs=1)
        calls = {"n": 0}
        real = model._distance

        def counting(h: str, r: str, t: str) -> float:
            calls["n"] += 1
            return float(real(h, r, t))

        model._distance = counting  # type: ignore[method-assign]
        result = model.train(TRIPLES)
        assert result["skipped_negatives"] == 0
        assert calls["n"] == len(TRIPLES) * (1 + 4)

    def test_batch_size_is_gone(self) -> None:
        assert "batch_size" not in CompoundE3DConfig.__dataclass_fields__

    def test_regularization_gradient_matches_finite_differences(self) -> None:
        """TransE step with L2: the move equals -lr * d/dx [L + reg/2 * sum ||x||^2] (h, r, t, t')."""
        reg, lr = 0.3, 1e-3
        model = _model(regularization=reg, learning_rate=lr)
        rng = np.random.default_rng(0)
        for eid in ("h", "t", "n"):
            model._entity_embeddings[eid] = rng.normal(size=6)
        model._relation_embeddings["R"] = rng.normal(size=6)
        before = {k: v.copy() for k, v in model._entity_embeddings.items()}
        r_before = model._relation_embeddings["R"].copy()

        def objective(h: np.ndarray, r: np.ndarray, t: np.ndarray, n: np.ndarray) -> float:
            loss = np.linalg.norm(h + r - t) - np.linalg.norm(h + r - n)
            return float(loss + reg / 2 * sum(float(x @ x) for x in (h, r, t, n)))

        model._margin_sgd_step("h", "R", "t", "n")
        args = [before["h"], r_before, before["t"], before["n"]]
        eps = 1e-6
        moved = [model._entity_embeddings["h"], model._relation_embeddings["R"]]
        moved += [model._entity_embeddings["t"], model._entity_embeddings["n"]]
        for index, after in enumerate(moved):
            grad = np.zeros(6)
            for j in range(6):
                plus = [a.copy() for a in args]
                minus = [a.copy() for a in args]
                plus[index][j] += eps
                minus[index][j] -= eps
                grad[j] = (objective(*plus) - objective(*minus)) / (2 * eps)
            np.testing.assert_allclose(after, args[index] - lr * grad, atol=1e-9)


@pytest.mark.finding("KGE-030")
class TestScoringMode:
    def test_declared_and_defaulted(self) -> None:
        assert CompoundE3DConfig.__dataclass_fields__["scoring_mode"].default == "complete"

    def test_invalid_mode_refused_at_construction(self) -> None:
        with pytest.raises(KGEConfigurationError, match="scoring_mode"):
            CompoundE3DConfig(scoring_mode="sideways")  # type: ignore[arg-type]

    def test_invalid_mode_set_later_refused_at_train(self) -> None:
        model = _model()
        model.config.scoring_mode = "sideways"  # type: ignore[assignment]
        with pytest.raises(KGEConfigurationError, match="scoring_mode"):
            model.train(TRIPLES)

    @pytest.mark.parametrize("set_later", [False, True])
    def test_tail_mode_is_transe(self, set_later: bool) -> None:
        model = _model() if set_later else _model(scoring_mode="tail")
        if set_later:
            model.config.scoring_mode = "tail"
        model.train(TRIPLES)
        head_ops, tail_ops = model._effective_ops("R")
        assert head_ops == []
        assert tail_ops == []
        h, r, t = (model._entity_embeddings["h0"], model._relation_embeddings["R"], model._entity_embeddings["t0"])
        assert model._distance("h0", "R", "t0") == pytest.approx(float(np.linalg.norm(h + r - t)))


@pytest.mark.finding("KGE-036")
class TestNegatives:
    def test_known_positive_never_used_as_negative(self) -> None:
        dense = [("h", "R", f"t{i}") for i in range(5)] + [("t0", "S", "h")]
        positives = set(dense)
        model = _model(learning_rate=0.01, margin=100.0, max_epochs=30)
        used: list[tuple[str, str, str]] = []
        real = model._margin_sgd_step

        def spy(h: str, r: str, t: str, neg: str) -> None:
            used.append((h, r, neg))
            real(h, r, t, neg)

        model._margin_sgd_step = spy  # type: ignore[method-assign]
        result = model.train(dense)
        assert not [triple for triple in used if triple in positives]
        assert result["skipped_negatives"] > 0  # every corruption of "h" is a known positive

    @pytest.mark.finding("NF-05")
    def test_negatives_are_type_compatible(self) -> None:
        model = _model(max_epochs=2)
        tails_of = {r: {t for _, rel, t in TRIPLES if rel == r} for r in ("R", "S")}
        seen: list[tuple[str, str]] = []
        real = model._margin_sgd_step

        def spy(h: str, r: str, t: str, neg: str) -> None:
            seen.append((r, neg))
            real(h, r, t, neg)

        model._margin_sgd_step = spy  # type: ignore[method-assign]
        model.train(TRIPLES)
        assert seen
        assert all(neg in tails_of[r] for r, neg in seen)


@pytest.mark.finding("NF-07")
def test_divergence_is_refused() -> None:
    model = _model(learning_rate=1e300, max_epochs=3)
    with np.errstate(all="ignore"), pytest.raises(KGEConfigurationError, match="non-finite"):
        model.train(TRIPLES)
    assert model._trained is False


@pytest.mark.finding("MATH-10")
class TestDimensionBounds:
    @pytest.mark.parametrize("dim", [0, -3, 2])
    def test_config_refuses_small_dimensions(self, dim: int) -> None:
        with pytest.raises(KGEConfigurationError, match="embedding_dim"):
            CompoundE3DConfig(embedding_dim=dim)

    def test_spec_refuses_small_dimensions_and_negative_seed(self) -> None:
        with pytest.raises(ValidationError):
            KGESpec(embeddingdim=2)
        with pytest.raises(ValidationError):
            KGESpec(seed=-1)
        assert KGESpec().seed == 0


def test_training_still_learns() -> None:
    """Positive control: more epochs lower the margin loss on the same seed."""
    short = _model(max_epochs=1, seed=3).train(TRIPLES)
    long = _model(max_epochs=40, seed=3).train(TRIPLES)
    assert long["final_loss"] < short["final_loss"]
