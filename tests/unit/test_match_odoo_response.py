"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, odoo, response]
owner: engine-team
status: active
--- /L9_META ---

Generic regression for a namespaced ref on the orbital pack. PlasticOS buyer
selection is ``tests/integration/test_plasticos_buyer_identity.py``. A consumer
proves its own mapping in its own repository.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest

from engine.handlers import handle_match, init_dependencies
from engine.state import get_state
from tests.fixtures.domain_contracts import synthetic_loader
from tests.fixtures.match_response_contract import partner_id
from tests.fixtures.orbital_match import DIRECTION, ORBITAL

pytestmark = pytest.mark.unit


class RecordingDriver:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[str] = []

    async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append(database)
        return copy.deepcopy(self.rows)


class FixedLoader:
    def __init__(self, spec: Any) -> None:
        self.spec = spec

    def load_domain(self, _tenant: str) -> Any:
        return self.spec


@pytest.fixture(autouse=True)
def _reset_state() -> Iterator[None]:
    get_state().reset()
    yield
    get_state().reset()


def _candidate(depot_id: str, score: float, *, entity_ref: str | None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "depot_id": depot_id,
        "accepts_hazmat": True,
        "docking_ports": 4,
        "reliability": score,
    }
    if entity_ref is not None:
        node["entity_ref"] = entity_ref
    return {
        "candidate": node,
        "score": score,
        "dimension_scores": {"depot_reliability": score, "port_capacity": 0.0},
    }


@pytest.mark.asyncio
async def test_handle_match_exposes_a_selectable_partner_ref() -> None:
    rows = [
        _candidate("buyer", 0.8, entity_ref="res.partner:102"),
        _candidate("bare", 0.2, entity_ref=None),
    ]
    driver = RecordingDriver(rows)
    get_state().reset()
    init_dependencies(driver, FixedLoader(synthetic_loader().load_domain(ORBITAL)))
    result = await handle_match(ORBITAL, {"query": {"min_ports": 1}, "match_direction": DIRECTION, "top_n": 10})
    assert driver.calls == [ORBITAL]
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
