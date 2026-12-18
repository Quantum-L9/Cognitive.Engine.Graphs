"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, temporal]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification: dataset identity, chronological splits and candidate policies.

Offline evaluation only (docs/kge-audit/deep-audit/qualification-readiness/).
Event time is the only ordering authority. Leakage controls:

* a later event restating an earlier (h, r, t) is a repeat, not a discovery,
  and is dropped from valid/test;
* a valid/test event whose head or tail never appears in train is dropped and
  counted, so cold start is reported as its own slice, never hidden.

An unobserved pair is unknown, never a negative label.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

Triple = tuple[str, str, str]
CANDIDATE_POLICIES = ("uniform", "filtered", "type_compatible")


class LeakageError(ValueError):
    """A split lets future information into training."""


def canonical_digest(obj: Any) -> str:
    """sha256 over canonical JSON (sorted keys, no whitespace)."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=list).encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def triples_digest(triples: Iterable[Triple]) -> str:
    return canonical_digest(sorted(tuple(t) for t in triples))


@dataclass(frozen=True)
class TimedTriple:
    head: str
    relation: str
    tail: str
    t: int  # event time (ordinal); never the write time of a graph record

    def triple(self) -> Triple:
        return (self.head, self.relation, self.tail)


@dataclass(frozen=True)
class RelationDomain:
    """Declared head/tail entity types of a relation."""

    head_type: str
    tail_type: str


@dataclass(frozen=True)
class TemporalSplit:
    train: tuple[Triple, ...]
    valid: tuple[Triple, ...]
    test: tuple[Triple, ...]
    train_cutoff: int
    valid_cutoff: int
    dropped_repeats: int
    dropped_unseen_entities: int
    digest: str


def chronological_split(
    events: Sequence[TimedTriple],
    train_cutoff: int,
    valid_cutoff: int,
    *,
    drop_repeats: bool = True,
    require_seen_entities: bool = True,
) -> TemporalSplit:
    """train: t <= train_cutoff; valid: train_cutoff < t <= valid_cutoff; test: t > valid_cutoff."""
    if not train_cutoff < valid_cutoff:
        msg = "train_cutoff must precede valid_cutoff"
        raise ValueError(msg)
    ordered = sorted(events, key=lambda e: (e.t, e.head, e.relation, e.tail))
    train = [e.triple() for e in ordered if e.t <= train_cutoff]
    seen_triples = set(train)
    train_entities = {x for h, _, t in train for x in (h, t)}
    valid: list[Triple] = []
    test: list[Triple] = []
    repeats = unseen = 0
    for e in ordered:
        if e.t <= train_cutoff:
            continue
        tr = e.triple()
        if drop_repeats and tr in seen_triples:
            repeats += 1
            continue
        if require_seen_entities and (e.head not in train_entities or e.tail not in train_entities):
            unseen += 1
            continue
        (valid if e.t <= valid_cutoff else test).append(tr)
        seen_triples.add(tr)
    digest = canonical_digest(
        {"train": sorted(train), "valid": sorted(valid), "test": sorted(test), "c": [train_cutoff, valid_cutoff]}
    )
    return TemporalSplit(tuple(train), tuple(valid), tuple(test), train_cutoff, valid_cutoff, repeats, unseen, digest)


def assert_no_leakage(split: TemporalSplit, events: Sequence[TimedTriple]) -> None:
    """Raise LeakageError if a train triple first occurs after the cutoff or is also evaluated."""
    first: dict[Triple, int] = {}
    for e in events:
        first[e.triple()] = min(first.get(e.triple(), e.t), e.t)
    late = [tr for tr in split.train if tr not in first or first[tr] > split.train_cutoff]
    if late:
        msg = f"leakage: {len(late)} train triples first occur after train_cutoff"
        raise LeakageError(msg)
    overlap = set(split.train) & (set(split.valid) | set(split.test))
    if overlap:
        msg = f"leakage: {len(overlap)} triples in both train and evaluation"
        raise LeakageError(msg)


def candidate_tails(
    head: str,
    relation: str,
    true_tail: str,
    entities: Sequence[str],
    *,
    policy: str,
    known: set[Triple] | None = None,
    entity_type: Mapping[str, str] | None = None,
    domains: Mapping[str, RelationDomain] | None = None,
) -> list[str]:
    """Candidate tails for ranking ``true_tail``; the true tail is included exactly once.

    uniform          every entity (raw protocol: other true tails count as errors,
                     so it understates every scorer)
    filtered         every entity minus other known-true tails of (head, relation)
    type_compatible  filtered, restricted to the relation's declared tail type
    """
    if policy not in CANDIDATE_POLICIES:
        msg = f"unknown policy {policy!r}"
        raise ValueError(msg)
    pool = list(entities)
    if policy in {"filtered", "type_compatible"}:
        if known is None:
            msg = "filtered policies need the known-positive set"
            raise ValueError(msg)
        pool = [e for e in pool if e == true_tail or (head, relation, e) not in known]
    if policy == "type_compatible":
        if entity_type is None or domains is None or relation not in domains:
            msg = f"type_compatible needs a declared domain for relation {relation!r}"
            raise ValueError(msg)
        want = domains[relation].tail_type
        pool = [e for e in pool if e == true_tail or entity_type.get(e) == want]
    if true_tail not in pool:
        pool.append(true_tail)
    return sorted(set(pool))
