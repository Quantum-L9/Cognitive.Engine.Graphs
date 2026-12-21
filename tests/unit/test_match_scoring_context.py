"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, feedback, outcomes, scoring-context]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_match_scoring_context.py
Unit tests for engine.feedback.match_scoring_context: the scoring context a
recorded match holds for one candidate.

Coverage:
  - The context of a recommended candidate, with and without the evaluation
    block (effective weights are taken only when the match recorded them)
  - The candidate is found by its declared id property inside the row's
    ``candidate`` map, with Cypher's equality (a string is never a number)
  - None, never a guess: candidate not served, served twice, gate-excluded,
    abstained, unscored; a non-finite or non-numeric score or weight; a
    malformed evaluation block; a body that is not a match body
  - Rank and count are over the recommended rows
  - The returned shapes are the ones the outcome node writer accepts
  - The evaluation id and spec digest shapes are handle_match's own
  - contradicts_outcome: an outcome naming another spec revision, evaluation or
    direction takes nothing; an unstated or unrecorded value decides nothing
  - fingerprint_with_context: the record replaces the caller's scores,
    dimensions and count, the weights only when recorded; other keys stay
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from typing import Any, ClassVar

import pytest

from engine.config.settings import settings
from engine.feedback import match_scoring_context as msc
from engine.feedback.match_scoring_context import MatchScoringContext, scoring_context_for_candidate
from engine.models.outcomes import decode_outcome_map
from engine.packet.packet_store import RecordedMatch

pytestmark = pytest.mark.unit

PACKET_ID = "550e8400-e29b-41d4-a716-446655440000"
EVALUATION_ID = "e_" + "a" * 64
SPEC_DIGEST = "sha256:" + "b" * 64
ID_PROPERTY = "depot_id"


def _row(candidate_id: Any, score: Any, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "candidate": {ID_PROPERTY: candidate_id, "name": f"node {candidate_id}"},
        "score": score,
        "dimension_scores": {"geo": 0.8, "capacity": 0.25},
    }
    row.update(extra)
    return row


def _body(*, evaluation: bool = True) -> dict[str, Any]:
    body: dict[str, Any] = {
        "status": "success",
        "query_id": "q_0123456789ab",
        "match_direction": "window_to_depot",
        "total_candidates": 3,
        "candidates": [
            _row("depot-1", 0.91),
            _row("depot-2", 0.74, dimension_scores={"geo": 0.5, "capacity": 1}),
            _row("depot-3", 0.4),
        ],
        "scoring_meta": {"weights_used": {"geo": 0.6, "capacity": 0.4}, "normalization_applied": False},
    }
    if evaluation:
        body["evaluation"] = {
            "evaluation_id": EVALUATION_ID,
            "spec_digest": SPEC_DIGEST,
            "served_revision": {"sha256": "b" * 64},
        }
    return body


def _recorded(body: dict[str, Any]) -> RecordedMatch:
    return RecordedMatch(packet_id=PACKET_ID, created_at=datetime(2026, 12, 20, tzinfo=UTC), data=body)


def _context(body: dict[str, Any], candidate_id: Any = "depot-2", **kwargs: Any) -> MatchScoringContext | None:
    kwargs.setdefault("id_properties", [ID_PROPERTY])
    return scoring_context_for_candidate(_recorded(body), candidate_id, **kwargs)


class TestRecommendedCandidate:
    def test_context_with_recorded_effective_weights(self) -> None:
        context = _context(_body())

        assert context == MatchScoringContext(
            active_dimensions=["capacity", "geo"],
            dimension_scores={"geo": 0.5, "capacity": 1.0},
            dimension_weights={"geo": 0.6, "capacity": 0.4},
            weights_recorded=True,
            spec_digest=SPEC_DIGEST,
            evaluation_id=EVALUATION_ID,
            candidate_count=3,
            candidate_rank=2,
            match_packet_id=PACKET_ID,
        )

    def test_without_evaluation_block_the_weights_are_not_taken(self) -> None:
        """Then ``weights_used`` echoes the request's weights, not the coefficients the score used."""
        context = _context(_body(evaluation=False))

        assert context is not None
        assert context.dimension_weights == {}
        assert context.weights_recorded is False
        assert context.spec_digest is None
        assert context.evaluation_id is None
        assert context.dimension_scores == {"geo": 0.5, "capacity": 1.0}
        assert context.active_dimensions == ["capacity", "geo"]
        assert context.candidate_rank == 2

    def test_scores_are_that_candidates_own(self) -> None:
        first = _context(_body(), "depot-1")
        third = _context(_body(), "depot-3")

        assert first is not None
        assert third is not None
        assert first.dimension_scores == {"geo": 0.8, "capacity": 0.25}
        assert (first.candidate_rank, third.candidate_rank) == (1, 3)

    def test_integer_scores_become_floats(self) -> None:
        context = _context(_body())

        assert context is not None
        assert isinstance(context.dimension_scores["capacity"], float)

    def test_row_without_projected_dimensions_keeps_the_rest(self) -> None:
        """match_dimension_projection off: rows carry no dimension_scores."""
        body = _body()
        for row in body["candidates"]:
            del row["dimension_scores"]

        context = _context(body)

        assert context is not None
        assert context.dimension_scores == {}
        assert context.active_dimensions == ["capacity", "geo"]  # from the recorded effective weights
        assert context.dimension_weights == {"geo": 0.6, "capacity": 0.4}

    def test_context_is_immutable(self) -> None:
        from pydantic import ValidationError

        context = _context(_body())
        assert context is not None
        with pytest.raises(ValidationError):
            context.candidate_rank = 1  # type: ignore[misc]

    def test_recorded_body_is_not_modified(self) -> None:
        body = _body()
        before = copy.deepcopy(body)

        _context(body)

        assert body == before


class TestCandidateIdentity:
    def test_candidate_not_served_has_no_context(self) -> None:
        assert _context(_body(), "depot-99") is None

    def test_id_is_read_from_the_declared_property_only(self) -> None:
        body = _body()
        body["candidates"][1]["candidate"] = {"entity_id": "depot-2", "name": "depot-2"}

        assert _context(body) is None
        assert _context(body, id_properties=["entity_id"]) is not None

    def test_one_of_several_declared_properties(self) -> None:
        context = _context(_body(), id_properties=["cave_id", ID_PROPERTY])

        assert context is not None
        assert context.candidate_rank == 2

    def test_candidate_served_twice_is_never_guessed(self) -> None:
        body = _body()
        body["candidates"].append(_row("depot-2", 0.1))

        assert _context(body) is None

    def test_two_properties_naming_two_rows_is_ambiguous(self) -> None:
        body = _body()
        body["candidates"][0]["candidate"]["legacy_id"] = "depot-2"

        assert _context(body, id_properties=[ID_PROPERTY, "legacy_id"]) is None

    @pytest.mark.parametrize(
        ("stored", "asked", "found"),
        [
            ("7", "7", True),
            (7, 7, True),
            (7, 7.0, True),
            ("7", 7, False),  # Cypher: a string never equals a number
            (7, "7", False),
            (1, True, False),
            (True, True, False),
            (None, None, False),
            ("depot-2", ["depot-2"], False),
        ],
    )
    def test_equality_is_cyphers(self, stored: Any, asked: Any, found: bool) -> None:
        body = _body()
        body["candidates"][1]["candidate"][ID_PROPERTY] = stored

        assert (_context(body, asked) is not None) is found

    @pytest.mark.parametrize("id_properties", [[], [""], [None]])
    def test_no_usable_id_property(self, id_properties: list[Any]) -> None:
        assert _context(_body(), id_properties=id_properties) is None

    def test_row_without_a_candidate_map_is_skipped(self) -> None:
        body = _body()
        body["candidates"].insert(0, {"candidate": "depot-2", "score": 0.99})
        body["candidates"].insert(0, "depot-2")

        context = _context(body)

        assert context is not None
        assert context.dimension_scores == {"geo": 0.5, "capacity": 1.0}


class TestNotRecommended:
    def test_gate_excluded_row_has_no_context(self) -> None:
        """AG-04R: an excluded candidate is reported for diagnosis, never ranked."""
        body = _body()
        body["candidates"].append(
            {
                "candidate": {ID_PROPERTY: "depot-9"},
                "score": None,
                "eligible": False,
                "rank": None,
                "failed_gates": [{"gate_id": "capacity_floor"}],
                "feature_contributions": [],
            }
        )

        assert _context(body, "depot-9") is None

    def test_abstained_row_has_no_context(self) -> None:
        """GR-KNOWN: an abstained row keeps a partial score and is withheld from the ranking."""
        body = _body()
        body["candidates"][1].update(eligible=False, rank=None, abstained="insufficient_evidence")

        assert _context(body) is None

    @pytest.mark.parametrize("score", [None, "0.7", True, float("nan"), float("inf")])
    def test_row_without_a_finite_score_has_no_context(self, score: Any) -> None:
        body = _body()
        body["candidates"][1]["score"] = score

        assert _context(body) is None

    def test_rank_and_count_skip_rows_that_were_not_recommended(self) -> None:
        body = _body()
        body["candidates"][0].update(eligible=False, rank=None, abstained="insufficient_evidence")
        body["candidates"].append({"candidate": {ID_PROPERTY: "depot-9"}, "score": None, "eligible": False})
        body["total_candidates"] = 2

        context = _context(body)

        assert context is not None
        assert context.candidate_rank == 1
        assert context.candidate_count == 2

    @pytest.mark.parametrize("total", [None, "3", True, -1, 2, 2.0])
    def test_unusable_total_falls_back_to_the_recommended_rows(self, total: Any) -> None:
        body = _body()
        body["total_candidates"] = total

        context = _context(body)

        assert context is not None
        assert context.candidate_count == 3


class TestGarbageIsDropped:
    @pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf"), None, "0.5", True, [0.5]])
    def test_non_finite_dimension_score(self, score: Any) -> None:
        body = _body()
        body["candidates"][1]["dimension_scores"]["geo"] = score

        assert _context(body) is None

    @pytest.mark.parametrize("scores", ["{}", [0.5, 1.0], 0.5, {7: 0.5}])
    def test_dimension_scores_of_another_shape(self, scores: Any) -> None:
        body = _body()
        body["candidates"][1]["dimension_scores"] = scores

        assert _context(body) is None

    def test_another_candidates_bad_score_does_not_cost_this_one_its_context(self) -> None:
        body = _body()
        body["candidates"][0]["dimension_scores"]["geo"] = float("nan")

        assert _context(body) is not None

    @pytest.mark.parametrize("weight", [float("nan"), float("inf"), None, "0.6", True])
    def test_non_finite_recorded_weight(self, weight: Any) -> None:
        body = _body()
        body["scoring_meta"]["weights_used"]["geo"] = weight

        assert _context(body) is None

    @pytest.mark.parametrize("weights", [None, [0.6, 0.4], "geo"])
    def test_recorded_weights_of_another_shape(self, weights: Any) -> None:
        body = _body()
        body["scoring_meta"]["weights_used"] = weights

        assert _context(body) is None

    def test_unrecorded_weights_are_not_inspected(self) -> None:
        body = _body(evaluation=False)
        body["scoring_meta"]["weights_used"] = {"geo": "caller text"}

        context = _context(body)

        assert context is not None
        assert context.dimension_weights == {}

    @pytest.mark.parametrize(
        "evaluation",
        [
            {},
            "e_" + "a" * 64,
            [],
            {"evaluation_id": EVALUATION_ID},
            {"spec_digest": SPEC_DIGEST},
            {"evaluation_id": "e_short", "spec_digest": SPEC_DIGEST},
            {"evaluation_id": EVALUATION_ID, "spec_digest": "b" * 64},
            {"evaluation_id": EVALUATION_ID.upper(), "spec_digest": SPEC_DIGEST},
            {"evaluation_id": 7, "spec_digest": SPEC_DIGEST},
        ],
    )
    def test_malformed_evaluation_block(self, evaluation: Any) -> None:
        body = _body()
        body["evaluation"] = evaluation

        assert _context(body) is None

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"error": "handler_failed"},
            {"candidates": "depot-2", "scoring_meta": {}},
            {"candidates": [], "scoring_meta": None},
            {"candidates": None, "scoring_meta": {}},
        ],
    )
    def test_body_that_is_not_a_match_body(self, body: dict[str, Any]) -> None:
        assert _context(body) is None


class TestOutcomeWriterAcceptsTheShapes:
    """The context is what handle_outcomes' one writer already takes as a fingerprint."""

    def test_fingerprint_built_from_the_context_is_written_unchanged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from engine.handlers import _build_outcome_write, _candidate_id_property
        from tests.fixtures.domain_contracts import synthetic_loader

        monkeypatch.setattr(settings, "outcome_schema_unified", True)
        monkeypatch.setattr(settings, "outcome_map_json_encoding", True)
        monkeypatch.setattr(settings, "spec_declared_candidate_id", True)
        tenant, direction = "orbital-logistics", "window_to_depot"
        spec = synthetic_loader().load_domain(tenant)
        labels = [c.label for c in spec.matchentities.candidate if c.matchdirection == direction]
        id_property = _candidate_id_property(spec, labels[0])
        body = _body()
        for row in body["candidates"]:
            row["candidate"] = {id_property: row["candidate"][ID_PROPERTY]}

        context = scoring_context_for_candidate(_recorded(body), "depot-2", id_properties=[id_property])

        assert context is not None
        _cypher, parameters = _build_outcome_write(
            spec,
            tenant,
            outcome_id="outcome-1",
            match_id=body["query_id"],
            candidate_id="depot-2",
            outcome="success",
            value=None,
            fingerprint={
                "match_direction": direction,
                "active_dimensions": context.active_dimensions,
                "dimension_weights": context.dimension_weights,
                "candidate_count": context.candidate_count,
                "dimension_scores": context.dimension_scores,
            },
            create_resulted_in=True,
        )
        assert parameters["active_dimensions"] == ["capacity", "geo"]
        assert parameters["candidate_count"] == 3
        assert decode_outcome_map(parameters["dimension_weights"]) == {"geo": 0.6, "capacity": 0.4}
        assert decode_outcome_map(parameters["dimension_scores"]) == {"geo": 0.5, "capacity": 1.0}

    def test_context_survives_a_json_round_trip(self) -> None:
        context = _context(_body())

        assert context is not None
        assert MatchScoringContext.model_validate(json.loads(context.model_dump_json())) == context


class TestEvaluationShapesAreHandleMatchsOwn:
    def test_patterns_equal_the_outcome_binding_patterns(self) -> None:
        from engine.handlers import _EVALUATION_ID_PATTERN, _SPEC_DIGEST_PATTERN

        # One definition since WP3 phase B (handlers compiles these); the shapes stay pinned here.
        assert _EVALUATION_ID_PATTERN.pattern == msc.EVALUATION_ID_PATTERN == r"^e_[0-9a-f]{64}$"
        assert _SPEC_DIGEST_PATTERN.pattern == msc.SPEC_DIGEST_PATTERN == r"^sha256:[0-9a-f]{64}$"

    def test_a_minted_evaluation_block_is_accepted(self) -> None:
        from engine.handlers import _match_evaluation_coordinates

        body = _body()
        body["evaluation"] = _match_evaluation_coordinates(
            "orbital-logistics",
            {"sha256": "c" * 64},  # type: ignore[typeddict-item]
            {"match_direction": "window_to_depot", "query": {}, "top_n": 10, "weights": {}},
        )

        context = _context(body)

        assert context is not None
        assert context.spec_digest == "sha256:" + "c" * 64
        assert context.evaluation_id == body["evaluation"]["evaluation_id"]


def _guard(context: MatchScoringContext, **claims: Any) -> str | None:
    stated = {"claimed_direction": None, "claimed_spec_digest": None, "claimed_evaluation_id": None, **claims}
    return msc.contradicts_outcome(context, recorded_direction="window_to_depot", **stated)


class TestContradictsOutcome:
    """An outcome that states another revision, evaluation or direction takes nothing from the record."""

    def test_an_outcome_that_states_nothing_contradicts_nothing(self) -> None:
        context = _context(_body())
        assert context is not None
        assert _guard(context) is None

    def test_agreeing_claims_contradict_nothing(self) -> None:
        context = _context(_body())
        assert context is not None
        agreed = _guard(
            context,
            claimed_direction="window_to_depot",
            claimed_spec_digest=SPEC_DIGEST,
            claimed_evaluation_id=EVALUATION_ID,
        )
        assert agreed is None

    @pytest.mark.parametrize(
        ("claims", "reason"),
        [
            ({"claimed_spec_digest": "sha256:" + "0" * 64}, "spec_digest_mismatch"),
            ({"claimed_evaluation_id": "e_" + "0" * 64}, "evaluation_id_mismatch"),
            ({"claimed_direction": "depot_to_window"}, "match_direction_mismatch"),
            # The revision is named first: it is the reason that matters most to whoever reads the log line.
            (
                {"claimed_spec_digest": "sha256:" + "0" * 64, "claimed_direction": "depot_to_window"},
                "spec_digest_mismatch",
            ),
        ],
    )
    def test_a_differing_claim_is_a_contradiction(self, claims: dict[str, Any], reason: str) -> None:
        context = _context(_body())
        assert context is not None
        assert _guard(context, **claims) == reason

    def test_a_record_without_evaluation_coordinates_cannot_contradict_a_binding(self) -> None:
        context = _context(_body(evaluation=False))
        assert context is not None
        assert context.spec_digest is None
        assert _guard(context, claimed_spec_digest=SPEC_DIGEST, claimed_evaluation_id=EVALUATION_ID) is None

    def test_a_claim_that_is_not_a_string_decides_nothing(self) -> None:
        context = _context(_body())
        assert context is not None
        assert _guard(context, claimed_spec_digest=7, claimed_evaluation_id=["e_"]) is None


class TestFingerprintWithContext:
    """The record replaces the caller's scoring claims; every other key is the caller's."""

    CALLER: ClassVar[dict[str, Any]] = {
        "dimension_scores": {"invented": 1.0},
        "active_dimensions": ["invented"],
        "candidate_count": 99,
        "dimension_weights": {"invented": 1.0},
        "gates_passed": ["g1"],
        "match_direction": "window_to_depot",
        "was_selected": True,
    }

    def test_the_record_is_authoritative_for_scores_dimensions_and_count(self) -> None:
        context = _context(_body())
        assert context is not None
        merged = msc.fingerprint_with_context(self.CALLER, context)
        assert merged == {
            "dimension_scores": {"geo": 0.5, "capacity": 1.0},
            "active_dimensions": ["capacity", "geo"],
            "candidate_count": 3,
            "dimension_weights": {"geo": 0.6, "capacity": 0.4},
            "gates_passed": ["g1"],
            "match_direction": "window_to_depot",
            "was_selected": True,
        }
        assert self.CALLER["candidate_count"] == 99  # input untouched

    def test_unrecorded_weights_leave_the_callers_value(self) -> None:
        context = _context(_body(evaluation=False))
        assert context is not None
        assert msc.fingerprint_with_context(self.CALLER, context)["dimension_weights"] == {"invented": 1.0}
        assert "dimension_weights" not in msc.fingerprint_with_context({}, context)

    def test_a_record_without_scores_removes_the_callers(self) -> None:
        body = _body()
        del body["candidates"][1]["dimension_scores"]
        context = _context(body)
        assert context is not None
        merged = msc.fingerprint_with_context(self.CALLER, context)
        assert "dimension_scores" not in merged
        assert merged["active_dimensions"] == ["capacity", "geo"]

    def test_reply_words_cover_every_source(self) -> None:
        assert msc.REPLY_BY_SOURCE == {"ceg_recorded_match": "recorded", "caller": "caller", "none": "none"}
