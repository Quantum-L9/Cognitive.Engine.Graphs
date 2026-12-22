"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, relationship, outcomes, schema, concurrency]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_constraint_ensure_memo.py
``constraint_ensure_memo_enabled`` against a real Neo4j Enterprise: relationship
sync and keyed outcomes stop sending one schema statement per request, and the
guarantee their constraints give is unchanged.

* Two concurrent writers of one ``evidence_ref`` on different endpoint pairs are
  still refused down to one edge while neither of them ensured the constraint
  (both rode the memo), and concurrent first writes of one ``outcome_id`` still
  record one node.
* A constraint dropped while the process runs is not created again while the
  process's confirmation holds, and is created again by the first request after
  that confirmation expires. Neither half races the wall clock: the memo's TTL
  (``engine.state.CONSTRAINT_MEMO_TTL_SECONDS``; the unit suite pins its value)
  is lengthened so a slow host cannot expire the confirmation mid-test, and the
  expiry is made by ageing the confirmation past the TTL, not by sleeping.
* Concurrent first callers on a database the process has not confirmed still all
  record (the scenario of test_outcome_id_constraint_concurrency.py, with the
  process's confirmation dropped as well as the constraint).

The pack is the synthetic ``cheese-aging`` / ``orbital-logistics`` vocabulary; no
product domain is involved. Requires the Neo4j fixture.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml
from neo4j.exceptions import ConstraintError

import engine.state as state_module
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from engine.handlers import ExecutionError, ValidationError, handle_outcomes, handle_sync, init_dependencies
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT
from tests.fixtures.orbital_match import ORBITAL, depot

pytestmark = pytest.mark.integration

FLAG = "constraint_ensure_memo_enabled"
CAVES = "cm-cheese-aging"
SUBJECTS = ["creamery.cave:101", "creamery.cave:102"]
AFFINEUR = "creamery.affineur:7"
EDGE_CONSTRAINT = "ceg_relationship_evidence_TENDED_BY"
OUTCOME_CONSTRAINT = "ceg_outcome_id_DockingResult"
LONG_TTL = 3600.0
CALLERS = 8
ROUNDS = 4


# ── Helpers ────────────────────────────────────────────────────────────────────


async def _constraint_present(driver: GraphDriver, database: str, name: str) -> bool:
    rows = await driver.execute_query(
        "SHOW CONSTRAINTS YIELD name WHERE name = $name RETURN name", parameters={"name": name}, database=database
    )
    return bool(rows)


async def _drop(driver: GraphDriver, database: str, name: str) -> None:
    await driver.execute_query(f"DROP CONSTRAINT {name} IF EXISTS", parameters={}, database=database)
    assert not await _constraint_present(driver, database, name)


def _expire(driver: GraphDriver, database: str) -> None:
    """Age every confirmation this process holds for ``database`` just past the memo's TTL.

    The call the handler makes (``confirm_constraint``) with a stamp older than
    the TTL, so the memo's own expiry decides the next request and no test
    sleeps. Fails when the process holds no confirmation to age.
    """
    state = state_module.get_state()
    stale = time.monotonic() - state_module.CONSTRAINT_MEMO_TTL_SECONDS - 0.001
    held = [statement for held_database, statement in state._confirmed_constraints if held_database == database]
    assert held, f"this process holds no constraint confirmation for {database}"
    for statement in held:
        state.confirm_constraint(driver, database, statement, stale)


class _Spy:
    """Records the text of every statement sent through GraphDriver while installed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.statements: list[str] = []
        for method in ("execute_query", "execute_write"):
            real = getattr(GraphDriver, method)

            def make(real: Any) -> Any:
                async def spy(driver: GraphDriver, *args: Any, **kwargs: Any) -> Any:
                    self.statements.append(str(kwargs.get("cypher", args[0] if args else "")))
                    return await real(driver, *args, **kwargs)

                return spy

            monkeypatch.setattr(GraphDriver, method, make(real))

    def schema(self) -> list[str]:
        return [s for s in self.statements if s.startswith(("CREATE CONSTRAINT", "SHOW CONSTRAINTS"))]

    def clear(self) -> None:
        self.statements.clear()


# ── Relationship evidence sync ─────────────────────────────────────────────────


@pytest.fixture(scope="module")
def caves_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("memo-domains")
    source = SYNTHETIC_DOMAINS_ROOT / "cheese-aging"
    spec = yaml.safe_load((source / "spec.yaml").read_text())
    spec["domain"]["id"] = CAVES
    for endpoint in (
        {"path": "/v1/sync/affineurs", "targetnode": "Affineur", "idproperty": "affineur_id"},
        {"path": "/v1/sync/tended-by", "targetedge": "TENDED_BY", "fromnode": "AgingCave", "tonode": "Affineur"},
    ):
        spec["sync"]["endpoints"].append({"method": "POST", "batchstrategy": "UNWINDMERGE", **endpoint})
    (root / CAVES).mkdir()
    (root / CAVES / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    for extra in source.iterdir():
        if extra.name != "spec.yaml" and extra.is_file():
            shutil.copy(extra, root / CAVES / extra.name)
    return root


@pytest_asyncio.fixture
async def caves(
    graph_driver: GraphDriver, caves_root: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[GraphDriver, None]:
    monkeypatch.setattr(settings, "relationship_sync_enabled", True)
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", False)
    await graph_driver.execute_query(f"CREATE DATABASE `{CAVES}` IF NOT EXISTS WAIT", database="system")
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=CAVES)
    await _drop(graph_driver, CAVES, EDGE_CONSTRAINT)
    state_module.get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(caves_root)))
    await handle_sync(CAVES, {"entity_type": "aging-caves", "batch": [{"cave_id": ref} for ref in SUBJECTS]})
    await handle_sync(CAVES, {"entity_type": "affineurs", "batch": [{"affineur_id": AFFINEUR}]})
    yield graph_driver
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=CAVES)
    state_module.get_state().reset()


def _edge(ref: str, subject: int = 0) -> dict[str, Any]:
    return {
        "from_id": SUBJECTS[subject],
        "to_id": AFFINEUR,
        "evidence_ref": ref,
        "source_ref": "source:memo",
        "confidence": 0.8,
        "assertion_status": "observed",
        "polarity": "positive",
    }


async def _sync(*rows: dict[str, Any]) -> dict[str, Any]:
    return await handle_sync(CAVES, {"entity_type": "tended-by", "batch": list(rows)})


async def _refs(driver: GraphDriver) -> list[str]:
    rows = await driver.execute_query(
        "MATCH ()-[r:TENDED_BY]->() RETURN r.evidence_ref AS ref ORDER BY ref", database=CAVES
    )
    return [row["ref"] for row in rows]


@pytest.mark.parametrize(("enabled", "expected"), [(False, 4), (True, 1)], ids=["flag-off", "flag-on"])
async def test_relationship_sync_ensures_per_request_or_once(
    caves: GraphDriver, monkeypatch: pytest.MonkeyPatch, enabled: bool, expected: int
) -> None:
    monkeypatch.setattr(settings, FLAG, enabled)
    spy = _Spy(monkeypatch)
    for i in range(4):
        assert (await _sync(_edge(f"evidence:count:{i}")))["created_count"] == 1
    assert len(spy.schema()) == expected
    assert await _constraint_present(caves, CAVES, EDGE_CONSTRAINT)
    assert len(await _refs(caves)) == 4


async def test_flag_on_concurrent_writers_of_one_evidence_ref_are_refused_on_a_memoised_constraint(
    caves: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    spy = _Spy(monkeypatch)
    for round_ in range(5):
        # A committed sync confirms the constraint: the first one creates it, and a later one
        # ensures again whenever the previous round's loser was refused by the constraint.
        spy.clear()
        await _sync(_edge(f"evidence:prime:{round_}"))
        ensures = len(spy.schema())
        assert (ensures == 1) if round_ == 0 else (ensures <= 1), spy.schema()
        spy.clear()
        ref = f"evidence:race:{round_}"
        outcomes = await asyncio.gather(_sync(_edge(ref, 0)), _sync(_edge(ref, 1)), return_exceptions=True)
        # Neither writer ensured: the standing constraint alone refused the second commit.
        assert spy.schema() == []
        successes = [o for o in outcomes if isinstance(o, dict)]
        refusals = [o for o in outcomes if isinstance(o, ValidationError)]
        assert (len(successes), len(refusals)) == (1, 1), outcomes
    refs = await _refs(caves)
    assert [r for r in refs if ":race:" in r] == [f"evidence:race:{i}" for i in range(5)]
    # The database itself still refuses a second edge for one (tenant, evidence_ref).
    with pytest.raises(ConstraintError):
        await caves.execute_write(
            cypher=(
                "MATCH (a:AgingCave {cave_id: $other}), (b:Affineur) "
                "CREATE (a)-[:TENDED_BY {_tenant: $tenant, evidence_ref: $ref}]->(b)"
            ),
            parameters={"other": SUBJECTS[1], "tenant": CAVES, "ref": "evidence:race:0"},
            database=CAVES,
        )


async def test_flag_on_concurrent_identical_replays_record_one_edge(
    caves: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    await _sync(_edge("evidence:prime"))
    outcomes = await asyncio.gather(*(_sync(_edge("evidence:same")) for _ in range(4)))
    assert all(o["status"] == "success" for o in outcomes)
    assert (await _refs(caves)).count("evidence:same") == 1


async def test_flag_on_a_dropped_relationship_constraint_is_recreated_within_the_ttl(
    caves: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(state_module, "CONSTRAINT_MEMO_TTL_SECONDS", LONG_TTL)
    await _sync(_edge("evidence:ttl:1"))
    assert await _constraint_present(caves, CAVES, EDGE_CONSTRAINT)

    await _drop(caves, CAVES, EDGE_CONSTRAINT)
    # Inside the TTL the process still counts its confirmation: this is the bounded window.
    await _sync(_edge("evidence:ttl:2"))
    assert not await _constraint_present(caves, CAVES, EDGE_CONSTRAINT)

    # The first request after the TTL ensures again, with no error on the write path to prompt it.
    _expire(caves, CAVES)
    await _sync(_edge("evidence:ttl:3"))
    assert await _constraint_present(caves, CAVES, EDGE_CONSTRAINT)
    assert len(await _refs(caves)) == 3


async def test_flag_on_an_unenforceable_constraint_still_refuses_every_sync(
    caves: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two edges already share one evidence_ref, so the constraint cannot exist: fail closed, every time."""
    monkeypatch.setattr(settings, FLAG, True)
    await caves.execute_write(
        cypher=(
            "MATCH (a:AgingCave), (b:Affineur) "
            "CREATE (a)-[:TENDED_BY {_tenant: $tenant, evidence_ref: 'evidence:dup'}]->(b)"
        ),
        parameters={"tenant": CAVES},
        database=CAVES,
    )
    for i in range(2):
        with pytest.raises(ExecutionError, match="could not enforce evidence identity"):
            await _sync(_edge(f"evidence:blocked:{i}"))
    assert await _refs(caves) == ["evidence:dup", "evidence:dup"]
    assert state_module.get_state()._confirmed_constraints == {}


# ── Keyed outcomes ─────────────────────────────────────────────────────────────

SEED_DEPOT = """
UNWIND $batch AS row
MERGE (n:OrbitalDepot {depot_id: row.depot_id})
SET n += row
"""


@pytest.fixture
async def orbital(engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    await graph_driver.execute_write(cypher=SEED_DEPOT, parameters={"batch": [depot("d1")]}, database=ORBITAL)
    await _unseen(graph_driver)
    return graph_driver


async def _unseen(driver: Any) -> None:
    """A database this process has not confirmed: no constraint, no outcomes, no confirmation."""
    await _drop(driver, ORBITAL, OUTCOME_CONSTRAINT)
    await driver.execute_write(cypher="MATCH (o:DockingResult) DETACH DELETE o", parameters={}, database=ORBITAL)
    state_module.get_state().forget_constraints(ORBITAL)


def _outcome(key: str, n: int = 0) -> dict[str, Any]:
    return {"match_id": f"q_{n:012d}", "candidate_id": "d1", "outcome": "success", "outcome_id": key}


async def _nodes(driver: Any, key: str) -> int:
    rows = await driver.execute_query(
        "MATCH (o:DockingResult {outcome_id: $key}) RETURN count(o) AS n", parameters={"key": key}, database=ORBITAL
    )
    return int(rows[0]["n"])


@pytest.mark.parametrize("read_first", [False, True], ids=["create-if-not-exists", "show-constraints"])
async def test_flag_on_keyed_outcomes_send_one_schema_statement(
    orbital: Any, monkeypatch: pytest.MonkeyPatch, read_first: bool
) -> None:
    monkeypatch.setattr(settings, "outcome_id_constraint_ensure_enabled", read_first)
    await handle_outcomes(ORBITAL, _outcome("memo-first"))
    assert await _constraint_present(orbital, ORBITAL, OUTCOME_CONSTRAINT)
    spy = _Spy(monkeypatch)
    for i in range(4):
        assert (await handle_outcomes(ORBITAL, _outcome(f"memo-{i}", i)))["status"] == "recorded"
    assert spy.schema() == []


async def test_flag_on_concurrent_first_writes_of_one_outcome_id_record_one_node(
    orbital: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await handle_outcomes(ORBITAL, _outcome("memo-prime"))
    spy = _Spy(monkeypatch)
    results = await asyncio.gather(
        *(handle_outcomes(ORBITAL, _outcome("memo-race")) for _ in range(CALLERS)), return_exceptions=True
    )
    # None of them ensured; a writer that loses the uniqueness race is refused by the database.
    assert spy.schema() == []
    unexpected = [r for r in results if isinstance(r, BaseException) and not isinstance(r, ExecutionError)]
    assert not unexpected, unexpected
    assert any(isinstance(r, dict) and r["status"] == "recorded" for r in results)
    assert await _nodes(orbital, "memo-race") == 1


async def test_flag_on_concurrent_first_keyed_outcomes_on_an_unseen_database_all_record(
    orbital: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "outcome_id_constraint_ensure_enabled", True)
    for round_no in range(ROUNDS):
        await _unseen(orbital)
        replies = await asyncio.gather(
            *(handle_outcomes(ORBITAL, _outcome(f"r{round_no}-o{i}", i)) for i in range(CALLERS)),
            return_exceptions=True,
        )
        errors = [r for r in replies if isinstance(r, BaseException)]
        assert errors == [], (round_no, [repr(e) for e in errors])
        assert sorted(r["status"] for r in replies) == ["recorded"] * CALLERS, round_no
        assert await _constraint_present(orbital, ORBITAL, OUTCOME_CONSTRAINT), round_no


async def test_flag_on_a_dropped_outcome_constraint_is_recreated_within_the_ttl(
    orbital: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "CONSTRAINT_MEMO_TTL_SECONDS", LONG_TTL)
    await handle_outcomes(ORBITAL, _outcome("ttl-1", 1))
    assert await _constraint_present(orbital, ORBITAL, OUTCOME_CONSTRAINT)

    await _drop(orbital, ORBITAL, OUTCOME_CONSTRAINT)
    await handle_outcomes(ORBITAL, _outcome("ttl-2", 2))
    assert not await _constraint_present(orbital, ORBITAL, OUTCOME_CONSTRAINT)

    _expire(orbital, ORBITAL)
    await handle_outcomes(ORBITAL, _outcome("ttl-3", 3))
    assert await _constraint_present(orbital, ORBITAL, OUTCOME_CONSTRAINT)
