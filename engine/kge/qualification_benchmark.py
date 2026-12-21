"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, qualification, benchmark]
owner: engine-team
status: active
--- /L9_META ---

Qualification-only temporal benchmarking contracts.

This module is deliberately separate from production KGE lifecycle code. It
requires an authorized, tenant-bound manifest before materializing examples and
implements a small independent TransE baseline for apples-to-apples synthetic
or authorized qualification experiments. It never changes feature gates,
parked-state behavior, graph state, or production scores.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from engine.kge.qualification import LinkPredictionExample, LinkPredictionMetrics, evaluate_filtered_link_prediction
from engine.utils.security import tenant_id_defect


@dataclass(frozen=True)
class TemporalTriple:
    """One immutable, tenant-scoped positive relationship observation."""

    event_id: str
    tenant: str
    timestamp: str
    head: str
    relation: str
    tail: str

    def parsed_timestamp(self) -> datetime:
        value = self.timestamp.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("timestamps must include an explicit timezone")
        return parsed

    def key(self) -> tuple[str, str, str]:
        return self.head, self.relation, self.tail


@dataclass(frozen=True)
class TemporalBenchmarkManifest:
    """Authorized identity and cutoff contract for a qualification run."""

    tenant: str
    dataset_id: str
    snapshot_id: str
    train_cutoff: str
    validation_cutoff: str
    test_cutoff: str
    candidate_entity_ids: tuple[str, ...]
    authorization_status: str = "authorized"

    def __post_init__(self) -> None:
        if not self.tenant or not self.dataset_id or not self.snapshot_id:
            raise ValueError("tenant, dataset_id, and snapshot_id are required")
        defect = tenant_id_defect(self.tenant)
        if defect is not None:
            msg = f"temporal benchmark manifest refused: {defect}"
            raise ValueError(msg)
        if self.authorization_status != "authorized":
            raise ValueError("an authorized manifest is required for materialization")
        cutoffs = [self._parse(value) for value in (self.train_cutoff, self.validation_cutoff, self.test_cutoff)]
        if not cutoffs[0] < cutoffs[1] < cutoffs[2]:
            raise ValueError("train_cutoff < validation_cutoff < test_cutoff is required")
        ids = tuple(dict.fromkeys(self.candidate_entity_ids))
        if not ids or any(not value for value in ids):
            raise ValueError("candidate_entity_ids must be non-empty and stable")
        object.__setattr__(self, "candidate_entity_ids", tuple(sorted(ids)))

    @staticmethod
    def _parse(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("cutoffs must include an explicit timezone")
        return parsed

    def as_dict(self) -> dict[str, object]:
        return {
            "schema": "ceg.kge-temporal-benchmark-manifest/v1",
            "tenant": self.tenant,
            "dataset_id": self.dataset_id,
            "snapshot_id": self.snapshot_id,
            "train_cutoff": self.train_cutoff,
            "validation_cutoff": self.validation_cutoff,
            "test_cutoff": self.test_cutoff,
            "candidate_entity_ids": list(self.candidate_entity_ids),
            "authorization_status": self.authorization_status,
        }


@dataclass(frozen=True)
class TemporalBenchmarkSplits:
    manifest: TemporalBenchmarkManifest
    train: tuple[TemporalTriple, ...]
    validation: tuple[TemporalTriple, ...]
    test: tuple[TemporalTriple, ...]
    validation_examples: tuple[LinkPredictionExample, ...]
    test_examples: tuple[LinkPredictionExample, ...]


def materialize_temporal_splits(
    events: Iterable[TemporalTriple], manifest: TemporalBenchmarkManifest
) -> TemporalBenchmarkSplits:
    """Create chronological, leakage-checked train/validation/test examples.

    Events are required to belong to the manifest tenant and candidate universe.
    Training contains events strictly before the train cutoff; validation and
    test occupy disjoint chronological intervals. Candidate IDs come only from
    the authorized manifest, never from future events. Filtering knowledge for
    each split is bounded by that split's cutoff.
    """
    ordered = sorted(events, key=lambda event: (event.parsed_timestamp(), event.event_id))
    candidate_ids = set(manifest.candidate_entity_ids)
    seen_ids: set[str] = set()
    for event in ordered:
        if not event.event_id or event.event_id in seen_ids:
            raise ValueError("event IDs must be non-empty and unique")
        seen_ids.add(event.event_id)
        if event.tenant != manifest.tenant:
            raise ValueError("events must match the authorized tenant")
        if event.head not in candidate_ids or event.tail not in candidate_ids:
            raise ValueError("event entity is outside the authorized candidate universe")

    train_cutoff = manifest._parse(manifest.train_cutoff)
    validation_cutoff = manifest._parse(manifest.validation_cutoff)
    test_cutoff = manifest._parse(manifest.test_cutoff)
    train = tuple(event for event in ordered if event.parsed_timestamp() < train_cutoff)
    validation = tuple(event for event in ordered if train_cutoff <= event.parsed_timestamp() < validation_cutoff)
    test = tuple(event for event in ordered if validation_cutoff <= event.parsed_timestamp() < test_cutoff)

    def examples_for(
        events_in_split: Sequence[TemporalTriple], split: str, cutoff: datetime
    ) -> tuple[LinkPredictionExample, ...]:
        visible = {event.key() for event in ordered if event.parsed_timestamp() < cutoff}
        known_by_query: dict[tuple[str, str], set[str]] = {}
        for head, relation, tail in sorted(visible):
            known_by_query.setdefault((head, relation), set()).add(tail)
        snapshot = f"{manifest.snapshot_id}:{split}"
        return tuple(
            LinkPredictionExample(
                head=event.head,
                relation=event.relation,
                positive_tail=event.tail,
                candidates=manifest.candidate_entity_ids,
                known_positive_tails=tuple(sorted(known_by_query[(event.head, event.relation)])),
                split=split,
                snapshot=snapshot,
            )
            for event in sorted(events_in_split, key=lambda item: (item.parsed_timestamp(), item.event_id))
        )

    return TemporalBenchmarkSplits(
        manifest=manifest,
        train=train,
        validation=validation,
        test=test,
        validation_examples=examples_for(validation, "validation", validation_cutoff),
        test_examples=examples_for(test, "test", test_cutoff),
    )


@dataclass(frozen=True)
class TransEConfig:
    """Small deterministic baseline configuration for qualification experiments."""

    embedding_dim: int = 16
    epochs: int = 25
    learning_rate: float = 0.05
    margin: float = 1.0

    def __post_init__(self) -> None:
        if self.embedding_dim < 1 or self.epochs < 1 or self.learning_rate <= 0 or self.margin <= 0:
            raise ValueError("TransE configuration values must be positive")


class TransEBaseline:
    """Independent, deterministic TransE implementation for non-production use."""

    def __init__(self, config: TransEConfig | None = None, *, seed: int = 0) -> None:
        self.config = config or TransEConfig()
        self.seed = seed
        self.entity_embeddings: dict[str, np.ndarray] = {}
        self.relation_embeddings: dict[str, np.ndarray] = {}
        self.loss_curve: list[float] = []
        self._known_tails: dict[tuple[str, str], set[str]] = {}

    def fit(self, triples: Sequence[TemporalTriple], *, entity_ids: Sequence[str] | None = None) -> TransEBaseline:
        if not triples:
            raise ValueError("at least one training triple is required")
        entities = sorted(set(entity_ids or ()) | {item.head for item in triples} | {item.tail for item in triples})
        if not entities:
            raise ValueError("entity_ids must not be empty")
        relations = sorted({item.relation for item in triples})
        rng = np.random.default_rng(self.seed)
        self.entity_embeddings = {item: rng.normal(0.0, 0.1, self.config.embedding_dim) for item in entities}
        self.relation_embeddings = {item: rng.normal(0.0, 0.1, self.config.embedding_dim) for item in relations}
        self._known_tails = {}
        for item in triples:
            self._known_tails.setdefault((item.head, item.relation), set()).add(item.tail)
        ordered = sorted(triples, key=lambda item: (item.head, item.relation, item.tail, item.event_id))
        all_entities = tuple(entities)
        for _epoch in range(self.config.epochs):
            total = 0.0
            for index, item in enumerate(ordered):
                negative_tail = self._negative_tail(item, all_entities, index)
                positive_distance = self._distance(item.head, item.relation, item.tail)
                negative_distance = self._distance(item.head, item.relation, negative_tail)
                loss = max(0.0, self.config.margin + positive_distance - negative_distance)
                total += loss
                if loss:
                    self._update(
                        item.head,
                        item.relation,
                        item.tail,
                        negative_tail,
                        positive_distance=positive_distance,
                        negative_distance=negative_distance,
                    )
            self.loss_curve.append(round(total / len(ordered), 10))
        return self

    def _negative_tail(self, item: TemporalTriple, entities: tuple[str, ...], index: int) -> str:
        allowed = [
            candidate for candidate in entities if candidate not in self._known_tails[(item.head, item.relation)]
        ]
        if not allowed:
            raise ValueError("training data has no valid filtered negative tail")
        return allowed[index % len(allowed)]

    def _distance(self, head: str, relation: str, tail: str) -> float:
        return float(
            np.linalg.norm(
                self.entity_embeddings[head] + self.relation_embeddings[relation] - self.entity_embeddings[tail]
            )
        )

    def _update(
        self,
        head: str,
        relation: str,
        positive_tail: str,
        negative_tail: str,
        *,
        positive_distance: float,
        negative_distance: float,
    ) -> None:
        del positive_distance, negative_distance
        h = self.entity_embeddings[head]
        r = self.relation_embeddings[relation]
        p = self.entity_embeddings[positive_tail]
        n = self.entity_embeddings[negative_tail]
        positive = h + r - p
        negative = h + r - n
        positive_grad = positive / max(float(np.linalg.norm(positive)), 1e-12)
        negative_grad = negative / max(float(np.linalg.norm(negative)), 1e-12)
        step = self.config.learning_rate
        h -= step * (positive_grad - negative_grad)
        r -= step * positive_grad
        p += step * positive_grad
        n -= step * negative_grad

    def score(self, head: str, relation: str, tail: str) -> float:
        if (
            head not in self.entity_embeddings
            or relation not in self.relation_embeddings
            or tail not in self.entity_embeddings
        ):
            raise KeyError("TransE score identity is not in the fitted training vocabulary")
        return -self._distance(head, relation, tail)

    def evaluate(self, examples: Sequence[LinkPredictionExample]) -> LinkPredictionMetrics:
        if not self.entity_embeddings:
            raise ValueError("fit must be called before evaluation")
        return evaluate_filtered_link_prediction(examples, self.score, objective_name="transe_filtered_link_prediction")

    def replay_digest(self) -> dict[str, object]:
        """Return deterministic evidence fields without claiming qualification."""
        return {
            "seed": self.seed,
            "embedding_dim": self.config.embedding_dim,
            "epochs": self.config.epochs,
            "loss_curve": list(self.loss_curve),
            "entity_parameter_hash": _parameter_hash(self.entity_embeddings),
            "relation_parameter_hash": _parameter_hash(self.relation_embeddings),
        }


def _parameter_hash(parameters: Mapping[str, np.ndarray]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for key in sorted(parameters):
        digest.update(key.encode())
        digest.update(np.asarray(parameters[key], dtype=np.float64).tobytes())
    return digest.hexdigest()


__all__ = [
    "TemporalBenchmarkManifest",
    "TemporalBenchmarkSplits",
    "TemporalTriple",
    "TransEBaseline",
    "TransEConfig",
    "materialize_temporal_splits",
]
