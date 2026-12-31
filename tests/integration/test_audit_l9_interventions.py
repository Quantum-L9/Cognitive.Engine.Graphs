"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-interventions, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criteria for lane DIX-ITV (AC-1): a decision that is not stated as decided keeps an intervention out.
"""

from typing import Any

import pytest

from tests.integration.test_l9_interventions import FULL, NOW, _load, _named, driver  # noqa: F401
from tests.unit.test_l9_interventions_pack import DAY_1, DAY_2, TENANT, intervention, stated

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("how", ["denied", "withdrawn", "2026-12-02T08:00:00.5Z", "2026-12-02T03:30:00-05:00"])
async def test_no_other_statement_passes_as_decided(driver: Any, monkeypatch: Any, how: str) -> None:  # noqa: F811
    """Denied and withdrawn change the only ``decided``; a time is that of an ``undecided`` later than ``decided``."""
    from engine.config.settings import settings
    from engine.handlers import handle_sync

    decided = stated("decision", "d1", "decided", DAY_2)
    await _load([*intervention("a", DAY_1, decisions=("d1",), **FULL), *(decided if how != "denied" else [])])
    kind, edge = decided[-1]
    if how == "denied":
        await _load([*decided[:-1], (kind, {**edge, "polarity": "negative"})])
    elif how == "withdrawn":
        for name in ("relationship_withdrawal_enabled", "withdrawn_edges_excluded_enabled"):
            monkeypatch.setattr(settings, name, True)
        row = {key: edge[key] for key in ("from_id", "to_id", "evidence_ref")}
        row |= {"relationship_type": "DECISION_STATED_DECIDED", "op": "withdraw", "reason": "source_invalidated"}
        reply = await handle_sync(TENANT, {"entity_type": kind, "batch": [{**row, "evidence_version": 1}]})
        assert [item["outcome"] for item in reply["relationship_rows"]] == ["withdrawn"]
    else:
        await _load(stated("decision", "d1", "undecided", how))
    assert await _named(NOW) == []
