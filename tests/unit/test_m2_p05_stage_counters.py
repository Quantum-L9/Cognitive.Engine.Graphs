"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, observability, inference, health]
owner: engine-team
status: active
--- /L9_META ---

M2-L6 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P05): the graph-read
inference stage counters behind ``graph_inference_stage_counters_enabled``.

* Off (the default): ``handle_health`` returns exactly ``status`` and ``checks``,
  as before, and nothing is counted.
* On: the response adds ``graph_inference_stages`` for the requested tenant only.
* The store keeps a fixed key set per tenant (the trigger's decisions and
  ``classify_intake_ack``'s dispositions), is tenant-isolated, bounded by the
  allowlist or ``MAX_STAGE_COUNTER_TENANTS``, and cleared by ``reset()``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from engine import state as state_module
from engine.config.settings import Settings, settings
from engine.feedback import graph_inference_trigger as trigger
from engine.state import INFERENCE_STAGE_BOUNDARY, INFERENCE_STAGE_KEYS, EngineState

pytestmark = pytest.mark.unit


@pytest.fixture
def served() -> Iterator[None]:
    from engine.handlers import init_dependencies
    from engine.state import get_state

    driver = MagicMock()
    driver.execute_query = AsyncMock(return_value=[{"ping": 1}])
    loader = MagicMock()
    loader.load_domain.return_value = MagicMock()
    get_state().reset()
    init_dependencies(driver, loader)
    yield
    get_state().reset()


async def _health(tenant: str = "tenant-a") -> dict[str, Any]:
    from engine.handlers import handle_health

    return await handle_health(tenant, {})


def test_the_flag_is_a_bool_that_defaults_off() -> None:
    field = Settings.model_fields["graph_inference_stage_counters_enabled"]
    assert (field.annotation, field.default) == (bool, False)


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_off_the_health_response_is_exactly_status_and_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import _HEALTH_OK

    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", False)
    response = await _health()
    assert json.dumps(response, sort_keys=True) == json.dumps(
        {"status": "healthy", "checks": {"neo4j": _HEALTH_OK, "domain_spec": _HEALTH_OK}}, sort_keys=True
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("served")
async def test_flag_on_only_adds_the_stage_key_for_the_requested_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", False)
    off = await _health()
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", True)
    on = await _health()
    stages = on.pop("graph_inference_stages")
    assert on == off
    assert stages == {
        "tenant": "tenant-a",
        "tracked": False,
        "decisions": dict.fromkeys(INFERENCE_STAGE_KEYS["decisions"], 0),
        "dispositions": dict.fromkeys(INFERENCE_STAGE_KEYS["dispositions"], 0),
        "graph_application": dict.fromkeys(INFERENCE_STAGE_KEYS["graph_application"], 0),  # M2-L3 (L3-x)
        "boundary": {
            "accepted": "eie_intake_acknowledgement_only",
            "consumption": "not_observed_by_ceg",
            "retention": "not_observed_by_ceg",
            "result_persistence": "not_observed_by_ceg",
        },
    }


def test_flag_off_the_trigger_counts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.state import get_state

    get_state().reset()
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", False)
    trigger._count_stages("tenant-a", "decisions", {"emit": 1})
    assert get_state().inference_stage_snapshot("tenant-a")["tracked"] is False
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", True)
    trigger._count_stages("tenant-a", "decisions", {"emit": 1})
    assert get_state().inference_stage_snapshot("tenant-a")["decisions"]["emit"] == 1
    get_state().reset()


def test_the_decision_keys_are_exactly_the_trigger_decisions() -> None:
    decisions = {value for name, value in vars(trigger).items() if name.startswith("DECISION_")}
    assert set(INFERENCE_STAGE_KEYS["decisions"]) == decisions


@pytest.mark.parametrize(
    ("dispatch", "status"),
    [
        ({"status": "skipped"}, "skipped"),
        ({"status": "failed", "error": "gate_not_configured"}, "blocked"),
        ({"status": "failed", "error": "GateClientError"}, "pending"),
        ({"status": "ok", "sent_outputs": 1, "payload": {}}, "unconfirmed"),
        ({"status": "ok", "sent_outputs": 2, "payload": {"status": "accepted", "targets_queued": 1}}, "partial"),
        ({"status": "ok", "sent_outputs": 1, "payload": {"status": "accepted", "targets_queued": 1}}, "accepted"),
    ],
)
def test_every_intake_disposition_is_a_counted_key(dispatch: dict[str, Any], status: str) -> None:
    from engine.gate_egress import classify_intake_ack

    assert classify_intake_ack(dispatch)[0] == status
    assert status in INFERENCE_STAGE_KEYS["dispositions"]


def test_counters_are_tenant_isolated_and_keep_only_fixed_keys() -> None:
    store = EngineState()
    store.count_inference_stages("tenant-a", "decisions", {"emit": 2, "no_findings": 1, "invented": 5})
    store.count_inference_stages("tenant-a", "dispositions", {"accepted": 1})
    store.count_inference_stages("tenant-a", "invented_group", {"emit": 1})
    a_before = store.inference_stage_snapshot("tenant-a")
    store.count_inference_stages("tenant-b", "decisions", {"emit": 7})
    store.count_inference_stages("tenant-b", "dispositions", {"pending": 3})
    assert store.inference_stage_snapshot("tenant-a") == a_before
    assert a_before["decisions"] == {**dict.fromkeys(INFERENCE_STAGE_KEYS["decisions"], 0), "emit": 2, "no_findings": 1}
    assert a_before["dispositions"] == {**dict.fromkeys(INFERENCE_STAGE_KEYS["dispositions"], 0), "accepted": 1}
    assert set(a_before) == {"tenant", "tracked", "decisions", "dispositions", "graph_application", "boundary"}
    assert a_before["boundary"] == INFERENCE_STAGE_BOUNDARY
    assert store.inference_stage_snapshot("tenant-b")["decisions"]["emit"] == 7


def test_the_tenant_cap_is_enforced_and_overflow_is_not_attributed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state_module, "MAX_STAGE_COUNTER_TENANTS", 2)
    store = EngineState()
    for tenant in ("t1", "t2", "t3", "t4"):
        store.count_inference_stages(tenant, "decisions", {"emit": 1})
    assert [store.inference_stage_snapshot(t)["tracked"] for t in ("t1", "t2", "t3", "t4")] == [
        True,
        True,
        False,
        False,
    ]
    assert store.inference_stage_overflow == 2
    assert store.inference_stage_snapshot("t3")["decisions"]["emit"] == 0
    store.count_inference_stages("t1", "decisions", {"emit": 1})  # a tracked tenant keeps counting
    assert store.inference_stage_snapshot("t1")["decisions"]["emit"] == 2


def test_an_allowlist_bounds_the_counted_tenants() -> None:
    store = EngineState()
    store._tenant_allowlist = {"t1"}
    store.count_inference_stages("t1", "decisions", {"emit": 1})
    store.count_inference_stages("not-allowed", "decisions", {"emit": 1})
    assert store.inference_stage_snapshot("t1")["tracked"] is True
    assert store.inference_stage_snapshot("not-allowed")["tracked"] is False
    assert store.inference_stage_overflow == 0


def test_with_an_allowlist_the_fallback_cap_does_not_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    """The allowlist is the bound when set: every allowlisted tenant is counted, beyond the fallback cap."""
    monkeypatch.setattr(state_module, "MAX_STAGE_COUNTER_TENANTS", 2)
    store = EngineState()
    store._tenant_allowlist = {"t1", "t2", "t3", "t4"}
    for tenant in ("t1", "t2", "t3", "t4"):
        store.count_inference_stages(tenant, "decisions", {"emit": 1})
    assert [store.inference_stage_snapshot(t)["tracked"] for t in ("t1", "t2", "t3", "t4")] == [True] * 4
    assert store.inference_stage_overflow == 0


def test_reset_clears_the_counters() -> None:
    store = EngineState()
    store.count_inference_stages("t1", "decisions", {"emit": 1})
    store.reset()
    assert store.inference_stage_snapshot("t1")["tracked"] is False
    assert store.inference_stage_overflow == 0
