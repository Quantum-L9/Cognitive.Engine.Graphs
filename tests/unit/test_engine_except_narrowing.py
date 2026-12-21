"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, exceptions, scoring, units]
owner: engine-team
status: active
--- /L9_META ---

Engine broad-except handlers narrowed by type only (CEG #642, EXCEPTS-ENGINE-A).

Each site caught ``Exception`` and now catches exactly the types that can reach
it, so runtime behaviour is unchanged: these tests show the handled failures
are still handled and anything outside the set propagates as the same object.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from neo4j.exceptions import ClientError, ConstraintError, CypherSyntaxError, ServiceUnavailable, SessionExpired

from engine.config import units
from engine.config.settings import settings
from engine.config.units import UnitConverter
from engine.graph.circuit_breaker import CircuitOpenError
from engine.handlers import ExecutionError
from engine.scoring import graph_evidence
from engine.scoring.evidence_priority import EvidenceUnavailableError
from engine.scoring.graph_evidence import GraphEvidenceBinding
from engine.traversal import resolver as resolver_module
from engine.traversal.resolver import ParameterResolutionError, ParameterResolver
from engine.utils.safe_eval import SAFE_EVAL_ERRORS, safe_eval

pytestmark = pytest.mark.unit


def _execution_error(message: str) -> ExecutionError:
    return ExecutionError(message, action="score", tenant="tenant-a")


# ── engine/scoring/graph_evidence.py (GraphEvidenceBinding.read) ──────────


def _driver(exc: BaseException) -> MagicMock:
    driver = MagicMock()
    driver.execute_read = AsyncMock(side_effect=exc)
    return driver


async def _read(exc: BaseException) -> Any:
    return await GraphEvidenceBinding(_driver(exc), {}).read(database="tenant-a", entity_refs=["a:1"])


@pytest.mark.parametrize(
    "exc",
    [
        CircuitOpenError("neo4j", retry_after=5.0),
        ServiceUnavailable("down"),
        SessionExpired("expired"),
        ClientError("x"),
        ConstraintError("x"),
        CypherSyntaxError("x"),
        TimeoutError("x"),
        _execution_error("x"),
        RuntimeError("x"),
        KeyError("x"),
        ValueError("x"),
        TypeError("x"),
    ],
)
def test_every_type_the_outage_check_accepts_is_caught(exc: Exception) -> None:
    """The narrowed handler is lossless: outside its tuple, _is_graph_outage is always False."""
    caught = isinstance(exc, (*graph_evidence._OUTAGE_CANDIDATES, ExecutionError))
    if not caught:
        assert graph_evidence._is_graph_outage(exc) is False


async def test_a_translated_outage_is_still_caught_and_blocks_the_score() -> None:
    translated = _execution_error("transaction timed out")
    translated.__cause__ = ClientError("failed to obtain a connection from the pool within 60.0s (timeout)")
    assert graph_evidence._is_graph_outage(translated) is True
    with pytest.raises(EvidenceUnavailableError, match="unavailable"):
        await _read(translated)


@pytest.mark.parametrize("exc", [RuntimeError("defect"), KeyError("defect"), _execution_error("bad cypher")])
async def test_anything_else_propagates_as_the_same_object(exc: Exception) -> None:
    with pytest.raises(type(exc)) as raised:
        await _read(exc)
    assert raised.value is exc


# ── engine/config/units.py (UnitConverter._eval_formula) ──────────────────


def _eval_formula_as_float(formula: str) -> float:
    return float(safe_eval(formula, {"value": 3.0}))


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("value +", SyntaxError),  # ast.parse
        ("value / 0", ZeroDivisionError),  # ArithmeticError
        ("log(0)", ValueError),  # math domain error
        ("exp(1000)", ValueError),  # overflow, converted by safe_eval
        ("unknown", ValueError),  # unknown name
        ("sqrt", TypeError),  # float() of a bare function
        ("sqrt(1, 2)", TypeError),  # wrong argument count
        ("value" + " + 1" * 200_000, (RecursionError, MemoryError, ValueError)),  # pathological nesting
    ],
)
def test_every_formula_failure_is_caught_and_leaves_the_value(formula: str, expected: Any) -> None:
    with pytest.raises(expected):
        _eval_formula_as_float(formula)
    assert UnitConverter()._eval_formula(formula, 3.0) == 3.0


def test_the_safe_eval_error_set_is_not_a_catch_all() -> None:
    assert Exception not in SAFE_EVAL_ERRORS
    assert not issubclass(RuntimeError, SAFE_EVAL_ERRORS)
    assert not issubclass(AttributeError, SAFE_EVAL_ERRORS)


def test_an_unexpected_formula_error_now_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("evaluator defect")

    monkeypatch.setattr(units, "safe_eval", boom)
    _s5778_arg3 = UnitConverter()
    with pytest.raises(RuntimeError, match="evaluator defect"):
        _s5778_arg3._eval_formula("value * 2", 3.0)


def test_a_valid_formula_still_converts() -> None:
    assert UnitConverter()._eval_formula("value * 2", 3.0) == 6.0


# ── engine/traversal/resolver.py (ParameterResolver.resolve_parameters) ────

# Query data is JSON: strings, lists and mappings reach safe_eval as operands.
_HOSTILE_QUERY_DATA = [
    ("a % b", {"a": "%(k)s", "b": {}}, KeyError),
    ("a % b", {"a": "%s %s", "b": ["x"]}, TypeError),
    ("a * n", {"a": "x", "n": 10**19}, ValueError),
    ("a * n", {"a": [1], "n": 10**10}, MemoryError),
    ("a - n", {"a": None, "n": 1}, TypeError),
    ("log(a)", {"a": "x"}, TypeError),
    ("a / n", {"a": 1, "n": 0}, ZeroDivisionError),
    ("missing / 12.0", {}, ValueError),
]


def _resolver(expression: str) -> ParameterResolver:
    spec = MagicMock()
    spec.derivedparameters = [SimpleNamespace(name="derived", expression=expression)]
    return ParameterResolver(spec)


@pytest.mark.parametrize(("expression", "query", "expected"), _HOSTILE_QUERY_DATA)
def test_every_expression_failure_is_in_the_caught_set(expression: str, query: dict[str, Any], expected: type) -> None:
    with pytest.raises(expected) as raised:
        safe_eval(expression, query)
    assert isinstance(raised.value, SAFE_EVAL_ERRORS)


@pytest.mark.parametrize(("expression", "query", "expected"), _HOSTILE_QUERY_DATA)
def test_lenient_mode_still_leaves_a_failed_parameter_unresolved(
    expression: str, query: dict[str, Any], expected: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "param_strict_mode", False)
    assert "derived" not in _resolver(expression).resolve_parameters(query)


@pytest.mark.parametrize(("expression", "query", "expected"), _HOSTILE_QUERY_DATA)
def test_strict_mode_still_raises_parameter_resolution_error(
    expression: str, query: dict[str, Any], expected: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "param_strict_mode", True)
    _s5778_arg2 = _resolver(expression)
    with pytest.raises(ParameterResolutionError, match="derived") as raised:
        _s5778_arg2.resolve_parameters(query)
    assert isinstance(raised.value.__cause__, expected)


def test_an_unexpected_resolver_error_now_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("evaluator defect")

    monkeypatch.setattr(settings, "param_strict_mode", False)
    monkeypatch.setattr(resolver_module, "safe_eval", boom)
    _s5778_arg1 = _resolver("a + 1")
    with pytest.raises(RuntimeError, match="evaluator defect"):
        _s5778_arg1.resolve_parameters({"a": 1})


def test_a_valid_expression_still_resolves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "param_strict_mode", True)
    assert _resolver("a / 12.0").resolve_parameters({"a": 24})["derived"] == 2.0
