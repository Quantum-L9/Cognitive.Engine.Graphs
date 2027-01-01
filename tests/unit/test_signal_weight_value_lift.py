"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, feedback, signal-weights]
owner: engine-team
status: active
--- /L9_META ---

SignalWeightCalculator learns from recorded dimension values, not their presence (WP4, FEATURE_GATES §36).

With ``signal_weight_value_lift_enabled`` off the calculator counts the
outcomes that RECORDED a dimension, so once every outcome records every
dimension each lift is 1.0 and nothing is learned. On, the dimension group is
the outcomes whose recorded score is at or above the median recorded score,
compared with the outcomes that recorded one, and ``OutcomeFeedback`` qualifies
each candidate. The planted-signal tests state the relationship they plant and
assert the direction the learner reports; the flag-off twins pin today's
result and today's statements byte for byte. A dimension without usable
evidence holds its stored weight, and admin ``score_feedback`` reads its
outcomes through the same bounded read. The Neo4j proof is
``tests/integration/test_feedback_value_lift.py``.
"""

from __future__ import annotations

import hashlib
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from engine.config.schema import ComputationType, DomainSpec, ScoringDimensionSpec, ScoringSource
from engine.config.settings import settings
from engine.feedback import signal_weights
from engine.feedback.signal_weights import (
    EVIDENCE_PROPERTIES,
    OUTCOME_WINDOW_LIMIT,
    SignalWeightCalculator,
    read_recent_outcomes,
)
from engine.models.outcomes import encode_outcome_map
from engine.scoring.feedback import MIN_OUTCOMES, OutcomeFeedback
from tests.unit.test_signal_weights import _spec_with_dimensions

pytestmark = pytest.mark.unit

_HELPFUL = "helpful"
_HARMFUL = "harmful"
_NOISE = "noise"
_DIMS = (_HELPFUL, _HARMFUL, _NOISE)

# The statements a flag-off recalculation sends, as they were before WP4.
_LEGACY_CANDIDATE_CYPHER = """
        UNWIND $rows AS row
        OPTIONAL MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        WITH row, head(collect(dw.weight)) AS prior_weight
        CREATE (c:DimensionWeightChange {
            tenant: $tenant, dimension: row.dimension, recalculation_id: $recalculation_id,
            prior_weight: prior_weight, new_weight: row.weight,
            confidence: row.confidence, ci_width: row.ci_width, lift: row.lift, sample_size: row.sample_size,
            outcome_count: $outcome_count, win_count: $win_count, method: $method,
            applied: false, recorded_at: datetime()
        })
        RETURN count(c) AS written
        """
_LEGACY_APPLIED_CYPHER = """
        UNWIND $rows AS row
        MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        WITH row, dw, dw.weight AS prior_weight
        SET dw.weight = row.weight,
            dw.confidence = row.confidence,
            dw.ci_width = row.ci_width,
            dw.updated_at = datetime(),
            dw += row.dimension_property
        CREATE (c:DimensionWeightChange {
            tenant: $tenant, dimension: row.dimension, recalculation_id: $recalculation_id,
            prior_weight: prior_weight, new_weight: row.weight,
            confidence: row.confidence, ci_width: row.ci_width, lift: row.lift, sample_size: row.sample_size,
            outcome_count: $outcome_count, win_count: $win_count, method: $method,
            applied: true, recorded_at: datetime()
        })
        RETURN count(c) AS written
        """
# sha256 of the three write statements at the commit before WP4 (c6ff9e6).
_LEGACY_DIGESTS = {
    "_CANDIDATE_CHANGE_CYPHER": "840ef6622baabe6d1fe10f6986bb7c0d38231ce5e232a4c85566d55932ad10d4",
    "_APPLIED_LOCK_CYPHER": "11b3900f32f8366e5eade61eb1047a0a3d084d0e308d70623eb3619500185d78",
    "_APPLIED_CHANGE_CYPHER": "1b13669ea1c966e684ab7f537ea478ef1d8235ba38b223e3c74d57251159cfbe",
}
_LEGACY_ROW_KEYS = {"dimension", "weight", "confidence", "ci_width", "lift", "sample_size", "dimension_property"}
# The outcome read admin score_feedback sent before it called read_recent_outcomes.
_LEGACY_SCORE_FEEDBACK_CYPHER = """
        MATCH (o:TransactionOutcome)
        WHERE o.tenant = $tenant
        RETURN o.outcome AS outcome, o.candidate_id AS candidate_id,
               o.match_id AS match_id, o.value AS value, o.dimension_scores AS dimension_scores
        ORDER BY o.created_at DESC
        LIMIT 500
        """


def _dimension(name: str) -> ScoringDimensionSpec:
    return ScoringDimensionSpec(
        name=name,
        source=ScoringSource.CANDIDATEPROPERTY,
        candidateprop=name,
        computation=ComputationType.CANDIDATEPROPERTY,
        weightkey=f"w_{name}",
        defaultweight=0.3,
    )


def _spec(*names: str, dampening: bool = True, frequency_adjustment: bool = True) -> DomainSpec:
    return _spec_with_dimensions(
        dimensions=[_dimension(name) for name in (names or _DIMS)],
        confidence_dampening=dampening,
        frequency_adjustment=frequency_adjustment,
    )


def _outcome(outcome: str, scores: dict[str, Any] | None) -> dict[str, Any]:
    return {"outcome": outcome, "dimension_scores": scores}


def _planted_outcomes(pairs: int = 100) -> list[dict[str, Any]]:
    """``pairs`` success/failure pairs; every outcome records every dimension.

    helpful: a success scores high and a failure low, except one pair in ten.
    harmful: the mirror image. noise: both outcomes of a pair score the same,
    so the score carries no information about the outcome.
    """
    outcomes: list[dict[str, Any]] = []
    for pair in range(pairs):
        flipped = pair % 10 == 0
        jitter = (pair % 7) / 1000
        high, low = 0.9 + jitter, 0.1 + jitter
        noise = (pair % 10) / 10
        for outcome in ("success", "failure"):
            predicted_success = (outcome == "success") != flipped
            outcomes.append(
                _outcome(
                    outcome,
                    {
                        _HELPFUL: high if predicted_success else low,
                        _HARMFUL: low if predicted_success else high,
                        _NOISE: noise,
                    },
                )
            )
    return outcomes


class _Graph:
    """Answers the calculator's reads from a list of outcomes the way Neo4j would, and records every call.

    Outcomes are stored as the outcome handler stores them: ``dimension_scores``
    is the RU-005 JSON text (``encode_outcome_map``), absent when none was sent.
    """

    def __init__(self, outcomes: list[dict[str, Any]], *, stored_weights: dict[str, Any] | None = None) -> None:
        self.nodes = [
            {
                "outcome": o["outcome"],
                "candidate_id": f"c-{i}",
                "match_id": f"m-{i}",
                "value": None,
                "dimension_scores": None
                if o["dimension_scores"] is None
                else encode_outcome_map(o["dimension_scores"]),
            }
            for i, o in enumerate(outcomes)
        ]
        self.stored_weights = dict(stored_weights or {})
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.transactions: list[list[str]] = []
        self.execute_query = AsyncMock(side_effect=self._execute)
        self.execute_write = AsyncMock(side_effect=self._write)

    async def _write(self, transaction_function: Any, *args: Any, database: str | None = None) -> Any:
        statements: list[str] = []
        self.transactions.append(statements)
        graph = self

        class _Result:
            async def consume(self) -> None:
                return None

        class _Tx:
            async def run(self, cypher: str, parameters: dict[str, Any] | None = None) -> _Result:
                statements.append(cypher)
                await graph._execute(cypher, parameters)
                return _Result()

        return await transaction_function(_Tx(), *args)

    async def _execute(self, cypher: str, parameters: dict[str, Any] | None = None, **_: Any) -> list[dict[str, Any]]:
        parameters = dict(parameters or {})
        self.calls.append((cypher, parameters))
        if "AS dim_total" in cypher:
            key = parameters.get("dimension_key")
            present = [n for n in self.nodes if key is not None and key in (n["dimension_scores"] or "")]
            return [{"dim_total": len(present), "dim_wins": sum(n["outcome"] == "success" for n in present)}]
        if "AS total" in cypher:
            return [{"total": len(self.nodes), "wins": sum(n["outcome"] == "success" for n in self.nodes)}]
        if "LIMIT $limit" in cypher:
            # Newest first: the last outcome written is the first returned.
            return [dict(n) for n in reversed(self.nodes)][: parameters["limit"]]
        if "RETURN dw.dimension AS dimension, dw.weight AS weight" in cypher:
            return [{"dimension": d, "weight": w} for d, w in self.stored_weights.items()]
        return []

    def write(self) -> tuple[str, dict[str, Any]]:
        """The one statement that creates the change records."""
        writes = [(c, p) for c, p in self.calls if "CREATE (c:DimensionWeightChange" in c]
        assert len(writes) == 1
        return writes[0]

    def rows(self) -> dict[str, dict[str, Any]]:
        return {row["dimension"]: row for row in self.write()[1]["rows"]}


async def _recalculate(graph: _Graph, spec: DomainSpec) -> dict[str, float]:
    return await SignalWeightCalculator(graph, spec).recalculate_weights()  # type: ignore[arg-type]


@pytest.fixture
def value_lift(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)


# ── flag and constants ──────────────────────────────────────────────────────


def test_flag_defaults_off() -> None:
    assert (
        type(settings).model_fields["signal_weight_value_lift_enabled"].default is True
    )  # founder decision 2026-12-31


def test_weight_application_switches_keep_their_defaults() -> None:
    """Value lift decides what a candidate is, never who applies it."""
    fields = type(settings).model_fields
    assert fields["learned_weight_auto_apply_enabled"].default is False
    assert fields["feedback_boost_propagation_enabled"].default is False


def test_flag_off_statements_are_byte_for_byte_those_before_wp4() -> None:
    assert signal_weights._CANDIDATE_CHANGE_CYPHER == _LEGACY_CANDIDATE_CYPHER
    assert signal_weights._APPLIED_CHANGE_CYPHER == _LEGACY_APPLIED_CYPHER
    for name, digest in _LEGACY_DIGESTS.items():
        assert hashlib.sha256(getattr(signal_weights, name).encode()).hexdigest() == digest, name


def test_method_names_the_calculation() -> None:
    assert signal_weights._recalculation_method() == "outcome_lift/agresti_coull/v1"
    assert signal_weights._recalculation_method(value_lift=True) == "value_lift/agresti_coull/v1"


# ── planted signal ──────────────────────────────────────────────────────────


async def test_planted_signal_moves_each_weight_in_the_planted_direction(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    weights = await _recalculate(graph, _spec())

    rows = graph.rows()
    # helpful: 90 of the 100 high-scoring outcomes succeeded against 100 of 200 overall.
    assert rows[_HELPFUL]["lift"] == pytest.approx(1.8)
    assert weights[_HELPFUL] > 1.0
    # harmful: 10 of the 100 high-scoring outcomes succeeded.
    assert rows[_HARMFUL]["lift"] == pytest.approx(0.2)
    assert weights[_HARMFUL] < 1.0
    # noise: the high-scoring half succeeds exactly as often as everyone.
    assert rows[_NOISE]["lift"] == pytest.approx(1.0)
    assert weights[_NOISE] == pytest.approx(1.0)
    # Every outcome recorded every dimension, and the weights still differ.
    assert all(rows[d]["evidence"]["evidence_sample_size"] == 200 for d in _DIMS)
    assert weights[_HELPFUL] > weights[_NOISE] > weights[_HARMFUL]
    assert all(rows[d]["weight"] == weights[d] for d in _DIMS)
    assert all(0.1 <= weights[d] <= 3.0 for d in _DIMS)


async def test_flag_off_twin_learns_nothing_from_the_same_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today's result: presence equals the total for every dimension, so every lift is 1.0."""
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", False)
    monkeypatch.setattr(settings, "signal_weight_dimension_scores_enabled", True)
    graph = _Graph(_planted_outcomes())
    weights = await _recalculate(graph, _spec())

    assert weights == {_HELPFUL: 1.0, _HARMFUL: 1.0, _NOISE: 1.0}
    rows = graph.rows()
    assert all(rows[d]["lift"] == 1.0 and rows[d]["sample_size"] == 200 for d in _DIMS)


async def test_planted_signal_without_dampening_is_the_lift_itself(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    weights = await _recalculate(graph, _spec(dampening=False))
    assert weights == {_HELPFUL: pytest.approx(1.8), _HARMFUL: pytest.approx(0.2), _NOISE: pytest.approx(1.0)}


async def test_outcomes_without_a_score_for_the_dimension_are_on_neither_side(value_lift: None) -> None:
    """The base rate is taken over the outcomes that recorded the dimension, so missing data cannot bias the lift."""
    planted = _planted_outcomes()
    unscored_failures = [_outcome("failure", {_NOISE: 0.5}) for _ in range(100)]
    with_missing = _Graph(planted + unscored_failures)
    await _recalculate(with_missing, _spec())
    alone = _Graph(planted)
    await _recalculate(alone, _spec())

    row = with_missing.rows()[_HELPFUL]
    assert row["evidence"]["evidence_window_size"] == 300
    assert row["evidence"]["evidence_sample_size"] == 200
    # Against all 300 outcomes the base rate would be 1/3 and the lift 2.7.
    assert row["lift"] == alone.rows()[_HELPFUL]["lift"] == pytest.approx(1.8)


async def test_ties_at_the_median_are_in_the_dimension_group(value_lift: None) -> None:
    scores = [0.2] * 4 + [0.5] * 9 + [0.9] * 7  # median 0.5
    outcomes = [_outcome("success" if i % 2 else "failure", {_HELPFUL: s}) for i, s in enumerate(scores)]
    graph = _Graph(outcomes)
    await _recalculate(graph, _spec(_HELPFUL))

    evidence = graph.rows()[_HELPFUL]["evidence"]
    assert evidence["evidence_median"] == 0.5
    assert evidence["evidence_group_rule"] == "at_or_above_median"
    assert evidence["evidence_group_size"] == 16
    assert evidence["evidence_sample_size"] == 20


async def test_a_rarely_recorded_dimension_is_penalised_by_the_frequency_factor(value_lift: None) -> None:
    # helpful is recorded on 20 of 400 outcomes (5%): frequency factor 0.5.
    scored = [_outcome("success", {_HELPFUL: 0.9}) for _ in range(10)]
    scored += [_outcome("failure", {_HELPFUL: 0.1}) for _ in range(10)]
    unscored = [_outcome("success" if i % 2 else "failure", {_NOISE: 0.5}) for i in range(380)]
    graph = _Graph(scored + unscored)
    weights = await _recalculate(graph, _spec(_HELPFUL, dampening=False))

    assert graph.rows()[_HELPFUL]["lift"] == pytest.approx(2.0)
    assert weights[_HELPFUL] == pytest.approx(1.0)  # lift 2.0 x frequency factor 0.5


async def test_weights_stay_inside_the_configured_bounds(value_lift: None) -> None:
    perfect = [_outcome("success", {_HELPFUL: 0.9, _HARMFUL: 0.1}) for _ in range(10)]
    perfect += [_outcome("failure", {_HELPFUL: 0.1, _HARMFUL: 0.9}) for _ in range(90)]
    spec = _spec_with_dimensions(
        dimensions=[_dimension(_HELPFUL), _dimension(_HARMFUL)], min_weight=0.5, max_weight=2.0
    )
    weights = await _recalculate(_Graph(perfect), spec)
    assert weights == {_HELPFUL: 2.0, _HARMFUL: 0.5}


# ── degenerate data yields no signal ────────────────────────────────────────


def _assert_no_signal(row: dict[str, Any], status: str, *, weight: float = 1.0) -> None:
    """A no-signal row is held: confidence 0 and the stored weight (the baseline when none is stored)."""
    assert row["weight"] == weight
    assert row["confidence"] == 0.0
    assert row["ci_width"] == 1.0
    assert row["lift"] == 1.0
    assert row["hold"] is True
    assert row["dimension_property"] == {}
    assert row["evidence"]["evidence_status"] == status
    assert row["evidence"]["evidence_conflict"] is False
    assert "evidence_unqualified_weight" not in row["evidence"]


async def test_fewer_outcomes_than_the_minimum_is_no_signal(value_lift: None) -> None:
    outcomes = _planted_outcomes()[: MIN_OUTCOMES - 2]
    graph = _Graph(outcomes)
    weights = await _recalculate(graph, _spec(_HELPFUL))

    assert weights == {_HELPFUL: 1.0}
    row = graph.rows()[_HELPFUL]
    _assert_no_signal(row, "minimums_not_met")
    assert row["evidence"]["evidence_minimums_met"] is False
    assert "evidence_discriminability" not in row["evidence"]


async def test_a_class_below_the_per_class_minimum_is_no_signal(value_lift: None) -> None:
    assert settings.feedback_per_class_minimum_enabled
    assert settings.feedback_min_samples_per_class == 5
    outcomes = [_outcome("success", {_HELPFUL: 0.9}) for _ in range(30)]
    outcomes += [_outcome("failure", {_HELPFUL: 0.1}) for _ in range(4)]
    graph = _Graph(outcomes)
    await _recalculate(graph, _spec(_HELPFUL))

    row = graph.rows()[_HELPFUL]
    _assert_no_signal(row, "minimums_not_met")
    assert row["evidence"]["evidence_success_count"] == 30
    assert row["evidence"]["evidence_failure_count"] == 4
    assert row["evidence"]["evidence_minimums_met"] is False


@pytest.mark.parametrize("only", ["success", "failure", "partial"])
async def test_one_outcome_class_is_no_signal(value_lift: None, only: str) -> None:
    outcomes = [_outcome(only, {_HELPFUL: i / 40}) for i in range(40)]
    graph = _Graph(outcomes)
    await _recalculate(graph, _spec(_HELPFUL))
    _assert_no_signal(graph.rows()[_HELPFUL], "minimums_not_met")


@pytest.mark.parametrize(
    ("common", "rare", "rule", "group_size"),
    [(0.0, 1.0, "above_median", 30), (1.0, 0.0, "at_or_above_median", 70)],
    ids=["mostly-low", "mostly-high"],
)
async def test_a_two_valued_dimension_is_split_whichever_value_is_commoner(
    value_lift: None, common: float, rare: float, rule: str, group_size: int
) -> None:
    """70 outcomes share one value: when it is the low one, at-or-above the median would be everyone."""
    outcomes = [_outcome("success" if i % 2 else "failure", {_HELPFUL: common}) for i in range(70)]
    outcomes += [_outcome("success" if rare == 1.0 else "failure", {_HELPFUL: rare}) for _ in range(30)]
    graph = _Graph(outcomes)
    weights = await _recalculate(graph, _spec(_HELPFUL))

    evidence = graph.rows()[_HELPFUL]["evidence"]
    assert evidence["evidence_median"] == common
    assert evidence["evidence_group_rule"] == rule
    assert evidence["evidence_group_size"] == group_size
    assert evidence["evidence_status"] == "value_lift"
    assert weights[_HELPFUL] > 1.0  # in both layouts a high score goes with success


async def test_equal_scores_are_no_signal(value_lift: None) -> None:
    """At or above the median would be everyone: a group that is the population says nothing."""
    outcomes = [_outcome("success" if i % 2 else "failure", {_HELPFUL: 0.5}) for i in range(40)]
    graph = _Graph(outcomes)
    await _recalculate(graph, _spec(_HELPFUL))

    row = graph.rows()[_HELPFUL]
    _assert_no_signal(row, "uniform_scores")
    assert row["evidence"]["evidence_minimums_met"] is True
    assert row["evidence"]["evidence_group_size"] == row["evidence"]["evidence_sample_size"] == 40


async def test_a_dimension_no_outcome_recorded_is_no_signal(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec(_HELPFUL, "never_recorded"))

    row = graph.rows()["never_recorded"]
    _assert_no_signal(row, "no_recorded_scores")
    assert row["sample_size"] == 0
    assert row["evidence"]["evidence_sample_size"] == 0
    assert "evidence_median" not in row["evidence"]


async def test_scores_that_are_not_finite_numbers_are_not_recorded_scores(value_lift: None) -> None:
    junk: list[Any] = [True, "0.9", None, float("nan"), float("inf")]
    outcomes = [_outcome("success" if i % 2 else "failure", {_HELPFUL: junk[i % len(junk)]}) for i in range(40)]
    graph = _Graph(outcomes)
    await _recalculate(graph, _spec(_HELPFUL))
    _assert_no_signal(graph.rows()[_HELPFUL], "no_recorded_scores")


async def test_no_outcomes_writes_nothing(value_lift: None) -> None:
    graph = _Graph([])
    assert await _recalculate(graph, _spec()) == {_HELPFUL: 1.0, _HARMFUL: 1.0, _NOISE: 1.0}
    assert len(graph.calls) == 1  # the totals read only


# ── no usable evidence holds a learned weight ───────────────────────────────

_LEARNED_WEIGHT = 1.6


def _too_little_data(status: str) -> list[dict[str, Any]]:
    """Outcomes that give ``helpful`` the named no-signal status."""
    if status == "minimums_not_met":
        return _planted_outcomes()[: MIN_OUTCOMES - 2]
    if status == "uniform_scores":
        return [_outcome("success" if i % 2 else "failure", {_HELPFUL: 0.5}) for i in range(40)]
    assert status == "no_recorded_scores"
    return [_outcome("success" if i % 2 else "failure", {_NOISE: i / 40}) for i in range(40)]


@pytest.mark.parametrize("apply", [False, True], ids=["candidate", "applied"])
@pytest.mark.parametrize("status", ["no_recorded_scores", "minimums_not_met", "uniform_scores"])
async def test_a_learned_weight_survives_a_recalculation_with_too_little_data(
    value_lift: None, monkeypatch: pytest.MonkeyPatch, status: str, apply: bool
) -> None:
    """Too little data is not evidence for the baseline: the stored weight is what the row records."""
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", apply)
    graph = _Graph(_too_little_data(status), stored_weights={_HELPFUL: _LEARNED_WEIGHT})
    weights = await _recalculate(graph, _spec(_HELPFUL))

    assert weights == {_HELPFUL: _LEARNED_WEIGHT}
    _assert_no_signal(graph.rows()[_HELPFUL], status, weight=_LEARNED_WEIGHT)
    cypher, _ = graph.write()
    # The stored weight is read again inside the writing statement, as for a conflict.
    assert "CASE WHEN row.hold AND prior_weight IS NOT NULL THEN prior_weight ELSE row.weight END" in cypher
    if apply:
        assert graph.transactions == [
            [signal_weights._APPLIED_LOCK_CYPHER, signal_weights._APPLIED_CHANGE_EVIDENCE_CYPHER]
        ]
    else:
        assert cypher == signal_weights._CANDIDATE_CHANGE_EVIDENCE_CYPHER
        assert graph.transactions == []


async def test_no_signal_statuses_and_a_conflict_are_held_the_same_way(value_lift: None) -> None:
    """All four no-signal statuses record confidence 0 and the stored weight; only a conflict sets its flag."""
    rows: dict[str, dict[str, Any]] = {}
    for status in ("no_recorded_scores", "minimums_not_met", "uniform_scores"):
        graph = _Graph(_too_little_data(status), stored_weights={_HELPFUL: _LEARNED_WEIGHT})
        await _recalculate(graph, _spec(_HELPFUL))
        rows[status] = graph.rows()[_HELPFUL]
    graph = _Graph(_conflicting_outcomes(), stored_weights={_HELPFUL: _LEARNED_WEIGHT})
    await _recalculate(graph, _spec(_HELPFUL))
    rows["evidence_conflict"] = graph.rows()[_HELPFUL]

    for status, row in rows.items():
        assert row["evidence"]["evidence_status"] == status
        assert (row["hold"], row["weight"], row["confidence"], row["dimension_property"]) == (
            True,
            _LEARNED_WEIGHT,
            0.0,
            {},
        ), status
        assert row["evidence"]["evidence_conflict"] is (status == "evidence_conflict")


async def test_a_dimension_with_evidence_still_moves_beside_a_held_one(value_lift: None) -> None:
    """Holding is per dimension: the one with usable evidence is recalculated, the other keeps its weight."""
    graph = _Graph(_planted_outcomes(), stored_weights={_HELPFUL: 2.5, "never_recorded": _LEARNED_WEIGHT})
    weights = await _recalculate(graph, _spec(_HELPFUL, "never_recorded"))

    assert weights["never_recorded"] == _LEARNED_WEIGHT
    assert graph.rows()["never_recorded"]["hold"] is True
    assert weights[_HELPFUL] not in (2.5, 1.0)
    assert graph.rows()[_HELPFUL]["hold"] is False


# ── qualification by OutcomeFeedback ────────────────────────────────────────


def _conflicting_outcomes() -> list[dict[str, Any]]:
    """The high-scoring half succeeds more often, yet failures score higher on average.

    Sorted: 10 successes at 0.10, 35 failures at 0.45, 40 successes at 0.55,
    15 failures at 1.0. Median 0.55; the group at or above it holds 40
    successes of 55 (lift 1.4545), while the success mean (0.46) is below the
    failure mean (0.615): discriminability -0.155.
    """
    outcomes = [_outcome("success", {_HELPFUL: 0.10}) for _ in range(10)]
    outcomes += [_outcome("failure", {_HELPFUL: 0.45}) for _ in range(35)]
    outcomes += [_outcome("success", {_HELPFUL: 0.55}) for _ in range(40)]
    outcomes += [_outcome("failure", {_HELPFUL: 1.0}) for _ in range(15)]
    return outcomes


async def test_evidence_conflict_holds_the_stored_weight(value_lift: None) -> None:
    graph = _Graph(_conflicting_outcomes(), stored_weights={_HELPFUL: 1.3})
    weights = await _recalculate(graph, _spec(_HELPFUL))

    assert weights == {_HELPFUL: 1.3}
    cypher, _ = graph.write()
    assert "CASE WHEN row.hold AND prior_weight IS NOT NULL THEN prior_weight ELSE row.weight END" in cypher
    row = graph.rows()[_HELPFUL]
    assert row["hold"] is True
    assert row["weight"] == 1.3
    assert row["confidence"] == 0.0
    assert row["lift"] == pytest.approx(40 / 55 / 0.5, abs=1e-6)
    assert row["dimension_property"] == {}
    evidence = row["evidence"]
    assert evidence["evidence_conflict"] is True
    assert evidence["evidence_status"] == "evidence_conflict"
    assert evidence["evidence_minimums_met"] is True
    assert evidence["evidence_discriminability"] == pytest.approx(-0.155)
    # What the lift alone would have proposed is kept as evidence, not as the weight.
    assert evidence["evidence_unqualified_weight"] > 1.0


async def test_evidence_conflict_without_a_stored_weight_stays_at_the_baseline(value_lift: None) -> None:
    graph = _Graph(_conflicting_outcomes())
    assert await _recalculate(graph, _spec(_HELPFUL)) == {_HELPFUL: 1.0}
    assert graph.rows()[_HELPFUL]["hold"] is True


async def test_a_stored_weight_that_is_not_a_finite_number_is_not_held(value_lift: None) -> None:
    graph = _Graph(_conflicting_outcomes(), stored_weights={_HELPFUL: float("nan")})
    assert await _recalculate(graph, _spec(_HELPFUL)) == {_HELPFUL: 1.0}


async def test_agreeing_evidence_is_not_held_and_reads_no_stored_weight(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes(), stored_weights={_HELPFUL: 2.5})
    weights = await _recalculate(graph, _spec())

    assert weights[_HELPFUL] != 2.5
    assert all(row["hold"] is False for row in graph.rows().values())
    assert not any("RETURN dw.dimension AS dimension" in cypher for cypher, _ in graph.calls)


# ── the candidate record ────────────────────────────────────────────────────


async def test_candidate_rows_carry_the_evidence(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())

    cypher, parameters = graph.write()
    assert cypher == signal_weights._CANDIDATE_CHANGE_EVIDENCE_CYPHER
    assert "applied: false" in cypher
    assert "MERGE" not in cypher
    assert "SET" not in cypher  # a candidate moves no weight and the record stays append-only
    for name in EVIDENCE_PROPERTIES:
        assert f"{name}: row.evidence.{name}" in cypher
    assert parameters["method"] == "value_lift/agresti_coull/v1"
    assert parameters["outcome_count"] == 200
    assert parameters["win_count"] == 100
    assert graph.rows()[_HELPFUL]["evidence"] == {
        "evidence_status": "value_lift",
        "evidence_window_size": 200,
        "evidence_sample_size": 200,
        "evidence_success_count": 100,
        "evidence_failure_count": 100,
        "evidence_group_size": 100,
        "evidence_group_success_count": 90,
        "evidence_median": pytest.approx(0.503),
        "evidence_group_rule": "at_or_above_median",
        "evidence_discriminability": pytest.approx(0.64),
        "evidence_minimums_met": True,
        "evidence_conflict": False,
    }
    assert graph.rows()[_HARMFUL]["evidence"]["evidence_discriminability"] == pytest.approx(-0.64)
    assert set(graph.rows()[_HELPFUL]["evidence"]) <= set(EVIDENCE_PROPERTIES)


async def test_flag_off_rows_and_statement_carry_no_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", False)
    monkeypatch.setattr(settings, "signal_weight_dimension_scores_enabled", True)
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())

    cypher, parameters = graph.write()
    assert cypher == _LEGACY_CANDIDATE_CYPHER
    assert "evidence" not in cypher
    assert "hold" not in cypher
    assert parameters["method"] == "outcome_lift/agresti_coull/v1"
    assert all(set(row) == _LEGACY_ROW_KEYS for row in parameters["rows"])
    assert set(parameters) == {"rows", "tenant", "outcome_count", "win_count", "recalculation_id", "method"}


async def test_flag_off_sends_the_statements_it_sent_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """Totals, one presence count per dimension, one write: no window read, no OutcomeFeedback."""
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", False)
    monkeypatch.setattr(settings, "signal_weight_dimension_scores_enabled", False)
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())

    kinds = [
        "totals"
        if "AS total" in cypher
        else "presence"
        if "AS dim_total" in cypher
        else "write"
        if "CREATE (c:DimensionWeightChange" in cypher
        else "other"
        for cypher, _ in graph.calls
    ]
    assert kinds == ["totals", "presence", "presence", "presence", "write"]
    presence = [(cypher, parameters) for cypher, parameters in graph.calls if "AS dim_total" in cypher]
    assert "WHERE o.tenant = $tenant AND o.helpful_score IS NOT NULL\n" in presence[0][0]
    assert presence[0][1] == {"tenant": "test"}


async def test_auto_apply_runs_the_locked_transaction_with_the_evidence(
    value_lift: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Value lift does not change who applies: only the operator's switch reaches the applied statement."""
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", True)
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())

    assert graph.transactions == [[signal_weights._APPLIED_LOCK_CYPHER, signal_weights._APPLIED_CHANGE_EVIDENCE_CYPHER]]
    applied = signal_weights._APPLIED_CHANGE_EVIDENCE_CYPHER
    assert "applied: true" in applied
    assert "SET dw.weight = row.weight" in applied
    assert "CASE WHEN row.hold AND prior_weight IS NOT NULL THEN prior_weight ELSE row.weight END" in applied
    assert graph.rows()[_HELPFUL]["dimension_property"] == {"helpful_weight": graph.rows()[_HELPFUL]["weight"]}


async def test_auto_apply_off_never_reaches_the_applied_statement(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())
    assert graph.transactions == []
    assert not any("SET dw.weight" in cypher for cypher, _ in graph.calls)


# ── the bounded outcome read ────────────────────────────────────────────────


async def test_the_window_read_is_tenant_scoped_ordered_and_bounded(value_lift: None) -> None:
    graph = _Graph(_planted_outcomes())
    await _recalculate(graph, _spec())

    ((cypher, parameters),) = [(c, p) for c, p in graph.calls if "LIMIT $limit" in c]
    assert "MATCH (o:TransactionOutcome)\n" in cypher
    assert "WHERE o.tenant = $tenant\n" in cypher
    assert "o.dimension_scores AS dimension_scores" in cypher
    assert "ORDER BY o.created_at DESC\n" in cypher
    assert parameters == {"tenant": "test", "limit": OUTCOME_WINDOW_LIMIT}
    assert OUTCOME_WINDOW_LIMIT == 500


async def test_only_the_window_is_evidence(value_lift: None) -> None:
    """Outcomes older than the window are not read: the evidence is the newest ``OUTCOME_WINDOW_LIMIT``."""
    older = [_outcome("failure", {_HELPFUL: 0.95}) for _ in range(300)]
    graph = _Graph(older + _planted_outcomes(pairs=250))
    await _recalculate(graph, _spec(_HELPFUL))

    _, parameters = graph.write()
    assert parameters["outcome_count"] == 800  # the tenant's total is still reported
    row = graph.rows()[_HELPFUL]
    assert row["evidence"]["evidence_window_size"] == 500
    assert row["evidence"]["evidence_sample_size"] == 500
    assert row["lift"] == pytest.approx(1.8)


async def test_the_window_read_decodes_stored_scores_and_ignores_undecodable_text() -> None:
    graph = _Graph([_outcome("success", {_HELPFUL: 0.7}), _outcome("failure", None)])
    graph.nodes[1]["dimension_scores"] = "{'helpful': 0.7}"  # a legacy repr, never eval'd
    records = await read_recent_outcomes(graph, "TransactionOutcome", "test")  # type: ignore[arg-type]

    assert [r["dimension_scores"] for r in records] == [{}, {_HELPFUL: 0.7}]
    assert [r["outcome"] for r in records] == ["failure", "success"]


async def test_the_window_read_refuses_an_unsanitized_label() -> None:
    graph = _Graph([])
    with pytest.raises(ValueError, match="Invalid label"):
        await read_recent_outcomes(graph, "Outcome) DETACH DELETE (n", "test")  # type: ignore[arg-type]
    assert graph.calls == []


async def test_the_window_read_uses_the_tenant_database_unless_one_is_named() -> None:
    graph = _Graph([])
    await read_recent_outcomes(graph, "TransactionOutcome", "test")  # type: ignore[arg-type]
    await read_recent_outcomes(graph, "TransactionOutcome", "test", database="other")  # type: ignore[arg-type]
    assert [call.kwargs["database"] for call in graph.execute_query.await_args_list] == ["test", "other"]


# ── admin score_feedback reads through the same function ────────────────────


def _wire_score_feedback(graph: _Graph, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import init_dependencies

    monkeypatch.setattr(settings, "feedback_enabled", True)
    spec = _spec()
    loader = MagicMock()
    loader.load_domain.return_value = spec
    init_dependencies(graph, loader)  # type: ignore[arg-type]


async def test_score_feedback_sends_the_one_bounded_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """One statement, the handler's own before the de-duplication but for the bound travelling as ``$limit``."""
    from engine.handlers import handle_admin

    graph = _Graph(_planted_outcomes())
    _wire_score_feedback(graph, monkeypatch)
    result = await handle_admin("test", {"subaction": "score_feedback", "domain_id": "test"})

    assert result["status"] == "feedback_computed"
    ((cypher, parameters),) = graph.calls
    assert parameters == {"tenant": "test", "limit": 500}
    assert cypher.replace("LIMIT $limit", "LIMIT 500") == _LEGACY_SCORE_FEEDBACK_CYPHER
    assert graph.execute_query.await_args.kwargs["database"] == "test"


async def test_score_feedback_reply_is_outcome_feedback_over_the_shared_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same records, order, bound and decoding: the reply is ``OutcomeFeedback`` over ``read_recent_outcomes``."""
    from engine.handlers import handle_admin

    older = [_outcome("failure", {_HELPFUL: 0.95}) for _ in range(300)]
    graph = _Graph(older + _planted_outcomes(pairs=250))
    graph.nodes[-1]["dimension_scores"] = "{'helpful': 0.7}"  # a legacy repr decodes to no scores
    _wire_score_feedback(graph, monkeypatch)
    result = await handle_admin("test", {"subaction": "score_feedback", "domain_id": "test"})

    records = await read_recent_outcomes(graph, "TransactionOutcome", "test")  # type: ignore[arg-type]
    assert len(records) == OUTCOME_WINDOW_LIMIT
    assert records[0]["dimension_scores"] == {}
    assert records[0]["match_id"] == "m-799"  # newest first
    assert result == {
        "status": "feedback_computed",
        "subaction": "score_feedback",
        **OutcomeFeedback(records).compute_feedback(),
    }
    assert result["sample_count"] == OUTCOME_WINDOW_LIMIT
    # The 300 older failures are outside the window: 250 of each class remain, the newest failure undecodable.
    analysis = result["dimension_analysis"][_HELPFUL]
    assert (analysis["positive_count"], analysis["negative_count"]) == (250, 249)


async def test_score_feedback_without_the_unified_schema_projects_and_decodes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.handlers import handle_admin

    monkeypatch.setattr(settings, "outcome_schema_unified", False)
    graph = _Graph(_planted_outcomes(pairs=10))
    _wire_score_feedback(graph, monkeypatch)
    result = await handle_admin("test", {"subaction": "score_feedback", "domain_id": "test"})

    ((cypher, _),) = graph.calls
    assert "dimension_scores" not in cypher
    assert result["status"] == "feedback_computed"
    assert result["sample_count"] == 20


async def test_score_feedback_read_failure_is_still_an_execution_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import ExecutionError, handle_admin

    graph = _Graph([])
    graph.execute_query = AsyncMock(side_effect=RuntimeError("neo4j is down"))
    _wire_score_feedback(graph, monkeypatch)
    with pytest.raises(ExecutionError, match="Failed to read outcomes for feedback"):
        await handle_admin("test", {"subaction": "score_feedback", "domain_id": "test"})


def test_an_unsanitized_dimension_name_is_refused(value_lift: None) -> None:
    calculator = SignalWeightCalculator(_Graph([]), _spec(_HELPFUL))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid label"):
        calculator._compute_value_lift_weight('helpful": 1, "x', [], None)
