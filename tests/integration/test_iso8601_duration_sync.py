"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, contract, temporal]
owner: engine-team
status: active
--- /L9_META ---

The ISO 8601 duration grammar on real Neo4j (ceg-scoring-audit L1-duration,
``iso8601_duration_strict_enabled``): ``handle_sync`` refuses a declared duration
whose fraction is not on its last component, writing nothing, and stores every
form the shared EIE table accepts as a native ``Duration`` with its value. Nodes
are written by ``handle_sync``; raw Cypher only reads back and wipes.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
import pytest_asyncio
import yaml
from neo4j.time import Duration

from engine.config.loader import DomainPackLoader
from engine.graph.driver import GraphDriver
from engine.handlers import SyncRowRejectedError, handle_sync, init_dependencies
from engine.state import get_state
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.integration

TENANT = "it-iso8601-duration"

# Every form the shared table (tests/unit/test_iso8601_duration_grammar.py) accepts, with its value.
ACCEPTED = {
    "P3D": Duration(days=3),
    "P1W": Duration(days=7),
    "PT1H30M": Duration(seconds=5400),
    "P1Y2M3DT4H5M6S": Duration(months=14, days=3, seconds=14706),
    "P0D": Duration(),
    "PT36H": Duration(seconds=129600),
    "P1W2D": Duration(days=9),
    "PT0.5S": Duration(seconds=0.5),
    "P1DT1H1M1.5S": Duration(days=1, seconds=3661.5),
    "P1.5D": Duration(days=1, seconds=43200),
    "PT1.5H": Duration(seconds=5400),
    "P0.5Y": Duration(months=6),
    "P1Y2.5M": Duration(months=14, days=15, seconds=18873),
    "P1DT1.5H": Duration(days=1, seconds=5400),
}


async def _wipe(driver: GraphDriver) -> None:
    await driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


@pytest_asyncio.fixture
async def graph(graph_driver: GraphDriver, tmp_path: Path) -> AsyncGenerator[GraphDriver, None]:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = TENANT
    depot = next(n for n in raw["ontology"]["nodes"] if n["label"] == "OrbitalDepot")
    depot["properties"].append({"name": "service_window", "type": "duration"})
    (tmp_path / TENANT).mkdir(parents=True)
    (tmp_path / TENANT / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    await graph_driver.execute_query(f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", database="system")
    await _wipe(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    yield graph_driver
    await _wipe(graph_driver)
    get_state().reset()


def _depot(depot_id: str, window: str) -> dict[str, object]:
    return {
        "depot_id": depot_id,
        "accepts_hazmat": True,
        "docking_ports": 4,
        "reliability": 0.9,
        "service_window": window,
    }


async def _stored(graph: GraphDriver) -> dict[str, object]:
    rows = await graph.execute_query(
        "MATCH (d:OrbitalDepot) RETURN d.depot_id AS depot, d.service_window AS window", database=TENANT
    )
    return {row["depot"]: row["window"] for row in rows}


async def test_a_fraction_before_the_last_component_is_refused_and_nothing_is_written(graph: GraphDriver) -> None:
    _s5778_arg1 = _depot("d-bad", "P1.5DT1H")
    with pytest.raises(SyncRowRejectedError, match="not an ISO-8601 duration"):
        await handle_sync(TENANT, {"entity_type": "orbital-depots", "batch": [_s5778_arg1]})
    assert await _stored(graph) == {}


async def test_a_fraction_on_the_last_component_is_stored_as_a_native_duration(graph: GraphDriver) -> None:
    result = await handle_sync(TENANT, {"entity_type": "orbital-depots", "batch": [_depot("d-ok", "P1DT1.5H")]})
    assert result["status"] == "success"
    stored = await _stored(graph)
    assert isinstance(stored["d-ok"], Duration)
    assert stored["d-ok"] == Duration(days=1, seconds=5400)


async def test_every_accepted_form_is_stored_by_neo4j_with_its_value(graph: GraphDriver) -> None:
    batch = [_depot(f"d-{i}", iso) for i, iso in enumerate(ACCEPTED)]
    result = await handle_sync(TENANT, {"entity_type": "orbital-depots", "batch": batch})
    assert result["status"] == "success"
    stored = await _stored(graph)
    assert {iso: stored[f"d-{i}"] for i, iso in enumerate(ACCEPTED)} == ACCEPTED
