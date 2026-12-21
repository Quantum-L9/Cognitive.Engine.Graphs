"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge, qualification]
tags: [kge, qualification, parked-safe]
owner: engine-team
status: active
--- /L9_META ---

Non-production KGE qualification contracts.

This module contains pure evaluation and receipt functions. It never constructs,
trains, or runs CompoundE3D and therefore does not bypass the KGE parking gate.
Unknown data or runtime evidence is represented explicitly as ``"Unknown"``.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from typing import Any

import numpy as np

from engine.utils.security import tenant_id_defect


@dataclass(frozen=True)
class LinkPredictionExample:
    """One temporal link-prediction query with its filtered candidate universe."""

    head: str
    relation: str
    positive_tail: str
    candidates: tuple[str, ...]
    known_positive_tails: tuple[str, ...] = ()
    split: str = "validation"
    snapshot: str = "Unknown"

    def __post_init__(self) -> None:
        if not self.head or not self.relation or not self.positive_tail:
            raise ValueError("link-prediction identities must be non-empty")
        if self.positive_tail not in self.candidates:
            raise ValueError("positive_tail must be present in candidates")
        if self.split not in {"validation", "test"}:
            raise ValueError("split must be validation or test")


@dataclass(frozen=True)
class LinkPredictionMetrics:
    """Filtered ranking metrics for a fixed query set."""

    query_count: int
    evaluated_count: int
    filtered_mrr: float
    hits_at_1: float
    hits_at_3: float
    hits_at_10: float
    objective_name: str
    split: str
    snapshot: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": "computed",
            "query_count": self.query_count,
            "evaluated_count": self.evaluated_count,
            "filtered_mrr": self.filtered_mrr,
            "hits_at_1": self.hits_at_1,
            "hits_at_3": self.hits_at_3,
            "hits_at_10": self.hits_at_10,
            "objective_name": self.objective_name,
            "split": self.split,
            "snapshot": self.snapshot,
        }


def evaluate_filtered_link_prediction(
    examples: Sequence[LinkPredictionExample],
    score: Callable[[str, str, str], float],
    *,
    objective_name: str = "compound_e3d_filtered_link_prediction",
) -> LinkPredictionMetrics:
    """Evaluate deterministic filtered MRR and Hits@K without touching a model.

    Higher scores rank first. Other known positives are removed from the
    candidate set before ranking, while the query's own positive is retained.
    Ties are broken by candidate ID so independent processes produce the same
    receipt.
    """
    if not examples:
        raise ValueError("at least one link-prediction example is required")
    reciprocal_ranks: list[float] = []
    hits = {1: 0, 3: 0, 10: 0}
    snapshots = {example.snapshot for example in examples}
    splits = {example.split for example in examples}
    if len(splits) != 1:
        raise ValueError("all examples must use one split")
    if len(snapshots) != 1:
        raise ValueError("all examples must use one validation snapshot")
    for example in examples:
        filtered = set(example.known_positive_tails) - {example.positive_tail}
        candidates = sorted(set(example.candidates) - filtered | {example.positive_tail})
        scored: list[tuple[float, str]] = []
        for candidate in candidates:
            value = float(score(example.head, example.relation, candidate))
            if not isfinite(value):
                raise ValueError("link-prediction scores must be finite")
            scored.append((value, candidate))
        ranked = sorted(scored, key=lambda item: (-item[0], item[1]))
        rank = next(
            (index for index, (_, candidate) in enumerate(ranked, start=1) if candidate == example.positive_tail), None
        )
        if rank is None:
            raise ValueError("positive tail disappeared during filtered ranking")
        reciprocal_ranks.append(1.0 / rank)
        for k in hits:
            hits[k] += int(rank <= k)
    count = len(reciprocal_ranks)
    return LinkPredictionMetrics(
        query_count=len(examples),
        evaluated_count=count,
        filtered_mrr=round(float(np.mean(reciprocal_ranks)), 6),
        hits_at_1=round(hits[1] / count, 6),
        hits_at_3=round(hits[3] / count, 6),
        hits_at_10=round(hits[10] / count, 6),
        objective_name=objective_name,
        split=next(iter(splits)),
        snapshot=next(iter(snapshots)) if len(snapshots) == 1 else "Unknown",
    )


def _finite_vectors(vectors: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    clean: dict[str, np.ndarray] = {}
    for entity_id, vector in vectors.items():
        value = np.asarray(vector, dtype=np.float64)
        if value.ndim != 1 or not value.size or not np.all(np.isfinite(value)):
            raise ValueError(f"embedding for {entity_id!r} must be a finite vector")
        clean[entity_id] = value
    return clean


def build_icp_profile(
    embeddings: Mapping[str, np.ndarray],
    account_ids: Sequence[str],
    *,
    weights: Mapping[str, float] | None = None,
    segments: Mapping[str, str] | None = None,
    segment: str | None = None,
    outlier_policy: str = "none",
    trim_fraction: float = 0.0,
) -> dict[str, Any]:
    """Build an explicit ICP profile for a non-production experiment.

    ``none`` is the existing homogeneous arithmetic-centroid baseline. The
    ``trimmed_norm`` policy removes the largest residuals deterministically.
    Segments are isolated before aggregation; weighted centroids use positive
    finite weights. The returned profile includes dispersion and uncertainty
    fields rather than hiding them behind a scalar centroid.
    """
    clean = _finite_vectors(embeddings)
    ids = list(dict.fromkeys(account_ids))
    if not ids:
        raise ValueError("account_ids must be non-empty")
    missing = sorted(set(ids) - set(clean))
    if missing:
        raise ValueError(f"unknown account IDs: {missing}")
    if outlier_policy not in {"none", "trimmed_norm"}:
        raise ValueError("outlier_policy must be none or trimmed_norm")
    if not 0.0 <= trim_fraction < 0.5:
        raise ValueError("trim_fraction must be in [0, 0.5)")
    if segments is not None and segment is not None:
        ids = [entity_id for entity_id in ids if segments.get(entity_id) == segment]
        if not ids:
            raise ValueError(f"segment {segment!r} has no cohort members")
    selected = [clean[entity_id] for entity_id in ids]
    if weights is None:
        numeric_weights = np.ones(len(ids), dtype=np.float64)
    else:
        numeric_weights = np.array([weights.get(entity_id, 0.0) for entity_id in ids], dtype=np.float64)
        if not np.all(np.isfinite(numeric_weights)) or np.any(numeric_weights <= 0):
            raise ValueError("weights must be finite and strictly positive for every selected entity")
    matrix = np.stack(selected)
    baseline = np.average(matrix, axis=0, weights=numeric_weights)
    residuals = np.linalg.norm(matrix - baseline, axis=1)
    keep = np.ones(len(ids), dtype=bool)
    if outlier_policy == "trimmed_norm" and trim_fraction:
        remove = int(np.floor(len(ids) * trim_fraction))
        if remove >= len(ids):
            raise ValueError("trim_fraction removes the complete cohort")
        order = sorted(range(len(ids)), key=lambda index: (-float(residuals[index]), ids[index]))
        keep[order[:remove]] = False
        matrix = matrix[keep]
        numeric_weights = numeric_weights[keep]
        ids = [entity_id for index, entity_id in enumerate(ids) if keep[index]]
        baseline = np.average(matrix, axis=0, weights=numeric_weights)
        residuals = np.linalg.norm(matrix - baseline, axis=1)
    variance = np.average((matrix - baseline) ** 2, axis=0, weights=numeric_weights)
    leave_one_out: dict[str, float] = {}
    for index, entity_id in enumerate(ids):
        if len(ids) < 2:
            leave_one_out[entity_id] = 0.0
            continue
        remaining = np.delete(matrix, index, axis=0)
        remaining_weights = np.delete(numeric_weights, index)
        alternate = np.average(remaining, axis=0, weights=remaining_weights)
        leave_one_out[entity_id] = round(float(np.linalg.norm(alternate - baseline)), 6)
    return {
        "status": "computed",
        "centroid": baseline.tolist(),
        "entity_ids": ids,
        "segment": segment or "Unknown",
        "weighting": "uniform" if weights is None else "explicit_positive",
        "outlier_policy": outlier_policy,
        "trim_fraction": trim_fraction,
        "sample_count": len(ids),
        "dispersion_mean": round(float(np.mean(residuals)), 6),
        "dispersion_max": round(float(np.max(residuals)), 6),
        "per_dimension_variance": [round(float(value), 6) for value in variance],
        "leave_one_out_shift": leave_one_out,
        "uncertainty": {
            "method": "weighted_population_variance",
            "status": "computed",
        },
    }


def _sha256_json(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(payload).hexdigest()


def build_qualification_manifest(
    *,
    tenant: str,
    model_id: str,
    spec_digest: str,
    graph_snapshot_fingerprint: str,
    seed: int,
    train_snapshot: str,
    validation_snapshot: str,
    dataset_ids: Sequence[str],
) -> dict[str, Any]:
    """Build the identity-bound, reproducible qualification manifest."""
    if not tenant or not model_id or not spec_digest or not graph_snapshot_fingerprint:
        raise ValueError("tenant, model_id, spec_digest, and graph_snapshot_fingerprint are required")
    defect = tenant_id_defect(tenant)
    if defect is not None:
        msg = f"qualification manifest refused: {defect}"
        raise ValueError(msg)
    if seed < 0:
        msg = f"qualification seed must be non-negative, got {seed}"
        raise ValueError(msg)
    if train_snapshot == validation_snapshot:
        raise ValueError("training and validation snapshots must be distinct")
    return {
        "schema": "ceg.kge-qualification-manifest/v1",
        "tenant": tenant,
        "model_id": model_id,
        "spec_digest": spec_digest,
        "graph_snapshot_fingerprint": graph_snapshot_fingerprint,
        "seed": seed,
        "train_snapshot": train_snapshot,
        "validation_snapshot": validation_snapshot,
        "dataset_ids": sorted(set(dataset_ids)),
        "runtime": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "numpy": importlib.metadata.version("numpy"),
            "scipy": importlib.metadata.version("scipy"),
        },
    }


def build_qualification_receipt(
    manifest: Mapping[str, Any],
    *,
    metrics: Mapping[str, Any] | None = None,
    icp_profile: Mapping[str, Any] | None = None,
    resource_measurements: Mapping[str, Any] | None = None,
    economic_outcome: Any = "Unknown",
) -> dict[str, Any]:
    """Build a qualification receipt with explicit unknowns and no fake pass."""
    metric_payload = dict(metrics) if metrics is not None else {"status": "Unknown"}
    icp_payload = dict(icp_profile) if icp_profile is not None else {"status": "Unknown"}
    resources = dict(resource_measurements) if resource_measurements is not None else {"status": "Unknown"}
    required = (metric_payload, icp_payload, resources)
    verdict = "qualified" if all(payload.get("status") == "computed" for payload in required) else "incomplete"
    receipt = {
        "schema": "ceg.kge-qualification-receipt/v1",
        "created_at": datetime.now(UTC).isoformat(),
        "manifest": dict(manifest),
        "manifest_digest": _sha256_json(manifest),
        "metrics": metric_payload,
        "icp": icp_payload,
        "resources": resources,
        "economic_outcome": economic_outcome,
        "verdict": verdict,
        "production_activation": "disabled",
        "unknowns": [
            "economic_outcome" if economic_outcome == "Unknown" else None,
            "resource_measurements" if resource_measurements is None else None,
            "metrics" if metrics is None else None,
            "icp_profile" if icp_profile is None else None,
        ],
    }
    receipt["unknowns"] = [item for item in receipt["unknowns"] if item is not None]
    return receipt


def runtime_identity() -> dict[str, str]:
    """Expose the interpreter identity for qualification diagnostics."""
    return {"python": sys.executable, "version": platform.python_version()}
