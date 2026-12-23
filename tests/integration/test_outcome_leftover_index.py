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

tests/integration/test_outcome_leftover_index.py
A creation of the ``outcome_id`` constraint that Neo4j picks as a deadlock victim
after its index was built leaves that index behind: ``ceg_outcome_id_<label>``,
POPULATING, no owning constraint. The server then refuses every later CREATE, and
every keyed outcome of the tenant was refused with it.

The leftover here is a real one, made by that deadlock and not by a plain
``CREATE INDEX``: a transaction holding more locks than the creation asks for the
same constraint while the creation's index fills, so the server aborts the creation.

Requires the Neo4j fixture; synthetic ``orbital-logistics`` pack.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from neo4j.exceptions import Neo4jError

from engine import handlers
from engine.config.settings import settings
from engine.handlers import ExecutionError, handle_outcomes
from tests.fixtures.orbital_match import ORBITAL, depot

pytestmark = pytest.mark.integration

FLAG = "outcome_id_constraint_ensure_enabled"
LABEL = "DockingResult"
NAME = f"ceg_outcome_id_{LABEL}"
CREATE = handlers._outcome_id_constraint_query(LABEL)
CALLERS = 8
FRESH_DATABASES = 5
# Enough stored outcomes for the index to take long enough to fill to be caught at it.
STORED = 60_000


async def _query(driver: Any, cypher: str, **parameters: Any) -> list[Any]:
    rows: list[Any] = await driver.execute_query(cypher, parameters=parameters, database=ORBITAL)
    return rows


async def _index_owners(driver: Any) -> list[str | None]:
    """The owner of each index under the constraint's name: [] none, [None] an index no constraint owns."""
    rows = await _query(
        driver, "SHOW INDEXES YIELD name, owningConstraint AS owner WHERE name = $name RETURN owner", name=NAME
    )
    return [row["owner"] for row in rows]


async def _clear_schema(driver: Any) -> None:
    await _query(driver, f"DROP CONSTRAINT {NAME} IF EXISTS")
    await _query(driver, f"DROP INDEX {NAME} IF EXISTS")


async def _seed(driver: Any) -> None:
    await driver.execute_write(
        cypher="UNWIND $batch AS row MERGE (n:OrbitalDepot {depot_id: row.depot_id}) SET n += row",
        parameters={"batch": [depot("d1")]},
        database=ORBITAL,
    )


async def _start_creation(driver: Any) -> asyncio.Task[None]:
    """The constraint's creation on a connection of its own, returned while its index is filling."""

    async def create() -> None:
        async with driver.get_driver().session(database=ORBITAL) as session, await session.begin_transaction() as tx:
            await (await tx.run(CREATE)).consume()
            await tx.commit()

    creation = asyncio.create_task(create())
    while not creation.done() and not await _index_owners(driver):
        pass
    return creation


async def _leave_index_behind(driver: Any) -> None:
    for _ in range(5):
        await _clear_schema(driver)
        async with driver.get_driver().session(database=ORBITAL) as session:
            peer = await session.begin_transaction()
            for i in range(4):  # locks: the server aborts the transaction that holds fewer
                await (await peer.run(f"CREATE INDEX leftover_peer_{i} FOR (n:LeftoverPeer{i}) ON (n.p)")).consume()
            creation = await _start_creation(driver)
            try:
                await (await peer.run(CREATE)).consume()
            except Neo4jError:
                pass  # the creation won, or its index is now in the way
            await asyncio.gather(creation, return_exceptions=True)
            await peer.close()
        if await _index_owners(driver) == [None]:
            return
    pytest.fail("the deadlock left no index behind in 5 attempts")


def _outcome(key: str, n: int = 0) -> dict[str, Any]:
    return {"match_id": f"q_{n:012d}", "candidate_id": "d1", "outcome": "success", "outcome_id": key}


@pytest.fixture
async def orbital(engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    await _clear_schema(graph_driver)
    await _seed(graph_driver)
    yield graph_driver
    await _clear_schema(graph_driver)


@pytest.fixture
async def stored(orbital: Any) -> Any:
    await _query(orbital, f"UNWIND range(1, $n) AS i CREATE (:{LABEL} {{outcome_id: 'stored-' + i}})", n=STORED)
    return orbital


@pytest.mark.parametrize("read_first", [False, True], ids=["flag-off", "flag-on"])
async def test_an_outcome_is_recorded_on_a_database_that_holds_the_leftover(
    stored: Any, monkeypatch: pytest.MonkeyPatch, read_first: bool
) -> None:
    monkeypatch.setattr(settings, FLAG, read_first)
    await _leave_index_behind(stored)

    assert (await handle_outcomes(ORBITAL, _outcome("after-leftover")))["status"] == "recorded"

    assert await _index_owners(stored) == [NAME]


async def test_concurrent_outcomes_are_all_recorded_on_a_database_that_holds_the_leftover(stored: Any) -> None:
    await _leave_index_behind(stored)

    replies = await asyncio.gather(
        *(handle_outcomes(ORBITAL, _outcome(f"many-{i}", i)) for i in range(CALLERS)), return_exceptions=True
    )

    assert [r["status"] if isinstance(r, dict) else repr(r) for r in replies] == ["recorded"] * CALLERS
    assert await _index_owners(stored) == [NAME]
    assert stored.circuit_breaker.state.name == "CLOSED"


async def test_a_creation_in_progress_elsewhere_is_never_dropped(stored: Any) -> None:
    """The removal itself, run against a healthy creation: the server holds it off and the creation completes."""
    creation = await _start_creation(stored)
    assert await _index_owners(stored) == [None]  # to SHOW INDEXES it looks like a leftover

    await asyncio.gather(*(handlers._drop_leftover_outcome_index(stored, ORBITAL, LABEL) for _ in range(3)))
    await creation  # not aborted

    assert await _index_owners(stored) == [NAME]
    assert stored.circuit_breaker.state.name == "CLOSED"


async def test_another_index_under_that_name_is_left_alone_and_the_outcome_refused(orbital: Any) -> None:
    await _query(orbital, f"CREATE INDEX {NAME} FOR (n:OrbitalDepot) ON (n.depot_id)")

    with pytest.raises(ExecutionError, match="could not enforce outcome_id uniqueness"):
        await handle_outcomes(ORBITAL, _outcome("refused"))

    assert await _index_owners(orbital) == [None]
    assert await _query(orbital, f"MATCH (o:{LABEL}) RETURN o") == []


async def test_first_outcomes_at_once_on_fresh_databases_are_recorded_once_each(orbital: Any) -> None:
    for _ in range(FRESH_DATABASES):
        await orbital.execute_query(f"CREATE OR REPLACE DATABASE `{ORBITAL}` WAIT", database="system")
        await _seed(orbital)

        replies = await asyncio.gather(
            *(handle_outcomes(ORBITAL, _outcome(f"first-{i}", i)) for i in range(CALLERS)), return_exceptions=True
        )

        assert [r["status"] if isinstance(r, dict) else repr(r) for r in replies] == ["recorded"] * CALLERS
        rows = await _query(orbital, f"MATCH (o:{LABEL}) RETURN o.outcome_id AS key ORDER BY key")
        assert [row["key"] for row in rows] == [f"first-{i}" for i in range(CALLERS)]
        assert await _index_owners(orbital) == [NAME]
