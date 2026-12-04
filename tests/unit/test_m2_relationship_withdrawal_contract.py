"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, relationship, evidence, withdrawal, scoring, m2-l9]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_m2_relationship_withdrawal_contract.py
M2-L9 (relationship-evidence withdrawal contract v1): row admission, the per-row
outcome rules, the statements, and the scoring exclusion, without a graph. The
real-graph acceptance lives in ``tests/integration/m2_relationship_withdrawal``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from engine.config.settings import Settings
from engine.scoring.evidence_priority import EvidenceObservation, _contribution
from engine.scoring.graph_evidence import _observation
from engine.sync.generator import (
    EVIDENCE_VERSION_MAX,
    WITHDRAWAL_REASONS,
    RelationshipDeclaration,
    admit_versioned_relationship_rows,
    classify_versioned_row,
    locked_change_outcome,
    normalize_relationship_rows,
    relationship_change_lock_query,
    relationship_merge_query,
    relationship_versioned_merge_query,
    relationship_withdrawal_apply_query,
    stored_evidence,
)

pytestmark = pytest.mark.unit

TYPE = "TENDED_BY"
DECLARATION = RelationshipDeclaration("TENDED_BY", "AgingCave", "cave_id", "Affineur", "affineur_id")


def _assert(ref: str = "ev:1", **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "from_id": "cave:1",
        "to_id": "aff:7",
        "evidence_ref": ref,
        "source_ref": "src:1",
        "confidence": 0.5,
        "assertion_status": "observed",
        "polarity": "positive",
    }
    row.update(extra)
    return row


def _withdraw(ref: str = "ev:1", version: int = 2, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "relationship_type": TYPE,
        "evidence_ref": ref,
        "from_id": "cave:1",
        "to_id": "aff:7",
        "evidence_version": version,
        "op": "withdraw",
        "reason": "partner_archived",
    }
    row.update(extra)
    return row


def test_flag_defaults_off() -> None:
    assert Settings.model_fields["relationship_withdrawal_enabled"].default is False


def test_reason_enum_is_the_contract_v1_set() -> None:
    reasons = WITHDRAWAL_REASONS
    assert reasons == {
        "facility_deactivated",
        "partner_merged",
        "partner_archived",
        "facility_flag_changed",
        "source_invalidated",
    }


# ── admission ──────────────────────────────────────────────────────────────────


def test_assertion_without_new_keys_matches_todays_normalisation() -> None:
    [legacy] = normalize_relationship_rows([_assert()])
    [admitted], refusals = admit_versioned_relationship_rows([_assert()], TYPE)
    assert refusals == []
    assert admitted["props"] == legacy["props"]
    assert {k: admitted[k] for k in ("from_id", "to_id", "evidence_ref")} == {
        k: legacy[k] for k in ("from_id", "to_id", "evidence_ref")
    }
    assert (admitted["op"], admitted["evidence_version"]) == ("assert", None)


def test_assertion_stores_its_version_and_drops_op_and_type() -> None:
    [admitted], _ = admit_versioned_relationship_rows(
        [_assert(evidence_version=4, op="assert", relationship_type=TYPE)], TYPE
    )
    assert admitted["props"]["evidence_version"] == 4
    assert "op" not in admitted["props"]
    assert "relationship_type" not in admitted["props"]


@pytest.mark.parametrize(
    ("row", "fragment"),
    [
        (_assert(op="delete"), "op must be one of"),
        (_assert(evidence_version=-1), "evidence_version must be an integer >= 0"),
        (_assert(evidence_version=True), "evidence_version must be an integer >= 0"),
        (_assert(evidence_version="3"), "evidence_version must be an integer >= 0"),
        (_assert(relationship_type="OTHER"), "relationship_type must be this endpoint's"),
        (_assert(reason="partner_merged"), "reason is accepted only on a withdrawal row"),
        (_withdraw(reason="because"), "reason must be one of"),
        (_withdraw(version=None), "evidence_version must be an integer >= 0"),
        (_withdraw(source_ref="x"), "a withdrawal row carries exactly"),
        ({k: v for k, v in _withdraw().items() if k != "reason"}, "a withdrawal row carries exactly"),
        (_withdraw(from_id=""), "from_id must be"),
        (_withdraw(ref=""), "evidence_ref must be"),
    ],
)
def test_malformed_row_is_refused_alone(row: dict[str, Any], fragment: str) -> None:
    admitted, refusals = admit_versioned_relationship_rows([row, _assert("ev:ok")], TYPE)
    assert [entry["evidence_ref"] for entry in admitted] == ["ev:ok"]
    [refusal] = refusals
    assert refusal.index == 0
    assert fragment in refusal.detail


@pytest.mark.parametrize("row", [_assert(evidence_version=2**63 - 1), _withdraw(version=2**63 - 1)])
def test_version_at_the_64_bit_bound_is_admitted(row: dict[str, Any]) -> None:
    admitted, refusals = admit_versioned_relationship_rows([row], TYPE)
    assert refusals == []
    assert [entry["evidence_version"] for entry in admitted] == [EVIDENCE_VERSION_MAX]


@pytest.mark.parametrize("row", [_assert(evidence_version=2**63), _withdraw(version=2**63)])
def test_version_above_the_64_bit_bound_is_refused_alone(row: dict[str, Any]) -> None:
    admitted, refusals = admit_versioned_relationship_rows([row, _assert("ev:ok")], TYPE)
    assert [entry["evidence_ref"] for entry in admitted] == ["ev:ok"]
    [refusal] = refusals
    assert refusal.index == 0
    assert "evidence_version must be at most 2**63 - 1" in refusal.detail


def test_todays_batch_level_defects_still_refuse_the_batch() -> None:
    out_of_range = [_assert(confidence=2.0), _assert("ev:2")]
    with pytest.raises(ValueError, match="confidence must be an explicit number"):
        admit_versioned_relationship_rows(out_of_range, TYPE)
    repeated = [_assert(), _withdraw()]
    with pytest.raises(ValueError, match="repeated with different content"):
        admit_versioned_relationship_rows(repeated, TYPE)


# ── outcomes ───────────────────────────────────────────────────────────────────


def _edge(version: int | None = 1, *, withdrawn: bool = False, owner: str | None = "w", **props: Any) -> dict[str, Any]:
    [row] = normalize_relationship_rows([_assert()])
    stored = dict(row["props"]) | {"_tenant": "t", "_evidence_schema": "s", **props}
    if version is not None:
        stored["evidence_version"] = version
    if owner is not None:
        stored["_asserted_by"] = owner
    if withdrawn:
        stored |= {"_withdrawn": True, "_withdrawn_version": version, "_withdrawn_reason": "partner_merged"}
    return {"from_id": "cave:1", "to_id": "aff:7", "props": stored}


def _admitted(row: dict[str, Any]) -> dict[str, Any]:
    [admitted], refusals = admit_versioned_relationship_rows([row], TYPE)
    assert refusals == []
    return admitted


@pytest.mark.parametrize(
    ("row", "existing", "writer", "expected"),
    [
        (_withdraw(version=2), [], "w", ("withdrawal_evidence_not_found", None)),
        (_withdraw(version=2, from_id="cave:9"), [_edge()], "w", ("withdrawal_evidence_not_found", 1)),
        (_withdraw(version=2), [_edge()], "other", ("withdrawal_not_owner", 1)),
        (_withdraw(version=2), [_edge()], None, ("withdrawal_not_owner", 1)),
        (_withdraw(version=1), [_edge()], "w", ("withdrawal_not_newer", 1)),
        (_withdraw(version=0), [_edge()], "w", ("stale_evidence_version", 1)),
        (_withdraw(version=2), [_edge()], "w", ("withdrawn", 1)),
        (_withdraw(version=2), [_edge(withdrawn=True, version=2)], "w", ("withdrawal_not_newer", 2)),
        (_withdraw(version=2), [_edge(version=None, owner=None)], "anyone", ("withdrawn", None)),
        (_assert(evidence_version=1), [], "w", ("created", None)),
        (_assert(evidence_version=1), [_edge()], "w", ("replayed", 1)),
        (_assert(evidence_version=2), [_edge()], "w", ("version_advanced", 1)),
        (_assert(evidence_version=3), [_edge(withdrawn=True, version=2)], "w", ("reinstated", 2)),
        (_assert(evidence_version=2), [_edge(withdrawn=True, version=2)], "w", ("assertion_not_newer", 2)),
        (_assert(evidence_version=1), [_edge(withdrawn=True, version=2)], "w", ("stale_evidence_version", 2)),
        (_assert(evidence_version=3), [_edge(withdrawn=True, version=2)], "other", ("withdrawal_not_owner", 2)),
        (_assert(evidence_version=3, confidence=0.6), [_edge()], "w", ("conflict", 1)),
        (_assert(), [_edge()], "w", ("conflict", 1)),
        (_assert(), [_edge(version=None, owner=None)], None, ("replayed", None)),
    ],
)
def test_outcome_rules(
    row: dict[str, Any], existing: list[dict[str, Any]], writer: str | None, expected: tuple[str, int | None]
) -> None:
    assert classify_versioned_row(_admitted(row), existing, writer) == expected


def test_history_and_writer_fields_are_engine_internal() -> None:
    edge = _edge(withdrawn=True, version=2)["props"] | {"_withdrawn_at": "2026-12-04T00:00:00+00:00"}
    assert not {key for key in stored_evidence(edge) if key.startswith("_")}


# ── statements ─────────────────────────────────────────────────────────────────


def test_versioned_merge_only_adds_the_writer_stamp() -> None:
    legacy = relationship_merge_query(DECLARATION)
    versioned = relationship_versioned_merge_query(DECLARATION)
    assert versioned.replace(" r._asserted_by = $writer,", "") == legacy
    assert "ON CREATE SET" in versioned
    assert "ON MATCH" not in versioned


def test_apply_statement_never_deletes_and_is_version_guarded() -> None:
    query = relationship_withdrawal_apply_query(DECLARATION)
    assert "DELETE" not in query.upper()
    assert "r.evidence_version IS NULL OR r.evidence_version < c.evidence_version" in query
    assert "r._tenant = $tenant" in query


# ── scoring ────────────────────────────────────────────────────────────────────


def _row(**props: Any) -> dict[str, Any]:
    [normalized] = normalize_relationship_rows([_assert()])
    return {"entity_ref": "cave:1", "relationship_type": TYPE, "props": normalized["props"] | props}


def test_reader_marks_withdrawn_only_when_honouring_withdrawal() -> None:
    now = datetime.now(tz=UTC)
    on = _observation(_row(_withdrawn=True), now, honour_withdrawal=True)
    off = _observation(_row(_withdrawn=True), now)
    assert on is not None
    assert on.withdrawn is True
    assert off == _observation(_row(), now)
    assert off is not None
    assert off.withdrawn is False


def test_withdrawn_observation_never_qualifies() -> None:
    base = EvidenceObservation(
        entity_ref="cave:1",
        evidence_ref="ev:1",
        relationship_type=TYPE,
        source_ref="src:1",
        confidence=0.5,
        admission="admitted",
        polarity="positive",
    )
    assert _contribution(base, {TYPE: 1.0}) == pytest.approx(0.5)
    assert _contribution(base.model_copy(update={"withdrawn": True}), {TYPE: 1.0}) is None


# ── review findings on #666 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("row", "op"),
    [
        (_assert(op=["withdraw"]), None),
        (_assert(op={"x": 1}), None),
        (_withdraw(reason=["partner_merged"]), "withdraw"),
        (_withdraw(reason={"x": 1}), "withdraw"),
        (_assert(relationship_type=[TYPE]), "assert"),
    ],
)
def test_unhashable_new_keys_are_refused_alone_not_raised(row: dict[str, Any], op: str | None) -> None:
    admitted, refusals = admit_versioned_relationship_rows([row, _assert("ev:ok")], TYPE)
    assert [entry["evidence_ref"] for entry in admitted] == ["ev:ok"]
    [refusal] = refusals
    assert refusal.index == 0
    assert refusal.op == op


def test_identical_duplicate_rows_keep_every_input_index() -> None:
    admitted, refusals = admit_versioned_relationship_rows([_withdraw(), _assert("ev:2"), _withdraw()], TYPE)
    assert refusals == []
    assert [(entry["evidence_ref"], entry["indexes"]) for entry in admitted] == [("ev:1", [0, 2]), ("ev:2", [1])]


# ── auditor A-1 (#666 @054b37f): changes settle under the edge's write lock ────


@pytest.mark.parametrize(
    "case",
    [
        ("withdraw", 3, True, 1, False, "withdrawn"),
        ("withdraw", 2, False, 3, True, "stale_evidence_version"),
        ("withdraw", 2, False, 2, True, "withdrawal_not_newer"),
        ("assert", 3, True, 2, True, "reinstated"),
        ("assert", 3, True, 2, False, "version_advanced"),
        ("assert", 3, False, 4, False, "stale_evidence_version"),
        ("assert", 3, False, 3, True, "assertion_not_newer"),
        ("assert", 3, False, 3, False, "replayed"),
    ],
)
def test_locked_change_outcome(case: tuple[str, int, bool, int | None, bool, str]) -> None:
    op, incoming, applied, prior, was_withdrawn, expected = case
    assert locked_change_outcome(op, incoming, applied=applied, prior=prior, was_withdrawn=was_withdrawn) == expected


def test_lock_statement_leaves_the_edge_unchanged_and_apply_reads_after_it() -> None:
    lock = relationship_change_lock_query(DECLARATION)
    assert "SET r._ceg_change_lock = true" in lock
    assert "REMOVE r._ceg_change_lock" in lock
    apply = relationship_withdrawal_apply_query(DECLARATION)
    assert "_ceg_change_lock" not in apply
    # The guard is evaluated, not filtered: every change returns a record with its verdict.
    assert "AS applied" in apply
    assert "WHERE r._tenant = $tenant\n" in apply
