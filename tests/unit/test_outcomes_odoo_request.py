"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, odoo, consumer]
owner: engine-team
status: active
--- /L9_META ---

An outcome with an Odoo partner candidate and the consumer's own replay key is one
``handle_outcomes`` records.

The payload is written from this repository's own client contract,
``docs/contracts/agents/tool-schemas/outcomes.schema.json``, and validated against it.
Whether a consumer builds that shape is proved in the consumer's repository.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from jsonschema import Draft202012Validator

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_outcomes, init_dependencies
from tests.contracts._constants import CONTRACTS_ROOT
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

MATCH_ID = "q_0123456789ab"
BUYER_PARTNER_ID = 102
_SCHEMA_PATH = CONTRACTS_ROOT / "agents" / "tool-schemas" / "outcomes.schema.json"
_SCHEMA: dict[str, Any] = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


class _OutcomeGraph:
    """Records the keyed outcome write (the payload always has an outcome_id); answers nothing else."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, dict[str, Any]]] = []

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None, **_: Any
    ) -> list[dict[str, Any]]:
        parameters = parameters or {}
        if "MERGE (o:" not in cypher:
            return []
        self.writes.append((cypher, parameters))
        # A first write of this replay key: the node was created by this request.
        return [{"outcome_id": parameters["outcome_id"], "created": True}]


@pytest.fixture
def plasticos_graph(monkeypatch: pytest.MonkeyPatch) -> _OutcomeGraph:
    monkeypatch.setattr(settings, "feedback_enabled", True)
    monkeypatch.setattr(settings, "unvalidated_domain_packs_enabled", True)
    monkeypatch.delenv("TENANT_ALLOWLIST", raising=False)
    from engine.feedback.convergence import ConvergenceLoop

    monkeypatch.setattr(ConvergenceLoop, "on_outcome_recorded", AsyncMock(return_value={}))
    spec = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("plasticos")
    graph = _OutcomeGraph()
    loader = MagicMock()
    loader.load_domain.return_value = spec
    loader.list_domains.return_value = [spec.domain.id]
    init_dependencies(graph, loader)  # type: ignore[arg-type]
    return graph


def _payload(outcome: str, offer_id: int) -> dict[str, Any]:
    payload = {
        "match_id": MATCH_ID,
        "candidate_id": f"res.partner:{BUYER_PARTNER_ID}",
        "outcome": outcome,
        "outcome_id": f"odoo:plasticos.offer:{offer_id}:{outcome}",
        "match_packet_id": "pkt-match-1",
    }
    Draft202012Validator(_SCHEMA).validate(payload)
    return payload


async def test_a_successful_offer_for_a_partner_is_recorded_as_a_success(plasticos_graph: _OutcomeGraph) -> None:
    payload = _payload("success", offer_id=88)

    result = await handle_outcomes("plasticos", payload)

    assert result["status"] == "recorded"
    # The consumer's replay key is the outcome's id: a resend is the same outcome.
    assert result["outcome_id"] == payload["outcome_id"]
    ((cypher, parameters),) = plasticos_graph.writes
    assert parameters["match_id"] == MATCH_ID
    assert parameters["candidate_id"] == f"res.partner:{BUYER_PARTNER_ID}"
    assert parameters["outcome"] == "success"
    # The candidate is found by the id the graph sync publishes it under.
    assert "(c:Facility AND c.facility_id = $candidate_id)" in cypher


async def test_a_failed_offer_for_a_partner_is_recorded_as_a_failure(plasticos_graph: _OutcomeGraph) -> None:
    payload = _payload("failure", offer_id=89)

    result = await handle_outcomes("plasticos", payload)

    assert result["status"] == "recorded"
    ((_cypher, parameters),) = plasticos_graph.writes
    assert parameters["outcome"] == "failure"
    assert parameters["outcome_id"] == "odoo:plasticos.offer:89:failure"


async def test_every_outcome_the_client_contract_declares_is_one_the_handler_accepts(
    plasticos_graph: _OutcomeGraph,
) -> None:
    declared = _SCHEMA["properties"]["outcome"]["enum"]
    for offer_id, outcome in enumerate(declared, start=1):
        result = await handle_outcomes("plasticos", _payload(outcome, offer_id=offer_id))
        assert result["status"] == "recorded", outcome
    assert {parameters["outcome"] for _cypher, parameters in plasticos_graph.writes} == {
        "success",
        "failure",
        "partial",
    }
