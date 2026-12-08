"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, graph, circuit-breaker, failure-classification]
owner: engine-team
status: active
--- /L9_META ---

Characterization of the process-wide Neo4j circuit breaker's failure classification.

Observed behaviour (shipped default ``neo4j_circuit_ignore_client_errors=True``): every
exception that is not a ``neo4j.exceptions.ClientError`` counts as a breaker failure, so a
Neo4j service or transient error (``ServiceUnavailable``, ``TransientError``), ``OSError``,
``TypeError``, ``ValueError`` and ``KeyError`` each count toward opening the breaker (a plain
``ClientError`` is neutral and does not count, except the credential classes
``AuthError``/``TokenExpired``/``Forbidden``); and because one ``CircuitBreaker`` named
``neo4j`` is shared by every tenant database, repeated ``TypeError``s from one tenant open
the breaker and the next query for a second tenant fails fast with ``CircuitOpenError``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from neo4j.exceptions import ServiceUnavailable, TransientError

from engine.graph.circuit_breaker import BreakerState, CircuitOpenError
from engine.graph.driver import GraphDriver, _is_breaker_failure

pytestmark = pytest.mark.unit


def _driver_with_session_errors(errors: dict[str, BaseException | None]) -> GraphDriver:
    """A GraphDriver whose session.run raises errors[database] (None = returns one row)."""
    driver = GraphDriver(uri="bolt://localhost:7687")
    driver._driver = MagicMock()

    def _session(database: str) -> Any:
        session = AsyncMock()
        error = errors.get(database)
        if error is not None:
            session.run = AsyncMock(side_effect=error)
        else:
            result = AsyncMock()
            result.data = AsyncMock(return_value=[{"ok": 1}])
            session.run = AsyncMock(return_value=result)
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=session)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    driver._driver.session.side_effect = _session
    return driver


class TestBreakerFailureClassification:
    """Exceptions that count toward opening the process-wide Neo4j breaker."""

    @pytest.mark.parametrize(
        "exc",
        [
            ServiceUnavailable("Couldn't connect to Neo4j"),
            TransientError("database unavailable"),
            OSError("connection reset"),
            TypeError("not a string"),
            ValueError("bad value"),
            KeyError("missing key"),
        ],
    )
    def test_counts_as_breaker_failure(self, exc: BaseException) -> None:
        assert _is_breaker_failure(exc) is True


class TestRepeatedTypeErrorsOpenBreakerForSecondTenant:
    """Repeated TypeErrors from one tenant open the shared breaker for every tenant."""

    @pytest.mark.asyncio
    async def test_second_tenant_rejected_after_first_tenant_typeerrors(self) -> None:
        driver = _driver_with_session_errors({"tenant-a": TypeError("bad query argument"), "tenant-b": None})
        threshold = driver.circuit_breaker.failure_threshold

        for _ in range(threshold):
            with pytest.raises(TypeError):
                await driver.execute_query("RETURN 1", database="tenant-a")

        assert driver.circuit_breaker.state == BreakerState.OPEN

        with pytest.raises(CircuitOpenError):
            await driver.execute_query("RETURN 1", database="tenant-b")
