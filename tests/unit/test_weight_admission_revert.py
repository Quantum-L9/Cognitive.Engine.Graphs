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

Reverting an admitted weight candidate (WP5, FEATURE_GATES §34).

A revert writes the prior recorded by the admission back as a new applied
record, only while the admission is the newest change applied to the dimension
and the stored weight is the admitted one. Judged against the in-memory
stand-in of ``tests/unit/test_weight_admission.py``; the Neo4j proof is
``tests/integration/test_weight_admission.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.feedback.weight_admission import (
    KIND_ADMISSION,
    KIND_REVERT,
    WeightAdmissionRequest,
    WeightAdmissionRequestError,
    admit_candidate,
    revert_admission,
)
from tests.unit.test_signal_weights import _spec_with_dimensions
from tests.unit.test_weight_admission import _GEO, _PRICE, _RID, _TENANT, _detail, _Graph, _request, _verdicts

pytestmark = pytest.mark.unit


@pytest.fixture
def graph() -> _Graph:
    return _Graph()


@pytest.fixture
def spec() -> Any:
    return _spec_with_dimensions()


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
