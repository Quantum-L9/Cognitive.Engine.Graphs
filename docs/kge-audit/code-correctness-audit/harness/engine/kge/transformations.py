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
"""
from __future__ import annotations
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
import numpy as np

class Transformation3D(ABC):
    @abstractmethod
    def apply(self, embedding): ...
    @abstractmethod
    def inverse(self): ...
    @abstractmethod
    def to_dict(self): ...
    def __call__(self, embedding):
        return self.apply(embedding)

@dataclass(frozen=True)
class Rotation(Transformation3D):
    angle: float
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    def apply(self, embedding):
        rad = math.radians(self.angle)
        ax = np.array(self.axis, dtype=np.float64)
        norm = np.linalg.norm(ax)
        if norm < 1e-9:
            return embedding
        ax = ax / norm
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        out = np.copy(embedding)
        for i in range(0, len(embedding) - 2, 3):
            v = embedding[i : i + 3]
            out[i : i + 3] = v * cos_a + np.cross(ax, v) * sin_a + ax * np.dot(ax, v) * (1 - cos_a)
        return out
    def inverse(self):
        return Rotation(angle=-self.angle, axis=self.axis)
    def to_dict(self):
        return {"type": "rotation", "angle": self.angle, "axis": list(self.axis)}

@dataclass(frozen=True)
class Scale(Transformation3D):
    factor: float = 1.0
    def __post_init__(self) -> None:
        if self.factor <= 0:
            raise ValueError(f"Scale factor must be > 0, got {self.factor}")
    def apply(self, embedding):
        return embedding * self.factor
    def inverse(self):
        return Scale(factor=1.0 / self.factor)
    def to_dict(self):
        return {"type": "scale", "factor": self.factor}

@dataclass(frozen=True)
class Translation(Transformation3D):
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    def apply(self, embedding):
        shift = np.tile(np.array(self.offset, dtype=np.float64), int(np.ceil(len(embedding) / 3)))[: len(embedding)]
        return embedding + shift
    def inverse(self):
        neg = tuple(-x for x in self.offset)
        return Translation(offset=(neg[0], neg[1], neg[2]))
    def to_dict(self):
        return {"type": "translation", "offset": list(self.offset)}

@dataclass(frozen=True)
class Flip(Transformation3D):
    axis: int = 0
    def apply(self, embedding):
        out = np.copy(embedding)
        out[self.axis :: 3] *= -1
        return out
    def inverse(self):
        return Flip(axis=self.axis)
    def to_dict(self):
        return {"type": "flip", "axis": self.axis}

@dataclass(frozen=True)
class Hyperplane(Transformation3D):
    normal: tuple[float, float, float] = (0.0, 0.0, 1.0)
    d: float = 0.0
    def apply(self, embedding):
        n = np.array(self.normal, dtype=np.float64)
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            return embedding
        n = n / norm
        out = np.copy(embedding)
        for i in range(0, len(embedding) - 2, 3):
            v = embedding[i : i + 3]
            dist = np.dot(v, n) - self.d
            out[i : i + 3] = v - 2 * dist * n
        return out
    def inverse(self):
        return Hyperplane(normal=self.normal, d=self.d)
    def to_dict(self):
        return {"type": "hyperplane", "normal": list(self.normal), "d": self.d}

@dataclass(frozen=True)
class Shear(Transformation3D):
    shxy: float = 0.0
    shxz: float = 0.0
    shyx: float = 0.0
    shyz: float = 0.0
    shzx: float = 0.0
    shzy: float = 0.0
    def _matrix(self):
        return np.array([[1.0, self.shxy, self.shxz],[self.shyx, 1.0, self.shyz],[self.shzx, self.shzy, 1.0]], dtype=np.float64)
    def apply(self, embedding):
        mat = self._matrix()
        out = np.copy(embedding)
        for i in range(0, len(embedding) - 2, 3):
            out[i : i + 3] = mat @ embedding[i : i + 3]
        return out
    def inverse(self):
        return LinearMap3D.from_array(np.linalg.inv(self._matrix()))
    def to_dict(self):
        return {"type": "shear", "shxy": self.shxy, "shxz": self.shxz, "shyx": self.shyx, "shyz": self.shyz, "shzx": self.shzx, "shzy": self.shzy}

@dataclass(frozen=True)
class LinearMap3D(Transformation3D):
    matrix: tuple
    @classmethod
    def from_array(cls, mat):
        m = np.asarray(mat, dtype=np.float64)
        if m.shape != (3, 3):
            raise ValueError(f"LinearMap3D needs a 3x3 matrix, got shape {m.shape}")
        rows = m.tolist()
        r0, r1, r2 = ((row[0], row[1], row[2]) for row in rows)
        return cls(matrix=(r0, r1, r2))
    def _matrix(self):
        return np.array(self.matrix, dtype=np.float64)
    def apply(self, embedding):
        mat = self._matrix()
        out = np.copy(embedding)
        for i in range(0, len(embedding) - 2, 3):
            out[i : i + 3] = mat @ embedding[i : i + 3]
        return out
    def inverse(self):
        return LinearMap3D.from_array(np.linalg.inv(self._matrix()))
    def to_dict(self):
        return {"type": "linear", "matrix": [list(row) for row in self.matrix]}
