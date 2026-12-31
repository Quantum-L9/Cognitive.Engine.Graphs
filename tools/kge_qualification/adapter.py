"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, parked]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification: drive the EXISTING CompoundE3D class for offline evaluation.

No new embedding architecture. Two arms of one class:

* ``compound_e3d``: the default head cascade [Rotation, Scale] (docs/contracts/KGE_EMBEDDINGS.md);
* ``transe``: the same class with ``scoring_mode = "tail"``, which empties both
  cascades so ``d = ||h + r - t||`` (KGE-030: the attribute is read but undeclared).

Parking is never bypassed here (CEG-KGE-PARK, docs/PARKED_SUBSYSTEMS.md). A run
needs the operator's explicit, process-scoped override
``KGE_ENABLED=true PARKED_SUBSYSTEMS_ENABLED=true``; without it
``require_offline_unpark`` refuses and the CompoundE3D constructor would refuse too.
Nothing here writes settings, the graph or any file other than the receipt.
"""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Iterator, Sequence
from typing import Any

import numpy as np

from tools.kge_qualification.baselines import Scorer
from tools.kge_qualification.splits import Triple

MODEL_KINDS = ("transe", "compound_e3d")
OFFLINE_UNPARK = "KGE_ENABLED=true PARKED_SUBSYSTEMS_ENABLED=true"


class ParkedForQualificationError(RuntimeError):
    """The process was not explicitly un-parked by the operator."""


def require_offline_unpark() -> None:
    """Refuse unless both parking flags are True in this process's settings."""
    from engine.config.settings import settings
    from engine.kge.parked import parked_subsystems_enabled

    if settings.kge_enabled is not True or not parked_subsystems_enabled():
        msg = (
            "KGE is parked (CEG-KGE-PARK). Offline qualification runs only in a process the "
            f"operator starts with {OFFLINE_UNPARK}; no production setting is changed."
        )
        raise ParkedForQualificationError(msg)


@contextlib.contextmanager
def seeded_default_rng(seed: int) -> Iterator[None]:
    """Pin ``np.random.default_rng()`` (calls without a seed, or with ``None``) for one training run.

    CompoundE3D.train draws from an unseeded generator (KGE-004); the existing
    unit tests pin it the same way. Seeding does not remove the set-order
    dependence KGE-004 also names, so receipts record PYTHONHASHSEED.
    """
    real = np.random.default_rng
    pinned = seed

    def _seeded(seed: Any = None) -> np.random.Generator:  # numpy's own signature
        return real(pinned if seed is None else seed)

    np.random.default_rng = _seeded  # type: ignore[assignment]
    try:
        yield
    finally:
        np.random.default_rng = real  # type: ignore[assignment]


def build_model(kind: str, *, dim: int, lr: float, margin: float, max_epochs: int) -> Any:
    """A CompoundE3D configured as one of MODEL_KINDS. Refuses while parked."""
    from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig

    if kind not in MODEL_KINDS:
        msg = f"unknown model kind {kind!r}"
        raise ValueError(msg)
    kwargs: dict[str, Any] = {"embedding_dim": dim, "learning_rate": lr, "margin": margin, "max_epochs": max_epochs}
    declared = "scoring_mode" in CompoundE3DConfig.__dataclass_fields__  # KGE-030 repaired: a validated field
    if kind == "transe" and declared:
        kwargs["scoring_mode"] = "tail"
    cfg = CompoundE3DConfig(**kwargs)
    if kind == "transe" and not declared:
        cfg.scoring_mode = "tail"  # type: ignore[attr-defined]  # fallback until KGE-030 lands
    return CompoundE3D(cfg)


def train(model: Any, triples: Sequence[Triple], *, seed: int, epochs: int) -> dict[str, Any]:
    if hasattr(model.config, "seed"):  # KGE-004 repaired: the declared seed is the authority
        model.config.seed = seed
        result: dict[str, Any] = model.train(list(triples), epochs=epochs)
        return result
    with seeded_default_rng(seed):  # fallback until KGE-004 lands: pin the unseeded default_rng()
        result = model.train(list(triples), epochs=epochs)
    return result


def calibrate(
    model: Any, distances: Sequence[float], labels: Sequence[int], *, split_id: str, negative_policy: str
) -> None:
    """Call ``calibrate_platt``, passing the provenance keywords the engine declares (NF-02 repaired)."""
    import inspect

    declared = inspect.signature(model.calibrate_platt).parameters
    extra = {k: v for k, v in (("split_id", split_id), ("negative_policy", negative_policy)) if k in declared}
    model.calibrate_platt(list(distances), list(labels), **extra)


def parameter_digest(model: Any) -> str:
    """sha256 over entity/relation embeddings and relation operators, in sorted key order."""
    h = hashlib.sha256()
    for table in (model._entity_embeddings, model._relation_embeddings):
        for key in sorted(table):
            h.update(key.encode())
            h.update(np.ascontiguousarray(table[key], dtype=np.float64).tobytes())
    for key in sorted(model._head_ops):
        h.update(repr([op.to_dict() if hasattr(op, "to_dict") else repr(op) for op in model._head_ops[key]]).encode())
    return "sha256:" + h.hexdigest()


def negative_distance_scorer(model: Any) -> Scorer:
    """Higher is better: -distance (avoids the margin-sigmoid saturation of score_triple, KGE-007)."""

    def score(h: str, r: str, t: str) -> float:
        return -float(model._distance(h, r, t))

    return score


def embedding_diagnostics(model: Any) -> dict[str, float]:
    e = np.stack([model._entity_embeddings[k] for k in sorted(model._entity_embeddings)])
    norms = np.linalg.norm(e, axis=1)
    unit = e / np.maximum(norms[:, None], 1e-12)
    cos = unit @ unit.T
    iu = np.triu_indices(len(e), 1)
    scales = [op.factor for ops in model._head_ops.values() for op in ops if hasattr(op, "factor")]
    return {
        "n_entities": len(e),
        "norm_mean": float(norms.mean()),
        "norm_min": float(norms.min()),
        "norm_max": float(norms.max()),
        "cos_mean": float(cos[iu].mean()) if iu[0].size else float("nan"),
        "nonfinite": int((~np.isfinite(e)).sum()),
        "scale_min": float(min(scales)) if scales else float("nan"),
        "scale_max": float(max(scales)) if scales else float("nan"),
    }
