"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [feedback]
tags: [inference, feedback, gate, eie, obligation]
owner: engine-team
status: active
--- /L9_META ---

engine/feedback/graph_inference_trigger.py — graph-derived inference read from
the graph (never a caller ``entity``), recorded as a durable obligation and
delivered to EIE after the write (A3). Full contract: docs/FEATURE_GATES.md §13.

1. **evaluate** — tenant-scoped node read; ``evidence_revision`` digests its first-party
   properties less the ``sync_version`` counters, ``rule_revision`` the authorized rules, their
   parameters and the spec version.
2. **decide** — against the entity's ``CegInferenceObligation``: unchanged revisions, a value the
   graph already holds (EIE echo) or the last accepted finding set send nothing.
3. **deliver** — after the source write, one ``graph-inference-result`` via ``engine.gate_egress``;
   ``accepted`` only on EIE's complete intake ack (intake, not consumption).

One obligation node per (tenant, entity_type = node label, entity_id) in the tenant database. Active
only with ``graph_inference_trigger_enabled``, ``graph_inference_feedback_enabled`` and ``plugins.inference_rules``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import socket
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from engine.config.settings import settings
from engine.inference_rule_registry import (
    InferenceContext,
    InferenceResult,
    authorized_rules,
    execute_rule,
)
from engine.sync.row_contract import PROVENANCE_ENRICHED, PROVENANCE_OBSERVED, PROVENANCE_SUFFIX, SYNC_VERSION
from engine.utils.security import sanitize_label

logger = logging.getLogger(__name__)

OBLIGATION_LABEL = "CegInferenceObligation"
OBLIGATION_CONSTRAINT_NAME = "ceg_inference_obligation_key"
_OBLIGATION_KEY = "{tenant: $tenant, entity_type: $label, entity_id: $entity_id}"
# Bounded: one trigger evaluates at most this many entities from one sync batch.
MAX_TRIGGER_ENTITIES = 500
# Bounded: background deliveries alive at once; beyond it obligations stay pending.
MAX_INFLIGHT_DELIVERIES = 64

# Properties that move on every write and say nothing about the entity.
_VOLATILE_PROPERTIES = frozenset({"updated_at", "created_at"})
# Write-ordering metadata, not evidence (A8 P22): the stale-write guard's counter rises on every
# write of unchanged facts. The per-writer names are D11's, frozen ahead of the writer that sets them.
# Excluded from ``evidence_revision`` only while ``graph_inference_evidence_excludes_sync_version_enabled``.
_SYNC_VERSION_PROPERTIES = frozenset(
    {SYNC_VERSION, f"{SYNC_VERSION}_{PROVENANCE_OBSERVED}", f"{SYNC_VERSION}_{PROVENANCE_ENRICHED}"}
)

# Not-accepted statuses a retry may re-send (gate_egress.classify_intake_ack names them all).
STATUS_PENDING = "pending"
STATUS_UNCONFIRMED = "unconfirmed"
STATUS_BLOCKED = "blocked"
DECISION_UNCHANGED = "unchanged"
DECISION_NO_FINDINGS = "no_findings"
DECISION_SAME_FINDINGS = "same_findings"
DECISION_EMIT = "emit"
DECISION_NOT_FOUND = "entity_not_found_for_tenant"
DECISION_SUPERSEDED = "superseded_by_concurrent_evaluation"
DECISION_NO_CONSTRAINT = "obligation_constraint_missing"
# M2-L3 (graph_inference_retraction_enabled): an accepted finding lost all support; CEG retracts it.
DECISION_RETRACT = "retract"
RETRACT_OP = "retract"
RETRACT_PREMISE_SUPERSEDED = "premise_superseded"
RETRACT_RULE_REVISION_CHANGED = "rule_revision_changed"
# A finding is still supported when its rule ran and either found it again or found it already in the graph.
_SUPPORTED_SKIP_REASONS = frozenset({"already_in_graph"})


def obligation_constraint_cypher() -> str:
    """Uniqueness of the obligation key; ``entity_type`` holds the entity's node label."""
    return (
        f"CREATE CONSTRAINT ceg_inference_obligation_key IF NOT EXISTS FOR (o:{sanitize_label(OBLIGATION_LABEL)}) "
        "REQUIRE (o.tenant, o.entity_type, o.entity_id) IS UNIQUE"
    )


OBLIGATION_SWEEP_INDEX_NAME = "ceg_inference_obligation_sweep"


def obligation_sweep_index_cypher() -> str:
    """M2-L3 (L3-8): the obligation recovery sweep's index: a tenant's obligations by status and evaluation time."""
    return (
        f"CREATE INDEX {OBLIGATION_SWEEP_INDEX_NAME} IF NOT EXISTS FOR (o:{sanitize_label(OBLIGATION_LABEL)}) "
        "ON (o.tenant, o.status, o.evaluated_at)"
    )


def trigger_active(settings: Any, domain_spec: Any) -> bool:
    """All three activation boundaries: trigger flag, egress flag, domain opt-in."""
    return bool(
        getattr(settings, "graph_inference_trigger_enabled", False)
        and getattr(settings, "graph_inference_feedback_enabled", False)
        and authorized_rules(domain_spec)
    )


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def first_party_properties(props: Mapping[str, Any]) -> dict[str, Any]:
    """The node's own facts: no CEG-internal (``_``-prefixed) or timestamp keys."""
    return {k: v for k, v in props.items() if not k.startswith("_") and k not in _VOLATILE_PROPERTIES}


def evidence_properties(props: Mapping[str, Any], *, exclude_sync_version: bool | None = None) -> dict[str, Any]:
    """The properties ``evidence_revision`` digests: first-party ones, less the sync-version counters.

    ``exclude_sync_version`` None reads ``graph_inference_evidence_excludes_sync_version_enabled``;
    False digests every first-party property, the digest before A8 P22.
    """
    exclude = (
        settings.graph_inference_evidence_excludes_sync_version_enabled
        if exclude_sync_version is None
        else exclude_sync_version
    )
    evidence = first_party_properties(props)
    if exclude:
        return {k: v for k, v in evidence.items() if k not in _SYNC_VERSION_PROPERTIES}
    return evidence


def evidence_revision(props: Mapping[str, Any], *, exclude_sync_version: bool | None = None) -> str:
    """Revision of the graph evidence a rule reads: digest of ``evidence_properties``."""
    return _digest(evidence_properties(props, exclude_sync_version=exclude_sync_version))


def rule_revision(domain_spec: Any, rules: Sequence[str]) -> str:
    """Revision of what may run: the rule names, their declared parameters, the spec version."""
    plugins = getattr(domain_spec, "plugins", None)
    params = dict(getattr(plugins, "inference_rule_parameters", None) or {}) if plugins is not None else {}
    domain = getattr(domain_spec, "domain", None)
    return _digest(
        {
            "rules": sorted(rules),
            "parameters": {name: params.get(name) for name in sorted(rules)},
            "spec_version": getattr(domain, "version", None),
        }
    )


@dataclass
class Evaluation:
    """One entity's inference over its graph state, before the change decision."""

    entity_id: str
    evidence_revision: str
    rule_revision: str
    findings: list[InferenceResult] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    @property
    def findings_digest(self) -> str:
        return findings_digest(self.findings)


def findings_digest(findings: Iterable[InferenceResult]) -> str:
    return _digest(
        sorted(
            [f.rule_name, f.field_name, json.dumps(f.value, sort_keys=True, default=str), round(f.confidence, 6)]
            for f in findings
        )
    )


def _finding_defect(result: InferenceResult, floor: float) -> str | None:
    if not isinstance(result.field_name, str) or not result.field_name:
        return "malformed_field"
    try:
        confidence = float(result.confidence)
    except (TypeError, ValueError):
        return "nonnumeric_confidence"
    if not math.isfinite(confidence):
        return "nonfinite_confidence"
    if confidence < floor or confidence > 1.0:
        return "confidence_out_of_range" if confidence > 1.0 else "below_confidence_floor"
    return None


def evaluate_entity(
    *,
    tenant: str,
    domain_spec: Any,
    entity_id: str,
    props: Mapping[str, Any],
    rules: Sequence[str],
) -> Evaluation:
    """Run ``rules`` (already a subset of ``authorized_rules``; never widened) over the node's properties.

    A finding whose value the graph already holds is skipped: an existing fact (EIE's writeback) is not new evidence.
    """
    plugins = getattr(domain_spec, "plugins", None)
    entity = first_party_properties(props)
    context = InferenceContext(
        tenant_id=tenant,
        domain_id=str(domain_spec.domain.id),
        pass_number=1,
        known_fields=dict(entity),
        rule_parameters=dict(plugins.inference_rule_parameters) if plugins else {},
    )
    evaluation = Evaluation(
        entity_id=entity_id,
        evidence_revision=evidence_revision(props),
        rule_revision=rule_revision(domain_spec, rules),
    )
    for rule_name in rules:
        result = execute_rule(rule_name, dict(entity), context)
        if result is None:
            evaluation.skipped.append({"rule": rule_name, "reason": "no_confident_inference"})
            continue
        defect = _finding_defect(result, context.confidence_floor)
        if defect is not None:
            evaluation.skipped.append({"rule": rule_name, "reason": defect})
            continue
        if result.field_name in entity and entity[result.field_name] == result.value:
            evaluation.skipped.append({"rule": rule_name, "reason": "already_in_graph"})
            continue
        evaluation.findings.append(result)
    return evaluation


def obligation_key(tenant: str, entity_ref: str, evaluation: Evaluation) -> str:
    """Binds tenant, entity, evidence revision, rule revision and the finding set."""
    digest = _digest(
        [tenant, entity_ref, evaluation.evidence_revision, evaluation.rule_revision, evaluation.findings_digest]
    )
    return f"ceg:graph-inference:{tenant}:{entity_ref}:{digest[:24]}"


def _canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace, Python's shortest round-trip floats."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str)


def canonical_outputs(outputs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The outbound findings in their defined order: by rule, field, then the finding's canonical bytes."""
    return sorted(
        (dict(o) for o in outputs),
        key=lambda o: (str(o.get("rule")), str(o.get("field")), _canonical_json(o)),
    )


def content_key(tenant: str, entity_ref: str, outputs: Sequence[Mapping[str, Any]], previous_key: str = "") -> str:
    """Idempotency key over the canonical bytes CEG sends (l-obl-key, ``graph_inference_content_key_enabled``).

    ``sha256(canonical bytes || previous sent key)`` (D24): the canonical bytes are the action, the tenant,
    the entity and the exact ``payload`` sent, so the key changes with any value, rule, entity, tenant or
    confidence; chaining the key of the obligation's previous emission (empty on the first) makes a return to
    earlier content (A -> B -> A) a new key, never one Gate cached a terminal success under or EIE took intake
    on. ``outputs`` must already be in ``canonical_outputs`` order (the order they are sent in).
    """
    from engine.gate_egress import GRAPH_INFERENCE_ACTION

    preimage = _canonical_json(
        {
            "action": GRAPH_INFERENCE_ACTION,
            "tenant": tenant,
            "entity": entity_ref,
            "payload": {"inference_outputs": list(outputs)},
        }
    )
    digest = hashlib.sha256((preimage + previous_key).encode("utf-8")).hexdigest()
    return f"ceg:graph-inference:{tenant}:{entity_ref}:c{digest[:32]}"


def outputs_digest(outputs: Iterable[Mapping[str, Any]]) -> str:
    """sha256 of the canonical bytes of ``outputs`` in ``canonical_outputs`` order (``last_sent_outputs_digest``)."""
    return hashlib.sha256(_canonical_json(canonical_outputs(outputs)).encode("utf-8")).hexdigest()


_CONTENT_KEY = re.compile(r":c[0-9a-f]{32}$")
_LEGACY_PROVENANCE = re.compile(r"@[^/@]+(/rules@)")


def _stored_pending_outputs(prior: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The stored pending outputs in the form CEG now sends (D32).

    An obligation stored before the chained key (its pending key is not a content key) holds today's bytes:
    each ``provenance`` still carries the evidence revision. Dropping it is the only difference, so an
    identical resend of such a pending/unconfirmed obligation compares equal and keeps its stored key.
    """
    raw = prior.get("pending_outputs_json")
    if not raw:
        return None
    outputs = [dict(o) for o in json.loads(raw)]
    if not _CONTENT_KEY.search(str(prior.get("pending_key") or "")):
        for output in outputs:
            if isinstance(output.get("provenance"), str):
                output["provenance"] = _LEGACY_PROVENANCE.sub(r"\1", output["provenance"], count=1)
    return canonical_outputs(outputs)


def chained_content_key(
    tenant: str, entity_ref: str, outputs: Sequence[Mapping[str, Any]], prior: Mapping[str, Any]
) -> str:
    """The key for an emission of ``outputs``, read only from the stored obligation ``prior`` (D24, D31, D32).

    In precedence order: (1) the canonical bytes equal the stored pending output bytes: the stored pending key,
    unchanged (an identical resend across an evidence revision, a restart, or the deploy: D32); (2) they equal
    the bytes of the last emission CEG sent (``last_sent_outputs_digest``): ``last_sent_key`` (D31: a pending
    emission that never left CEG does not re-key a return to what was sent); (3) otherwise ``content_key``
    chained on ``last_sent_key`` (empty on the first emission; an obligation written before it existed falls
    back to its stored pending, then accepted, key).
    """
    pending_key = prior.get("pending_key")
    stored = _stored_pending_outputs(prior) if pending_key else None
    if stored is not None and _canonical_json(stored) == _canonical_json(list(outputs)):
        return str(pending_key)
    last_sent = prior.get("last_sent_key")
    if last_sent and prior.get("last_sent_outputs_digest") == outputs_digest(outputs):
        return str(last_sent)
    previous = last_sent or pending_key or prior.get("accepted_key") or ""
    return content_key(tenant, entity_ref, outputs, previous_key=str(previous))


def _later_emission_outstanding(prior: Mapping[str, Any]) -> bool:
    """Whether an emission after the accepted one may have reached EIE (D27, D28).

    The last emitted key differs from the accepted key: ``last_sent_key`` survives a ``no_findings`` or
    ``same_findings`` write, so an intervening empty evaluation cannot hide it (D28). An obligation written
    before ``last_sent_key`` existed keeps the pending-digest test (D27).
    """
    last_sent = prior.get("last_sent_key")
    if last_sent:
        return bool(last_sent != prior.get("accepted_key"))
    outstanding = prior.get("pending_findings_digest")
    return bool(outstanding) and outstanding != prior.get("accepted_findings_digest")


def decide(prior: Mapping[str, Any] | None, evaluation: Evaluation) -> str:
    """Whether this evaluation is new consequential work."""
    if (
        prior is not None
        and prior.get("evidence_revision") == evaluation.evidence_revision
        and prior.get("rule_revision") == evaluation.rule_revision
    ):
        return DECISION_UNCHANGED
    if not evaluation.findings:
        return DECISION_NO_FINDINGS
    if prior is not None and prior.get("accepted_findings_digest") == evaluation.findings_digest:
        # D27/D28: with the chained key, a return to the accepted set is "same" only while no later emission is
        # outstanding; one recorded unconfirmed/partial/pending may have reached EIE, so the return is emitted
        # (under a new chained key). Off: #599 behaviour.
        if not settings.graph_inference_content_key_enabled or not _later_emission_outstanding(prior):
            return DECISION_SAME_FINDINGS
    return DECISION_EMIT


def _pattern(var: str, label: str, props: str = "") -> str:
    """``(var:Label props)`` with the label sanitized; ``props`` holds ``$param`` maps only."""
    body = f"{var}:{sanitize_label(label)}"
    return "(" + body + (" " + props if props else "") + ")"


def _database(domain_spec: Any) -> str:
    return str(domain_spec.domain.id)


async def read_entities(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, id_property: str, ids: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """Authoritative tenant-scoped read: a node owned by another tenant is not found."""
    cypher = (
        "// ceg:inference:read_entities\n"
        "MATCH "
        + _pattern("n", label)
        + f" WHERE n.{sanitize_label(id_property)} IN $ids AND n._tenant = $tenant\n"
        + f"RETURN toString(n.{sanitize_label(id_property)}) AS entity_id, properties(n) AS props"
    )
    rows = await driver.execute_query(
        cypher=cypher, parameters={"ids": list(ids), "tenant": tenant}, database=_database(domain_spec)
    )
    return {str(r["entity_id"]): dict(r["props"]) for r in rows or [] if isinstance(r, Mapping)}


async def read_obligations(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, ids: Sequence[str]
) -> dict[str, dict[str, Any]]:
    cypher = (
        "// ceg:inference:read_obligations\n"
        "MATCH "
        + _pattern("o", OBLIGATION_LABEL)
        + " WHERE o.tenant = $tenant AND o.entity_type = $label AND o.entity_id IN $ids\n"
        + "RETURN o.entity_id AS entity_id, properties(o) AS obligation"
    )
    rows = await driver.execute_query(
        cypher=cypher,
        parameters={"tenant": tenant, "label": label, "ids": list(ids)},
        database=_database(domain_spec),
    )
    return {str(r["entity_id"]): dict(r["obligation"]) for r in rows or [] if isinstance(r, Mapping)}


async def read_recoverable_obligations(
    driver: Any, domain_spec: Any, *, tenant: str, limit: int, after: tuple[int, str, str] | None = None
) -> list[tuple[int, str, str]]:
    """M2-L7: the tenant's not-accepted obligations, oldest evaluation first, at most ``limit``, after ``after``.

    Returns ``(evaluated_at epoch ms, entity_type, entity_id)``; the last one is the next page's cursor. A
    delivery attempt does not move ``evaluated_at``, so a caller pages on from the cursor rather than rereading
    the oldest obligations, which may keep failing. Delivery itself stays with ``retry_pending``.
    """
    cypher = (
        "// ceg:inference:read_recoverable_obligations\n"
        "MATCH "
        + _pattern("o", OBLIGATION_LABEL)
        + " WHERE o.tenant = $tenant AND o.status IN $statuses\n"
        + "WITH o, coalesce(o.evaluated_at.epochMillis, 0) AS at\n"
        + "WHERE $after_at IS NULL OR at > $after_at\n"
        + "   OR (at = $after_at AND (o.entity_type > $after_type\n"
        + "       OR (o.entity_type = $after_type AND o.entity_id > $after_id)))\n"
        + "RETURN at, o.entity_type AS entity_type, o.entity_id AS entity_id\n"
        + "ORDER BY at ASC, entity_type ASC, entity_id ASC LIMIT $limit"
    )
    after_at, after_type, after_id = after if after is not None else (None, None, None)
    rows = await driver.execute_query(
        cypher=cypher,
        parameters={
            "tenant": tenant,
            "statuses": [STATUS_PENDING, STATUS_BLOCKED, STATUS_UNCONFIRMED],
            "limit": int(limit),
            "after_at": after_at,
            "after_type": after_type,
            "after_id": after_id,
        },
        database=_database(domain_spec),
    )
    return [(int(r["at"]), str(r["entity_type"]), str(r["entity_id"])) for r in rows or [] if isinstance(r, Mapping)]


async def read_entity_ids_page(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, id_property: str, after: Any, limit: int
) -> list[Any]:
    """M2-L7: the next ``limit`` id values of the tenant's ``label`` nodes, in id order, after ``after``.

    A range over the id property, which the sync endpoint's uniqueness constraint indexes, so the read is
    an ordered index scan cut at ``limit`` (``after`` None starts from the lowest id). Returned raw, so
    the last one is the next page's cursor.
    """
    prop = sanitize_label(id_property)
    bound = f"n.{prop} > $after" if after is not None else f"n.{prop} IS NOT NULL"
    cypher = (
        "// ceg:inference:read_entity_ids_page\n"
        "MATCH "
        + _pattern("n", label)
        + f" WHERE {bound} AND n._tenant = $tenant\n"
        + f"RETURN n.{prop} AS id ORDER BY n.{prop} ASC LIMIT $limit"
    )
    rows = await driver.execute_query(
        cypher=cypher,
        parameters={"tenant": tenant, "after": after, "limit": int(limit)},
        database=_database(domain_spec),
    )
    return [r["id"] for r in rows or [] if isinstance(r, Mapping)]


async def record_evaluations(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, rows: list[dict[str, Any]]
) -> set[str]:
    """Compare-and-set each evaluation; return the entity ids whose write applied.

    A row applies only while the stored revisions equal its ``prior_*`` (node write-locked first), so an older
    evaluation cannot replace newer state. A chained-key row (``chain_checked``) also requires the stored pending
    and last sent keys it derived its key from, so that read and the new pending key commit as one (D24). ``same_findings`` / ``no_findings`` retire pending work; ``accepted_*`` stays.
    """
    if not rows:
        return set()
    cypher = (
        "// ceg:inference:record_evaluations\n"
        "UNWIND $rows AS row\n"
        "MERGE "
        + _pattern("o", OBLIGATION_LABEL, "{tenant: $tenant, entity_type: $label, entity_id: row.entity_id}")
        + "\n"
        "SET o._ceg_lock = true REMOVE o._ceg_lock\n"
        "WITH o, row\n"
        "WHERE coalesce(o.evidence_revision, '') = coalesce(row.prior_evidence_revision, '')\n"
        "  AND coalesce(o.rule_revision, '') = coalesce(row.prior_rule_revision, '')\n"
        "  AND coalesce(o.accepted_findings_digest, '') = coalesce(row.prior_accepted_findings_digest, '')\n"
        "  AND (NOT coalesce(row.chain_checked, false)\n"
        "       OR (coalesce(o.pending_key, '') = coalesce(row.prior_pending_key, '')\n"
        "           AND coalesce(o.last_sent_key, '') = coalesce(row.prior_last_sent_key, '')))\n"
        "WITH o, row, row.decision = 'emit' AS emit\n"
        "SET o.evidence_revision = row.evidence_revision, o.rule_revision = row.rule_revision,\n"
        "    o.decision = row.decision, o.evaluated_at = datetime(),\n"
        "    o.status = CASE row.decision WHEN 'emit' THEN 'pending'\n"
        "                    WHEN 'same_findings' THEN 'accepted' ELSE 'no_findings' END,\n"
        "    o.pending_key = CASE WHEN emit THEN row.pending_key ELSE null END,\n"
        "    o.pending_findings_digest = CASE WHEN emit THEN row.findings_digest ELSE null END,\n"
        "    o.pending_outputs_json = CASE WHEN emit THEN row.outputs_json ELSE null END,\n"
        "    o.attempts = CASE WHEN emit THEN 0 ELSE coalesce(o.attempts, 0) END,\n"
        "    o.wire_key = CASE WHEN emit THEN null ELSE o.wire_key END,\n"
        "    o.last_detail = CASE WHEN emit THEN null ELSE o.last_detail END\n"
        "RETURN row.entity_id AS entity_id"
    )
    if delivery_ordering_enabled():
        # l-obl-order: the emission's sequence, in the statement that sets its pending key.
        cypher = cypher.replace(
            "    o.last_detail = CASE WHEN emit THEN null ELSE o.last_detail END\n",
            "    o.last_detail = CASE WHEN emit THEN null ELSE o.last_detail END,\n"
            "    o.emit_seq = CASE WHEN emit THEN coalesce(o.emit_seq, 0) + 1 ELSE o.emit_seq END\n",
        )
    if retraction_enabled():
        cypher = _with_retraction_decision(cypher)
    written = await driver.execute_query(
        cypher=cypher,
        parameters={"tenant": tenant, "label": label, "rows": rows},
        database=_database(domain_spec),
    )
    return {str(r["entity_id"]) for r in written or [] if isinstance(r, Mapping)}


def retraction_enabled() -> bool:
    return bool(settings.graph_inference_retraction_enabled)


def _with_retraction_decision(cypher: str) -> str:
    """M2-L3 Half A: ``record_evaluations`` with a ``retract`` decision.

    A retraction is pending work like an emission (pending key, outputs, attempts reset, sequence),
    and the obligation remembers that its pending emission is a pure retraction, so the intake ack
    that accepts it clears ``accepted_*`` rather than replacing them.
    """
    return (
        cypher.replace(
            "WITH o, row, row.decision = 'emit' AS emit\n",
            "WITH o, row, row.decision IN ['emit', 'retract'] AS emit\n",
        )
        .replace(
            "    o.status = CASE row.decision WHEN 'emit' THEN 'pending'\n",
            "    o.status = CASE row.decision WHEN 'emit' THEN 'pending' WHEN 'retract' THEN 'pending'\n",
        )
        .replace(
            "    o.last_detail = CASE WHEN emit THEN null ELSE o.last_detail END",
            "    o.last_detail = CASE WHEN emit THEN null ELSE o.last_detail END,\n"
            "    o.pending_retraction = CASE WHEN emit THEN row.decision = 'retract' "
            "ELSE o.pending_retraction END",
            1,
        )
    )


def _with_retraction_disposition(cypher: str, indent: str) -> str:
    """M2-L3 Half A: ``record_delivery`` (either form) recording what a later retraction names.

    A ``SET`` reads every right-hand side before it assigns any, so nothing here reads a property the same
    ``SET`` writes: the accepted key and findings digest are rewritten in place, and the wire key comes from
    the same expression ``o.wire_key`` is set from. An accepted assertion keeps what it asserted and the wire
    key it went under; an accepted pure retraction clears every ``accepted_*`` field.
    """
    retraction = "coalesce(o.pending_retraction, false)"
    accepted = "$status = 'accepted'"
    extra = (
        f",\n{indent}o.accepted_outputs_json = CASE WHEN {accepted} THEN "
        f"(CASE WHEN {retraction} THEN null ELSE o.pending_outputs_json END) ELSE o.accepted_outputs_json END,\n"
        f"{indent}o.accepted_wire_key = CASE WHEN {accepted} THEN "
        f"(CASE WHEN {retraction} THEN null ELSE coalesce($wire_key, o.wire_key) END) ELSE o.accepted_wire_key END"
    )
    digest_tail = "ELSE o.accepted_findings_digest END"
    head, found, rest = cypher.partition(digest_tail)
    if not found:
        msg = "record_delivery statement changed: the retraction items have no anchor"
        raise RuntimeError(msg)
    head = head.replace(
        "THEN $pending_key ELSE o.accepted_key END",
        f"THEN (CASE WHEN {retraction} THEN null ELSE $pending_key END) ELSE o.accepted_key END",
        1,
    ).replace(
        "THEN o.pending_findings_digest\n",
        f"THEN (CASE WHEN {retraction} THEN null ELSE o.pending_findings_digest END)\n",
        1,
    )
    return head + digest_tail + extra + rest


async def obligation_constraint_present(driver: Any, domain_spec: Any) -> bool:
    """Whether the obligation-key uniqueness constraint exists in the tenant database (cached per database).

    Without it concurrent MERGEs may create two obligation nodes, so nothing is written until ``init_schema``.
    """
    from engine.state import get_state

    verified = get_state().inference_constraint_databases  # bounded: one per tenant database
    database = _database(domain_spec)
    if database in verified:
        return True
    rows = await driver.execute_query(
        cypher="// ceg:inference:constraint_check\nSHOW CONSTRAINTS YIELD name RETURN name",
        parameters={},
        database=database,
    )
    present = any(isinstance(r, Mapping) and r.get("name") == OBLIGATION_CONSTRAINT_NAME for r in rows or [])
    if present:
        verified.add(database)
    return present


DELIVERY_CLAIM_MARGIN_SECONDS = 20
DELIVERY_STATUS_DEFERRED = "deferred"
WATCH_POLL_SECONDS = 1.0
_TO_BE_SENT = (STATUS_PENDING, STATUS_BLOCKED, STATUS_UNCONFIRMED)


def delivery_ordering_enabled() -> bool:
    return bool(settings.graph_inference_delivery_ordering_enabled)


def delivery_claim_lease_seconds() -> int:
    """D30: a claim older than the delivery timeout plus a margin may be taken over (10 s + 20 s = 30 s).

    The delivery timeout is ``DEFAULT_INFERENCE_TIMEOUT_MS``, the default ``timeout_ms`` of
    ``emit_graph_inference_result``; the margin covers recording the disposition after the send.
    """
    from engine.gate_egress import DEFAULT_INFERENCE_TIMEOUT_MS

    return DEFAULT_INFERENCE_TIMEOUT_MS // 1000 + DELIVERY_CLAIM_MARGIN_SECONDS


def watch_max_polls() -> int:
    """A deferred delivery is watched for twice the lease (one poll a second), then left pending as today."""
    return 2 * delivery_claim_lease_seconds() + 2


def _claim_owner() -> str:
    task = asyncio.current_task()
    return f"{socket.gethostname()}:{os.getpid()}:{id(task) if task else 0}"


async def claim_send(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    entity_id: str,
    pending_key: str,
    seq: int,
    owner: str,
) -> str | None:
    """Claim sequence ``seq`` of the obligation for sending (l-obl-order); returns the claim id, ``None``: do not send.

    Granted only while ``seq`` is the current ``emit_seq``, ``pending_key`` is still the obligation's, and no
    claim is open (``claim_open``; a re-claim of an already settled sequence, a retry, opens a new one, which a
    sequence comparison alone could not tell from a settled claim): an earlier sequence that was never claimed
    was never on the wire, so it is not waited for. The obligation must still be to be sent (``pending``,
    ``blocked``, ``unconfirmed``). A claim older than the lease is taken over in the same statement: it is settled,
    ``claim_detail`` reads ``claim_expired`` (``last_detail``, the disposition ``retry_pending`` derives the wire
    key from, is left alone), and the key is kept (D30). The node is write-locked first, so two senders cannot
    both pass; the lease clock is ``datetime.realtime()``, read after the lock, so a lock wait is not charged
    to the new claim.
    """
    cypher = (
        "// ceg:inference:claim_send\n"
        "MATCH " + _pattern("o", OBLIGATION_LABEL, _OBLIGATION_KEY) + "\n"
        "SET o._ceg_lock = true REMOVE o._ceg_lock\n"
        "WITH o\n"
        "WHERE o.pending_key = $pending_key\n"
        "  AND o.status IN ['pending', 'blocked', 'unconfirmed']\n"
        "  AND coalesce(o.emit_seq, 0) = $seq\n"
        "  AND (NOT coalesce(o.claim_open, false)\n"
        "       OR o.claimed_at < datetime.realtime() - duration({seconds: $lease_seconds}))\n"
        "WITH o, coalesce(o.claim_open, false) AS expired\n"
        "SET o.settled_seq = CASE WHEN expired THEN o.claimed_seq ELSE o.settled_seq END,\n"
        "    o.claim_detail = CASE WHEN expired THEN 'claim_expired' ELSE null END,\n"
        "    o.claimed_seq = $seq, o.claimed_at = datetime.realtime(), o.claim_owner = $owner,\n"
        "    o.claim_id = $claim_id, o.claim_open = true\n"
        "RETURN $claim_id AS claim_id"
    )
    claim_id = uuid.uuid4().hex
    rows = await driver.execute_query(
        cypher=cypher,
        parameters={
            "tenant": tenant,
            "label": label,
            "entity_id": entity_id,
            "pending_key": pending_key,
            "seq": seq,
            "owner": owner,
            "claim_id": claim_id,
            "lease_seconds": delivery_claim_lease_seconds(),
        },
        database=_database(domain_spec),
    )
    return claim_id if rows else None


async def _record_delivery_ordered(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    entity_id: str,
    pending_key: str,
    status: str,
    detail: str,
    wire_key: str | None,
    sent_outputs_digest: str | None,
    seq: int,
    claim_id: str,
) -> dict[str, Any] | None:
    """``record_delivery`` under ordering: settle our claim, then record the disposition as today.

    The claim is settled whenever it is still ours (``claim_id``), whether or not ``pending_key`` is
    still the active one: the send happened, and an unsettled claim would hold the newer sequence back until
    the lease ran out. The disposition is recorded only against our pending key and our claim (a claim taken
    over after the lease no longer records). Returns what decides the next send.
    """
    cypher = (
        "// ceg:inference:record_delivery\n"
        "MATCH " + _pattern("o", OBLIGATION_LABEL, _OBLIGATION_KEY) + "\n"
        "SET o._ceg_lock = true REMOVE o._ceg_lock\n"
        "SET o.last_sent_key = CASE WHEN $sent_outputs_digest IS NULL THEN o.last_sent_key ELSE $pending_key END,\n"
        "    o.last_sent_outputs_digest = coalesce($sent_outputs_digest, o.last_sent_outputs_digest)\n"
        "WITH o, coalesce(o.claim_id, '') = $claim_id AS ours\n"
        "SET o.settled_seq = CASE WHEN ours THEN $seq ELSE o.settled_seq END,\n"
        "    o.claim_open = CASE WHEN ours THEN false ELSE o.claim_open END\n"
        "WITH o, ours\n"
        "FOREACH (_ IN CASE WHEN ours AND o.pending_key = $pending_key THEN [1] ELSE [] END |\n"
        "  SET o.status = $status, o.last_detail = $detail, o.attempts = coalesce(o.attempts, 0) + 1,\n"
        "      o.wire_key = coalesce($wire_key, o.wire_key),\n"
        "      o.delivered_at = CASE WHEN $status = 'accepted' THEN datetime() ELSE o.delivered_at END,\n"
        "      o.accepted_key = CASE WHEN $status = 'accepted' THEN $pending_key ELSE o.accepted_key END,\n"
        "      o.accepted_findings_digest = CASE WHEN $status = 'accepted' THEN o.pending_findings_digest\n"
        "                                        ELSE o.accepted_findings_digest END)\n"
        "RETURN o.emit_seq AS emit_seq, o.settled_seq AS settled_seq, o.pending_key AS pending_key,\n"
        "       o.pending_outputs_json AS pending_outputs_json"
    )
    if retraction_enabled():
        cypher = _with_retraction_disposition(cypher, "      ")
    rows = await driver.execute_query(
        cypher=cypher,
        parameters={
            "tenant": tenant,
            "label": label,
            "entity_id": entity_id,
            "pending_key": pending_key,
            "status": status,
            "detail": detail,
            "wire_key": wire_key,
            "sent_outputs_digest": sent_outputs_digest,
            "seq": seq,
            "claim_id": claim_id,
        },
        database=_database(domain_spec),
    )
    found = [r for r in rows or [] if isinstance(r, Mapping)]
    return dict(found[0]) if found else None


async def record_delivery(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    entity_id: str,
    pending_key: str,
    status: str,
    detail: str,
    wire_key: str | None = None,
    sent_outputs_digest: str | None = None,
) -> None:
    """Record a disposition (and the wire key it used) only against its own pending key.

    ``sent_outputs_digest`` (chained key only, D31): the delivery left CEG, so the same statement records
    ``last_sent_key`` and ``last_sent_outputs_digest`` on the obligation, whether or not ``pending_key`` is
    still the active one: the send happened either way.
    """
    cypher = (
        "// ceg:inference:record_delivery\n"
        "MATCH "
        + _pattern("o", OBLIGATION_LABEL, _OBLIGATION_KEY)
        + "\n"
        + "SET o.last_sent_key = CASE WHEN $sent_outputs_digest IS NULL THEN o.last_sent_key ELSE $pending_key END,\n"
        "    o.last_sent_outputs_digest = coalesce($sent_outputs_digest, o.last_sent_outputs_digest)\n"
        "WITH o WHERE o.pending_key = $pending_key\n"
        "SET o.status = $status, o.last_detail = $detail, o.attempts = coalesce(o.attempts, 0) + 1,\n"
        "    o.wire_key = coalesce($wire_key, o.wire_key),\n"
        "    o.delivered_at = CASE WHEN $status = 'accepted' THEN datetime() ELSE o.delivered_at END,\n"
        "    o.accepted_key = CASE WHEN $status = 'accepted' THEN $pending_key ELSE o.accepted_key END,\n"
        "    o.accepted_findings_digest = CASE WHEN $status = 'accepted' THEN o.pending_findings_digest\n"
        "                                      ELSE o.accepted_findings_digest END"
    )
    if retraction_enabled():
        cypher = _with_retraction_disposition(cypher, "    ")
    await driver.execute_query(
        cypher=cypher,
        parameters={
            "tenant": tenant,
            "label": label,
            "entity_id": entity_id,
            "pending_key": pending_key,
            "status": status,
            "detail": detail,
            "wire_key": wire_key,
            "sent_outputs_digest": sent_outputs_digest,
        },
        database=_database(domain_spec),
    )


@dataclass
class PendingDelivery:
    entity_id: str
    pending_key: str
    outputs: list[dict[str, Any]]


@dataclass
class TriggerReport:
    evaluated: int = 0
    decisions: dict[str, int] = field(default_factory=dict)
    pending: list[PendingDelivery] = field(default_factory=list)
    skipped: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def count(self, decision: str) -> None:
        self.decisions[decision] = self.decisions.get(decision, 0) + 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "evaluated": self.evaluated,
            "decisions": dict(self.decisions),
            "pending": [p.pending_key for p in self.pending],
            "skipped": {k: list(v) for k, v in self.skipped.items()},
        }


def _accepted_assertions(prior: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """M2-L3: the findings the obligation's accepted emission asserted (stored at acceptance under the flag)."""
    raw = (prior or {}).get("accepted_outputs_json")
    if not raw or not (prior or {}).get("accepted_key"):
        return []
    try:
        outputs = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [dict(o) for o in outputs if isinstance(o, Mapping) and o.get("op", "assert") != RETRACT_OP]


def retractions(
    prior: Mapping[str, Any] | None, evaluation: Evaluation, props: Mapping[str, Any], rules: Sequence[str]
) -> list[dict[str, Any]]:
    """M2-L3 Half A (contract v1): the retract elements for accepted findings that lost all support.

    An accepted finding keeps its support while its rule runs and finds it again (any value: a new value is
    an assertion, never a retraction) or finds it already in the graph (EIE's write-back). It has lost it when
    its rule no longer runs (``rule_revision_changed``) or runs and finds nothing (``premise_superseded``, or
    ``rule_revision_changed`` when the rules changed too). A field the system of record now holds (stored
    provenance ``observed``) is observed data and is never retracted, and a finding never accepted is never
    retracted. Each element names the accepted emission's wire key.
    """
    accepted = _accepted_assertions(prior)
    if not accepted:
        return []
    found = {(f.rule_name, f.field_name) for f in evaluation.findings}
    echoed = {s.get("rule") for s in evaluation.skipped if s.get("reason") in _SUPPORTED_SKIP_REASONS}
    rules_changed = (prior or {}).get("rule_revision") != evaluation.rule_revision
    retracts_key = (prior or {}).get("accepted_wire_key") or (prior or {}).get("accepted_key")
    elements: list[dict[str, Any]] = []
    for output in accepted:
        rule, field_name = str(output.get("rule")), str(output.get("field"))
        if rule in rules and ((rule, field_name) in found or rule in echoed):
            continue
        if props.get(f"{field_name}{PROVENANCE_SUFFIX}") == PROVENANCE_OBSERVED:
            continue
        reason = RETRACT_RULE_REVISION_CHANGED if rule not in rules or rules_changed else RETRACT_PREMISE_SUPERSEDED
        elements.append(
            {
                "entity_id": evaluation.entity_id,
                "field": field_name,
                "rule": rule,
                "op": RETRACT_OP,
                "value": None,
                "retracts_key": retracts_key,
                "reason": reason,
                "confidence": 1.0,
                "provenance": "inference",
            }
        )
    return canonical_outputs(elements)


def _evaluation_row(
    *,
    tenant: str,
    ref_prefix: str,
    entity_id: str,
    prior: dict[str, Any],
    evaluation: Evaluation,
    decision: str,
    retracting: Sequence[Mapping[str, Any]] = (),
) -> tuple[dict[str, Any], PendingDelivery | None]:
    """The compare-and-set row for one decided entity, plus its delivery when it emits (or retracts)."""
    from engine.gate_egress import build_inference_outputs

    row: dict[str, Any] = {
        "entity_id": entity_id,
        "prior_evidence_revision": prior.get("evidence_revision"),
        "prior_rule_revision": prior.get("rule_revision"),
        "prior_accepted_findings_digest": prior.get("accepted_findings_digest"),
        "evidence_revision": evaluation.evidence_revision,
        "rule_revision": evaluation.rule_revision,
        "decision": decision,
        "findings_digest": evaluation.findings_digest,
        "pending_key": None,
        "outputs_json": None,
        "chain_checked": False,
        "prior_pending_key": None,
        "prior_last_sent_key": None,
    }
    if decision not in (DECISION_EMIT, DECISION_RETRACT):
        return row, None
    entity_ref = f"{ref_prefix}:{entity_id}"
    content_keyed = settings.graph_inference_content_key_enabled
    provenance = (
        f"ceg:graph:{entity_ref}/rules@{evaluation.rule_revision[:16]}"
        if content_keyed
        else f"ceg:graph:{entity_ref}@{evaluation.evidence_revision[:16]}/rules@{evaluation.rule_revision[:16]}"
    )
    outputs = [
        {**output, "provenance": provenance} for output in build_inference_outputs(entity_id, evaluation.findings)
    ]
    outputs.extend(dict(element) for element in retracting)  # M2-L3: as contract v1 shapes them
    if content_keyed:
        outputs = canonical_outputs(outputs)
        key = chained_content_key(tenant, entity_ref, outputs, prior)
        row["chain_checked"] = True
        row["prior_pending_key"] = prior.get("pending_key")
        row["prior_last_sent_key"] = prior.get("last_sent_key")
    else:
        key = obligation_key(tenant, entity_ref, evaluation)
    row["pending_key"] = key
    row["outputs_json"] = json.dumps(outputs, sort_keys=True, default=str)
    return row, PendingDelivery(entity_id=entity_id, pending_key=key, outputs=outputs)


def _trigger_inputs(domain_spec: Any, ids: Sequence[Any], rules: Sequence[str] | None) -> tuple[list[str], list[str]]:
    """Authorized rules to run, and the bounded distinct non-empty entity ids."""
    allowed = authorized_rules(domain_spec)
    to_run = list(allowed) if rules is None else [r for r in rules if r in allowed]
    unique_ids = list(dict.fromkeys(str(i) for i in ids if i is not None and str(i) != ""))[:MAX_TRIGGER_ENTITIES]
    return to_run, unique_ids


def _reconcile_written(report: TriggerReport, rows: list[dict[str, Any]], written: set[str]) -> TriggerReport:
    """Rows the compare-and-set did not write lost to a concurrent evaluation."""
    for row in rows:
        if row["entity_id"] not in written:
            report.decisions[row["decision"]] -= 1
            report.count(DECISION_SUPERSEDED)
    report.decisions = {k: v for k, v in report.decisions.items() if v}
    report.pending = [p for p in report.pending if p.entity_id in written]
    return report


def _count_stages(tenant: str, group: str, counts: Mapping[str, int]) -> None:
    """M2-L6: add to the tenant's in-process stage counters; nothing at all while the flag is off."""
    if not settings.graph_inference_stage_counters_enabled:
        return
    from engine.state import get_state

    get_state().count_inference_stages(tenant, group, counts)


def _evaluate_one_entity(
    report: TriggerReport,
    *,
    tenant: str,
    domain_spec: Any,
    entity_id: Any,
    props: Any,
    prior: Any,
    rules: Sequence[str],
    ref_prefix: str,
) -> dict[str, Any] | None:
    """Evaluate one entity into a persistable row, or None when nothing is written."""
    if props is None:
        report.count(DECISION_NOT_FOUND)
        return None
    report.evaluated += 1
    evaluation = evaluate_entity(tenant=tenant, domain_spec=domain_spec, entity_id=entity_id, props=props, rules=rules)
    if evaluation.skipped:
        report.skipped[entity_id] = evaluation.skipped
    decision = decide(prior, evaluation)
    retracting: list[dict[str, Any]] = []
    if retraction_enabled() and decision in (DECISION_NO_FINDINGS, DECISION_EMIT):
        # M2-L3 Half A: an accepted finding that lost all support goes out as a retract element.
        retracting = retractions(prior, evaluation, props, rules)
        if retracting and decision == DECISION_NO_FINDINGS:
            decision = DECISION_RETRACT
    report.count(decision)
    if decision == DECISION_UNCHANGED:
        return None
    row, pending = _evaluation_row(
        tenant=tenant,
        ref_prefix=ref_prefix,
        entity_id=entity_id,
        prior=prior or {},
        evaluation=evaluation,
        decision=decision,
        retracting=retracting,
    )
    if pending is not None:
        report.pending.append(pending)
    return row


async def evaluate_and_record(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    id_property: str,
    ids: Sequence[Any],
    rules: Sequence[str] | None = None,
) -> TriggerReport:
    """Read, evaluate, decide and persist. Sends nothing.

    ``rules`` None means every rule the domain authorizes; an explicit list must
    be a subset (the caller validates) and ``[]`` runs none.
    """
    to_run, unique_ids = _trigger_inputs(domain_spec, ids, rules)
    report = TriggerReport()
    if not unique_ids or not to_run:
        return report
    if not await obligation_constraint_present(driver, domain_spec):
        logger.warning("graph inference: obligation constraint missing; run admin init_schema")
        report.decisions[DECISION_NO_CONSTRAINT] = len(unique_ids)
        _count_stages(tenant, "decisions", report.decisions)
        return report

    entities = await read_entities(
        driver, domain_spec, tenant=tenant, label=label, id_property=id_property, ids=unique_ids
    )
    priors = await read_obligations(driver, domain_spec, tenant=tenant, label=label, ids=list(entities))
    entity_ref_prefix = sanitize_label(label)
    rows: list[dict[str, Any]] = []
    for entity_id in unique_ids:
        row = _evaluate_one_entity(
            report,
            tenant=tenant,
            domain_spec=domain_spec,
            entity_id=entity_id,
            props=entities.get(entity_id),
            prior=priors.get(entity_id),
            rules=to_run,
            ref_prefix=entity_ref_prefix,
        )
        if row is not None:
            rows.append(row)
    written = await record_evaluations(driver, domain_spec, tenant=tenant, label=label, rows=rows)
    reconciled = _reconcile_written(report, rows, written)
    _count_stages(tenant, "decisions", reconciled.decisions)
    return reconciled


async def deliver(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    pending: PendingDelivery,
    wire_key: str | None = None,
    watch_deferred: bool = True,
) -> dict[str, Any]:
    """One delivery attempt; the disposition is recorded, never assumed.

    ``watch_deferred`` (ordering on): a refused claim starts a watcher that retries the obligation once the
    claim is released or its lease may have expired, so a holder that never settles strands nothing.
    """
    from engine.gate_egress import classify_intake_ack, emit_graph_inference_result

    current = (await read_obligations(driver, domain_spec, tenant=tenant, label=label, ids=[pending.entity_id])).get(
        pending.entity_id
    )
    if current is None or current.get("pending_key") != pending.pending_key:
        # Superseded or retired: the graph no longer supports this finding.
        return {
            "status": "skipped",
            "error": "superseded",
            "idempotency_key": pending.pending_key,
            "sent_outputs": 0,
            "delivery_status": "superseded",
            "delivery_detail": "pending_key is no longer the active obligation",
        }
    ordered = delivery_ordering_enabled()
    seq = int(current.get("emit_seq") or 0)
    claim_id = None
    if ordered:
        claim_id = await claim_send(
            driver,
            domain_spec,
            tenant=tenant,
            label=label,
            entity_id=pending.entity_id,
            pending_key=pending.pending_key,
            seq=seq,
            owner=_claim_owner(),
        )
    if ordered and claim_id is None:
        # Another claim is open, a newer emission exists, or the obligation is no longer to be sent: nothing is
        # sent. The settle of the open claim schedules the newest emission; the watcher covers a holder that
        # never settles (crash, cancellation, an unrecorded disposition) by retrying past the lease.
        if watch_deferred:
            _watch_deferred(driver, domain_spec, tenant=tenant, label=label, entity_id=pending.entity_id)
        return {
            "status": "skipped",
            "error": DELIVERY_STATUS_DEFERRED,
            "idempotency_key": pending.pending_key,
            "sent_outputs": 0,
            "delivery_status": DELIVERY_STATUS_DEFERRED,
            "delivery_detail": "another send for this obligation is unsettled, or a newer emission exists",
        }
    dispatch = await emit_graph_inference_result(
        tenant=tenant,
        entity_id=pending.entity_id,
        results=pending.outputs,
        idempotency_key=wire_key or pending.pending_key,
    )
    status, detail = classify_intake_ack(dispatch)
    _count_stages(tenant, "dispositions", {status: 1})
    # D31: anything but "not configured" / "skipped" may have left CEG, so it is recorded as sent.
    sent = settings.graph_inference_content_key_enabled and status not in (STATUS_BLOCKED, "skipped")
    await _record_delivery_disposition(
        driver,
        domain_spec,
        tenant=tenant,
        label=label,
        pending=pending,
        ordered=ordered,
        claim_id=claim_id,
        seq=seq,
        status=status,
        detail=detail,
        wire_key=wire_key,
        sent=sent,
    )
    return {**dispatch, "delivery_status": status, "delivery_detail": detail}


async def _record_delivery_disposition(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    pending: PendingDelivery,
    ordered: bool,
    claim_id: Any,
    seq: int,
    status: str,
    detail: str,
    wire_key: str | None,
    sent: bool,
) -> None:
    """Persist the delivery disposition; a record failure leaves the obligation pending."""
    try:
        if ordered and claim_id is not None:
            after = await _record_delivery_ordered(
                driver,
                domain_spec,
                tenant=tenant,
                label=label,
                entity_id=pending.entity_id,
                pending_key=pending.pending_key,
                status=status,
                detail=detail,
                wire_key=wire_key or pending.pending_key,
                sent_outputs_digest=outputs_digest(pending.outputs) if sent else None,
                seq=seq,
                claim_id=claim_id,
            )
            _schedule_newest(driver, domain_spec, tenant=tenant, label=label, entity_id=pending.entity_id, after=after)
        else:
            await record_delivery(
                driver,
                domain_spec,
                tenant=tenant,
                label=label,
                entity_id=pending.entity_id,
                pending_key=pending.pending_key,
                status=status,
                detail=detail,
                wire_key=wire_key or pending.pending_key,
                sent_outputs_digest=outputs_digest(pending.outputs) if sent else None,
            )
    # broad-except retained (#642): sent delivery; any record failure leaves it pending for a deduped retry
    except Exception:
        # Sent but unrecorded: stays pending; a same-key retry is deduped.
        logger.warning("graph inference: delivery disposition not recorded for %s", pending.pending_key, exc_info=True)


def _watch_deferred(driver: Any, domain_spec: Any, *, tenant: str, label: str, entity_id: str) -> None:
    """Start ``_watch_deferred_until_sent`` as a tracked in-flight task (drained like a delivery)."""
    from engine.state import get_state

    inflight = get_state().inference_deliveries
    if len(inflight) >= MAX_INFLIGHT_DELIVERIES:
        logger.warning("graph inference: in-flight bound reached; deferred %s is not watched", entity_id)
        return
    task = asyncio.get_running_loop().create_task(
        _watch_deferred_until_sent(driver, domain_spec, tenant=tenant, label=label, entity_id=entity_id)
    )
    inflight.add(task)
    task.add_done_callback(inflight.discard)


async def _watch_deferred_until_sent(driver: Any, domain_spec: Any, *, tenant: str, label: str, entity_id: str) -> None:
    """Retry a deferred obligation until it is sent, settled elsewhere, or no longer to be sent.

    Polls the stored obligation once a second. It retries (through ``retry_pending``, whose status check never
    resends an accepted or partial obligation) as soon as no claim is open, and, while one is, from the
    moment the lease may have expired, when the claim statement itself takes the stale claim over. Gives up
    after ``watch_max_polls()`` (twice the lease): the obligation then stays pending, as a failed send does today.
    """
    lease = delivery_claim_lease_seconds()
    for poll in range(watch_max_polls()):
        await asyncio.sleep(WATCH_POLL_SECONDS)
        current = (await read_obligations(driver, domain_spec, tenant=tenant, label=label, ids=[entity_id])).get(
            entity_id
        )
        if current is None or current.get("status") not in _TO_BE_SENT:
            return
        if current.get("claim_open") and poll < lease:
            continue
        result = await retry_pending(
            driver, domain_spec, tenant=tenant, label=label, entity_id=entity_id, watch_deferred=False
        )
        if result is None or result.get("delivery_status") != DELIVERY_STATUS_DEFERRED:
            return
    logger.warning("graph inference: deferred %s still unsent after %d polls; it stays pending", entity_id, poll + 1)


def _schedule_newest(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, entity_id: str, after: Mapping[str, Any] | None
) -> None:
    """After a settle: schedule the newest pending emission if one is newer than what was settled."""
    if not after or not after.get("pending_key") or not after.get("pending_outputs_json"):
        return
    if int(after.get("emit_seq") or 0) <= int(after.get("settled_seq") or 0):
        return
    newest = PendingDelivery(
        entity_id=entity_id,
        pending_key=str(after["pending_key"]),
        outputs=list(json.loads(after["pending_outputs_json"])),
    )
    schedule_deliveries(driver, domain_spec, tenant=tenant, label=label, report=TriggerReport(pending=[newest]))


def schedule_deliveries(driver: Any, domain_spec: Any, *, tenant: str, label: str, report: TriggerReport) -> int:
    """Schedule deliveries, never awaited inside the ``sync`` that caused them.

    Returns how many were scheduled; any beyond the in-flight bound stay pending.
    """
    from engine.state import get_state

    inflight = get_state().inference_deliveries
    scheduled = 0
    for pending in report.pending:
        if len(inflight) >= MAX_INFLIGHT_DELIVERIES:
            logger.warning("graph inference: in-flight bound reached; %s stays pending", pending.pending_key)
            continue
        task = asyncio.get_running_loop().create_task(
            deliver(driver, domain_spec, tenant=tenant, label=label, pending=pending)
        )
        inflight.add(task)
        task.add_done_callback(inflight.discard)
        scheduled += 1
    return scheduled


async def drain_inflight() -> None:
    """Await every scheduled delivery (tests and orderly shutdown)."""
    from engine.state import get_state

    inflight = get_state().inference_deliveries
    while inflight:
        await asyncio.gather(*list(inflight), return_exceptions=True)


async def retry_pending(
    driver: Any, domain_spec: Any, *, tenant: str, label: str, entity_id: str, watch_deferred: bool = True
) -> dict[str, Any] | None:
    """Re-deliver a not-accepted obligation under its key (Gate/EIE dedup it); after a
    zero-intake ack, which Gate cached as success, a derived key reaches EIE."""
    priors = await read_obligations(driver, domain_spec, tenant=tenant, label=label, ids=[entity_id])
    prior = priors.get(entity_id)
    if prior is None or prior.get("status") not in (STATUS_PENDING, STATUS_BLOCKED, STATUS_UNCONFIRMED):
        return None
    key = prior.get("pending_key")
    outputs_json = prior.get("pending_outputs_json")
    if not key or not outputs_json:
        return None
    outputs = json.loads(outputs_json)
    # Rotate (attempt-derived, stable) only after a confirmed zero intake; else reuse.
    zero_intake = str(prior.get("last_detail") or "").startswith("targets_queued=0")
    return await deliver(
        driver,
        domain_spec,
        tenant=tenant,
        label=label,
        pending=PendingDelivery(entity_id=entity_id, pending_key=str(key), outputs=list(outputs)),
        wire_key=f"{key}:zero-intake-retry:{prior.get('attempts', 0)}" if zero_intake else prior.get("wire_key"),
        watch_deferred=watch_deferred,
    )
