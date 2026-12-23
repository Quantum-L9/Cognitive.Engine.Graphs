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

Requires the Neo4j fixture. The pack is the synthetic ``orbital-logistics`` one under an
id of its own, so no other test shares the database these tests damage and replace.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import yaml
from neo4j.exceptions import Neo4jError

from engine import handlers
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import ExecutionError, handle_outcomes, init_dependencies
from engine.state import get_state
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT
from tests.fixtures.orbital_match import depot

pytestmark = pytest.mark.integration

TENANT = "leftover-logistics"
FLAG = "outcome_id_constraint_ensure_enabled"
LABEL = "DockingResult"
NAME = f"ceg_outcome_id_{LABEL}"
CREATE = handlers._outcome_id_constraint_query(LABEL)
INDEX = handlers._outcome_id_index(LABEL)
CALLERS = 8
FRESH_DATABASES = 5
# Enough stored outcomes for the index to take long enough to fill to be caught at it.
STORED = 60_000


async def _query(driver: Any, cypher: str, database: str = TENANT, **parameters: Any) -> list[Any]:
    rows: list[Any] = await driver.execute_query(cypher, parameters=parameters, database=database)
    return rows


async def _index_owners(driver: Any, name: str = NAME, database: str = TENANT) -> list[str | None]:
    """The owner of each index under the constraint's name: [] none, [None] an index no constraint owns."""
    show = "SHOW INDEXES YIELD name, owningConstraint AS owner WHERE name = $name RETURN owner"
    rows = await _query(driver, show, database, name=name)
    return [row["owner"] for row in rows]


async def _clear_schema(driver: Any, name: str, database: str) -> None:
    await _query(driver, f"DROP CONSTRAINT {name} IF EXISTS", database)
    await _query(driver, f"DROP INDEX {name} IF EXISTS", database)


async def _fresh_database(driver: Any) -> None:
    await driver.execute_query(f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", database="system")
    await driver.execute_write(
        cypher="UNWIND $batch AS row MERGE (n:OrbitalDepot {depot_id: row.depot_id}) SET n += row",
        parameters={"batch": [depot("d1")]},
        database=TENANT,
    )


async def _start_creation(
    driver: Any, name: str = NAME, statement: str = CREATE, database: str = TENANT
) -> asyncio.Task[None]:
    """The constraint's creation on a connection of its own, returned while its index is filling."""

    async def create() -> None:
        async with driver.get_driver().session(database=database) as session, await session.begin_transaction() as tx:
            await (await tx.run(statement)).consume()
            await tx.commit()

    creation = asyncio.create_task(create())
    while not creation.done() and not await _index_owners(driver, name, database):
        pass
    return creation


async def _leave_index_behind(driver: Any, name: str = NAME, statement: str = CREATE, database: str = TENANT) -> None:
    for _ in range(5):
        await _clear_schema(driver, name, database)
        async with driver.get_driver().session(database=database) as session:
            peer = await session.begin_transaction()
            for i in range(4):  # locks: the server aborts the transaction that holds fewer
                await (await peer.run(f"CREATE INDEX leftover_peer_{i} FOR (n:LeftoverPeer{i}) ON (n.p)")).consume()
            creation = await _start_creation(driver, name, statement, database)
            try:
                await (await peer.run(statement)).consume()
            except Neo4jError:
                pass  # the creation won, or its index is now in the way
            await asyncio.gather(creation, return_exceptions=True)
            await peer.close()
        if await _index_owners(driver, name, database) == [None]:
            return
    pytest.fail("the deadlock left no index behind in 5 attempts")


def _outcome(key: str, n: int = 0) -> dict[str, Any]:
    return {"match_id": f"q_{n:012d}", "candidate_id": "d1", "outcome": "success", "outcome_id": key}


@pytest.fixture(scope="module")
def packs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("leftover-domains")
    shutil.copytree(SYNTHETIC_DOMAINS_ROOT / "orbital-logistics", root / TENANT)
    spec = yaml.safe_load((root / TENANT / "spec.yaml").read_text())
    spec["domain"]["id"] = TENANT
    (root / TENANT / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    return root


@pytest.fixture
async def tenant(graph_driver: Any, packs: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Any, None]:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    await _fresh_database(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(packs)))
    yield graph_driver
    get_state().reset()
    await graph_driver.execute_query(f"DROP DATABASE `{TENANT}` IF EXISTS DESTROY DATA WAIT", database="system")


@pytest.fixture
async def stored(tenant: Any) -> Any:
    await _query(tenant, f"UNWIND range(1, $n) AS i CREATE (:{LABEL} {{outcome_id: 'stored-' + i}})", n=STORED)
    return tenant


@pytest.mark.parametrize("read_first", [False, True], ids=["flag-off", "flag-on"])
async def test_an_outcome_is_recorded_on_a_database_that_holds_the_leftover(
    stored: Any, monkeypatch: pytest.MonkeyPatch, read_first: bool
) -> None:
    monkeypatch.setattr(settings, FLAG, read_first)
    await _leave_index_behind(stored)

    assert (await handle_outcomes(TENANT, _outcome("after-leftover")))["status"] == "recorded"

    assert await _index_owners(stored) == [NAME]


async def test_concurrent_outcomes_are_all_recorded_on_a_database_that_holds_the_leftover(stored: Any) -> None:
    await _leave_index_behind(stored)

    replies = await asyncio.gather(
        *(handle_outcomes(TENANT, _outcome(f"many-{i}", i)) for i in range(CALLERS)), return_exceptions=True
    )

    assert [r["status"] if isinstance(r, dict) else repr(r) for r in replies] == ["recorded"] * CALLERS
    assert await _index_owners(stored) == [NAME]
    assert stored.circuit_breaker.state.name == "CLOSED"


async def test_a_creation_in_progress_elsewhere_is_never_dropped(stored: Any) -> None:
    """The removal itself, run against a healthy creation: the server holds it off and the creation completes."""
    creation = await _start_creation(stored)
    assert await _index_owners(stored) == [None]  # to SHOW INDEXES it looks like a leftover

    await asyncio.gather(*(handlers._drop_leftover_index(stored, TENANT, INDEX) for _ in range(3)))
    await creation  # not aborted

    assert await _index_owners(stored) == [NAME]
    assert stored.circuit_breaker.state.name == "CLOSED"


async def test_another_index_under_that_name_is_left_alone_and_the_outcome_refused(tenant: Any) -> None:
    await _query(tenant, f"CREATE INDEX {NAME} FOR (n:OrbitalDepot) ON (n.depot_id)")

    with pytest.raises(ExecutionError, match="could not enforce outcome_id uniqueness"):
        await handle_outcomes(TENANT, _outcome("refused"))

    assert await _index_owners(tenant) == [None]
    assert await _query(tenant, f"MATCH (o:{LABEL}) RETURN o") == []


async def test_first_outcomes_at_once_on_fresh_databases_are_recorded_once_each(tenant: Any) -> None:
    for _ in range(FRESH_DATABASES):
        await _fresh_database(tenant)

        replies = await asyncio.gather(
            *(handle_outcomes(TENANT, _outcome(f"first-{i}", i)) for i in range(CALLERS)), return_exceptions=True
        )

        assert [r["status"] if isinstance(r, dict) else repr(r) for r in replies] == ["recorded"] * CALLERS
        rows = await _query(tenant, f"MATCH (o:{LABEL}) RETURN o.outcome_id AS key ORDER BY key")
        assert [row["key"] for row in rows] == [f"first-{i}" for i in range(CALLERS)]
        assert await _index_owners(tenant) == [NAME]
