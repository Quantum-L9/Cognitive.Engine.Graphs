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

The request forms of ``apply_weight_proposal`` and the text of the admission statements (WP5, §34).

Pure checks: which form a payload is, what a malformed request is refused for,
and what the statements in ``engine/feedback/signal_weights.py`` may and may
not do (tenant-keyed reads, a compare-and-set write, no change to a recorded
``DimensionWeightChange``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from engine.feedback import signal_weights, weight_admission
from engine.feedback.weight_admission import (
    KIND_ADMISSION,
    KIND_REVERT,
    WeightAdmissionRequest,
    WeightAdmissionRequestError,
    parse_request,
    request_form,
)

pytestmark = pytest.mark.unit

_RID = "recalc-1"
_GEO = "geo_score"
_PRICE = "price_score"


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
