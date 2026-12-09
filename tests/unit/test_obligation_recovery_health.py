"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, recovery, inference, health, obligation]
owner: engine-team
status: active
--- /L9_META ---

M2-L7 health exposure (``obligation_recovery_health_enabled``): the ``health``
action reports the obligation recovery loop's state and reason.

* Off (the default): ``handle_health`` returns exactly ``status`` and ``checks``,
  as before.
* On: the response adds ``obligation_recovery`` with ``state`` — ``running``,
  ``stopped`` (with a reason) or ``disabled`` — read from ``EngineState`` and
  ``engine/feedback/obligation_recovery.py``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from engine.config.settings import Settings, settings

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def served() -> Iterator[None]:
    from engine.feedback import obligation_recovery
    from engine.handlers import init_dependencies
    from engine.state import get_state

    driver = MagicMock()
    driver.execute_query = AsyncMock(return_value=[{"ping": 1}])
    loader = MagicMock()
    loader.load_domain.return_value = MagicMock()
    get_state().reset()
    obligation_recovery._reset_recovery_loop()
    init_dependencies(driver, loader)
    yield
    get_state().reset()


async def _health(tenant: str = "tenant-a") -> dict[str, Any]:
    from engine.handlers import handle_health

    return await handle_health(tenant, {})


def _set_recovery_task(task: asyncio.Task[Any] | None) -> None:
    from engine.state import get_state

    get_state().set_inference_recovery_task(task)


def test_the_flag_is_a_bool_that_defaults_off_and_is_documented() -> None:
    field = Settings.model_fields["obligation_recovery_health_enabled"]
    assert (field.annotation, field.default) == (bool, False)
    docs = (ROOT / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")
    assert "obligation_recovery_health_enabled" in docs


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_off_the_health_response_is_byte_identical(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import _HEALTH_OK

    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", False)
    response = await _health()
    assert json.dumps(response, sort_keys=True) == json.dumps(
        {"status": "healthy", "checks": {"neo4j": _HEALTH_OK, "domain_spec": _HEALTH_OK}}, sort_keys=True
    )
    assert "obligation_recovery" not in response


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_with_the_task_running_reports_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    started = asyncio.Event()

    async def loop() -> None:
        started.set()
        await asyncio.sleep(3600)

    task = asyncio.get_running_loop().create_task(loop())
    await started.wait()
    _set_recovery_task(task)
    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "running",
        "reason": "obligation_recovery_task_running",
    }

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    _set_recovery_task(None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_with_the_task_done_reports_stopped_with_a_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    async def loop() -> None:
        return None

    task = asyncio.get_running_loop().create_task(loop())
    await asyncio.gather(task, return_exceptions=True)
    _set_recovery_task(task)
    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "stopped",
        "reason": "obligation_recovery_task_completed",
    }
    _set_recovery_task(None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_with_the_task_cancelled_reports_stopped_with_a_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    async def loop() -> None:
        await asyncio.sleep(3600)

    task = asyncio.get_running_loop().create_task(loop())
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    _set_recovery_task(task)
    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "stopped",
        "reason": "obligation_recovery_task_cancelled",
    }
    _set_recovery_task(None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_with_recovery_not_configured_reports_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", False)
    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "disabled",
        "reason": "obligation_recovery_disabled",
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_with_no_task_started_reports_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)
    _set_recovery_task(None)
    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "disabled",
        "reason": "obligation_recovery_task_not_started",
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_rem_loop_cancelled_by_stop_recovery_reports_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.feedback import obligation_recovery

    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    started = asyncio.Event()

    async def loop(_driver: Any, _loader: Any) -> None:
        started.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(obligation_recovery, "recovery_loop", loop)
    task = obligation_recovery.start_recovery(MagicMock(), MagicMock())
    assert task is not None
    await started.wait()

    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "running",
        "reason": "obligation_recovery_task_running",
    }

    await obligation_recovery.stop_recovery()

    response = await _health()
    assert response["obligation_recovery"] == {
        "state": "stopped",
        "reason": "obligation_recovery_task_cancelled",
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_rem_lifecycle_token_changes_only_on_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.feedback import obligation_recovery
    from engine.state import get_state

    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    async def loop(_driver: Any, _loader: Any) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(obligation_recovery, "recovery_loop", loop)
    state = get_state()
    token = state.lifecycle_token
    assert token is state.lifecycle_token  # repeated reads return the same marker

    assert obligation_recovery.start_recovery(MagicMock(), MagicMock()) is not None
    assert state.lifecycle_token is token  # starting the loop does not change it
    await obligation_recovery.stop_recovery()
    assert state.lifecycle_token is token  # stopping the loop does not change it

    state.reset()
    assert state.lifecycle_token is not token  # reset replaces the marker


# --- Audit (AUD-MASTER) of CEG#742 at 40326f1f ---------------------------------------------
# AC-TASK-001: "with the task done or cancelled reports stopped with a reason". The tests above
# cancel a task while leaving it held in EngineState. The code's own cancellation path,
# obligation_recovery.stop_recovery() (also EngineState shutdown and reset), calls
# cancel_inference_recovery_task(), which forgets the task, so recovery_loop_status() then
# reports {"state": "disabled", "reason": "obligation_recovery_task_not_started"}: a loop that
# was started and then cancelled is reported as never started. Fails at 40326f1f.


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_audit_a_loop_cancelled_by_stop_recovery_reports_stopped_not_never_started(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.feedback import obligation_recovery

    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    async def loop(_driver: Any, _loader: Any) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(obligation_recovery, "recovery_loop", loop)
    task = obligation_recovery.start_recovery(MagicMock(), MagicMock())
    assert task is not None
    assert (await _health())["obligation_recovery"]["state"] == "running"
    await obligation_recovery.stop_recovery()
    assert task.cancelled()
    status = (await _health())["obligation_recovery"]
    assert status["state"] == "stopped", status
    assert status["reason"] != "obligation_recovery_task_not_started", status


# --- Audit (AUD-MASTER) of CEG#742 at c067930f: the builder's flagged points 1 and 2 ------------
# REM2 keeps the stopped loop in a module-level _RecoveryLoopRecord that EngineState.reset() does
# not clear. A reset engine whose recovery was never started in its own lifecycle then reports a
# previous lifecycle's loop as {"state": "stopped", "reason": "obligation_recovery_task_cancelled"}
# instead of AC-TASK-001's "not started". EngineState.reset() is the documented test-isolation
# reset, and it no longer isolates this health field: the fixture above has to clear the record
# by hand (_reset_recovery_loop) for exactly that reason. This passes at b287356e and fails at
# c067930f.


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_audit_a_reset_engine_does_not_report_a_previous_lifecycles_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.feedback import obligation_recovery
    from engine.handlers import init_dependencies
    from engine.state import get_state

    monkeypatch.setattr(settings, "obligation_recovery_health_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_obligation_recovery_enabled", True)

    async def loop(_driver: Any, _loader: Any) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(obligation_recovery, "recovery_loop", loop)
    assert obligation_recovery.start_recovery(MagicMock(), MagicMock()) is not None
    await obligation_recovery.stop_recovery()

    # A new engine lifecycle: EngineState is reset and served again, and no loop is started in it.
    get_state().reset()
    driver = MagicMock()
    driver.execute_query = AsyncMock(return_value=[{"ping": 1}])
    loader = MagicMock()
    loader.load_domain.return_value = MagicMock()
    init_dependencies(driver, loader)

    assert (await _health())["obligation_recovery"] == {
        "state": "disabled",
        "reason": "obligation_recovery_task_not_started",
    }
