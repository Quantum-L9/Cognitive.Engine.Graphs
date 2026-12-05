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
records. So these tests prove what can be proven additively:

* evaluation coordinates and OUTCOME-BIND on add no violation the flag-off response does not
  already have;
* ``evaluation`` and ``scoring_meta`` validate exactly against their declared subschemas, flag on
  and off;
* a default (flag-off) multi-candidate response declares every key it emits: its only violations are
  the draft envelope's ``required`` fields the runtime does not emit (``ENVELOPE_ONLY``), plus
  ``entity_ref`` on a row whose candidate stores none. Closing those needs the runtime to emit them or
  the schema to stop requiring them, which is not additive (CTO question on #704).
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
ENVELOPE_ONLY = ("contract_version", "domain", "domain_spec_version", "model_version")
DEPOTS = [
    depot("buyer", reliability=0.9, entity_ref="res.partner:102"),
    depot("mid", reliability=0.5, entity_ref="res.partner:103"),
    depot("bare", reliability=0.2),  # stores no entity_ref
]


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
        parameters={"batch": DEPOTS},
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


@pytest.mark.asyncio
async def test_a_default_response_declares_every_key_it_emits(
    engine_deps: Any, graph_driver: Any, clean_db: Any
) -> None:
    await graph_driver.execute_write(cypher=SEED, parameters={"batch": DEPOTS}, database=ORBITAL)
    response = await _match()
    assert len(response["candidates"]) == 3
    assert "pareto" in response  # pareto_enabled ships on: a multi-candidate match carries it
    assert {"candidate", "dimension_scores", "dimension_known", "absent_sources"} <= set(response["candidates"][0])

    # A legacy-form request's response keeps its documented gap: the envelope's identity fields only.
    # entity_ref is optional (CONTRACT-ENVELOPE): present only where a namespaced ref is stored.
    expected = {f"'{name}' is a required property" for name in ENVELOPE_ONLY}
    assert set(schema_messages(response)) == expected
    unreferenced = [row["candidate"]["depot_id"] for row in response["candidates"] if "entity_ref" not in row]
    assert unreferenced == ["bare"]
    for name in ("pareto", "scoring_meta"):
        assert list(_property_validator(name).iter_errors(response[name])) == [], name


def _contract_request() -> dict[str, Any]:
    """The same match, sent in contract form (admitted as MatchRequest)."""
    return {
        "contract_version": "1.0.0-draft",
        "domain": ORBITAL,
        "query_id": "contract-envelope-1",
        "direction": DIRECTION,
        "query_entity_ref": "orbital.request:1",
        "query": {"facts": dict(REQUEST["query"]), "evidence_summary": [], "governed_filters": {}},
        "top_n": REQUEST["top_n"],
        "projection_version": "1.0.0",
        "policy_ref": {"id": "orbital.match-policy", "version": "1.0.0"},
    }


async def _match_contract_form() -> dict[str, Any]:
    from engine.handlers import handle_match

    return _wire(await handle_match(ORBITAL, _contract_request()))


@pytest.mark.asyncio
async def test_a_contract_form_response_carries_the_envelope_and_validates(
    engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine import __version__
    from engine.config.settings import settings

    await graph_driver.execute_write(cypher=SEED, parameters={"batch": DEPOTS}, database=ORBITAL)
    off = await _match_contract_form()
    assert not set(ENVELOPE_ONLY) & set(off)  # flag off: the response is today's

    monkeypatch.setattr(settings, "match_response_contract_envelope_enabled", True)
    on = await _match_contract_form()
    assert {name: on[name] for name in ENVELOPE_ONLY} == {
        "contract_version": "1.0.0-draft",
        "domain": ORBITAL,
        "domain_spec_version": on["domain_spec_version"],
        "model_version": f"ceg-{__version__}",
    }
    assert on["domain_spec_version"]
    assert schema_messages(on) == []  # zero strict violations, with an unreferenced row present
    stable = {"query_id", "execution_time_ms"}
    assert {k: v for k, v in on.items() if k not in {*stable, *ENVELOPE_ONLY}} == {
        k: v for k, v in off.items() if k not in stable
    }
    # A legacy-form request is unchanged with the flag on.
    assert not set(ENVELOPE_ONLY) & set(await _match())
