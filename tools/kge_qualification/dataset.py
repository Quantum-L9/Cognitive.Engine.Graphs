"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, dataset]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification dataset: the one input shape every qualification run reads.

A dataset is a JSON document (schema ``l9.kge-qualification-dataset.v1``)::

    {"schema": ..., "name": ..., "events": [{"head", "relation", "tail", "t"}],
     "entity_type": {entity: type}, "domains": {relation: {"head_type", "tail_type"}},
     "train_cutoff": int, "valid_cutoff": int, "target_relation": str,
     "labels": {"converted": [...], "outliers": [...], "segment": {entity: int},
                "late": [...]}}

``t`` is the event time from the source of record, never a graph write time
(additional_findings.yaml NF-08). ``labels`` are optional and used only by the
ICP run. The synthetic fixture (tests/fixtures/kge_qualification) produces this
shape, and so must any authorised real export. Loading refuses anything else.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tools.kge_qualification.splits import RelationDomain, TimedTriple, canonical_digest

SCHEMA = "l9.kge-qualification-dataset.v1"


@dataclass(frozen=True)
class Labels:
    converted: tuple[str, ...] = ()
    outliers: tuple[str, ...] = ()
    late: tuple[str, ...] = ()
    segment: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Dataset:
    name: str
    events: tuple[TimedTriple, ...]
    entity_type: dict[str, str]
    domains: dict[str, RelationDomain]
    train_cutoff: int
    valid_cutoff: int
    target_relation: str
    labels: Labels = field(default_factory=Labels)

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "name": self.name,
            "events": [asdict(e) for e in self.events],
            "entity_type": dict(sorted(self.entity_type.items())),
            "domains": {k: asdict(v) for k, v in sorted(self.domains.items())},
            "train_cutoff": self.train_cutoff,
            "valid_cutoff": self.valid_cutoff,
            "target_relation": self.target_relation,
            "labels": {
                "converted": list(self.labels.converted),
                "outliers": list(self.labels.outliers),
                "late": list(self.labels.late),
                "segment": dict(sorted(self.labels.segment.items())),
            },
        }

    @property
    def digest(self) -> str:
        return canonical_digest(self.to_json())


def _require(doc: dict[str, Any], key: str, kind: type) -> Any:
    if key not in doc or not isinstance(doc[key], kind):
        msg = f"dataset: {key!r} missing or not {kind.__name__}"
        raise ValueError(msg)
    return doc[key]


def from_json(doc: dict[str, Any]) -> Dataset:
    """Validate and build a Dataset; refuses unknown schemas and malformed fields."""
    if doc.get("schema") != SCHEMA:
        msg = f"dataset: schema must be {SCHEMA!r}, got {doc.get('schema')!r}"
        raise ValueError(msg)
    events = []
    for i, e in enumerate(_require(doc, "events", list)):
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) for k in ("head", "relation", "tail")):
            msg = f"dataset: event {i} needs string head/relation/tail"
            raise ValueError(msg)
        if not isinstance(e.get("t"), int) or isinstance(e.get("t"), bool):
            msg = f"dataset: event {i} needs an integer event time 't'"
            raise ValueError(msg)
        events.append(TimedTriple(e["head"], e["relation"], e["tail"], e["t"]))
    domains = {
        r: RelationDomain(str(d["head_type"]), str(d["tail_type"])) for r, d in _require(doc, "domains", dict).items()
    }
    target = _require(doc, "target_relation", str)
    if target not in domains:
        msg = f"dataset: target_relation {target!r} has no declared domain"
        raise ValueError(msg)
    raw_labels = doc.get("labels") or {}
    labels = Labels(
        converted=tuple(raw_labels.get("converted", ())),
        outliers=tuple(raw_labels.get("outliers", ())),
        late=tuple(raw_labels.get("late", ())),
        segment={str(k): int(v) for k, v in (raw_labels.get("segment") or {}).items()},
    )
    return Dataset(
        name=_require(doc, "name", str),
        events=tuple(events),
        entity_type={str(k): str(v) for k, v in _require(doc, "entity_type", dict).items()},
        domains=domains,
        train_cutoff=_require(doc, "train_cutoff", int),
        valid_cutoff=_require(doc, "valid_cutoff", int),
        target_relation=target,
        labels=labels,
    )


def load(path: Path) -> Dataset:
    return from_json(json.loads(path.read_text(encoding="utf-8")))
