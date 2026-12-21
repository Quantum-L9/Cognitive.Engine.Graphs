"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, transformations]
owner: engine-team
status: active
--- /L9_META ---

3D Transformation Primitives for CompoundE3D.

Defines the geometric operations used in knowledge graph embedding space:
rotation, scaling, translation, reflection (flip), reflection through a
hyperplane, shear, a general invertible 3x3 map, and an ordered cascade.

Each transformation implements ``apply`` / ``__call__`` for an embedding
vector, ``inverse``, and ``to_dict``; ``transformation_from_dict`` restores any
of them from its ``to_dict`` form.

**Invariants (enforced, KGE-009 / KGE-010 / KGE-011):**
- Parameters are validated on construction; an invalid one raises
  ``KGEConfigurationError`` (a ``ValueError``): non-finite values, a zero
  rotation axis or hyperplane normal, a Flip axis outside {0, 1, 2}, a Scale
  outside [1e-12, 1e12], a singular Shear or linear map.
- Every transformation is invertible.
- Deterministic: same params and input, same output (no RNG).
- ``apply`` reads its input as float64 and never writes to it.
- **Remainder rule.** The embedding is read as consecutive 3-blocks. The
  per-block operators (Rotation, Translation, Flip, Hyperplane, Shear,
  LinearMap3D) transform only the complete 3-blocks; coordinates beyond the
  last complete block are returned unchanged. Scale is uniform and multiplies
  every coordinate. At the contract dimension 256 the 256th coordinate is
  therefore touched only by Scale.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.kge.errors import KGEConfigurationError

_AXIS_EPS = 1e-9
_MIN_SCALE_FACTOR = 1e-12
_MAX_SCALE_FACTOR = 1e12
_DET_EPS = 1e-12


def _as_vector(embedding: npt.ArrayLike) -> npt.NDArray[np.float64]:
    """A float64 copy of ``embedding`` (KGE-010: integer input is never truncated)."""
    return np.array(embedding, dtype=np.float64, copy=True)


def _complete_blocks(vector: npt.NDArray[np.float64]) -> int:
    """Length of the prefix of ``vector`` made of complete 3-blocks."""
    return (len(vector) // 3) * 3


def _map_blocks(
    embedding: npt.ArrayLike,
    block_map: Callable[[npt.NDArray[np.float64]], npt.NDArray[np.float64]],
) -> npt.NDArray[np.float64]:
    """Apply ``block_map`` to the ``(n, 3)`` view of the complete blocks; keep the remainder."""
    out = _as_vector(embedding)
    n = _complete_blocks(out)
    if n:
        out[:n] = block_map(out[:n].reshape(-1, 3)).reshape(-1)
    return out


def _require_finite(name: str, *values: float) -> None:
    for value in values:
        if isinstance(value, bool) or not math.isfinite(float(value)):
            msg = f"{name} must be finite, got {value!r}"
            raise KGEConfigurationError(msg)


def _unit(name: str, vector: Sequence[float]) -> npt.NDArray[np.float64]:
    if len(vector) != 3:
        msg = f"{name} must have 3 components, got {len(vector)}"
        raise KGEConfigurationError(msg)
    _require_finite(name, *vector)
    arr = np.array(vector, dtype=np.float64)
    norm = float(np.linalg.norm(arr))
    if norm < _AXIS_EPS:
        msg = f"{name} must be non-zero, got {tuple(vector)!r}"
        raise KGEConfigurationError(msg)
    return arr / norm


def _require_invertible(name: str, matrix: npt.NDArray[np.float64]) -> None:
    if not np.all(np.isfinite(matrix)):
        msg = f"{name} entries must be finite"
        raise KGEConfigurationError(msg)
    if abs(float(np.linalg.det(matrix))) < _DET_EPS:
        msg = f"{name} is singular (|det| < {_DET_EPS}); it has no inverse"
        raise KGEConfigurationError(msg)


class Transformation3D(ABC):
    """Abstract base for 3D embedding transformations."""

    @abstractmethod
    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        """Apply transformation to an embedding vector."""

    @abstractmethod
    def inverse(self) -> Transformation3D:
        """Return inverse transformation."""

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        """Serialize for the audit trail and model persistence."""

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Transformation3D:
        """Restore any serialized transformation through the canonical factory."""
        return transformation_from_dict(data)

    def __call__(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return self.apply(embedding)


@dataclass(frozen=True)
class Rotation(Transformation3D):
    """Rotation of each 3-block around an axis (Rodrigues' formula).

    Args:
        angle: Rotation angle in degrees (finite).
        axis: Non-zero axis (x, y, z); normalized when applied.
    """

    angle: float
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)

    def __post_init__(self) -> None:
        _require_finite("Rotation angle", self.angle)
        _unit("Rotation axis", self.axis)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        rad = math.radians(self.angle)
        ax = _unit("Rotation axis", self.axis)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        def rotate(v: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
            along = np.outer(v @ ax, ax)
            return v * cos_a + np.cross(ax, v) * sin_a + along * (1 - cos_a)

        return _map_blocks(embedding, rotate)

    def inverse(self) -> Rotation:
        return Rotation(angle=-self.angle, axis=self.axis)

    def to_dict(self) -> dict[str, Any]:
        return {"type": "rotation", "angle": self.angle, "axis": list(self.axis)}


@dataclass(frozen=True)
class Scale(Transformation3D):
    """Uniform scaling of every coordinate.

    Args:
        factor: Finite, in [1e-12, 1e12] so that the inverse is in range too.
    """

    factor: float = 1.0

    def __post_init__(self) -> None:
        _require_finite("Scale factor", self.factor)
        if self.factor <= 0:
            msg = f"Scale factor must be > 0, got {self.factor}"
            raise KGEConfigurationError(msg)
        if not _MIN_SCALE_FACTOR <= self.factor <= _MAX_SCALE_FACTOR:
            msg = f"Scale factor must be in [{_MIN_SCALE_FACTOR}, {_MAX_SCALE_FACTOR}], got {self.factor}"
            raise KGEConfigurationError(msg)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return _as_vector(embedding) * self.factor

    def inverse(self) -> Scale:
        return Scale(factor=1.0 / self.factor)

    def to_dict(self) -> dict[str, Any]:
        return {"type": "scale", "factor": self.factor}


@dataclass(frozen=True)
class Translation(Transformation3D):
    """Shift of each complete 3-block by ``offset``.

    Args:
        offset: Finite (dx, dy, dz).
    """

    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        offset: Sequence[float] = self.offset  # validated at runtime: a decoded list may have any length
        if len(offset) != 3:
            msg = f"Translation offset must have 3 components, got {len(offset)}"
            raise KGEConfigurationError(msg)
        _require_finite("Translation offset", *offset)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        shift = np.array(self.offset, dtype=np.float64)
        return _map_blocks(embedding, lambda v: v + shift)

    def inverse(self) -> Translation:
        dx, dy, dz = self.offset
        return Translation(offset=(-dx, -dy, -dz))

    def to_dict(self) -> dict[str, Any]:
        return {"type": "translation", "offset": list(self.offset)}


@dataclass(frozen=True)
class Flip(Transformation3D):
    """Reflection of each complete 3-block across a coordinate axis.

    Args:
        axis: 0 = x, 1 = y, 2 = z.
    """

    axis: int = 0

    def __post_init__(self) -> None:
        axis: object = self.axis  # validated at runtime: a JSON/float/bool value is not an axis
        if isinstance(axis, bool) or not isinstance(axis, int) or axis not in (0, 1, 2):
            msg = f"Flip axis must be 0, 1 or 2, got {axis!r}"
            raise KGEConfigurationError(msg)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        sign = np.ones(3, dtype=np.float64)
        sign[self.axis] = -1.0
        return _map_blocks(embedding, lambda v: v * sign)

    def inverse(self) -> Flip:
        return Flip(axis=self.axis)  # self-inverse

    def to_dict(self) -> dict[str, Any]:
        return {"type": "flip", "axis": self.axis}


@dataclass(frozen=True)
class Hyperplane(Transformation3D):
    """Reflection of each 3-block through the plane ``a·x + b·y + c·z = d``.

    The plane is ``n·x = d`` with ``n = (a, b, c)``, so the signed distance of a
    block ``v`` is ``(n·v - d) / ||n||`` (MATH-12: ``d`` is scaled with the
    normal, so the reflected plane is the declared one for any ``||n||``).

    Args:
        normal: Non-zero (a, b, c).
        d: Finite plane offset.
    """

    normal: tuple[float, float, float] = (0.0, 0.0, 1.0)
    d: float = 0.0

    def __post_init__(self) -> None:
        _unit("Hyperplane normal", self.normal)
        _require_finite("Hyperplane d", self.d)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        n = np.array(self.normal, dtype=np.float64)
        norm = float(np.linalg.norm(n))
        unit, offset = n / norm, self.d / norm

        def reflect(v: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
            dist = v @ unit - offset
            return v - 2.0 * np.outer(dist, unit)

        return _map_blocks(embedding, reflect)

    def inverse(self) -> Hyperplane:
        return Hyperplane(normal=self.normal, d=self.d)  # self-inverse

    def to_dict(self) -> dict[str, Any]:
        return {"type": "hyperplane", "normal": list(self.normal), "d": self.d}


@dataclass(frozen=True)
class Shear(Transformation3D):
    """Shear transformation in 3D embedding space.

    Shear matrix: [[1, shxy, shxz], [shyx, 1, shyz], [shzx, shzy, 1]]
    Applied per complete 3-block of the embedding vector; refused when singular.

    Shear is the 5th CompoundE3D primitive (H) and captures
    asymmetric relational patterns (e.g., hypernymy, causality).
    """

    shxy: float = 0.0
    shxz: float = 0.0
    shyx: float = 0.0
    shyz: float = 0.0
    shzx: float = 0.0
    shzy: float = 0.0

    def __post_init__(self) -> None:
        _require_finite("Shear parameter", self.shxy, self.shxz, self.shyx, self.shyz, self.shzx, self.shzy)
        _require_invertible("Shear", self._matrix())

    def _matrix(self) -> npt.NDArray[np.float64]:
        return np.array(
            [
                [1.0, self.shxy, self.shxz],
                [self.shyx, 1.0, self.shyz],
                [self.shzx, self.shzy, 1.0],
            ],
            dtype=np.float64,
        )

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        mat_t = self._matrix().T
        return _map_blocks(embedding, lambda v: v @ mat_t)

    def inverse(self) -> Transformation3D:
        """Inverse shear: the 3x3 matrix inverse (exists: singular shears are refused).

        A Shear has a fixed unit diagonal and cannot represent a general M^-1
        (CEG-COR-107: negating the off-diagonals of M^-1 is not an inverse), so
        the inverse is a LinearMap3D applied per 3-block like Shear.apply.
        """
        return LinearMap3D.from_array(np.linalg.inv(self._matrix()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "shear",
            "shxy": self.shxy,
            "shxz": self.shxz,
            "shyx": self.shyx,
            "shyz": self.shyz,
            "shzx": self.shzx,
            "shzy": self.shzy,
        }


@dataclass(frozen=True)
class LinearMap3D(Transformation3D):
    """General invertible 3x3 linear map applied per complete 3-block.

    Represents ``Shear.inverse()``: a shear's inverse matrix generally has a
    non-unit diagonal, which no Shear can hold. Refused when singular.
    """

    matrix: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]

    def __post_init__(self) -> None:
        mat = np.array(self.matrix, dtype=np.float64)
        if mat.shape != (3, 3):
            msg = f"LinearMap3D needs a 3x3 matrix, got shape {mat.shape}"
            raise KGEConfigurationError(msg)
        _require_invertible("LinearMap3D", mat)

    @classmethod
    def from_array(cls, mat: npt.NDArray[np.float64]) -> LinearMap3D:
        m = np.asarray(mat, dtype=np.float64)
        if m.shape != (3, 3):
            msg = f"LinearMap3D needs a 3x3 matrix, got shape {m.shape}"
            raise KGEConfigurationError(msg)
        rows: list[list[float]] = m.tolist()
        r0, r1, r2 = ((row[0], row[1], row[2]) for row in rows)
        return cls(matrix=(r0, r1, r2))

    def _matrix(self) -> npt.NDArray[np.float64]:
        return np.array(self.matrix, dtype=np.float64)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        mat_t = self._matrix().T
        return _map_blocks(embedding, lambda v: v @ mat_t)

    def inverse(self) -> LinearMap3D:
        return LinearMap3D.from_array(np.linalg.inv(self._matrix()))

    def to_dict(self) -> dict[str, Any]:
        return {"type": "linear", "matrix": [list(row) for row in self.matrix]}


class Cascade(Transformation3D):
    """Ordered composition of transformations: ``ops[0]`` is applied first (KGE-032).

    Owned here rather than by the beam search so that CompoundE3D and the beam
    search share one implementation without either importing the other's
    private names. An empty cascade is the identity.
    """

    def __init__(self, ops: Sequence[Transformation3D]) -> None:
        self.ops = list(ops)

    def apply(self, embedding: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        out = _as_vector(embedding)
        for op in self.ops:
            out = op.apply(out)
        return out

    def inverse(self) -> Cascade:
        return Cascade([op.inverse() for op in reversed(self.ops)])

    def to_dict(self) -> dict[str, Any]:
        return {"type": "cascade", "ops": [op.to_dict() for op in self.ops]}


def _triple(name: str, value: Any) -> tuple[float, float, float]:
    items = list(value)
    if len(items) != 3:
        msg = f"{name} must have 3 components, got {len(items)}"
        raise KGEConfigurationError(msg)
    return (float(items[0]), float(items[1]), float(items[2]))


def transformation_from_dict(data: Mapping[str, Any]) -> Transformation3D:
    """Restore a transformation from its ``to_dict`` form (KGE-011).

    The inverse of every ``to_dict`` in this module, keyed on ``type``. An
    unknown type or a missing field raises ``KGEConfigurationError``; the
    constructors then validate the values.
    """
    kind = data.get("type")
    try:
        if kind == "rotation":
            return Rotation(angle=float(data["angle"]), axis=_triple("Rotation axis", data["axis"]))
        if kind == "scale":
            return Scale(factor=float(data["factor"]))
        if kind == "translation":
            return Translation(offset=_triple("Translation offset", data["offset"]))
        if kind == "flip":
            axis = data["axis"]
            if isinstance(axis, float) and axis.is_integer():
                axis = int(axis)
            return Flip(axis=axis)
        if kind == "hyperplane":
            return Hyperplane(normal=_triple("Hyperplane normal", data["normal"]), d=float(data["d"]))
        if kind == "shear":
            return Shear(**{name: float(data[name]) for name in ("shxy", "shxz", "shyx", "shyz", "shzx", "shzy")})
        if kind == "linear":
            rows = [_triple("LinearMap3D row", row) for row in data["matrix"]]
            if len(rows) != 3:
                msg = f"LinearMap3D needs 3 rows, got {len(rows)}"
                raise KGEConfigurationError(msg)
            return LinearMap3D(matrix=(rows[0], rows[1], rows[2]))
        if kind == "cascade":
            return Cascade([transformation_from_dict(op) for op in data["ops"]])
    except KeyError as exc:
        msg = f"transformation {kind!r} is missing field {exc.args[0]!r}"
        raise KGEConfigurationError(msg) from exc
    msg = f"unknown transformation type {kind!r}"
    raise KGEConfigurationError(msg)
