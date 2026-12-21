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

The concurrent proof on a real Neo4j is
tests/integration/test_outcome_id_constraint_concurrency.py.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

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
