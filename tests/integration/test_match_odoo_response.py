"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, odoo, response]
owner: engine-team
status: active
--- /L9_META ---

Generic Neo4j regression for a namespaced ref on the orbital pack. PlasticOS
buyer selection is the plasticos identity test. A consumer proves its own mapping in its
own repository.
"""

from __future__ import annotations

import pytest

from tests.fixtures.match_response_contract import partner_id
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot

pytestmark = pytest.mark.integration

SEED_CYPHER = """
UNWIND $batch AS row
MERGE (n:OrbitalDepot {depot_id: row.depot_id})
SET n += row
SET n.synced_at = datetime()
"""


@pytest.mark.asyncio
async def test_neo4j_match_exposes_a_selectable_partner_ref(engine_deps, graph_driver, clean_db):
    await graph_driver.execute_write(
        cypher=SEED_CYPHER,
        parameters={
            "batch": [
                depot("buyer", reliability=0.9, entity_ref="res.partner:102"),
                depot("bare", reliability=0.2),
            ]
        },
        database=ORBITAL,
    )
    from engine.handlers import handle_match

    result = await handle_match(
        ORBITAL,
        {"query": {"min_ports": 1}, "match_direction": DIRECTION, "top_n": 10},
    )
    assert "contract_version" not in result
    assert "quantity_per_load_lbs" not in result

    selected_row = next(row for row in result["candidates"] if row.get("entity_ref") == "res.partner:102")
    assert partner_id(selected_row["entity_ref"]) == 102
    assert selected_row["eligible"] is True
    assert selected_row["rank"] == 1
    assert selected_row["score_scale"] == "0_to_1"
    assert 0.0 <= selected_row["score"] <= 1.0
    bare = next(row for row in result["candidates"] if row["candidate"]["depot_id"] == "bare")
    assert "entity_ref" not in bare
