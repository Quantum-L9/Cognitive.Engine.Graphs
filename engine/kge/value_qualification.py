"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, qualification]
owner: engine-team
status: active
--- /L9_META ---

Qualification-only value experiments for KGE.

The evaluator compares supplied ranked candidates against simple baselines for
Quantum Match or engineering-relationship hypotheses. It never writes graph,
dependency, governance, or commercial state. Missing or incomplete outcome
labels produce an explicit ``Unknown`` result rather than a fabricated lift.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


class ValueQualificationError(ValueError):
    """A value experiment violates its identity or comparison contract."""


@dataclass(frozen=True)
class ValueExperimentManifest:
    experiment: str
    tenant: str
    dataset_id: str
    train_cutoff: str
    test_cutoff: str
    label_provenance: str
    authorization_status: str = "authorized"
    authoritative_writes: bool = False

    def __post_init__(self) -> None:
        if self.experiment not in {"quantum_match", "engineering_relationships"}:
            raise ValueQualificationError("experiment must be quantum_match or engineering_relationships")
        if not self.tenant or not self.dataset_id or not self.label_provenance:
            raise ValueQualificationError("tenant, dataset_id, and label_provenance are required")
        if self.authorization_status != "authorized":
            raise ValueQualificationError("an authorized value-experiment manifest is required")
        if not self.train_cutoff or not self.test_cutoff or self.train_cutoff >= self.test_cutoff:
            raise ValueQualificationError("train_cutoff must precede test_cutoff")
        if self.authoritative_writes:
            raise ValueQualificationError("value experiments must not write authoritative state")


@dataclass(frozen=True)
class ValueCandidate:
    query_id: str
    candidate_id: str
    rank: int
    score: float
    outcome_success: bool | None
    investigation_cost: float = 1.0

    def __post_init__(self) -> None:
        if not self.query_id or not self.candidate_id or self.rank < 1:
            raise ValueQualificationError("candidate identity and positive rank are required")
        if self.investigation_cost <= 0:
            raise ValueQualificationError("investigation_cost must be positive")


def evaluate_value_matrix(
    manifest: ValueExperimentManifest,
    models: Mapping[str, Sequence[ValueCandidate]],
    *,
    baseline_model: str,
    k: int = 10,
) -> dict[str, object]:
    """Evaluate incremental value against a simple baseline.

    Every model must describe the same query/candidate universe. For complete
    labels, the result reports precision@k, recall@k, successful discoveries
    not found by the baseline, and success-per-investigation-cost. If any
    candidate label is unknown, metrics are returned as ``Unknown``. This is a
    value witness, not a causal or commercial-margin claim.
    """
    if k < 1:
        raise ValueQualificationError("k must be positive")
    if baseline_model not in models:
        raise ValueQualificationError("baseline_model must be present in models")
    if not models:
        raise ValueQualificationError("at least one model is required")
    normalized: dict[str, dict[tuple[str, str], ValueCandidate]] = {}
    universe: set[tuple[str, str]] | None = None
    for name, rows in models.items():
        indexed: dict[tuple[str, str], ValueCandidate] = {}
        for row in rows:
            key = (row.query_id, row.candidate_id)
            if key in indexed:
                raise ValueQualificationError(f"duplicate query/candidate in model {name!r}")
            indexed[key] = row
        if not indexed:
            raise ValueQualificationError(f"model {name!r} has no candidates")
        if universe is None:
            universe = set(indexed)
        elif set(indexed) != universe:
            raise ValueQualificationError("all models must use the identical query/candidate universe")
        normalized[name] = indexed
    if universe is None:  # unreachable: models is non-empty and every model sets or matches the universe
        raise ValueQualificationError("at least one model is required")
    labels_complete = all(
        row.outcome_success is not None for indexed in normalized.values() for row in indexed.values()
    )
    result: dict[str, object] = {
        "schema": "ceg.kge-value-qualification/v1",
        "status": "computed" if labels_complete else "Unknown",
        "experiment": manifest.experiment,
        "tenant": manifest.tenant,
        "dataset_id": manifest.dataset_id,
        "label_provenance": manifest.label_provenance,
        "k": k,
        "baseline_model": baseline_model,
        "authoritative_writes": False,
        "causal_claim": False,
        "estimated_opportunity_separate_from_realized_margin": True,
        "models": {},
    }
    if not labels_complete:
        result["unknown_reason"] = "one or more candidate outcome labels are Unknown"
        for name in normalized:
            result["models"][name] = {"status": "Unknown"}  # type: ignore[index]
        return result

    def top_k(indexed: Mapping[tuple[str, str], ValueCandidate]) -> dict[str, list[ValueCandidate]]:
        by_query: dict[str, list[ValueCandidate]] = {}
        for row in indexed.values():
            by_query.setdefault(row.query_id, []).append(row)
        return {
            query: sorted(rows, key=lambda item: (item.rank, item.candidate_id))[:k] for query, rows in by_query.items()
        }

    baseline_top = top_k(normalized[baseline_model])
    all_successes = {key for key, row in normalized[baseline_model].items() if row.outcome_success}
    for name, indexed in normalized.items():
        selected = top_k(indexed)
        selected_keys = {(query, row.candidate_id) for query, rows in selected.items() for row in rows}
        baseline_keys = {(query, row.candidate_id) for query, rows in baseline_top.items() for row in rows}
        successes = {key for key in selected_keys if indexed[key].outcome_success}
        new_successes = successes - {key for key in baseline_keys if normalized[baseline_model][key].outcome_success}
        cost = sum(indexed[key].investigation_cost for key in selected_keys)
        query_count = len(selected)
        known_success_count = len(all_successes | {key for key, row in indexed.items() if row.outcome_success})
        result["models"][name] = {  # type: ignore[index]
            "status": "computed",
            "query_count": query_count,
            "successes_at_k": len(successes),
            "precision_at_k": round(len(successes) / max(len(selected_keys), 1), 6),
            "recall_at_k": round(len(successes) / max(known_success_count, 1), 6),
            "new_successful_relationships": len(new_successes),
            "investigation_cost": round(cost, 6),
            "successes_per_investigation_cost": round(len(successes) / max(cost, 1e-12), 6),
            "incremental_successes_vs_baseline": len(new_successes),
        }
    return result


__all__ = [
    "ValueCandidate",
    "ValueExperimentManifest",
    "ValueQualificationError",
    "evaluate_value_matrix",
]
