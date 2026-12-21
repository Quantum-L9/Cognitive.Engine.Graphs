"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, closed-loop, benchmark, evidence-gaps, feedback, signal-weights]
owner: engine-team
status: active
--- /L9_META ---

Integration — the planted-signal benchmark of the closed loop (work package 6).

Five arms on the same held-out evaluation queries, through the real ``sync``,
``match``, ``outcomes`` and ``admin`` handlers on the synthetic
``orbital-logistics`` pack (Neo4j only). The planted design, the constants and
the two enrichment policies are defined in tests/fixtures/closed_loop.py and
were fixed before the first run; this module only executes them.

Arms, per seed:

1. ``baseline``: the match as the pack ships it. No enrichment, nothing admitted.
2. ``targeted``: fill at most ``BUDGET`` of the fields the match response named
   in ``evidence_gaps`` (researchable, candidate-owned), then match again.
3. ``control``: fill the same number of withheld fields chosen uniformly at
   random from the pool, never reading the response, then match again.
4. ``admitted``: weights learned from the learning outcomes and admitted through
   ``apply_weight_proposal``; no enrichment.
5. ``both``: arm 2 under the admitted weights.

A fill is a ``sync`` of the planted true value: it stands in for research by
the enrichment engine. Every arm runs on its own copy of the evaluation pools
(the same planted depots under other ids), so no arm sees another arm's fills.

Learning: each learning match serves ``TOP_N`` rows; each served row gets one
outcome drawn from the planted process, sent with the scores of that served
row. The pack's ``min_outcomes_for_recalculation`` equals the number of
learning outcomes, so the outcome handler's own loop runs the one recalculation
on the last of them. ``learned_weight_auto_apply_enabled`` is off: the
recalculation records candidates, and only the admitted arms see a weight.

The signal is planted. A pass shows the mechanism responds to a signal that
exists in synthetic data; it says nothing about lift on real data.

Run with ``--log-cli-level=INFO`` to print the table the campaign report quotes.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from statistics import fmean
from typing import Any

import pytest

from engine.config.settings import settings
from tests.fixtures.closed_loop import (
    ANTI_PREDICTIVE,
    BUDGET,
    CONTROL_SEED_OFFSET,
    DIMENSIONS,
    EVALUATION_QUERIES,
    EVALUATION_SEED_OFFSET,
    GRAPH_ONLY_FLAGS,
    LEARNING_QUERIES,
    LEARNING_SEED_OFFSET,
    NEVER_ON,
    OUTCOME_SEED_OFFSET,
    POOL_SIZE,
    PREDICTIVE,
    SCORED_FIELDS,
    SPEC_WEIGHTS,
    TOP_N,
    Fill,
    K,
    PlantedQuery,
    RevisionLoader,
    evaluate,
    fill_rows,
    flags,
    match,
    named_fills,
    planted_outcome,
    planted_queries,
    planted_spec,
    random_fills,
    ranked_rows,
    sync,
    sync_queries,
)
from tests.fixtures.orbital_match import DIRECTION, ORBITAL

pytestmark = pytest.mark.integration

logger = logging.getLogger(__name__)

SEEDS = (1, 2, 3, 4, 5)
ARMS = ("baseline", "targeted", "control", "admitted", "both")
ENRICHING_ARMS = ("targeted", "control", "both")
METRICS = ("ndcg", "precision", "known_weight_fraction")
LEARNING_OUTCOMES = LEARNING_QUERIES * TOP_N
# The qualification set without the PacketStore, plus the engine's own knownness figure (observation only).
BENCHMARK_FLAGS = {**GRAPH_ONLY_FLAGS, "match_knownness_coverage_enabled": True}


@dataclass
class SeedResult:
    """Everything one seed measured: per-arm means over its evaluation queries, and what was learned."""

    seed: int
    metrics: dict[str, dict[str, float]]
    spent: dict[str, float]  # mean fields filled per evaluation query, per enriching arm
    spent_on_scored: dict[str, float]  # of those, the mean number a scoring dimension reads
    budget_bound: dict[str, int]  # evaluation queries on which the arm spent the whole budget
    evidence: dict[str, str]  # dimension -> evidence_status of its recorded candidate
    learned: dict[str, float]  # dimension -> candidate multiplier
    admitted: list[str]
    weights_admitted: dict[str, float]  # the coefficients the match applied after admission


# One seed per test keeps each test far below the suite's per-test timeout; the cross-seed test
# reads the seeds already run in this process and runs any that were not (so it also runs alone).
_RESULTS: dict[int, SeedResult] = {}


@pytest.fixture
async def world(graph_driver, domain_loader, domain_spec, domain_database, clean_db) -> Any:
    """The handlers over the planted overlay of the pack, with the benchmark's flags on."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    spec = planted_spec(domain_spec, min_outcomes=LEARNING_OUTCOMES)
    get_state().reset()
    init_dependencies(graph_driver, RevisionLoader(domain_loader, spec))
    with flags(BENCHMARK_FLAGS):
        assert not any(getattr(settings, name) for name in NEVER_ON)
        yield spec
    get_state().reset()


async def _wipe(graph_driver: Any) -> None:
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=ORBITAL)


async def _admin(**payload: Any) -> dict[str, Any]:
    from engine.handlers import handle_admin

    return await handle_admin(ORBITAL, {"subaction": "apply_weight_proposal", **payload})


async def _candidates(graph_driver: Any) -> dict[str, dict[str, Any]]:
    """The recorded, unapplied candidates of the tenant, by dimension; fails on more than one recalculation."""
    rows = await graph_driver.execute_query(
        "MATCH (c:DimensionWeightChange {tenant: $tenant}) WHERE c.change_kind IS NULL RETURN properties(c) AS record",
        parameters={"tenant": ORBITAL},
        database=ORBITAL,
    )
    records = [dict(row["record"]) for row in rows]
    assert len({record["recalculation_id"] for record in records}) == 1, "exactly one recalculation was expected"
    assert all(record["applied"] is False for record in records)
    return {record["dimension"]: record for record in records}


async def _stored_weights(graph_driver: Any) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant}) RETURN dw.dimension AS dimension, dw.weight AS weight",
        parameters={"tenant": ORBITAL},
        database=ORBITAL,
    )
    return {row["dimension"]: row["weight"] for row in rows}


def _order(response: dict[str, Any]) -> list[tuple[str, float]]:
    return [(row["candidate"]["depot_id"], row["score"]) for row in ranked_rows(response)]


async def _learn(seed: int, learning: tuple[PlantedQuery, ...]) -> dict[str, Any]:
    """Match every learning query and record one planted outcome per served row; returns the last reply."""
    from engine.handlers import handle_outcomes

    rng = random.Random(OUTCOME_SEED_OFFSET + seed)
    reply: dict[str, Any] = {}
    written = 0
    for query in learning:
        response = await match(query)
        assert response["scoring_meta"]["weights_used"] == pytest.approx(SPEC_WEIGHTS)
        served = ranked_rows(response)
        assert len(served) == TOP_N
        for row in served:
            depot = query.depot(row["candidate"]["depot_id"])
            reply = await handle_outcomes(
                ORBITAL,
                {
                    "match_id": response["match_id"],
                    "candidate_id": depot.depot_id,
                    "outcome": planted_outcome(rng, depot),
                    "outcome_id": f"out-{depot.depot_id}",
                    "evaluation_id": response["evaluation"]["evaluation_id"],
                    "spec_digest": response["evaluation"]["spec_digest"],
                    # The scores of the served row, as CEG's recorded match would supply them
                    # (tests/integration/test_closed_loop_witness.py proves the two are equal).
                    "fingerprint": {
                        "active_dimensions": sorted(row["dimension_scores"]),
                        "candidate_count": response["total_candidates"],
                        "dimension_scores": row["dimension_scores"],
                        "dimension_weights": response["scoring_meta"]["weights_used"],
                        "match_direction": DIRECTION,
                    },
                },
            )
            assert reply["status"] == "recorded"
            written += 1
            # The handler's own loop recalculates once, on the last learning outcome.
            assert reply["feedback"]["weights_recalculated"] is (written == LEARNING_OUTCOMES), written
            assert reply["feedback"]["weights_applied"] is False
    assert written == LEARNING_OUTCOMES
    return reply


async def _plain(query: PlantedQuery, expected_weights: dict[str, float]) -> dict[str, float]:
    """One match, no enrichment; the coefficients it applied are the ones the arm is defined by."""
    response = await match(query)
    assert response["scoring_meta"]["weights_used"] == pytest.approx(expected_weights)
    return evaluate(response, query)


async def _enriched(query: PlantedQuery, fills: list[Fill]) -> tuple[dict[str, float], dict[str, Any]]:
    """Sync the planted true value of each fill, match again and score that second match."""
    if fills:
        rows = fill_rows(query, fills)
        assert await sync("orbital-depots", rows) == len(rows)
    second = await match(query)
    return evaluate(second, query), second


async def _targeted(query: PlantedQuery) -> tuple[dict[str, float], list[Fill]]:
    """Arm 2 (and 5): spend the budget on what the first match named; the second match names none of it."""
    first = await match(query)
    fills = named_fills(first, BUDGET)
    served = {row["candidate"]["depot_id"] for row in ranked_rows(first)}
    assert len(fills) <= BUDGET
    assert len(set(fills)) == len(fills)
    for fill in fills:
        # Only a field a scoring dimension reads, missing on a row the match returned, is ever named.
        assert fill.field in SCORED_FIELDS
        assert fill.depot_id in served
        assert fill.field in query.depot(fill.depot_id).withheld
    metrics, second = await _enriched(query, fills)
    still_named = {
        (row["candidate"]["depot_id"], gap["field"]) for row in ranked_rows(second) for gap in row["evidence_gaps"]
    }
    assert not still_named & {(fill.depot_id, fill.field) for fill in fills}
    return metrics, fills


def _plant(seed: int) -> tuple[tuple[PlantedQuery, ...], dict[str, tuple[PlantedQuery, ...]]]:
    """The seed's learning queries and one copy of its evaluation queries per arm, proven disjoint."""
    learning = planted_queries(LEARNING_SEED_OFFSET + seed, f"s{seed}ln", LEARNING_QUERIES)
    evaluation = planted_queries(EVALUATION_SEED_OFFSET + seed, f"s{seed}ev", EVALUATION_QUERIES)
    copies = {arm: tuple(query.copy(f"a{index}") for query in evaluation) for index, arm in enumerate(ARMS, start=1)}

    # Learning outcomes and evaluation queries are disjoint: other generators, other queries, other depots.
    assert len({LEARNING_SEED_OFFSET + seed, EVALUATION_SEED_OFFSET + seed, OUTCOME_SEED_OFFSET + seed}) == 3
    learning_depots = {depot.depot_id for query in learning for depot in query.depots}
    evaluation_depots = {depot.depot_id for arm in ARMS for query in copies[arm] for depot in query.depots}
    assert len(learning_depots) == LEARNING_QUERIES * POOL_SIZE
    assert len(evaluation_depots) == len(ARMS) * EVALUATION_QUERIES * POOL_SIZE
    assert not learning_depots & evaluation_depots
    assert not {query.orbit for query in learning} & {query.orbit for arm in ARMS for query in copies[arm]}
    planted = [(depot.quality, depot.truth, depot.withheld) for query in evaluation for depot in query.depots]
    assert planted != [(depot.quality, depot.truth, depot.withheld) for query in learning for depot in query.depots]
    for arm in ARMS:  # every arm's copy is the same planted pool
        assert [(d.quality, d.truth, d.withheld) for query in copies[arm] for d in query.depots] == planted
    return learning, copies


class _Tally:
    """Per-arm metrics and spend, collected query by query."""

    def __init__(self) -> None:
        self.per_query: dict[str, list[dict[str, float]]] = {arm: [] for arm in ARMS}
        self.spent: dict[str, list[int]] = {arm: [] for arm in ENRICHING_ARMS}
        self.spent_on_scored: dict[str, list[int]] = {arm: [] for arm in ENRICHING_ARMS}

    def add(self, arm: str, metrics: dict[str, float], fills: list[Fill] | None = None) -> None:
        self.per_query[arm].append(metrics)
        if fills is not None:
            self.spent[arm].append(len(fills))
            self.spent_on_scored[arm].append(sum(1 for fill in fills if fill.field in SCORED_FIELDS))


async def _unadmitted_arms(seed: int, copies: dict[str, tuple[PlantedQuery, ...]], tally: _Tally) -> None:
    """Arms 1 to 3: the spec's weights apply, whatever candidates were recorded."""
    control_rng = random.Random(CONTROL_SEED_OFFSET + seed)
    for index in range(EVALUATION_QUERIES):
        tally.add("baseline", await _plain(copies["baseline"][index], SPEC_WEIGHTS))
        metrics, fills = await _targeted(copies["targeted"][index])
        tally.add("targeted", metrics, fills)
        # The control spends exactly what the targeted arm spent on this query.
        drawn = random_fills(copies["control"][index], control_rng, len(fills))
        assert len(drawn) == len(fills)
        metrics, _ = await _enriched(copies["control"][index], drawn)
        tally.add("control", metrics, drawn)


async def _admitted_arms(
    copies: dict[str, tuple[PlantedQuery, ...]], tally: _Tally, weights_admitted: dict[str, float]
) -> None:
    """Arms 4 and 5: the same queries under the admitted weights."""
    for index in range(EVALUATION_QUERIES):
        tally.add("admitted", await _plain(copies["admitted"][index], weights_admitted))
        metrics, fills = await _targeted(copies["both"][index])
        tally.add("both", metrics, fills)


async def _run_seed(seed: int, graph_driver: Any) -> SeedResult:
    await _wipe(graph_driver)
    learning, copies = _plant(seed)
    await sync_queries([*learning, *(query for arm in ARMS for query in copies[arm])])
    await _learn(seed, learning)
    candidates = await _candidates(graph_driver)
    assert set(candidates) == set(SPEC_WEIGHTS)
    (recalculation_id,) = {record["recalculation_id"] for record in candidates.values()}
    # A recorded candidate is not a weight: nothing is stored and arms 1 to 3 score with the spec's weights.
    assert await _stored_weights(graph_driver) == {}

    tally = _Tally()
    before = await match(copies["baseline"][0])
    await _unadmitted_arms(seed, copies, tally)

    # An approver admits what is admissible: the candidates that rest on value-lift evidence.
    admissible = sorted(name for name, record in candidates.items() if record.get("evidence_status") == "value_lift")
    assert admissible, "no candidate rests on value-lift evidence: nothing to admit"
    approval = {"dimensions": admissible, "approver": "benchmark operator", "reason": "planted-signal benchmark"}
    admitted = await _admin(recalculation_id=recalculation_id, **approval)
    assert admitted["status"] == "weights_admitted", admitted
    stored = await _stored_weights(graph_driver)
    assert stored == {name: pytest.approx(candidates[name]["new_weight"]) for name in admissible}
    weights_admitted = dict((await match(copies["admitted"][0]))["scoring_meta"]["weights_used"])
    assert weights_admitted != pytest.approx(SPEC_WEIGHTS)
    # C-22: learning redistributes the weight, it never raises the sum.
    assert sum(weights_admitted.values()) == pytest.approx(sum(SPEC_WEIGHTS.values()))
    await _admitted_arms(copies, tally, weights_admitted)

    reverted = await _admin(revert_recalculation_id=recalculation_id, **approval)
    assert reverted["status"] == "weights_reverted", reverted
    # After the revert the untouched baseline copy matches exactly as it did before the admission.
    restored = await match(copies["baseline"][0])
    assert restored["scoring_meta"]["weights_used"] == before["scoring_meta"]["weights_used"]
    assert _order(restored) == _order(before)

    return SeedResult(
        seed=seed,
        metrics={arm: {name: fmean(m[name] for m in tally.per_query[arm]) for name in METRICS} for arm in ARMS},
        spent={arm: fmean(values) for arm, values in tally.spent.items()},
        spent_on_scored={arm: fmean(values) for arm, values in tally.spent_on_scored.items()},
        budget_bound={arm: sum(1 for value in values if value == BUDGET) for arm, values in tally.spent.items()},
        evidence={name: str(record.get("evidence_status")) for name, record in candidates.items()},
        learned={name: float(record["new_weight"]) for name, record in candidates.items()},
        admitted=admissible,
        weights_admitted=weights_admitted,
    )


async def _result(seed: int, graph_driver: Any) -> SeedResult:
    if seed not in _RESULTS:
        _RESULTS[seed] = await _run_seed(seed, graph_driver)
    return _RESULTS[seed]


def _log_seed(result: SeedResult) -> None:
    logger.info("WP6 seed=%d evidence=%s", result.seed, result.evidence)
    logger.info("WP6 seed=%d learned=%s admitted=%s", result.seed, result.learned, result.admitted)
    logger.info("WP6 seed=%d weights_admitted=%s", result.seed, result.weights_admitted)
    logger.info("WP6 seed=%d spent=%s spent_on_scored=%s", result.seed, result.spent, result.spent_on_scored)
    logger.info("WP6 seed=%d queries_spending_the_whole_budget=%s", result.seed, result.budget_bound)
    for arm in ARMS:
        logger.info(
            "WP6 seed=%d arm=%-8s ndcg@%d=%.4f precision@%d=%.4f known_weight_fraction@%d=%.4f",
            result.seed,
            arm,
            K,
            result.metrics[arm]["ndcg"],
            K,
            result.metrics[arm]["precision"],
            K,
            result.metrics[arm]["known_weight_fraction"],
        )


@pytest.mark.parametrize("seed", SEEDS)
async def test_one_seed_of_the_planted_benchmark(world, graph_driver, seed: int) -> None:
    result = await _result(seed, graph_driver)
    _log_seed(result)

    assert set(result.metrics) == set(ARMS)
    for arm in ARMS:
        for name in METRICS:
            assert 0.0 <= result.metrics[arm][name] <= 1.0
    # Equal spend, query by query, between the targeted arm and its control.
    assert result.spent["control"] == result.spent["targeted"] <= BUDGET
    # Everything the targeted arm spends goes on a field the match reads.
    assert result.spent_on_scored["targeted"] == result.spent["targeted"]
    assert result.spent_on_scored["both"] == result.spent["both"]


async def test_the_arms_across_seeds(world, graph_driver) -> None:
    results = [await _result(seed, graph_driver) for seed in SEEDS]

    def stat(arm: str, name: str) -> tuple[float, float, float]:
        values = [result.metrics[arm][name] for result in results]
        return fmean(values), min(values), max(values)

    logger.info("WP6 table seeds=%s k=%d budget=%d top_n=%d (mean / min / max over seeds)", SEEDS, K, BUDGET, TOP_N)
    for arm in ARMS:
        logger.info(
            "WP6 table arm=%-8s ndcg@%d=%.4f/%.4f/%.4f precision@%d=%.4f/%.4f/%.4f "
            "known_weight_fraction@%d=%.4f/%.4f/%.4f",
            arm,
            K,
            *stat(arm, "ndcg"),
            K,
            *stat(arm, "precision"),
            K,
            *stat(arm, "known_weight_fraction"),
        )
    for arm in ENRICHING_ARMS:
        logger.info(
            "WP6 table arm=%-8s fields_filled_per_query=%.2f of_which_scored=%.2f whole_budget_spent_on=%d/%d queries",
            arm,
            fmean(result.spent[arm] for result in results),
            fmean(result.spent_on_scored[arm] for result in results),
            sum(result.budget_bound[arm] for result in results),
            len(results) * EVALUATION_QUERIES,
        )

    def mean(arm: str, name: str = "ndcg") -> float:
        return stat(arm, name)[0]

    # None of the relations below is guaranteed by construction. Each held in every seed of the first
    # full run and the runs are deterministic, so a failure means the engine's response to the planted
    # signal changed. Naming the fields beats spending the same number of fields blind.
    assert mean("targeted") > mean("control")
    assert mean("targeted", "known_weight_fraction") > mean("control", "known_weight_fraction")
    # Enrichment alone and admitted weights alone each rank better than the pack as shipped.
    assert mean("targeted") > mean("baseline")
    assert mean("admitted") > mean("baseline")
    # Together they rank better than either alone.
    assert mean("both") > max(mean("targeted"), mean("admitted"))
    for result in results:
        ndcg = {arm: result.metrics[arm]["ndcg"] for arm in ARMS}
        assert ndcg["targeted"] > ndcg["control"], result.seed
        assert ndcg["admitted"] > ndcg["baseline"], result.seed
        assert ndcg["both"] > ndcg["baseline"], result.seed
        # Every seed learned the planted direction: predictive up, anti-predictive down, each on evidence.
        for dim in DIMENSIONS:
            if dim.role == PREDICTIVE:
                assert result.evidence[dim.name] == "value_lift", (result.seed, dim.name)
                assert result.learned[dim.name] > 1.0, (result.seed, dim.name)
                assert result.weights_admitted[dim.name] > SPEC_WEIGHTS[dim.name], (result.seed, dim.name)
            elif dim.role == ANTI_PREDICTIVE:
                assert result.evidence[dim.name] == "value_lift", (result.seed, dim.name)
                assert result.learned[dim.name] < 1.0, (result.seed, dim.name)
                assert result.weights_admitted[dim.name] < SPEC_WEIGHTS[dim.name], (result.seed, dim.name)
