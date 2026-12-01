"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, boot, sync, provenance, two-writer]
owner: engine-team
status: active
--- /L9_META ---

l-p22-provenance-marker option C (D37): startup refuses the half-configuration.

The witness (tests/unit/test_line_provenance_cross_writer_delete.py and its
integration twin) proved that with ``sync_provenance_precedence_enabled`` on
and ``sync_writer_scoped_line_delete_enabled`` off, a domain declaring
``line_provenance`` gets the legacy stale-line delete, which crosses writers.
The pure rule lives in engine/config/settings.py; engine/boot.py calls it over the
domains the loader serves. Startup refuses exactly that configuration, naming the
missing flag and the domains, and boots every other. A pack the loader withholds is
never served, so it cannot reach the delete and does not refuse startup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import (
    Settings,
    domain_declares_line_provenance,
    line_provenance_configuration_defect,
    settings,
)

pytestmark = [pytest.mark.unit, pytest.mark.finding("M-P22")]

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TWO_WRITER = FIXTURES / "two_writer_packs"
NEUTRAL = FIXTURES / "domains"


def _twowriter() -> Any:
    return DomainPackLoader(config_path=str(TWO_WRITER)).load_domain("twowriter")


def _neutral() -> Any:
    return DomainPackLoader(config_path=str(NEUTRAL)).load_domain("orbital-logistics")


# --- pure helper (engine/config/settings.py) -----------------------------------------------


def test_marker_detection_reads_the_ontology() -> None:
    assert domain_declares_line_provenance(_twowriter()) is True
    assert domain_declares_line_provenance(_neutral()) is False


def test_shipped_defaults_with_a_marker_domain_are_valid() -> None:
    defaults = Settings()
    assert defaults.sync_provenance_precedence_enabled is False
    assert defaults.sync_writer_scoped_line_delete_enabled is False
    assert line_provenance_configuration_defect(defaults, ["twowriter"]) is None


def test_two_writer_contract_live_is_valid() -> None:
    live = Settings(sync_provenance_precedence_enabled=True, sync_writer_scoped_line_delete_enabled=True)
    assert line_provenance_configuration_defect(live, ["twowriter"]) is None


def test_precedence_alone_without_a_marker_domain_is_valid() -> None:
    precedence_only = Settings(sync_provenance_precedence_enabled=True)
    assert line_provenance_configuration_defect(precedence_only, []) is None


def test_half_configuration_is_refused_naming_the_flag_and_the_domains() -> None:
    precedence_only = Settings(sync_provenance_precedence_enabled=True)
    defect = line_provenance_configuration_defect(precedence_only, ["zeta", "twowriter", "zeta"])
    assert defect is not None
    assert "sync_writer_scoped_line_delete_enabled" in defect
    assert "twowriter, zeta" in defect  # sorted, deduplicated


# --- boot (engine/boot.py, beside the init_schema step) -------------------------------------


async def _startup(monkeypatch: pytest.MonkeyPatch, loader: Any) -> None:
    """GraphLifecycle.startup with Neo4j, Postgres and init_schema faked or off; ``loader`` is real."""
    from engine import boot

    class _Driver:
        def __init__(self, **_: Any) -> None:
            pass

        async def connect(self) -> None:
            return None

    monkeypatch.setattr(boot, "GraphDriver", _Driver)
    monkeypatch.setattr(boot, "DomainPackLoader", lambda **_: loader)
    monkeypatch.setattr(boot, "init_dependencies", lambda *a, **k: None)
    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", False)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "postgres_dsn", None)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)

    lifecycle = boot.GraphLifecycle()
    try:
        await lifecycle.startup()
    finally:
        if lifecycle._compliance_flush_task is not None:
            lifecycle._compliance_flush_task.cancel()


def _flags(monkeypatch: pytest.MonkeyPatch, *, precedence: bool, writer_scoped: bool, unvalidated: bool) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", precedence)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", writer_scoped)
    monkeypatch.setattr(settings, "unvalidated_domain_packs_enabled", unvalidated)


@pytest.mark.asyncio
async def test_default_settings_with_a_served_marker_domain_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, precedence=False, writer_scoped=False, unvalidated=False)
    loader = DomainPackLoader(config_path=str(TWO_WRITER))
    assert loader.list_domains() == ["twowriter"]  # served under the shipped defaults
    await _startup(monkeypatch, loader)


@pytest.mark.asyncio
async def test_two_writer_contract_live_boots(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, precedence=True, writer_scoped=True, unvalidated=False)
    loader = DomainPackLoader(config_path=str(TWO_WRITER))
    assert loader.list_domains() == ["twowriter"]
    await _startup(monkeypatch, loader)


@pytest.mark.asyncio
async def test_precedence_only_without_a_marker_domain_boots(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, precedence=True, writer_scoped=False, unvalidated=False)
    await _startup(monkeypatch, DomainPackLoader(config_path=str(NEUTRAL)))


@pytest.mark.asyncio
async def test_half_configuration_with_the_marker_domain_withheld_boots(monkeypatch: pytest.MonkeyPatch) -> None:
    """The loader withholds the pack (admission defect), so it is never served or synced."""
    _flags(monkeypatch, precedence=True, writer_scoped=False, unvalidated=False)
    loader = DomainPackLoader(config_path=str(TWO_WRITER))
    assert loader.list_domains() == []  # withheld
    await _startup(monkeypatch, loader)


@pytest.mark.asyncio
async def test_half_configuration_with_a_served_marker_domain_refuses_naming_the_flag_and_the_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UNVALIDATED_DOMAIN_PACKS_ENABLED serves the pack despite its admission defect: startup refuses."""
    from engine import boot

    _flags(monkeypatch, precedence=True, writer_scoped=False, unvalidated=True)
    loader = DomainPackLoader(config_path=str(TWO_WRITER))
    assert loader.list_domains() == ["twowriter"]  # served
    with pytest.raises(boot.LineProvenanceConfigurationError) as info:
        await _startup(monkeypatch, loader)
    message = str(info.value)
    assert "sync_writer_scoped_line_delete_enabled" in message
    assert "twowriter" in message
