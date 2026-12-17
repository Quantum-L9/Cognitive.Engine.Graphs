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

Scratch-only adapter that drives the EXISTING CEG CompoundE3D class.

Parking: CEG-KGE-PARK stays in force in every repository, config file and
deployed environment. This adapter flips the two in-memory settings fields only
inside the scratch process that imports it (as the repository's own unit tests
do with monkeypatch). Nothing is written to disk; importing this module from a
CEG process is forbidden.

Seeding: CompoundE3D.train() draws from an unseeded np.random.default_rng()
(KGE-004 / D1). Until the first agent's repair lands, the adapter seeds it by
wrapping numpy.random.default_rng for the duration of one train() call, the
same work-around the repository tests use (tests/unit/test_kge_compound_e3d.py
monkeypatches default_rng). Entity order still depends on set iteration, so
reproducibility also needs a fixed PYTHONHASHSEED (recorded in the receipt).

Models available without new architecture:
  compound_e3d : default config, head cascade [Rotation, Scale], identity tail
  transe       : same class with config.scoring_mode = "tail" -> both cascades
                 empty -> d = ||h + r - t||, SGD identical to TransE
"""

from __future__ import annotations

import contextlib
import hashlib
import os
from collections.abc import Iterator, Sequence

import numpy as np

CEG_ROOT = os.environ.get("CEG_ROOT", "/home/user/Cognitive.Engine.Graphs")


@contextlib.contextmanager
def scratch_unpark() -> Iterator[None]:
    from engine.config.settings import settings

    prior = (settings.kge_enabled, settings.parked_subsystems_enabled)
    settings.kge_enabled = True
    settings.parked_subsystems_enabled = True
    try:
        yield
    finally:
        settings.kge_enabled, settings.parked_subsystems_enabled = prior


@contextlib.contextmanager
def seeded_default_rng(seed: int) -> Iterator[None]:
    real = np.random.default_rng

    def _seeded(*args: object, **kwargs: object) -> np.random.Generator:
        if not args and not kwargs:
            return real(seed)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    np.random.default_rng = _seeded  # type: ignore[assignment]
    try:
        yield
    finally:
        np.random.default_rng = real  # type: ignore[assignment]


def build_model(kind: str, *, dim: int, lr: float, margin: float, max_epochs: int):  # noqa: ANN201
    from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig

    cfg = CompoundE3DConfig(embedding_dim=dim, learning_rate=lr, margin=margin, max_epochs=max_epochs)
    if kind == "transe":
        cfg.scoring_mode = "tail"  # type: ignore[attr-defined]  # KGE-030: not a declared field
    elif kind != "compound_e3d":
        msg = f"unknown model kind {kind!r}"
        raise ValueError(msg)
    return CompoundE3D(cfg)


def train(model, triples: Sequence[tuple[str, str, str]], *, seed: int, epochs: int) -> dict:  # noqa: ANN001
    with seeded_default_rng(seed):
        return model.train(list(triples), epochs=epochs)


def parameter_digest(model) -> str:  # noqa: ANN001
    h = hashlib.sha256()
    for table in (model._entity_embeddings, model._relation_embeddings):
        for key in sorted(table):
            h.update(key.encode())
            h.update(np.ascontiguousarray(table[key], dtype=np.float64).tobytes())
    for key in sorted(model._head_ops):
        h.update(repr([op.to_dict() if hasattr(op, "to_dict") else repr(op) for op in model._head_ops[key]]).encode())
    return "sha256:" + h.hexdigest()


def negative_distance_scorer(model):  # noqa: ANN001, ANN201
    """Higher is better: -distance (avoids the margin-sigmoid saturation of score_triple)."""

    def score(h: str, r: str, t: str) -> float:
        return -float(model._distance(h, r, t))

    return score


def embedding_diagnostics(model) -> dict[str, float]:  # noqa: ANN001
    e = np.stack([model._entity_embeddings[k] for k in sorted(model._entity_embeddings)])
    norms = np.linalg.norm(e, axis=1)
    unit = e / np.maximum(norms[:, None], 1e-12)
    cos = unit @ unit.T
    iu = np.triu_indices(len(e), 1)
    scales = [op.factor for ops in model._head_ops.values() for op in ops if hasattr(op, "factor")]
    return {
        "n_entities": int(len(e)),
        "norm_mean": float(norms.mean()),
        "norm_min": float(norms.min()),
        "norm_max": float(norms.max()),
        "pairwise_cos_mean": float(cos[iu].mean()),
        "pairwise_cos_p95": float(np.quantile(cos[iu], 0.95)),
        "nonfinite_params": int((~np.isfinite(e)).sum()),
        "scale_min": float(min(scales)) if scales else float("nan"),
        "scale_max": float(max(scales)) if scales else float("nan"),
    }
