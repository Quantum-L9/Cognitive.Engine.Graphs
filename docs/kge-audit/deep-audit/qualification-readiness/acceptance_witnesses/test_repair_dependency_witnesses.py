"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
--- /L9_META ---

Qualification preconditions on the first agent's repairs (and new findings).

Each witness encodes behaviour the qualification plan REQUIRES before its
experiment can be trusted. On CEG main @ c2093da0 / d453bad each is expected to
fail, so it is marked xfail(strict=True): when a repair lands, the witness
XPASSes, strict mode turns that into a failure, and the marker is removed. That
flip is the machine-readable "dependency satisfied" signal for
qualification_dependency_graph.yaml. A witness is never edited to pass.

Parking controls (class TestParkingPreserved) must PASS on every revision.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CEG_ROOT = os.environ.get("CEG_ROOT", "/home/user/Cognitive.Engine.Graphs")
sys.path.insert(0, CEG_ROOT)

import kge_adapter as ka  # noqa: E402

TRIPLES = [(f"h{i}", "R", f"t{i % 7}") for i in range(30)] + [(f"t{i}", "S", f"h{(i * 3) % 30}") for i in range(7)]


def _trained(kind: str = "compound_e3d", **cfg: object):  # noqa: ANN202
    with ka.scratch_unpark():
        m = ka.build_model(kind, dim=6, lr=0.05, margin=1.0, max_epochs=3)
        for k, v in cfg.items():
            setattr(m.config, k, v)
        ka.train(m, TRIPLES, seed=1, epochs=3)
    return m


class TestParkingPreserved:
    def test_compound_e3d_refuses_by_default(self) -> None:
        from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
        from engine.kge.parked import ParkedSubsystemError

        with pytest.raises(ParkedSubsystemError):
            CompoundE3D(CompoundE3DConfig())

    def test_flags_default_off(self) -> None:
        from engine.config.settings import Settings

        s = Settings()
        assert s.kge_enabled is False
        assert s.parked_subsystems_enabled is False

    def test_scratch_unpark_restores(self) -> None:
        from engine.config.settings import settings

        with ka.scratch_unpark():
            pass
        assert settings.kge_enabled is False and settings.parked_subsystems_enabled is False


# --------------------------------------------------------------- KGE-004 / D1
@pytest.mark.xfail(strict=True, reason="KGE-004/D1: no seed field; set iteration order depends on PYTHONHASHSEED")
def test_seeded_training_is_hash_seed_independent() -> None:
    code = textwrap.dedent(
        f"""
        import sys; sys.path[:0] = [{str(HERE)!r}, {CEG_ROOT!r}]
        import kge_adapter as ka
        from engine.kge.compound_e3d import CompoundE3DConfig
        assert "seed" in CompoundE3DConfig.__dataclass_fields__, "no seed field"
        with ka.scratch_unpark():
            m = ka.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=2)
            m.config.seed = 11
            m.train({TRIPLES!r}, epochs=2)
        print(ka.parameter_digest(m))
        """
    )
    digests = set()
    for hs in ("0", "7"):
        env = {**os.environ, "PYTHONHASHSEED": hs}
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
        digests.add(out.stdout.strip())
    assert len(digests) == 1


# --------------------------------------------------------------- KGE-029 / D2
@pytest.mark.xfail(strict=True, reason="KGE-029/D2: negative_sample_size ignored (one negative per positive)")
def test_negative_sample_size_is_honoured() -> None:
    with ka.scratch_unpark():
        m = ka.build_model("compound_e3d", dim=6, lr=0.05, margin=1.0, max_epochs=1)
        m.config.negative_sample_size = 4
        calls = {"n": 0}
        real = m._distance

        def counting(h: str, r: str, t: str) -> float:
            calls["n"] += 1
            return real(h, r, t)

        m._distance = counting  # type: ignore[method-assign]
        ka.train(m, TRIPLES, seed=1, epochs=1)
    assert calls["n"] == len(TRIPLES) * (1 + 4)


# --------------------------------------------------------------- KGE-036 / D3
@pytest.mark.xfail(strict=True, reason="KGE-036/D3: negatives drawn uniformly, known positives not excluded")
def test_known_positive_never_sampled_as_negative() -> None:
    dense = [("h", "R", f"t{i}") for i in range(5)] + [("t0", "S", "h")]
    seen_bad = []
    with ka.scratch_unpark():
        m = ka.build_model("compound_e3d", dim=6, lr=0.01, margin=1.0, max_epochs=30)
        real = m._margin_sgd_step

        def spy(h: str, r: str, t: str, neg: str) -> None:
            if (h, r, neg) in set(dense):
                seen_bad.append((h, r, neg))
            real(h, r, t, neg)

        m._margin_sgd_step = spy  # type: ignore[method-assign]
        m.config.margin = 100.0  # every step has positive loss, so every negative is observed
        ka.train(m, dense, seed=3, epochs=30)
    assert seen_bad == []


# --------------------------------------------------------------- KGE-023 / D5
@pytest.mark.xfail(strict=True, reason="KGE-023/D5: calibrate_platt accepts non-finite distances")
def test_platt_refuses_nonfinite() -> None:
    m = _trained()
    with pytest.raises(ValueError):
        m.calibrate_platt([0.1, float("inf"), 0.3], [1, 0, 1])


@pytest.mark.xfail(strict=True, reason="KGE-023/D5: calibrate_platt accepts non-binary labels")
def test_platt_refuses_nonbinary_labels() -> None:
    m = _trained()
    with pytest.raises(ValueError):
        m.calibrate_platt([0.1, 0.2, 0.3], [1, 2, 0])


@pytest.mark.xfail(strict=True, reason="KGE-023/D5: calibrate_platt accepts a single class")
def test_platt_refuses_single_class() -> None:
    m = _trained()
    with pytest.raises(ValueError):
        m.calibrate_platt([0.1, 0.2, 0.3], [1, 1, 1])


# --------------------------------------------------------------- KGE-022 + NF-03
@pytest.mark.xfail(strict=True, reason="NF-03 (new; extends KGE-022): alpha=0 and unknown candidate yields NaN")
def test_icp_score_is_finite_for_unknown_candidate_at_alpha_zero() -> None:
    m = _trained()
    m.build_icp_centroid(["h1", "h2"])
    m._platt_alpha = 0.0
    s = m.score_against_icp("never-seen", "R")
    assert np.isfinite(s) and 0.0 <= s <= 1.0


@pytest.mark.xfail(strict=True, reason="KGE-022: negative alpha lets an unknown candidate score 1.0")
def test_icp_unknown_candidate_never_scores_high() -> None:
    m = _trained()
    m.build_icp_centroid(["h1", "h2"])
    m._platt_alpha = -1.0
    assert m.score_against_icp("never-seen", "R") == 0.0


# --------------------------------------------------------------- KGE-037
@pytest.mark.xfail(strict=True, reason="KGE-037: ICP scoring inserts the centroid into the shared entity table")
def test_icp_scoring_never_touches_entity_table() -> None:
    m = _trained()
    m.build_icp_centroid(["h1", "h2"])
    seen = []
    real = m._distance

    def spy(h: str, r: str, t: str) -> float:
        seen.append("__ICP_CENTROID__" in m._entity_embeddings)
        return real(h, r, t)

    m._distance = spy  # type: ignore[method-assign]
    m.score_against_icp("h3", "R")
    assert not any(seen)


# --------------------------------------------------------------- D6 / NF-01
@pytest.mark.xfail(strict=True, reason="NF-01 (new, D6): SciPy imported at runtime but undeclared")
def test_scipy_declared_or_calibration_refuses_explicitly() -> None:
    text = Path(CEG_ROOT, "pyproject.toml").read_text()
    assert "scipy" in text.lower()


# --------------------------------------------------------------- KGE-009 / D4
@pytest.mark.xfail(strict=True, reason="KGE-009/D4: block operators disagree on the trailing coordinate")
def test_trailing_coordinate_rule_is_uniform() -> None:
    from engine.kge.transformations import Rotation, Translation

    x = np.array([1.0, 2.0, 3.0, 4.0])
    rot = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0)).apply(x)
    tra = Translation(offset_x=1.0, offset_y=1.0, offset_z=1.0).apply(x)
    assert (rot[3] == x[3]) == (tra[3] == x[3])


# --------------------------------------------------------------- KGE-024/025 / D7
@pytest.mark.xfail(strict=True, reason="KGE-024/025/D7: compute_kge_scores returns bare floats with no context")
def test_score_output_carries_context_identity() -> None:
    m = _trained()
    out = m.compute_kge_scores("h1", "R", ["t1", "t2"])
    v = next(iter(out.values()))
    assert not isinstance(v, float), "score must carry model revision / snapshot / relation / tenant"


# --------------------------------------------------------------- NF-02 (calibration identity)
@pytest.mark.xfail(strict=True, reason="NF-02 (new, D5 ext): calibration records no dataset identity")
def test_calibration_records_its_dataset_identity() -> None:
    m = _trained()
    m.calibrate_platt([0.1, 0.9, 0.2, 1.4], [1, 0, 1, 0])
    names = [a for a in vars(m) if "calib" in a.lower() and ("digest" in a.lower() or "provenance" in a.lower())]
    assert names
