"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [sync, cypher, merge]
owner: engine-team
status: active
--- /L9_META ---

Sync generator: Spec -> UNWIND MERGE/MATCH SET Cypher.
Generates batch sync queries from domain sync endpoint specs.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from engine.config.domain_settings import domain_setting
from engine.config.schema import (
    ChildSyncSpec,
    DomainSpec,
    EdgeDirection,
    ManagedByType,
    ObservedAssociationSourceSpec,
    SyncEndpointSpec,
    SyncStrategy,
)
from engine.config.tenant_mapping import declared_ref_namespace
from engine.sync.row_contract import (
    ITEM_EXTENSIONS,
    ITEM_PROVENANCE,
    LINE_PROVENANCE,
    PROVENANCE_ENRICHED,
    PROVENANCE_OBSERVED,
    SYNC_ACK_LINE_STATS,
    SYNC_VERSION,
    SYNC_VERSION_BY_WRITER,
    ChildProjection,
    SyncRowContract,
    conflict_marker_enabled,
    extension_promotion_enabled,
    withdrawal_enabled,
)
from engine.utils.security import sanitize_label

logger = logging.getLogger(__name__)

# Line counts a two-writer keyed line block returns (l9.ceg.sync-ack/v1 ``lines``).
_LINE_STATS = SYNC_ACK_LINE_STATS


# A derived key is a sanitized base name between fixed, identifier-safe
# affixes: the 64-character label bound applies to the base name only, so a
# companion of a maximum-length name (``xenr_<64>_confidence``) is still valid.
# The affixes equal EXTENSION_PREFIX, CONFIDENCE_SUFFIX and PROVENANCE_SUFFIX
# (tests/unit/test_extension_capture.py pins it).
_LABEL_MAX_LEN = 64  # sanitize_label's bound
_KEY_PREFIX = {"declared": "", "captured": "xenr_"}
_KEY_SUFFIX = {"value": "", "confidence": "_confidence", "provenance": "_provenance"}


def _key(name: str, *, store: str = "declared", part: str = "value") -> str:
    """The stored property key for ``name``: declared or captured (``xenr_``), value or companion."""
    return f"{_KEY_PREFIX[store]}{sanitize_label(name)}{_KEY_SUFFIX[part]}"


def _provenance_keep(incoming: str, stored: str, name: str, *, fill_null: bool = False) -> str:
    """Cypher predicate: the stored value of ``name`` stays.

    A null never clears; an enriched value (an absent companion counts as
    enriched) never overwrites a stored observed one. Everything else applies:
    observed over anything, enriched over enriched or unknown. With
    ``fill_null`` (two-writer contract, F-L5-1) an enriched value fills a null
    stored under an observed companion.
    """
    prop = sanitize_label(name)
    companion = _key(name, part="provenance")
    filled = f" AND {stored}.{prop} IS NOT NULL" if fill_null else ""
    return (
        f"({incoming}.{prop} IS NULL OR (coalesce({incoming}.{companion}, $provenance_enriched) = "
        f"$provenance_enriched AND {stored}.{companion} = $provenance_observed{filled}))"
    )


def _provenance_entries(
    incoming: str, stored: str, names: frozenset[str], *, fill_null: bool = False
) -> list[tuple[str, str]]:
    """``(property, expression)`` pairs: each governed value, then its provenance, resolved in Cypher."""
    entries: list[tuple[str, str]] = []
    for name in sorted(names):
        prop = sanitize_label(name)
        companion = _key(name, part="provenance")
        keep = _provenance_keep(incoming, stored, name, fill_null=fill_null)
        entries.append((prop, f"CASE WHEN {keep} THEN {stored}.{prop} ELSE {incoming}.{prop} END"))
        entries.append(
            (
                companion,
                (
                    f"CASE WHEN {keep} THEN {stored}.{companion} ELSE coalesce({incoming}.{companion}, "
                    "$provenance_enriched) END"
                ),
            )
        )
    return entries


def _item_provenance_entries(
    incoming: str, stored: str, names: frozenset[str], *, two_writer: bool = False
) -> list[tuple[str, str]]:
    """Pairs for an item governed by one item-level ``provenance``: each value, then the provenance.

    A value stays when it is null or when the item is enriched (or carries no
    provenance) over a stored observed item. The provenance moves only when the
    item writes at least one value.

    ``two_writer`` (FROZEN two-writer contract v1): an enriched item fills a
    value stored null on an observed item, which keeps its provenance
    (F-L5-1), and a stored item without provenance (legacy) counts as observed
    (D10). The keyed MERGE stamps a line it creates with the incoming
    provenance, so a new line is never mistaken for a legacy one.
    """
    if not names:
        return []
    marker = sanitize_label(ITEM_PROVENANCE)
    stored_marker = f"coalesce({stored}.{marker}, $provenance_observed)" if two_writer else f"{stored}.{marker}"
    demoted = (
        f"(coalesce({incoming}.{marker}, $provenance_enriched) = $provenance_enriched "
        f"AND {stored_marker} = $provenance_observed)"
    )
    entries: list[tuple[str, str]] = []
    for name in sorted(names):
        prop = sanitize_label(name)
        kept = f"({demoted} AND {stored}.{prop} IS NOT NULL)" if two_writer else demoted
        entries.append(
            (prop, f"CASE WHEN {incoming}.{prop} IS NULL OR {kept} THEN {stored}.{prop} ELSE {incoming}.{prop} END")
        )
    all_null = " AND ".join(f"{incoming}.{sanitize_label(name)} IS NULL" for name in sorted(names))
    entries.append(
        (
            marker,
            (
                f"CASE WHEN ({all_null}) OR {demoted} THEN {stored}.{marker} "
                f"ELSE coalesce({incoming}.{marker}, $provenance_enriched) END"
            ),
        )
    )
    return entries


def _line_owner_kept(incoming: str, stored: str) -> str:
    """A line's item provenance under the two-writer contract when it governs no value.

    Enriched (or unlabelled) over a stored observed or legacy line keeps the stored
    provenance; anything else takes the incoming one.
    """
    marker = sanitize_label(ITEM_PROVENANCE)
    return (
        f"CASE WHEN coalesce({incoming}.{marker}, $provenance_enriched) = $provenance_enriched "
        f"AND coalesce({stored}.{marker}, $provenance_observed) = $provenance_observed "
        f"THEN {stored}.{marker} ELSE coalesce({incoming}.{marker}, $provenance_enriched) END"
    )


def _versioned_write(head: list[str], body: list[str], tail: str) -> list[str]:
    """Wrap a row write in the stale-write guard: compare-and-set inside one statement.

    ``SET n._tenant`` takes the node's write lock before ``sync_version`` is
    read, so two concurrent writers cannot both pass the comparison. The
    comparison runs per row inside the ``CALL``, so a later row of the same batch
    reads what an earlier row wrote. A row whose ``sync_version`` is lower than
    the stored one skips the guarded unit subquery (node, taxonomy and childsync
    writes); an equal one replays idempotently; a row or node without a version
    is never stale.
    """
    version = sanitize_label(SYNC_VERSION)
    return [
        *head,
        "SET n._tenant = $tenant",
        _WITH_N_ROW,
        _CALL_BLOCK,
        _WITH_N_ROW_INDENTED,
        f"  WITH n, row, coalesce(row.node.{version} < n.{version}, false) AS stale_write",
        "  " + _CALL_BLOCK,
        "    WITH n, row, stale_write",
        "    WITH n, row, stale_write WHERE NOT stale_write",
        *(f"    {line}" for line in body),
        "  }",
        "  RETURN stale_write",
        "}",
        tail,
    ]


def _stale_guarded(spec: SyncEndpointSpec, domain_id: str) -> bool:
    """STALE-ROW-GUARD: the endpoint declares the stale-write comparison for itself and its flag is on for the domain."""
    return bool(spec.staleguard) and domain_setting("SYNC_STALE_ROW_GUARD_ENABLED", domain_id)


def _version_kept(incoming: str) -> tuple[str, str]:
    """``sync_version`` written from the row, never cleared by an absent or null one."""
    version = sanitize_label(SYNC_VERSION)
    return (version, f"coalesce({incoming}.{version}, n.{version})")


def _confidence_entries(incoming: str, stored: str, names: frozenset[str]) -> list[tuple[str, str]]:
    """L10 (A2 (b)): each governed value's ``X_confidence`` moves with it under the two-writer precedence.

    Kept when the value is kept (null, or enriched over a non-null observed);
    otherwise the incoming confidence, which is null for an observed row or an
    enriched one that sent none.
    """
    entries: list[tuple[str, str]] = []
    for name in sorted(names):
        companion = _key(name, part="confidence")
        keep = _provenance_keep(incoming, stored, name, fill_null=True)
        entries.append((companion, f"CASE WHEN {keep} THEN {stored}.{companion} ELSE {incoming}.{companion} END"))
    return entries


def _item_confidence_items(incoming: str, stored: str, names: frozenset[str]) -> list[str]:
    """L10: ``SET`` items for a governed line value's confidence, read before the values move.

    They precede the value items: a ``SET`` applies its items in order, so the
    kept test still sees the stored value and the stored item provenance.
    """
    marker = sanitize_label(ITEM_PROVENANCE)
    demoted = (
        f"(coalesce({incoming}.{marker}, $provenance_enriched) = $provenance_enriched "
        f"AND coalesce({stored}.{marker}, $provenance_observed) = $provenance_observed)"
    )
    items: list[str] = []
    for name in sorted(names):
        prop = sanitize_label(name)
        companion = _key(name, part="confidence")
        kept = f"{incoming}.{prop} IS NULL OR ({demoted} AND {stored}.{prop} IS NOT NULL)"
        items.append(
            f"{stored}.{companion} = CASE WHEN {kept} THEN {stored}.{companion} "
            f"ELSE {incoming}.{sanitize_label(ITEM_EXTENSIONS)}.conf.{companion} END"
        )
    return items


def _promotion_clauses(
    variable: str,
    names: frozenset[str],
    governed: frozenset[str],
    indent: str = "",
    declared: frozenset[str] = frozenset(),
) -> list[str]:
    """L10 D22: copy a captured ``xenr_<p>`` into the declared ``p`` where it is null, then drop the copy.

    The confidence and the ``enriched`` label move with a copied value (D22:
    captured values keep the enriched label): ``p_provenance`` is set to
    ``enriched`` where ``p`` was null. A non-null declared value is left as
    stored, with its label. When the pack declares its own ``p_provenance``
    for an ungoverned ``p`` (``declared``), that property keeps its value and
    the captured ``xenr_<p>_provenance`` is kept as the label instead; a
    declared ``p_confidence`` likewise keeps its value and the captured
    ``xenr_<p>_confidence`` stays.
    """
    clauses: list[str] = []
    for name in sorted(names):
        prop = sanitize_label(name)
        captured = _key(name, store="captured")
        captured_confidence = _key(name, store="captured", part="confidence")
        captured_provenance = _key(name, store="captured", part="provenance")
        confidence = _key(name, part="confidence")
        # A pack-declared X_confidence is the pack's own property: left as stored,
        # and the captured confidence stays as xenr_X_confidence.
        own_confidence = f"{name}{_KEY_SUFFIX['confidence']}" in declared
        items: list[str] = []
        if not own_confidence:
            items.append(
                f"{variable}.{confidence} = CASE WHEN {variable}.{prop} IS NULL "
                f"THEN {variable}.{captured_confidence} ELSE {variable}.{confidence} END"
            )
        provenance = _key(name, part="provenance")
        own_label = name not in governed and f"{name}{_KEY_SUFFIX['provenance']}" in declared
        if not own_label:
            items.append(
                f"{variable}.{provenance} = CASE WHEN {variable}.{prop} IS NULL "
                f"THEN $provenance_enriched ELSE {variable}.{provenance} END"
            )
        items.append(f"{variable}.{prop} = coalesce({variable}.{prop}, {variable}.{captured})")
        removed = [f"{variable}.{captured}"]
        if not own_label:
            removed.append(f"{variable}.{captured_provenance}")
        if not own_confidence:
            removed.append(f"{variable}.{captured_confidence}")
        clauses.extend(
            [
                f"{indent}FOREACH (promote IN CASE WHEN {variable}.{captured} IS NOT NULL THEN [1] ELSE [] END |",
                f"{indent}  SET {', '.join(items)}",
                f"{indent}  REMOVE {', '.join(removed)}",
                f"{indent})",
            ]
        )
    return clauses


def _entry_key(key: str) -> str:
    """A ``(key, expression)`` entry's key, revalidated.

    Entry keys come from ``sanitize_label`` or ``_key``. A key within the
    64-character label bound is re-labelled; a longer one must be a derived
    key of a valid base name (``xenr_<name>``, ``<name>_provenance``,
    ``<name>_confidence``), and is rebuilt from that base.
    """
    if len(key) <= _LABEL_MAX_LEN:
        return sanitize_label(key)
    for store, prefix in _KEY_PREFIX.items():
        for part, suffix in _KEY_SUFFIX.items():
            if key.startswith(prefix) and key.endswith(suffix):
                base = key[len(prefix) : len(key) - len(suffix)]
                try:
                    return _key(base, store=store, part=part)
                except ValueError:
                    continue
    msg = f"Invalid property key: {key!r}"
    raise ValueError(msg)


def _withdrawal_clauses(stale_line: str, governed: frozenset[str], *, capture: bool) -> tuple[str, list[str], str]:
    """M2-L3 (contract v1 Half B): the writer-scoped statement's withdrawal pieces.

    Returns the stale-guard line followed by the classification of ``row.withdrawn`` against what is
    stored (``withdrawn``: a non-null value whose companion is enriched; ``withdrawal_observed``: one
    whose companion is observed), the guarded unit's opening lines with the removal of each governed
    value the row withdraws (``row.withdraw.<name>``) while its stored companion is enriched and the row's
    version is above the enrichment writer's stored one (and its confidence under capture), for a row
    that is not stale, and the two columns the result rows add.
    The admission refused any listed name that is not governed, so each one is a declared property.
    """
    listed = "coalesce(row.withdrawn, [])"
    stored_companion = "n[f + '_provenance']"  # PROVENANCE_SUFFIX, read per listed name
    # Contract v1: only a row *above* the enrichment writer's stored version withdraws. The stale guard
    # refuses only a lower one, so an equal version (a replay, or another row at that version) removes nothing.
    above = f"(stored_version IS NULL OR row.node.{sanitize_label(SYNC_VERSION)} > stored_version)"
    classify = (
        "  WITH n, row, stored_version, stale_write, "
        f"[f IN {listed} WHERE {stored_companion} = $provenance_enriched AND n[f] IS NOT NULL AND {above}] "
        "AS withdrawn, "
        f"[f IN {listed} WHERE {stored_companion} = $provenance_observed] AS withdrawal_observed, "
        f"[f IN {listed} WHERE {stored_companion} = $provenance_enriched AND NOT {above}] AS withdrawal_not_newer"
    )
    removals: list[str] = []
    for name in sorted(governed):
        prop = sanitize_label(name)
        withdraws = (
            f"coalesce(row.withdraw.{prop}, false) AND n.{_key(name, part='provenance')} = $provenance_enriched "
            f"AND {above}"
        )
        removals.append(f"n.{prop} = CASE WHEN {withdraws} THEN null ELSE n.{prop} END")
        if capture:
            confidence = _key(name, part="confidence")
            removals.append(f"n.{confidence} = CASE WHEN {withdraws} THEN null ELSE n.{confidence} END")
    guarded = [
        "    WITH n, row, stale_write, stored_version",
        "    WITH n, row, stale_write, stored_version WHERE NOT stale_write",
    ]
    if removals:
        guarded.append(f"    SET {', '.join(removals)}")
    return f"{stale_line}\n{classify}", guarded, ", withdrawn, withdrawal_observed, withdrawal_not_newer"


def _marker_store_key(name: str, part: str) -> str:
    """M2-L5B: the stored ``<name>_state`` / ``<name>_conflict`` key (``row_contract.marker_keys``).

    The 64-character label bound applies to the base name (``sanitize_label``); the suffix is a fixed,
    identifier-safe literal, as for the other derived keys (``_key``).
    """
    base = sanitize_label(name)
    if part == "state":
        return f"{base}_state"
    return f"{base}_conflict"


def _marker_clause(marked: frozenset[str]) -> str:
    """M2-L5B (conflict carrier v1): the guarded write of each marked field's ``F_state`` / ``F_conflict``.

    Only an enriched row whose version is strictly above the enrichment writer's stored one writes
    them (``row.marker``, which names every marked field: a null is the reset to known). An equal
    version leaves them as stored, a lower one never reaches the guarded unit (stale), and an observed
    row never touches them, so an observed write never clears an enriched marker. The value and its
    provenance are written by the precedence entries as before; the marker never changes them.
    """
    writer = sanitize_label(LINE_PROVENANCE)
    version = sanitize_label(SYNC_VERSION)
    applies = f"row.{writer} = $provenance_enriched AND (stored_version IS NULL OR row.node.{version} > stored_version)"
    keys = [_marker_store_key(name, part) for name in sorted(marked) for part in ("state", "conflict")]
    return "    SET " + ", ".join(
        f"n.{key} = CASE WHEN {applies} THEN row.marker.{key} ELSE n.{key} END" for key in keys
    )


def _projection(variable: str, entries: list[tuple[str, str]]) -> str:
    """``variable`` as written, or its map projection with ``entries`` overriding keys.

    Each key is a property key its caller already validated (``sanitize_label``
    or ``_key``); a derived companion key may exceed the 64-character label
    bound, so it is checked against the identifier pattern here, not re-labelled.
    """
    if not entries:
        return variable
    return f"{variable}{{.*, {', '.join(f'{_entry_key(key)}: {value}' for key, value in entries)}}}"


# Shared Cypher fragments: every node sync statement reads the batch row by row,
# and the declared-projection rows carry their node properties under ``node``.
_UNWIND_BATCH = "UNWIND $batch AS row"
_ROW_NODE = "row.node"
_WITH_N_ROW = "WITH n, row"
_WITH_N_ROW_INDENTED = "  WITH n, row"
_CALL_BLOCK = "CALL {"
_WITH_NODE_ROW = "WITH n, row, row.node AS node_row"


class SyncGenerator:
    """Generates batch sync Cypher queries."""

    def __init__(self, domain_spec: DomainSpec) -> None:
        self.domain_spec = domain_spec

    def generate_sync_query(
        self,
        endpoint_spec: SyncEndpointSpec,
        batch_data: list[dict[str, Any]],
    ) -> str:
        """Generate batch sync Cypher query."""
        del batch_data  # compilation always binds $batch; callers still pass the rows
        if endpoint_spec.batchstrategy == SyncStrategy.UNWINDMERGE:
            return self._generate_unwind_merge(endpoint_spec)
        if endpoint_spec.batchstrategy == SyncStrategy.UNWINDMATCHSET:
            return self._generate_unwind_match_set(endpoint_spec)
        raise ValueError(f"Unknown sync strategy: {endpoint_spec.batchstrategy}")

    def taxonomy_target_probes(self, spec: SyncEndpointSpec) -> list[tuple[str, str]]:
        """One read-only ``(edge type, Cypher)`` per taxonomy edge, counting the targets the write will not find.

        Each statement reads the same ``$batch`` the sync writes and looks the
        target up exactly as the taxonomy clause does (same label, id property
        and field), returning ``missing``: the edges the write would not link
        because no target node exists. A row whose field is null or absent names
        no target and is not counted. The count is of what the row sends; a
        provenance-governed field that keeps its stored value, or a row refused
        as stale, may link differently.
        """
        from engine.config.settings import settings

        declared = settings.sync_declared_projection_enabled
        lists = self.row_contract(spec).taxonomy_lists if declared else frozenset()
        source = _ROW_NODE if declared else "row"
        probes: list[tuple[str, str]] = []
        for tax_edge in spec.taxonomyedges or []:
            edge_type = sanitize_label(tax_edge.edgetype)
            tax_label = sanitize_label(tax_edge.targetlabel)
            tax_id = sanitize_label(tax_edge.targetid)
            tax_field = sanitize_label(tax_edge.field)
            if tax_edge.field in lists:
                read = [f"UNWIND coalesce({source}.{tax_field}, []) AS target_id", "WITH target_id"]
            else:
                read = [f"WITH {source}.{tax_field} AS target_id"]
            cypher = [
                _UNWIND_BATCH,
                *read[:-1],
                f"{read[-1]} WHERE target_id IS NOT NULL",
                f"OPTIONAL MATCH (tax:{tax_label} {{{tax_id}: target_id}})",
                "WITH target_id, tax WHERE tax IS NULL",
                "RETURN count(target_id) AS missing",
            ]
            probes.append((edge_type, "\n".join(cypher)))
        return probes

    def absent_ids_query(self, spec: SyncEndpointSpec) -> str:
        """The ``$ids`` no node of the endpoint's target carries, as ``id`` rows.

        A ``MERGE`` rather than a ``MATCH``: over a unique id it waits for a
        creation another transaction has not committed yet, where a ``MATCH``
        would read that node as absent. What it creates itself (known by
        ``$probe``, a value no stored node has) is deleted in the same
        transaction, so nothing of it is ever committed. One transaction per id:
        the check never waits for one id while it holds another, so it cannot
        deadlock with a creation, whatever order that takes them in.
        """
        target = sanitize_label(spec.targetnode or "")
        id_property = sanitize_label(spec.idproperty or "")
        return "\n".join(
            [
                "UNWIND $ids AS id",
                _CALL_BLOCK,
                "  WITH id",
                f"  MERGE (n:{target} {{{id_property}: id}})",
                "  ON CREATE SET n._tenant = $probe",
                "  WITH n, id WHERE n._tenant = $probe",
                "  DELETE n",
                "  RETURN id AS absent",
                "} IN TRANSACTIONS OF 1 ROW",
                "RETURN absent AS id",
            ]
        )

    def query_parameters(self) -> dict[str, Any]:
        """Parameters the sync Cypher reads besides ``$batch`` and ``$tenant``."""
        from engine.config.settings import settings

        if not settings.sync_provenance_precedence_enabled:
            return {}
        return {"provenance_observed": PROVENANCE_OBSERVED, "provenance_enriched": PROVENANCE_ENRICHED}

    @staticmethod
    def _require_declared_projection_for_provenance() -> None:
        """Precedence is written over declared rows only; the legacy ``row{.*}`` paths refuse it."""
        from engine.config.settings import settings

        if settings.sync_provenance_precedence_enabled and not settings.sync_declared_projection_enabled:
            msg = "sync_provenance_precedence_enabled requires sync_declared_projection_enabled"
            raise ValueError(msg)

    def row_contract(self, endpoint_spec: SyncEndpointSpec) -> SyncRowContract:
        """The endpoint's typed row contract; ``ValueError`` names every undeclared shape."""
        return SyncRowContract.from_spec(self.domain_spec, endpoint_spec)

    def project_batch(
        self, endpoint_spec: SyncEndpointSpec, batch_data: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """The ``$batch`` the declared-projection Cypher reads, and the undeclared keys it dropped.

        Each row becomes ``{"node": {...}, "children": {<field>: [...]}}`` holding
        only properties the spec declares writable (``SyncRowContract.project``).
        Used with ``sync_declared_projection_enabled``.
        """
        return self.row_contract(endpoint_spec).project(batch_data)

    def _generate_declared_merge(self, spec: SyncEndpointSpec) -> str:
        """UNWINDMERGE over ``project_batch`` rows: every identifier and shape from the spec.

        The parent receives ``row.node`` (declared, storable, present keys), so
        a key the spec does not declare — or a wire-only ``list<map>`` — never
        reaches ``SET``. A ``list<scalar>`` taxonomy field links one taxonomy
        node per element; a scalar field one. Each childsync child receives only
        the properties its item map and its node both declare; a
        ``managedby: static`` child is written only when the MERGE creates it.
        """
        from engine.config.settings import settings

        contract = self.row_contract(spec)
        target = sanitize_label(contract.target_label)
        id_property = sanitize_label(contract.idproperty)
        precedence = settings.sync_provenance_precedence_enabled
        governed = contract.governed if precedence else frozenset()
        if contract.writer_scoped:
            return self._generate_writer_scoped_merge(spec, contract)
        if contract.versioned and (precedence or _stale_guarded(spec, self.domain_spec.domain.id)):
            entries = [*_provenance_entries("node_row", "n", governed), _version_kept("node_row")]
            body = [
                _WITH_NODE_ROW,
                f"SET n += {_projection('node_row', entries)}, n._tenant = $tenant",
            ]
            head = [_UNWIND_BATCH, f"MERGE (n:{target} {{{id_property}: row.node.{id_property}}})"]
            body.extend(self._declared_tail(spec, contract, governed))
            return "\n".join(
                _versioned_write(head, body, "RETURN count(CASE WHEN stale_write THEN 1 END) AS stale_count")
            )
        if governed:
            # A map projection needs a variable: name the declared node row.
            cypher_parts = [
                _UNWIND_BATCH,
                "WITH row, row.node AS node_row",
                f"MERGE (n:{target} {{{id_property}: node_row.{id_property}}})",
                f"SET n += {_projection('node_row', _provenance_entries('node_row', 'n', governed))}, n._tenant = $tenant",
            ]
        else:
            cypher_parts = [
                _UNWIND_BATCH,
                f"MERGE (n:{target} {{{id_property}: row.node.{id_property}}})",
                "SET n += row.node, n._tenant = $tenant",
            ]
        cypher_parts.extend(self._declared_tail(spec, contract, governed))
        return "\n".join(cypher_parts)

    def _declared_tail(self, spec: SyncEndpointSpec, contract: SyncRowContract, governed: frozenset[str]) -> list[str]:
        """Taxonomy links and childsync blocks after the node write."""
        cypher_parts = self._taxonomy_clauses(spec, contract, governed)
        for child, projection in zip(spec.childsync or [], contract.children, strict=True):
            cypher_parts.extend(self._declared_child_clauses(spec.path, child, projection))
        return cypher_parts

    def _taxonomy_clauses(
        self,
        spec: SyncEndpointSpec,
        contract: SyncRowContract,
        governed: frozenset[str],
        promoted: frozenset[str] = frozenset(),
    ) -> list[str]:
        """Taxonomy links after the node write.

        ``promoted`` (L10 D22, capture and promotion on) are fields promotion
        may have filled from a captured value: like a governed field, they link
        what ``n`` finally holds, not what the row sent.
        """
        cypher_parts: list[str] = []
        for tax_edge in spec.taxonomyedges or []:
            edge_type = sanitize_label(tax_edge.edgetype)
            tax_label = sanitize_label(tax_edge.targetlabel)
            tax_id = sanitize_label(tax_edge.targetid)
            tax_field = sanitize_label(tax_edge.field)
            # A governed field may have kept its stored value: link what was accepted.
            tax_source = "n" if tax_edge.field in governed or tax_edge.field in promoted else _ROW_NODE
            if tax_edge.field in contract.taxonomy_lists:
                # One edge per element; an element naming no taxonomy node links nothing.
                cypher_parts.extend(
                    [
                        _WITH_N_ROW,
                        f"OPTIONAL MATCH (tax:{tax_label}) WHERE tax.{tax_id} IN coalesce({tax_source}.{tax_field}, [])",
                        "WITH n, row, collect(tax) AS taxonomy_nodes",
                        f"FOREACH (tax IN taxonomy_nodes | MERGE (n)-[:{edge_type}]->(tax))",
                    ]
                )
            else:
                cypher_parts.extend(
                    [
                        _WITH_N_ROW,
                        f"OPTIONAL MATCH (tax:{tax_label} {{{tax_id}: {tax_source}.{tax_field}}})",
                        "FOREACH (_ IN CASE WHEN tax IS NOT NULL THEN [1] ELSE [] END |",
                        f"  MERGE (n)-[:{edge_type}]->(tax)",
                        ")",
                    ]
                )
        return cypher_parts

    def _declared_child_clauses(
        self, endpoint_path: str, child: ChildSyncSpec, projection: ChildProjection
    ) -> list[str]:
        """One childsync block. A declared line identity MERGEs the relationship by that key."""
        from engine.config.settings import settings

        child_label = sanitize_label(child.targetnode)
        child_edge = sanitize_label(child.edgetype)
        child_field = sanitize_label(projection.field)
        child_id = sanitize_label(projection.targetid)
        plain, keyed_open, keyed_close = _declared_child_patterns(endpoint_path, child, child_edge)
        identity = child.edgeidentity
        use_lines = settings.buyer_line_identity_enabled and identity is not None and bool(projection.edge_keys)
        write = "ON CREATE SET" if projection.static else "SET"
        node_governed, edge_governed = _declared_child_governed(child, projection, use_lines=use_lines)
        node_entries = _item_provenance_entries("child_row", "c", node_governed)
        merge_node = f"  MERGE (c:{child_label} {{{child_id}: child_row.{child_id}}})"
        header = [
            _WITH_N_ROW,
            f"FOREACH (child_row IN coalesce(row.children.{child_field}, []) |",
            merge_node,
        ]
        if not use_lines or identity is None:
            return [
                *header,
                f"  {write} c += {_projection('child_row', node_entries)}, c._tenant = $tenant",
                f"  MERGE {plain}",
                ")",
            ]
        return _declared_keyed_child_clauses(
            child,
            projection,
            child_edge=child_edge,
            child_field=child_field,
            child_id=child_id,
            identity=identity,
            write=write,
            node_entries=node_entries,
            edge_governed=edge_governed,
            merge_node=merge_node,
            plain=plain,
            keyed_open=keyed_open,
            keyed_close=keyed_close,
        )

    # ── two writers (FROZEN two-writer contract v1, L5) ────────────────────────

    def _generate_writer_scoped_merge(self, spec: SyncEndpointSpec, contract: SyncRowContract) -> str:
        """UNWINDMERGE for a target declaring ``line_provenance``: one result row per batch row.

        Each row names its writer (``row.line_provenance``). The stale-write
        guard compares ``sync_version`` with that writer's own stored version
        (``sync_version_observed`` / ``sync_version_enriched``), so neither writer's
        sequence refuses the other's rows (F-L5-2); the shared ``sync_version``
        is left as stored. An absent observed version is seeded from the legacy
        shared one on the first write under the flag (the previous single writer
        was the system of record); the enriched version starts absent. A keyed line block deletes only absent lines of the
        row's own provenance (legacy unlabelled lines count as observed) and
        counts what it upserted, removed and retained. Each result row carries
        the row id, both versions, whether it was stale and its line counts.
        """
        from engine.config.settings import settings, writer_scoped_line_delete_missing

        missing = writer_scoped_line_delete_missing(settings)
        if missing:
            msg = f"sync_writer_scoped_line_delete_enabled requires {', '.join(missing)}"
            raise ValueError(msg)
        target = sanitize_label(contract.target_label)
        id_property = sanitize_label(contract.idproperty)
        version = sanitize_label(SYNC_VERSION)
        writer = sanitize_label(LINE_PROVENANCE)
        observed_version = sanitize_label(SYNC_VERSION_BY_WRITER[PROVENANCE_OBSERVED])
        enriched_version = sanitize_label(SYNC_VERSION_BY_WRITER[PROVENANCE_ENRICHED])
        governed = contract.governed
        # Activation: the previous single writer was the system of record, so an
        # absent observed version is seeded from the legacy shared one; the
        # enriched version starts absent (never stale).
        observed_watermark = f"coalesce(n.{observed_version}, n.{version})"
        capture = contract.captures_extensions
        body = self._writer_scoped_merge_body(
            spec,
            contract,
            version=version,
            writer=writer,
            observed_version=observed_version,
            enriched_version=enriched_version,
            observed_watermark=observed_watermark,
            capture=capture,
        )
        stats = ", ".join(f"lines_{stat}" for stat in _LINE_STATS)
        stored_version = (
            f"CASE row.{writer} WHEN $provenance_observed THEN {observed_watermark} ELSE n.{enriched_version} END"
        )
        stale_line, guarded, withdrawal_columns = _writer_scoped_guard(contract, governed, version, capture=capture)
        # Rows apply in batch position: two rows for one node id resolve as two
        # sequential writes, the later one judged against what the earlier stored.
        return "\n".join(
            [
                "UNWIND range(0, size($batch) - 1) AS row_index",
                "WITH row_index, $batch[row_index] AS row",
                "ORDER BY row_index",
                f"MERGE (n:{target} {{{id_property}: row.node.{id_property}}})",
                "SET n._tenant = $tenant",
                # Ordered again directly before the per-row CALL: an ORDER BY binds
                # only the clause that follows it.
                "WITH n, row, row_index",
                "ORDER BY row_index",
                _CALL_BLOCK,
                _WITH_N_ROW_INDENTED,
                f"  WITH n, row, {stored_version} AS stored_version",
                stale_line,
                "  " + _CALL_BLOCK,
                *guarded,
                *(f"    {line}" for line in body),
                "  }",
                f"  RETURN stale_write, stored_version, {stats}{withdrawal_columns}",
                "}",
                (
                    f"RETURN {'row_index, ' if capture else ''}row.node.{id_property} AS id, "
                    f"row.node.{version} AS incoming_version, stale_write, stored_version, {stats}{withdrawal_columns}"
                ),
            ]
        )

    def _writer_scoped_merge_body(
        self,
        spec: SyncEndpointSpec,
        contract: SyncRowContract,
        *,
        version: str,
        writer: str,
        observed_version: str,
        enriched_version: str,
        observed_watermark: str,
        capture: bool,
    ) -> list[str]:
        """Node write, taxonomy, childsync and line-count RETURN for a two-writer MERGE."""
        governed = contract.governed
        version = sanitize_label(version)
        writer = sanitize_label(writer)
        observed_version = sanitize_label(observed_version)
        enriched_version = sanitize_label(enriched_version)
        # The shared version stays as stored: each writer's sequence lives in its own property.
        entries = [*_provenance_entries("node_row", "n", governed, fill_null=True), (version, f"n.{version}")]
        if capture:
            entries.extend(_confidence_entries("node_row", "n", governed & contract.confidence_targets))
        body = [
            _WITH_NODE_ROW,
            f"SET n += {_projection('node_row', entries)}, n._tenant = $tenant,",
            (
                f"  n.{observed_version} = CASE WHEN row.{writer} = $provenance_observed "
                f"THEN coalesce(node_row.{version}, {observed_watermark}) ELSE {observed_watermark} END,"
            ),
            (
                f"  n.{enriched_version} = CASE WHEN row.{writer} = $provenance_enriched "
                f"THEN coalesce(node_row.{version}, n.{enriched_version}) ELSE n.{enriched_version} END"
            ),
        ]
        if capture:
            # A2 (a): an enriched row's captured keys (an observed row's map is empty).
            body.append("SET n += row.ext")
        promoted = contract.promotion_targets if capture and extension_promotion_enabled() else frozenset()
        if promoted:
            body.extend(_promotion_clauses("n", promoted, governed, declared=frozenset(contract.properties)))
        body.extend(self._taxonomy_clauses(spec, contract, governed, promoted))
        body.extend(self._writer_scoped_child_clauses(spec, contract, capture=capture))
        return body

    def _writer_scoped_child_clauses(
        self, spec: SyncEndpointSpec, contract: SyncRowContract, *, capture: bool
    ) -> list[str]:
        """Unkeyed childsync blocks, keyed line blocks, and the line-count RETURN."""
        body: list[str] = []
        keyed: list[tuple[ChildSyncSpec, ChildProjection]] = []
        for child, projection in zip(spec.childsync or [], contract.children, strict=True):
            if projection.keyed:
                keyed.append((child, projection))
            else:
                body.extend(self._declared_child_clauses(spec.path, child, projection))
        carried: list[str] = []
        for index, (child, projection) in enumerate(keyed):
            body.extend(self._writer_scoped_line_clauses(spec.path, child, projection, index, carried, capture=capture))
            carried.extend(f"l{index}_{stat}" for stat in _LINE_STATS)
        totals = ", ".join(
            f"{' + '.join(f'sum(l{index}_{stat})' for index in range(len(keyed))) or 'sum(0)'} AS lines_{stat}"
            for stat in _LINE_STATS
        )
        body.append(f"RETURN {totals}")
        return body

    def _writer_scoped_line_clauses(
        self,
        endpoint_path: str,
        child: ChildSyncSpec,
        projection: ChildProjection,
        index: int,
        carried: list[str],
        *,
        capture: bool = False,
    ) -> list[str]:
        """One keyed line block under the two-writer contract, returning its line counts as ``l<index>_*``."""
        child_label = sanitize_label(child.targetnode)
        child_edge = sanitize_label(child.edgetype)
        child_field = sanitize_label(projection.field)
        child_id = sanitize_label(projection.targetid)
        identity = sanitize_label(projection.identity or "")
        marker = sanitize_label(ITEM_PROVENANCE)
        writer = sanitize_label(LINE_PROVENANCE)
        plain, keyed, stale_match, unkeyed_match = _writer_line_patterns(
            endpoint_path, child, child_edge, child_label, identity
        )
        write = "ON CREATE SET" if projection.static else "SET"
        names = [sanitize_label(name) for name in (child.edgeproperties or []) if name in projection.edge_keys]
        node_names = [name for name in names if name != child_id]
        extensions = sanitize_label(ITEM_EXTENSIONS)
        # L10: the item's extension submap is read by the Cypher, never stored on the child node.
        overrides = ", ".join(
            [*(f"{name}: null" for name in node_names), *([f"{extensions}: null"] if capture else [])]
        )
        rel_set = _writer_line_rel_set(names, projection, marker, capture=capture)
        line_extensions, child_extensions = _writer_line_extension_clauses(projection, extensions, capture=capture)
        lines_expr = f"coalesce(row.children.{child_field}, [])"
        keyed_lines = f"[line IN {lines_expr} WHERE line.{identity} IS NOT NULL AND line.{identity} <> '']"
        absent_line = f"child_row.{identity} IS NULL OR child_row.{identity} = ''"
        supplied = f"row.children.{child_field} IS NOT NULL"
        prior = "".join(f", {name}" for name in carried)
        stored_writer = f"coalesce(e.{marker}, $provenance_observed)"
        stats = ", ".join(f"{stat} AS l{index}_{stat}" for stat in _LINE_STATS)
        return [
            f"WITH n, row{prior}",
            _CALL_BLOCK,
            _WITH_N_ROW_INDENTED,
            f"  WITH n, row, {keyed_lines} AS keyed_lines",
            f"  OPTIONAL MATCH {stale_match}",
            f"  WHERE {supplied}",
            f"    AND stale.{identity} IS NOT NULL",
            (
                f"    AND NOT any(line IN keyed_lines WHERE line.{identity} = stale.{identity} "
                f"AND stale_target.{child_id} = line.{child_id})"
            ),
            "  WITH n, row, keyed_lines, collect(stale) AS absent",
            "  WITH n, row, keyed_lines,",
            f"    [e IN absent WHERE {stored_writer} = row.{writer}] AS removable,",
            f"    size([e IN absent WHERE e.{marker} IS NOT NULL AND e.{marker} <> row.{writer}]) AS retained_foreign,",
            f"    size([e IN absent WHERE e.{marker} IS NULL AND row.{writer} <> $provenance_observed]) AS retained_legacy",
            "  WITH n, row, keyed_lines, removable, size(removable) AS removed_stale, retained_foreign, retained_legacy",
            "  FOREACH (e IN removable | DELETE e)",
            "  WITH n, row, keyed_lines, removed_stale, retained_foreign, retained_legacy",
            f"  OPTIONAL MATCH {unkeyed_match}",
            f"  WHERE {supplied} AND unkeyed.{identity} IS NULL",
            (
                "  WITH n, row, keyed_lines, removed_stale, retained_foreign, retained_legacy, "
                "count(unkeyed) AS unkeyed_skipped"
            ),
            f"  FOREACH (child_row IN {lines_expr} |",
            f"    MERGE (c:{child_label} {{{child_id}: child_row.{child_id}}})",
            f"    {write} c += child_row{{.*, {overrides}}}, c._tenant = $tenant"
            if overrides
            else f"    {write} c += child_row, c._tenant = $tenant",
            *child_extensions,
            f"    FOREACH (missing IN CASE WHEN {absent_line} THEN [1] ELSE [] END |",
            f"      MERGE {plain}",
            "    )",
            f"    FOREACH (present IN CASE WHEN {absent_line} THEN [] ELSE [1] END |",
            f"      MERGE {keyed}",
            f"      ON CREATE SET rel.{marker} = child_row.{marker}",
            f"      SET {rel_set}, rel._tenant = $tenant",
            *line_extensions,
            "    )",
            "  )",
            "  WITH n, row, keyed_lines, removed_stale, retained_foreign, retained_legacy, unkeyed_skipped,",
            "    size(keyed_lines) AS upserted",
            f"  RETURN {stats}",
            "}",
        ]

    def _generate_unwind_merge(self, spec: SyncEndpointSpec) -> str:
        if not spec.targetnode:
            raise ValueError(f"Endpoint '{spec.path}': targetnode required for MERGE")
        if not spec.idproperty:
            raise ValueError(f"Endpoint '{spec.path}': idproperty required for MERGE")

        from engine.config.settings import settings

        self._require_declared_projection_for_provenance()
        if settings.sync_declared_projection_enabled:
            return self._generate_declared_merge(spec)

        sanitized_target = sanitize_label(spec.targetnode)
        sanitized_id = sanitize_label(spec.idproperty)
        cypher_parts = [
            _UNWIND_BATCH,
            f"MERGE (n:{sanitized_target} {{{sanitized_id}: row.{sanitized_id}}})",
            _legacy_merge_set_clause(spec),
        ]
        cypher_parts.extend(_legacy_taxonomy_clauses(spec))
        cypher_parts.extend(_legacy_childsync_clauses(spec))
        return "\n".join(cypher_parts)

    def _generate_unwind_match_set(self, spec: SyncEndpointSpec) -> str:
        if not spec.targetnode:
            raise ValueError(f"Endpoint '{spec.path}': targetnode required")
        if not spec.idproperty:
            raise ValueError(f"Endpoint '{spec.path}': idproperty required")

        from engine.config.settings import settings

        self._require_declared_projection_for_provenance()
        row_source, governed, versioned = self._match_set_projection(spec)
        cypher_parts = [
            _UNWIND_BATCH,
            f"MATCH (n:{sanitize_label(spec.targetnode)} {{{sanitize_label(spec.idproperty)}: {row_source}.{sanitize_label(spec.idproperty)}}})",
        ]
        cypher_parts.extend(_match_set_write_clauses(spec, row_source, governed, versioned))

        if versioned:
            head, body = cypher_parts[:2], cypher_parts[2:]
            tail = (
                "RETURN count(CASE WHEN NOT stale_write THEN 1 END) AS synced_count, "
                "count(CASE WHEN stale_write THEN 1 END) AS stale_count"
            )
            return "\n".join(_versioned_write(head, body, tail))

        # RU-060 / CEG-COR-169: MATCH drops rows with no existing node; report how
        # many rows actually matched (and were updated) so the handler need not
        # assume the whole batch landed.
        if settings.sync_count_from_write_result:
            cypher_parts.append("RETURN count(n) AS synced_count")

        return "\n".join(cypher_parts)

    def _match_set_projection(self, spec: SyncEndpointSpec) -> tuple[str, frozenset[str], bool]:
        """Row source and provenance flags for UNWINDMATCHSET."""
        from engine.config.settings import settings

        # Declared projection: rows are `project_batch` rows; read `row.node`.
        row_source = "row"
        governed: frozenset[str] = frozenset()
        versioned = False
        if settings.sync_declared_projection_enabled:
            contract = self.row_contract(spec)  # refuses an endpoint whose fields are not declared
            row_source = _ROW_NODE
            if settings.sync_provenance_precedence_enabled:
                governed = contract.governed
                versioned = contract.versioned
            elif _stale_guarded(spec, self.domain_spec.domain.id):
                versioned = contract.versioned
        return row_source, governed, versioned


def _childsync_direction_error(endpoint_path: str, child: ChildSyncSpec) -> ValueError:
    msg = (
        f"Endpoint '{endpoint_path}': childsync '{child.field}' edgedirection must be "
        f"'parenttochild' or 'childtoparent', got {child.edgedirection!r}"
    )
    return ValueError(msg)


def _declared_child_patterns(endpoint_path: str, child: ChildSyncSpec, child_edge: str) -> tuple[str, str, str]:
    child_edge = sanitize_label(child_edge)
    if child.edgedirection == "parenttochild":
        return f"(n)-[:{child_edge}]->(c)", f"(n)-[rel:{child_edge} {{", "}]->(c)"
    if child.edgedirection == "childtoparent":
        return f"(n)<-[:{child_edge}]-(c)", f"(n)<-[rel:{child_edge} {{", "}]-(c)"
    raise _childsync_direction_error(endpoint_path, child)


def _declared_child_governed(
    child: ChildSyncSpec, projection: ChildProjection, *, use_lines: bool
) -> tuple[frozenset[str], frozenset[str]]:
    from engine.config.settings import settings

    precedence = settings.sync_provenance_precedence_enabled
    edge_routed = frozenset(child.edgeproperties or []) & projection.edge_keys if use_lines else frozenset()
    node_governed: frozenset[str] = frozenset()
    if precedence and ITEM_PROVENANCE not in edge_routed:
        node_governed = projection.governed_node - edge_routed
    edge_governed = projection.governed_edge if precedence and use_lines else frozenset()
    return node_governed, edge_governed


def _declared_keyed_child_clauses(
    child: ChildSyncSpec,
    projection: ChildProjection,
    *,
    child_edge: str,
    child_field: str,
    child_id: str,
    identity: str,
    write: str,
    node_entries: list[tuple[str, str]],
    edge_governed: frozenset[str],
    merge_node: str,
    plain: str,
    keyed_open: str,
    keyed_close: str,
) -> list[str]:
    names = [sanitize_label(name) for name in (child.edgeproperties or []) if name in projection.edge_keys]
    identity_name = sanitize_label(identity)
    child_edge = sanitize_label(child_edge)
    child_field = sanitize_label(child_field)
    child_id = sanitize_label(child_id)
    # The child node's own id is not an edge override. Nulling it deletes the
    # identity the MERGE just bound and the next sync creates a second node.
    node_names = [name for name in names if name != sanitize_label(projection.targetid)]
    overrides = ", ".join(
        [f"{name}: null" for name in node_names] + [f"{_entry_key(key)}: {value}" for key, value in node_entries]
    )
    # Governed line properties and the item provenance are written by the
    # precedence expressions (values first: their test reads the stored
    # provenance, which the last assignment then replaces).
    edge_entries = _item_provenance_entries("child_row", "rel", edge_governed)
    governed_edge_keys = {_entry_key(key) for key, _ in edge_entries}
    rel_items = [f"rel.{name} = child_row.{name}" for name in names if name not in governed_edge_keys]
    rel_items.extend(f"rel.{_entry_key(key)} = {value}" for key, value in edge_entries)
    rel_set = ", ".join(rel_items)
    keyed = f"{keyed_open}{identity_name}: child_row.{identity_name}{keyed_close}"
    absent = f"child_row.{identity_name} IS NULL OR child_row.{identity_name} = ''"
    lines_expr = f"coalesce(row.children.{child_field}, [])"
    keyed_lines = f"[line IN {lines_expr} WHERE line.{identity_name} IS NOT NULL AND line.{identity_name} <> '']"
    if child.edgedirection == "parenttochild":
        stale_match = f"(n)-[stale:{child_edge}]->(stale_target)"
    else:
        stale_match = f"(n)<-[stale:{child_edge}]-(stale_target)"
    supplied = f"row.children.{child_field} IS NOT NULL"
    return [
        _WITH_N_ROW,
        f"WITH n, row, {keyed_lines} AS keyed_lines",
        f"OPTIONAL MATCH {stale_match}",
        f"WHERE {supplied}",
        f"  AND stale.{identity_name} IS NOT NULL",
        (
            f"  AND NOT any(line IN keyed_lines WHERE line.{identity_name} = stale.{identity_name} "
            f"AND stale_target.{child_id} = line.{child_id})"
        ),
        "DELETE stale",
        "WITH DISTINCT n, row",
        f"FOREACH (child_row IN {lines_expr} |",
        merge_node,
        f"  {write} c += child_row{{.*, {overrides}}}, c._tenant = $tenant",
        f"  FOREACH (missing IN CASE WHEN {absent} THEN [1] ELSE [] END |",
        f"    MERGE {plain}",
        "  )",
        f"  FOREACH (present IN CASE WHEN {absent} THEN [] ELSE [1] END |",
        f"    MERGE {keyed}",
        f"    SET {rel_set}, rel._tenant = $tenant",
        "  )",
        ")",
    ]


def _writer_scoped_guard(
    contract: SyncRowContract, governed: frozenset[str], version: str, *, capture: bool
) -> tuple[str, list[str], str]:
    version = sanitize_label(version)
    stale_line = f"  WITH n, row, stored_version, coalesce(row.node.{version} < stored_version, false) AS stale_write"
    guarded = ["    WITH n, row, stale_write", "    WITH n, row, stale_write WHERE NOT stale_write"]
    withdrawal_columns = ""
    if withdrawal_enabled():
        # M2-L3 (contract v1 Half B): classify each listed field before anything is written, then
        # remove only a stored enriched value; a stored observed one is reported, never removed.
        stale_line, guarded, withdrawal_columns = _withdrawal_clauses(stale_line, governed, capture=capture)
    marked = contract.marked if conflict_marker_enabled() else frozenset()
    if marked:
        # M2-L5B: the marker is judged against the stored enriched version, so the guarded unit carries it.
        if not withdrawal_enabled():
            guarded = [
                "    WITH n, row, stale_write, stored_version",
                "    WITH n, row, stale_write, stored_version WHERE NOT stale_write",
            ]
        guarded = [*guarded, _marker_clause(marked)]
    return stale_line, guarded, withdrawal_columns


def _writer_line_patterns(
    endpoint_path: str, child: ChildSyncSpec, child_edge: str, child_label: str, identity: str
) -> tuple[str, str, str, str]:
    child_edge = sanitize_label(child_edge)
    child_label = sanitize_label(child_label)
    identity = sanitize_label(identity)
    if child.edgedirection == "parenttochild":
        return (
            f"(n)-[:{child_edge}]->(c)",
            f"(n)-[rel:{child_edge} {{{identity}: child_row.{identity}}}]->(c)",
            f"(n)-[stale:{child_edge}]->(stale_target:{child_label})",
            f"(n)-[unkeyed:{child_edge}]->(:{child_label})",
        )
    if child.edgedirection == "childtoparent":
        return (
            f"(n)<-[:{child_edge}]-(c)",
            f"(n)<-[rel:{child_edge} {{{identity}: child_row.{identity}}}]-(c)",
            f"(n)<-[stale:{child_edge}]-(stale_target:{child_label})",
            f"(n)<-[unkeyed:{child_edge}]-(:{child_label})",
        )
    raise _childsync_direction_error(endpoint_path, child)


def _writer_line_rel_set(names: list[str], projection: ChildProjection, marker: str, *, capture: bool) -> str:
    edge_entries = _item_provenance_entries("child_row", "rel", projection.governed_edge, two_writer=True)
    if not edge_entries:
        # No governed line value: the provenance still never moves from observed
        # (or legacy) to enriched, so the other writer's delete cannot claim the line.
        edge_entries = [(marker, _line_owner_kept("child_row", "rel"))]
    governed_edge_keys = {_entry_key(key) for key, _ in edge_entries}
    rel_items = [f"rel.{name} = child_row.{name}" for name in names if name not in governed_edge_keys]
    if capture:
        rel_items.extend(
            _item_confidence_items("child_row", "rel", projection.governed_edge & projection.confidence_edge)
        )
    rel_items.extend(f"rel.{_entry_key(key)} = {value}" for key, value in edge_entries)
    return ", ".join(rel_items)


def _writer_line_extension_clauses(
    projection: ChildProjection, extensions: str, *, capture: bool
) -> tuple[list[str], list[str]]:
    line_extensions: list[str] = []
    child_extensions: list[str] = []
    if not capture:
        return line_extensions, child_extensions
    extensions = sanitize_label(extensions)
    # A2: captured item keys and ungoverned edge confidences on the line edge.
    line_extensions.append(f"      SET rel += child_row.{extensions}.rel")
    if extension_promotion_enabled():
        line_extensions.extend(
            _promotion_clauses(
                "rel",
                projection.promotion_edge,
                frozenset(),
                indent="      ",
                declared=frozenset(projection.edge_keys),
            )
        )
    if not projection.static:
        child_extensions.append(f"    SET c += child_row.{extensions}.node")
    return line_extensions, child_extensions


def _legacy_merge_set_clause(spec: SyncEndpointSpec) -> str:
    from engine.config.settings import settings

    # Stage 2 (CEG Stage 4 proof, P3): a childsync row carries its children
    # as a list of maps under `field`. `SET n += row` copied that list onto
    # the parent and Neo4j rejected the whole statement ("Property values
    # can only be of primitive types or arrays thereof"), so childsync could
    # never execute. Null-override the child fields in a map projection so
    # the parent receives only its own properties.
    child_fields = [sanitize_label(child.field) for child in spec.childsync or []]
    if child_fields and settings.childsync_foreach_projection:
        null_overrides = ", ".join(f"{field}: null" for field in child_fields)
        return f"SET n += row{{.*, {null_overrides}}}, n._tenant = $tenant"
    return "SET n += row, n._tenant = $tenant"


def _legacy_taxonomy_clauses(spec: SyncEndpointSpec) -> list[str]:
    cypher_parts: list[str] = []
    for tax_edge in spec.taxonomyedges or []:
        sanitized_edge_type = sanitize_label(tax_edge.edgetype)
        cypher_parts.extend(
            [
                _WITH_N_ROW,
                f"OPTIONAL MATCH (tax:{sanitize_label(tax_edge.targetlabel)} {{{sanitize_label(tax_edge.targetid)}: row.{sanitize_label(tax_edge.field)}}})",
                "FOREACH (_ IN CASE WHEN tax IS NOT NULL THEN [1] ELSE [] END |",
                f"  MERGE (n)-[:{sanitized_edge_type}]->(tax)",
                ")",
            ]
        )
    return cypher_parts


def _legacy_childsync_clauses(spec: SyncEndpointSpec) -> list[str]:
    from engine.config.settings import settings

    cypher_parts: list[str] = []
    for child in spec.childsync or []:
        sanitized_child_node = sanitize_label(child.targetnode)
        sanitized_child_edge = sanitize_label(child.edgetype)
        sanitized_child_field = sanitize_label(child.field)
        sanitized_child_target_id = sanitize_label(child.targetid)
        if not settings.childsync_foreach_projection:
            # Legacy path (C-21 rollback). Not executable on Neo4j 5:
            # the parent SET above still carries the child collection.
            direction = "->" if child.edgedirection == "parenttochild" else "<-"
            cypher_parts.extend(
                [
                    _WITH_N_ROW,
                    f"UNWIND coalesce(row.{sanitized_child_field}, []) AS child_row",
                    f"MERGE (c:{sanitized_child_node} {{{sanitized_child_target_id}: child_row.{sanitized_child_target_id}}})",
                    "SET c += child_row, c._tenant = $tenant",
                    f"MERGE (n)-[:{sanitized_child_edge}]{direction}(c)",
                ]
            )
            continue
        # Stage 2 (P3): `(n)-[:T]<-(c)` is not Cypher; the reverse edge
        # is `(n)<-[:T]-(c)`. An undeclared direction is refused rather
        # than silently picking one.
        if child.edgedirection == "parenttochild":
            edge_pattern = f"(n)-[:{sanitized_child_edge}]->(c)"
        elif child.edgedirection == "childtoparent":
            edge_pattern = f"(n)<-[:{sanitized_child_edge}]-(c)"
        else:
            raise _childsync_direction_error(spec.path, child)
        # FOREACH keeps one output row per parent, so a parent with no
        # children (or several childsync blocks) never truncates the
        # statement the way UNWIND over an empty list does.
        cypher_parts.extend(
            [
                _WITH_N_ROW,
                f"FOREACH (child_row IN coalesce(row.{sanitized_child_field}, []) |",
                f"  MERGE (c:{sanitized_child_node} {{{sanitized_child_target_id}: child_row.{sanitized_child_target_id}}})",
                "  SET c += child_row, c._tenant = $tenant",
                f"  MERGE {edge_pattern}",
                ")",
            ]
        )
    return cypher_parts


def _match_set_field_set_clauses(
    spec: SyncEndpointSpec, row_source: str, governed: frozenset[str], versioned: bool
) -> list[str]:
    resolved = frozenset(field for field in spec.fieldsupdated or [] if field in governed)
    # A governed companion moves only with its value: never assigned on its own.
    written = {sanitize_label(name) for name in resolved} | {_key(name, part="provenance") for name in governed}
    if versioned:
        written.add(sanitize_label(SYNC_VERSION))  # kept below, never nulled
    set_clauses = [
        f"n.{sanitize_label(field)} = {row_source}.{sanitize_label(field)}"
        for field in spec.fieldsupdated or []
        if sanitize_label(field) not in written
    ]
    set_clauses.extend(
        f"n.{_entry_key(key)} = {value}" for key, value in _provenance_entries(row_source, "n", resolved)
    )
    if versioned:
        key, value = _version_kept(row_source)
        set_clauses.append(f"n.{_entry_key(key)} = {value}")
    set_clauses.append("n._tenant = $tenant")
    set_clauses.append("n.updated_at = datetime()")
    return ["SET " + ",\n    ".join(set_clauses)]


def _match_set_write_clauses(
    spec: SyncEndpointSpec, row_source: str, governed: frozenset[str], versioned: bool
) -> list[str]:
    if spec.fieldsupdated:
        return _match_set_field_set_clauses(spec, row_source, governed, versioned)
    if governed or versioned:
        entries = _provenance_entries("node_row", "n", governed)
        if versioned:
            entries.append(_version_kept("node_row"))
        return [
            _WITH_NODE_ROW,
            f"SET n += {_projection('node_row', entries)}, n._tenant = $tenant",
        ]
    return [f"SET n += {row_source}, n._tenant = $tenant"]


# ── Relationship evidence sync (QM.POC0.CEG.GRAPH_EVIDENCE.002A) ──────────────
#
# A sync endpoint that declares `targetedge` + `fromnode` + `tonode` (fields the
# schema always had, which no generator read) materialises one typed, evidenced
# relationship per batch row between two nodes that already exist. Everything
# structural comes from the tenant's own spec: the edge must be declared in
# `ontology.edges` with exactly that type, source label, target label,
# `direction: DIRECTED` and `managedby: sync`. A row names only the endpoints'
# declared ids and the evidence; it can never choose a label, a relationship
# type, a database or a tenant.
#
# Identity rule: one edge per evidence assertion, keyed by
# (relationship type, `evidence_ref`) within the tenant. Replaying the same row
# is a no-op; a row that reuses an `evidence_ref` with different endpoints or
# evidence is a conflict and is refused — stored provenance is never
# overwritten (`ON CREATE SET` only).

RELATIONSHIP_EVIDENCE_SCHEMA = "ceg.relationship_evidence.v1"
MAX_RELATIONSHIP_BATCH = 500
MAX_EVIDENCE_REF_LENGTH = 256
MAX_SOURCE_REF_LENGTH = 512

ASSERTION_STATUSES = frozenset({"observed", "reported", "inferred"})
POLARITIES = frozenset({"positive", "negative"})
_REQUIRED_ROW_KEYS = frozenset(
    {"from_id", "to_id", "evidence_ref", "source_ref", "confidence", "assertion_status", "polarity"}
)
# ``observed_association`` is provenance CEG checks against its own tenant spec
# before any write (``observed_association_defects``, D-9); it is never stored.
OBSERVED_ASSOCIATION_KEY = "observed_association"
_OPTIONAL_ROW_KEYS = frozenset({"source_revision", "expires_at", OBSERVED_ASSOCIATION_KEY})
# Properties the engine stamps on an evidence edge; never row-supplied. The last
# five exist only on edges written with relationship_withdrawal_enabled (M2-L9).
RELATIONSHIP_INTERNAL_PROPERTIES = frozenset(
    {
        "_tenant",
        "_evidence_schema",
        "_subject_ref",
        "_object_ref",
        "_asserted_by",
        "_withdrawn",
        "_withdrawn_version",
        "_withdrawn_reason",
        "_withdrawn_at",
    }
)


@dataclass(frozen=True)
class RelationshipDeclaration:
    """A relationship sync endpoint resolved against the tenant's ontology."""

    edge_type: str
    from_label: str
    from_id_property: str
    to_label: str
    to_id_property: str
    # Declared graph-ref namespaces of the endpoint labels (D-13); None when undeclared.
    from_ref_namespace: str | None = None
    to_ref_namespace: str | None = None


def _declared_id_property(domain_spec: DomainSpec, label: str, path: str) -> str:
    """The stable id property the tenant declares for ``label``; never a default.

    The node sync endpoint's `idproperty` (the key node sync MERGEs on), else the
    node's first required property. Disagreeing node endpoints, or none, refuse.
    """
    declared = {
        endpoint.idproperty
        for endpoint in (domain_spec.sync.endpoints if domain_spec.sync else [])
        if endpoint.targetnode == label and endpoint.idproperty
    }
    if len(declared) > 1:
        msg = f"Endpoint '{path}': node {label!r} has conflicting sync idproperty declarations {sorted(declared)}"
        raise ValueError(msg)
    if declared:
        return declared.pop()
    for node in domain_spec.ontology.nodes:
        if node.label == label:
            for prop in node.properties:
                if prop.required:
                    return prop.name
    msg = f"Endpoint '{path}': node {label!r} declares no stable id (no sync idproperty, no required property)"
    raise ValueError(msg)


def _row_text(row: dict[str, Any], key: str, index: int, max_length: int) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        msg = f"relationship row {index}: {key} must be a non-empty string of at most {max_length} characters"
        raise ValueError(msg)
    return value


def _row_node_id(row: dict[str, Any], key: str, index: int) -> str | int:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, str | int) or (isinstance(value, str) and not value.strip()):
        msg = f"relationship row {index}: {key} must be a non-empty string or an integer node id"
        raise ValueError(msg)
    return value


def _row_confidence(row: dict[str, Any], index: int) -> float:
    value = row.get("confidence")
    not_a_confidence = f"relationship row {index}: confidence must be an explicit number in [0, 1]"
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(not_a_confidence)
    try:
        confidence = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(not_a_confidence) from exc
    if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        raise ValueError(not_a_confidence)
    return confidence


def _row_expiry(row: dict[str, Any], index: int) -> str | None:
    value = row.get("expires_at")
    if value is None:
        return None
    invalid = f"relationship row {index}: expires_at must be an ISO-8601 timestamp with a UTC offset"
    if not isinstance(value, str):
        raise ValueError(invalid)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(invalid) from exc
    if parsed.tzinfo is None:
        raise ValueError(invalid)
    return value


def normalize_relationship_rows(batch: list[Any]) -> list[dict[str, Any]]:
    """Validate relationship rows and return them in write shape, deduplicated.

    Each result is ``{from_id, to_id, evidence_ref, props}`` where ``props`` is
    exactly what is stored on the edge. Unknown keys, missing evidence, a
    confidence outside [0, 1], an unknown assertion status or polarity, and two
    rows that reuse one ``evidence_ref`` with different content are refused.
    """
    if not 1 <= len(batch) <= MAX_RELATIONSHIP_BATCH:
        msg = f"relationship batch must hold 1..{MAX_RELATIONSHIP_BATCH} rows, got {len(batch)}"
        raise ValueError(msg)
    by_evidence: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(batch):
        if not isinstance(row, dict):
            msg = f"relationship row {index}: must be an object"
            raise ValueError(msg)
        normalized = _normalize_relationship_row(row, index)
        evidence_ref = normalized["evidence_ref"]
        seen = by_evidence.get(evidence_ref)
        if seen is not None and seen != normalized:
            msg = f"relationship row {index}: evidence_ref {evidence_ref!r} repeated with different content"
            raise ValueError(msg)
        by_evidence[evidence_ref] = normalized
    return list(by_evidence.values())


def _normalize_relationship_row(row: dict[str, Any], index: int) -> dict[str, Any]:
    """One assertion row in write shape, or ``ValueError`` naming its batch index."""
    unknown = sorted(set(row) - _REQUIRED_ROW_KEYS - _OPTIONAL_ROW_KEYS)
    if unknown:
        msg = f"relationship row {index}: unsupported keys {unknown}; labels, types and tenancy are spec-owned"
        raise ValueError(msg)
    missing = sorted(_REQUIRED_ROW_KEYS - set(row))
    if missing:
        msg = f"relationship row {index}: missing {missing}"
        raise ValueError(msg)
    status = row["assertion_status"]
    if status not in ASSERTION_STATUSES:
        msg = f"relationship row {index}: assertion_status must be one of {sorted(ASSERTION_STATUSES)}"
        raise ValueError(msg)
    polarity = row["polarity"]
    if polarity not in POLARITIES:
        msg = f"relationship row {index}: polarity must be one of {sorted(POLARITIES)}"
        raise ValueError(msg)
    evidence_ref = _row_text(row, "evidence_ref", index, MAX_EVIDENCE_REF_LENGTH)
    props: dict[str, Any] = {
        "evidence_ref": evidence_ref,
        "source_ref": _row_text(row, "source_ref", index, MAX_SOURCE_REF_LENGTH),
        "confidence": _row_confidence(row, index),
        "assertion_status": status,
        "polarity": polarity,
    }
    if row.get("source_revision") is not None:
        props["source_revision"] = _row_text(row, "source_revision", index, MAX_SOURCE_REF_LENGTH)
    expiry = _row_expiry(row, index)
    if expiry is not None:
        props["expires_at"] = expiry
    return {
        "from_id": _row_node_id(row, "from_id", index),
        "to_id": _row_node_id(row, "to_id", index),
        "evidence_ref": evidence_ref,
        "props": props,
    }


def resolve_relationship_declaration(domain_spec: DomainSpec, spec: SyncEndpointSpec) -> RelationshipDeclaration:
    """Resolve a `targetedge` endpoint against the tenant's declared ontology, or refuse."""
    if not (spec.targetedge and spec.fromnode and spec.tonode):
        msg = f"Endpoint '{spec.path}': a relationship endpoint declares targetedge, fromnode and tonode"
        raise ValueError(msg)
    if spec.targetnode:
        msg = f"Endpoint '{spec.path}': declares both targetnode and targetedge; one endpoint syncs one kind"
        raise ValueError(msg)
    if spec.batchstrategy != SyncStrategy.UNWINDMERGE:
        msg = f"Endpoint '{spec.path}': relationship sync requires batchstrategy UNWINDMERGE"
        raise ValueError(msg)
    matches = [
        edge
        for edge in domain_spec.ontology.edges
        if edge.type == spec.targetedge and edge.from_ == spec.fromnode and edge.to == spec.tonode
    ]
    if len(matches) != 1:
        msg = (
            f"Endpoint '{spec.path}': ontology must declare exactly one edge "
            f"({spec.fromnode})-[:{spec.targetedge}]->({spec.tonode}), found {len(matches)}"
        )
        raise ValueError(msg)
    edge = matches[0]
    if edge.direction != EdgeDirection.DIRECTED or edge.managedby != ManagedByType.SYNC:
        msg = f"Endpoint '{spec.path}': edge {spec.targetedge!r} must be declared DIRECTED and managedby sync"
        raise ValueError(msg)
    return RelationshipDeclaration(
        edge_type=sanitize_label(spec.targetedge),
        from_label=sanitize_label(spec.fromnode),
        from_id_property=sanitize_label(_declared_id_property(domain_spec, spec.fromnode, spec.path)),
        to_label=sanitize_label(spec.tonode),
        to_id_property=sanitize_label(_declared_id_property(domain_spec, spec.tonode, spec.path)),
        from_ref_namespace=declared_ref_namespace(domain_spec, spec.fromnode),
        to_ref_namespace=declared_ref_namespace(domain_spec, spec.tonode),
    )


# Same bound as a scoring entity ref (engine/scoring/evidence_priority.py).
MAX_GRAPH_REF_LENGTH = 256


def _ref_defect(value: Any, namespace: str) -> str | None:
    """Why ``value`` is not a graph ref ``<namespace>:<id>``, else None."""
    if (
        not isinstance(value, str)
        or len(value) > MAX_GRAPH_REF_LENGTH
        or not value.startswith(f"{namespace}:")
        or not value[len(namespace) + 1 :]
        or any(char.isspace() for char in value)
    ):
        return f"{value!r} is not a graph ref {namespace}:<id> (max {MAX_GRAPH_REF_LENGTH} chars, no whitespace)"
    return None


def ref_namespace_defects(domain_spec: DomainSpec, spec: SyncEndpointSpec, batch: list[Any]) -> list[str]:
    """Rows whose node ids fall outside the tenant's declared ref namespaces (D-13).

    A node endpoint with a ``refnamespace`` writes only ids in it; a relationship
    endpoint's ``from_id``/``to_id`` must be in its labels' namespaces. Labels
    without a declaration are unconstrained. Non-mapping rows are left to the
    row validators that already refuse them, and so is a missing (absent or null)
    node id while ``sync_row_type_validation_enabled`` runs the typed-row check.
    A relationship row's missing id stays refused here: that check skips
    relationship endpoints, and a withdrawal without one would be refused alone.
    """
    from engine.config.settings import settings

    typed_row_check = bool(spec.targetnode) and not spec.targetedge and settings.sync_row_type_validation_enabled
    checks: list[tuple[str, str]] = []
    if spec.targetnode and spec.refnamespace and spec.idproperty:
        checks.append((spec.idproperty, spec.refnamespace))
    if spec.targetedge and spec.fromnode and spec.tonode:
        for key, label in (("from_id", spec.fromnode), ("to_id", spec.tonode)):
            namespace = declared_ref_namespace(domain_spec, label)
            if namespace:
                checks.append((key, namespace))
    defects = []
    for index, row in enumerate(batch):
        if not isinstance(row, dict):
            continue
        for key, namespace in checks:
            if typed_row_check and row.get(key) is None:
                continue
            defect = _ref_defect(row.get(key), namespace)
            if defect is not None:
                defects.append(f"row {index}: {key} {defect}")
    return defects


def _row_association(value: Any) -> tuple[str, str, str, str, int] | None:
    """The row's ``observed_association`` as an association key, or None when malformed."""
    if not isinstance(value, dict):
        return None
    try:
        return ObservedAssociationSourceSpec.model_validate(value).key
    except ValueError:
        return None


def observed_association_defects(spec: SyncEndpointSpec, batch: list[Any], *, require: bool) -> list[str]:
    """Observed relationship rows whose claimed provider association CEG's own spec does not declare (D-9).

    The tenant spec held by CEG is the authority for which provider associations a
    relationship endpoint accepts (``observedfrom``); a producer's mirror of it is
    not. A row that carries ``observed_association`` must name exactly one entry
    of this endpoint's ``observedfrom``, with ``assertion_status: observed``. With
    ``require``, an observed row on an endpoint that declares ``observedfrom``
    must carry the key. Endpoints without ``observedfrom`` accept no key and are
    otherwise unchanged. Non-mapping rows are left to the row validators.
    """
    if not spec.targetedge:
        return []
    declared = {source.key for source in spec.observedfrom or []}
    defects = []
    for index, row in enumerate(batch):
        if not isinstance(row, dict):
            continue
        defect = _observed_association_row_defect(index, row, declared, require=require)
        if defect is not None:
            defects.append(defect)
    return defects


def _observed_association_row_defect(
    index: int, row: dict[str, Any], declared: set[tuple[str, str, str, str, int]], *, require: bool
) -> str | None:
    observed = row.get("assertion_status") == "observed"
    if OBSERVED_ASSOCIATION_KEY not in row:
        if require and observed and declared:
            return (
                f"row {index}: {OBSERVED_ASSOCIATION_KEY} is required on an observed row for an "
                "endpoint that declares observedfrom"
            )
        return None
    if not observed:
        return f"row {index}: {OBSERVED_ASSOCIATION_KEY} is accepted only with assertion_status observed"
    key = _row_association(row[OBSERVED_ASSOCIATION_KEY])
    if key is None:
        return (
            f"row {index}: {OBSERVED_ASSOCIATION_KEY} must be an object with exactly provider, "
            "fromobjecttype, toobjecttype, associationcategory and associationtypeid"
        )
    if key not in declared:
        return f"row {index}: {OBSERVED_ASSOCIATION_KEY} {key} is not declared by this endpoint's observedfrom"
    return None


# The tenant filter every relationship-evidence statement applies to the matched edge.
_EDGE_TENANT_FILTER = "WHERE r._tenant = $tenant"


def relationship_precheck_query(declaration: RelationshipDeclaration) -> str:
    """Per row: how many tenant / any-tenant endpoints match, and edges already holding its evidence_ref."""
    edge_type = sanitize_label(declaration.edge_type)
    from_label = sanitize_label(declaration.from_label)
    from_id = sanitize_label(declaration.from_id_property)
    to_label = sanitize_label(declaration.to_label)
    to_id = sanitize_label(declaration.to_id_property)
    return "\n".join(
        [
            _UNWIND_BATCH,
            f"OPTIONAL MATCH (a:{from_label} {{{from_id}: row.from_id}})",
            "WITH row, collect(a) AS sources",
            f"OPTIONAL MATCH (b:{to_label} {{{to_id}: row.to_id}})",
            "WITH row, sources, collect(b) AS targets",
            f"OPTIONAL MATCH (x:{from_label})-[r:{edge_type} {{evidence_ref: row.evidence_ref}}]->(y:{to_label})",
            _EDGE_TENANT_FILTER,
            "WITH row, sources, targets, collect(",
            f"  CASE WHEN r IS NULL THEN null ELSE {{from_id: x.{from_id},",
            f"  to_id: y.{to_id}, props: properties(r)}} END) AS existing",
            "RETURN row.evidence_ref AS evidence_ref,",
            "  size([s IN sources WHERE s._tenant = $tenant]) AS from_count, size(sources) AS from_any,",
            "  size([t IN targets WHERE t._tenant = $tenant]) AS to_count, size(targets) AS to_any,",
            "  existing",
        ]
    )


def relationship_merge_query(declaration: RelationshipDeclaration) -> str:
    """Create each evidence edge once; an existing edge is returned untouched."""
    edge_type = sanitize_label(declaration.edge_type)
    from_label = sanitize_label(declaration.from_label)
    from_id = sanitize_label(declaration.from_id_property)
    to_label = sanitize_label(declaration.to_label)
    to_id = sanitize_label(declaration.to_id_property)
    return "\n".join(
        [
            _UNWIND_BATCH,
            f"MATCH (a:{from_label} {{{from_id}: row.from_id}}) WHERE a._tenant = $tenant",
            f"MATCH (b:{to_label} {{{to_id}: row.to_id}}) WHERE b._tenant = $tenant",
            f"MERGE (a)-[r:{edge_type} {{evidence_ref: row.evidence_ref}}]->(b)",
            "ON CREATE SET r += row.props, r._tenant = $tenant, r._evidence_schema = $schema,",
            f"  r._subject_ref = toString(a.{from_id}), r._object_ref = toString(b.{to_id})",
            "RETURN row.evidence_ref AS evidence_ref, properties(r) AS stored",
        ]
    )


def relationship_uniqueness_constraint_query(declaration: RelationshipDeclaration) -> str:
    """Schema statement enforcing one edge per ``(_tenant, evidence_ref)`` for the declared type.

    A transaction alone cannot stop two concurrent writers recording one
    ``evidence_ref`` on different endpoint pairs: each MERGE matches only its own
    pair. The relationship property uniqueness constraint makes the database
    refuse the second commit. Idempotent (``IF NOT EXISTS``); it is a schema
    statement and must run in its own transaction, never inside a data write.
    """
    edge_type = sanitize_label(declaration.edge_type)
    # The name is built only from the sanitised type, so it is a plain identifier.
    return (
        f"CREATE CONSTRAINT ceg_relationship_evidence_{edge_type} IF NOT EXISTS "
        f"FOR ()-[r:{edge_type}]-() REQUIRE (r._tenant, r.evidence_ref) IS UNIQUE"
    )


def stored_evidence(stored: dict[str, Any]) -> dict[str, Any]:
    """The row-supplied part of a stored evidence edge's properties."""
    return {key: value for key, value in stored.items() if key not in RELATIONSHIP_INTERNAL_PROPERTIES}


# ── Relationship-evidence withdrawal (M2-L9, contract v1; relationship_withdrawal_enabled) ──
#
# Identity stays (_tenant, relationship type, evidence_ref): one edge per
# evidence_ref, so a withdrawal reaches exactly one edge. Ordering is the row's
# ``evidence_version`` (int >= 0), a per-association counter the source system
# assigns; it is stored on the edge as ``evidence_version`` and every change to an
# existing edge (withdraw, reinstate, advance) needs a strictly greater one. An edge
# recorded without a version orders before every version. Nothing is deleted: a
# withdrawal sets the ``_withdrawn*`` history fields on that edge only; a strictly
# newer re-assertion of the same evidence clears them. The writer that created the
# edge (the verified writer node, ``engine.sync.writer_context``) is stamped as
# ``_asserted_by``; where one is recorded, only that writer may change the edge.

RELATIONSHIP_WITHDRAWAL_ACK_SCHEMA = "ceg.relationship_withdrawal_ack.v1"
EVIDENCE_VERSION_KEY = "evidence_version"
# The largest evidence_version admitted: a signed 64-bit integer, what Neo4j stores. A larger
# value is refused per row (withdrawal_row_invalid), never truncated (reconciliation D-1).
EVIDENCE_VERSION_MAX = 2**63 - 1
OP_KEY = "op"
OP_ASSERT = "assert"
OP_WITHDRAW = "withdraw"
RELATIONSHIP_OPS = frozenset({OP_ASSERT, OP_WITHDRAW})
WITHDRAWAL_REASONS = frozenset(
    {"facility_deactivated", "partner_merged", "partner_archived", "facility_flag_changed", "source_invalidated"}
)
_WITHDRAW_ROW_KEYS = frozenset(
    {"relationship_type", "evidence_ref", "from_id", "to_id", EVIDENCE_VERSION_KEY, OP_KEY, "reason"}
)
# Keys an assertion row may carry under the flag besides today's; never stored except the version.
_ASSERT_EXTRA_KEYS = frozenset({EVIDENCE_VERSION_KEY, OP_KEY, "relationship_type"})

# Per-row outcomes of ``relationship_rows`` (ack schema above).
OUTCOME_CREATED = "created"
OUTCOME_REPLAYED = "replayed"
OUTCOME_VERSION_ADVANCED = "version_advanced"
OUTCOME_REINSTATED = "reinstated"
OUTCOME_ASSERTION_NOT_NEWER = "assertion_not_newer"
OUTCOME_WITHDRAWN = "withdrawn"
OUTCOME_WITHDRAWAL_NOT_NEWER = "withdrawal_not_newer"
OUTCOME_EVIDENCE_NOT_FOUND = "withdrawal_evidence_not_found"
OUTCOME_NOT_OWNER = "withdrawal_not_owner"
OUTCOME_STALE = "stale_evidence_version"
OUTCOME_ROW_INVALID = "withdrawal_row_invalid"


@dataclass(frozen=True)
class RelationshipRowRefusal:
    """A row refused alone at admission (``withdrawal_row_invalid``); nothing of it is written."""

    index: int
    evidence_ref: str | None
    op: str | None
    detail: str


def _evidence_version(row: dict[str, Any], *, required: bool) -> int | None:
    value = row.get(EVIDENCE_VERSION_KEY)
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"{EVIDENCE_VERSION_KEY} must be an integer >= 0"
        raise ValueError(msg)
    if value > EVIDENCE_VERSION_MAX:
        msg = f"{EVIDENCE_VERSION_KEY} must be at most 2**63 - 1"
        raise ValueError(msg)
    return value


def _is_node_id(value: Any) -> bool:
    """A non-empty string or an integer (never a bool)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, int)


def _withdrawal_shape_defect(row: dict[str, Any], relationship_type: str) -> str | None:
    """Why the row's M2-L9 keys are malformed, else None (assertion fields are checked later)."""
    op = row.get(OP_KEY, OP_ASSERT)
    # JSON may carry an array or object here: type-check before any set membership.
    if not isinstance(op, str) or op not in RELATIONSHIP_OPS:
        return f"{OP_KEY} must be one of {sorted(RELATIONSHIP_OPS)}"
    if "relationship_type" in row and row["relationship_type"] != relationship_type:
        return f"relationship_type must be this endpoint's {relationship_type!r}"
    try:
        _evidence_version(row, required=op == OP_WITHDRAW)
    except ValueError as exc:
        return str(exc)
    if op == OP_ASSERT:
        return "reason is accepted only on a withdrawal row" if "reason" in row else None
    return _withdraw_row_defect(row)


def _withdraw_row_defect(row: dict[str, Any]) -> str | None:
    """Why a withdrawal row's own fields are malformed, else None."""
    keys = set(row)
    if keys != _WITHDRAW_ROW_KEYS:
        return f"a withdrawal row carries exactly {sorted(_WITHDRAW_ROW_KEYS)}; got {sorted(keys)}"
    if not isinstance(row["reason"], str) or row["reason"] not in WITHDRAWAL_REASONS:
        return f"reason must be one of {sorted(WITHDRAWAL_REASONS)}"
    for key in ("from_id", "to_id"):
        if not _is_node_id(row[key]):
            return f"{key} must be a non-empty string or an integer node id"
    ref = row["evidence_ref"]
    if not isinstance(ref, str) or not ref.strip() or len(ref) > MAX_EVIDENCE_REF_LENGTH:
        return f"evidence_ref must be a non-empty string of at most {MAX_EVIDENCE_REF_LENGTH} characters"
    return None


def admit_versioned_relationship_rows(
    batch: list[Any], relationship_type: str
) -> tuple[list[dict[str, Any]], list[RelationshipRowRefusal]]:
    """M2-L9 admission: rows in write shape, and the rows refused alone.

    A row whose ``op`` / ``evidence_version`` / ``reason`` / ``relationship_type``
    is malformed is refused alone (``withdrawal_row_invalid``). Everything an
    assertion row carried before this lane is validated exactly as
    :func:`normalize_relationship_rows` does, and its defects still refuse the batch.
    Each result carries ``op``, ``index`` (first occurrence), ``indexes`` (every
    input index of an identical repeat) and ``evidence_version``; an assertion's
    ``props`` gains ``evidence_version`` when the row sends one.
    """
    if not 1 <= len(batch) <= MAX_RELATIONSHIP_BATCH:
        msg = f"relationship batch must hold 1..{MAX_RELATIONSHIP_BATCH} rows, got {len(batch)}"
        raise ValueError(msg)
    refusals: list[RelationshipRowRefusal] = []
    by_evidence: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(batch):
        if not isinstance(row, dict):
            msg = f"relationship row {index}: must be an object"
            raise ValueError(msg)
        defect = _withdrawal_shape_defect(row, relationship_type)
        if defect is not None:
            refusals.append(_row_refusal(index, row, defect))
            continue
        _record_versioned_row(by_evidence, _normalize_versioned_row(row, index), index)
    return list(by_evidence.values()), refusals


def _row_refusal(index: int, row: dict[str, Any], defect: str) -> RelationshipRowRefusal:
    op = row.get(OP_KEY, OP_ASSERT)
    ref = row.get("evidence_ref")
    return RelationshipRowRefusal(
        index=index,
        evidence_ref=ref if isinstance(ref, str) else None,
        op=op if isinstance(op, str) and op in RELATIONSHIP_OPS else None,
        detail=defect,
    )


def _normalize_versioned_row(row: dict[str, Any], index: int) -> dict[str, Any]:
    """A well-shaped M2-L9 row in write shape; assertion fields validated as today."""
    version = _evidence_version(row, required=False)
    if row.get(OP_KEY, OP_ASSERT) == OP_WITHDRAW:
        return {
            "op": OP_WITHDRAW,
            "from_id": row["from_id"],
            "to_id": row["to_id"],
            "evidence_ref": row["evidence_ref"],
            "evidence_version": version,
            "reason": row["reason"],
        }
    normalized = _normalize_relationship_row(
        {key: value for key, value in row.items() if key not in _ASSERT_EXTRA_KEYS}, index
    )
    if version is not None:
        normalized["props"][EVIDENCE_VERSION_KEY] = version
    normalized["op"] = OP_ASSERT
    normalized["evidence_version"] = version
    return normalized


def _record_versioned_row(by_evidence: dict[str, dict[str, Any]], normalized: dict[str, Any], index: int) -> None:
    """Keep one row per evidence_ref; an identical repeat is acknowledged at every input index."""
    evidence_ref = normalized["evidence_ref"]
    seen = by_evidence.get(evidence_ref)
    if seen is None:
        by_evidence[evidence_ref] = {**normalized, "index": index, "indexes": [index]}
        return
    if {k: v for k, v in seen.items() if k not in {"index", "indexes"}} != normalized:
        msg = f"relationship row {index}: evidence_ref {evidence_ref!r} repeated with different content"
        raise ValueError(msg)
    seen["indexes"].append(index)


def _without_version(props: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in stored_evidence(props).items() if key != EVIDENCE_VERSION_KEY}


def classify_versioned_row(
    row: dict[str, Any], existing: list[dict[str, Any]], writer: str | None
) -> tuple[str, int | None]:
    """The outcome of one admitted M2-L9 row against the edges holding its evidence_ref, and the stored version.

    ``existing`` is the precheck's list for the row (at most one edge per identity).
    Returns ``("conflict", None)`` for an assertion whose evidence differs from the
    stored edge beyond its version: that refuses the batch, exactly as today.
    """
    edge = existing[0] if existing else None
    if edge is None:
        return (OUTCOME_CREATED, None) if row["op"] == OP_ASSERT else (OUTCOME_EVIDENCE_NOT_FOUND, None)
    stored_props = edge["props"]
    stored = stored_props.get(EVIDENCE_VERSION_KEY)
    same_endpoints = edge["from_id"] == row["from_id"] and edge["to_id"] == row["to_id"]
    withdrawn = stored_props.get("_withdrawn") is True
    if row["op"] == OP_WITHDRAW and not same_endpoints:
        return OUTCOME_EVIDENCE_NOT_FOUND, stored
    if row["op"] == OP_ASSERT:
        settled = _assertion_settled_outcome(row, stored_props, same_endpoints=same_endpoints, withdrawn=withdrawn)
        if settled is not None:
            return settled, stored
    return _change_outcome(row, stored_props, writer, withdrawn=withdrawn), stored


def _assertion_settled_outcome(
    row: dict[str, Any], stored_props: dict[str, Any], *, same_endpoints: bool, withdrawn: bool
) -> str | None:
    """Conflict, replay or not-newer for an assertion on an existing edge; None when it is a change."""
    incoming = row["evidence_version"]
    stored = stored_props.get(EVIDENCE_VERSION_KEY)
    if not same_endpoints or _without_version(stored_props) != _without_version(row["props"]):
        return "conflict"
    if incoming is None and stored is not None:
        return "conflict"
    if incoming is None or incoming == stored:
        return OUTCOME_ASSERTION_NOT_NEWER if withdrawn else OUTCOME_REPLAYED
    return None


def _change_outcome(row: dict[str, Any], stored_props: dict[str, Any], writer: str | None, *, withdrawn: bool) -> str:
    """The outcome of a withdrawal, or of an assertion carrying a new version, against the stored edge."""
    incoming = row["evidence_version"]
    stored = stored_props.get(EVIDENCE_VERSION_KEY)
    owner = stored_props.get("_asserted_by")
    if owner is not None and owner != writer:
        return OUTCOME_NOT_OWNER
    if stored is not None and incoming < stored:
        return OUTCOME_STALE
    if stored is not None and incoming == stored:
        return OUTCOME_WITHDRAWAL_NOT_NEWER
    if row["op"] == OP_WITHDRAW:
        return OUTCOME_WITHDRAWN
    return OUTCOME_REINSTATED if withdrawn else OUTCOME_VERSION_ADVANCED


def relationship_versioned_merge_query(declaration: RelationshipDeclaration) -> str:
    """:func:`relationship_merge_query` that also stamps the verified writer (``_asserted_by``) at creation."""
    base = relationship_merge_query(declaration)
    anchor = "r._evidence_schema = $schema,"
    if base.count(anchor) != 1:
        msg = "relationship_merge_query changed shape; the versioned merge cannot stamp the writer"
        raise RuntimeError(msg)
    return base.replace(anchor, anchor + " r._asserted_by = $writer,")


def relationship_change_lock_query(declaration: RelationshipDeclaration) -> str:
    """Take the write lock of every edge a change will touch, before its version is re-read.

    Neo4j reads at read-committed: a guard read without a lock can see a version
    that a concurrent, uncommitted change is about to replace (lost update). Writing
    a temporary property takes the relationship's write lock, held until the
    transaction ends; the property is removed in the same statement, so the edge is
    unchanged (Neo4j operations manual 5, "Concurrent data access", the
    temporary-property workaround). It runs as its own statement so that every
    later read of these edges in the transaction happens under the lock.
    """
    edge_type = sanitize_label(declaration.edge_type)
    from_label = sanitize_label(declaration.from_label)
    to_label = sanitize_label(declaration.to_label)
    return "\n".join(
        [
            "UNWIND $changes AS c",
            f"MATCH (:{from_label})-[r:{edge_type} {{evidence_ref: c.evidence_ref}}]->(:{to_label})",
            _EDGE_TENANT_FILTER,
            "SET r._ceg_change_lock = true",
            "REMOVE r._ceg_change_lock",
            "RETURN count(r) AS locked",
        ]
    )


def relationship_withdrawal_apply_query(declaration: RelationshipDeclaration) -> str:
    """Withdraw, reinstate or advance existing evidence edges under their write lock; strictly newer only.

    Run after :func:`relationship_change_lock_query` in the same transaction, so the
    guard reads the latest committed version. One record per change: ``applied``
    says whether it was strictly newer and written, with the version and
    withdrawn state read under the lock before the write (``prior_version``,
    ``was_withdrawn``), from which the caller derives the row's final outcome.
    """
    edge_type = sanitize_label(declaration.edge_type)
    from_label = sanitize_label(declaration.from_label)
    to_label = sanitize_label(declaration.to_label)
    return "\n".join(
        [
            "UNWIND $changes AS c",
            f"MATCH (:{from_label})-[r:{edge_type} {{evidence_ref: c.evidence_ref}}]->(:{to_label})",
            _EDGE_TENANT_FILTER,
            "WITH c, r, r.evidence_version AS prior_version, coalesce(r._withdrawn, false) AS was_withdrawn,",
            "  (r.evidence_version IS NULL OR r.evidence_version < c.evidence_version) AS applied",
            "FOREACH (_ IN CASE WHEN applied AND c.op = 'withdraw' THEN [1] ELSE [] END |",
            "  SET r._withdrawn = true, r._withdrawn_version = c.evidence_version,",
            "  r._withdrawn_reason = c.reason, r._withdrawn_at = $now, r.evidence_version = c.evidence_version)",
            "FOREACH (_ IN CASE WHEN applied AND c.op = 'assert' THEN [1] ELSE [] END |",
            "  REMOVE r._withdrawn, r._withdrawn_version, r._withdrawn_reason, r._withdrawn_at",
            "  SET r.evidence_version = c.evidence_version)",
            "RETURN c.evidence_ref AS evidence_ref, applied, prior_version, was_withdrawn, properties(r) AS stored",
        ]
    )


def locked_change_outcome(op: str, incoming: int, *, applied: bool, prior: int | None, was_withdrawn: bool) -> str:
    """The final outcome of a change from what the locked apply statement read and did.

    A precheck decision can only be overtaken by a concurrent newer change, never
    reversed toward applying: stored versions only grow.
    """
    if applied:
        if op == OP_WITHDRAW:
            return OUTCOME_WITHDRAWN
        return OUTCOME_REINSTATED if was_withdrawn else OUTCOME_VERSION_ADVANCED
    if prior is not None and incoming < prior:
        return OUTCOME_STALE
    if op == OP_WITHDRAW:
        return OUTCOME_WITHDRAWAL_NOT_NEWER
    return OUTCOME_ASSERTION_NOT_NEWER if was_withdrawn else OUTCOME_REPLAYED
