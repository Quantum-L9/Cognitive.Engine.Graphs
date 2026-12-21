"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, config, plasticos, units]
owner: engine-team
status: active
--- /L9_META ---

The PlasticOS pack states the unit of the two operands of capacity evidence (ADR-113).

``engine/handlers.py`` ``_capacity_evidence`` subtracts ``Facility.capacity_tons_month`` from the
request's ``volume_tons`` with no conversion, so the two must be declared in the same ton. The
operator decision of 2026-12-19 fixes that ton as the US short ton of 2000 lb.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.handlers import _capacity_evidence
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
PACKS = [
    DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml",
    REPO / "tests" / "fixtures" / "test_only_packs" / "plasticos" / "spec.yaml",
]
CAPACITY_UNIT = "short_ton/month"
VOLUME_UNIT = "short_ton"


def _spec():
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("plasticos")


def test_loaded_pack_declares_short_tons_for_capacity_and_volume() -> None:
    spec = _spec()
    facility = next(node for node in spec.ontology.nodes if node.label == "Facility")
    capacity = next(prop for prop in facility.properties if prop.name == "capacity_tons_month")
    volume = next(field for field in spec.queryschema.fields if field.name == "volume_tons")
    assert capacity.unit == CAPACITY_UNIT
    assert volume.unit == VOLUME_UNIT


@pytest.mark.parametrize("path", PACKS, ids=["design", "test_only"])
def test_both_pack_files_state_the_same_units(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    facility = next(node for node in raw["ontology"]["nodes"] if node["label"] == "Facility")
    capacity = next(prop for prop in facility["properties"] if prop["name"] == "capacity_tons_month")
    volume = next(field for field in raw["queryschema"]["fields"] if field["name"] == "volume_tons")
    assert capacity["unit"] == CAPACITY_UNIT
    assert volume["unit"] == VOLUME_UNIT
    # The capacity unit is the volume unit per month: the subtraction compares one ton.
    assert capacity["unit"] == f"{volume['unit']}/month"


def test_capacity_evidence_compares_the_declared_values_without_conversion() -> None:
    # 100 short tons per month of capacity against a 118 short-ton request: an 18-ton gap.
    # A facility that Odoo stores at 200000 lb/month reaches the graph as 100.0 (lb / 2000).
    evidence = _capacity_evidence(_spec(), "Facility", {"capacity_tons_month": 100.0}, {"volume_tons": 118.0})
    assert evidence == {"capacity_tons_month": 100.0, "volume_tons": 118.0, "shortfall_tons": 18.0}
