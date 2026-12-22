"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, feedback, signal-weights, governance]
owner: engine-team
status: active
--- /L9_META ---

Integration — an approved weight candidate is admitted, takes effect in a match, and is reverted (WP5, §34).

Everything runs through the real handlers on the synthetic ``orbital-logistics``
pack (enterprise testcontainer): outcomes are written by ``handle_outcomes``, the
value-lift recalculation records real candidates, the admin subaction
``apply_weight_proposal`` admits and reverts them, and ``handle_match`` shows the
learned multipliers in the coefficients it applied and in the order it returns.

The pack scores two dimensions, ``depot_reliability`` (0.6) and
``port_capacity`` (0.3). The planted outcomes say reliability goes with success
and port capacity with failure, and the two depots are chosen so that the spec
weights rank the roomy one first and the learned weights rank the steady one
first. The other tests prove the refusals on the real statements: a stale
candidate, a second admission, an inadmissible candidate, another tenant's
recalculation, a weight moved before a revert, a later change of equal value,
duplicate weight nodes, and concurrent callers of one candidate and of two,
with and without a stored weight and with and without the constraints.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import pytest

from engine.config.settings import settings
from engine.feedback.signal_weights import ADMISSION_CONSTRAINTS, SignalWeightCalculator
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot, with_feedback_loop

pytestmark = pytest.mark.integration

logger = logging.getLogger(__name__)

_RELIABILITY = "depot_reliability"
_PORTS = "port_capacity"
_FOREIGN = "wp5-foreign-tenant"
_OUTCOME_LABEL = "DockingResult"
_SEED = "UNWIND $batch AS row MERGE (n:OrbitalDepot {depot_id: row.depot_id}) SET n += row"
_REQUEST = {"query": {"min_ports": 1}, "match_direction": DIRECTION, "top_n": 10}
_DEPOTS = [
    depot("steady", reliability=0.9, docking_ports=3),
    depot("roomy", reliability=0.55, docking_ports=900),
]
_CONCURRENT_CALLERS = 4
_CONCURRENT_ROUNDS = 5


class _LearningLoader:
    """The real loader's admitted revision, serving a copy of the spec with the feedback loop on."""

    def __init__(self, loader: Any, spec: Any) -> None:
        self._loader = loader
        self._spec = spec

    def load_domain(self, tenant: str) -> Any:
        return self._spec

    def load_domain_revision(self, tenant: str) -> tuple[Any, Any]:
        _, revision = self._loader.load_domain_revision(tenant)
        return self._spec, revision


def _planted(i: int) -> tuple[str, dict[str, float]]:
    """24 outcomes, 12 wins: reliability is high on a win (one pair excepted), ports high on a failure (three pairs)."""
    outcome = "success" if i % 2 else "failure"
    reliable = (outcome == "success") != (i <= 2)
    roomy = (outcome == "failure") != (i <= 6)
    high, low = 0.9 - i / 1000, 0.1 + i / 1000
    return outcome, {_RELIABILITY: high if reliable else low, _PORTS: high if roomy else low}


def _uniform_ports(i: int) -> tuple[str, dict[str, float]]:
    """The same reliability signal; every port score equal, so that dimension has no evidence."""
    outcome, scores = _planted(i)
    return outcome, {**scores, _PORTS: 0.5}


async def _write_outcomes(planted: Callable[[int], tuple[str, dict[str, float]]], *, prefix: str = "wp5") -> None:
    from engine.handlers import handle_outcomes

    for i in range(1, 25):
        outcome, scores = planted(i)
        result = await handle_outcomes(
            ORBITAL,
            {
                "match_id": f"{prefix}-m{i}",
                "candidate_id": f"{prefix}-c{i}",
                "outcome": outcome,
                "fingerprint": {
                    "active_dimensions": [_RELIABILITY, _PORTS],
                    "candidate_count": 2,
                    "dimension_scores": scores,
                },
            },
        )
        assert result["status"] == "recorded"


async def _clear(graph_driver: Any) -> None:
    await graph_driver.execute_query(
        f"MATCH (n) WHERE n:DimensionWeight OR n:DimensionWeightChange OR n:{_OUTCOME_LABEL} DETACH DELETE n",
        parameters={},
        database=ORBITAL,
    )


@pytest.fixture
async def wired(graph_driver, domain_loader, domain_spec, domain_database, clean_db) -> Any:
    """The handlers over a learning copy of the pack, on an empty tenant graph."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    learning = with_feedback_loop(domain_spec)
    get_state().reset()
    init_dependencies(graph_driver, _LearningLoader(domain_loader, learning))
    await _clear(graph_driver)
    yield learning
    get_state().reset()


@pytest.fixture
def spec(wired, monkeypatch) -> Any:
    """Outcomes are planted with the loop off (only the outcome write runs); value lift and admission are on."""
    assert settings.outcome_schema_unified, "dimension_scores is written only by the unified outcome schema"
    assert settings.learned_weight_auto_apply_enabled is False
    monkeypatch.setattr(settings, "feedback_enabled", False)
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)
    monkeypatch.setattr(settings, "learned_weight_admission_enabled", True)
    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", True)
    return wired


async def _recalculate(graph_driver: Any, spec: Any) -> str:
    """One recalculation; returns the id of the candidates it recorded (the newest)."""
    await SignalWeightCalculator(graph_driver, spec).recalculate_weights()
    rows = await graph_driver.execute_query(
        "MATCH (c:DimensionWeightChange {tenant: $tenant}) WHERE c.change_kind IS NULL "
        "RETURN c.recalculation_id AS rid ORDER BY c.recorded_at DESC LIMIT 1",
        parameters={"tenant": ORBITAL},
        database=ORBITAL,
    )
    return str(rows[0]["rid"])


@pytest.fixture
async def candidate(spec, graph_driver, monkeypatch) -> str:
    """Planted outcomes and the value-lift recalculation of them: the id of a real, unapplied candidate."""
    await _write_outcomes(_planted)
    recalculation_id = await _recalculate(graph_driver, spec)
    monkeypatch.setattr(settings, "feedback_enabled", True)
    return recalculation_id


async def _admin(**payload: Any) -> dict[str, Any]:
    from engine.handlers import handle_admin

    return await handle_admin(ORBITAL, {"subaction": "apply_weight_proposal", **payload})


async def _admit(recalculation_id: str, **payload: Any) -> dict[str, Any]:
    return await _admin(recalculation_id=recalculation_id, approver="ops lead", reason="reviewed the lift", **payload)


async def _revert(recalculation_id: str, **payload: Any) -> dict[str, Any]:
    return await _admin(revert_recalculation_id=recalculation_id, approver="ops lead", reason="rollback", **payload)


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return await handle_match(ORBITAL, dict(_REQUEST))


def _ranking(response: dict[str, Any]) -> list[tuple[str, float]]:
    return [(row["candidate"]["depot_id"], row["score"]) for row in response["candidates"]]


async def _stored(graph_driver: Any, tenant: str = ORBITAL) -> dict[str, list[Any]]:
    """Every stored weight node of the tenant, by dimension (a list, so a duplicate node would show)."""
    rows = await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant}) RETURN dw.dimension AS dimension, dw.weight AS weight",
        parameters={"tenant": tenant},
        database=ORBITAL,
    )
    stored: dict[str, list[Any]] = {}
    for row in rows:
        stored.setdefault(row["dimension"], []).append(row["weight"])
    return stored


async def _records(graph_driver: Any, kind: str | None, tenant: str = ORBITAL) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (c:DimensionWeightChange {tenant: $tenant}) "
        "WHERE ($kind IS NULL AND c.change_kind IS NULL) OR c.change_kind = $kind "
        "RETURN properties(c) AS record ORDER BY c.recorded_at, c.dimension",
        parameters={"tenant": tenant, "kind": kind},
        database=ORBITAL,
    )
    return [dict(row["record"]) for row in rows]


def _verdicts(reply: dict[str, Any]) -> dict[str, str]:
    return {row["dimension"]: row["verdict"] for row in reply["dimensions"]}


def _assert_admission_records(
    admissions: dict[str, dict[str, Any]], admitted: dict[str, Any], candidate: str, learned: dict[str, float]
) -> None:
    """Each admission is a new applied record naming the candidate, the change and its approver."""
    assert set(admissions) == {_RELIABILITY, _PORTS}
    for dimension, record in admissions.items():
        assert record["applied"] is True
        assert record["recalculation_id"] == candidate
        assert record["change_id"] == admitted["change_id"]
        assert record["admission_key"] == f"{ORBITAL}|{candidate}|{dimension}|admission"
        assert (record["approver"], record["reason"]) == ("ops lead", "reviewed the lift")
        assert record["new_weight"] == pytest.approx(learned[dimension])
        assert "prior_weight" not in record  # nothing was stored: an absent prior is an absent property
        assert record["method"] == "value_lift/agresti_coull/v1"
        assert record["recorded_at"] is not None


def _assert_revert_records(
    reverts: dict[str, dict[str, Any]], admitted: dict[str, Any], learned: dict[str, float]
) -> None:
    assert set(reverts) == {_RELIABILITY, _PORTS}
    for dimension, record in reverts.items():
        assert record["reverts_change_id"] == admitted["change_id"]
        assert record["prior_weight"] == pytest.approx(learned[dimension])
        assert "new_weight" not in record
        assert record["applied"] is True
        assert record["method"] == "revert/v1"


async def test_an_admitted_candidate_changes_the_match_and_a_revert_restores_it(spec, graph_driver, candidate):
    await graph_driver.execute_write(cypher=_SEED, parameters={"batch": _DEPOTS}, database=ORBITAL)
    candidates_before = await _records(graph_driver, None)
    assert {c["dimension"]: (c["evidence_status"], c["applied"]) for c in candidates_before} == {
        _RELIABILITY: ("value_lift", False),
        _PORTS: ("value_lift", False),
    }
    learned = {c["dimension"]: c["new_weight"] for c in candidates_before}
    # Multipliers, both clear of the penalty branch: reliability up, port capacity down.
    assert learned[_RELIABILITY] > 1.0 > learned[_PORTS] > spec.feedbackloop.signal_weights.penalty_threshold

    # Before: a recorded candidate changes nothing. The spec weights rank the roomy depot first.
    before = await _match()
    assert before["scoring_meta"]["weights_used"] == {_RELIABILITY: pytest.approx(0.6), _PORTS: pytest.approx(0.3)}
    assert [depot_id for depot_id, _ in _ranking(before)] == ["roomy", "steady"]
    assert await _stored(graph_driver) == {}

    admitted = await _admit(candidate)

    assert (admitted["status"], admitted["persisted"]) == ("weights_admitted", True)
    assert admitted["subaction"] == "apply_weight_proposal"
    assert {row["dimension"]: (row["verdict"], row["prior_weight"]) for row in admitted["dimensions"]} == {
        _RELIABILITY: ("admitted", None),
        _PORTS: ("admitted", None),
    }
    assert await _stored(graph_driver) == {
        _RELIABILITY: [pytest.approx(learned[_RELIABILITY])],
        _PORTS: [pytest.approx(learned[_PORTS])],
    }
    # The candidates are exactly as recorded; the admissions are new records.
    assert await _records(graph_driver, None) == candidates_before
    admissions = {r["dimension"]: r for r in await _records(graph_driver, "admission")}
    _assert_admission_records(admissions, admitted, candidate, learned)

    # After: the scorer applies the learned multipliers, rescaled to the pre-learning sum (C-22).
    after = await _match()
    raw = {_RELIABILITY: 0.6 * learned[_RELIABILITY], _PORTS: 0.3 * learned[_PORTS]}
    scale = 0.9 / sum(raw.values())
    used = after["scoring_meta"]["weights_used"]
    assert used == {name: pytest.approx(value * scale) for name, value in raw.items()}
    assert used[_RELIABILITY] > 0.6
    assert used[_PORTS] < 0.3
    assert [depot_id for depot_id, _ in _ranking(after)] == ["steady", "roomy"]
    assert dict(_ranking(after))["steady"] > dict(_ranking(before))["steady"]
    assert dict(_ranking(after))["roomy"] < dict(_ranking(before))["roomy"]

    reverted = await _revert(candidate)

    assert reverted["status"] == "weights_reverted"
    assert {row["dimension"]: (row["verdict"], row["new_weight"]) for row in reverted["dimensions"]} == {
        _RELIABILITY: ("reverted", None),
        _PORTS: ("reverted", None),
    }
    # Nothing was stored before the admission, so nothing is stored again: the nodes carry no weight.
    assert await _stored(graph_driver) == {_RELIABILITY: [None], _PORTS: [None]}
    _assert_revert_records({r["dimension"]: r for r in await _records(graph_driver, "revert")}, admitted, learned)
    assert await _records(graph_driver, None) == candidates_before
    assert {r["dimension"]: r for r in await _records(graph_driver, "admission")} == admissions

    # Back to the pre-admission result: the same coefficients, order and scores.
    restored = await _match()
    assert restored["scoring_meta"]["weights_used"] == before["scoring_meta"]["weights_used"]
    assert _ranking(restored) == _ranking(before)

    # Shown with --log-cli-level=INFO: the numbers a report of this proof quotes.
    logger.info("WP5 learned multipliers %s", learned)
    logger.info("WP5 before   weights=%s ranking=%s", before["scoring_meta"]["weights_used"], _ranking(before))
    logger.info("WP5 admitted weights=%s ranking=%s", used, _ranking(after))
    logger.info("WP5 reverted weights=%s ranking=%s", restored["scoring_meta"]["weights_used"], _ranking(restored))


async def test_a_stale_candidate_is_refused_and_a_second_admission_is_reported(spec, graph_driver, candidate):
    later = await _recalculate(graph_driver, spec)  # the same outcomes: a second candidate, same prior (none)
    assert later != candidate
    first = await _admit(candidate)
    stored = await _stored(graph_driver)

    stale = await _admit(later)

    assert stale["status"] == "weight_admission_refused"
    assert stale["persisted"] is False
    assert _verdicts(stale) == {_RELIABILITY: "stale", _PORTS: "stale"}
    for row in stale["dimensions"]:
        assert row["candidate_prior_weight"] is None
        assert row["stored_weight"] == pytest.approx(stored[row["dimension"]][0])
    assert await _stored(graph_driver) == stored
    assert len(await _records(graph_driver, "admission")) == 2

    again = await _admit(candidate)

    assert again["status"] == "weights_already_admitted"
    assert again["persisted"] is False
    for row in again["dimensions"]:
        assert row["verdict"] == "already_admitted"
        assert row["change_id"] == first["change_id"]
        assert row["approver"] == "ops lead"
        assert row["admitted_at"]
    assert await _stored(graph_driver) == stored
    assert len(await _records(graph_driver, "admission")) == 2


async def test_only_an_evidence_backed_unapplied_candidate_is_admitted(spec, graph_driver, monkeypatch):
    await _write_outcomes(_uniform_ports)
    held = await _recalculate(graph_driver, spec)
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", False)
    presence = await _recalculate(graph_driver, spec)
    monkeypatch.setattr(settings, "feedback_enabled", True)

    # One dimension has no usable evidence: the request is refused whole and names both.
    refused = await _admit(held)
    assert refused["status"] == "weight_admission_refused"
    assert _verdicts(refused) == {_RELIABILITY: "admissible", _PORTS: "evidence_not_value_lift"}
    assert [row["evidence_status"] for row in refused["dimensions"] if row["dimension"] == _PORTS] == ["uniform_scores"]
    # A recalculation under the presence rule records no evidence at all.
    assert _verdicts(await _admit(presence)) == {_RELIABILITY: "no_evidence", _PORTS: "no_evidence"}
    # Refused requests take no lock and leave nothing behind: no weight node, no record.
    assert await _stored(graph_driver) == {}
    assert await _records(graph_driver, "admission") == []

    # Naming the evidence-backed dimension admits it alone.
    admitted = await _admit(held, dimensions=[_RELIABILITY])
    assert admitted["status"] == "weights_admitted"
    assert _verdicts(admitted) == {_RELIABILITY: "admitted"}
    assert list(await _stored(graph_driver)) == [_RELIABILITY]

    # A recalculation the operator's auto-apply wrote is not a candidate any more.
    monkeypatch.setattr(settings, "signal_weight_value_lift_enabled", True)
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", True)
    applied = await _recalculate(graph_driver, spec)
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", False)
    already = await _admit(applied, dimensions=[_RELIABILITY])
    assert already["status"] == "weight_admission_refused"
    assert _verdicts(already) == {_RELIABILITY: "candidate_already_applied"}
    assert len(await _records(graph_driver, "admission")) == 1


async def test_another_tenants_recalculation_is_one_that_does_not_exist(spec, graph_driver, candidate):
    from engine.handlers import ValidationError

    # The same shape as a real candidate, under another tenant, in the same database.
    await graph_driver.execute_query(
        """
        UNWIND $dimensions AS dimension
        CREATE (:DimensionWeightChange {
            tenant: $tenant, dimension: dimension, recalculation_id: 'theirs', new_weight: 2.5,
            confidence: 0.9, ci_width: 0.1, lift: 2.5, sample_size: 12, outcome_count: 24, win_count: 12,
            method: 'value_lift/agresti_coull/v1', evidence_status: 'value_lift', applied: false,
            recorded_at: datetime()
        })
        CREATE (:DimensionWeightChange {
            tenant: $tenant, dimension: dimension, recalculation_id: 'theirs-admitted', new_weight: 2.5,
            prior_weight: 1.0, change_kind: 'admission', change_id: 'their-change', applied: true,
            recorded_at: datetime()
        })
        CREATE (:DimensionWeight {tenant: $tenant, dimension: dimension, weight: 2.5})
        """,
        parameters={"tenant": _FOREIGN, "dimensions": [_RELIABILITY, _PORTS]},
        database=ORBITAL,
    )
    foreign_weights = await _stored(graph_driver, _FOREIGN)
    foreign_records = await _records(graph_driver, None, _FOREIGN) + await _records(graph_driver, "admission", _FOREIGN)

    refusals: dict[str, str] = {}
    for recalculation_id in ("theirs", "no-such-recalculation"):
        with pytest.raises(ValidationError) as refusal:
            await _admit(recalculation_id)
        refusals[recalculation_id] = str(refusal.value).replace(recalculation_id, "<id>")
    for recalculation_id in ("theirs-admitted", "no-such-admission"):
        with pytest.raises(ValidationError) as refusal:
            await _revert(recalculation_id)
        refusals[recalculation_id] = str(refusal.value).replace(recalculation_id, "<id>")

    assert refusals["theirs"] == refusals["no-such-recalculation"] == "No recorded recalculation '<id>' for this tenant"
    assert refusals["theirs-admitted"] == refusals["no-such-admission"]
    # Neither tenant's state moved, and this tenant got no weight node out of the attempts.
    assert await _stored(graph_driver) == {}
    assert await _stored(graph_driver, _FOREIGN) == foreign_weights
    assert (
        await _records(graph_driver, None, _FOREIGN) + await _records(graph_driver, "admission", _FOREIGN)
        == foreign_records
    )
    assert await _records(graph_driver, "revert", _FOREIGN) == []

    # The tenant's own candidate is still admissible afterwards.
    assert (await _admit(candidate))["status"] == "weights_admitted"
    assert await _stored(graph_driver, _FOREIGN) == foreign_weights


async def test_a_revert_refuses_a_weight_moved_since_and_writes_once(spec, graph_driver, candidate):
    # A weight stored before the candidate was computed: the revert must write this value back.
    await _clear_changes_and_seed(graph_driver, weight=1.0)
    recalculation_id = await _recalculate(graph_driver, spec)
    admitted = await _admit(recalculation_id)
    assert admitted["status"] == "weights_admitted"
    assert all(row["prior_weight"] == pytest.approx(1.0) for row in admitted["dimensions"])
    learned = {row["dimension"]: row["new_weight"] for row in admitted["dimensions"]}

    # Something else moves one weight: reverting would silently discard that change.
    await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant, dimension: $dimension}) SET dw.weight = 2.0",
        parameters={"tenant": ORBITAL, "dimension": _PORTS},
        database=ORBITAL,
    )
    refused = await _revert(recalculation_id)
    assert refused["status"] == "weight_revert_refused"
    assert _verdicts(refused) == {_RELIABILITY: "revertible", _PORTS: "weight_changed_since_admission"}
    assert await _stored(graph_driver) == {_RELIABILITY: [pytest.approx(learned[_RELIABILITY])], _PORTS: [2.0]}
    assert await _records(graph_driver, "revert") == []

    # The untouched dimension reverts on its own, once.
    reverted = await _revert(recalculation_id, dimensions=[_RELIABILITY])
    assert _verdicts(reverted) == {_RELIABILITY: "reverted"}
    assert (await _stored(graph_driver))[_RELIABILITY] == [pytest.approx(1.0)]
    again = await _revert(recalculation_id, dimensions=[_RELIABILITY])
    assert again["status"] == "weights_already_reverted"
    assert [row["change_id"] for row in again["dimensions"]] == [reverted["change_id"]]
    assert len(await _records(graph_driver, "revert")) == 1

    # A reverted candidate is closed: it is not admitted a second time.
    closed = await _admit(recalculation_id, dimensions=[_RELIABILITY])
    assert _verdicts(closed) == {_RELIABILITY: "admission_reverted"}
    assert (await _stored(graph_driver))[_RELIABILITY] == [pytest.approx(1.0)]


async def test_a_first_write_reverted_to_nothing_stored_takes_a_later_candidate(spec, graph_driver, candidate):
    """The revert leaves the weight node without a weight; the next candidate reads no prior and is admitted onto it."""
    from engine.scoring.assembler import ScoringAssembler

    await _admit(candidate)
    await _revert(candidate)
    assert await _stored(graph_driver) == {_RELIABILITY: [None], _PORTS: [None]}
    # The scorer loads no multiplier for a node without a weight.
    assert await ScoringAssembler(spec, graph_driver=graph_driver).load_learned_weights() == {}

    later = await _recalculate(graph_driver, spec)
    candidates = [c for c in await _records(graph_driver, None) if c["recalculation_id"] == later]
    assert all("prior_weight" not in c for c in candidates)
    admitted = await _admit(later)

    assert admitted["status"] == "weights_admitted"
    stored = await _stored(graph_driver)
    assert {name: len(weights) for name, weights in stored.items()} == {_RELIABILITY: 1, _PORTS: 1}
    assert stored == {c["dimension"]: [pytest.approx(c["new_weight"])] for c in candidates}


async def _clear_changes_and_seed(graph_driver: Any, *, weight: float | None) -> None:
    """Drop the tenant's weights and change records; optionally store ``weight`` for both dimensions."""
    await graph_driver.execute_query(
        "MATCH (n) WHERE n:DimensionWeight OR n:DimensionWeightChange DETACH DELETE n",
        parameters={},
        database=ORBITAL,
    )
    if weight is not None:
        await graph_driver.execute_query(
            "UNWIND $dimensions AS dimension "
            "CREATE (:DimensionWeight {tenant: $tenant, dimension: dimension, weight: $weight})",
            parameters={"tenant": ORBITAL, "dimensions": [_RELIABILITY, _PORTS], "weight": weight},
            database=ORBITAL,
        )


async def _drop_constraints(graph_driver: Any) -> None:
    """The database as an admission first finds it: neither constraint exists yet."""
    for name in ADMISSION_CONSTRAINTS:
        await graph_driver.execute_query(f"DROP CONSTRAINT {name} IF EXISTS", parameters={}, database=ORBITAL)


async def _constraints(graph_driver: Any) -> set[str]:
    rows = await graph_driver.execute_query("SHOW CONSTRAINTS YIELD name RETURN name", parameters={}, database=ORBITAL)
    return {row["name"] for row in rows} & set(ADMISSION_CONSTRAINTS)


_STORED = pytest.mark.parametrize("stored_weight", [1.0, None], ids=["stored_weight", "nothing_stored"])
_SCHEMA = pytest.mark.parametrize("first_use", [False, True], ids=["constraints_present", "constraints_absent"])


@_STORED
@_SCHEMA
async def test_concurrent_admissions_of_one_candidate_write_once(
    spec, graph_driver, candidate, stored_weight, first_use
):
    """Four callers admit the same candidate at once, round after round.

    With a stored weight the lock serializes them and the later ones read the
    first one's record. With nothing stored there is no node to lock; the
    identity constraint makes the later MERGEs wait for the first caller's node,
    and the admission key refuses a second writer outright. On first use the
    callers also race to create the constraints: nobody may see that as an error.
    """
    for round_no in range(_CONCURRENT_ROUNDS):
        await _clear_changes_and_seed(graph_driver, weight=stored_weight)
        if first_use:
            await _drop_constraints(graph_driver)
        recalculation_id = await _recalculate(graph_driver, spec)

        replies = await asyncio.gather(*(_admit(recalculation_id) for _ in range(_CONCURRENT_CALLERS)))

        statuses = sorted(reply["status"] for reply in replies)
        assert statuses == ["weights_admitted", *["weights_already_admitted"] * (_CONCURRENT_CALLERS - 1)], round_no
        (winner,) = [reply for reply in replies if reply["status"] == "weights_admitted"]
        for reply in replies:
            if reply is not winner:
                assert {row["change_id"] for row in reply["dimensions"]} == {winner["change_id"]}, round_no
        admissions = await _records(graph_driver, "admission")
        assert sorted(r["dimension"] for r in admissions) == sorted([_RELIABILITY, _PORTS]), round_no
        assert {r["change_id"] for r in admissions} == {winner["change_id"]}, round_no
        # One weight node per dimension, holding the admitted weight; each prior is the one stored before.
        stored = await _stored(graph_driver)
        assert {name: len(weights) for name, weights in stored.items()} == {_RELIABILITY: 1, _PORTS: 1}, round_no
        for record in admissions:
            assert stored[record["dimension"]] == [pytest.approx(record["new_weight"])], round_no
            assert record.get("prior_weight") == stored_weight, round_no
        assert await _constraints(graph_driver) == set(ADMISSION_CONSTRAINTS), round_no


@_STORED
@_SCHEMA
async def test_concurrent_admissions_of_two_candidates_admit_one(
    spec, graph_driver, candidate, stored_weight, first_use
):
    """Two recalculations of one dimension, admitted at the same instant: one wins, the other is stale.

    Both candidates were computed against the same stored weight (or against
    nothing). Whichever is admitted second finds the weight moved and is
    refused; it is never re-based, and never becomes a second weight node.
    """
    for round_no in range(_CONCURRENT_ROUNDS):
        await _clear_changes_and_seed(graph_driver, weight=stored_weight)
        if first_use:
            await _drop_constraints(graph_driver)
        first = await _recalculate(graph_driver, spec)
        second = await _recalculate(graph_driver, spec)
        assert first != second

        replies = await asyncio.gather(_admit(first), _admit(second))

        assert sorted(r["status"] for r in replies) == ["weight_admission_refused", "weights_admitted"], round_no
        (winner,) = [reply for reply in replies if reply["status"] == "weights_admitted"]
        (loser,) = [reply for reply in replies if reply is not winner]
        assert _verdicts(loser) == {_RELIABILITY: "stale", _PORTS: "stale"}, round_no
        admissions = await _records(graph_driver, "admission")
        assert sorted(r["dimension"] for r in admissions) == sorted([_RELIABILITY, _PORTS]), round_no
        assert {r["recalculation_id"] for r in admissions} == {winner["recalculation_id"]}, round_no
        stored = await _stored(graph_driver)
        assert {name: len(weights) for name, weights in stored.items()} == {_RELIABILITY: 1, _PORTS: 1}, round_no


async def test_duplicate_weight_nodes_stop_an_admission_before_any_write(spec, graph_driver, candidate):
    """The store cannot promise one weight per dimension, so nothing is admitted until it is repaired."""
    from engine.handlers import ExecutionError

    await _drop_constraints(graph_driver)
    await graph_driver.execute_query(
        "UNWIND [1, 2] AS copy CREATE (:DimensionWeight {tenant: $tenant, dimension: $dimension, weight: 1.0})",
        parameters={"tenant": ORBITAL, "dimension": "wp5_duplicated_dimension"},
        database=ORBITAL,
    )

    with pytest.raises(ExecutionError, match="1 dimension.s. store more than one DimensionWeight node"):
        await _admit(candidate)
    assert graph_driver._circuit_breaker.state.name == "CLOSED"

    assert await _records(graph_driver, "admission") == []
    assert list(await _stored(graph_driver)) == ["wp5_duplicated_dimension"]
    assert "ceg_dimension_weight_identity" not in await _constraints(graph_driver)

    # Repaired (one node per dimension), the same request is admitted.
    await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant, dimension: $dimension}) WITH dw LIMIT 1 DETACH DELETE dw",
        parameters={"tenant": ORBITAL, "dimension": "wp5_duplicated_dimension"},
        database=ORBITAL,
    )
    assert (await _admit(candidate))["status"] == "weights_admitted"
    assert await _constraints(graph_driver) == set(ADMISSION_CONSTRAINTS)


async def test_an_index_left_without_its_constraint_stops_an_admission_and_names_the_repair(
    spec, graph_driver, candidate
):
    """A failed concurrent first creation can leave the key constraint's index behind (seen on Neo4j 5.18.1).

    The state is built directly, not raced for: an index of the constraint's name that no
    constraint owns. The server then refuses every CREATE of that constraint, so nothing is
    admitted, the refusal names the repair, and after that repair the same request is admitted.
    """
    from engine.handlers import ExecutionError

    await _drop_constraints(graph_driver)
    await graph_driver.execute_query(
        "CREATE INDEX ceg_weight_admission_key IF NOT EXISTS FOR (c:DimensionWeightChange) ON (c.admission_key)",
        parameters={},
        database=ORBITAL,
    )
    try:
        with pytest.raises(ExecutionError, match="run DROP INDEX ceg_weight_admission_key in that database"):
            await _admit(candidate)
        assert graph_driver._circuit_breaker.state.name == "CLOSED"

        assert await _records(graph_driver, "admission") == []
        assert "ceg_weight_admission_key" not in await _constraints(graph_driver)
    finally:
        # The repair the refusal names. It also keeps the leftover out of the tests that follow.
        await graph_driver.execute_query(
            "DROP INDEX ceg_weight_admission_key IF EXISTS", parameters={}, database=ORBITAL
        )

    assert (await _admit(candidate))["status"] == "weights_admitted"
    assert await _constraints(graph_driver) == set(ADMISSION_CONSTRAINTS)


async def test_a_revert_does_not_discard_a_later_change_that_left_the_same_value(
    spec, graph_driver, candidate, monkeypatch
):
    """An approved automatic recalculation after the admission lands on the same weight: the revert is refused."""
    admitted = await _admit(candidate)
    stored = await _stored(graph_driver)
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", True)
    later = await _recalculate(graph_driver, spec)  # the same outcomes: applied, same weights
    monkeypatch.setattr(settings, "learned_weight_auto_apply_enabled", False)
    assert later != candidate
    assert await _stored(graph_driver) == stored

    refused = await _revert(candidate)

    assert refused["status"] == "weight_revert_refused"
    for row in refused["dimensions"]:
        assert row["verdict"] == "weight_changed_since_admission"
        assert row["later_change_applied"] is True
        assert row["stored_weight"] == pytest.approx(row["admitted_weight"])
    assert await _stored(graph_driver) == stored
    assert await _records(graph_driver, "revert") == []
    assert admitted["status"] == "weights_admitted"
