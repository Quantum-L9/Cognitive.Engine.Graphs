"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, handlers, sync, performance]
owner: engine-team
status: active
--- /L9_META ---

CIC01-C2: one ``sync`` request loads the tenant's domain once.

``handle_sync`` used to load the domain twice for ``entity_type: outcome``:
once to ask whether the feedback loop is effective and once more to use the
spec. Outside the plain-layout cache every load re-reads and re-admits the
pack, so the second load only repeated the first. The capability check and the
sync contract still run on the one spec that was loaded.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from engine import handlers
from engine.config.settings import settings
from engine.handlers import ValidationError, handle_sync, init_dependencies
from engine.state import _reset_singleton, get_state
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

TENANT = "orbital-logistics"
OUTCOME_BATCH = [{"match_id": "m-1", "chosen_candidate_id": "c-1", "outcome": "success"}]


class _Driver:
    def __init__(self) -> None:
        self.calls = 0

    async def execute_query(self, cypher: str, parameters: dict[str, Any] | None = None, **_: Any) -> list[Any]:
        self.calls += 1
        return []


@pytest.fixture(autouse=True)
def _reset() -> Any:
    yield
    _reset_singleton()


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, list[Any], _Driver]:
    """A counting loader over the synthetic pack, and the specs the capability check saw."""
    spec = synthetic_loader().load_domain(TENANT)
    spec = spec.model_copy(update={"feedbackloop": spec.feedbackloop.model_copy(update={"enabled": True})})
    loader = MagicMock()
    loader.load_domain.return_value = spec
    driver = _Driver()
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    get_state()._tenant_allowlist = {TENANT}
    checked: list[Any] = []
    original = handlers._enforce_capability

    def recording(tenant: str, action: str, domain_spec: Any) -> None:
        checked.append((action, domain_spec))
        original(tenant, action, domain_spec)

    monkeypatch.setattr(handlers, "_enforce_capability", recording)
    return loader, checked, driver


async def test_a_node_sync_loads_the_domain_once(wired: tuple[MagicMock, list[Any], _Driver]) -> None:
    loader, checked, driver = wired
    result = await handle_sync(TENANT, {"entity_type": "orbit-classes", "batch": [{"class_code": "LEO"}]})
    assert result["entity_type"] == "orbit-classes"
    assert loader.load_domain.call_count == 1
    assert checked == [("sync", loader.load_domain.return_value)]
    assert driver.calls >= 1


async def test_an_outcome_sync_with_feedback_effective_loads_the_domain_once(
    wired: tuple[MagicMock, list[Any], _Driver], monkeypatch: pytest.MonkeyPatch
) -> None:
    loader, checked, driver = wired
    monkeypatch.setattr(settings, "feedback_enabled", True)
    result = await handle_sync(TENANT, {"entity_type": "outcome", "batch": OUTCOME_BATCH})
    assert result == {"status": "success", "entity_type": "outcome", "synced_count": 1}
    assert loader.load_domain.call_count == 1
    assert checked == [("sync", loader.load_domain.return_value)]
    assert driver.calls == 1


async def test_an_outcome_sync_without_feedback_loads_the_domain_once(
    wired: tuple[MagicMock, list[Any], _Driver], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Feedback off: ``outcome`` is an ordinary entity type, and this pack declares no such endpoint."""
    loader, checked, driver = wired
    monkeypatch.setattr(settings, "feedback_enabled", False)
    with pytest.raises(ValidationError, match="outcome"):
        await handle_sync(TENANT, {"entity_type": "outcome", "batch": OUTCOME_BATCH})
    assert loader.load_domain.call_count == 1
    assert checked == [("sync", loader.load_domain.return_value)]
    assert driver.calls == 0
