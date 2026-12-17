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

Unit tests for engine/kge/transformations.py — 3D transformations.
Target Coverage: 85%+
"""

from __future__ import annotations

import numpy as np
import pytest

from engine.kge.errors import KGEConfigurationError
from engine.kge.transformations import (
    Cascade,
    Flip,
    Hyperplane,
    LinearMap3D,
    Rotation,
    Scale,
    Shear,
    Transformation3D,
    Translation,
    transformation_from_dict,
)

# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture
def embedding_6d() -> np.ndarray:
    """6D embedding vector (2 chunks of 3)."""
    return np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])


@pytest.fixture
def embedding_3d() -> np.ndarray:
    """3D embedding vector."""
    return np.array([1.0, 0.0, 0.0])


# ============================================================================
# TEST CLASSES
# ============================================================================


@pytest.mark.unit
class TestRotation:
    """Test Rotation transformation."""

    def test_identity_rotation(self, embedding_3d: np.ndarray) -> None:
        """0-degree rotation is identity."""
        rot = Rotation(angle=0.0, axis=(0.0, 0.0, 1.0))
        result = rot.apply(embedding_3d)
        np.testing.assert_allclose(result, embedding_3d, atol=1e-9)

    def test_90_degree_z_axis(self, embedding_3d: np.ndarray) -> None:
        """90° rotation around z-axis: (1,0,0) -> (0,1,0)."""
        rot = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0))
        result = rot.apply(embedding_3d)
        np.testing.assert_allclose(result, [0.0, 1.0, 0.0], atol=1e-9)

    def test_180_degree_z_axis(self, embedding_3d: np.ndarray) -> None:
        """180° rotation around z-axis: (1,0,0) -> (-1,0,0)."""
        rot = Rotation(angle=180.0, axis=(0.0, 0.0, 1.0))
        result = rot.apply(embedding_3d)
        np.testing.assert_allclose(result, [-1.0, 0.0, 0.0], atol=1e-9)

    def test_inverse_rotation(self, embedding_3d: np.ndarray) -> None:
        """Inverse rotation restores original vector."""
        rot = Rotation(angle=45.0, axis=(1.0, 0.0, 0.0))
        transformed = rot.apply(embedding_3d)
        restored = rot.inverse().apply(transformed)
        np.testing.assert_allclose(restored, embedding_3d, atol=1e-9)

    @pytest.mark.finding("KGE-011")
    def test_zero_axis_is_refused(self) -> None:
        """KGE-011: a zero axis defines no rotation; construction refuses it (was a silent passthrough)."""
        with pytest.raises(KGEConfigurationError, match="Rotation axis must be non-zero"):
            Rotation(angle=90.0, axis=(0.0, 0.0, 0.0))

    def test_to_dict(self) -> None:
        """to_dict serializes correctly."""
        rot = Rotation(angle=30.0, axis=(1.0, 0.0, 0.0))
        d = rot.to_dict()
        assert d["type"] == "rotation"
        assert d["angle"] == 30.0
        assert d["axis"] == [1.0, 0.0, 0.0]

    def test_callable_interface(self, embedding_3d: np.ndarray) -> None:
        """Rotation is callable via __call__."""
        rot = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0))
        result = rot(embedding_3d)
        np.testing.assert_allclose(result, [0.0, 1.0, 0.0], atol=1e-9)

    def test_6d_rotation(self, embedding_6d: np.ndarray) -> None:
        """Rotation applies to multi-chunk embeddings."""
        rot = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0))
        result = rot.apply(embedding_6d)
        assert result.shape == embedding_6d.shape


@pytest.mark.unit
class TestScale:
    """Test Scale transformation."""

    def test_identity_scale(self, embedding_3d: np.ndarray) -> None:
        """Scale factor 1.0 is identity."""
        s = Scale(factor=1.0)
        result = s.apply(embedding_3d)
        np.testing.assert_allclose(result, embedding_3d)

    def test_double_scale(self, embedding_3d: np.ndarray) -> None:
        """Scale factor 2.0 doubles all components."""
        s = Scale(factor=2.0)
        result = s.apply(embedding_3d)
        np.testing.assert_allclose(result, embedding_3d * 2.0)

    def test_inverse_scale(self, embedding_3d: np.ndarray) -> None:
        """Inverse scale restores original."""
        s = Scale(factor=3.0)
        transformed = s.apply(embedding_3d)
        restored = s.inverse().apply(transformed)
        np.testing.assert_allclose(restored, embedding_3d, atol=1e-9)

    def test_zero_factor_raises(self) -> None:
        """Scale factor <= 0 raises ValueError."""
        with pytest.raises(ValueError, match="must be > 0"):
            Scale(factor=0.0)

    def test_negative_factor_raises(self) -> None:
        """Negative scale factor raises ValueError."""
        with pytest.raises(ValueError, match="must be > 0"):
            Scale(factor=-1.0)

    def test_to_dict(self) -> None:
        """to_dict serializes correctly."""
        s = Scale(factor=1.5)
        d = s.to_dict()
        assert d["type"] == "scale"
        assert d["factor"] == 1.5


@pytest.mark.unit
class TestTranslation:
    """Test Translation transformation."""

    def test_zero_translation(self, embedding_3d: np.ndarray) -> None:
        """Zero offset is identity."""
        t = Translation(offset=(0.0, 0.0, 0.0))
        result = t.apply(embedding_3d)
        np.testing.assert_allclose(result, embedding_3d)

    def test_positive_translation(self, embedding_3d: np.ndarray) -> None:
        """Positive offset shifts vector."""
        t = Translation(offset=(1.0, 1.0, 1.0))
        result = t.apply(embedding_3d)
        np.testing.assert_allclose(result, [2.0, 1.0, 1.0])

    def test_inverse_translation(self, embedding_3d: np.ndarray) -> None:
        """Inverse translation restores original."""
        t = Translation(offset=(0.5, -0.3, 1.2))
        transformed = t.apply(embedding_3d)
        restored = t.inverse().apply(transformed)
        np.testing.assert_allclose(restored, embedding_3d, atol=1e-9)

    def test_cyclic_on_6d(self, embedding_6d: np.ndarray) -> None:
        """Translation cycles offset across 6D vector."""
        t = Translation(offset=(10.0, 20.0, 30.0))
        result = t.apply(embedding_6d)
        expected = embedding_6d + np.array([10.0, 20.0, 30.0, 10.0, 20.0, 30.0])
        np.testing.assert_allclose(result, expected)

    def test_to_dict(self) -> None:
        """to_dict serializes correctly."""
        t = Translation(offset=(1.0, 2.0, 3.0))
        d = t.to_dict()
        assert d["type"] == "translation"
        assert d["offset"] == [1.0, 2.0, 3.0]


@pytest.mark.unit
class TestFlip:
    """Test Flip (reflection) transformation."""

    def test_x_axis_flip(self) -> None:
        """Flip axis=0 negates x components."""
        f = Flip(axis=0)
        v = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        result = f.apply(v)
        np.testing.assert_allclose(result, [-1.0, 2.0, 3.0, -4.0, 5.0, 6.0])

    def test_y_axis_flip(self) -> None:
        """Flip axis=1 negates y components."""
        f = Flip(axis=1)
        v = np.array([1.0, 2.0, 3.0])
        result = f.apply(v)
        np.testing.assert_allclose(result, [1.0, -2.0, 3.0])

    def test_z_axis_flip(self) -> None:
        """Flip axis=2 negates z components."""
        f = Flip(axis=2)
        v = np.array([1.0, 2.0, 3.0])
        result = f.apply(v)
        np.testing.assert_allclose(result, [1.0, 2.0, -3.0])

    def test_flip_is_self_inverse(self) -> None:
        """Double flip restores original."""
        f = Flip(axis=0)
        v = np.array([1.0, 2.0, 3.0])
        result = f.apply(f.apply(v))
        np.testing.assert_allclose(result, v)

    def test_inverse_returns_same(self) -> None:
        """Flip.inverse() returns same axis (self-inverse)."""
        f = Flip(axis=1)
        inv = f.inverse()
        assert inv.axis == 1

    def test_to_dict(self) -> None:
        """to_dict serializes correctly."""
        f = Flip(axis=2)
        d = f.to_dict()
        assert d["type"] == "flip"
        assert d["axis"] == 2


@pytest.mark.unit
class TestHyperplane:
    """Test Hyperplane (reflection through plane) transformation."""

    def test_xy_plane_reflection(self) -> None:
        """Reflection through z=0 plane negates z component."""
        hp = Hyperplane(normal=(0.0, 0.0, 1.0), d=0.0)
        v = np.array([1.0, 2.0, 3.0])
        result = hp.apply(v)
        np.testing.assert_allclose(result, [1.0, 2.0, -3.0], atol=1e-9)

    def test_reflection_is_self_inverse(self) -> None:
        """Double hyperplane reflection restores original."""
        hp = Hyperplane(normal=(1.0, 1.0, 0.0), d=0.5)
        v = np.array([1.0, 2.0, 3.0])
        result = hp.apply(hp.apply(v))
        np.testing.assert_allclose(result, v, atol=1e-9)

    @pytest.mark.finding("KGE-011")
    def test_zero_normal_is_refused(self) -> None:
        """KGE-011: a zero normal defines no plane; construction refuses it (was a silent passthrough)."""
        with pytest.raises(KGEConfigurationError, match="Hyperplane normal must be non-zero"):
            Hyperplane(normal=(0.0, 0.0, 0.0), d=0.0)

    def test_inverse_returns_same(self) -> None:
        """Hyperplane.inverse() returns same (self-inverse)."""
        hp = Hyperplane(normal=(1.0, 0.0, 0.0), d=1.0)
        inv = hp.inverse()
        assert inv.normal == hp.normal
        assert inv.d == hp.d

    def test_6d_reflection(self, embedding_6d: np.ndarray) -> None:
        """Hyperplane applies to multi-chunk embeddings."""
        hp = Hyperplane(normal=(0.0, 0.0, 1.0), d=0.0)
        result = hp.apply(embedding_6d)
        assert result.shape == embedding_6d.shape

    def test_to_dict(self) -> None:
        """to_dict serializes correctly."""
        hp = Hyperplane(normal=(1.0, 0.0, 0.0), d=0.5)
        d = hp.to_dict()
        assert d["type"] == "hyperplane"
        assert d["normal"] == [1.0, 0.0, 0.0]
        assert d["d"] == 0.5


@pytest.mark.unit
@pytest.mark.finding("CEG-COR-107")
class TestShear:
    """RU-120: Shear.inverse is the true matrix inverse."""

    def test_inverse_shear(self) -> None:
        """Inverse shear restores the original vector (mirrors test_inverse_rotation)."""
        sh = Shear(shxy=0.5)
        v = np.array([1.0, 2.0, 3.0])
        restored = sh.inverse().apply(sh.apply(v))
        np.testing.assert_allclose(restored, v, atol=1e-9)

    def test_inverse_round_trips_random_invertible_shears(self) -> None:
        rng = np.random.default_rng(7)
        for _ in range(50):
            params = rng.uniform(-0.9, 0.9, size=6)
            sh = Shear(*params)
            if abs(np.linalg.det(sh._matrix())) < 1e-3:
                continue
            v = rng.normal(size=8)  # two 3-blocks and a 2-coordinate remainder
            inv = sh.inverse()
            np.testing.assert_allclose(inv.apply(sh.apply(v)), v, atol=1e-9)
            np.testing.assert_allclose(sh.apply(inv.apply(v)), v, atol=1e-9)
            # the trailing remainder is untouched in both directions
            np.testing.assert_allclose(inv.apply(v)[6:], v[6:])

    def test_inverse_of_inverse_is_the_original_matrix(self) -> None:
        sh = Shear(shxy=0.5, shzy=-0.25)
        back = sh.inverse().inverse()
        v = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        np.testing.assert_allclose(back.apply(v), sh.apply(v), atol=1e-12)

    def test_inverse_serialises_as_linear(self) -> None:
        d = Shear(shxy=0.5).inverse().to_dict()
        assert d["type"] == "linear"
        np.testing.assert_allclose(np.array(d["matrix"]), np.linalg.inv(Shear(shxy=0.5)._matrix()))

    def test_apply_unchanged(self) -> None:
        np.testing.assert_allclose(Shear(shxy=0.5).apply(np.array([1.0, 2.0, 3.0])), [2.0, 2.0, 3.0])


# ============================================================================
# U2 — remainder rule, validation, serialization, vectorisation (KGE audit)
# ============================================================================

_PER_BLOCK: list[Transformation3D] = [
    Rotation(angle=37.0, axis=(0.3, -0.5, 0.8)),
    Translation(offset=(0.5, -1.0, 2.0)),
    Flip(axis=1),
    Hyperplane(normal=(1.0, 2.0, 2.0), d=1.5),
    Shear(shxy=0.4, shzx=-0.2),
    LinearMap3D(matrix=((2.0, 0.1, 0.0), (0.0, 1.5, 0.3), (0.2, 0.0, 0.5))),
]


def _loop_reference(op: Transformation3D, v: np.ndarray) -> np.ndarray:
    """The per-block loop the module used before vectorisation, for equivalence checks."""
    out = np.array(v, dtype=np.float64, copy=True)
    for i in range(0, (len(v) // 3) * 3, 3):
        block = np.array(v[i : i + 3], dtype=np.float64)
        if isinstance(op, Rotation):
            ax = np.array(op.axis) / np.linalg.norm(op.axis)
            rad = np.radians(op.angle)
            block = block * np.cos(rad) + np.cross(ax, block) * np.sin(rad) + ax * np.dot(ax, block) * (1 - np.cos(rad))
        elif isinstance(op, Translation):
            block = block + np.array(op.offset)
        elif isinstance(op, Flip):
            block[op.axis] *= -1
        elif isinstance(op, Hyperplane):
            n = np.array(op.normal)
            unit = n / np.linalg.norm(n)
            block = block - 2 * (np.dot(block, unit) - op.d / np.linalg.norm(n)) * unit
        else:
            block = op._matrix() @ block  # type: ignore[attr-defined]
        out[i : i + 3] = block
    return out


@pytest.mark.unit
@pytest.mark.finding("KGE-009")
class TestRemainderRule:
    """Per-block operators touch only complete 3-blocks; Scale is uniform."""

    @pytest.mark.parametrize("op", _PER_BLOCK, ids=lambda op: type(op).__name__)
    @pytest.mark.parametrize("dim", [4, 5, 8, 256])
    def test_trailing_coordinates_untouched(self, op: Transformation3D, dim: int) -> None:
        v = np.arange(1.0, dim + 1.0)
        out = op.apply(v)
        full = (dim // 3) * 3
        np.testing.assert_array_equal(out[full:], v[full:])

    def test_scale_is_uniform(self) -> None:
        v = np.arange(1.0, 5.0)
        np.testing.assert_allclose(Scale(factor=2.0).apply(v), 2.0 * v)

    def test_rotation_and_translation_agree_on_the_remainder(self) -> None:
        x = np.array([1.0, 2.0, 3.0, 4.0])
        rotated = Rotation(angle=90.0, axis=(0.0, 0.0, 1.0)).apply(x)
        shifted = Translation(offset=(1.0, 1.0, 1.0)).apply(x)
        assert rotated[3] == x[3] == shifted[3]


@pytest.mark.unit
@pytest.mark.finding("KGE-010")
class TestFloatInput:
    @pytest.mark.parametrize("op", [*_PER_BLOCK, Scale(factor=1.5)], ids=lambda op: type(op).__name__)
    def test_integer_input_is_not_truncated(self, op: Transformation3D) -> None:
        ints = np.array([1, 2, 3, 4, 5, 6])
        np.testing.assert_allclose(op.apply(ints), op.apply(ints.astype(np.float64)))
        assert op.apply(ints).dtype == np.float64

    @pytest.mark.parametrize("op", _PER_BLOCK, ids=lambda op: type(op).__name__)
    def test_input_is_never_mutated(self, op: Transformation3D) -> None:
        v = np.arange(1.0, 7.0)
        before = v.copy()
        op.apply(v)
        np.testing.assert_array_equal(v, before)


@pytest.mark.unit
@pytest.mark.finding("KGE-011")
class TestConstructionValidation:
    @pytest.mark.parametrize(
        "build",
        [
            lambda: Flip(axis=3),
            lambda: Flip(axis=-1),
            lambda: Flip(axis=True),  # type: ignore[arg-type]
            lambda: Scale(factor=float("nan")),
            lambda: Scale(factor=float("inf")),
            lambda: Scale(factor=1e-320),
            lambda: Scale(factor=1e13),
            lambda: Rotation(angle=float("nan")),
            lambda: Translation(offset=(0.0, float("inf"), 0.0)),
            lambda: Hyperplane(normal=(0.0, 0.0, 1.0), d=float("nan")),
            lambda: Shear(shxy=1.0, shyx=1.0),
            lambda: LinearMap3D(matrix=((1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (0.0, 0.0, 1.0))),
        ],
        ids=[
            "flip-axis-3",
            "flip-axis-neg",
            "flip-axis-bool",
            "scale-nan",
            "scale-inf",
            "scale-subnormal",
            "scale-huge",
            "rotation-nan",
            "translation-inf",
            "hyperplane-d-nan",
            "shear-singular",
            "linear-singular",
        ],
    )
    def test_invalid_parameters_are_refused(self, build: object) -> None:
        with pytest.raises(KGEConfigurationError):
            build()  # type: ignore[operator]

    def test_refusal_is_a_value_error(self) -> None:
        assert issubclass(KGEConfigurationError, ValueError)

    def test_scale_inverse_stays_in_range(self) -> None:
        assert Scale(factor=1e-12).inverse().factor == pytest.approx(1e12)


@pytest.mark.unit
@pytest.mark.finding("KGE-011")
class TestFromDict:
    @pytest.mark.parametrize(
        "op",
        [
            *_PER_BLOCK,
            Scale(factor=0.75),
            Cascade([Rotation(angle=10.0), Scale(factor=2.0), Flip(axis=2)]),
            Cascade([]),
        ],
        ids=lambda op: type(op).__name__,
    )
    def test_round_trip(self, op: Transformation3D) -> None:
        restored = transformation_from_dict(op.to_dict())
        assert restored.to_dict() == op.to_dict()
        v = np.linspace(-2.0, 3.0, 8)
        np.testing.assert_array_equal(restored.apply(v), op.apply(v))

    def test_flip_axis_float_from_json(self) -> None:
        assert transformation_from_dict({"type": "flip", "axis": 2.0}) == Flip(axis=2)

    @pytest.mark.parametrize(
        "data",
        [{"type": "warp"}, {"type": "rotation", "angle": 1.0}, {"type": "linear", "matrix": [[1, 0, 0]]}, {}],
    )
    def test_malformed_is_refused(self, data: dict[str, object]) -> None:
        with pytest.raises(KGEConfigurationError):
            transformation_from_dict(data)


@pytest.mark.unit
@pytest.mark.finding("MATH-12")
class TestHyperplanePlane:
    def test_reflects_through_the_declared_plane_for_a_non_unit_normal(self) -> None:
        # Plane 2z = 2, i.e. z = 1: (5, -3, 1) lies on it and must not move.
        hp = Hyperplane(normal=(0.0, 0.0, 2.0), d=2.0)
        np.testing.assert_allclose(hp.apply(np.array([5.0, -3.0, 1.0])), [5.0, -3.0, 1.0])
        np.testing.assert_allclose(hp.apply(np.array([0.0, 0.0, 3.0])), [0.0, 0.0, -1.0])

    def test_points_on_the_plane_are_fixed(self) -> None:
        hp = Hyperplane(normal=(1.0, 1.0, 1.0), d=3.0)
        np.testing.assert_allclose(hp.apply(np.array([1.0, 1.0, 1.0])), [1.0, 1.0, 1.0])


@pytest.mark.unit
@pytest.mark.finding("KGE-035")
class TestVectorisedEquivalence:
    @pytest.mark.parametrize("op", _PER_BLOCK, ids=lambda op: type(op).__name__)
    @pytest.mark.parametrize("dim", [3, 9, 10, 256])
    def test_matches_the_per_block_loop(self, op: Transformation3D, dim: int) -> None:
        v = np.random.default_rng(dim).normal(size=dim)
        np.testing.assert_allclose(op.apply(v), _loop_reference(op, v), rtol=0, atol=1e-12)

    @pytest.mark.parametrize("op", [*_PER_BLOCK, Scale(factor=1.7)], ids=lambda op: type(op).__name__)
    def test_inverse_round_trip(self, op: Transformation3D) -> None:
        v = np.random.default_rng(1).normal(size=256)
        np.testing.assert_allclose(op.inverse().apply(op.apply(v)), v, atol=1e-10)


@pytest.mark.unit
@pytest.mark.finding("KGE-032")
class TestCascade:
    def test_applies_ops_in_order(self) -> None:
        v = np.array([1.0, 2.0, 3.0])
        cascade = Cascade([Scale(factor=2.0), Translation(offset=(1.0, 0.0, 0.0))])
        np.testing.assert_allclose(cascade.apply(v), [3.0, 4.0, 6.0])

    def test_inverse_restores(self) -> None:
        v = np.arange(1.0, 10.0)
        cascade = Cascade([Rotation(angle=33.0, axis=(1.0, 1.0, 0.0)), Scale(factor=3.0), Flip(axis=0)])
        np.testing.assert_allclose(cascade.inverse().apply(cascade.apply(v)), v, atol=1e-12)

    def test_beam_search_keeps_the_old_name(self) -> None:
        from engine.kge.beam_search import _CascadeTransformation

        assert _CascadeTransformation is Cascade
