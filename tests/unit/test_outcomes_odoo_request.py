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

Consumer witness: the outcome Odoo builds is one ``handle_outcomes`` records.

Odoo's ``plasticos_gate/services/gate_outcomes.py`` is the one module that
knows the ``outcomes`` shape on the Odoo side (IB-Odoo_19 ADR-137). It is
loaded from the Odoo checkout, never copied here, the way the match-response
witness loads Odoo's mapper (``tests/fixtures/match_response_contract.py``).
Without that checkout, or with one that predates the module, there is nothing
to witness: each test skips as NOT_RUN rather than returning success.
"""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_outcomes, init_dependencies
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.fixtures.match_response_contract import odoo_consumer_root

pytestmark = pytest.mark.unit

MATCH_ID = "q_0123456789ab"
BUYER_PARTNER_ID = 102


def _odoo_outcomes() -> ModuleType | None:
    """Odoo's outcomes contract module, loaded by path: it imports the standard library only."""
    path = odoo_consumer_root() / "plasticos_gate" / "services" / "gate_outcomes.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("odoo_gate_outcomes_witness", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered under its own name: a dataclass resolves its annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _require_odoo_outcomes() -> ModuleType:
    """The Odoo outcomes module, or skip: a missing checkout is not a passing witness."""
    odoo = _odoo_outcomes()
    if odoo is None:
        pytest.skip(
            "NOT_RUN: Odoo plasticos_gate/services/gate_outcomes.py is absent, so this consumer witness does not pass"
        )
    return odoo


class _OutcomeGraph:
    """Records the keyed outcome write (Odoo always sends an outcome_id); answers nothing else."""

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


def _payload(odoo: ModuleType, event_kind: str, offer_id: int = 88) -> dict[str, Any]:
    request = odoo.build_outcome_request(
        event_kind=event_kind,
        source_ref=f"plasticos.offer:{offer_id}",
        match_id=MATCH_ID,
        buyer_partner_id=BUYER_PARTNER_ID,
        match_packet_id="pkt-match-1",
    )
    return dict(request.to_dict())


async def test_an_accepted_offer_from_odoo_is_recorded_as_a_success(plasticos_graph: _OutcomeGraph) -> None:
    odoo = _require_odoo_outcomes()
    payload = _payload(odoo, odoo.EVENT_OFFER_ACCEPTED)

    result = await handle_outcomes("plasticos", payload)

    assert result["status"] == "recorded"
    # Odoo's replay key is the outcome's id: a resend is the same outcome.
    assert result["outcome_id"] == payload["outcome_id"]
    ((cypher, parameters),) = plasticos_graph.writes
    assert parameters["match_id"] == MATCH_ID
    assert parameters["candidate_id"] == f"res.partner:{BUYER_PARTNER_ID}"
    assert parameters["outcome"] == "success"
    # The candidate is found by the id Odoo's graph sync publishes it under.
    assert "(c:Facility AND c.facility_id = $candidate_id)" in cypher
    # And Odoo reads CEG's answer as a recorded outcome.
    ack = odoo.parse_outcome_ack(result)
    assert ack.outcome_id == payload["outcome_id"]
    assert not ack.not_attached


async def test_a_declined_offer_from_odoo_is_recorded_as_a_failure(plasticos_graph: _OutcomeGraph) -> None:
    odoo = _require_odoo_outcomes()
    payload = _payload(odoo, odoo.EVENT_OFFER_DECLINED, offer_id=89)

    result = await handle_outcomes("plasticos", payload)

    assert result["status"] == "recorded"
    ((_cypher, parameters),) = plasticos_graph.writes
    assert parameters["outcome"] == "failure"
    assert parameters["outcome_id"] == "odoo:plasticos.offer:89:offer_declined"


async def test_every_outcome_odoo_can_send_is_one_the_handler_accepts(plasticos_graph: _OutcomeGraph) -> None:
    odoo = _require_odoo_outcomes()
    sent = [kind for kind in odoo.EVENT_KINDS if odoo.outcome_for_event(kind)]
    assert sent, "Odoo sends at least one commercial event"
    for offer_id, kind in enumerate(sent, start=1):
        result = await handle_outcomes("plasticos", _payload(odoo, kind, offer_id=offer_id))
        assert result["status"] == "recorded", kind
    assert {parameters["outcome"] for _cypher, parameters in plasticos_graph.writes} <= {
        "success",
        "failure",
        "partial",
    }
