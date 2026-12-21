"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, explanations, gr-3, catalog-one]
owner: engine-team
status: active
--- /L9_META ---

GR-3 end to end on real Neo4j (CATALOG-ONE): ``handle_match`` on the plasticos design pack, which
declares an explanation catalog. With ``match_explanation_catalog_enabled`` every returned row
carries ``recommended_actions`` computed by ``engine.config.explanations.recommended_actions``;
with the flag off no row carries the key.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.explanations import recommended_actions

pytestmark = pytest.mark.integration

PLASTICOS = "plasticos"
BUYER = "supply_opportunity_to_buyer_facility"
REQUEST = {"query": {"polymer_type": "PET", "contamination_pct": 0.04}, "match_direction": BUYER, "top_n": 10}


def _facility(facility_id: str, tolerance: float) -> dict[str, Any]:
    return {
        "facility_id": facility_id,
        "name": f"Facility {facility_id}",
        "contamination_tolerance": tolerance,
        "direction": "in",
        "form": "PELLET",
        "processed_polymers": [{"code": "PET", "line_id": f"{facility_id}-pet"}],
    }


async def _rows() -> list[dict[str, Any]]:
    from engine.handlers import handle_match, handle_sync

    batch = [_facility("res.partner:tolerant", 0.10), _facility("res.partner:strict", 0.01)]  # 0.04 fails strict's gate
    assert (await handle_sync(PLASTICOS, {"entity_type": "facilities", "batch": batch}))["status"] == "success"
    return (await handle_match(PLASTICOS, dict(REQUEST)))["candidates"]


async def test_rows_carry_the_catalogs_recommended_actions(
    design_pack_deps: Any, plasticos_domain_spec: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_explanation_catalog_enabled", True)
    rows = await _rows()
    # The strict facility fails its contamination gate and is not returned under the defaults.
    assert [row["candidate"]["facility_id"] for row in rows] == ["res.partner:tolerant"]
    (row,) = rows
    assert row["eligible"] is True
    assert row["failed_gates"] == []
    assert row["missing_evidence"]
    # missing_evidence fires both catalog actions, in catalog order; the row's other triggers do not.
    assert [a["action_id"] for a in row["recommended_actions"]] == [
        "request_capacity_evidence",
        "request_contamination_evidence",
    ]
    assert row["recommended_actions"] == recommended_actions(plasticos_domain_spec.explanations, row)


async def test_flag_off_rows_carry_no_recommended_actions(design_pack_deps: Any) -> None:
    for row in await _rows():
        assert "recommended_actions" not in row
