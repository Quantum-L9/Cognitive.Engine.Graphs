"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, idempotency, schema, concurrency]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_outcome_id_constraint_concurrency.py
Concurrent first keyed outcomes on a real Neo4j database that does not yet hold
the ``outcome_id`` uniqueness constraint.

Every keyed ``outcomes`` write runs ``CREATE CONSTRAINT ... IF NOT EXISTS`` in an
auto-commit transaction first. Concurrent first callers contend for the schema
lock; an auto-commit statement is not retried, so a deadlock surfaces as an
``ExecutionError`` ("could not enforce outcome_id uniqueness") and the outcome is
lost (the WP5 weight-admission pattern). With ``outcome_id_constraint_ensure_enabled``
the handler reads the constraint first, creates it only when absent in a managed
transaction (retried by the driver), and re-reads it after a failure, so no caller
sees the race. An established database runs no schema statement per request.

The flag-off path is not asserted here: its loss is nondeterministic. Run against
main with the flag off, ``test_concurrent_first_keyed_outcomes_all_record`` lost 2
of 8 outcomes in round 1 to ``TransientError`` (Forseti deadlock on the label lock),
2026-12-21, neo4j:5.18-enterprise.

Requires the Neo4j fixture; synthetic ``orbital-logistics`` pack.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from tests.fixtures.orbital_match import ORBITAL, depot

pytestmark = pytest.mark.integration

FLAG = "outcome_id_constraint_ensure_enabled"
CONSTRAINT = "ceg_outcome_id_DockingResult"
CALLERS = 8
ROUNDS = 6
SEED_CYPHER = """
UNWIND $batch AS row
MERGE (n:OrbitalDepot {depot_id: row.depot_id})
SET n += row
"""


async def _constraint_present(graph_driver: Any) -> bool:
    rows = await graph_driver.execute_query(
        "SHOW CONSTRAINTS YIELD name WHERE name = $name RETURN name", parameters={"name": CONSTRAINT}, database=ORBITAL
    )
    return bool(rows)


async def _fresh(graph_driver: Any) -> None:
    await graph_driver.execute_query(f"DROP CONSTRAINT {CONSTRAINT} IF EXISTS", parameters={}, database=ORBITAL)
    await graph_driver.execute_write(cypher="MATCH (o:DockingResult) DETACH DELETE o", parameters={}, database=ORBITAL)
    assert not await _constraint_present(graph_driver)


async def _outcomes_concurrently(round_no: int) -> list[Any]:
    from engine.handlers import handle_outcomes

    payloads = [
        {
            "match_id": f"q_{round_no:06d}{i:06d}",
            "candidate_id": "d1",
            "outcome": "success",
            "outcome_id": f"r{round_no}-o{i}",
        }
        for i in range(CALLERS)
    ]
    return await asyncio.gather(*(handle_outcomes(ORBITAL, p) for p in payloads), return_exceptions=True)


@pytest.fixture
async def orbital(engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    await graph_driver.execute_write(cypher=SEED_CYPHER, parameters={"batch": [depot("d1")]}, database=ORBITAL)
    return graph_driver


async def test_concurrent_first_keyed_outcomes_all_record(orbital: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Flag on: every concurrent first caller records its outcome, round after round."""
    monkeypatch.setattr(settings, FLAG, True)
    for round_no in range(ROUNDS):
        await _fresh(orbital)
        replies = await _outcomes_concurrently(round_no)
        errors = [r for r in replies if isinstance(r, BaseException)]
        assert errors == [], (round_no, [repr(e) for e in errors])
        assert sorted(r["status"] for r in replies) == ["recorded"] * CALLERS, round_no
        assert await _constraint_present(orbital), round_no


async def test_an_established_database_runs_no_schema_statement(orbital: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Flag on, constraint present: the keyed write reads the schema and creates nothing."""
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, True)
    await _fresh(orbital)
    await handle_outcomes(
        ORBITAL, {"match_id": "q_aaaaaaaaaaaa", "candidate_id": "d1", "outcome": "success", "outcome_id": "first"}
    )
    assert await _constraint_present(orbital)

    statements: list[str] = []
    real_write, real_query = GraphDriver.execute_write, GraphDriver.execute_query

    async def spy_write(self: GraphDriver, *args: Any, **kwargs: Any) -> Any:
        statements.append(str(kwargs.get("cypher", args[0] if args else "")))
        return await real_write(self, *args, **kwargs)

    async def spy_query(self: GraphDriver, *args: Any, **kwargs: Any) -> Any:
        statements.append(str(kwargs.get("cypher", args[0] if args else "")))
        return await real_query(self, *args, **kwargs)

    monkeypatch.setattr(GraphDriver, "execute_write", spy_write)
    monkeypatch.setattr(GraphDriver, "execute_query", spy_query)
    reply = await handle_outcomes(
        ORBITAL, {"match_id": "q_bbbbbbbbbbbb", "candidate_id": "d1", "outcome": "success", "outcome_id": "second"}
    )
    assert reply["status"] == "recorded"
    assert not [s for s in statements if "CREATE CONSTRAINT" in s]
