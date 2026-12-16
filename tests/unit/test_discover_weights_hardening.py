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
