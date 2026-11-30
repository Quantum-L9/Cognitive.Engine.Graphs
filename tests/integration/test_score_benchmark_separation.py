"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, scoring, neo4j]
owner: engine-team
status: active
--- /L9_META ---

Score quality benchmark on a real Neo4j (W5-03): good pairs outscore bad pairs.

Every ``GOOD_PAIRS`` and ``BAD_PAIRS`` pair is scored by the Cypher the
scoring assembler emits for the benchmark spec, executed against Neo4j: each
pair's candidate properties are a ``Facility`` node, its query values are the
query parameters. The mean good-pair score must exceed the mean bad-pair score
by more than 0.20. No Python re-implementation of the scoring math is involved.

Integration tier (needs Neo4j): it runs with ``make test-integration`` and in
the deep plan (``make test-deep``, ``.github/workflows/deep-plan.yml``,
contract ``ceg-deep/v1``), which Core's nightly deep dispatch runs on main
after a change (Quantum-L9/l9-ci-core ``docs/nightly-deep-consumer-contract.md``).
It does not gate pull requests: pull-request gating is the unit tier, so a
separation below 0.20 does not by itself fail a pull request. Under operator
decision D7, pull-request gating comes from the unit tests plus a real-Neo4j
CTO receipt, and the deep plan runs on main.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from statistics import mean

import pytest
import pytest_asyncio

from engine.graph.driver import GraphDriver
from engine.scoring.assembler import ScoringAssembler
from tests.fixtures.benchmark_data import BAD_PAIRS, GOOD_PAIRS, BenchmarkPair
from tests.scoring.test_benchmark import _build_benchmark_spec

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_DATABASE = "neo4j"
_DIRECTION = "buyer_to_seller"
_MIN_SEPARATION = 0.20


@pytest_asyncio.fixture
async def benchmark_graph(graph_driver: GraphDriver) -> AsyncGenerator[GraphDriver, None]:
    """Seed one Facility per benchmark pair; remove them afterwards."""
    for pair in GOOD_PAIRS + BAD_PAIRS:
        await graph_driver.execute_write(
            cypher="CREATE (f:Facility) SET f = $props, f.benchmark_pair = $pair",
            parameters={"props": dict(pair.candidate_props), "pair": pair.label},
            database=_DATABASE,
        )
    yield graph_driver
    await graph_driver.execute_write(
        cypher="MATCH (f:Facility) WHERE f.benchmark_pair IS NOT NULL DETACH DELETE f",
        parameters={},
        database=_DATABASE,
    )


async def _score(driver: GraphDriver, assembler: ScoringAssembler, clause: str, pair: BenchmarkPair) -> float:
    cypher = f"MATCH (candidate:Facility {{benchmark_pair: $benchmark_pair}})\n{clause}\nRETURN score"
    parameters = {**assembler.last_query_params, **pair.query_params, "benchmark_pair": pair.label}
    rows = await driver.execute_query(cypher=cypher, parameters=parameters, database=_DATABASE)
    assert len(rows) == 1, (pair.label, rows)
    score = rows[0]["score"]
    assert isinstance(score, float), (pair.label, score)
    assert 0.0 <= score <= 1.0, (pair.label, score)
    return score


@pytest.mark.finding("W5-03")
async def test_good_pairs_outscore_bad_pairs_by_the_benchmark_margin(benchmark_graph: GraphDriver) -> None:
    assembler = ScoringAssembler(_build_benchmark_spec())
    clause, _ = assembler.assemble_scoring_clause(_DIRECTION, {})
    good = [await _score(benchmark_graph, assembler, clause, pair) for pair in GOOD_PAIRS]
    bad = [await _score(benchmark_graph, assembler, clause, pair) for pair in BAD_PAIRS]
    separation = mean(good) - mean(bad)
    assert separation > _MIN_SEPARATION, {"good": good, "bad": bad, "separation": separation}
    assert min(good) > max(bad), {"good": good, "bad": bad}
