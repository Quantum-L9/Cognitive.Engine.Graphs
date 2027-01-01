"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [sync, validation, contract, domain-spec]
owner: engine-team
status: active
--- /L9_META ---

Typed sync row contract, derived entirely from the tenant's domain spec.

The spec declares every property a node sync endpoint writes, including the
structured shapes a row carries on the wire: ``list`` (with ``items``) and
``map`` (with ``properties``). Neo4j stores primitives and arrays of
primitives only, so:

* ``list<primitive>`` is a storable node property;
* ``map`` and ``list<map>`` are wire-only shapes. A ``list<map>`` is legal on a
  node only as the ``field`` of a ``childsync`` on a sync endpoint targeting
  that node; nothing consumes a bare ``map`` or a nested wire-only shape, so
  declaring one is an admission defect.

This module owns three things, all domain-neutral:

* ``stored_shape_defects`` / ``endpoint_shape_defects`` — admission: the spec
  declares every field its sync endpoints read, in a shape the generator can
  write (``engine/config/loader.py::admission_defects``).
* ``SyncRowContract.defects`` — ingress: every row of a batch against the
  declared types, before compliance logging or any Cypher (``handle_sync``).
* ``SyncRowContract.project`` — the explicit projection the generator writes:
  ``{"node": <declared storable properties present in the row>,
  "children": {<childsync field>: [<item with only writable properties>]}}``.

Values are never coerced: a JSON string is not parsed into a list, ``"high"``
is not a float. The one declared conversion is temporal (D1,
``sync_temporal_native_values_enabled``): a ``datetime`` / ``date`` /
``duration`` arrives as an ISO-8601 string (JSON has no temporal type) and the
projection writes the driver-native value, so Neo4j stores a ``DateTime`` /
``Date`` / ``Duration`` the compiled match query can compare; ingress refuses a
timezone-naive ``datetime``. Defects name the row, the field path, the declared type and the
actual JSON type, never the value (a value may be PII).
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from neo4j.time import Duration

from engine.config.domain_settings import domain_setting
from engine.config.schema import (
    SHAPE_TYPES,
    ChildSyncSpec,
    DomainSpec,
    EdgeSpec,
    ItemSpec,
    ManagedByType,
    NodeSpec,
    PropertySpec,
    PropertyType,
    SyncEndpointSpec,
    SyncStrategy,
    TaxonomyEdgeSpec,
    render_declared_type,
)

_STALE_WRITE_INT = "int (required by the stale-write guard)"


def _node(domain_spec: DomainSpec, label: str | None) -> NodeSpec | None:
    for node in domain_spec.ontology.nodes:
        if node.label == label:
            return node
    return None


def _properties(node: NodeSpec | None) -> dict[str, PropertySpec]:
    return {prop.name: prop for prop in node.properties} if node is not None else {}


def _is_scalar(prop: PropertySpec | None) -> bool:
    return prop is not None and prop.type not in SHAPE_TYPES


def _is_scalar_or_scalar_list(prop: PropertySpec | None) -> bool:
    if prop is None:
        return False
    if prop.type is PropertyType.LIST:
        return prop.items is not None and prop.items.type is not PropertyType.MAP
    return prop.type is not PropertyType.MAP


def _is_list_of_map(prop: PropertySpec | None) -> bool:
    return (
        prop is not None
        and prop.type is PropertyType.LIST
        and prop.items is not None
        and prop.items.type is PropertyType.MAP
    )


def _wire_only_members(properties: list[PropertySpec], path: str) -> list[str]:
    """Wire-only shapes nested inside a consumed ``list<map>`` item: nothing consumes them."""
    return [f"{path}.{prop.name} ({prop.declared_type})" for prop in properties if prop.wire_only]


def _found(prop: PropertySpec | None) -> str:
    """How a defect names what the spec declares for a field."""
    return prop.declared_type if prop is not None else "undeclared"


def _item_properties(prop: PropertySpec | None) -> list[PropertySpec]:
    """The members of a ``list<map>`` item (empty for anything else)."""
    if prop is None or prop.items is None:
        return []
    return prop.items.properties or []


# ── value provenance (#351 revision; naming agreed with EIE #419) ─────────────
#
# A node row field ``F`` is provenance-governed when its node also declares
# ``F_provenance: enum[observed|enriched]``. A childsync ``list<map>`` item is
# governed as a whole when its item map declares one ``provenance`` property
# with that enum; it is stored as ``provenance`` on whatever receives the item's
# keys (the line edge, or the child node). EIE sends the provenance beside the
# value and CEG stores it beside the value; with
# ``sync_provenance_precedence_enabled`` the sync Cypher compares the incoming
# provenance with the stored one. A field or item that declares none stays in
# legacy mode. The names and the two values are the agreed wire vocabulary,
# never a domain term.

PROVENANCE_SUFFIX = "_provenance"
ITEM_PROVENANCE = "provenance"
# Stale-write guard (#351 guardrail, EIE #419 rule 6): a per-subject, strictly
# increasing integer EIE sends on each node row.
SYNC_VERSION = "sync_version"
PROVENANCE_OBSERVED = "observed"
PROVENANCE_ENRICHED = "enriched"
PROVENANCE_VALUES = frozenset({PROVENANCE_OBSERVED, PROVENANCE_ENRICHED})

# ── two writers (L5, FROZEN two-writer contract v1) ───────────────────────────
#
# A node sync target that declares ``line_provenance: enum[observed|enriched]``
# names its writer on every row (system of record ``observed``, enrichment writer ``enriched``). It is a
# row marker, never a companion of a ``line`` property, and is never stored on
# the node. With ``sync_writer_scoped_line_delete_enabled`` each writer has its
# own stored version and removes only keyed lines of its own provenance.
LINE_PROVENANCE = "line_provenance"
SYNC_VERSION_BY_WRITER = {
    PROVENANCE_OBSERVED: "sync_version_observed",
    PROVENANCE_ENRICHED: "sync_version_enriched",
}
# Refusal reasons of the l9.ceg.sync-ack/v1 ``rows`` entries.
REFUSAL_LINE_PROVENANCE_ABSENT = "line_provenance_absent"
REFUSAL_LINE_PROVENANCE_INVALID = "line_provenance_invalid"
REFUSAL_LINE_PROVENANCE_MISMATCH = "line_provenance_mismatch"
REFUSAL_ITEM_PROVENANCE_ABSENT = "item_provenance_absent"
REFUSAL_LINE_ID_ABSENT = "line_id_absent"
REFUSAL_NODE_PROVENANCE_NOT_OBSERVED = "node_provenance_not_observed"
# A1 writer attestation: the verified writer node may not declare this provenance,
# or no verified node is mapped (every row of the sync is refused).
REFUSAL_NOT_PERMITTED_FOR_NODE = "line_provenance_not_permitted_for_node"
REFUSAL_WRITER_NODE_UNMAPPED = "writer_node_unmapped"
STALE_SYNC_VERSION = "stale_sync_version"
# L10 (FROZEN addendum A2 (c), D19): a row whose extension keys break the D21
# bounds, or whose confidence companion is invalid, is refused whole.
REFUSAL_EXTENSION_PROPERTY_REJECTED = "extension_property_rejected"
REFUSAL_CONFIDENCE_INVALID = "confidence_invalid"
# M2-L3 (joint retraction contract v1, Half B; sync_enriched_withdrawal_enabled): an enriched row's
# ``withdrawn_fields`` names provenance-governed fields whose stored enriched value it removes.
WITHDRAWN_FIELDS = "withdrawn_fields"
# Row-level refusals: a listed name that is not a provenance-governed field (or a malformed list),
# and a withdrawal on a row that is not the enrichment writer's (lane decision; v1 names enriched rows).
REFUSAL_WITHDRAWAL_FIELD_NOT_GOVERNED = "withdrawal_field_not_governed"
REFUSAL_WITHDRAWAL_NOT_ENRICHED = "withdrawal_requires_enriched_row"
# Per field, in the ack: the stored value is observed, so it is left untouched.
WITHDRAWAL_NOT_APPLICABLE_OBSERVED = "withdrawal_not_applicable_observed"
# Per field, in the ack rows: the row's enriched version is not above the stored one, so nothing is removed (a
# no-op, never a refusal: an exact replay of a withdrawal stays idempotent).
WITHDRAWAL_NOT_NEWER = "withdrawal_not_newer"


def withdrawal_enabled() -> bool:
    from engine.config.settings import settings

    return bool(settings.sync_enriched_withdrawal_enabled)


# M2-L5B (conflict carrier contract v1: CEG side accepted, CEG implementation verified, joint
# CEG/EIE admission pending authoritative confirmation, operator D10 = B;
# sync_conflict_marker_enabled): an enriched row
# may carry, for a provenance-governed field F, ``F_state`` and (with ``conflicting`` only)
# ``F_conflict``. They are stored beside F as an annotation (``F_conflict`` as canonical JSON, a
# Neo4j property holds no map) and replaced or reset only by a strictly newer enriched row.
MARKER_STATE_SUFFIX = "_state"
MARKER_CONFLICT_SUFFIX = "_conflict"
MARKER_SUFFIXES = (MARKER_STATE_SUFFIX, MARKER_CONFLICT_SUFFIX)
MARKER_KNOWN = "known"
MARKER_CONFLICTING = "conflicting"
MARKER_UNKNOWN = "unknown"
MARKER_STATES = frozenset({MARKER_KNOWN, MARKER_CONFLICTING, MARKER_UNKNOWN})
MARKER_SOURCES = frozenset({"observation", "claim", "inference"})
MARKER_CANDIDATES_MIN = 2
MARKER_CANDIDATES_MAX = 8
MARKER_VALUE_MAX_CHARS = 256
MARKER_CANDIDATE_KEYS = frozenset({"value", "source", "confidence"})
MARKER_CONFLICT_KEYS = frozenset({"candidates", "evidence_ref"})
# Row-level refusals (contract v1 "Admit/refuse").
REFUSAL_CONFLICT_MARKER_FIELD_NOT_GOVERNED = "conflict_marker_field_not_governed"
REFUSAL_CONFLICT_MARKER_INVALID = "conflict_marker_invalid"
REFUSAL_CONFLICT_MARKER_PII_FIELD = "conflict_marker_pii_field"


def conflict_marker_enabled() -> bool:
    from engine.config.settings import settings

    return bool(settings.sync_conflict_marker_enabled)


def marker_keys(name: str) -> tuple[str, str]:
    """The two row (and stored) keys of ``name``'s marker: ``F_state`` and ``F_conflict``."""
    return f"{name}{MARKER_STATE_SUFFIX}", f"{name}{MARKER_CONFLICT_SUFFIX}"


def conflict_marker_fields(properties: Sequence[PropertySpec], pii_fields: frozenset[str]) -> frozenset[str]:
    """Fields of a node that may carry a conflict marker: one rule for the sync write and the match read.

    Provenance-governed, not declared PII (``pii_fields`` lowercased; the marker is never carried for
    one), and neither ``F_state`` nor ``F_conflict`` declared by the pack (that property keeps its
    meaning).
    """
    declared = {prop.name for prop in properties}
    return frozenset(
        name
        for name in provenance_governed(properties)
        if name.lower() not in pii_fields and not any(key in declared for key in marker_keys(name))
    )


def _marker_value_valid(value: Any) -> bool:
    """A candidate value: a scalar (string, bool, int or finite float) of at most 256 characters."""
    if isinstance(value, str):
        return len(value) <= MARKER_VALUE_MAX_CHARS
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, int):  # bool included
        return len(str(value)) <= MARKER_VALUE_MAX_CHARS
    return False


def _marker_candidate_valid(candidate: Any) -> bool:
    return (
        isinstance(candidate, dict)
        and set(candidate) == MARKER_CANDIDATE_KEYS
        and _marker_value_valid(candidate["value"])
        and isinstance(candidate["source"], str)
        and candidate["source"] in MARKER_SOURCES
        and confidence_valid(candidate["confidence"])
    )


def marker_conflict_valid(conflict: Any) -> bool:
    """``F_conflict``: 2..8 well-formed candidates and an optional string ``evidence_ref``, nothing else."""
    if not isinstance(conflict, dict) or not set(conflict) <= MARKER_CONFLICT_KEYS:
        return False
    candidates = conflict.get("candidates")
    if not isinstance(candidates, list) or not MARKER_CANDIDATES_MIN <= len(candidates) <= MARKER_CANDIDATES_MAX:
        return False
    evidence_ref = conflict.get("evidence_ref")
    return all(_marker_candidate_valid(item) for item in candidates) and (
        evidence_ref is None or isinstance(evidence_ref, str)
    )


def marker_valid(state: Any, conflict: Any) -> bool:
    """Contract v1: a known state (absent or null means known), and ``F_conflict`` exactly with ``conflicting``.

    A null ``F_conflict`` counts as absent (a null never carries a value).
    """
    if state is None:
        state = MARKER_KNOWN
    if not isinstance(state, str) or state not in MARKER_STATES:
        return False
    if state == MARKER_CONFLICTING:
        return marker_conflict_valid(conflict)
    return conflict is None


def stored_conflict(conflict: dict[str, Any]) -> str:
    """The stored form of a valid ``F_conflict``: canonical JSON of its candidates and ``evidence_ref``."""
    return json.dumps(
        {"candidates": conflict["candidates"], "evidence_ref": conflict.get("evidence_ref")},
        sort_keys=True,
        separators=(",", ":"),
    )


@dataclass(frozen=True)
class WriterRefusal:
    """One row refused whole by the two-writer admission; nothing of it is written."""

    index: int
    id: Any
    reason: str
    incoming_version: Any


def provenance_companion(name: str) -> str:
    """The declared property that carries ``name``'s provenance."""
    return f"{name}{PROVENANCE_SUFFIX}"


def _is_provenance_declaration(prop: PropertySpec) -> bool:
    return prop.type is PropertyType.ENUM and set(prop.values or []) == PROVENANCE_VALUES


def provenance_governed(properties: Sequence[PropertySpec]) -> frozenset[str]:
    """Storable properties whose ``<name>_provenance`` companion is declared ``enum[observed|enriched]``."""
    by_name = {prop.name: prop for prop in properties}
    governed: set[str] = set()
    for name, prop in by_name.items():
        companion = by_name.get(provenance_companion(name))
        if name.endswith(PROVENANCE_SUFFIX) or prop.wire_only or companion is None:
            continue
        if _is_provenance_declaration(companion):
            governed.add(name)
    return frozenset(governed)


def _writer_scoped_enabled() -> bool:
    from engine.config.settings import settings

    return settings.sync_writer_scoped_line_delete_enabled


def two_writer_domain(domain_spec: DomainSpec) -> bool:
    """``line_provenance`` is the two-writer marker for this domain.

    Otherwise it is an ordinary optional field, the domain has one writer, and everything here does what
    it does with provenance precedence and the two-writer contract off.
    """
    return domain_setting("SYNC_LINE_PROVENANCE_MARKER_ENABLED", domain_spec.domain.id)


def provenance_defects(owner: str, properties: Sequence[PropertySpec]) -> list[str]:
    """Every ``*_provenance`` declaration is the enum companion of a storable property beside it."""
    by_name = {prop.name: prop for prop in properties}
    defects: list[str] = []
    for name, prop in by_name.items():
        if not name.endswith(PROVENANCE_SUFFIX):
            continue
        base = by_name.get(name[: -len(PROVENANCE_SUFFIX)])
        # The row's writer marker (L5) is no companion: only its declaration is checked.
        marker = name == LINE_PROVENANCE and base is None and _writer_scoped_enabled()
        if not marker and (base is None or base.wire_only):
            defects.append(
                f"{owner} property {name!r}: provenance companion of no storable property declared beside it"
            )
        if not _is_provenance_declaration(prop):
            defects.append(
                f"{owner} property {name!r}: provenance companion must be declared "
                f"enum[{'|'.join(sorted(PROVENANCE_VALUES))}], found {prop.declared_type}"
            )
    return defects


def item_provenance_declared(properties: Sequence[PropertySpec]) -> bool:
    """The scope declares one item-level ``provenance`` as ``enum[observed|enriched]``."""
    declared = {prop.name: prop for prop in properties}.get(ITEM_PROVENANCE)
    return declared is not None and _is_provenance_declaration(declared)


def item_provenance_defects(owner: str, properties: Sequence[PropertySpec], *, field_companions: bool) -> list[str]:
    """An item-level ``provenance`` is the enum; an item map carries no per-field companion."""
    defects: list[str] = []
    for prop in properties:
        if prop.name == ITEM_PROVENANCE and not _is_provenance_declaration(prop):
            defects.append(
                f"{owner} property {ITEM_PROVENANCE!r}: item provenance must be declared "
                f"enum[{'|'.join(sorted(PROVENANCE_VALUES))}], found {prop.declared_type}"
            )
        if not field_companions and prop.name.endswith(PROVENANCE_SUFFIX):
            defects.append(
                f"{owner} property {prop.name!r}: an item declares one {ITEM_PROVENANCE!r}, not a per-field companion"
            )
    return defects


# ── stored shapes ─────────────────────────────────────────────────────────────


def _consumed_fields(domain_spec: DomainSpec) -> set[tuple[str, str]]:
    """``(targetnode, field)`` of every childsync on a node sync endpoint."""
    endpoints = domain_spec.sync.endpoints if domain_spec.sync else []
    return {
        (endpoint.targetnode, child.field)
        for endpoint in endpoints
        if endpoint.targetnode and not endpoint.targetedge
        for child in endpoint.childsync or []
    }


def _node_property_defects(label: str, prop: PropertySpec, consumed: set[tuple[str, str]]) -> list[str]:
    """A wire-only node property is legal only as a consumed ``list<map>`` with storable members."""
    if not prop.wire_only:
        return []
    if (label, prop.name) not in consumed or prop.type is PropertyType.MAP:
        defect = (
            f"ontology node {label} property {prop.name!r}: declared {prop.declared_type}, a wire-only "
            "shape Neo4j cannot store, and no childsync on a sync endpoint targeting "
            f"{label} consumes it (only list<map> is consumable)"
        )
        return [defect]
    return [
        f"ontology node {label} property {prop.name!r}: item member {member} is a wire-only shape nothing consumes"
        for member in _wire_only_members(_item_properties(prop), f"{prop.name}[]")
    ]


def _edge_property_defects(edge: EdgeSpec) -> list[str]:
    """A relationship stores no wire-only shape: nothing consumes one."""
    return [
        f"ontology edge {edge.type} property {prop.name!r}: declared {prop.declared_type}, a wire-only shape "
        "Neo4j cannot store on a relationship"
        for prop in edge.properties
        if prop.wire_only
    ]


def stored_shape_defects(domain_spec: DomainSpec) -> list[str]:
    """Declared ``map`` / ``list<map>`` properties that would be stored, because nothing consumes them.

    A node property declared ``list<map>`` is consumed when it is the ``field``
    of a ``childsync`` on a sync endpoint whose ``targetnode`` is that node; a
    ``map`` (and any wire-only shape on an edge, or nested inside a consumed
    item) has no consumer. Unconditional: no Neo4j version can store either.
    """
    consumed = _consumed_fields(domain_spec)
    defects = [
        defect
        for node in domain_spec.ontology.nodes
        for prop in node.properties
        for defect in _node_property_defects(node.label, prop, consumed)
    ]
    for edge in domain_spec.ontology.edges:
        defects.extend(_edge_property_defects(edge))
    return defects


# ── node sync endpoints ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class _EndpointScope:
    """One node sync endpoint resolved against the ontology: what each field check reads."""

    domain_spec: DomainSpec
    where: str
    target: NodeSpec
    props: dict[str, PropertySpec]


def _scalar_key_defect(node: NodeSpec | None, key: str, *, role: str, where: str) -> str | None:
    """``<role>`` must name a node the ontology declares, with ``key`` a scalar of it."""
    if node is None:
        return None
    if _is_scalar(_properties(node).get(key)):
        return None
    return f"{where}: {role} targetid {key!r} must be a scalar property declared on {node.label}"


def _childsync_defects(scope: _EndpointScope, child: ChildSyncSpec) -> list[str]:
    """Field declared ``list<map>``; ``targetid`` a required scalar of the item and of the child node."""
    declared = scope.props.get(child.field)
    if not _is_list_of_map(declared):
        defect = (
            f"{scope.where}: childsync field {child.field!r} must be declared on {scope.target.label} as "
            f"list<map>, found {_found(declared)}"
        )
        return [defect]
    defects: list[str] = []
    key = {prop.name: prop for prop in _item_properties(declared)}.get(child.targetid)
    if key is None or not key.required or not _is_scalar(key):
        defects.append(
            f"{scope.where}: childsync targetid {child.targetid!r} must be a required scalar property of "
            f"{child.field}'s items"
        )
    child_node = _node(scope.domain_spec, child.targetnode)
    if child_node is None:
        defects.append(f"{scope.where}: childsync targetnode {child.targetnode!r} is not declared in ontology.nodes")
    node_defect = _scalar_key_defect(child_node, child.targetid, role="childsync", where=scope.where)
    defects.extend([node_defect] if node_defect else [])
    defects.extend(_line_identity_defects(scope, child, declared))
    return defects


def _line_identity_defects(scope: _EndpointScope, child: ChildSyncSpec, declared: PropertySpec | None) -> list[str]:
    """edgeidentity / edgeproperties / fromrow are scalars of the item and of the edge."""
    names = list(child.edgeproperties or [])
    carried = list(child.fromrow or [])
    if child.edgeidentity is None and not names and not carried:
        return []
    defects: list[str] = []
    if child.edgeidentity is None or child.edgeidentity not in names:
        defects.append(f"{scope.where}: childsync {child.field!r} edgeidentity must be one of its edgeproperties")
    if child.targetid in names or child.edgeidentity == child.targetid:
        defects.append(
            f"{scope.where}: childsync {child.field!r} must not use targetid {child.targetid!r} as an edge property"
        )
    item_props = {prop.name: prop for prop in _item_properties(declared)}
    edge, edge_defects = _childsync_matched_edge(scope, child)
    defects.extend(edge_defects)
    defects.extend(_childsync_edge_property_defects(scope, child, names, item_props, edge))
    for name in carried:
        if name not in names:
            defects.append(f"{scope.where}: childsync fromrow {name!r} must be one of edgeproperties {names}")
    return defects


def _childsync_matched_edge(scope: _EndpointScope, child: ChildSyncSpec) -> tuple[EdgeSpec | None, list[str]]:
    if child.edgedirection == "childtoparent":
        source_label, target_label = child.targetnode, scope.target.label
    else:
        source_label, target_label = scope.target.label, child.targetnode
    matched = [
        item
        for item in scope.domain_spec.ontology.edges
        if item.type == child.edgetype and item.from_ == source_label and item.to == target_label
    ]
    defects: list[str] = []
    if len(matched) > 1:
        defects.append(
            f"{scope.where}: childsync edgetype {child.edgetype!r} matches more than one {source_label}->{target_label} edge"
        )
    edge = matched[0] if len(matched) == 1 else None
    if edge is None:
        defects.append(f"{scope.where}: childsync edgetype {child.edgetype!r} is not declared in ontology.edges")
    return edge, defects


def _childsync_edge_property_defects(
    scope: _EndpointScope,
    child: ChildSyncSpec,
    names: list[str],
    item_props: dict[str, PropertySpec],
    edge: EdgeSpec | None,
) -> list[str]:
    edge_props = {prop.name: prop for prop in edge.properties} if edge is not None else {}
    defects: list[str] = []
    for name in names:
        if not _is_scalar(item_props.get(name)):
            defects.append(
                f"{scope.where}: childsync edge property {name!r} must be a scalar property of {child.field}'s items"
            )
        if edge is not None and not _is_scalar(edge_props.get(name)):
            defects.append(
                f"{scope.where}: childsync edge property {name!r} must be a scalar property of edge {child.edgetype}"
            )
    return defects


def _taxonomy_defects(scope: _EndpointScope, edge: TaxonomyEdgeSpec) -> list[str]:
    """Field declared a scalar or ``list<scalar>``; ``targetid`` a scalar of ``targetlabel``."""
    defects: list[str] = []
    declared = scope.props.get(edge.field)
    if not _is_scalar_or_scalar_list(declared):
        defects.append(
            f"{scope.where}: taxonomy field {edge.field!r} must be declared on {scope.target.label} as a "
            f"scalar or list<scalar>, found {_found(declared)}"
        )
    taxonomy = _node(scope.domain_spec, edge.targetlabel)
    if taxonomy is None:
        defects.append(f"{scope.where}: taxonomy targetlabel {edge.targetlabel!r} is not declared in ontology.nodes")
    node_defect = _scalar_key_defect(taxonomy, edge.targetid, role="taxonomy", where=scope.where)
    return defects + ([node_defect] if node_defect else [])


def _fieldsupdated_defects(scope: _EndpointScope, name: str) -> list[str]:
    """A PATCH field is a declared, storable property of ``targetnode``."""
    declared = scope.props.get(name)
    if declared is not None and not declared.wire_only:
        return []
    defect = (
        f"{scope.where}: fieldsupdated {name!r} must be a storable property declared on {scope.target.label}, "
        f"found {_found(declared)}"
    )
    return [defect]


# Per-field dispatch, in report order: which endpoint list each check reads.
_ENDPOINT_FIELD_CHECKS: tuple[
    tuple[Callable[[SyncEndpointSpec], Sequence[Any] | None], Callable[[_EndpointScope, Any], list[str]]], ...
] = (
    (lambda endpoint: endpoint.childsync, _childsync_defects),
    (lambda endpoint: endpoint.taxonomyedges, _taxonomy_defects),
    (lambda endpoint: endpoint.fieldsupdated, _fieldsupdated_defects),
)


def endpoint_shape_defects(domain_spec: DomainSpec, endpoint: SyncEndpointSpec) -> list[str]:
    """Fields a node sync endpoint reads that its ``targetnode`` does not declare in a writable shape.

    * ``targetnode`` is an ontology node and ``idproperty`` a scalar it declares;
    * each ``childsync.field`` is declared ``list<map>`` on ``targetnode``, its
      ``targetid`` is a required scalar of the item map and a scalar property of
      the child node;
    * each ``taxonomyedges.field`` is declared a scalar or ``list<scalar>`` on
      ``targetnode`` and ``targetid`` a scalar of ``targetlabel``;
    * each ``fieldsupdated`` entry is a declared, storable ``targetnode`` property.

    Relationship endpoints (``targetedge``) have their own contract
    (``resolve_relationship_declaration``) and return no defects here.
    """
    if endpoint.targetedge or not endpoint.targetnode:
        return []
    where = f"sync {endpoint.path}"
    target = _node(domain_spec, endpoint.targetnode)
    if target is None:
        return [f"{where}: targetnode {endpoint.targetnode!r} is not declared in ontology.nodes"]
    scope = _EndpointScope(domain_spec, where, target, _properties(target))
    defects: list[str] = []
    if not _is_scalar(scope.props.get(endpoint.idproperty or "")):
        defects.append(
            f"{where}: idproperty {endpoint.idproperty!r} must be a scalar property declared on {target.label}"
        )
    for entries, check in _ENDPOINT_FIELD_CHECKS:
        for entry in entries(endpoint) or []:
            defects.extend(check(scope, entry))
    from engine.config.settings import settings

    if settings.sync_provenance_precedence_enabled and two_writer_domain(domain_spec):
        defects.extend(_provenance_scope_defects(scope, endpoint))
    return defects


def childsync_edges(domain_spec: DomainSpec, parent_label: str, child: ChildSyncSpec) -> list[EdgeSpec]:
    """The ontology edges a childsync writes: its type between its parent and child, in its direction."""
    source, target = (
        (child.targetnode, parent_label)
        if child.edgedirection == "childtoparent"
        else (
            parent_label,
            child.targetnode,
        )
    )
    return [
        edge
        for edge in domain_spec.ontology.edges
        if edge.type == child.edgetype and edge.from_ == source and edge.to == target
    ]


def _edge_routed_node_writes_defect(
    scope: _EndpointScope, child: ChildSyncSpec, child_node: NodeSpec | None
) -> str | None:
    """An edge-routed item provenance governs the line only: it may not also overwrite a synced child node.

    The keyed write nulls edge keys on the child node, so the node can hold no
    provenance of its own; a non-static child node receiving other item keys
    would take enriched values over observed ones unguarded.
    """
    if child_node is None or child_node.managedby is ManagedByType.STATIC:
        return None
    node_props = _properties(child_node)
    item = _item_properties(scope.props.get(child.field))
    unguarded = sorted(
        prop.name
        for prop in item
        if prop.name in node_props
        and not prop.wire_only
        and not node_props[prop.name].wire_only
        and prop.name not in {child.targetid, *(child.edgeproperties or [])}
    )
    if not unguarded:
        return None
    return (
        f"{scope.where}: childsync {child.field!r} routes item {ITEM_PROVENANCE!r} to edge {child.edgetype}; "
        f"it may not also write {unguarded} on sync-managed child node {child_node.label} without provenance"
    )


def _item_provenance_store_defect(scope: _EndpointScope, child: ChildSyncSpec, edges: list[EdgeSpec]) -> str | None:
    """A declared item ``provenance`` must reach the line edge or the child node, never be dropped."""
    from engine.config.settings import settings

    child_node = _node(scope.domain_spec, child.targetnode)
    # Line edges are written only with buyer_line_identity_enabled; otherwise item keys reach the child node.
    if child.edgeproperties and settings.buyer_line_identity_enabled:
        if ITEM_PROVENANCE in child.edgeproperties and any(item_provenance_declared(e.properties) for e in edges):
            return _edge_routed_node_writes_defect(scope, child, child_node)
        where = f"edgeproperties and on edge {child.edgetype}"
    elif child_node is not None and item_provenance_declared(child_node.properties):
        return None
    else:
        where = f"on child node {child.targetnode}"
    return (
        f"{scope.where}: childsync {child.field!r} declares item {ITEM_PROVENANCE!r}; it must also be declared {where}"
    )


def _keyed_line_provenance_defects(scope: _EndpointScope, endpoint: SyncEndpointSpec) -> list[str]:
    """Two-writer contract: every keyed line declares its item ``provenance`` and stores it on the edge.

    Without it a writer's line would be written unlabelled, so the other writer's
    delete and value precedence could not tell whose line it is.
    """
    defects: list[str] = []
    if LINE_PROVENANCE.removesuffix(PROVENANCE_SUFFIX) in scope.props:
        defects.append(
            f"{scope.where}: {scope.target.label} declares both 'line' and {LINE_PROVENANCE!r}; under the "
            "two-writer line contract the marker is reserved and cannot be a companion"
        )
    for child in endpoint.childsync or []:
        if child.edgeidentity is None:
            continue
        item = _item_properties(scope.props.get(child.field))
        edges = childsync_edges(scope.domain_spec, scope.target.label, child)
        stored = ITEM_PROVENANCE in (child.edgeproperties or []) and any(
            item_provenance_declared(edge.properties) for edge in edges
        )
        if not item_provenance_declared(item) or not stored:
            defects.append(
                f"{scope.where}: childsync {child.field!r} is a keyed line under {LINE_PROVENANCE!r}; its items "
                f"must declare {ITEM_PROVENANCE!r} enum[observed|enriched], list it in edgeproperties and "
                f"edge {child.edgetype} must declare it"
            )
    return defects


def _provenance_scope_defects(scope: _EndpointScope, endpoint: SyncEndpointSpec) -> list[str]:
    """Provenance companions on the target node, each childsync item map, child node and edge."""
    defects = provenance_defects(f"{scope.where}: {scope.target.label}", scope.target.properties)
    version = scope.props.get(SYNC_VERSION)
    if version is not None and version.type is not PropertyType.INT:
        defects.append(
            f"{scope.where}: {scope.target.label} property {SYNC_VERSION!r} must be declared int, "
            f"found {version.declared_type}"
        )
    defects.extend(_writer_scoped_marker_defects(scope, endpoint, version))
    governed = provenance_governed(scope.target.properties)
    updated = set(endpoint.fieldsupdated or [])
    for name in sorted(governed):
        if provenance_companion(name) in updated and name not in updated:
            defects.append(
                f"{scope.where}: fieldsupdated {provenance_companion(name)!r} moves only with {name!r}; "
                f"list {name!r} too or drop the companion"
            )
    for child in endpoint.childsync or []:
        defects.extend(_child_provenance_scope_defects(scope, child))
    return defects


def _writer_scoped_marker_defects(
    scope: _EndpointScope, endpoint: SyncEndpointSpec, version: PropertySpec | None
) -> list[str]:
    from engine.config.settings import settings

    defects: list[str] = []
    marker = scope.props.get(LINE_PROVENANCE)
    if (
        settings.sync_writer_scoped_line_delete_enabled
        and marker is not None
        and _is_provenance_declaration(marker)
        and endpoint.batchstrategy is not SyncStrategy.UNWINDMERGE
    ):
        defects.append(
            f"{scope.where}: {scope.target.label} declares {LINE_PROVENANCE!r}; the two-writer line "
            "contract writes it through batchstrategy UNWINDMERGE only"
        )
    if settings.sync_writer_scoped_line_delete_enabled and marker is not None and _is_provenance_declaration(marker):
        if version is None:
            # Each writer's stale-write guard reads the row's sync_version; without it an
            # older snapshot would rewrite that writer's lines unguarded.
            defects.append(
                f"{scope.where}: {scope.target.label} declares {LINE_PROVENANCE!r}; the two-writer line "
                f"contract requires an int {SYNC_VERSION!r}"
            )
        defects.extend(_keyed_line_provenance_defects(scope, endpoint))
    return defects


def _child_provenance_scope_defects(scope: _EndpointScope, child: ChildSyncSpec) -> list[str]:
    defects: list[str] = []
    item = _item_properties(scope.props.get(child.field))
    defects.extend(item_provenance_defects(f"{scope.where}: {child.field} items", item, field_companions=False))
    edges = childsync_edges(scope.domain_spec, scope.target.label, child)
    if item_provenance_declared(item):
        store_defect = _item_provenance_store_defect(scope, child, edges)
        defects.extend([store_defect] if store_defect else [])
    child_node = _node(scope.domain_spec, child.targetnode)
    if child_node is not None:
        # A child node may be another endpoint's target, with field companions of its own.
        owner = f"{scope.where}: {child_node.label}"
        defects.extend(item_provenance_defects(owner, child_node.properties, field_companions=True))
    for edge in edges:
        owner = f"{scope.where}: edge {edge.type}"
        defects.extend(item_provenance_defects(owner, edge.properties, field_companions=False))
    return defects


_ISO_DURATION = re.compile(
    r"P(?!$)(?:\d+(?:\.\d+)?Y)?(?:\d+(?:\.\d+)?M)?(?:\d+(?:\.\d+)?W)?(?:\d+(?:\.\d+)?D)?"
    r"(?:T(?=\d)(?:\d+(?:\.\d+)?H)?(?:\d+(?:\.\d+)?M)?(?:\d+(?:\.\d+)?S)?)?"
)

# The same grammar as ``_ISO_DURATION``, with every unit captured.
_ISO_DURATION_UNITS = re.compile(
    r"P(?!$)(?:(?P<years>\d+(?:\.\d+)?)Y)?(?:(?P<months>\d+(?:\.\d+)?)M)?(?:(?P<weeks>\d+(?:\.\d+)?)W)?"
    r"(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?:T(?=\d)(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?"
)

# ISO 8601, strictly (``iso8601_duration_strict_enabled``): designators upper-case, in
# order, each at most once; ``.`` with digits on both sides. The rules a regex states
# badly (a component present, T not empty, a fraction only on the last component)
# are checked on the captures in ``_strict_iso_duration``.
_ISO_DURATION_STRICT = re.compile(
    r"P(?:(?P<years>\d+(?:\.\d+)?)Y)?(?:(?P<months>\d+(?:\.\d+)?)M)?(?:(?P<weeks>\d+(?:\.\d+)?)W)?"
    r"(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?P<time>T(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?"
)
_DURATION_COMPONENTS = ("years", "months", "weeks", "days", "hours", "minutes", "seconds")
_TIME_COMPONENTS = ("hours", "minutes", "seconds")


def _strict_iso_duration(value: str) -> bool:
    """Whether ``value`` is an ISO 8601 duration under the grammar EIE shares (L1-duration)."""
    match = _ISO_DURATION_STRICT.fullmatch(value)
    if match is None:
        return False
    present = [name for name in _DURATION_COMPONENTS if match.group(name) is not None]
    if not present:
        return False
    if match.group("time") is not None and not any(match.group(name) is not None for name in _TIME_COMPONENTS):
        return False
    fractional = [name for name in present if "." in match.group(name)]
    return not fractional or fractional == [present[-1]]


def _is_iso_duration(value: str) -> bool:
    """The declared-duration rule: strict ISO 8601, or the legacy regex with the flag off."""
    from engine.config.settings import settings

    if settings.iso8601_duration_strict_enabled:
        return _strict_iso_duration(value)
    return _ISO_DURATION.fullmatch(value) is not None


_MISSING = object()


def _native_temporals_enabled() -> bool:
    from engine.config.settings import settings

    return settings.sync_temporal_native_values_enabled


def _aware_datetime(value: str) -> datetime | None:
    """An ISO-8601 datetime with an offset, else None (malformed or naive)."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


# Cypher's duration() spills a fractional month over at the average month length.
_SECONDS_PER_MONTH = Decimal(2_629_746)
_SECONDS_PER_DAY = Decimal(86_400)


def _native_duration(value: str) -> Duration | None:
    """The ``neo4j.time.Duration`` of an ISO-8601 duration, else None (malformed or out of range).

    Built from the captured units, so every form ``_ISO_DURATION`` accepts
    (weeks, fractional units) converts; ``Duration.from_iso_format`` refuses
    both, and the driver's constructor truncates a fractional day or month.
    Fractions follow Cypher's ``duration()``: a fractional month spills into
    days and seconds at 2 629 746 s, a fractional day stays as seconds.
    """
    match = _ISO_DURATION_UNITS.fullmatch(value)
    if match is None:
        return None
    unit = {name: Decimal(amount or 0) for name, amount in match.groupdict().items()}
    try:
        months = unit["years"] * 12 + unit["months"]
        days = unit["weeks"] * 7 + unit["days"]
        spill_days, spill_seconds = divmod((months % 1) * _SECONDS_PER_MONTH, _SECONDS_PER_DAY)
        seconds = spill_seconds + (days % 1) * _SECONDS_PER_DAY
        seconds += unit["hours"] * 3600 + unit["minutes"] * 60 + unit["seconds"]
        return Duration(months=int(months), days=int(days) + int(spill_days), seconds=float(seconds))
    except (ArithmeticError, ValueError):  # beyond Decimal precision, or the driver's (and Neo4j's) range
        return None


def _native_scalar(type_: PropertyType, value: Any) -> Any:
    """The driver-native value of one declared temporal; anything else, or a non-conforming value, unchanged.

    A value that does not conform reaches here only with
    ``sync_row_type_validation_enabled`` off (legacy pass-through): it is
    written as sent, never guessed.
    """
    if not isinstance(value, str):
        return value
    parsed: datetime | date | Duration | None
    if type_ is PropertyType.DATETIME:
        parsed = _aware_datetime(value)
    elif type_ is PropertyType.DATE:
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            parsed = None
    elif type_ is PropertyType.DURATION:
        parsed = _native_duration(value)
    else:
        return value
    return value if parsed is None else parsed


def native_value(decl: PropertySpec | ItemSpec, value: Any) -> Any:
    """``value`` as the projection writes it: declared temporals (and lists of them) driver-native."""
    if value is None or not _native_temporals_enabled():
        return value
    if decl.type is PropertyType.LIST:
        items = getattr(decl, "items", None)
        if items is None or items.type in SHAPE_TYPES or not isinstance(value, list):
            return value
        return [_native_scalar(items.type, element) for element in value]
    return _native_scalar(decl.type, value)


# JSON type names in the vocabulary declarations use; bool before int (bool is an int).
_JSON_TYPES: tuple[tuple[type | tuple[type, ...], str], ...] = (
    (bool, "bool"),
    (int, "int"),
    (float, "float"),
    (str, "string"),
    ((list, tuple), "list"),
    (dict, "map"),
)


def actual_type(value: Any) -> str:
    """The JSON type of a row value, in the vocabulary declarations use."""
    if value is None:
        return "null"
    return next((name for kind, name in _JSON_TYPES if isinstance(value, kind)), type(value).__name__)


def _iso(value: str, parse: Any) -> bool:
    try:
        parse(value)
    except ValueError:
        return False
    return True


def _is_str(value: Any) -> bool:
    return isinstance(value, str)


# Per scalar type: (accepts the JSON type, rule an accepted value must also meet, what the rule names).
_SCALAR_RULES: dict[PropertyType, tuple[Callable[[Any], bool], Callable[[Any, list[str] | None], bool], str]] = {
    PropertyType.STRING: (_is_str, lambda _v, _values: True, ""),
    PropertyType.INT: (lambda v: isinstance(v, int) and not isinstance(v, bool), lambda _v, _values: True, ""),
    PropertyType.FLOAT: (
        lambda v: isinstance(v, int | float) and not isinstance(v, bool),
        lambda v, _values: math.isfinite(v),
        "non-finite",
    ),
    PropertyType.BOOL: (lambda v: isinstance(v, bool), lambda _v, _values: True, ""),
    PropertyType.DATETIME: (_is_str, lambda v, _values: _iso(v, datetime.fromisoformat), "not an ISO-8601 datetime"),
    PropertyType.DATE: (_is_str, lambda v, _values: _iso(v, date.fromisoformat), "not an ISO-8601 date"),
    PropertyType.DURATION: (
        _is_str,
        lambda v, _values: _is_iso_duration(v),
        "not an ISO-8601 duration",
    ),
    PropertyType.ENUM: (_is_str, lambda v, values: not values or v in values, "not a declared value"),
}


def _scalar_mismatch(type_: PropertyType, values: list[str] | None, value: Any) -> str | None:
    """How ``value`` fails a scalar declaration (the ``got`` part of a defect), else None."""
    got = actual_type(value)
    rule = _SCALAR_RULES.get(type_)
    if rule is None or not rule[0](value):  # shapes are dispatched before scalars
        return got
    _accepts, valid, what = rule
    if not valid(value, values):
        return f"{got} ({what})"
    if type_ is PropertyType.DATETIME and _native_temporals_enabled() and _aware_datetime(value) is None:
        # D1: a naive datetime names no instant; it is refused, never assumed UTC.
        return f"{got} (timezone-naive ISO-8601 datetime)"
    if type_ is PropertyType.DURATION and _native_temporals_enabled() and _native_duration(value) is None:
        return f"{got} (duration out of range)"
    return None


@dataclass
class _Walk:
    """Accumulates defects and undeclared keys for one batch."""

    refuse_undeclared: bool
    defects: list[str] = field(default_factory=list)
    undeclared: Counter[str] = field(default_factory=Counter)
    # (row, path) of keys an enriched row's extension plan stores (L10): never undeclared.
    skip: set[tuple[int, str]] = field(default_factory=set)

    def defect(self, row: int, path: str, declared: str, got: str) -> None:
        self.defects.append(f"row {row} {path}: expected {declared}, got {got}")

    def undeclared_key(self, row: int, path: str, *, counted_as: str, value: Any) -> None:
        if (row, path) in self.skip:
            return
        if self.refuse_undeclared:
            self.defect(row, path, "no such declared property", actual_type(value))
        else:
            self.undeclared[counted_as] += 1


@dataclass(frozen=True)
class _At:
    """Where a value sits: its row, its defect path and the key path undeclared keys count under."""

    walk: _Walk
    row: int
    path: str
    counted_as: str

    def defect(self, declared: str, got: str) -> None:
        self.walk.defect(self.row, self.path, declared, got)

    def child(self, path_suffix: str, counted_suffix: str) -> _At:
        return _At(self.walk, self.row, f"{self.path}{path_suffix}", f"{self.counted_as}{counted_suffix}")


def _check_list(at: _At, decl: PropertySpec | ItemSpec, value: Any) -> None:
    items = getattr(decl, "items", None)
    if not isinstance(value, list):
        at.defect(render_declared_type(decl.type, decl.values, items), actual_type(value))
        return
    if items is None:  # unreachable: PropertySpec.validate_shape requires items
        at.defect(render_declared_type(decl.type, decl.values, items), "undeclared element type")
        return
    item_declared = render_declared_type(items.type, items.values, None)
    for index, element in enumerate(value):
        element_at = at.child(f"[{index}]", "[]")
        if element is None:
            element_at.defect(item_declared, "null")
        else:
            _check_value(element_at, items, element)


def _check_map_value(at: _At, decl: PropertySpec | ItemSpec, value: Any) -> None:
    if not isinstance(value, dict):
        at.defect(render_declared_type(decl.type, decl.values, None), actual_type(value))
        return
    _check_map(at, decl.properties or [], value)


def _check_scalar(at: _At, decl: PropertySpec | ItemSpec, value: Any) -> None:
    got = _scalar_mismatch(decl.type, decl.values, value)
    if got is not None:
        at.defect(render_declared_type(decl.type, decl.values, None), got)


_SHAPE_CHECKS: dict[PropertyType, Callable[[_At, PropertySpec | ItemSpec, Any], None]] = {
    PropertyType.LIST: _check_list,
    PropertyType.MAP: _check_map_value,
}


def _check_value(at: _At, decl: PropertySpec | ItemSpec, value: Any) -> None:
    """Check a non-null ``value`` against ``decl``; lists and maps recurse."""
    _SHAPE_CHECKS.get(decl.type, _check_scalar)(at, decl, value)


def _check_member(at: _At, prop: PropertySpec, member: Any) -> None:
    """One declared map member: missing, null, or a value to check."""
    if member is _MISSING:
        if prop.required:
            at.defect(f"{prop.declared_type} (required)", "missing")
    elif member is None:
        if prop.required or not prop.nullable:
            at.defect(f"{prop.declared_type} (non-null)", "null")
    else:
        _check_value(at, prop, member)


def _check_map(at: _At, properties: list[PropertySpec], value: dict[str, Any]) -> None:
    declared = {prop.name: prop for prop in properties}
    for prop in properties:
        _check_member(at.child(f".{prop.name}", f".{prop.name}"), prop, value.get(prop.name, _MISSING))
    for key in value:
        if key not in declared:
            at.walk.undeclared_key(at.row, f"{at.path}.{key}", counted_as=f"{at.counted_as}.{key}", value=value[key])


def _native_member(decl: PropertySpec | None, value: Any) -> Any:
    return value if decl is None else native_value(decl, value)


def _project_child_item(
    item: dict[str, Any],
    keep: frozenset[str],
    fill: dict[str, Any],
    declared: dict[str, PropertySpec],
) -> dict[str, Any]:
    row = {key: value for key, value in item.items() if key in keep}
    for key, value in fill.items():
        if key not in row:
            row[key] = value
    return {key: _native_member(declared.get(key), value) for key, value in row.items()}


@dataclass(frozen=True)
class ChildProjection:
    """One childsync block: which item keys reach the child node, and whether it is static."""

    field: str
    targetid: str
    item: PropertySpec  # the list<map> declaration on the parent
    writable: frozenset[str]  # item ∩ child node declared, storable
    static: bool
    edge_keys: frozenset[str]  # item keys written on the relationship, not the child node
    fromrow: tuple[str, ...]  # parent-row keys that fill an item missing that edge key
    # Keys under the item-level ``provenance``: on the child node (item and
    # child node both declare it) and on the line edge (item and edge do).
    governed_node: frozenset[str] = frozenset()
    governed_edge: frozenset[str] = frozenset()
    identity: str | None = None  # the childsync edgeidentity (a buyer line's key)

    @classmethod
    def from_spec(
        cls, domain_spec: DomainSpec, item: PropertySpec, child: ChildSyncSpec, parent_label: str = ""
    ) -> ChildProjection:
        """Writable keys: declared by the item map and by the child node, storable on both."""
        child_node = _node(domain_spec, child.targetnode)
        child_props = _properties(child_node)
        writable = frozenset(
            prop.name
            for prop in _item_properties(item)
            if prop.name in child_props and not prop.wire_only and not child_props[prop.name].wire_only
        )
        item_names = {prop.name for prop in _item_properties(item)}
        edge_keys = frozenset(name for name in (child.edgeproperties or []) if name in item_names)
        fromrow = tuple(name for name in (child.fromrow or []) if name in edge_keys)
        static = child_node is not None and child_node.managedby is ManagedByType.STATIC
        # Item-level provenance: governs every non-identity key the item writes.
        item_governed = two_writer_domain(domain_spec) and item_provenance_declared(_item_properties(item))
        governed_node: frozenset[str] = frozenset()
        if item_governed and child_node is not None and item_provenance_declared(child_node.properties):
            if ITEM_PROVENANCE in writable:
                governed_node = writable - {ITEM_PROVENANCE, child.targetid}
        governed_edge: frozenset[str] = frozenset()
        edges = childsync_edges(domain_spec, parent_label, child)
        if (
            item_governed
            and ITEM_PROVENANCE in edge_keys
            and any(item_provenance_declared(e.properties) for e in edges)
        ):
            governed_edge = edge_keys - {ITEM_PROVENANCE, child.edgeidentity or ""}
        return cls(
            child.field,
            child.targetid,
            item,
            writable,
            static,
            edge_keys,
            fromrow,
            governed_node,
            governed_edge,
            child.edgeidentity,
        )

    @property
    def keyed(self) -> bool:
        """The block writes keyed buyer lines (an edge identity among its edge keys)."""
        return self.identity is not None and self.identity in self.edge_keys

    def carried_prop(self, key: str) -> PropertySpec | None:
        """The item declaration of a parent-row key this child copies onto its edge."""
        if key not in self.fromrow:
            return None
        for prop in _item_properties(self.item):
            if prop.name == key:
                return prop
        return None

    def project(self, items: Any, parent: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Each item map keeping only the writable keys; non-maps are dropped.

        With buyer line identity on, edge keys are kept too, and a parent-row
        ``fromrow`` value fills an item that does not carry that key. The item
        value wins, including a blank string.
        """
        keep, fill = self._project_keep_and_fill(parent)
        declared = {prop.name: prop for prop in _item_properties(self.item)}
        projected: list[dict[str, Any]] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            projected.append(_project_child_item(item, keep, fill, declared))
        return projected

    def _project_keep_and_fill(self, parent: dict[str, Any] | None) -> tuple[frozenset[str], dict[str, Any]]:
        from engine.config.settings import settings

        keep = self.writable
        fill: dict[str, Any] = {}
        if settings.buyer_line_identity_enabled and self.edge_keys:
            keep = self.writable | self.edge_keys
            source = parent or {}
            fill = {key: source[key] for key in self.fromrow if key in source}
        return keep, fill

    @property
    def confidence_edge(self) -> frozenset[str]:
        """Line-edge values that take an ``X_confidence`` companion (A2 (b)): edge keys but the identity."""
        excluded = {self.identity or "", ITEM_PROVENANCE}
        return frozenset(
            key
            for key in self.edge_keys
            if key not in excluded
            and not key.endswith(PROVENANCE_SUFFIX)
            # A declared property named like the companion keeps its own value.
            and confidence_companion(key) not in self.edge_keys
        )

    @property
    def promotion_edge(self) -> frozenset[str]:
        """Line-edge values a captured ``xenr_`` copy is promoted into (D22): edge keys but the identity.

        Wider than ``confidence_edge``: a declared ``X_confidence`` beside X stops
        X taking a generated companion, not X being promoted.
        """
        excluded = {self.identity or "", ITEM_PROVENANCE}
        return frozenset(
            key
            for key in self.edge_keys
            if key not in excluded and not key.endswith(PROVENANCE_SUFFIX) and not key.endswith(CONFIDENCE_SUFFIX)
        )

    @property
    def confidence_node(self) -> frozenset[str]:
        """Child-node values that take an ``X_confidence`` companion: written keys but the id (never static)."""
        if self.static:
            return frozenset()
        excluded = {self.targetid, ITEM_PROVENANCE}
        return frozenset(
            key
            for key in self.writable - self.edge_keys
            if key not in excluded
            and not key.endswith(PROVENANCE_SUFFIX)
            and confidence_companion(key) not in self.writable
        )


# ── enriched extension capture (L10, FROZEN addendum A2, D18-D22) ─────────────
#
# With ``sync_enriched_extension_capture_enabled`` (on top of the two-writer
# contract) a key an enriched row or keyed line item carries that the pack does
# not declare is captured as ``xenr_<name>`` on the same node (row) or line
# edge (item), with ``xenr_<name>_provenance = "enriched"`` and, when sent, its
# ``<name>_confidence`` as ``xenr_<name>_confidence``. An enriched declared
# value's ``X_confidence`` is stored beside it. Observed rows never capture: an
# undeclared key or a confidence companion there is dropped and counted, as
# before. Captured values reach no gate, score or traversal (pack admission
# refuses ``xenr_`` declarations) until a reviewed pack declares the key and
# promotion (D22) copies the value into it.

EXTENSION_PREFIX = "xenr_"
CONFIDENCE_SUFFIX = "_confidence"
EXTENSION_MAX_KEYS = 32  # D21: extension keys per row (and per line item)
EXTENSION_MAX_VALUE_BYTES = 4096  # D21: 4 KiB per value
EXTENSION_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")  # D21
# The submap a projected line item carries into the Cypher; never stored.
ITEM_EXTENSIONS = "_l9_ext"
SYNC_ACK_EXTENSIONS_SCHEMA = "l9.ceg.sync-ack/v1.1"
EXTENSION_REFUSALS = frozenset({REFUSAL_EXTENSION_PROPERTY_REJECTED, REFUSAL_CONFIDENCE_INVALID})
_INT64 = (-(2**63), 2**63 - 1)


def extension_capture_enabled() -> bool:
    """A2 applies: capture is on and so is the two-writer contract it rides on."""
    from engine.config.settings import settings

    return settings.sync_enriched_extension_capture_enabled and settings.sync_writer_scoped_line_delete_enabled


def extension_promotion_enabled() -> bool:
    """D22 promotion applies (capture on and its own flag on)."""
    from engine.config.settings import settings

    return extension_capture_enabled() and settings.sync_extension_promotion_enabled


def extension_key(name: str) -> str:
    """Where a captured key is stored: ``xenr_<name>``."""
    return f"{EXTENSION_PREFIX}{name}"


def confidence_companion(name: str) -> str:
    """Where a value's confidence is stored: ``<name>_confidence``."""
    return f"{name}{CONFIDENCE_SUFFIX}"


def _extension_scalar(value: Any) -> bool:
    if isinstance(value, bool | str):
        return True
    if isinstance(value, int):
        return _INT64[0] <= value <= _INT64[1]
    return isinstance(value, float) and math.isfinite(value)


def _extension_value_size(value: Any) -> int:
    """A string's UTF-8 bytes; anything else, its compact JSON encoding."""
    import json

    if isinstance(value, str):
        return len(value.encode())
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def extension_value_valid(value: Any) -> bool:
    """D21: a scalar, or a homogeneous list of scalars, of at most 4 KiB."""
    if isinstance(value, list):
        if not all(_extension_scalar(element) for element in value):
            return False
        if len({type(element) for element in value}) > 1:
            return False  # Neo4j stores homogeneous lists only
    elif not _extension_scalar(value):
        return False
    try:
        size = _extension_value_size(value)
    except UnicodeEncodeError:
        return False  # a lone surrogate has no UTF-8 form: a broken bound, not a failed request
    return size <= EXTENSION_MAX_VALUE_BYTES


def extension_name_valid(name: str) -> bool:
    """D21 name rule; a name already carrying the ``xenr_`` prefix is refused."""
    return bool(EXTENSION_NAME.fullmatch(name)) and not name.startswith(EXTENSION_PREFIX)


def confidence_valid(value: Any) -> bool:
    """A2 (b): a finite number in [0.0, 1.0].

    The range is tested first: Python compares an int with a float exactly, so
    an oversized int (``10**400``) is refused here instead of overflowing
    ``math.isfinite``; NaN fails the range test as well.
    """
    return (
        isinstance(value, int | float) and not isinstance(value, bool) and 0.0 <= value <= 1.0 and math.isfinite(value)
    )


@dataclass(frozen=True)
class MapExtensions:
    """How one enriched map (a row, or a keyed line item) splits its undeclared keys."""

    captured: dict[str, Any]  # name -> non-null value, stored as xenr_<name>
    captured_confidence: dict[str, Any]  # captured name -> confidence (None: none sent)
    declared_confidence: dict[str, Any]  # declared value name -> confidence (None: none sent)
    handled: frozenset[str]  # keys stored or deliberately ignored: never counted as dropped
    refusal: str | None


def _confidence_entry(value: Any) -> tuple[Any, bool]:
    """``(confidence, valid)``: an explicit null is no confidence."""
    if value is None:
        return None, True
    return value, confidence_valid(value)


def classify_extensions(
    values: dict[str, Any],
    declared: frozenset[str],
    confidence_targets: frozenset[str],
    pii: frozenset[str] = frozenset(),
) -> MapExtensions:
    """Split an enriched map's undeclared keys into captures and confidences (A2 (a), (b); D21).

    ``declared`` are the keys the pack declares on this map (never captured);
    ``confidence_targets`` the declared values that take an ``X_confidence``.
    A key ending ``_provenance`` is never captured (dropped, as before); one
    ending ``_confidence`` is a companion: of a declared target or of a
    captured key sent beside it, else dropped. A null extension value is
    ignored (null never clears). The first bound broken refuses the map.
    ``pii`` are the names the pack declares in ``compliance.pii.fields``:
    such a key is never captured and refuses the map like a broken bound
    (``extension_property_rejected``), so no PII value is stored as ``xenr_``.
    """
    captured, handled, rejected = _capture_extension_candidates(values, declared, pii)
    captured_confidence, declared_confidence, invalid_confidence = _classify_confidence_keys(
        values, declared, confidence_targets, captured, handled
    )
    for name in captured:
        captured_confidence.setdefault(name, None)
    for name in confidence_targets:
        if values.get(name) is not None:
            declared_confidence.setdefault(name, None)
    refusal = None
    if rejected:
        refusal = REFUSAL_EXTENSION_PROPERTY_REJECTED
    elif invalid_confidence:
        refusal = REFUSAL_CONFIDENCE_INVALID
    return MapExtensions(captured, captured_confidence, declared_confidence, frozenset(handled), refusal)


def _capture_extension_candidates(
    values: dict[str, Any], declared: frozenset[str], pii: frozenset[str]
) -> tuple[dict[str, Any], set[str], bool]:
    candidates = [
        key
        for key in values
        if key not in declared and not key.endswith(CONFIDENCE_SUFFIX) and not key.endswith(PROVENANCE_SUFFIX)
    ]
    rejected = len(candidates) > EXTENSION_MAX_KEYS
    captured: dict[str, Any] = {}
    handled: set[str] = set()
    for key in candidates:
        value = values[key]
        handled.add(key)
        if not extension_name_valid(key) or key.lower() in pii:
            rejected = True
        elif value is not None:
            if not extension_value_valid(value):
                rejected = True
            else:
                captured[key] = value
    return captured, handled, rejected


def _classify_confidence_keys(
    values: dict[str, Any],
    declared: frozenset[str],
    confidence_targets: frozenset[str],
    captured: dict[str, Any],
    handled: set[str],
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    invalid_confidence = False
    captured_confidence: dict[str, Any] = {}
    declared_confidence: dict[str, Any] = {}
    for key, value in values.items():
        if key in declared or not key.endswith(CONFIDENCE_SUFFIX):
            continue
        base = key[: -len(CONFIDENCE_SUFFIX)]
        if base in confidence_targets and values.get(base) is not None:
            target = declared_confidence
        elif base in captured:
            target = captured_confidence
        else:
            continue  # the confidence of no value written: dropped and counted
        confidence, valid = _confidence_entry(value)
        invalid_confidence = invalid_confidence or not valid
        target[base] = confidence
        handled.add(key)
    return captured_confidence, declared_confidence, invalid_confidence


def pii_field_names(domain_spec: DomainSpec) -> frozenset[str]:
    """The names a pack declares in ``compliance.pii.fields``, lowercased (empty when none)."""
    return _pii_fields(domain_spec)


def _pii_fields(domain_spec: DomainSpec) -> frozenset[str]:
    """The names a pack declares in ``compliance.pii.fields``, lowercased (empty when none)."""
    compliance = domain_spec.compliance
    pii = compliance.pii if compliance is not None else None
    if pii is None:
        return frozenset()
    return frozenset(str(name).lower() for name in pii.fields)


def stored_extensions(found: MapExtensions) -> dict[str, Any]:
    """The ``xenr_`` properties a map writes: each captured value, its enriched label and its confidence.

    A captured value written without a confidence removes the stored one (it
    moved with the old value); an omitted key writes nothing.
    """
    stored: dict[str, Any] = {}
    for name, value in sorted(found.captured.items()):
        key = extension_key(name)
        stored[key] = value
        stored[provenance_companion(key)] = PROVENANCE_ENRICHED
        stored[confidence_companion(key)] = found.captured_confidence.get(name)
    return stored


@dataclass(frozen=True)
class RowExtensions:
    """One enriched row's extension plan: the row map, then each keyed line item by (field, index)."""

    row: MapExtensions
    items: dict[tuple[str, int], MapExtensions]

    @property
    def refusal(self) -> str | None:
        if self.row.refusal is not None:
            return self.row.refusal
        for _key, item in sorted(self.items.items()):
            if item.refusal is not None:
                return item.refusal
        return None

    def skipped_paths(self) -> set[str]:
        """Walk paths of the keys this plan stores or ignores: never an undeclared defect or drop."""
        paths = set(self.row.handled)
        for (field_name, index), item in self.items.items():
            paths.update(f"{field_name}[{index}].{key}" for key in item.handled)
        return paths

    def captured_names(self) -> list[str]:
        """Captured keys by ack name: ``<key>`` on the row, ``<field>[].<key>`` on a line item."""
        names = sorted(self.row.captured)
        for (field_name, _index), item in sorted(self.items.items()):
            names.extend(f"{field_name}[].{key}" for key in sorted(item.captured))
        return names


@dataclass(frozen=True)
class SyncRowContract:
    """What one node sync endpoint's rows may carry, built from the tenant spec."""

    path: str
    target_label: str
    idproperty: str
    properties: dict[str, PropertySpec]
    children: tuple[ChildProjection, ...]
    taxonomy_lists: frozenset[str]  # taxonomy fields declared list<scalar>
    marker_counts: bool  # the domain reads a declared `line_provenance` as the two-writer marker
    # Names in the pack's compliance.pii.fields (lowercased): never captured (L10, Q5).
    pii_fields: frozenset[str] = frozenset()

    @classmethod
    def from_spec(cls, domain_spec: DomainSpec, endpoint: SyncEndpointSpec) -> SyncRowContract:
        """Build the contract, or raise ``ValueError`` listing the endpoint's shape defects."""
        defects = endpoint_shape_defects(domain_spec, endpoint)
        if endpoint.targetedge or not endpoint.targetnode or not endpoint.idproperty:
            defects = defects or [f"sync {endpoint.path}: not a node sync endpoint (targetnode + idproperty)"]
        if defects:
            raise ValueError("; ".join(defects))
        props = _properties(_node(domain_spec, endpoint.targetnode))
        return cls(
            path=endpoint.path,
            target_label=str(endpoint.targetnode),
            idproperty=str(endpoint.idproperty),
            properties=props,
            children=tuple(
                ChildProjection.from_spec(domain_spec, props[child.field], child, str(endpoint.targetnode))
                for child in endpoint.childsync or []
            ),
            taxonomy_lists=frozenset(
                edge.field for edge in endpoint.taxonomyedges or [] if props[edge.field].type is PropertyType.LIST
            ),
            marker_counts=two_writer_domain(domain_spec),
            pii_fields=_pii_fields(domain_spec),
        )

    @property
    def stored(self) -> frozenset[str]:
        """Node properties the generator writes: declared and storable."""
        return frozenset(name for name, prop in self.properties.items() if not prop.wire_only)

    @property
    def versioned(self) -> bool:
        """The target node declares an int ``sync_version``: rows carry the stale-write guard."""
        declared = self.properties.get(SYNC_VERSION)
        return declared is not None and declared.type is PropertyType.INT

    @property
    def governed(self) -> frozenset[str]:
        """Stored target-node properties whose provenance companion is declared (never the id).

        None where the marker does not count: every ``enriched`` row is refused there, so there is one
        writer, nothing to rank, and no label to write for it.
        """
        if not self.marker_counts:
            return frozenset()
        governed = provenance_governed(list(self.properties.values())) - {self.idproperty}
        return frozenset(name for name in governed if provenance_companion(name) in self.stored)

    @property
    def marked(self) -> frozenset[str]:
        """M2-L5B: governed fields that may carry a conflict marker.

        Not a field the pack declares PII (the marker is never carried for one), and not one whose
        ``F_state`` or ``F_conflict`` name the pack already declares (that property keeps its meaning).
        """
        return self.governed & conflict_marker_fields(list(self.properties.values()), self.pii_fields)

    def _marker_key(self, key: str) -> str | None:
        """The base field name of an undeclared ``*_state`` / ``*_conflict`` row key, else None."""
        if key in self.properties or key.startswith(EXTENSION_PREFIX):
            return None
        for suffix in MARKER_SUFFIXES:
            if key.endswith(suffix) and len(key) > len(suffix):
                return key[: -len(suffix)]
        return None

    def _carries_markers(self) -> bool:
        return self.writer_scoped and conflict_marker_enabled()

    @property
    def declares_line_provenance(self) -> bool:
        """The target node declares the writer marker ``line_provenance: enum[observed|enriched]``, and it counts."""
        declared = self.properties.get(LINE_PROVENANCE)
        return self.marker_counts and declared is not None and _is_provenance_declaration(declared)

    @property
    def writer_scoped(self) -> bool:
        """The two-writer line contract applies: its flag is on and the target declares the marker."""
        from engine.config.settings import settings

        return settings.sync_writer_scoped_line_delete_enabled and self.declares_line_provenance

    @property
    def captures_extensions(self) -> bool:
        """A2 applies to this endpoint: the two-writer contract does and capture is on."""
        return self.writer_scoped and extension_capture_enabled()

    @property
    def confidence_targets(self) -> frozenset[str]:
        """Stored node values that take an ``X_confidence`` (A2 (b)): not the id, marker, versions or companions."""
        excluded = {self.idproperty, LINE_PROVENANCE, SYNC_VERSION, *SYNC_VERSION_BY_WRITER.values()}
        return frozenset(
            name
            for name in self.stored
            if name not in excluded
            and not name.endswith(PROVENANCE_SUFFIX)
            and not _is_list_of_map(self.properties[name])
            # A declared property named like the companion keeps its own value.
            and confidence_companion(name) not in self.properties
        )

    @property
    def promotion_targets(self) -> frozenset[str]:
        """Stored node values a captured ``xenr_`` copy is promoted into (D22).

        Wider than ``confidence_targets``: a declared ``X_confidence`` beside X
        stops X taking a generated companion, not X being promoted. A name
        ending ``_confidence`` is never a target (its ``xenr_`` form is a
        captured value's confidence, not a captured value).
        """
        excluded = {self.idproperty, LINE_PROVENANCE, SYNC_VERSION, *SYNC_VERSION_BY_WRITER.values()}
        return frozenset(
            name
            for name in self.stored
            if name not in excluded
            and not name.endswith(PROVENANCE_SUFFIX)
            and not name.endswith(CONFIDENCE_SUFFIX)
            and not _is_list_of_map(self.properties[name])
        )

    def _declared_row_keys(self) -> frozenset[str]:
        """Row keys the pack declares: target properties and keys a childsync carries (``fromrow``)."""
        carried = {key for child in self.children for key in child.fromrow}
        withdrawn = {WITHDRAWN_FIELDS} if self.writer_scoped and withdrawal_enabled() else set()
        # M2-L5B: a marker key is a contract key, never a captured extension.
        markers = {key for name in self.marked for key in marker_keys(name)} if self._carries_markers() else set()
        return frozenset(self.properties) | frozenset(carried) | frozenset(withdrawn) | frozenset(markers)

    def extension_plan(self, row: Any) -> RowExtensions | None:
        """The capture plan of an enriched row under A2; None for any other row or with capture off."""
        if not self.captures_extensions or not isinstance(row, dict):
            return None
        if row.get(LINE_PROVENANCE) != PROVENANCE_ENRICHED:
            return None
        items: dict[tuple[str, int], MapExtensions] = {}
        for child in self.children:
            values = row.get(child.field)
            if not child.keyed or not isinstance(values, list):
                continue
            declared = frozenset(prop.name for prop in _item_properties(child.item))
            targets = child.confidence_edge | child.confidence_node
            for index, item in enumerate(values):
                if isinstance(item, dict):
                    items[(child.field, index)] = classify_extensions(item, declared, targets, self.pii_fields)
        return RowExtensions(
            classify_extensions(row, self._declared_row_keys(), self.confidence_targets, self.pii_fields), items
        )

    def _row_refusal(self, row: dict[str, Any], permitted: str) -> str | None:
        """Why the two-writer admission refuses ``row`` whole, else None (first reason wins).

        ``permitted`` is the one ``line_provenance`` the verified writer node may declare (A1).
        """
        writer, refusal = _writer_identity_refusal(row, permitted)
        if refusal is not None or writer is None:
            return refusal
        refusal = self._governed_provenance_refusal(row, writer)
        if refusal is not None:
            return refusal
        refusal = self._keyed_line_refusal(row, writer)
        if refusal is not None:
            return refusal
        if conflict_marker_enabled():
            refusal = self._marker_refusal(row, writer)
            if refusal is not None:
                return refusal
        if WITHDRAWN_FIELDS in row and withdrawal_enabled():
            refusal = self._withdrawal_refusal(row.get(WITHDRAWN_FIELDS), writer)
            if refusal is not None:
                return refusal
        plan = self.extension_plan(row)
        return plan.refusal if plan is not None else None

    def _governed_provenance_refusal(self, row: dict[str, Any], writer: str) -> str | None:
        if writer == PROVENANCE_OBSERVED:
            for name in sorted(self.governed):
                if name in row and row.get(provenance_companion(name)) != PROVENANCE_OBSERVED:
                    return REFUSAL_NODE_PROVENANCE_NOT_OBSERVED
            return None
        # Only the system of record asserts an observed value: an enriched row
        # claiming one would overwrite it (CTO recommendation, pending master).
        for name in sorted(self.governed):
            if row.get(provenance_companion(name)) == PROVENANCE_OBSERVED:
                return REFUSAL_LINE_PROVENANCE_MISMATCH
        return None

    def _keyed_line_refusal(self, row: dict[str, Any], writer: str) -> str | None:
        for child in self.children:
            if not child.keyed:
                continue
            items = row.get(child.field)
            if items is None:
                continue  # omitted or null: no line is touched
            # A malformed list or item is refused here, whether or not row type
            # validation runs: the projection would drop it and delete this writer's lines.
            if not isinstance(items, list):
                return REFUSAL_ITEM_PROVENANCE_ABSENT
            for item in items:
                refusal = _keyed_item_refusal(item, child, writer)
                if refusal is not None:
                    return refusal
        return None

    def _marker_refusal(self, row: dict[str, Any], writer: str) -> str | None:
        """M2-L5B (contract v1): a marker names a governed, non-PII field, rides an enriched row, and is well formed."""
        carried = False
        for key in row:
            name = self._marker_key(key)
            if name is None:
                continue
            if name.lower() in self.pii_fields:
                return REFUSAL_CONFLICT_MARKER_PII_FIELD
            if name not in self.marked:
                return REFUSAL_CONFLICT_MARKER_FIELD_NOT_GOVERNED
            carried = True
        if not carried:
            return None
        if writer != PROVENANCE_ENRICHED:
            return REFUSAL_CONFLICT_MARKER_INVALID  # contract v1 names the enrichment writer only
        for name in sorted(self.marked):
            state_key, conflict_key = marker_keys(name)
            if not marker_valid(row.get(state_key), row.get(conflict_key)):
                return REFUSAL_CONFLICT_MARKER_INVALID
        return None

    def marker_projection(self, row: dict[str, Any]) -> dict[str, Any]:
        """The ``row.marker`` map the write reads: per marked field, the state and conflict it stores.

        An enriched row names every marked field: ``known`` (absent, null or explicit) projects nulls,
        which is the reset; ``unknown`` projects its state and a null conflict; ``conflicting`` its
        state and the stored JSON. An observed row projects nothing (it never writes a marker).
        """
        if row.get(LINE_PROVENANCE) != PROVENANCE_ENRICHED:
            return {}
        marker: dict[str, Any] = {}
        for name in sorted(self.marked):
            state_key, conflict_key = marker_keys(name)
            state = row.get(state_key)
            conflict = row.get(conflict_key)
            if state == MARKER_CONFLICTING and isinstance(conflict, dict):
                marker[state_key], marker[conflict_key] = state, stored_conflict(conflict)
            elif state == MARKER_UNKNOWN:
                marker[state_key], marker[conflict_key] = state, None
            else:
                marker[state_key], marker[conflict_key] = None, None
        return marker

    def _withdrawal_refusal(self, listed: Any, writer: str) -> str | None:
        """M2-L3 Half B: only the enrichment writer withdraws, and only provenance-governed fields."""
        if writer != PROVENANCE_ENRICHED:
            return REFUSAL_WITHDRAWAL_NOT_ENRICHED
        if not isinstance(listed, list) or any(
            not isinstance(name, str) or name not in self.governed for name in listed
        ):
            return REFUSAL_WITHDRAWAL_FIELD_NOT_GOVERNED
        return None

    def writer_refusals(self, batch: list[Any]) -> list[WriterRefusal]:
        """Rows the two-writer admission refuses whole; empty when the contract does not apply.

        The verified writer node (``engine.sync.writer_context``) must be mapped in
        ``settings.sync_writer_node_provenance``; each row's ``line_provenance``
        must equal its mapped value. Non-mapping rows are left to the type
        validation that already refuses them.
        """
        if not self.writer_scoped:
            return []
        from engine.config.settings import settings
        from engine.sync.writer_context import current_writer_node

        node = current_writer_node()
        permitted = settings.sync_writer_node_provenance.get(node) if node is not None else None
        refusals: list[WriterRefusal] = []
        for index, row in enumerate(batch):
            if not isinstance(row, dict):
                continue
            # A1: no verified node, or an unmapped one, refuses every row of the sync.
            reason = REFUSAL_WRITER_NODE_UNMAPPED if permitted is None else self._row_refusal(row, permitted)
            if reason is not None:
                refusals.append(WriterRefusal(index, row.get(self.idproperty), reason, row.get(SYNC_VERSION)))
        return refusals

    def _walk_field(self, walk: _Walk, index: int, key: str, value: Any) -> None:
        """One top-level key of a row: undeclared, null, or a value to check."""
        if key == WITHDRAWN_FIELDS and self.writer_scoped and withdrawal_enabled():
            return  # M2-L3: a row-level wire key the writer admission checks, never a node value
        if self._carries_markers() and self._marker_key(key) in self.marked:
            return  # M2-L5B: a marker key the writer admission checks, written through row.marker
        prop = self.properties.get(key)
        if prop is None:
            carried = self._carried(key)
            if carried is not None:
                self._check_carried(walk, index, key, carried, value)
                return
            walk.undeclared_key(index, key, counted_as=key, value=value)
        elif value is None:
            if key != self.idproperty and not prop.nullable:
                walk.defect(index, key, f"{prop.declared_type} (non-null)", "null")
        else:
            _check_value(_At(walk, index, key, key), prop, value)

    def _walk_row(self, walk: _Walk, index: int, row: Any) -> None:
        if not isinstance(row, dict):
            walk.defects.append(f"row {index}: expected map, got {actual_type(row)}")
            return
        if row.get(self.idproperty) is None:
            got = "missing" if self.idproperty not in row else "null"
            id_declared = self.properties[self.idproperty].declared_type
            walk.defect(index, self.idproperty, f"{id_declared} (required id)", got)
        if self._requires_version() and row.get(SYNC_VERSION) is None:
            # Stale-write guard: a versioned row must name its version; null never reaches the write.
            got = "missing" if SYNC_VERSION not in row else "null"
            walk.defect(index, SYNC_VERSION, _STALE_WRITE_INT, got)
        for key, value in row.items():
            self._walk_field(walk, index, key, value)

    @property
    def precedence(self) -> bool:
        """Provenance precedence applies: its flag is on and the domain has the two-writer contract."""
        from engine.config.settings import settings

        return settings.sync_provenance_precedence_enabled and self.marker_counts

    def _requires_version(self) -> bool:
        return self.precedence and self.versioned

    def _carried(self, key: str) -> PropertySpec | None:
        """A parent-row key a childsync copies onto its relationship, when line identity is on."""
        from engine.config.settings import settings

        if not settings.buyer_line_identity_enabled:
            return None
        for child in self.children:
            carried = child.carried_prop(key)
            if carried is not None:
                return carried
        return None

    def _check_carried(self, walk: _Walk, index: int, key: str, carried: PropertySpec, value: Any) -> None:
        """Type-check a fromrow value. It is declared, so it is not an undeclared drop."""
        if value is None:
            if not carried.nullable:
                walk.defect(index, key, f"{carried.declared_type} (non-null)", "null")
            return
        _check_value(_At(walk, index, key, key), carried, value)

    def _walk(self, batch: list[Any], *, refuse_undeclared: bool) -> _Walk:
        walk = _Walk(refuse_undeclared=refuse_undeclared)
        for index, row in enumerate(batch):
            plan = self.extension_plan(row)
            if plan is not None:
                walk.skip.update((index, path) for path in plan.skipped_paths())
            self._walk_row(walk, index, row)
        return walk

    def defects(self, batch: list[Any], *, refuse_undeclared: bool) -> list[str]:
        """Every defect of every row; empty when the whole batch conforms."""
        return self._walk(batch, refuse_undeclared=refuse_undeclared).defects

    def version_defects(self, batch: list[Any]) -> list[str]:
        """Rows the stale-write guard cannot compare: no int ``sync_version`` on a versioned target.

        ``defects`` reports these too; this check stands alone so the guard holds
        with ``sync_row_type_validation_enabled`` off. Empty when the guard is off.
        """
        if not self._requires_version():
            return []
        walk = _Walk(refuse_undeclared=False)
        for index, row in enumerate(batch):
            if not isinstance(row, dict):
                continue
            version = row.get(SYNC_VERSION)
            if version is None:
                got = "missing" if SYNC_VERSION not in row else "null"
                walk.defect(index, SYNC_VERSION, _STALE_WRITE_INT, got)
            elif isinstance(version, bool) or not isinstance(version, int):
                walk.defect(index, SYNC_VERSION, _STALE_WRITE_INT, actual_type(version))
        return walk.defects

    def project(self, batch: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Rows in write shape, plus how often each undeclared key was dropped.

        ``node`` keeps only declared, storable properties present in the row
        (absent stays absent, so ``SET n += row.node`` leaves them unchanged;
        an explicit null still removes one). ``children`` keeps, per childsync
        field, each item's properties the child node declares. An omitted child
        field is null and does not replace keyed relationships; a present list does.
        Under the two-writer contract an explicit null child field is omitted too.
        Declared temporals are written driver-native (``native_value``).
        """
        dropped = self._walk(batch, refuse_undeclared=False).undeclared
        stored = self.stored
        writer_scoped = self.writer_scoped
        if writer_scoped:
            # The writer marker leaves the node: it names the row's writer, it is no node value.
            stored = stored - {LINE_PROVENANCE}
        rows = [self._project_one_row(row, stored, writer_scoped=writer_scoped) for row in batch]
        if writer_scoped:
            self._attach_writer_scoped_fields(rows, batch)
        if self.captures_extensions:
            for projected, row in zip(rows, batch, strict=True):
                self._project_extensions(projected, row)
        return rows, dict(sorted(dropped.items()))

    def _project_one_row(self, row: dict[str, Any], stored: frozenset[str], *, writer_scoped: bool) -> dict[str, Any]:
        return {
            "node": {key: native_value(self.properties[key], value) for key, value in row.items() if key in stored},
            "children": {
                child.field: None
                if child.field not in row or (writer_scoped and row[child.field] is None)
                else child.project(row[child.field], row)
                for child in self.children
            },
        }

    def _attach_writer_scoped_fields(self, rows: list[dict[str, Any]], batch: list[dict[str, Any]]) -> None:
        for projected, row in zip(rows, batch, strict=True):
            projected[LINE_PROVENANCE] = row.get(LINE_PROVENANCE)
        if withdrawal_enabled():
            # M2-L3 Half B: the names the write may remove (admission already refused anything else).
            for projected, row in zip(rows, batch, strict=True):
                listed = row.get(WITHDRAWN_FIELDS)
                names = [str(name) for name in listed] if isinstance(listed, list) else []
                projected["withdrawn"] = names
                projected["withdraw"] = dict.fromkeys(names, True)  # read per governed name by the write
        if conflict_marker_enabled():
            # M2-L5B: what the write stores per marked field (admission already refused anything else).
            for projected, row in zip(rows, batch, strict=True):
                projected["marker"] = self.marker_projection(row)

    def _project_extensions(self, projected: dict[str, Any], row: dict[str, Any]) -> None:
        """Add A2's write shape to one projected row (capture on).

        ``row.ext`` holds the row's ``xenr_`` properties. Each value the row
        writes takes its ``X_confidence`` beside it in ``row.node`` (null when
        none is sent, or when the row is observed: the confidence moves with
        the value it described). Each keyed line item carries ``_l9_ext``:
        ``rel`` (its ``xenr_`` properties and the confidences of ungoverned
        edge values), ``conf`` (confidences of governed edge values, resolved
        with their value's precedence) and ``node`` (child-node confidences).
        """
        plan = self.extension_plan(row)
        _project_node_confidences(projected["node"], self.confidence_targets, self.governed, plan)
        projected["ext"] = stored_extensions(plan.row) if plan else {}
        for child in self.children:
            items = projected["children"].get(child.field)
            if not child.keyed or items is None:
                continue
            sources = [item for item in row.get(child.field) or [] if isinstance(item, dict)]
            for index, (item, source) in enumerate(zip(items, sources, strict=True)):
                found = plan.items.get((child.field, index)) if plan else None
                item[ITEM_EXTENSIONS] = _line_extension_maps(child, item, source, found, enriched=plan is not None)


def _writer_identity_refusal(row: dict[str, Any], permitted: str) -> tuple[str | None, str | None]:
    writer = row.get(LINE_PROVENANCE)
    if writer is None:
        return None, REFUSAL_LINE_PROVENANCE_ABSENT
    if not isinstance(writer, str) or writer not in PROVENANCE_VALUES:
        return None, REFUSAL_LINE_PROVENANCE_INVALID
    if writer != permitted:
        return None, REFUSAL_NOT_PERMITTED_FOR_NODE
    return writer, None


def _keyed_item_refusal(item: Any, child: ChildProjection, writer: str) -> str | None:
    if not isinstance(item, dict):
        return REFUSAL_ITEM_PROVENANCE_ABSENT
    provenance = item.get(ITEM_PROVENANCE)
    if provenance is None:
        return REFUSAL_ITEM_PROVENANCE_ABSENT
    if provenance != writer:
        return REFUSAL_LINE_PROVENANCE_MISMATCH
    line_id = item.get(child.identity or "")
    if line_id is None or (isinstance(line_id, str) and not line_id.strip()):
        return REFUSAL_LINE_ID_ABSENT
    return None


def _project_node_confidences(
    node: dict[str, Any],
    confidence_targets: frozenset[str],
    governed: frozenset[str],
    plan: RowExtensions | None,
) -> None:
    for name in sorted(confidence_targets):
        if node.get(name) is not None:
            node[confidence_companion(name)] = plan.row.declared_confidence.get(name) if plan else None
        elif name in node and name not in governed:
            # An explicit null clears an ungoverned value, and its confidence with it.
            node[confidence_companion(name)] = None


def _line_extension_maps(
    child: ChildProjection,
    item: dict[str, Any],
    source: dict[str, Any],
    found: MapExtensions | None,
    *,
    enriched: bool,
) -> dict[str, Any]:
    rel: dict[str, Any] = stored_extensions(found) if found else {}
    conf: dict[str, Any] = {}
    child_node: dict[str, Any] = {}
    for name in sorted(child.confidence_edge | child.confidence_node):
        # Judged on the projected item: a key filled from the parent row
        # (``fromrow``) is a sent value, and a fill carries no confidence.
        if item.get(name) is None and (name not in item or name in child.governed_edge or name in child.governed_node):
            # Omitted, or a governed null (which never clears): the confidence stays.
            continue
        value = found.declared_confidence.get(name) if (enriched and found and source.get(name) is not None) else None
        if name in child.confidence_node:
            child_node[confidence_companion(name)] = value
        elif name in child.governed_edge:
            conf[confidence_companion(name)] = value
        else:
            rel[confidence_companion(name)] = value
    return {"rel": rel, "conf": conf, "node": child_node}


# ── two-writer admission and ack (FROZEN two-writer contract v1, L5) ──────────

SYNC_ACK_SCHEMA = "l9.ceg.sync-ack/v1"
SYNC_ACK_MAX_ROWS = 100
SYNC_ACK_LINE_STATS = ("upserted", "removed_stale", "retained_foreign", "retained_legacy", "unkeyed_skipped")


@dataclass(frozen=True)
class WriterAdmission:
    """The batch the write receives, the rows refused whole, and whether the contract applies."""

    admitted: list[Any]
    refusals: list[WriterRefusal]
    applies: bool
    # The endpoint's contract when it applies (L10 reads the extension plans from it).
    contract: SyncRowContract | None = None


def writer_admission(domain_spec: DomainSpec, endpoint: SyncEndpointSpec, batch: list[Any]) -> WriterAdmission:
    """Apply the two-writer row admission; a refused row is dropped, the others proceed.

    The contract applies to a node sync endpoint whose target declares
    ``line_provenance`` while ``sync_writer_scoped_line_delete_enabled`` is on.
    Anything else (flag off, relationship endpoint, undeclared marker, an
    endpoint whose shape the spec does not declare, which ``_check_sync_rows``
    refuses) passes through unchanged.
    """
    from engine.config.settings import settings

    if not settings.sync_writer_scoped_line_delete_enabled or endpoint.targetedge:
        return WriterAdmission(batch, [], applies=False)
    try:
        contract = SyncRowContract.from_spec(domain_spec, endpoint)
    except ValueError:
        return WriterAdmission(batch, [], applies=False)
    if not contract.writer_scoped:
        return WriterAdmission(batch, [], applies=False)
    refusals = contract.writer_refusals(batch)
    refused = {refusal.index for refusal in refusals}
    admitted = [row for index, row in enumerate(batch) if index not in refused]
    return WriterAdmission(admitted, refusals, applies=True, contract=contract)


def _ack_version(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _ack_id(value: Any) -> str:
    return "" if value is None else str(value)


def sync_ack(refusals: list[WriterRefusal], write_rows: list[Any]) -> tuple[dict[str, Any], int]:
    """The ``l9.ceg.sync-ack/v1`` fields and the stale row count, from refusals and the write's result rows.

    ``write_rows`` are the writer-scoped statement's records (one per admitted
    row). ``rows`` lists refused rows (batch order) then stale rows, at most
    ``SYNC_ACK_MAX_ROWS``; ``lines`` sums the line counts of the rows written.
    """
    rows: list[dict[str, Any]] = [
        {
            "id": _ack_id(refusal.id),
            "outcome": "refused",
            "reason": refusal.reason,
            "stored_version": None,
            "incoming_version": _ack_version(refusal.incoming_version),
        }
        for refusal in sorted(refusals, key=lambda item: item.index)
    ]
    lines = dict.fromkeys(SYNC_ACK_LINE_STATS, 0)
    stale = 0
    # M2-L3 Half B: present only when the write returned the withdrawal columns (the flag on).
    withdrawals: dict[str, list[dict[str, str]]] | None = None
    for record in write_rows:
        if not isinstance(record, dict):
            continue
        if "withdrawn" in record and withdrawals is None:
            withdrawals = {"withdrawn": [], "not_applicable_observed": []}
        if record.get("stale_write"):
            stale += 1
            rows.append(
                {
                    "id": _ack_id(record.get("id")),
                    "outcome": "stale",
                    "reason": STALE_SYNC_VERSION,
                    "stored_version": _ack_version(record.get("stored_version")),
                    "incoming_version": _ack_version(record.get("incoming_version")),
                }
            )
            continue
        for stat in SYNC_ACK_LINE_STATS:
            lines[stat] += int(record.get(f"lines_{stat}") or 0)
        if withdrawals is not None:
            _ack_withdrawals(record, withdrawals, rows)
    ack: dict[str, Any] = {
        "ack_schema": SYNC_ACK_SCHEMA,
        "rows": rows[:SYNC_ACK_MAX_ROWS],
        "rows_truncated": len(rows) > SYNC_ACK_MAX_ROWS,
        "lines": lines,
    }
    if withdrawals is not None:
        ack["withdrawals"] = withdrawals
    return ack, stale


def _ack_withdrawals(record: dict[str, Any], withdrawals: dict[str, list[dict[str, str]]], rows: list[Any]) -> None:
    """M2-L3 Half B: each withdrawn field, and each one left untouched because its stored value is observed."""
    row_id = _ack_id(record.get("id"))
    for name in record.get("withdrawn") or []:
        withdrawals["withdrawn"].append({"id": row_id, "field": str(name)})
    for name in record.get("withdrawal_not_newer") or []:
        rows.append(
            {
                "id": row_id,
                "outcome": "no_op",
                "reason": WITHDRAWAL_NOT_NEWER,
                "field": str(name),
                "stored_version": _ack_version(record.get("stored_version")),
                "incoming_version": _ack_version(record.get("incoming_version")),
            }
        )
    for name in record.get("withdrawal_observed") or []:
        withdrawals["not_applicable_observed"].append({"id": row_id, "field": str(name)})
        rows.append(
            {
                "id": row_id,
                "outcome": "not_applicable",
                "reason": WITHDRAWAL_NOT_APPLICABLE_OBSERVED,
                "field": str(name),
                "stored_version": _ack_version(record.get("stored_version")),
                "incoming_version": _ack_version(record.get("incoming_version")),
            }
        )


def extensions_ack(
    admission: WriterAdmission, write_rows: list[Any], written: list[Any] | None = None
) -> dict[str, Any]:
    """A2 (c) additions to the ack, or ``{}`` when capture does not apply.

    ``extensions.captured`` counts each captured key (``<key>``, or
    ``<field>[].<key>`` on a line item) over the rows that reached the write
    (``written``, default the admitted rows) and were not stale; a returned
    ``row_index`` indexes ``written``. Rows causal edge validation removed
    before the write never reach it, so they capture nothing; they are the
    sync result's ``rejected_count``, not ``extensions.rejected_rows``, which
    counts only rows refused ``extension_property_rejected`` or
    ``confidence_invalid``. ``ack_schema`` stays ``l9.ceg.sync-ack/v1``.
    """
    contract = admission.contract
    if not admission.applies or contract is None or not contract.captures_extensions:
        return {}
    stale = {
        record.get("row_index")
        for record in write_rows
        if isinstance(record, dict) and record.get("stale_write") and record.get("row_index") is not None
    }
    captured: Counter[str] = Counter()
    for index, row in enumerate(admission.admitted if written is None else written):
        plan = contract.extension_plan(row)
        if plan is not None and index not in stale:
            captured.update(plan.captured_names())
    rejected = sum(1 for refusal in admission.refusals if refusal.reason in EXTENSION_REFUSALS)
    return {
        "ack_extensions": SYNC_ACK_EXTENSIONS_SCHEMA,
        "extensions": {"captured": dict(sorted(captured.items())), "rejected_rows": rejected},
    }
