"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, recovery, inference, obligation]
owner: engine-team
status: active
--- /L9_META ---

M2-L7 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P06), unit witnesses:

* L7-6 / L7-8: the three settings, their defaults and validated ranges; the flag is documented.
* L7-4: with the flag off ``start_recovery`` creates no task.
* The recovery task is cancelled by ``EngineState.reset``; a pass skips a tenant outside the
  allowlist and a domain whose graph-read trigger is inactive, reading nothing for either.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from engine.config.settings import Settings, settings

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def test_the_recovery_flag_is_a_bool_that_defaults_off_and_is_documented() -> None:
    field = Settings.model_fields["graph_inference_obligation_recovery_enabled"]
    assert (field.annotation, field.default) == (bool, False)
    docs = (ROOT / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")
    for name in (
        "graph_inference_obligation_recovery_enabled",
        "graph_inference_recovery_interval_seconds",
        "graph_inference_recovery_batch_size",
    ):
        assert name in docs, name


@pytest.mark.parametrize(
    ("name", "default", "low", "high"),
    [
        ("graph_inference_recovery_interval_seconds", 300, 30, 3600),
        ("graph_inference_recovery_batch_size", 100, 1, 1000),
    ],
)
def test_the_recovery_bounds_are_validated(name: str, default: int, low: int, high: int) -> None:
    assert Settings.model_fields[name].default == default
    assert getattr(Settings(**{name: low}), name) == low
    assert getattr(Settings(**{name: high}), name) == high
    for outside in (low - 1, high + 1):
        with pytest.raises(ValidationError):
            Settings(**{name: outside})


@pytest.mark.asyncio
async def test_with_the_flag_off_no_recovery_task_is_created(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.feedback.obligation_recovery import start_recovery
    from engine.state import get_state

    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", False)
    before = asyncio.all_tasks()
    assert start_recovery(MagicMock(), MagicMock()) is None
    assert asyncio.all_tasks() == before
    assert get_state().inference_recovery_task is None


@pytest.mark.asyncio
async def test_reset_cancels_the_recovery_task(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.feedback import obligation_recovery
    from engine.state import get_state

    started = asyncio.Event()

    async def loop(_driver: Any, _loader: Any) -> None:
        started.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)
    monkeypatch.setattr(obligation_recovery, "recovery_loop", loop)
    task = obligation_recovery.start_recovery(MagicMock(), MagicMock())
    assert task is not None
    assert get_state().inference_recovery_task is task
    await started.wait()
    get_state().reset()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert get_state().inference_recovery_task is None


@pytest.mark.asyncio
async def test_a_pass_skips_a_tenant_outside_the_allowlist_and_an_inactive_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.feedback import obligation_recovery
    from engine.state import get_state

    driver = MagicMock()
    driver.execute_query = MagicMock(side_effect=AssertionError("nothing may be read"))
    domain_loader = MagicMock()
    domain_loader.list_domains.return_value = ["outside", "inactive"]
    domain_loader.load_domain.return_value = MagicMock()
    monkeypatch.setattr(get_state(), "_tenant_allowlist", {"inactive"})
    monkeypatch.setattr(obligation_recovery.trigger, "trigger_active", lambda _settings, _spec: False)
    assert await obligation_recovery.run_pass(driver, domain_loader) == []
    domain_loader.load_domain.assert_called_once_with("inactive")  # "outside" was never loaded
