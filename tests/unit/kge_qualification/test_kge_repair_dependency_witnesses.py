"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, qualification, finding]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification preconditions: behaviour the qualification plan needs before
its experiments can be trusted (docs/kge-audit/deep-audit/qualification-readiness/
qualification_dependency_graph.yaml).

Each witness is ``xfail(strict=True, raises=...)`` on today's main, for one
named, still-open audit finding, and fails only with the exception named in
``raises`` (any other error fails the run). Removal trigger: the pull request
that repairs the named finding makes its witness XPASS, strict mode fails that
pull request, and that pull request deletes the marker; the witness then stays
as the finding's regression test. A witness is never weakened to pass.

Owner: the KGE repair lane (audit one, docs/kge-audit/
code-correctness-audit/09_REMEDIATION_PLAN.md) for KGE-* and NF-*. Each contract
asserted here was confirmed by that lane before the witness was written; when a
witness's file reaches main after its repair, whichever of the two pull requests
merges second removes the marker.

Calibration witnesses call ``CompoundE3D.calibrate_platt``, which imports SciPy;
SciPy is not declared (NF-01), so they also accept ModuleNotFoundError: each
needs both its own repair and NF-01 before it can pass.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

from engine.config.settings import settings
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.parked import ParkedSubsystemError
from tools.kge_qualification import adapter

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TRIPLES = [(f"h{i}", "R", f"t{i % 7}") for i in range(30)] + [(f"t{i}", "S", f"h{(i * 3) % 30}") for i in range(7)]
CALIBRATION_RAISES = (AssertionError, ModuleNotFoundError)


@pytest.fixture
def unparked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "kge_enabled", True)
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)


@pytest.fixture
def trained(unparked: None) -> CompoundE3D:
    m = adapter.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=3)
    adapter.train(m, TRIPLES, seed=1, epochs=3)
    return m


def _refuses(call: object) -> bool:
    try:
        call()  # type: ignore[operator]
    except ValueError:
        return True
    return False


class TestParkingPreserved:
    """Must pass on every revision: the witnesses never weaken CEG-KGE-PARK."""

    def test_compound_e3d_refuses_by_default(self) -> None:
        with pytest.raises(ParkedSubsystemError):
            CompoundE3D(CompoundE3DConfig())

    def test_flags_default_off(self) -> None:
        assert settings.kge_enabled is False
        assert settings.parked_subsystems_enabled is False


@pytest.mark.finding("KGE-004")
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="KGE-004: no seed field; init order follows PYTHONHASHSEED"
)
def test_seeded_training_is_hash_seed_independent() -> None:
    assert "seed" in CompoundE3DConfig.__dataclass_fields__, "CompoundE3DConfig has no seed field"
    code = textwrap.dedent(
        f"""
        import sys
        from engine.config.settings import settings
        settings.kge_enabled = True
        settings.parked_subsystems_enabled = True
        from tools.kge_qualification import adapter
        m = adapter.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=2)
        m.config.seed = 11
        m.train({TRIPLES!r}, epochs=2)
        sys.stdout.write(adapter.parameter_digest(m))
        """
    )
    digests = set()
    for hash_seed in ("0", "7"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": str(ROOT)}
        out = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and a literal program
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False, cwd=ROOT
        )
        assert out.returncode == 0, out.stderr
        digests.add(out.stdout.strip())
    assert len(digests) == 1, "same seed, different PYTHONHASHSEED, different parameters"


@pytest.mark.finding("KGE-029")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-029: negative_sample_size ignored (one negative)")
def test_negative_sample_size_is_honoured(unparked: None) -> None:
    m = adapter.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=1)
    m.config.negative_sample_size = 4
    calls = {"n": 0}
    real = m._distance

    def counting(h: str, r: str, t: str) -> float:
        calls["n"] += 1
        return float(real(h, r, t))

    m._distance = counting  # type: ignore[method-assign]
    adapter.train(m, TRIPLES, seed=1, epochs=1)
    assert calls["n"] == len(TRIPLES) * (1 + 4)


@pytest.mark.finding("KGE-036")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-036: known positives can be sampled as negatives")
def test_known_positive_never_sampled_as_negative(unparked: None) -> None:
    dense = [("h", "R", f"t{i}") for i in range(5)] + [("t0", "S", "h")]
    positives = set(dense)
    bad: list[tuple[str, str, str]] = []
    m = adapter.build_model("compound_e3d", dim=6, lr=0.01, margin=100.0, max_epochs=30)
    real = m._margin_sgd_step

    def spy(h: str, r: str, t: str, neg: str) -> None:
        if (h, r, neg) in positives:
            bad.append((h, r, neg))
        real(h, r, t, neg)

    m._margin_sgd_step = spy  # type: ignore[method-assign]
    adapter.train(m, dense, seed=3, epochs=30)
    assert bad == []


@pytest.mark.finding("KGE-023")
@pytest.mark.xfail(strict=True, raises=CALIBRATION_RAISES, reason="KGE-023 (+NF-01): non-finite distances accepted")
def test_platt_refuses_non_finite_distances(trained: CompoundE3D) -> None:
    assert _refuses(lambda: trained.calibrate_platt([0.1, float("inf"), 0.3], [1, 0, 1]))


@pytest.mark.finding("KGE-023")
@pytest.mark.xfail(strict=True, raises=CALIBRATION_RAISES, reason="KGE-023 (+NF-01): non-binary labels accepted")
def test_platt_refuses_non_binary_labels(trained: CompoundE3D) -> None:
    assert _refuses(lambda: trained.calibrate_platt([0.1, 0.2, 0.3], [1, 2, 0]))


@pytest.mark.finding("KGE-023")
@pytest.mark.xfail(strict=True, raises=CALIBRATION_RAISES, reason="KGE-023 (+NF-01): a single class is accepted")
def test_platt_refuses_a_single_class(trained: CompoundE3D) -> None:
    assert _refuses(lambda: trained.calibrate_platt([0.1, 0.2, 0.3], [1, 1, 1]))


@pytest.mark.finding("NF-03")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="NF-03: alpha=0 and an unknown candidate give NaN")
def test_icp_score_is_finite_for_unknown_candidate_at_alpha_zero(trained: CompoundE3D) -> None:
    trained.build_icp_centroid(["h1", "h2"])
    trained._platt_alpha = 0.0
    try:
        s = trained.score_against_icp("never-seen", "R")
    except (KeyError, ValueError):
        return  # the repair refuses an unknown entity (UnknownKGEEntityError, a KeyError): never 0.0/NaN
    assert np.isfinite(s)
    assert 0.0 <= s <= 1.0


@pytest.mark.finding("KGE-022")
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="KGE-022: negative alpha lets an unknown candidate score 1.0"
)
def test_icp_unknown_candidate_never_scores_high(trained: CompoundE3D) -> None:
    trained.build_icp_centroid(["h1", "h2"])
    trained._platt_alpha = -1.0
    try:
        s = trained.score_against_icp("never-seen", "R")
    except (KeyError, ValueError):
        return
    assert s < 0.5


@pytest.mark.finding("KGE-037")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-037: ICP scoring writes the shared entity table")
def test_icp_scoring_never_touches_entity_table(trained: CompoundE3D) -> None:
    trained.build_icp_centroid(["h1", "h2"])
    seen: list[bool] = []
    real = trained._distance

    def spy(h: str, r: str, t: str) -> float:
        seen.append("__ICP_CENTROID__" in trained._entity_embeddings)
        return float(real(h, r, t))

    trained._distance = spy  # type: ignore[method-assign]
    trained.score_against_icp("h3", "R")
    assert not any(seen)


@pytest.mark.finding("NF-01")
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="NF-01: calibrate_platt imports SciPy, which is undeclared"
)
def test_scipy_is_declared() -> None:
    assert "scipy" in (ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()


@pytest.mark.finding("KGE-009")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-009: operators disagree on the trailing coordinate")
def test_trailing_coordinate_rule_is_uniform() -> None:
    from engine.kge.transformations import Rotation, Translation

    x = np.array([1.0, 2.0, 3.0, 4.0])
    rotated = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0)).apply(x)
    shifted = Translation(offset=(1.0, 1.0, 1.0)).apply(x)
    assert (rotated[3] == x[3]) == (shifted[3] == x[3])


@pytest.mark.finding("KGE-024")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-024/025: kge scores are bare floats with no context")
def test_score_output_carries_context_identity(trained: CompoundE3D) -> None:
    out = trained.compute_kge_scores("h1", "R", ["t1", "t2"])
    value = next(iter(out.values()))
    assert not isinstance(value, float), "a score must carry model revision, snapshot, relation and tenant"
    for name in ("score", "head", "relation", "tail", "model_id", "kge_config_digest", "graph_digest", "tenant_id"):
        assert hasattr(value, name), f"KGE score carries no {name}"


@pytest.mark.finding("NF-02")
@pytest.mark.xfail(
    strict=True, raises=CALIBRATION_RAISES, reason="NF-02 (+NF-01): calibration records no dataset identity"
)
def test_calibration_records_its_dataset_identity(trained: CompoundE3D) -> None:
    import inspect

    assert "split_id" in inspect.signature(trained.calibrate_platt).parameters, "calibrate_platt takes no split_id"
    trained.calibrate_platt([0.1, 0.9, 0.2, 1.4], [1, 0, 1, 0], split_id="witness-split")
    identity = getattr(trained, "calibration_provenance", None)
    assert isinstance(identity, dict), "no calibration provenance recorded after a fit"
    assert {"dataset_digest", "n_pos", "n_neg", "split_id", "negative_policy"} <= set(identity)
    assert identity["split_id"] == "witness-split"
    assert (identity["n_pos"], identity["n_neg"]) == (2, 2)


@pytest.mark.finding("KGE-033")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-033: train returns 'skipped' instead of refusing")
def test_train_refuses_when_kge_disabled_at_call_time(unparked: None, monkeypatch: pytest.MonkeyPatch) -> None:
    m = adapter.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=1)
    monkeypatch.setattr(settings, "kge_enabled", False)  # park stays lifted: isolates KGEDisabledError
    refusal: RuntimeError | None = None
    out: object = None
    try:
        out = m.train(TRIPLES, epochs=1)
    except RuntimeError as exc:
        refusal = exc
    assert refusal is not None, f"train returned {out!r} with kge_enabled=False"
    assert type(refusal).__name__ == "KGEDisabledError", f"refused with {type(refusal).__name__}"


@pytest.mark.finding("KGE-030")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-030: scoring_mode is not a declared config field")
def test_scoring_mode_is_declared_and_validated(unparked: None) -> None:
    fields = CompoundE3DConfig.__dataclass_fields__
    assert "scoring_mode" in fields, "scoring_mode is not a declared CompoundE3DConfig field"
    assert fields["scoring_mode"].default == "complete"
    assert _refuses(lambda: CompoundE3D(CompoundE3DConfig(scoring_mode="sideways")))  # type: ignore[arg-type]


@pytest.mark.finding("KGE-030")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="train accepts empty input and epochs < 1")
def test_train_refuses_empty_input_and_non_positive_epochs(unparked: None) -> None:
    m = adapter.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=2)
    assert _refuses(lambda: m.train([], epochs=1)), "train([]) did not refuse"
    assert _refuses(lambda: m.train(TRIPLES, epochs=0)), "epochs=0 did not refuse"
    assert _refuses(lambda: m.train(TRIPLES, epochs=-1)), "epochs=-1 did not refuse"
    assert m._trained is False, "a refused train left the model marked trained"


@pytest.mark.finding("KGE-011")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="KGE-011: degenerate axis / non-finite factor accepted")
def test_transformations_refuse_degenerate_parameters() -> None:
    from engine.kge.transformations import Rotation, Scale

    assert _refuses(lambda: Rotation(angle=90.0, axis=(0.0, 0.0, 0.0))), "zero-length axis accepted"
    assert _refuses(lambda: Rotation(angle=90.0, axis=(float("nan"), 0.0, 1.0))), "non-finite axis accepted"
    assert _refuses(lambda: Scale(factor=float("nan"))), "non-finite scale factor accepted"
    assert _refuses(lambda: Scale(factor=float("inf"))), "infinite scale factor accepted"
    x = np.arange(6.0)
    np.testing.assert_allclose(
        Rotation(angle=30.0, axis=(0.0, 0.0, 5.0)).apply(x),
        Rotation(angle=30.0, axis=(0.0, 0.0, 1.0)).apply(x),
        atol=1e-12,
    )


@pytest.mark.finding("NF-07")
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="NF-07: training diverges to non-finite silently")
def test_training_refuses_non_finite_parameters(unparked: None) -> None:
    m = adapter.build_model("compound_e3d", dim=6, lr=1e300, margin=1.0, max_epochs=3)
    refusal: ValueError | None = None
    try:
        with np.errstate(all="ignore"):
            adapter.train(m, TRIPLES, seed=1, epochs=3)
    except ValueError as exc:
        refusal = exc
    assert refusal is not None, "training reached non-finite parameters without refusing"
    assert type(refusal).__name__ == "KGEConfigurationError", f"refused with {type(refusal).__name__}"
    assert "non-finite" in str(refusal)
    assert m._trained is False
