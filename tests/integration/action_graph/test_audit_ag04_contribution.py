"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, consumer-contract, ag-04, audit]
owner: engine-team
status: active
--- /L9_META ---

Auditor finding for AG-04 (A18, CTO-PACK A15): ``feature_contributions[].contribution``
is the raw dimension value, not the dimension's weighted contribution to ``score``.

The lane's A18 witness and its CONSUMER-MAP "Contribution" row were established
only at the declared weight ``w_utility = 1.0``, where the two readings coincide.
With a request weight of 0.5 the engine emits ``score = 0.5 * expected_utility``
while ``contribution`` stays the unweighted ``expected_utility``: a consumer that
reads ``contribution`` as a share of ``score`` (``FeatureContribution`` in
``engine/models/payloads.py``) is misled. The first test witnesses that fact on a
real graph. The second requires the lane to record it: the CONSUMER-MAP
"Contribution" row must cite a GAPS.md entry that names the weighting.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.action_graph.producer import DIRECTION, expected_score, offer, utility

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

LANE = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "campaigns"
    / "ceg-action-graph-realization-12-02-26"
    / "lanes"
    / "AG-04"
)


async def test_audit_contribution_is_the_unweighted_dimension_value(world: Any) -> None:
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 400.0}])
    await world.sync("actions", [offer("acc-1", "ctx-1", dp=0.25, cost=30.0, downside=20.0)])
    dimension = expected_score(utility(0.25, 400.0, 30.0, 20.0))  # 0.525

    response = await world.match_payload(
        {
            "query": {"context_id": "ctx-1", "account_id": "acc-1"},
            "match_direction": DIRECTION,
            "top_n": 5,
            "weights": {"w_utility": 0.5},
        },
        label="audit: contribution under a non-unit weight",
    )
    (row,) = response["candidates"]
    assert row["dimension_scores"] == {"expected_utility": pytest.approx(dimension)}
    assert row["score"] == pytest.approx(0.5 * dimension)
    (contribution,) = row["feature_contributions"]
    # Observed: the emitted contribution is the raw dimension, not weight * dimension.
    assert contribution["contribution"] == pytest.approx(dimension)
    assert contribution["contribution"] != pytest.approx(row["score"])


def test_audit_consumer_map_records_that_contribution_is_unweighted() -> None:
    consumer_map = (LANE / "CONSUMER-MAP.md").read_text(encoding="utf-8")
    gaps = (LANE / "GAPS.md").read_text(encoding="utf-8")
    (row,) = [line for line in consumer_map.splitlines() if line.startswith("| Contribution |")]
    cited = sorted(set(re.findall(r"GAP-\d+", row)))
    sections = {
        match.group(1): match.group(2)
        for match in re.finditer(r"^## (GAP-\d+)\b(.*?)(?=^## |\Z)", gaps, flags=re.MULTILINE | re.DOTALL)
    }
    recorded = [
        gap
        for gap in cited
        if re.search(r"weight", sections.get(gap, ""), re.IGNORECASE)
        and re.search(r"contribution", sections.get(gap, ""), re.IGNORECASE)
    ]
    assert recorded, (
        "CONSUMER-MAP 'Contribution' row must cite a GAPS.md entry recording that the emitted "
        f"contribution is the unweighted dimension value; row cites {cited}"
    )
