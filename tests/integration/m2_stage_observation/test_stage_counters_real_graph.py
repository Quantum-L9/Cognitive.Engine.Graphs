"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, observability, inference, gate, neo4j]
owner: engine-team
status: active
--- /L9_META ---

M2-L6 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P05): each obligation
decision and each delivery disposition CEG owns is counted per tenant and read
through the ``health`` action, with ``graph_inference_stage_counters_enabled`` on.

Testcontainers Neo4j through the real sync, inference and delivery path on the
TEST_ONLY PlasticOS pack, reusing the obligation harness of
``tests/integration/test_obligation_key_content.py`` by import (its pack binder
``_bind``, rows, and the two rules ``infer_geography_from_postal_code`` and
``test_obl_key_credit_band``). Gate is a recording double that can acknowledge
every output, acknowledge one fewer (``partial``), or refuse (a send failure left
``pending``).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.test_obligation_key_content import (
    BAND,
    GEO,
    PLASTICOS,
    RecordingGate,
    _bind,
    _row,
    _settled_sync,
)

pytestmark = pytest.mark.integration

DECISION_KEYS = (
    "unchanged",
    "no_findings",
    "same_findings",
    "emit",
    "entity_not_found_for_tenant",
    "superseded_by_concurrent_evaluation",
    "obligation_constraint_missing",
    "retract",  # M2-L3: graph_inference_retraction_enabled
)
DISPOSITION_KEYS = ("accepted", "partial", "unconfirmed", "blocked", "skipped", "pending")


class StageGate(RecordingGate):
    """``RecordingGate`` that can also acknowledge one output fewer than it was sent (a partial intake)."""

    def __init__(self) -> None:
        super().__init__()
        self.short = False

    async def execute(self, **kwargs: Any) -> Any:
        response = await super().execute(**kwargs)
        if self.short:
            response.payload = {**response.payload, "targets_queued": len(kwargs["payload"]["inference_outputs"]) - 1}
        return response


@pytest.fixture
def stage_gate(monkeypatch: pytest.MonkeyPatch) -> StageGate:
    fake = StageGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", True)
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


@pytest_asyncio.fixture
async def plasticos_rules(graph_driver: Any, plasticos_database: str) -> AsyncGenerator[None, None]:
    """The PlasticOS pack bound with both rules (``_bind``); deliveries drained and state reset afterwards."""
    from engine.state import get_state

    await _bind(graph_driver, [GEO, BAND])
    yield
    await trigger.drain_inflight()
    get_state().reset()


async def _stages(tenant: str) -> dict[str, Any]:
    from engine.handlers import handle_health

    return (await handle_health(tenant, {}))["graph_inference_stages"]


def _zero(keys: tuple[str, ...], **counts: int) -> dict[str, int]:
    return {key: counts.get(key, 0) for key in keys}


@pytest.mark.asyncio
async def test_p05_each_obligation_transition_is_counted_by_stage(stage_gate: StageGate, plasticos_rules: None) -> None:
    """emit→accepted, emit→partial, a send failure left pending, no_findings and unchanged: each its own counter."""
    await _settled_sync(_row("res.partner:s-acc", credit_score=700))  # two findings, both queued: accepted
    stage_gate.short = True
    await _settled_sync(_row("res.partner:s-part", credit_score=700))  # two findings, one queued: partial
    stage_gate.short = False
    stage_gate.refuse = True
    await _settled_sync(_row("res.partner:s-fail"))  # Gate refuses: the send failure stays pending
    stage_gate.refuse = False
    await _settled_sync(_row("res.partner:s-none", postal_code=None))  # no rule fires: no_findings
    await _settled_sync(_row("res.partner:s-acc", credit_score=700))  # identical resync: unchanged
    assert len(stage_gate.sent) == 3, stage_gate.sent

    stages = await _stages(PLASTICOS)
    assert stages["tenant"] == PLASTICOS
    assert stages["decisions"] == _zero(DECISION_KEYS, emit=3, no_findings=1, unchanged=1)
    assert not settings.graph_inference_retraction_enabled  # M2-L3: off, nothing is ever retracted
    assert stages["decisions"]["retract"] == 0
    assert stages["dispositions"] == _zero(DISPOSITION_KEYS, accepted=1, partial=1, pending=1)
    assert stages["boundary"] == {
        "accepted": "eie_intake_acknowledgement_only",
        "consumption": "not_observed_by_ceg",
        "retention": "not_observed_by_ceg",
        "result_persistence": "not_observed_by_ceg",
    }
    # Another tenant's counters are untouched by this tenant's activity.
    other = await _stages("synthneutral")
    assert other["decisions"] == _zero(DECISION_KEYS)
    assert other["dispositions"] == _zero(DISPOSITION_KEYS)
