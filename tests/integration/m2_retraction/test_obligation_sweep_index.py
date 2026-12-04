"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, recovery, obligation, schema, index]
owner: engine-team
status: active
--- /L9_META ---

M2-L3 L3-8 (follow-up from the M2-L7 audit on #659): ``init_schema`` creates the obligation recovery sweep's
index, a tenant's obligations by ``status`` and ``evaluated_at``, idempotently and beside the obligation
constraint, i.e. while the graph-read trigger is on. Real Neo4j (the session testcontainer).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.feedback.graph_inference_trigger import OBLIGATION_SWEEP_INDEX_NAME

pytestmark = pytest.mark.integration

TENANT = "synthneutral"
PACKS = Path(__file__).resolve().parents[2] / "fixtures" / "test_only_packs"


async def _sweep_indexes(graph_driver: Any) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        cypher=(
            "SHOW INDEXES YIELD name, labelsOrTypes, properties, type "
            "WHERE name = $name RETURN name, labelsOrTypes, properties, type"
        ),
        parameters={"name": OBLIGATION_SWEEP_INDEX_NAME},
        database=TENANT,
    )
    return [dict(r) for r in rows]


async def _drop(graph_driver: Any) -> None:
    await graph_driver.execute_query(
        cypher=f"DROP INDEX {OBLIGATION_SWEEP_INDEX_NAME} IF EXISTS", parameters={}, database=TENANT
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger_on", [True, False], ids=["trigger-on", "trigger-off"])
async def test_init_schema_creates_the_obligation_sweep_index_idempotently(
    graph_driver: Any, monkeypatch: pytest.MonkeyPatch, trigger_on: bool
) -> None:
    from engine.handlers import _init_schema
    from tests.conftest import _create_database

    await _create_database(graph_driver, TENANT)
    await _drop(graph_driver)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", trigger_on)
    spec = DomainPackLoader(config_path=str(PACKS)).load_domain(TENANT)
    try:
        await _init_schema(graph_driver, spec)
        await _init_schema(graph_driver, spec)  # idempotent: IF NOT EXISTS
        found = await _sweep_indexes(graph_driver)
        if not trigger_on:
            assert found == []  # like the obligation constraint, only while the trigger writes obligations
            return
        assert found == [
            {
                "name": OBLIGATION_SWEEP_INDEX_NAME,
                "labelsOrTypes": ["CegInferenceObligation"],
                "properties": ["tenant", "status", "evaluated_at"],
                "type": "RANGE",
            }
        ]
    finally:
        await _drop(graph_driver)
