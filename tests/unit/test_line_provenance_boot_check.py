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
The pure rule lives in engine/config/settings.py; it refuses exactly that
configuration, naming the missing flag and the domains, and admits every other.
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
