"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, score, contract]
owner: engine-team
status: active
--- /L9_META ---

G04-SCORE-CONTRACT against Neo4j. ``handle_match`` runs on the synthetic orbital
pack. The returned payload is compared with the draft-unpublished response schema
and its partner ref is read back. The match quantity is the draft match-request
example's.
"""

from __future__ import annotations

import pytest

from tests.fixtures.match_response_contract import (
    UNPUBLISHED_REQUIRED,
    diagnostic_request_quantity_lbs,
    partner_id,
    schema_messages,
    schema_text,
)
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot

pytestmark = pytest.mark.integration

SEED_CYPHER = """
UNWIND $batch AS row
MERGE (n:OrbitalDepot {depot_id: row.depot_id})
SET n += row
SET n.synced_at = datetime()
"""


@pytest.mark.asyncio
async def test_neo4j_match_payload_against_draft_schema_and_partner_ref(engine_deps, graph_driver, clean_db):
    quantity_lbs = diagnostic_request_quantity_lbs()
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
        {
            "query": {"min_ports": 1, "quantity_lbs": quantity_lbs},
            "match_direction": DIRECTION,
            "top_n": 10,
        },
    )
    assert result["status"] == "success"
    assert result["direction"] == DIRECTION
    assert result["match_direction"] == DIRECTION
    for name in UNPUBLISHED_REQUIRED:
        assert name not in result
    assert "quantity_per_load_lbs" not in result
    messages = schema_messages(result)
    assert "'direction' is a required property" not in messages
    assert "'failed_gates' is a required property" not in messages
    assert schema_text().split("x-publication-status:", 1)[1].splitlines()[0].strip() == "draft-unpublished"

    selected_row = next(row for row in result["candidates"] if row.get("entity_ref") == "res.partner:102")
    assert partner_id(selected_row["entity_ref"]) == 102
    assert selected_row["eligible"] is True
    assert selected_row["rank"] == 1
    assert selected_row["score_scale"] == "0_to_1"
    assert 0.0 <= selected_row["score"] <= 1.0
