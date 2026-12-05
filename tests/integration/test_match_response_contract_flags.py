"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, contract, evaluation-coordinates, outcome-bind]
owner: engine-team
status: active
--- /L9_META ---

CONTRACT-EVALUATION on real Neo4j: live ``handle_match`` responses against the draft-unpublished
``contracts/payloads/match-response.schema.yaml`` with a strict Draft 2020-12 validator.

The draft envelope and the runtime response still differ (the runtime emits no ``contract_version``,
``domain``, ``domain_spec_version`` or ``model_version``, and carries ``status``,
``match_direction`` and the row's ``candidate``), as ``tests/integration/test_score_contract.py``
records. So this test proves what the flags owe the contract:

* evaluation coordinates and OUTCOME-BIND on add no violation the flag-off response does not
  already have;
* ``evaluation`` and ``scoring_meta`` validate exactly against their declared subschemas, flag on
  and off.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry

from tests.fixtures.match_response_contract import _SCHEMA, _load_yaml, _retrieve, schema_messages
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot

pytestmark = pytest.mark.integration

FLAGS = ("match_evaluation_coordinates_enabled", "outcome_evaluation_binding_enabled")
SEED = "UNWIND $batch AS row MERGE (n:OrbitalDepot {depot_id: row.depot_id}) SET n += row SET n.synced_at = datetime()"
REQUEST = {"query": {"min_ports": 1}, "match_direction": DIRECTION, "top_n": 10}


def _wire(response: dict[str, Any]) -> dict[str, Any]:
    """The response as JSON carries it (the candidate's stored datetime becomes its string)."""
    return json.loads(json.dumps(response, default=str))


def _property_validator(name: str) -> Draft202012Validator:
    """A strict validator for one top-level property of the draft schema."""
    schema = _load_yaml(_SCHEMA)["properties"][name]
    schema["$id"] = _SCHEMA.resolve().as_uri()
    return Draft202012Validator(schema, registry=Registry(retrieve=_retrieve))


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return _wire(await handle_match(ORBITAL, dict(REQUEST)))


@pytest.mark.asyncio
async def test_the_flags_add_no_contract_violation(
    engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    await graph_driver.execute_write(
        cypher=SEED,
        parameters={"batch": [depot("buyer", reliability=0.9, entity_ref="res.partner:102")]},
        database=ORBITAL,
    )
    off = await _match()
    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, True)
    on = await _match()

    assert "evaluation" not in off
    assert "match_id" not in off
    assert set(on) - set(off) == {"evaluation", "match_id"}
    # Every violation flag-on is one flag-off already has: the flags add none.
    assert set(schema_messages(on)) == set(schema_messages(off))
    assert not [m for m in schema_messages(on) if "evaluation" in m or "match_id" in m or "scoring_meta" in m]

    evaluation = _property_validator("evaluation")
    assert list(evaluation.iter_errors(on["evaluation"])) == []
    scoring_meta = _property_validator("scoring_meta")
    for response in (off, on):
        assert list(scoring_meta.iter_errors(response["scoring_meta"])) == []
    # Applied weights under GAP-4: one coefficient per active dimension (the request sent none).
    assert off["scoring_meta"]["weights_used"] == {}
    assert on["scoring_meta"]["weights_used"]
