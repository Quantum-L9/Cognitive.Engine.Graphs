"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [health, engines]
tags: [health, evidence-gaps, match, enrichment]
owner: engine-team
status: active
--- /L9_META ---

Field-level evidence gaps of a match (WP2.1, ``match_evidence_gap_fields_enabled``).

``missing_evidence`` names scoring dimensions. A consumer that wants to research the
missing facts needs the stored fields behind them, and must not rebuild the scoring
model to find them. This module resolves, for one match direction, which fields the
scoring compiler and the gate compiler read. It lists per row the candidate fields
whose value is missing (``evidence_gaps``), and once per match the request fields that
resolved to null (``query_evidence_gaps``).

Nothing here decides what a dimension or a gate reads:

* dimension -> property is ``ScoringAssembler.dimension_source`` (the resolution
  ``absent_sources`` is compiled from);
* gate -> property is the operand record of ``GateCompiler.compile_all_gates``
  (``last_null_pass_candidate_props``, ``last_null_fail_candidate_props``,
  ``last_null_checked_params``);
* the priority is ``gap_priority_score``, the arithmetic health ranks its
  enrichment targets with, over the weight this match applied to each dimension
  (``ScoringAssembler.last_effective_weights``).

A gap is listed only when the value is missing: a property that is null on the
returned candidate node, or a declared request parameter that resolved to null. A
gate that failed on a known value is not a gap, and a present value is never listed.
Field names only: no value is read into an entry.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from engine.config.schema import DomainSpec, ManagedByType
from engine.gates.compiler import GateCompiler
from engine.health.gap_prioritizer import gap_priority_score
from engine.scoring.assembler import ScoringAssembler

OWNER_CANDIDATE = "candidate"
OWNER_QUERY = "query"
SOURCE_DIMENSION = "dimension"
SOURCE_GATE = "gate"

# A property one of these writes is produced inside the platform, not found by research.
_COMPUTED_MANAGERS: frozenset[ManagedByType] = frozenset(
    {ManagedByType.GDS, ManagedByType.COMPUTED, ManagedByType.CUSTOMAGGREGATION}
)


@dataclass(frozen=True)
class DimensionRead:
    """One active scoring dimension and the stored candidate properties its score reads."""

    name: str
    weight: float  # magnitude of the coefficient this match applied to the dimension (never negative)
    fields: tuple[str, ...]  # candidate properties; empty when the source is not a stored candidate property
    graph_computed: bool


@dataclass(frozen=True)
class EvidenceGapPlan:
    """What one match direction reads, resolved once per match and applied to every row."""

    candidate_label: str
    dimensions: tuple[DimensionRead, ...]
    null_pass_props: Mapping[str, tuple[str, ...]]
    null_fail_props: Mapping[str, tuple[str, ...]]
    researchable_candidate_fields: frozenset[str]
    # The request side belongs to the match, not to a row: built once, reported once
    # (``query_evidence_gaps``).
    query_gaps: tuple[dict[str, Any], ...] = ()


@dataclass
class _Gap:
    """One (owner, field) entry while its readers are being merged."""

    gates: list[str] = field(default_factory=list)
    dimensions: list[DimensionRead] = field(default_factory=list)


def researchable_properties(domain_spec: DomainSpec, node_label: str | None) -> frozenset[str]:
    """The properties of ``node_label`` an outside researcher could supply.

    Declared on the node in the ontology, not managed by a computation
    (``managedby`` gds / computed / customaggregation) and not the write property
    of a GDS job. An undeclared property cannot be synced, so it is never listed.
    """
    node = next((n for n in domain_spec.ontology.nodes if n.label == node_label), None)
    if node is None:
        return frozenset()
    graph_written = {job.writeproperty for job in domain_spec.gdsjobs if job.writeproperty}
    return frozenset(
        prop.name
        for prop in node.properties
        if prop.managedby not in _COMPUTED_MANAGERS and prop.name not in graph_written
    )


def build_evidence_gap_plan(
    domain_spec: DomainSpec,
    scoring_assembler: ScoringAssembler,
    gate_compiler: GateCompiler,
    *,
    candidate_label: str,
    match_direction: str,
    active_dimensions: Collection[str],
    resolved_query: Mapping[str, Any],
    effective_weights: Mapping[str, Any] | None = None,
) -> EvidenceGapPlan:
    """Resolve the fields this match direction reads.

    ``gate_compiler`` is the compiler whose ``compile_all_gates(match_direction)`` built
    the match's WHERE clause, and ``active_dimensions`` the dimensions its scoring clause
    projected. ``effective_weights`` is the coefficient per dimension that clause applied
    (``ScoringAssembler.last_effective_weights``); see ``_dimension_weight``.
    """
    active = set(active_dimensions)
    applied = effective_weights or {}
    dimensions: list[DimensionRead] = []
    for dim in scoring_assembler.scoring_spec.dimensions:
        if dim.name not in active:
            continue
        source = scoring_assembler.dimension_source(dim)
        weight = _dimension_weight(applied.get(dim.name), float(dim.defaultweight))
        dimensions.append(DimensionRead(dim.name, weight, source.candidate_properties, source.graph_computed))
    return EvidenceGapPlan(
        candidate_label=candidate_label,
        dimensions=tuple(dimensions),
        null_pass_props=gate_compiler.last_null_pass_candidate_props,
        null_fail_props=gate_compiler.last_null_fail_candidate_props,
        researchable_candidate_fields=researchable_properties(domain_spec, candidate_label),
        query_gaps=_query_gaps(domain_spec, gate_compiler, match_direction, resolved_query),
    )


def _dimension_weight(applied: Any, default: float) -> float:
    """The score weight one dimension carries in this match, for ``priority_score``.

    The magnitude of the coefficient the score expression applied to the dimension: the
    request override or spec default, times a learned multiplier (renormalised as the
    scorer does), or the learned penalty ``-penalty_factor``, whose magnitude counts
    because a penalised dimension still moves the score by that much. It is the weight
    ``known_weight_fraction`` gives the dimension. A dimension the match projected
    without a score term carries 0. One with no applied coefficient (not a finite
    number) falls back to the spec ``defaultweight``.
    """
    if isinstance(applied, bool) or not isinstance(applied, (int, float)) or not math.isfinite(applied):
        return abs(default)
    return abs(float(applied))


def _query_gaps(
    domain_spec: DomainSpec,
    gate_compiler: GateCompiler,
    match_direction: str,
    resolved_query: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    """Declared request fields a gate null-checks that resolved to null.

    Only a ``queryschema`` field counts (a derived parameter is not a stored field),
    and only when the direction names its query entity, whose label the entry carries.
    """
    query_label = next(
        (e.label for e in domain_spec.matchentities.queryentity if e.matchdirection == match_direction), None
    )
    if query_label is None:
        return ()
    declared = {f.name for f in domain_spec.queryschema.fields}
    gaps: dict[str, _Gap] = {}
    for gate_name, params in gate_compiler.last_null_checked_params.items():
        for param in params:
            if param in declared and resolved_query.get(param) is None:
                gaps.setdefault(param, _Gap()).gates.append(gate_name)
    researchable = researchable_properties(domain_spec, query_label)
    return tuple(
        _sorted(
            [
                _entry(OWNER_QUERY, name, query_label, gap, researchable=name in researchable)
                for name, gap in gaps.items()
            ]
        )
    )


def query_evidence_gaps(plan: EvidenceGapPlan) -> list[dict[str, Any]]:
    """The request-side evidence gaps of the match (``query_evidence_gaps``), highest priority first.

    Declared request fields a gate of the direction null-checks that resolved to null. They
    are a fact of the request, the same for every candidate, so the response carries them
    once and no row repeats them. A fresh list of fresh entries on every call.
    """
    return [dict(entry, source_ids=list(entry["source_ids"])) for entry in plan.query_gaps]


def row_evidence_gaps(
    plan: EvidenceGapPlan,
    node: Mapping[str, Any] | None,
    *,
    missing_dimensions: Collection[str] | None,
    failed_gates: Collection[str] = (),
) -> list[dict[str, Any]]:
    """The candidate-side evidence gaps of one row, highest priority first.

    Every entry has owner ``candidate``; the request side is ``query_evidence_gaps``.
    ``node`` is the candidate node as the graph returned it; ``None`` when the row carries
    no readable node, in which case no candidate property is judged (an unread property is
    not a missing one) and the row lists nothing. ``missing_dimensions`` is
    the row's ``missing_evidence`` for a scored row; ``None`` for a row the gates
    excluded, which was never scored: every dimension's stored properties are then
    judged on the node alone, and a dimension without a stored candidate property is
    left out, because nothing shows whether its evidence is missing.

    * A PASS gate lists a candidate property it let through as null.
    * A FAIL gate in ``failed_gates`` lists a candidate property that is null: a null
      operand is by itself enough for that gate to fail.
    * A missing dimension lists each stored candidate property that is null. One whose
      source is not a stored candidate property (a traversal alias, ``customcypher``,
      ``community_bridge``) gets one entry with ``field`` null, never researchable.
    * One entry per field; gates before dimensions in ``source_ids``.
    """
    if node is None:
        return []
    gaps: dict[str | None, _Gap] = {}
    for gate_name, props in plan.null_pass_props.items():
        for prop in props:
            if node.get(prop) is None:
                gaps.setdefault(prop, _Gap()).gates.append(gate_name)
    failed = set(failed_gates)
    for gate_name, props in plan.null_fail_props.items():
        if gate_name not in failed:
            continue
        for prop in props:
            if node.get(prop) is None:
                gaps.setdefault(prop, _Gap()).gates.append(gate_name)
    missing = None if missing_dimensions is None else set(missing_dimensions)
    for dim in plan.dimensions:
        if missing is not None and dim.name not in missing:
            continue
        if not dim.fields:
            if missing is not None:
                gaps.setdefault(None, _Gap()).dimensions.append(dim)
            continue
        for prop in dim.fields:
            if node.get(prop) is None:
                gaps.setdefault(prop, _Gap()).dimensions.append(dim)
    entries = [
        _entry(
            OWNER_CANDIDATE,
            name,
            plan.candidate_label,
            gap,
            researchable=name in plan.researchable_candidate_fields
            and (bool(gap.gates) or any(not dim.graph_computed for dim in gap.dimensions)),
        )
        for name, gap in gaps.items()
    ]
    return _sorted(entries)


def _sorted(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Highest priority first, then by field name (no field last)."""
    return sorted(entries, key=lambda e: (-e["priority_score"], e["field"] is None, e["field"] or ""))


def _entry(owner: str, name: str | None, node_label: str, gap: _Gap, *, researchable: bool) -> dict[str, Any]:
    """One evidence-gap entry; the priority is health's arithmetic over the entry's readers."""
    gate_critical = bool(gap.gates)
    dimensions = {dim.name: dim for dim in gap.dimensions}  # one reader each, in active order
    return {
        "field": name,
        "owner": owner,
        "node_label": node_label,
        "source": SOURCE_GATE if gate_critical else SOURCE_DIMENSION,
        "source_ids": [*dict.fromkeys(gap.gates), *dimensions],
        "gate_critical": gate_critical,
        "priority_score": gap_priority_score(
            is_gate_critical=gate_critical,
            unlock_score=0.0,  # health has no inference-rule descriptors either (domain_field_mapper)
            scoring_weight=sum(dim.weight for dim in dimensions.values()),
            staleness_days=None,  # a missing value has no age
        ),
        "researchable": researchable and name is not None,
    }
