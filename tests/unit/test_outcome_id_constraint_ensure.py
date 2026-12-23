"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, idempotency, schema]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_outcome_id_constraint_ensure.py
``outcome_id_constraint_ensure_enabled``: the keyed outcome write reads the schema
first and creates the outcome_id constraint only when absent, in a managed
transaction, re-reading after a failure within a bounded number of attempts.
Flag off: the per-write auto-commit statement, unchanged.

A leftover index (the constraint's name, no constraint) is dropped when, and only
when, the server's answer to the CREATE names it, in both flag states.

The concurrent proof on a real Neo4j is
tests/integration/test_outcome_id_constraint_concurrency.py.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from neo4j.exceptions import ClientError, DatabaseError, Neo4jError

from engine import handlers
from engine.config.settings import settings

pytestmark = pytest.mark.unit

FLAG = "outcome_id_constraint_ensure_enabled"
LABEL = "DockingResult"
NAME = "ceg_outcome_id_DockingResult"
CREATE = handlers._outcome_id_constraint_query(LABEL)
SPEC: Any = SimpleNamespace(domain=SimpleNamespace(id="orbital-logistics"))


class _Driver:
    """Answers SHOW CONSTRAINTS from ``present`` and records every statement."""

    def __init__(self, present: list[bool], write_errors: list[Exception | None] | None = None) -> None:
        self.present = list(present)
        self.write_errors = list(write_errors or [])
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def execute_query(self, cypher: str = "", parameters: dict[str, Any] | None = None, **_: Any) -> Any:
        self.calls.append(("query", cypher, parameters or {}))
        if cypher.startswith("SHOW CONSTRAINTS"):
            return [{"name": NAME}] if self.present.pop(0) else []
        return []

    async def execute_write(self, cypher: str = "", parameters: dict[str, Any] | None = None, **_: Any) -> Any:
        self.calls.append(("write", cypher, parameters or {}))
        error = self.write_errors.pop(0) if self.write_errors else None
        if error is not None:
            raise error
        return {}


@pytest.fixture(autouse=True)
def _label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handlers, "_outcome_label", lambda *_a: LABEL)


async def _ensure(driver: _Driver, *, keyed: bool = True) -> None:
    await handlers._ensure_keyed_outcome_constraint(driver, SPEC, "orbital-logistics", keyed=keyed)  # type: ignore[arg-type]


def _kinds(driver: _Driver) -> list[tuple[str, str]]:
    return [(kind, cypher.split(" ")[0]) for kind, cypher, _ in driver.calls]


class TestFlagOn:
    @pytest.fixture(autouse=True)
    def _on(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, FLAG, True)

    async def test_present_runs_no_schema_statement(self) -> None:
        driver = _Driver(present=[True])
        await _ensure(driver)
        assert _kinds(driver) == [("query", "SHOW")]
        assert driver.calls[0][2] == {"name": NAME}

    async def test_absent_is_created_in_a_managed_write(self) -> None:
        driver = _Driver(present=[False])
        await _ensure(driver)
        assert _kinds(driver) == [("query", "SHOW"), ("write", "CREATE")]
        assert driver.calls[1][1] == CREATE

    async def test_a_failed_create_is_re_read_and_a_concurrent_creation_is_accepted(self) -> None:
        driver = _Driver(present=[False, True], write_errors=[RuntimeError("deadlock")])
        await _ensure(driver)
        assert _kinds(driver) == [("query", "SHOW"), ("write", "CREATE"), ("query", "SHOW")]

    async def test_bounded_attempts_then_fail_closed(self) -> None:
        driver = _Driver(present=[False] * 3, write_errors=[RuntimeError("deadlock")] * 3)
        with pytest.raises(handlers.ExecutionError, match="could not enforce outcome_id uniqueness"):
            await _ensure(driver)
        assert [k for k, _ in _kinds(driver)].count("write") == handlers._OUTCOME_ID_CONSTRAINT_ATTEMPTS

    async def test_an_unkeyed_write_needs_no_constraint(self) -> None:
        driver = _Driver(present=[])
        await _ensure(driver, keyed=False)
        assert driver.calls == []


class TestFlagOff:
    @pytest.fixture(autouse=True)
    def _off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, FLAG, False)

    def test_default_is_off(self) -> None:
        assert type(settings).model_fields[FLAG].default is False

    async def test_the_auto_commit_statement_runs_on_every_keyed_write(self) -> None:
        driver = _Driver(present=[])
        await _ensure(driver)
        await _ensure(driver)
        assert driver.calls == [("query", CREATE, {}), ("query", CREATE, {})]

    async def test_a_failure_fails_closed_as_before(self) -> None:
        class _Failing(_Driver):
            async def execute_query(self, *_a: Any, **_k: Any) -> Any:
                raise RuntimeError("deadlock")

        with pytest.raises(handlers.ExecutionError, match="could not enforce outcome_id uniqueness"):
            await _ensure(_Failing(present=[]))


def test_the_constraint_name_is_the_one_the_statement_creates() -> None:
    assert f"CREATE CONSTRAINT {NAME} IF NOT EXISTS" in CREATE


LEFTOVER = "Neo.ClientError.Schema.IndexWithNameAlreadyExists"


def _error(kind: type[Neo4jError], code: str) -> Neo4jError:
    error = kind("schema")
    error._neo4j_code = code
    assert error.code == code
    return error


class _Schema:
    """A database holding a leftover index: the CREATE is refused with the server's code until it is dropped."""

    def __init__(self, *, leftover: bool = True, listed: bool = True, drop_error: Exception | None = None) -> None:
        self.leftover = leftover
        self.listed = listed  # SHOW INDEXES names it as an unowned index on (label, outcome_id)
        self.drop_error = drop_error
        self.constraint = False
        self.statements: list[str] = []

    def _create(self) -> None:
        if self.leftover:
            raise _error(ClientError, LEFTOVER)
        self.constraint = True

    async def execute_query(self, cypher: str = "", parameters: dict[str, Any] | None = None, **_: Any) -> Any:
        self.statements.append(cypher)
        if cypher.startswith("SHOW CONSTRAINTS"):
            return [{"name": NAME}] if self.constraint else []
        if cypher.startswith("SHOW INDEXES"):
            assert parameters == handlers._outcome_id_index(LABEL)
            return [{"name": NAME}] if self.leftover and self.listed else []
        self._create()
        return []

    async def execute_write(self, function: Any = None, *, cypher: str = "", **_: Any) -> Any:
        if function is not None:
            return await function(self)
        self.statements.append(cypher)
        return self._create()

    async def run(self, cypher: str) -> Any:
        self.statements.append(cypher)
        if self.drop_error is not None:
            # What the server answers when a peer's creation got there first: nothing left to drop.
            self.leftover, self.constraint = False, True
            raise self.drop_error
        self.leftover = False

        async def consume() -> None: ...

        return SimpleNamespace(consume=consume)

    def dropped(self) -> list[str]:
        return [s for s in self.statements if s.startswith("DROP")]


@pytest.mark.parametrize("read_first", [False, True], ids=["flag-off", "flag-on"])
class TestLeftoverIndex:
    @pytest.fixture(autouse=True)
    def _flag(self, monkeypatch: pytest.MonkeyPatch, read_first: bool) -> None:
        monkeypatch.setattr(settings, FLAG, read_first)

    async def test_it_is_dropped_and_the_constraint_created(self, read_first: bool) -> None:
        schema = _Schema()
        await _ensure(schema)  # type: ignore[arg-type]
        assert schema.constraint
        # No IF EXISTS: that form locks the label first and can deadlock a running creation.
        assert schema.dropped() == [f"DROP INDEX {NAME}"]

    async def test_a_drop_the_server_refuses_ends_in_a_new_read_not_in_an_error(self, read_first: bool) -> None:
        schema = _Schema(drop_error=_error(DatabaseError, "Neo.DatabaseError.Schema.IndexDropFailed"))
        await _ensure(schema)  # type: ignore[arg-type]
        assert schema.constraint
        assert schema.statements[-1].startswith("SHOW CONSTRAINTS")

    async def test_an_index_that_is_not_the_leftover_is_never_dropped_and_the_write_is_refused(
        self, read_first: bool
    ) -> None:
        schema = _Schema(listed=False)
        with pytest.raises(handlers.ExecutionError, match="could not enforce outcome_id uniqueness"):
            await _ensure(schema)  # type: ignore[arg-type]
        assert schema.dropped() == []

    async def test_without_the_servers_answer_nothing_is_dropped(self, read_first: bool) -> None:
        schema = _Schema(leftover=False)
        await _ensure(schema)  # type: ignore[arg-type]
        assert not [s for s in schema.statements if s.startswith(("DROP", "SHOW INDEXES"))]


def test_only_an_unowned_index_on_the_outcome_id_counts_as_the_leftover() -> None:
    for condition in ("owningConstraint IS NULL", "labelsOrTypes = [$label]", "properties = $properties"):
        assert condition in handlers._LEFTOVER_INDEX_CYPHER
    index = {"name": NAME, "entity_type": "NODE", "label": LABEL, "properties": ["outcome_id"]}
    assert handlers._outcome_id_index(LABEL) == index
