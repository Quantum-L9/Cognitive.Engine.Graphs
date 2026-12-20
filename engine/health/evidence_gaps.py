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

Field-level evidence gaps for a match row (WP2.1, ``match_evidence_gap_fields_enabled``).

``missing_evidence`` names scoring dimensions. A consumer that wants to research the
missing facts needs the stored fields behind them, and must not rebuild the scoring
model to find them. This module resolves, for one match direction, which fields the
scoring compiler and the gate compiler read, and lists per row the ones whose value
is missing.

Nothing here decides what a dimension or a gate reads:

* dimension -> property is ``ScoringAssembler.dimension_source`` (the resolution
  ``absent_sources`` is compiled from);
* gate -> property is the operand record of ``GateCompiler.compile_all_gates``
  (``last_null_pass_candidate_props``, ``last_null_fail_candidate_props``,
  ``last_null_checked_params``);
* the priority is ``gap_priority_score``, the arithmetic health ranks its
  enrichment targets with.

A gap is listed only when the value is missing on the row: a property that is null
on the returned candidate node, or a declared request parameter that resolved to
null. A gate that failed on a known value is not a gap, and a present value is never
listed. Field names only: no value is read into an entry.
"""

from __future__ import annotations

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
    weight: float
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
    # The query side is the same for every row of the match: built once.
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
) -> EvidenceGapPlan:
    """Resolve the fields this match direction reads.

    ``gate_compiler`` is the compiler whose ``compile_all_gates(match_direction)`` built
    the match's WHERE clause, and ``active_dimensions`` the dimensions its scoring clause
    projected. A dimension's weight is the spec's ``defaultweight``, the input health uses.
    """
    active = set(active_dimensions)
    dimensions: list[DimensionRead] = []
    for dim in scoring_assembler.scoring_spec.dimensions:
        if dim.name not in active:
            continue
        source = scoring_assembler.dimension_source(dim)
        fields = source.properties if source.owner == OWNER_CANDIDATE else ()
        dimensions.append(DimensionRead(dim.name, float(dim.defaultweight), fields, source.graph_computed))
    return EvidenceGapPlan(
        candidate_label=candidate_label,
        dimensions=tuple(dimensions),
        null_pass_props=gate_compiler.last_null_pass_candidate_props,
        null_fail_props=gate_compiler.last_null_fail_candidate_props,
        researchable_candidate_fields=researchable_properties(domain_spec, candidate_label),
        query_gaps=_query_gaps(domain_spec, gate_compiler, match_direction, resolved_query),
    )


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
        _entry(OWNER_QUERY, name, query_label, gap, researchable=name in researchable) for name, gap in gaps.items()
    )


def row_evidence_gaps(
    plan: EvidenceGapPlan,
    node: Mapping[str, Any] | None,
    *,
    missing_dimensions: Collection[str] | None,
    failed_gates: Collection[str] = (),
) -> list[dict[str, Any]]:
    """The evidence gaps of one row, highest priority first.

    ``node`` is the candidate node as the graph returned it; ``None`` when the row carries
    no readable node, in which case no candidate property is judged (an unread property is
    not a missing one) and only the request-side gaps are listed. ``missing_dimensions`` is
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
    * One entry per (owner, field); gates before dimensions in ``source_ids``.
    """
    if node is None:
        return _sorted([_copy(entry) for entry in plan.query_gaps])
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
    entries.extend(_copy(entry) for entry in plan.query_gaps)
    return _sorted(entries)


def _copy(entry: dict[str, Any]) -> dict[str, Any]:
    """A row's own copy of a request-side entry (rows never share a list)."""
    return dict(entry, source_ids=list(entry["source_ids"]))


def _sorted(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Highest priority first; then candidate before query, then by field name (no field last)."""
    return sorted(entries, key=lambda e: (-e["priority_score"], e["owner"], e["field"] is None, e["field"] or ""))


def _entry(owner: str, name: str | None, node_label: str, gap: _Gap, *, researchable: bool) -> dict[str, Any]:
    """One ``evidence_gaps`` entry; the priority is health's arithmetic over this row's readers."""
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
