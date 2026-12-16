"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, pareto, weight-discovery, admin]
owner: engine-team
status: active
--- /L9_META ---

Admin ``discover_weights`` hardening.

NUM-N0 (``pareto_n_samples_bounds_enabled``): ``n_samples`` defaults to
``pareto_n_samples`` and must be an integer in ``[1, pareto_n_samples_max]``;
off restores ``int(payload.get("n_samples", 50))``.

NUM-DIR (``pareto_weight_discovery_direction_enabled``): a ``minimize``
objective is negated when a weight vector ranks outcomes; off restores
maximise-all.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from engine.config.schema import DecisionArbitrationSpec, ParetoConfigSpec, ParetoObjectiveSpec
from engine.config.settings import settings
from engine.handlers import ValidationError, _discover_weights_n_samples, handle_admin, handle_outcomes
from tests.unit.test_outcomes import _plasticos, _wire

pytestmark = pytest.mark.unit


class TestNSamplesBounds:
    @pytest.mark.parametrize("value", [1, 50, 1000])
    def test_in_range_integer_is_accepted(self, value: int) -> None:
        assert _discover_weights_n_samples({"n_samples": value}, "t", settings) == value

    def test_default_is_the_declared_setting(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "pareto_n_samples", 77)
        assert _discover_weights_n_samples({}, "t", settings) == 77

    @pytest.mark.parametrize("value", [0, -1, 1001, 10**9, "abc", "50", 50.0, True, False, None])
    def test_out_of_range_or_non_integer_is_refused(self, value: Any) -> None:
        with pytest.raises(ValidationError, match=r"n_samples must be an integer in \[1, 1000\]"):
            _discover_weights_n_samples({"n_samples": value}, "t", settings)

    def test_ceiling_follows_the_setting(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "pareto_n_samples_max", 10)
        with pytest.raises(ValidationError, match=r"\[1, 10\]"):
            _discover_weights_n_samples({"n_samples": 11}, "t", settings)

    def test_flag_off_restores_legacy_coercion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "pareto_n_samples_bounds_enabled", False)
        assert _discover_weights_n_samples({}, "t", settings) == 50
        assert _discover_weights_n_samples({"n_samples": "5000"}, "t", settings) == 5000
        with pytest.raises(ValueError):
            _discover_weights_n_samples({"n_samples": "abc"}, "t", settings)


@pytest.fixture
def discovery_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "feedback_enabled", True)
    monkeypatch.setattr(settings, "unvalidated_domain_packs_enabled", True)
    monkeypatch.setattr(settings, "pareto_weight_discovery_enabled", True)
    monkeypatch.delenv("TENANT_ALLOWLIST", raising=False)
    from engine.feedback.convergence import ConvergenceLoop

    monkeypatch.setattr(ConvergenceLoop, "on_outcome_recorded", AsyncMock(return_value={}))


async def _seed(objectives: list[ParetoObjectiveSpec]) -> None:
    arbitration = DecisionArbitrationSpec(enabled=True, pareto_config=ParetoConfigSpec(objectives=objectives))
    _wire(_plasticos().model_copy(update={"decision_arbitration": arbitration}))
    for i in range(10):
        await handle_outcomes(
            "plasticos",
            {
                "match_id": f"m{i}",
                "candidate_id": "F1",
                "outcome": "success",
                "fingerprint": {"dimension_scores": {"revenue": 0.1 * i, "cost": 0.1 * i}, "was_selected": i < 3},
            },
        )


class TestHandlerWiring:
    async def test_handler_refuses_an_unbounded_request(self, discovery_on: None) -> None:
        await _seed([ParetoObjectiveSpec(dimension="revenue")])
        discover = AsyncMock(return_value=[])
        with patch("engine.scoring.weight_discovery.adaptive_weight_discovery", discover):
            with pytest.raises(ValidationError, match="n_samples"):
                await handle_admin(
                    "plasticos", {"subaction": "discover_weights", "domain_id": "plasticos", "n_samples": 5000}
                )
        discover.assert_not_awaited()

    async def test_handler_passes_the_bounded_value(self, discovery_on: None) -> None:
        await _seed([ParetoObjectiveSpec(dimension="revenue")])
        discover = AsyncMock(return_value=[])
        with patch("engine.scoring.weight_discovery.adaptive_weight_discovery", discover):
            await handle_admin("plasticos", {"subaction": "discover_weights", "domain_id": "plasticos", "n_samples": 7})
        assert discover.await_args.kwargs["n_samples"] == 7


class TestMinimizeDirection:
    """NUM-DIR (``pareto_weight_discovery_direction_enabled``): a minimised
    objective ranks lower values higher when a weight vector is evaluated."""

    # Selected outcomes are the cheap ones; cost is minimised.
    HISTORY: list[dict[str, Any]] = [{"dimension_scores": {"cost": 0.1 * i}, "was_selected": i < 3} for i in range(10)]

    def test_minimised_objective_rewards_low_values(self) -> None:
        from engine.scoring.pareto import _evaluate_weight_vector

        ndcg_min, _, _ = _evaluate_weight_vector({"cost": 1.0}, self.HISTORY, 0.1, {"cost": "minimize"})
        ndcg_max, _, _ = _evaluate_weight_vector({"cost": 1.0}, self.HISTORY, 0.1, None)
        assert ndcg_min == pytest.approx(1.0)
        assert ndcg_max < ndcg_min

    def test_maximise_and_none_are_identical(self) -> None:
        from engine.scoring.pareto import discover_pareto_weights

        dims = ["cost", "quality"]
        history = [
            {"dimension_scores": {"cost": 0.1 * i, "quality": 0.05 * (i % 4)}, "was_selected": i % 3 == 0}
            for i in range(12)
        ]
        plain = discover_pareto_weights(dims, {}, history, n_samples=40, seed=7)
        explicit = discover_pareto_weights(
            dims, {}, history, n_samples=40, seed=7, directions={"cost": "maximize", "quality": "maximize"}
        )
        assert plain == explicit

    async def test_handler_passes_declared_directions(self, discovery_on: None) -> None:
        await _seed(
            [ParetoObjectiveSpec(dimension="revenue"), ParetoObjectiveSpec(dimension="cost", direction="minimize")]
        )
        discover = AsyncMock(return_value=[])
        with patch("engine.scoring.weight_discovery.adaptive_weight_discovery", discover):
            await handle_admin("plasticos", {"subaction": "discover_weights", "domain_id": "plasticos"})
        assert discover.await_args.kwargs["directions"] == {"revenue": "maximize", "cost": "minimize"}

    async def test_flag_off_restores_maximise_all(self, discovery_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "pareto_weight_discovery_direction_enabled", False)
        await _seed([ParetoObjectiveSpec(dimension="cost", direction="minimize")])
        discover = AsyncMock(return_value=[])
        with patch("engine.scoring.weight_discovery.adaptive_weight_discovery", discover):
            await handle_admin("plasticos", {"subaction": "discover_weights", "domain_id": "plasticos"})
        assert discover.await_args.kwargs["directions"] is None


class TestResponseEnvelope:
    """CONTRACT-23: ``discover_weights`` answers carry ``status`` and ``subaction``.

    The keys come from ``_admin_response_contract`` (RU-014), which wraps
    ``handle_admin``; the branch's own return dicts do not set ``subaction``, so
    these pin that every exit still reaches the caller stamped.
    """

    PAYLOAD: dict[str, Any] = {"subaction": "discover_weights", "domain_id": "plasticos", "n_samples": 7}

    async def test_discovered_response_is_stamped(self, discovery_on: None) -> None:
        from engine.scoring.pareto import WeightVector

        await _seed([ParetoObjectiveSpec(dimension="revenue")])
        vector = WeightVector(weights={"revenue": 1.0}, ndcg_score=0.5, coverage_score=1.0)
        with patch("engine.scoring.weight_discovery.adaptive_weight_discovery", AsyncMock(return_value=[vector])):
            result = await handle_admin("plasticos", self.PAYLOAD)
        assert result["status"] == "weights_discovered"
        assert result["subaction"] == "discover_weights"

    async def test_insufficient_data_response_is_stamped(self, discovery_on: None) -> None:
        arbitration = DecisionArbitrationSpec(
            enabled=True, pareto_config=ParetoConfigSpec(objectives=[ParetoObjectiveSpec(dimension="revenue")])
        )
        _wire(_plasticos().model_copy(update={"decision_arbitration": arbitration}))
        result = await handle_admin("plasticos", self.PAYLOAD)
        assert result["status"] == "insufficient_data"
        assert result["subaction"] == "discover_weights"
