"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, feedback, signal-weights, governance]
owner: engine-team
status: active
--- /L9_META ---

Approved admission of a recorded weight candidate, and its revert (WP5, FEATURE_GATES §34).

``engine/feedback/weight_admission.py`` judged against an in-memory stand-in
for the four statements it sends (``_Graph`` below models what each statement
reads and writes, including the rollback of a refused transaction). The
statements themselves, the lock and two real concurrent callers are proved on
Neo4j in ``tests/integration/test_weight_admission.py``.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
from neo4j.exceptions import ClientError, ConstraintError

from engine.feedback import signal_weights, weight_admission
from engine.feedback.weight_admission import (
    KIND_ADMISSION,
    KIND_REVERT,
    WeightAdmissionRequest,
    WeightAdmissionRequestError,
    WeightAdmissionStoreError,
    admit_candidate,
    parse_request,
    request_form,
    revert_admission,
)
from tests.unit.test_signal_weights import _spec_with_dimensions

pytestmark = pytest.mark.unit

_TENANT = "test"
_RID = "recalc-1"
_GEO = "geo_score"
_PRICE = "price_score"


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def consume(self) -> None:
        return None

    async def data(self) -> list[dict[str, Any]]:
        return self._rows


class _Graph:
    """What the admission statements read and write: weight nodes, change records, one transaction at a time."""

    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.changes: list[dict[str, Any]] = []
        self.statements: list[str] = []
        self.transactions = 0
        self.commits = 0
        self.constraints: set[str] = set()
        self.constraint_statements = 0
        self.raise_on_constraint: Exception | None = None
        self.before_change: Any = None  # called once, just before the writing statement runs
        self.raise_on_change: Exception | None = None
        self.committed_elsewhere: Any = None  # another caller's commit, applied when this transaction rolls back

    # -- seeding -----------------------------------------------------------
    def store(self, dimension: str, weight: float | None, **properties: Any) -> None:
        node = {"dimension": dimension, "tenant": _TENANT, **properties}
        if weight is not None:
            node["weight"] = weight
        self.nodes.append(node)

    def candidate(
        self,
        dimension: str,
        *,
        new: Any = 1.4,
        prior: float | None = 1.0,
        status: str | None = "value_lift",
        applied: bool = False,
        tenant: str = _TENANT,
        recalculation_id: str = _RID,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "tenant": tenant,
            "dimension": dimension,
            "recalculation_id": recalculation_id,
            "new_weight": new,
            "confidence": 0.8,
            "ci_width": 0.2,
            "lift": 1.5,
            "sample_size": 12,
            "outcome_count": 24,
            "win_count": 12,
            "method": "value_lift/agresti_coull/v1",
            "applied": applied,
            "recorded_at": "2026-12-20T00:00:00Z",
        }
        if prior is not None:
            record["prior_weight"] = prior
        if status is not None:
            record["evidence_status"] = status
        self.changes.append(record)
        return record

    def weight(self, dimension: str) -> Any:
        (node,) = [n for n in self.nodes if n["dimension"] == dimension and n["tenant"] == _TENANT]
        return node.get("weight")

    def records(self, kind: str | None) -> list[dict[str, Any]]:
        return [c for c in self.changes if c.get("change_kind") == kind]

    # -- the driver surface --------------------------------------------------
    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> list[dict[str, Any]]:
        assert database == _TENANT
        parameters = parameters or {}
        if cypher == signal_weights.ADMISSION_CONSTRAINTS_PRESENT_CYPHER:
            return [{"name": name} for name in sorted(self.constraints) if name in parameters["names"]]
        if cypher == signal_weights.DUPLICATE_DIMENSION_WEIGHTS_CYPHER:
            keys = [(n["tenant"], n["dimension"]) for n in self.nodes]
            return [{"duplicated": len({key for key in keys if keys.count(key) > 1})}]
        if cypher == signal_weights.RECALCULATION_RECORDS_CYPHER:
            self.statements.append("records")
            return [
                {"record": dict(c)}
                for c in self.changes
                if c["tenant"] == parameters["tenant"] and c["recalculation_id"] == parameters["recalculation_id"]
            ]
        assert cypher == signal_weights.ADMISSION_STATE_CYPHER
        self.statements.append("state_unlocked")
        return self._state(parameters)

    async def execute_write(
        self,
        function: Any = None,
        plan: Any = None,
        *,
        cypher: str | None = None,
        parameters: dict[str, Any] | None = None,
        database: str | None = None,
    ) -> Any:
        assert database == _TENANT
        if cypher is not None:
            # A schema statement, in its own transaction.
            (name,) = [n for n, statement in signal_weights.ADMISSION_CONSTRAINTS.items() if statement == cypher]
            self.constraint_statements += 1
            if self.raise_on_constraint is not None:
                raise self.raise_on_constraint
            self.constraints.add(name)
            return {"status": "ok"}
        self.transactions += 1
        snapshot = (copy.deepcopy(self.nodes), copy.deepcopy(self.changes))
        try:
            result = await function(self, plan)
        except Exception:
            self.nodes, self.changes = snapshot  # a raised transaction function rolls back
            if self.committed_elsewhere is not None:
                commit, self.committed_elsewhere = self.committed_elsewhere, None
                commit()
            raise
        self.commits += 1
        return result

    async def run(self, cypher: str, parameters: dict[str, Any]) -> _Result:
        if cypher == signal_weights.ADMISSION_LOCK_CYPHER:
            self.statements.append("lock")
            for row in parameters["rows"]:
                if not self._nodes(row["dimension"], parameters["tenant"]):
                    self.nodes.append({"dimension": row["dimension"], "tenant": parameters["tenant"]})
            return _Result([])
        if cypher == signal_weights.ADMISSION_STATE_CYPHER:
            self.statements.append("state")
            return _Result(self._state(parameters))
        assert cypher == signal_weights.ADMISSION_CHANGE_CYPHER
        self.statements.append("change")
        if self.before_change is not None:
            hook, self.before_change = self.before_change, None
            hook()
        if self.raise_on_change is not None:
            error, self.raise_on_change = self.raise_on_change, None
            raise error
        return _Result(self._change(parameters))

    # -- statement semantics ---------------------------------------------------
    def _nodes(self, dimension: str, tenant: str) -> list[dict[str, Any]]:
        return [n for n in self.nodes if n["dimension"] == dimension and n["tenant"] == tenant]

    def _state(self, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        rows = []
        for dimension in parameters["dimensions"]:
            nodes = self._nodes(dimension, parameters["tenant"])
            rows.append(
                {
                    "dimension": dimension,
                    "stored_nodes": len(nodes),
                    "stored_weights": [n["weight"] for n in nodes if n.get("weight") is not None],
                    "latest_applied": next(
                        (
                            {key: c.get(key) for key in ("change_id", "change_kind", "recalculation_id")}
                            for c in reversed(self.changes)
                            if c["tenant"] == parameters["tenant"] and c["dimension"] == dimension and c.get("applied")
                        ),
                        None,
                    ),
                    "changes": [
                        {
                            key: c.get(key)
                            for key in (
                                "change_kind",
                                "change_id",
                                "approver",
                                "prior_weight",
                                "new_weight",
                                "prior_confidence",
                                "prior_ci_width",
                                "recorded_at",
                            )
                        }
                        for c in self.changes
                        if c["tenant"] == parameters["tenant"]
                        and c["recalculation_id"] == parameters["recalculation_id"]
                        and c["dimension"] == dimension
                        and c.get("change_kind") is not None
                    ],
                }
            )
        return rows

    def _change(self, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        written = []
        for row in parameters["rows"]:
            for node in self._nodes(row["dimension"], parameters["tenant"]):
                prior = node.get("weight")
                if prior != row["expected_weight"]:
                    continue  # the statement's compare-and-set
                record = {
                    "tenant": parameters["tenant"],
                    "dimension": row["dimension"],
                    "recalculation_id": parameters["recalculation_id"],
                    "prior_weight": prior,
                    "new_weight": row["weight"],
                    "prior_confidence": node.get("confidence"),
                    "prior_ci_width": node.get("ci_width"),
                    "change_kind": parameters["change_kind"],
                    "change_id": parameters["change_id"],
                    "admission_key": row["admission_key"],
                    "reverts_change_id": row["reverts_change_id"],
                    "approver": parameters["approver"],
                    "reason": parameters["reason"],
                    "applied": True,
                    "recorded_at": f"t{len(self.changes)}",
                    **{key: row[key] for key in ("confidence", "ci_width", "lift", "sample_size", "method")},
                }
                for key, value in {
                    "weight": row["weight"],
                    "confidence": row["confidence"],
                    "ci_width": row["ci_width"],
                    **row["dimension_property"],
                }.items():
                    if value is None:
                        node.pop(key, None)
                    else:
                        node[key] = value
                # A null value is an absent property.
                self.changes.append({key: value for key, value in record.items() if value is not None})
                written.append({"dimension": row["dimension"], "prior_weight": prior, "new_weight": row["weight"]})
        return written


def _request(kind: str = KIND_ADMISSION, dimensions: tuple[str, ...] | None = None) -> WeightAdmissionRequest:
    return WeightAdmissionRequest(
        kind=kind, recalculation_id=_RID, dimensions=dimensions, approver="ops lead", reason="reviewed the lift"
    )


def _verdicts(reply: dict[str, Any]) -> dict[str, str]:
    return {row["dimension"]: row["verdict"] for row in reply["dimensions"]}


def _detail(reply: dict[str, Any], dimension: str) -> dict[str, Any]:
    (row,) = [row for row in reply["dimensions"] if row["dimension"] == dimension]
    return row


@pytest.fixture
def graph() -> _Graph:
    return _Graph()


@pytest.fixture
def spec() -> Any:
    return _spec_with_dimensions()


# ── Request forms ────────────────────────────────────────────────────────────


class TestRequestForm:
    def test_the_three_forms(self) -> None:
        assert request_form({"current_weights": {}, "proposed_weights": {}}) is None
        assert request_form({}) is None
        assert request_form({"recalculation_id": _RID, "approver": "a", "reason": "r"}) == KIND_ADMISSION
        assert request_form({"revert_recalculation_id": _RID, "approver": "a", "reason": "r"}) == KIND_REVERT

    @pytest.mark.parametrize(
        "payload",
        [
            {"current_weights": {}, "proposed_weights": {}, "recalculation_id": _RID},
            {"proposed_weights": {}, "revert_recalculation_id": _RID},
            {"current_weights": {}, "revert_recalculation_id": _RID, "approver": "a", "reason": "r"},
            {"recalculation_id": _RID, "revert_recalculation_id": _RID},
        ],
    )
    def test_a_recorded_candidate_and_supplied_weights_do_not_mix(self, payload: dict[str, Any]) -> None:
        with pytest.raises(WeightAdmissionRequestError, match="not both"):
            request_form(payload)

    @pytest.mark.parametrize(
        "payload",
        [
            {"current_weights": {}, "proposed_weights": {}, "approver": "a", "reason": "r"},
            {"current_weights": {}, "proposed_weights": {}, "dimensions": [_GEO]},
            {"approver": "a", "reason": "r"},
        ],
    )
    def test_without_a_recalculation_key_it_is_the_weights_form_as_before(self, payload: dict[str, Any]) -> None:
        """Keys the weights form never read are still ignored there; only a recalculation key selects a persisting form."""
        assert request_form(payload) is None

    def test_a_valid_request_is_trimmed_and_sorted(self) -> None:
        request = parse_request(
            {"recalculation_id": f" {_RID} ", "approver": " ops ", "reason": " ok ", "dimensions": [_PRICE, _GEO]},
            KIND_ADMISSION,
        )
        assert request == WeightAdmissionRequest(KIND_ADMISSION, _RID, (_GEO, _PRICE), "ops", "ok")
        assert parse_request({"revert_recalculation_id": _RID, "approver": "a", "reason": "r"}, KIND_REVERT) == (
            WeightAdmissionRequest(KIND_REVERT, _RID, None, "a", "r")
        )

    @pytest.mark.parametrize(
        ("override", "message"),
        [
            ({"approver": None}, "'approver'"),
            ({"approver": "   "}, "'approver'"),
            ({"approver": 7}, "'approver'"),
            ({"approver": "a" * 129}, "exceeds 128"),
            ({"reason": ""}, "'reason'"),
            ({"reason": "r" * 1025}, "exceeds 1024"),
            ({"recalculation_id": ""}, "'recalculation_id'"),
            ({"recalculation_id": "x" * 129}, "exceeds 128"),
            ({"dimensions": []}, "'dimensions'"),
            ({"dimensions": _GEO}, "'dimensions'"),
            ({"dimensions": [1]}, "strings"),
            ({"dimensions": ["geo score"]}, "invalid dimension name"),
            ({"dimensions": [_GEO, _GEO]}, "twice"),
            ({"dimensions": [f"d{i}" for i in range(257)]}, "1 to 256"),
        ],
    )
    def test_a_malformed_request_is_refused(self, override: dict[str, Any], message: str) -> None:
        payload = {"recalculation_id": _RID, "approver": "ops", "reason": "ok", **override}
        with pytest.raises(WeightAdmissionRequestError, match=re.escape(message)):
            parse_request(payload, KIND_ADMISSION)


# ── Admission ────────────────────────────────────────────────────────────────


class TestAdmission:
    async def test_admits_under_the_lock_and_appends_a_new_applied_record(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0, confidence=0.5, ci_width=0.5)
        candidate = graph.candidate(_GEO, new=1.4, prior=1.0)
        untouched = dict(candidate)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weights_admitted"
        assert reply["persisted"] is True
        assert reply["recalculation_id"] == _RID
        assert reply["dimensions"] == [
            {"dimension": _GEO, "verdict": "admitted", "prior_weight": 1.0, "new_weight": 1.4}
        ]
        assert graph.weight(_GEO) == 1.4
        # Lock first, then the read of the stored state, then the write: one transaction.
        assert graph.statements == ["records", "lock", "state", "change"]
        assert (graph.transactions, graph.commits) == (1, 1)
        # Both constraints were absent and were created, each in its own schema transaction.
        assert graph.constraints == set(signal_weights.ADMISSION_CONSTRAINTS)
        assert graph.constraint_statements == 2
        # The candidate row is exactly as recorded; the admission is a new row.
        assert candidate == untouched
        (admission,) = graph.records(KIND_ADMISSION)
        assert admission == {
            "tenant": _TENANT,
            "dimension": _GEO,
            "recalculation_id": _RID,
            "prior_weight": 1.0,
            "new_weight": 1.4,
            "prior_confidence": 0.5,
            "prior_ci_width": 0.5,
            "confidence": 0.8,
            "ci_width": 0.2,
            "lift": 1.5,
            "sample_size": 12,
            "method": "value_lift/agresti_coull/v1",
            "change_kind": "admission",
            "change_id": reply["change_id"],
            "admission_key": f"{_TENANT}|{_RID}|{_GEO}|admission",
            "approver": "ops lead",
            "reason": "reviewed the lift",
            "applied": True,
            "recorded_at": admission["recorded_at"],
        }

    async def test_first_write_of_a_dimension_with_nothing_stored(self, graph: _Graph, spec: Any) -> None:
        graph.candidate(_GEO, new=1.4, prior=None)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert _detail(reply, _GEO) == {
            "dimension": _GEO,
            "verdict": "admitted",
            "prior_weight": None,
            "new_weight": 1.4,
        }
        assert graph.weight(_GEO) == 1.4
        assert "prior_weight" not in graph.records(KIND_ADMISSION)[0]

    @pytest.mark.parametrize(
        ("candidate", "verdict"),
        [
            ({"status": "no_recorded_scores"}, "evidence_not_value_lift"),
            ({"status": "minimums_not_met"}, "evidence_not_value_lift"),
            ({"status": "uniform_scores"}, "evidence_not_value_lift"),
            ({"status": "evidence_conflict"}, "evidence_not_value_lift"),
            ({"status": None}, "no_evidence"),
            ({"applied": True}, "candidate_already_applied"),
            ({"status": None, "applied": True}, "candidate_already_applied"),
        ],
    )
    async def test_only_an_unapplied_value_lift_candidate_is_admissible(
        self, graph: _Graph, spec: Any, candidate: dict[str, Any], verdict: str
    ) -> None:
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, **candidate)
        graph.candidate(_PRICE, new=0.7)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weight_admission_refused"
        assert reply["persisted"] is False
        assert "change_id" not in reply
        # One refused dimension refuses the request: the admissible one is named and not written.
        assert _verdicts(reply) == {_GEO: verdict, _PRICE: "admissible"}
        if verdict == "evidence_not_value_lift":
            assert _detail(reply, _GEO)["evidence_status"] == candidate["status"]
        assert (graph.weight(_GEO), graph.weight(_PRICE)) == (1.0, 1.0)
        assert graph.records(KIND_ADMISSION) == []
        # Refused from the recorded rows alone: no lock is taken and no transaction opened.
        assert graph.statements == ["records", "state_unlocked"]
        assert graph.transactions == 0

    async def test_naming_only_the_admissible_dimension_admits_it(self, graph: _Graph, spec: Any) -> None:
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, status="uniform_scores")
        graph.candidate(_PRICE, new=0.7)

        reply = await admit_candidate(graph, spec, _request(dimensions=(_PRICE,)))  # type: ignore[arg-type]

        assert reply["status"] == "weights_admitted"
        assert _verdicts(reply) == {_PRICE: "admitted"}
        assert graph.weight(_PRICE) == 0.7

    @pytest.mark.parametrize(
        ("new", "verdict"),
        [
            (float("nan"), "weight_not_finite"),
            (float("inf"), "weight_not_finite"),
            (None, "weight_not_finite"),
            ("1.4", "weight_not_finite"),
            (True, "weight_not_finite"),
            (0.05, "weight_out_of_bounds"),
            (3.01, "weight_out_of_bounds"),
        ],
    )
    async def test_a_weight_outside_the_spec_bounds_is_never_written(
        self, graph: _Graph, spec: Any, new: Any, verdict: str
    ) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=new)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert _verdicts(reply) == {_GEO: verdict}
        assert graph.weight(_GEO) == 1.0
        assert graph.transactions == 0

    @pytest.mark.parametrize("new", [0.1, 3.0])
    async def test_the_bounds_are_inclusive(self, graph: _Graph, spec: Any, new: float) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=new)

        assert (await admit_candidate(graph, spec, _request()))["status"] == "weights_admitted"  # type: ignore[arg-type]
        assert graph.weight(_GEO) == new

    async def test_a_dimension_the_spec_does_not_score_or_the_recalculation_lacks(
        self, graph: _Graph, spec: Any
    ) -> None:
        graph.candidate("retired_dimension")
        graph.candidate(_GEO, prior=None)

        reply = await admit_candidate(  # type: ignore[arg-type]
            graph, spec, _request(dimensions=("retired_dimension", _GEO, _PRICE))
        )

        assert _verdicts(reply) == {
            "retired_dimension": "dimension_not_in_spec",
            _GEO: "admissible",
            _PRICE: "not_in_recalculation",
        }
        assert graph.nodes == []

    async def test_two_records_for_one_dimension_are_ambiguous(self, graph: _Graph, spec: Any) -> None:
        graph.candidate(_GEO)
        graph.candidate(_GEO)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert _detail(reply, _GEO) == {"dimension": _GEO, "verdict": "candidate_ambiguous", "records": 2}

    @pytest.mark.parametrize(
        ("stored", "prior"),
        [(1.2, 1.0), (1.0, None), (None, 1.0)],
        ids=["moved", "stored_since", "removed_since"],
    )
    async def test_a_stale_candidate_is_refused_and_never_rebased(
        self, graph: _Graph, spec: Any, stored: float | None, prior: float | None
    ) -> None:
        if stored is not None:
            graph.store(_GEO, stored)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, new=1.4, prior=prior)
        graph.candidate(_PRICE, new=0.7)
        nodes_before = copy.deepcopy(graph.nodes)

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weight_admission_refused"
        assert _detail(reply, _GEO) == {
            "dimension": _GEO,
            "verdict": "stale",
            "stored_weight": stored,
            "candidate_prior_weight": prior,
        }
        assert _verdicts(reply)[_PRICE] == "admissible"
        # Judged under the lock, then rolled back: nothing written, no node left behind by the lock.
        assert graph.statements == ["records", "lock", "state"]
        assert (graph.transactions, graph.commits) == (1, 0)
        assert graph.nodes == nodes_before
        assert graph.records(KIND_ADMISSION) == []

    async def test_admitting_twice_writes_once_and_names_the_first_change(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        first = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        second = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert second["status"] == "weights_already_admitted"
        assert second["persisted"] is False
        assert "change_id" not in second
        detail = _detail(second, _GEO)
        assert detail["verdict"] == "already_admitted"
        assert detail["change_id"] == first["change_id"]
        assert detail["approver"] == "ops lead"
        assert detail["new_weight"] == 1.4
        assert detail["admitted_at"]
        assert len(graph.records(KIND_ADMISSION)) == 1
        assert graph.commits == 1
        assert graph.weight(_GEO) == 1.4

    async def test_an_admitted_dimension_does_not_refuse_the_rest(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, new=0.7)
        await admit_candidate(graph, spec, _request(dimensions=(_GEO,)))  # type: ignore[arg-type]

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weights_admitted"
        assert _verdicts(reply) == {_GEO: "already_admitted", _PRICE: "admitted"}
        assert len(graph.records(KIND_ADMISSION)) == 2

    async def test_a_concurrent_admission_of_the_same_key_is_reported_not_repeated(
        self, graph: _Graph, spec: Any
    ) -> None:
        """Nothing stored, so there is no node to lock: the uniqueness constraint refuses the second writer."""
        graph.candidate(_GEO, new=1.4, prior=None)

        def other_caller_commits_first() -> None:
            graph.store(_GEO, 1.4)
            graph.changes.append(
                {
                    "tenant": _TENANT,
                    "dimension": _GEO,
                    "recalculation_id": _RID,
                    "change_kind": KIND_ADMISSION,
                    "change_id": "other-change",
                    "approver": "someone else",
                    "new_weight": 1.4,
                    "recorded_at": "t-other",
                }
            )

        graph.committed_elsewhere = other_caller_commits_first
        graph.raise_on_change = ConstraintError("admission_key already exists")

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weights_already_admitted"
        assert _detail(reply, _GEO)["change_id"] == "other-change"
        assert (graph.transactions, graph.commits) == (2, 0)
        assert len(graph.records(KIND_ADMISSION)) == 1

    async def test_endless_collisions_end_in_a_store_error_not_a_raw_constraint_error(
        self, graph: _Graph, spec: Any
    ) -> None:
        graph.candidate(_GEO, new=1.4, prior=None)
        graph.constraints = set(signal_weights.ADMISSION_CONSTRAINTS)
        attempts: list[int] = []

        async def always_refused(function: Any, plan: Any, database: str | None = None) -> Any:
            attempts.append(1)
            raise ConstraintError("admission_key already exists")

        graph.execute_write = always_refused  # type: ignore[method-assign]
        with pytest.raises(WeightAdmissionStoreError, match="kept colliding") as refusal:
            await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert len(attempts) == weight_admission.WRITE_ATTEMPTS == 3
        assert isinstance(refusal.value.__cause__, ConstraintError)

    async def test_an_established_database_runs_no_schema_statement(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.constraints = set(signal_weights.ADMISSION_CONSTRAINTS)

        assert (await admit_candidate(graph, spec, _request()))["status"] == "weights_admitted"  # type: ignore[arg-type]
        assert graph.constraint_statements == 0

    async def test_duplicate_weight_nodes_stop_the_admission_before_any_schema_statement(
        self, graph: _Graph, spec: Any
    ) -> None:
        """One weight per dimension cannot be promised: asked first, so the server is never made to refuse it."""
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.store(_PRICE, 2.0)
        graph.candidate(_GEO, new=1.4)

        with pytest.raises(WeightAdmissionStoreError, match="1 dimension.s. store more than one DimensionWeight node"):
            await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert (graph.constraint_statements, graph.transactions) == (0, 0)
        assert graph.weight(_GEO) == 1.0
        assert graph.records(KIND_ADMISSION) == []

    async def test_a_constraint_the_store_refuses_stops_the_admission(self, graph: _Graph, spec: Any) -> None:
        """Whatever the reason the store will not create a constraint, nothing is admitted without it."""
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.raise_on_constraint = ClientError("ConstraintCreationFailed")

        with pytest.raises(WeightAdmissionStoreError, match="ceg_dimension_weight_identity") as refusal:
            await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert isinstance(refusal.value.__cause__, ClientError)
        assert graph.transactions == 0
        assert graph.weight(_GEO) == 1.0
        assert graph.records(KIND_ADMISSION) == []

    async def test_the_writing_statement_refuses_a_weight_that_moved_after_the_read(
        self, graph: _Graph, spec: Any
    ) -> None:
        """Defence in depth: the statement's own compare-and-set, should the read ever be stale."""
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, new=0.7)

        def weight_moves() -> None:
            graph.nodes[0]["weight"] = 2.2

        graph.before_change = weight_moves

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weight_admission_refused"
        assert _verdicts(reply) == {_GEO: "stale", _PRICE: "admissible"}
        assert graph.commits == 0
        assert graph.records(KIND_ADMISSION) == []
        assert graph.weight(_PRICE) == 1.0

    async def test_two_stored_nodes_for_one_dimension_are_ambiguous(self, graph: _Graph, spec: Any) -> None:
        """A request refused for another dimension is judged from a plain read, which names the duplicate."""
        graph.store(_GEO, 1.0)
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, status="uniform_scores")

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert _detail(reply, _GEO) == {"dimension": _GEO, "verdict": "stored_weight_ambiguous", "stored_nodes": 2}
        assert [n["weight"] for n in graph.nodes] == [1.0, 1.0]
        assert graph.transactions == 0

    @pytest.mark.parametrize("recalculation_id", ["no-such-recalculation", "theirs"])
    async def test_another_tenants_recalculation_is_one_that_does_not_exist(
        self, graph: _Graph, spec: Any, recalculation_id: str
    ) -> None:
        graph.candidate(_GEO, tenant="another-tenant", recalculation_id="theirs")
        request = WeightAdmissionRequest(KIND_ADMISSION, recalculation_id, None, "ops", "ok")

        with pytest.raises(WeightAdmissionRequestError) as refusal:
            await admit_candidate(graph, spec, request)  # type: ignore[arg-type]

        assert str(refusal.value) == f"No recorded recalculation {recalculation_id!r} for this tenant"
        assert graph.statements == ["records"]
        assert graph.nodes == []


# ── Revert ───────────────────────────────────────────────────────────────────


class TestRevert:
    async def test_writes_the_recorded_prior_back_as_a_new_record(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0, confidence=0.5, ci_width=0.5)
        graph.candidate(_GEO, new=1.4)
        admitted = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        admission_before = dict(graph.records(KIND_ADMISSION)[0])

        reply = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        assert reply["status"] == "weights_reverted"
        assert reply["persisted"] is True
        assert reply["dimensions"] == [
            {
                "dimension": _GEO,
                "verdict": "reverted",
                "reverts_change_id": admitted["change_id"],
                "prior_weight": 1.4,
                "new_weight": 1.0,
            }
        ]
        (node,) = graph.nodes
        assert (node["weight"], node["confidence"], node["ci_width"]) == (1.0, 0.5, 0.5)
        assert graph.records(KIND_ADMISSION) == [admission_before]
        (revert,) = graph.records(KIND_REVERT)
        assert revert["reverts_change_id"] == admitted["change_id"]
        assert revert["change_id"] == reply["change_id"] != admitted["change_id"]
        assert (revert["prior_weight"], revert["new_weight"]) == (1.4, 1.0)
        assert revert["admission_key"] == f"{_TENANT}|{_RID}|{_GEO}|revert"
        assert revert["method"] == "revert/v1"
        assert revert["applied"] is True
        assert (revert["approver"], revert["reason"]) == ("ops lead", "reviewed the lift")

    async def test_reverting_a_first_write_removes_the_weight_again(self, graph: _Graph, spec: Any) -> None:
        graph.candidate(_GEO, new=1.4, prior=None)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        reply = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        assert _detail(reply, _GEO)["new_weight"] is None
        assert graph.weight(_GEO) is None
        assert "new_weight" not in graph.records(KIND_REVERT)[0]

    async def test_a_weight_changed_since_the_admission_is_not_reverted(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, new=0.7)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        graph.nodes[0]["weight"] = 2.0  # something else moved it

        reply = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        assert reply["status"] == "weight_revert_refused"
        assert reply["persisted"] is False
        assert _detail(reply, _GEO) == {
            "dimension": _GEO,
            "verdict": "weight_changed_since_admission",
            "stored_weight": 2.0,
            "admitted_weight": 1.4,
            "later_change_applied": False,
        }
        assert _verdicts(reply)[_PRICE] == "revertible"
        assert (graph.weight(_GEO), graph.weight(_PRICE)) == (2.0, 0.7)
        assert graph.records(KIND_REVERT) == []

    async def test_a_later_applied_change_that_left_the_same_value_is_not_discarded(
        self, graph: _Graph, spec: Any
    ) -> None:
        """The admission must be the newest change applied to the dimension, not merely equal in value."""
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=3.0)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        # An approved automatic recalculation lands on the same clamped value afterwards.
        graph.changes.append(
            {
                "tenant": _TENANT,
                "dimension": _GEO,
                "recalculation_id": "later-recalculation",
                "prior_weight": 3.0,
                "new_weight": 3.0,
                "applied": True,
            }
        )

        reply = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        assert reply["status"] == "weight_revert_refused"
        assert _detail(reply, _GEO) == {
            "dimension": _GEO,
            "verdict": "weight_changed_since_admission",
            "stored_weight": 3.0,
            "admitted_weight": 3.0,
            "later_change_applied": True,
        }
        assert graph.weight(_GEO) == 3.0
        assert graph.records(KIND_REVERT) == []

    async def test_reverting_twice_writes_once(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        first = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        second = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        assert second["status"] == "weights_already_reverted"
        assert second["persisted"] is False
        assert _detail(second, _GEO)["change_id"] == first["change_id"]
        assert len(graph.records(KIND_REVERT)) == 1
        assert graph.weight(_GEO) == 1.0

    async def test_a_reverted_candidate_is_closed(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        reverted = await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]

        reply = await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]

        assert reply["status"] == "weight_admission_refused"
        detail = _detail(reply, _GEO)
        assert detail["verdict"] == "admission_reverted"
        assert detail["change_id"] == reverted["change_id"]
        assert graph.weight(_GEO) == 1.0
        assert len(graph.records(KIND_ADMISSION)) == 1

    async def test_a_subset_is_reverted_and_an_unadmitted_dimension_refuses(self, graph: _Graph, spec: Any) -> None:
        graph.store(_GEO, 1.0)
        graph.store(_PRICE, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, new=0.7)
        await admit_candidate(graph, spec, _request(dimensions=(_GEO,)))  # type: ignore[arg-type]

        refused = await revert_admission(graph, spec, _request(KIND_REVERT, (_GEO, _PRICE)))  # type: ignore[arg-type]
        assert refused["status"] == "weight_revert_refused"
        assert _verdicts(refused) == {_GEO: "revertible", _PRICE: "not_admitted"}
        assert graph.weight(_GEO) == 1.4

        reply = await revert_admission(graph, spec, _request(KIND_REVERT, (_GEO,)))  # type: ignore[arg-type]
        assert _verdicts(reply) == {_GEO: "reverted"}
        assert (graph.weight(_GEO), graph.weight(_PRICE)) == (1.0, 1.0)

    async def test_a_prior_outside_the_bounds_is_not_written_back(self, graph: _Graph) -> None:
        graph.store(_GEO, 4.0)  # stored under an earlier, wider spec
        graph.candidate(_GEO, new=1.4, prior=4.0)
        await admit_candidate(graph, _spec_with_dimensions(), _request())  # type: ignore[arg-type]

        reply = await revert_admission(graph, _spec_with_dimensions(), _request(KIND_REVERT))  # type: ignore[arg-type]

        assert _detail(reply, _GEO)["verdict"] == "weight_out_of_bounds"
        assert graph.weight(_GEO) == 1.4

    @pytest.mark.parametrize("recalculation_id", ["no-such-recalculation", "theirs", _RID])
    async def test_nothing_admitted_is_nothing_to_revert(self, graph: _Graph, spec: Any, recalculation_id: str) -> None:
        """Unknown, another tenant's, or recorded but never admitted: the same refusal, nothing read further."""
        graph.candidate(_GEO)
        graph.changes.append(
            {"tenant": "another-tenant", "dimension": _GEO, "recalculation_id": "theirs", "change_kind": "admission"}
        )
        request = WeightAdmissionRequest(KIND_REVERT, recalculation_id, None, "ops", "ok")

        with pytest.raises(WeightAdmissionRequestError) as refusal:
            await revert_admission(graph, spec, request)  # type: ignore[arg-type]

        assert str(refusal.value) == f"No admission of recalculation {recalculation_id!r} is recorded for this tenant"
        assert graph.transactions == 0


class TestWeightlessNode:
    """A reverted first admission leaves a DimensionWeight node with no weight: every reader sees nothing stored."""

    async def test_the_calculator_reads_no_weight_for_it(self, spec: Any) -> None:
        from unittest.mock import AsyncMock, MagicMock

        from engine.feedback.signal_weights import SignalWeightCalculator

        driver = MagicMock()
        driver.execute_query = AsyncMock(
            return_value=[{"dimension": _GEO, "weight": None}, {"dimension": _PRICE, "weight": 0.8}]
        )
        calculator = SignalWeightCalculator(driver, spec)

        assert await calculator.get_current_weights() == {_PRICE: 0.8}
        assert await calculator._stored_weights() == {_PRICE: 0.8}

        driver.execute_query = AsyncMock(return_value=[{"dimension": _GEO, "weight": None}])
        assert await calculator.get_current_weights() == {_GEO: 1.0, _PRICE: 1.0}  # the baseline, as with no node

    async def test_the_next_candidate_records_no_prior_and_is_admissible(self, graph: _Graph, spec: Any) -> None:
        graph.candidate(_GEO, new=1.4, prior=None)
        await admit_candidate(graph, spec, _request())  # type: ignore[arg-type]
        await revert_admission(graph, spec, _request(KIND_REVERT))  # type: ignore[arg-type]
        assert graph.weight(_GEO) is None
        graph.candidate(_GEO, new=1.2, prior=None, recalculation_id="recalc-2")

        reply = await admit_candidate(  # type: ignore[arg-type]
            graph, spec, WeightAdmissionRequest(KIND_ADMISSION, "recalc-2", None, "ops", "second review")
        )

        assert reply["status"] == "weights_admitted"
        assert graph.weight(_GEO) == 1.2
        assert len(graph.nodes) == 1


# ── Statements ───────────────────────────────────────────────────────────────


class TestStatements:
    def test_the_write_is_the_applied_write_with_a_compare_and_set(self) -> None:
        change = signal_weights.ADMISSION_CHANGE_CYPHER
        assert "MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})" in change
        assert (
            "WHERE (prior_weight IS NULL AND row.expected_weight IS NULL) OR prior_weight = row.expected_weight"
            in change
        )
        assert "SET dw.weight = row.weight" in change
        assert "CREATE (c:DimensionWeightChange {" in change
        assert "applied: true, recorded_at: datetime()" in change
        for parameter in ("$tenant", "$recalculation_id", "$change_kind", "$change_id", "$approver", "$reason"):
            assert parameter in change
        # The lock is the applied recalculation's own statement, sent on its own before any read.
        assert signal_weights.ADMISSION_LOCK_CYPHER is signal_weights._APPLIED_LOCK_CYPHER

    def test_no_statement_changes_a_recorded_change(self) -> None:
        """Append-only: a candidate, an admission and a revert are each created once and never touched."""
        for statement in (
            signal_weights.ADMISSION_CHANGE_CYPHER,
            signal_weights.ADMISSION_STATE_CYPHER,
            signal_weights.RECALCULATION_RECORDS_CYPHER,
        ):
            assert not re.search(r"\b(SET|REMOVE|DELETE)\s+(c|rec|prev)\b", statement)
            assert "MERGE (c" not in statement
            assert "DETACH" not in statement
        constraints = signal_weights.ADMISSION_CONSTRAINTS
        assert "REQUIRE c.admission_key IS UNIQUE" in constraints["ceg_weight_admission_key"]
        assert "REQUIRE (dw.tenant, dw.dimension) IS UNIQUE" in constraints["ceg_dimension_weight_identity"]
        for name, statement in constraints.items():
            assert statement.startswith(f"CREATE CONSTRAINT {name} IF NOT EXISTS ")
        assert "$names" in signal_weights.ADMISSION_CONSTRAINTS_PRESENT_CYPHER

    def test_every_read_is_scoped_to_the_tenant(self) -> None:
        assert "{tenant: $tenant, recalculation_id: $recalculation_id}" in signal_weights.RECALCULATION_RECORDS_CYPHER
        state = signal_weights.ADMISSION_STATE_CYPHER
        assert "(dw:DimensionWeight {dimension: dimension, tenant: $tenant})" in state
        assert "tenant: $tenant, recalculation_id: $recalculation_id, dimension: dimension" in state

    def test_the_module_sends_no_statement_of_its_own(self) -> None:
        """Every statement lives beside the other DimensionWeightChange writers, in signal_weights."""
        source = Path(weight_admission.__file__).read_text(encoding="utf-8")
        assert "DimensionWeightChange {" not in source
        assert not re.search(r"\b(MATCH|MERGE|CREATE|UNWIND)\s*\(", source)
