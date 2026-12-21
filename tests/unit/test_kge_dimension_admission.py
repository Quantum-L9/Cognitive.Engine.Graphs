"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, admission]
owner: engine-team
status: active
--- /L9_META ---

TRC-01: a pack scoring a KGE-family dimension is withheld while KGE cannot produce it.

The KGE scoring compilers (``engine/scoring/assembler.py`` ``_compile_kge`` and
its two siblings) read a stored node property. While ``KGE_ENABLED`` or
``PARKED_SUBSYSTEMS_ENABLED`` is off the engine writes no such property, so a
declared dimension would rank on a value some other writer left. Admission now
withholds the pack instead (``kge_dimension_admission_gate_enabled``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config import loader
from engine.config.schema import DomainSpec
from engine.config.settings import settings

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "domains" / "orbital-logistics" / "spec.yaml"
KGE_FAMILY = ("kge", "variantdiscovery", "ensembleconfidence")


def _spec(computation: str | None) -> DomainSpec:
    raw: dict[str, Any] = yaml.safe_load(FIXTURE.read_bytes())
    if computation is not None:
        dim = next(d for d in raw["scoring"]["dimensions"] if d["name"] == "depot_reliability")
        dim["computation"] = computation
        dim["candidateprop"] = "kge_score_resupplied_by"
    return DomainSpec.model_validate(raw)


def _flags(monkeypatch: pytest.MonkeyPatch, *, kge: bool, unparked: bool, gate: bool = True) -> None:
    monkeypatch.setattr(settings, "kge_enabled", kge)
    monkeypatch.setattr(settings, "parked_subsystems_enabled", unparked)
    monkeypatch.setattr(settings, "kge_dimension_admission_gate_enabled", gate)


@pytest.mark.parametrize("computation", KGE_FAMILY)
@pytest.mark.parametrize(
    ("kge", "unparked", "missing"),
    [
        (False, False, "KGE_ENABLED and PARKED_SUBSYSTEMS_ENABLED are off"),
        (False, True, "KGE_ENABLED is off"),
        (True, False, "PARKED_SUBSYSTEMS_ENABLED is off"),
    ],
)
def test_kge_dimension_withheld_while_kge_cannot_produce(
    monkeypatch: pytest.MonkeyPatch, computation: str, kge: bool, unparked: bool, missing: str
) -> None:
    _flags(monkeypatch, kge=kge, unparked=unparked)
    reason = loader._kge_dimension_withholding_reason(_spec(computation))
    assert reason is not None
    assert "depot_reliability" in reason
    assert missing in reason


@pytest.mark.parametrize("computation", KGE_FAMILY)
def test_kge_dimension_reason_is_the_withholding_reason(monkeypatch: pytest.MonkeyPatch, computation: str) -> None:
    """No pack override serves it, not even UNVALIDATED_DOMAIN_PACKS_ENABLED."""
    _flags(monkeypatch, kge=False, unparked=False)
    monkeypatch.setattr(settings, "unvalidated_domain_packs_enabled", True)
    spec = _spec(computation)
    assert loader.withholding_reason(spec) == loader._kge_dimension_withholding_reason(spec)


@pytest.mark.parametrize("computation", KGE_FAMILY)
def test_kge_dimension_admitted_when_kge_enabled_and_unparked(
    monkeypatch: pytest.MonkeyPatch, computation: str
) -> None:
    _flags(monkeypatch, kge=True, unparked=True)
    assert loader._kge_dimension_withholding_reason(_spec(computation)) is None


def test_pack_without_kge_dimension_is_unaffected(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, kge=False, unparked=False)
    assert loader._kge_dimension_withholding_reason(_spec(None)) is None


def test_gate_off_restores_pre_gate_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, kge=False, unparked=False, gate=False)
    assert loader._kge_dimension_withholding_reason(_spec("kge")) is None
