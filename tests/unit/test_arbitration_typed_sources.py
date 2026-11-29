"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, arbitration, scoring]
owner: engine-team
status: active
--- /L9_META ---

CEG-01 / CEG-02 / CEG-13 (external audits, 2026-11-27 / 2026-11-28): constraint
knownness is the scoring compiler's projected ``<dim>__known`` column (#583),
computed in the scoring ``WITH`` while every operand, traversal aliases
included, is in scope. Arbitration consumes it and reconstructs no operand
predicate:

* the hard ``WHERE`` and the soft ``CASE`` test ``NOT coalesce(<dim>__known, false)``;
* the soft-penalty ``WITH`` passes the ``__known`` columns through, so the
  per-candidate collapse can still project ``dimension_known``;
* the Python pass reads the returned ``dimension_known`` map.

The operand semantics (temporal / categorical known when non-null, numeric
known when not null and not NaN, a default property when ``candidateprop`` is
omitted) are the assembler's and are tested with it; here they are exercised
end to end through ``handle_match``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.config.schema import ArbitrationConstraintSpec, DecisionArbitrationSpec, ScoringDimensionSpec
from engine.config.settings import settings
from engine.handlers import (
    _arbitration_constraint_cypher,
    _arbitration_constraint_dicts,
    handle_match,
    init_dependencies,
)
from engine.scoring.pareto_integrator import apply_constraint_penalties
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

ORBITAL = "orbital-logistics"
DIRECTION = "window_to_depot"


def _dim(**kw: Any) -> ScoringDimensionSpec:
    base = {"source": "candidateproperty", "weightkey": f"w_{kw['name']}", "defaultweight": 0.1}
    return ScoringDimensionSpec(**(base | kw))


DIMS = {
    "recency": _dim(name="recency", computation="temporalproximity", candidateprop="last_seen"),
    "cohort": _dim(name="cohort", computation="communitymatch", candidateprop="community"),
    "fallback": _dim(name="fallback", computation="candidateproperty", defaultwhennull=0.8),
    "reliability": _dim(name="reliability", computation="candidateproperty", candidateprop="reliability"),
}


def _spec(dimension: str, threshold: float, *, hard: bool = True) -> Any:
    spec = synthetic_loader().load_domain(ORBITAL)
    scoring = spec.scoring.model_copy(update={"dimensions": [*spec.scoring.dimensions, DIMS[dimension]]})
    constraint = ArbitrationConstraintSpec(dimension=dimension, threshold=threshold, hard=hard, penalty=0.5)
    arbitration = DecisionArbitrationSpec(enabled=True, constraints=[constraint])
    return spec.model_copy(update={"scoring": scoring, "decision_arbitration": arbitration})


def test_flags_are_on() -> None:
    assert settings.arbitration_unknown_fails_constraint_enabled is True
    assert settings.dimension_knownness_projection_enabled is True


class _Driver:
    def __init__(self) -> None:
        self.cypher = ""

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.cypher = cypher
        return []


async def _cypher(spec: Any) -> str:
    loader = MagicMock()
    loader.load_domain.return_value = spec
    loader.list_domains.return_value = [ORBITAL]
    driver = _Driver()
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    await handle_match(ORBITAL, {"query": {}, "match_direction": DIRECTION, "top_n": 5})
    return driver.cypher


class TestCypherConsumesProjectedKnownness:
    @pytest.mark.parametrize("dimension", sorted(DIMS))
    async def test_hard_where_tests_the_projected_column(self, dimension: str) -> None:
        cypher = await _cypher(_spec(dimension, 0.5))
        where = next(line for line in cypher.splitlines() if line.startswith("WHERE NOT ("))
        assert f"NOT coalesce({dimension}__known, false)" in where
        assert "toFloatOrNull(" not in where  # no reconstructed operand predicate
        assert "candidate." not in where  # only columns the scoring WITH projected

    async def test_soft_case_tests_it_and_the_penalty_with_carries_the_columns(self) -> None:
        cypher = await _cypher(_spec("reliability", 0.5, hard=False))
        penalty = next(line for line in cypher.splitlines() if "$arb_soft_penalty_0" in line)
        assert "NOT coalesce(reliability__known, false)" in penalty
        for name in ("depot_reliability", "port_capacity", "reliability"):
            assert f", {name}__known" in penalty  # passed through for the collapse
        assert "dimension_known" in cypher.split(penalty, 1)[1]

    def test_without_projected_columns_the_alias_alone_decides(self) -> None:
        hard, _soft, _params = _arbitration_constraint_cypher(_spec("reliability", 0.5), ["reliability"])
        assert hard == "NOT (reliability IS NULL OR isNaN(reliability) OR reliability < $arb_hard_threshold_0)"


def _row(dimension: str, score: float, known: bool | None) -> dict[str, Any]:
    row: dict[str, Any] = {"candidate": {}, "score": score, "dimension_scores": {dimension: score}}
    if known is not None:
        row["dimension_known"] = {dimension: known}
    return row


class TestPythonPassReadsDimensionKnown:
    def test_unknown_fails_known_passes(self) -> None:
        dicts = _arbitration_constraint_dicts(_spec("fallback", 0.7), ["fallback"])
        defaulted = _row("fallback", 0.8, known=False)  # scored defaultwhennull, source missing
        stored = _row("fallback", 0.8, known=True)
        assert apply_constraint_penalties([defaulted, stored], dicts) == [stored]

    def test_known_zero_passes_threshold_zero(self) -> None:
        dicts = _arbitration_constraint_dicts(_spec("reliability", 0.0), ["reliability"])
        zero = _row("reliability", 0.0, known=True)
        nan_source = _row("reliability", 0.0, known=False)
        assert apply_constraint_penalties([zero, nan_source], dicts) == [zero]

    def test_no_knownness_map_falls_back_to_the_score(self) -> None:
        dicts = _arbitration_constraint_dicts(_spec("recency", 0.5), ["recency"])
        row = _row("recency", 1.0, known=None)
        assert apply_constraint_penalties([row], dicts) == [row]
