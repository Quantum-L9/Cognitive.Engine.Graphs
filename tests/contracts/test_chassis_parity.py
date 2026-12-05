"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [platform, chassis]
owner: engine-team
status: active
--- /L9_META ---

Contract test: the legacy chassis and the SDK chassis route the same action set.

engine.handlers.ACTION_HANDLERS is the single source of truth (CONTRACT-02).
These assertions are cheap tautologies today; they exist so that a future edit
which reintroduces a hand-maintained action list in either chassis fails here
rather than in production.
"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from constellation_node_sdk import clear_handlers, registered_actions

from chassis.handler_registration import register_engine_handlers
from engine.handlers import ACTION_HANDLERS

pytestmark = pytest.mark.unit

if TYPE_CHECKING:
    from collections.abc import Iterator

EXPECTED_ACTIONS = {
    "match",
    "sync",
    "admin",
    "outcomes",
    "resolve",
    "health",
    "healthcheck",
    "health-assess",
    "enrich",
    "score",
    "subgraph",  # GR-1, behind SUBGRAPH_READ_ENABLED (default off); not Gate-advertised
}


@pytest.fixture(autouse=True)
def _clean_registry() -> Iterator[None]:
    clear_handlers()
    yield
    clear_handlers()


def test_action_handlers_is_the_declared_action_set() -> None:
    assert set(ACTION_HANDLERS) == EXPECTED_ACTIONS


def test_sdk_registry_matches_action_handlers() -> None:
    register_engine_handlers()
    assert set(registered_actions()) == set(ACTION_HANDLERS)


def test_legacy_chassis_routes_action_handlers() -> None:
    """chassis/actions.py consumes ACTION_HANDLERS rather than rebuilding it."""
    from chassis import actions

    actions._init_engine()
    assert set(actions._engine_handlers) == set(ACTION_HANDLERS)


def test_entrypoint_dispatch_targets_both_chassis() -> None:
    from chassis.entrypoint import LEGACY, SDK, resolve_chassis

    assert (LEGACY, SDK) == ("legacy", "sdk")
    assert resolve_chassis() in (LEGACY, SDK)


def test_entrypoint_rejects_unknown_chassis(monkeypatch: pytest.MonkeyPatch) -> None:
    from chassis.entrypoint import resolve_chassis

    monkeypatch.setenv("L9_CHASSIS", "nope")
    with pytest.raises(ValueError, match="L9_CHASSIS"):
        resolve_chassis()


def test_entrypoint_rejects_legacy_chassis_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """W7-02: with the flag enabled, legacy chassis in prod fails startup."""
    from chassis.entrypoint import resolve_chassis
    from engine.config.settings import Settings

    monkeypatch.setenv("L9_CHASSIS", "legacy")
    prod = Settings(
        l9_env="prod",
        neo4j_password=secrets.token_hex(16),
        api_secret_key="test-key",
        require_sdk_chassis_in_prod=True,
    )
    with patch("engine.config.settings.settings", prod):
        with pytest.raises(ValueError, match="must be 'sdk'"):
            resolve_chassis()


def test_entrypoint_defaults_to_sdk_chassis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seam audit: with L9_CHASSIS unset the SDK (TransportPacket) chassis is selected."""
    from chassis.entrypoint import DEFAULT_CHASSIS, SDK, resolve_chassis

    monkeypatch.delenv("L9_CHASSIS", raising=False)
    assert DEFAULT_CHASSIS == SDK
    assert resolve_chassis() == SDK


def test_require_sdk_chassis_is_on_by_default() -> None:
    """Seam audit: the legacy side door is refused unless explicitly re-enabled."""
    from engine.config.settings import Settings

    assert Settings(l9_env="dev").require_sdk_chassis_in_prod is True


def test_entrypoint_rejects_legacy_chassis_in_staging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Legacy is not a staging convenience either: only dev/local/test may select it."""
    from chassis.entrypoint import resolve_chassis
    from engine.config.settings import Settings

    monkeypatch.setenv("L9_CHASSIS", "legacy")
    staging = Settings(l9_env="staging", neo4j_password=secrets.token_hex(16), api_secret_key="test-key")
    with patch("engine.config.settings.settings", staging):
        with pytest.raises(ValueError, match="must be 'sdk'"):
            resolve_chassis()


def test_entrypoint_allows_legacy_chassis_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    from chassis.entrypoint import resolve_chassis
    from engine.config.settings import Settings

    monkeypatch.setenv("L9_CHASSIS", "legacy")
    dev = Settings(l9_env="dev")
    with patch("engine.config.settings.settings", dev):
        assert resolve_chassis() == "legacy"


def test_entrypoint_allows_sdk_chassis_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """W7-02: sdk chassis in prod is accepted with the flag enabled."""
    from chassis.entrypoint import resolve_chassis
    from engine.config.settings import Settings

    monkeypatch.setenv("L9_CHASSIS", "sdk")
    prod = Settings(
        l9_env="prod",
        neo4j_password=secrets.token_hex(16),
        api_secret_key="test-key",
        require_sdk_chassis_in_prod=True,
    )
    with patch("engine.config.settings.settings", prod):
        assert resolve_chassis() == "sdk"
