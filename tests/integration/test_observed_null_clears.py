"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, plasticos, null-clears]
owner: engine-team
status: active
--- /L9_META ---

An observed facility row is the whole truth: what it no longer states leaves the graph.

A null facility property and an omitted line fact are both cleared, through ``handle_sync`` on a
real Neo4j with the two-writer settings at their defaults.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import Settings, settings
from tests.fixtures.plasticos_lines import facility_row, line

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

TWO_WRITER_SETTINGS = (
    "sync_provenance_precedence_enabled",
    "sync_writer_scoped_line_delete_enabled",
    "sync_writer_node_provenance",
)
STATED = {
    "lat": 29.76,
    "lon": -95.36,
    "food_grade_certified": True,
    "contamination_tolerance": 5.0,
    "capacity_tons_month": 120.0,
    "approved_research_fields": "capacity_tons_month",
}


async def _stored(graph_driver: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    [row] = await graph_driver.execute_query(
        "MATCH (n:Facility {facility_id: 'res.partner:1'})-[rel:PROCESSES {line_id: '11'}]->(:PolymerFamily) "
        "RETURN properties(n) AS node, properties(rel) AS line",
        parameters={},
        database="plasticos",
    )
    return row["node"], row["line"]


async def test_an_observed_null_clears_the_stored_value(design_pack_deps: None, graph_driver: Any) -> None:
    from engine.handlers import handle_sync

    for name in TWO_WRITER_SETTINGS:
        assert getattr(settings, name) == Settings.model_fields[name].get_default(call_default_factory=True), name

    async def sync(row: dict[str, Any]) -> None:
        ack = await handle_sync("plasticos", {"entity_type": "facilities", "batch": [row]})
        assert (ack["status"], ack["synced_count"]) == ("success", 1)

    await sync(facility_row(1, [line("11", mfi_min=0.3, mfi_max=0.8, density_max=0.97)], version=1, **STATED))
    node, stored_line = await _stored(graph_driver)
    assert {name: node[name] for name in STATED} == STATED
    assert (stored_line["mfi_min"], stored_line["mfi_max"], stored_line["density_max"]) == (0.3, 0.8, 0.97)

    # The next row states every property as null and one bound of the line.
    await sync(facility_row(1, [line("11", mfi_max=0.8)], version=2))
    node, stored_line = await _stored(graph_driver)
    assert not STATED.keys() & node.keys()
    assert node["name"] == "Site 1"
    assert stored_line["mfi_max"] == 0.8
    assert not {"mfi_min", "density_max"} & stored_line.keys()
