"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [feedback]
tags: [feedback, signal-weights, governance]
owner: engine-team
status: active
--- /L9_META ---

Approved admission of a recorded weight candidate, and its revert (WP5).

A recalculation records one unapplied ``DimensionWeightChange`` per dimension
(``engine/feedback/signal_weights.py``; operator decision ``candidate_only`` of
2026-11-30). Behind ``learned_weight_admission_enabled`` (default off) the admin
subaction ``apply_weight_proposal`` can admit such a candidate into
``DimensionWeight.weight``, and write the recorded prior back later. Rules
(``docs/FEATURE_GATES.md`` §34):

* a candidate row is only read; an admission or a revert is a NEW applied row;
* only ``evidence_status == "value_lift"`` is admissible;
* the stored weight is read after the lock and must equal the weight the
  candidate was computed against; the writing statement checks it again;
* one stored weight per dimension and one admission and one revert per
  candidate and dimension, each enforced by a uniqueness constraint, so a
  replay or a concurrent caller writes nothing, with or without a stored weight;
* every weight written is finite and inside the spec's
  ``[min_weight, max_weight]``;
* a request is all or nothing: one refused dimension refuses the request, and
  the reply names every dimension with its verdict.

``approver`` and ``reason`` are recorded statements of the caller. They are not
an authenticated identity: the caller is whoever holds ``admin:write``.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from neo4j.exceptions import ClientError, ConstraintError, DatabaseError

from engine.config.schema import DomainSpec
from engine.feedback.signal_weights import (
    ADMISSION_CHANGE_CYPHER,
    ADMISSION_CONSTRAINTS,
    ADMISSION_CONSTRAINTS_PRESENT_CYPHER,
    ADMISSION_LOCK_CYPHER,
    ADMISSION_STATE_CYPHER,
    DIMENSION_WEIGHT_IDENTITY_CONSTRAINT,
    DUPLICATE_DIMENSION_WEIGHTS_CYPHER,
    RECALCULATION_RECORDS_CYPHER,
)
from engine.graph.driver import ExpectedWriteOutcome, GraphDriver
from engine.utils.security import sanitize_label

logger = logging.getLogger(__name__)

KIND_ADMISSION = "admission"
KIND_REVERT = "revert"
ADMISSIBLE_EVIDENCE_STATUS = "value_lift"
REVERT_METHOD = "revert/v1"

MAX_RECALCULATION_ID_LENGTH = 128
MAX_APPROVER_LENGTH = 128
MAX_REASON_LENGTH = 1024
MAX_DIMENSIONS = 256

LEGACY_KEYS = ("current_weights", "proposed_weights")
ADMISSION_KEY = "recalculation_id"
REVERT_KEY = "revert_recalculation_id"

# A write that loses a key race rolls back and is judged again from what the
# winner committed. Under the constraints it cannot lose twice; the bound is a backstop.
WRITE_ATTEMPTS = 3

# What each admission constraint is once it exists: a node uniqueness constraint
# on (label, properties). An "already exists" answer to its CREATE is taken for
# success only when SHOW CONSTRAINTS returns exactly this under its name.
EXPECTED_CONSTRAINTS: dict[str, tuple[str, tuple[str, ...]]] = {
    DIMENSION_WEIGHT_IDENTITY_CONSTRAINT: ("DimensionWeight", ("tenant", "dimension")),
    "ceg_weight_admission_key": ("DimensionWeightChange", ("admission_key",)),
}
# "UNIQUENESS" is the type SHOW CONSTRAINTS reports on Neo4j 5; later releases spell it out.
_UNIQUENESS_TYPES = frozenset({"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"})

# The server's answers to CREATE CONSTRAINT ... IF NOT EXISTS when a constraint, or an
# index, of that name or schema is already there (Status.Schema, Neo4j 5.18.1). Concurrent
# first callers can draw one: a peer created the constraint, or a peer's creation failed
# and the server left its index behind (observed: IndexWithNameAlreadyExists). Any other
# code is a refusal as before.
ALREADY_EXISTS_CODES = frozenset(
    {
        "Neo.ClientError.Schema.ConstraintAlreadyExists",
        "Neo.ClientError.Schema.ConstraintWithNameAlreadyExists",
        "Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists",
        "Neo.ClientError.Schema.IndexAlreadyExists",
        "Neo.ClientError.Schema.IndexWithNameAlreadyExists",
    }
)
CONSTRAINT_BY_NAME_CYPHER = (
    "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties WHERE name = $name "
    "RETURN name, type, entityType, labelsOrTypes, properties"
)
# An index of the constraint's name that no constraint owns: a creation in flight, or its leftover.
UNOWNED_INDEX_CYPHER = (
    "SHOW INDEXES YIELD name, state, owningConstraint WHERE name = $name AND owningConstraint IS NULL "
    "RETURN name, state"
)
# A creation in flight shows its index before its constraint, so an index without a
# constraint is judged a leftover only after SETTLE_POLLS reads, SETTLE_INTERVAL_SECONDS apart.
SETTLE_POLLS = 12
SETTLE_INTERVAL_SECONDS = 0.25
# A constraint whose leftovers a peer removed is created again, this many attempts in all.
CREATE_ATTEMPTS = 3

WEIGHT_ADMISSION_DISABLED_MESSAGE = (
    "Learned weight admission is disabled. apply_weight_proposal admits or reverts a recorded "
    "candidate only with LEARNED_WEIGHT_ADMISSION_ENABLED=True; nothing was written."
)

SIGNAL_WEIGHTS_DISABLED_MESSAGE = (
    "Signal weight learning is disabled for this domain pack (feedbackloop.signal_weights.enabled: false): "
    "the scorer loads no learned weight, so none is admitted; nothing was written."
)

# Verdicts that write, or need no write, and so never refuse a request.
VERDICT_ADMITTED = "admitted"
VERDICT_ALREADY_ADMITTED = "already_admitted"
VERDICT_ADMISSIBLE = "admissible"
VERDICT_REVERTED = "reverted"
VERDICT_ALREADY_REVERTED = "already_reverted"
VERDICT_REVERTIBLE = "revertible"
_NON_BLOCKING = frozenset(
    {
        VERDICT_ADMITTED,
        VERDICT_ALREADY_ADMITTED,
        VERDICT_ADMISSIBLE,
        VERDICT_REVERTED,
        VERDICT_ALREADY_REVERTED,
        VERDICT_REVERTIBLE,
    }
)
# kind -> (written by this call, would be written had no other dimension refused, written earlier)
_KIND_VERDICTS = {
    KIND_ADMISSION: (VERDICT_ADMITTED, VERDICT_ADMISSIBLE, VERDICT_ALREADY_ADMITTED),
    KIND_REVERT: (VERDICT_REVERTED, VERDICT_REVERTIBLE, VERDICT_ALREADY_REVERTED),
}
# kind -> reply status (written, nothing to write, refused)
_KIND_STATUSES = {
    KIND_ADMISSION: ("weights_admitted", "weights_already_admitted", "weight_admission_refused"),
    KIND_REVERT: ("weights_reverted", "weights_already_reverted", "weight_revert_refused"),
}

Verdict = dict[str, Any]
DimensionState = dict[str, Any]
Decision = Callable[[dict[str, DimensionState]], tuple[list[Verdict], list[dict[str, Any]]]]


class WeightAdmissionRequestError(ValueError):
    """A request that cannot be judged: malformed, or naming no record of the tenant."""


class WeightAdmissionStoreError(RuntimeError):
    """The store cannot give the guarantees an admission needs; nothing was written."""


class _ChangeNotWritten(ExpectedWriteOutcome):
    """Raised inside the write transaction to roll it back; carries every dimension's verdict."""

    def __init__(self, verdicts: list[Verdict]) -> None:
        super().__init__("weight change not written")
        self.verdicts = verdicts


@dataclass(frozen=True)
class WeightAdmissionRequest:
    """A validated admission or revert request."""

    kind: str
    recalculation_id: str
    dimensions: tuple[str, ...] | None
    approver: str
    reason: str


@dataclass(frozen=True)
class _Plan:
    """What one write transaction needs: the scope, who approved it, and how to judge the stored state."""

    kind: str
    tenant: str
    recalculation_id: str
    dimensions: list[str]
    change_id: str
    approver: str
    reason: str
    decide: Decision


# ── Request ─────────────────────────────────────────────────────────────────


def request_form(payload: dict[str, Any]) -> str | None:
    """Which form ``payload`` is: ``admission``, ``revert``, or None for the non-persisting weights form.

    A recorded candidate and caller-supplied weights never mix: the computed
    form never persists, and a persisting form takes its weight from the record.
    Without a recalculation key the payload is the weights form, as before
    (other keys are ignored there, as they always were).
    """
    legacy = [key for key in LEGACY_KEYS if key in payload]
    recorded = [key for key in (ADMISSION_KEY, REVERT_KEY) if key in payload]
    if legacy and recorded:
        msg = (
            f"apply_weight_proposal takes either {list(LEGACY_KEYS)} (computed, never persisted) or a recorded "
            f"candidate ({ADMISSION_KEY!r} or {REVERT_KEY!r} with 'approver' and 'reason'), not both: "
            f"got {legacy + recorded}"
        )
        raise WeightAdmissionRequestError(msg)
    if len(recorded) > 1:
        msg = f"apply_weight_proposal takes {ADMISSION_KEY!r} or {REVERT_KEY!r}, not both"
        raise WeightAdmissionRequestError(msg)
    if not recorded:
        return None
    return KIND_ADMISSION if recorded[0] == ADMISSION_KEY else KIND_REVERT


def _bounded_text(payload: dict[str, Any], key: str, limit: int) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        msg = f"apply_weight_proposal requires {key!r} as a non-empty string"
        raise WeightAdmissionRequestError(msg)
    text = value.strip()
    if len(text) > limit:
        msg = f"apply_weight_proposal {key!r} exceeds {limit} characters"
        raise WeightAdmissionRequestError(msg)
    return text


def _requested_dimensions(payload: dict[str, Any]) -> tuple[str, ...] | None:
    raw = payload.get("dimensions")
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw or len(raw) > MAX_DIMENSIONS:
        msg = f"apply_weight_proposal 'dimensions' must be a list of 1 to {MAX_DIMENSIONS} dimension names"
        raise WeightAdmissionRequestError(msg)
    names: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            msg = "apply_weight_proposal 'dimensions' must hold dimension names (strings)"
            raise WeightAdmissionRequestError(msg)
        try:
            names.append(sanitize_label(item))
        except ValueError as exc:
            msg = f"apply_weight_proposal 'dimensions' holds an invalid dimension name: {exc}"
            raise WeightAdmissionRequestError(msg) from exc
    if len(set(names)) != len(names):
        msg = "apply_weight_proposal 'dimensions' names a dimension twice"
        raise WeightAdmissionRequestError(msg)
    return tuple(sorted(names))


def parse_request(payload: dict[str, Any], kind: str) -> WeightAdmissionRequest:
    """Validate an admission or revert payload (``kind`` from ``request_form``)."""
    id_key = ADMISSION_KEY if kind == KIND_ADMISSION else REVERT_KEY
    return WeightAdmissionRequest(
        kind=kind,
        recalculation_id=_bounded_text(payload, id_key, MAX_RECALCULATION_ID_LENGTH),
        dimensions=_requested_dimensions(payload),
        approver=_bounded_text(payload, "approver", MAX_APPROVER_LENGTH),
        reason=_bounded_text(payload, "reason", MAX_REASON_LENGTH),
    )


# ── Judging ─────────────────────────────────────────────────────────────────


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _same_weight(stored: Any, expected: Any) -> bool:
    """Whether the stored weight is the expected one; nothing stored equals only nothing expected."""
    if stored is None or expected is None:
        return stored is None and expected is None
    left, right = _finite_number(stored), _finite_number(expected)
    return left is not None and right is not None and left == right


def _reportable(value: Any) -> Any:
    """A weight as a reply can carry it: a finite number, None, or the text of anything else."""
    if value is None:
        return None
    number = _finite_number(value)
    return number if number is not None else repr(value)


def _bounds_refusal(value: Any, spec: DomainSpec) -> Verdict | None:
    """Why ``value`` may not be written as a weight, or None when it may."""
    weights = spec.feedbackloop.signal_weights
    number = _finite_number(value)
    if number is None:
        return {"verdict": "weight_not_finite", "weight": _reportable(value)}
    if not weights.min_weight <= number <= weights.max_weight:
        return {
            "verdict": "weight_out_of_bounds",
            "weight": number,
            "min_weight": weights.min_weight,
            "max_weight": weights.max_weight,
        }
    return None


def _admission_key(tenant: str, recalculation_id: str, dimension: str, kind: str) -> str:
    return f"{tenant}|{recalculation_id}|{dimension}|{kind}"


def _change_of(state: DimensionState, kind: str) -> dict[str, Any] | None:
    return next((change for change in state.get("changes") or [] if change.get("change_kind") == kind), None)


def _stored_weight(state: DimensionState) -> tuple[bool, Any]:
    """(ambiguous, weight): more than one stored node is ambiguous; no node or no weight is None."""
    weights = state.get("stored_weights") or []
    return int(state.get("stored_nodes") or 0) > 1, (weights[0] if weights else None)


def _superseded(state: DimensionState, admitted: dict[str, Any]) -> bool:
    """Whether a change was applied to the dimension after this admission (equal value or not)."""
    latest = state.get("latest_applied")
    return latest is not None and latest.get("change_id") != admitted.get("change_id")


def _prior_change(change: dict[str, Any], *, when: str) -> Verdict:
    return {"change_id": change.get("change_id"), "approver": change.get("approver"), when: change.get("recorded_at")}


def _candidate_refusal(dimension: str, rows: list[dict[str, Any]], spec: DomainSpec) -> Verdict | None:
    """Why this dimension's candidate can never be admitted, judged from the recorded row alone."""
    if not rows:
        return {"verdict": "not_in_recalculation"}
    if len(rows) > 1:
        return {"verdict": "candidate_ambiguous", "records": len(rows)}
    record = rows[0]
    if record.get("applied") is not False:
        # Written by an approved automatic recalculation: there is nothing left to admit.
        return {"verdict": "candidate_already_applied"}
    status = record.get("evidence_status")
    if status is None:
        # Recorded under the presence rule: it says the dimension was recorded, not that it predicts.
        return {"verdict": "no_evidence"}
    if status != ADMISSIBLE_EVIDENCE_STATUS:
        return {"verdict": "evidence_not_value_lift", "evidence_status": status}
    if dimension not in {dim.name for dim in spec.scoring.dimensions}:
        return {"verdict": "dimension_not_in_spec"}
    return _bounds_refusal(record.get("new_weight"), spec)


def _admission_row(tenant: str, recalculation_id: str, dimension: str, record: dict[str, Any]) -> dict[str, Any]:
    weight = float(record["new_weight"])
    return {
        "dimension": dimension,
        "weight": weight,
        "expected_weight": record.get("prior_weight"),
        "confidence": record.get("confidence"),
        "ci_width": record.get("ci_width"),
        "lift": record.get("lift"),
        "sample_size": record.get("sample_size"),
        "outcome_count": record.get("outcome_count"),
        "win_count": record.get("win_count"),
        "method": record.get("method"),
        "admission_key": _admission_key(tenant, recalculation_id, dimension, KIND_ADMISSION),
        "reverts_change_id": None,
        # The legacy per-dimension copy, as the applied recalculation writes it.
        "dimension_property": {f"{sanitize_label(dimension)}_weight": weight},
    }


def _settle(
    kind: str, verdicts: list[Verdict], rows: list[dict[str, Any]]
) -> tuple[list[Verdict], list[dict[str, Any]]]:
    """All or nothing: with one refusal nothing is written and the writable dimensions say so."""
    written, writable, _ = _KIND_VERDICTS[kind]
    if all(verdict["verdict"] in _NON_BLOCKING for verdict in verdicts):
        return verdicts, rows
    held = [{**v, "verdict": writable} if v["verdict"] == written else v for v in verdicts]
    return held, []


def _admission_decision(
    tenant: str, recalculation_id: str, candidates: dict[str, dict[str, Any]], refused: dict[str, Verdict]
) -> Decision:
    """Judge each dimension against the stored state: reverted, admitted already, ambiguous, stale, or writable."""

    def decide(state: dict[str, DimensionState]) -> tuple[list[Verdict], list[dict[str, Any]]]:
        verdicts: list[Verdict] = []
        rows: list[dict[str, Any]] = []
        for dimension in sorted({*candidates, *refused}):
            if dimension in refused:
                verdicts.append({"dimension": dimension, **refused[dimension]})
                continue
            record = candidates[dimension]
            current = state.get(dimension, {})
            reverted, admitted = _change_of(current, KIND_REVERT), _change_of(current, KIND_ADMISSION)
            ambiguous, stored = _stored_weight(current)
            verdict: Verdict
            if reverted is not None:
                # Admitted once and reverted: this candidate is closed. A new recalculation is needed.
                verdict = {"verdict": "admission_reverted", **_prior_change(reverted, when="reverted_at")}
            elif admitted is not None:
                verdict = {
                    "verdict": VERDICT_ALREADY_ADMITTED,
                    **_prior_change(admitted, when="admitted_at"),
                    "new_weight": _reportable(admitted.get("new_weight")),
                }
            elif ambiguous:
                verdict = {"verdict": "stored_weight_ambiguous", "stored_nodes": current.get("stored_nodes")}
            elif not _same_weight(stored, record.get("prior_weight")):
                # Computed against a weight that is no longer the stored one: never re-based.
                verdict = {
                    "verdict": "stale",
                    "stored_weight": _reportable(stored),
                    "candidate_prior_weight": _reportable(record.get("prior_weight")),
                }
            else:
                row = _admission_row(tenant, recalculation_id, dimension, record)
                rows.append(row)
                verdict = {
                    "verdict": VERDICT_ADMITTED,
                    "prior_weight": _reportable(stored),
                    "new_weight": row["weight"],
                }
            verdicts.append({"dimension": dimension, **verdict})
        return _settle(KIND_ADMISSION, verdicts, rows)

    return decide


def _revert_decision(
    tenant: str, recalculation_id: str, dimensions: list[str], spec: DomainSpec, refused: dict[str, Verdict]
) -> Decision:
    """Judge each dimension's revert: reverted already, never admitted, changed since, or writable."""

    def decide(state: dict[str, DimensionState]) -> tuple[list[Verdict], list[dict[str, Any]]]:
        verdicts: list[Verdict] = []
        rows: list[dict[str, Any]] = []
        for dimension in dimensions:
            if dimension in refused:
                verdicts.append({"dimension": dimension, **refused[dimension]})
                continue
            current = state.get(dimension, {})
            reverted, admitted = _change_of(current, KIND_REVERT), _change_of(current, KIND_ADMISSION)
            ambiguous, stored = _stored_weight(current)
            verdict: Verdict
            if reverted is not None:
                verdict = {"verdict": VERDICT_ALREADY_REVERTED, **_prior_change(reverted, when="reverted_at")}
            elif admitted is None:
                verdict = {"verdict": "not_admitted"}
            elif ambiguous:
                verdict = {"verdict": "stored_weight_ambiguous", "stored_nodes": current.get("stored_nodes")}
            elif not _same_weight(stored, admitted.get("new_weight")) or _superseded(current, admitted):
                # Something else changed the weight since, or applied a later change that left
                # the same value: reverting would discard it.
                verdict = {
                    "verdict": "weight_changed_since_admission",
                    "stored_weight": _reportable(stored),
                    "admitted_weight": _reportable(admitted.get("new_weight")),
                    "later_change_applied": _superseded(current, admitted),
                }
            else:
                restored = admitted.get("prior_weight")
                # Nothing was stored before the admission: the weight is removed again, not set.
                refusal = None if restored is None else _bounds_refusal(restored, spec)
                if refusal is not None:
                    verdict = refusal
                else:
                    weight = None if restored is None else float(restored)
                    rows.append(
                        {
                            "dimension": dimension,
                            "weight": weight,
                            "expected_weight": admitted.get("new_weight"),
                            "confidence": admitted.get("prior_confidence"),
                            "ci_width": admitted.get("prior_ci_width"),
                            "lift": None,
                            "sample_size": None,
                            "outcome_count": None,
                            "win_count": None,
                            "method": REVERT_METHOD,
                            "admission_key": _admission_key(tenant, recalculation_id, dimension, KIND_REVERT),
                            "reverts_change_id": admitted.get("change_id"),
                            "dimension_property": {f"{sanitize_label(dimension)}_weight": weight},
                        }
                    )
                    verdict = {
                        "verdict": VERDICT_REVERTED,
                        "reverts_change_id": admitted.get("change_id"),
                        "prior_weight": _reportable(stored),
                        "new_weight": weight,
                    }
            verdicts.append({"dimension": dimension, **verdict})
        return _settle(KIND_REVERT, verdicts, rows)

    return decide


# ── Store ───────────────────────────────────────────────────────────────────


async def _change_transaction(tx: Any, plan: _Plan) -> list[Verdict]:
    """Managed write transaction: lock, read the stored state, judge, write. Commits only when it writes."""
    scope = {"tenant": plan.tenant, "recalculation_id": plan.recalculation_id}
    lock_rows = [{"dimension": dimension} for dimension in plan.dimensions]
    await (await tx.run(ADMISSION_LOCK_CYPHER, {"rows": lock_rows, "tenant": plan.tenant})).consume()
    state_rows = await (await tx.run(ADMISSION_STATE_CYPHER, {**scope, "dimensions": plan.dimensions})).data()
    verdicts, rows = plan.decide({row["dimension"]: dict(row) for row in state_rows})
    if not rows:
        # Refused, or nothing left to write: roll back so the lock leaves no node behind.
        raise _ChangeNotWritten(verdicts)
    parameters = {
        **scope,
        "rows": rows,
        "change_kind": plan.kind,
        "change_id": plan.change_id,
        "approver": plan.approver,
        "reason": plan.reason,
    }
    written = {row["dimension"] for row in await (await tx.run(ADMISSION_CHANGE_CYPHER, parameters)).data()}
    missed = {row["dimension"] for row in rows} - written
    if missed:
        # The statement's own compare-and-set refused a row the decision admitted.
        moved_verdict = "stale" if plan.kind == KIND_ADMISSION else "weight_changed_since_admission"
        moved = [
            {"dimension": v["dimension"], "verdict": moved_verdict} if v["dimension"] in missed else v for v in verdicts
        ]
        raise _ChangeNotWritten(_settle(plan.kind, moved, [])[0])
    return verdicts


async def _recalculation_records(graph_driver: GraphDriver, tenant: str, recalculation_id: str) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        RECALCULATION_RECORDS_CYPHER,
        parameters={"tenant": tenant, "recalculation_id": recalculation_id},
        database=tenant,
    )
    return [dict(row["record"]) for row in rows]


async def _execute(graph_driver: GraphDriver, plan: _Plan, *, lock: bool) -> tuple[list[Verdict], bool]:
    """(verdicts, written). Without ``lock`` the request is already refused: judge it from a plain read."""
    if not lock:
        state_rows = await graph_driver.execute_query(
            ADMISSION_STATE_CYPHER,
            parameters={
                "tenant": plan.tenant,
                "recalculation_id": plan.recalculation_id,
                "dimensions": plan.dimensions,
            },
            database=plan.tenant,
        )
        return plan.decide({row["dimension"]: dict(row) for row in state_rows})[0], False
    await _ensure_constraints(graph_driver, plan.tenant)
    collision: ConstraintError | None = None
    for _ in range(WRITE_ATTEMPTS):
        try:
            return await _write(graph_driver, plan)
        except ConstraintError as exc:
            # A concurrent caller committed the same admission key first and this
            # transaction rolled back whole. The next read sees that caller's record.
            collision = exc
    msg = f"Weight {plan.kind} kept colliding with concurrent writers; nothing was written by this request"
    raise WeightAdmissionStoreError(msg) from collision


async def _ensure_constraints(graph_driver: GraphDriver, tenant: str) -> None:
    """Create the constraints an admission relies on, where the tenant's database lacks them.

    Read first, so an established database runs no schema statement per request.
    A missing one is created in a managed transaction, which the driver retries
    when concurrent first callers deadlock on the schema lock. Where a dimension
    already stores two DimensionWeight nodes the identity constraint cannot
    exist, so the store cannot serialize admissions: nothing is written until
    it is repaired. The same holds where a failed concurrent creation left the
    constraint's index behind (``_created_by_a_peer``).
    """
    present = {
        row["name"]
        for row in await graph_driver.execute_query(
            ADMISSION_CONSTRAINTS_PRESENT_CYPHER, parameters={"names": sorted(ADMISSION_CONSTRAINTS)}, database=tenant
        )
    }
    for name, statement in ADMISSION_CONSTRAINTS.items():
        if name in present:
            continue
        if name == DIMENSION_WEIGHT_IDENTITY_CONSTRAINT:
            rows = await graph_driver.execute_query(DUPLICATE_DIMENSION_WEIGHTS_CYPHER, parameters={}, database=tenant)
            duplicated = int(rows[0]["duplicated"]) if rows else 0
            if duplicated:
                msg = (
                    f"{duplicated} dimension(s) store more than one DimensionWeight node; weight admission needs "
                    f"exactly one per dimension (constraint {name}); nothing was written"
                )
                raise WeightAdmissionStoreError(msg)
        await _create_constraint(graph_driver, tenant, name, statement)


def _is_expected_constraint(name: str, row: dict[str, Any]) -> bool:
    """Whether a SHOW CONSTRAINTS row is the uniqueness constraint admission relies on under ``name``."""
    label, properties = EXPECTED_CONSTRAINTS[name]
    return (
        row.get("type") in _UNIQUENESS_TYPES
        and row.get("entityType") == "NODE"
        and list(row.get("labelsOrTypes") or []) == [label]
        and list(row.get("properties") or []) == list(properties)
    )


async def _create_constraint(graph_driver: GraphDriver, tenant: str, name: str, statement: str) -> None:
    """Create one admission constraint; an "already exists" answer is settled from the schema.

    Concurrent first callers each send the CREATE. The server can answer one of
    them that the constraint or its index already exists: that is success only
    once the expected constraint is read back. Where neither it nor an index of
    its name is left, a peer's failed creation was removed and it is created
    again. Any other error is a refusal as before; nothing is ever dropped here.
    """
    refusal = f"Weight admission could not create the constraint {name}; nothing was written"
    answer: ClientError | DatabaseError | None = None
    for _ in range(CREATE_ATTEMPTS):
        try:
            await graph_driver.execute_write(cypher=statement, parameters={}, database=tenant)
        except (ClientError, DatabaseError) as exc:
            if exc.code not in ALREADY_EXISTS_CODES:
                raise WeightAdmissionStoreError(refusal) from exc
            answer = exc
        else:
            return
        if await _created_by_a_peer(graph_driver, tenant, name, answer):
            return
    raise WeightAdmissionStoreError(refusal) from answer


async def _created_by_a_peer(
    graph_driver: GraphDriver, tenant: str, name: str, answer: ClientError | DatabaseError
) -> bool:
    """Settle an "already exists" answer: True when the expected constraint is there, False when nothing is.

    A creation in flight shows its index before its constraint, so an index of
    that name without a constraint is read again for a bounded time. One still
    there afterwards was left by a creation that failed (Neo4j 5.18.1 leaves it
    when the creating transaction is the deadlock victim): the server refuses
    every later CREATE of the constraint until that index is dropped, and that
    is the operator's to do, never this code's.
    """
    state = None
    for poll in range(SETTLE_POLLS):
        if poll:
            await asyncio.sleep(SETTLE_INTERVAL_SECONDS)
        constraints = await graph_driver.execute_query(
            CONSTRAINT_BY_NAME_CYPHER, parameters={"name": name}, database=tenant
        )
        if constraints:
            found = dict(constraints[0])
            if _is_expected_constraint(name, found):
                logger.info(
                    "Weight admission constraint %s for tenant=%s was created by a concurrent caller", name, tenant
                )
                return True
            label, properties = EXPECTED_CONSTRAINTS[name]
            msg = (
                f"Weight admission needs the constraint {name} in database {tenant!r} to be a node uniqueness "
                f"constraint on {label}({', '.join(properties)}), and a different constraint holds that name "
                f"({found.get('type')} on {found.get('labelsOrTypes')}{found.get('properties')}); nothing was written"
            )
            raise WeightAdmissionStoreError(msg) from answer
        unowned = await graph_driver.execute_query(UNOWNED_INDEX_CYPHER, parameters={"name": name}, database=tenant)
        if not unowned:
            return False
        state = unowned[0].get("state")
    index = sanitize_label(name)
    logger.warning(
        "Weight admission refused for tenant=%s: index %s exists without its constraint (state %s)",
        tenant,
        index,
        state,
    )
    msg = (
        f"Weight admission cannot create the constraint {name} in database {tenant!r}: an index named {index} "
        f"exists there without its constraint (state {state}), left by a concurrent creation that failed; once no "
        f"other admission is running, run DROP INDEX {index} in that database and retry; nothing was written"
    )
    raise WeightAdmissionStoreError(msg) from answer


async def _write(graph_driver: GraphDriver, plan: _Plan) -> tuple[list[Verdict], bool]:
    """One write transaction: (verdicts, True) when it committed, (verdicts, False) when it rolled back."""
    try:
        verdicts: list[Verdict] = await graph_driver.execute_write(_change_transaction, plan, database=plan.tenant)
    except _ChangeNotWritten as outcome:
        return outcome.verdicts, False
    return verdicts, True


def _reply(plan: _Plan, verdicts: list[Verdict], *, written: bool) -> dict[str, Any]:
    written_status, settled_status, refused_status = _KIND_STATUSES[plan.kind]
    refused = any(verdict["verdict"] not in _NON_BLOCKING for verdict in verdicts)
    status = written_status if written else refused_status if refused else settled_status
    reply: dict[str, Any] = {
        "status": status,
        "persisted": written,
        "recalculation_id": plan.recalculation_id,
        "dimensions": verdicts,
    }
    if written:
        reply["change_id"] = plan.change_id
    logger.info(
        "Weight %s for tenant=%s recalculation_id=%s status=%s dimensions=%d written=%s",
        plan.kind,
        plan.tenant,
        plan.recalculation_id,
        status,
        len(verdicts),
        written,
    )
    return reply


async def admit_candidate(
    graph_driver: GraphDriver, domain_spec: DomainSpec, request: WeightAdmissionRequest
) -> dict[str, Any]:
    """Admit the evidence-backed candidates of one recorded recalculation of the spec's tenant."""
    tenant = domain_spec.domain.id
    by_dimension: dict[str, list[dict[str, Any]]] = {}
    for record in await _recalculation_records(graph_driver, tenant, request.recalculation_id):
        if record.get("change_kind") is None:
            by_dimension.setdefault(str(record.get("dimension")), []).append(record)
    if not by_dimension:
        msg = f"No recorded recalculation {request.recalculation_id!r} for this tenant"
        raise WeightAdmissionRequestError(msg)

    selected = sorted(request.dimensions or by_dimension)
    refused: dict[str, Verdict] = {}
    candidates: dict[str, dict[str, Any]] = {}
    for dimension in selected:
        refusal = _candidate_refusal(dimension, by_dimension.get(dimension, []), domain_spec)
        if refusal is None:
            candidates[dimension] = by_dimension[dimension][0]
        else:
            refused[dimension] = refusal
    plan = _Plan(
        kind=KIND_ADMISSION,
        tenant=tenant,
        recalculation_id=request.recalculation_id,
        dimensions=selected,
        change_id=str(uuid4()),
        approver=request.approver,
        reason=request.reason,
        decide=_admission_decision(tenant, request.recalculation_id, candidates, refused),
    )
    verdicts, written = await _execute(graph_driver, plan, lock=not refused)
    return _reply(plan, verdicts, written=written)


async def revert_admission(
    graph_driver: GraphDriver, domain_spec: DomainSpec, request: WeightAdmissionRequest
) -> dict[str, Any]:
    """Write back the prior weight of each dimension admitted from one recalculation of the spec's tenant."""
    tenant = domain_spec.domain.id
    records = await _recalculation_records(graph_driver, tenant, request.recalculation_id)
    admitted = sorted({str(r.get("dimension")) for r in records if r.get("change_kind") == KIND_ADMISSION})
    if not admitted:
        msg = f"No admission of recalculation {request.recalculation_id!r} is recorded for this tenant"
        raise WeightAdmissionRequestError(msg)

    selected = sorted(request.dimensions or admitted)
    refused: dict[str, Verdict] = {name: {"verdict": "not_admitted"} for name in selected if name not in admitted}
    plan = _Plan(
        kind=KIND_REVERT,
        tenant=tenant,
        recalculation_id=request.recalculation_id,
        dimensions=selected,
        change_id=str(uuid4()),
        approver=request.approver,
        reason=request.reason,
        decide=_revert_decision(tenant, request.recalculation_id, selected, domain_spec, refused),
    )
    verdicts, written = await _execute(graph_driver, plan, lock=not refused)
    return _reply(plan, verdicts, written=written)


async def apply_recorded_change(
    graph_driver: GraphDriver, domain_spec: DomainSpec, request: WeightAdmissionRequest
) -> dict[str, Any]:
    """Run an admission or a revert request."""
    if request.kind == KIND_REVERT:
        return await revert_admission(graph_driver, domain_spec, request)
    return await admit_candidate(graph_driver, domain_spec, request)
