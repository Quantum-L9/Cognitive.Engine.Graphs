"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, consumer-contract, ag-04r, audit]
owner: engine-team
status: active
--- /L9_META ---

Auditor finding for AG-04R (R4, GAP-5): with ``match_consumer_weighted_contribution_enabled``
on, the contributions of known dimensions must sum to ``score`` ("the amount that enters
the score"). The lane's witnesses use only the fixture's hard arbitration, where the score is
exactly ``weight x dimension``. A pack with a *soft* arbitration constraint multiplies the
score by its penalty after the weighted sum (``engine/handlers.py`` arbitration clause), so
the emitted score is ``0.5 x 0.525 = 0.2625`` while the weighted contribution stays ``0.525``:
the contributions no longer sum to the score and overstate what entered it.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import settings
from tests.fixtures.action_graph.producer import DIRECTION, expected_score, offer, utility

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _soft_penalty(raw: dict[str, Any]) -> None:
    """Variant: the hard knownness constraint becomes a soft one (threshold 0.6, penalty 0.5)."""
    raw["decision_arbitration"] = {
        "enabled": True,
        "constraints": [{"dimension": "expected_utility", "threshold": 0.6, "hard": False, "penalty": 0.5}],
    }


async def test_audit_weighted_contributions_sum_to_a_penalised_score(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "match_consumer_weighted_contribution_enabled", True)
    world.serve(mutate_a=_soft_penalty)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 400.0}])
    await world.sync("actions", [offer("acc-1", "ctx-1", dp=0.25, cost=30.0, downside=20.0)])
    dimension = expected_score(utility(0.25, 400.0, 30.0, 20.0))  # 0.525, below the 0.6 soft threshold

    response = await world.match_payload(
        {"query": {"context_id": "ctx-1", "account_id": "acc-1"}, "match_direction": DIRECTION, "top_n": 5},
        label="audit: weighted contribution under a soft arbitration penalty",
    )
    (row,) = response["candidates"]
    assert row["dimension_scores"] == {"expected_utility": pytest.approx(dimension)}
    assert row["score"] == pytest.approx(0.5 * dimension)  # the penalty entered the score
    assert row["dimension_known"] == {"expected_utility": True}
    assert sum(c["contribution"] for c in row["feature_contributions"]) == pytest.approx(row["score"])
