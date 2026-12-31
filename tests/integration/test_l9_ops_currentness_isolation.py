"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, isolation, fact-status, withdrawal, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

The settings that ``l9-ops`` currentness needs are per process, so PlasticOS gets them too. Its sync, its stored
graph and its answers in both directions are compared with them off and on, over the PlasticOS design pack.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.sync.writer_context import writer_node
from tests.fixtures.plasticos_lines import facility_row, full_line, line

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

FLAGS = (
    "relationship_withdrawal_enabled",
    "withdrawn_edges_excluded_enabled",
    "sync_stale_row_guard_enabled",
    "match_fact_status_enabled",
)
PLASTICOS = "plasticos"
OBSERVED = {"provider": "odoo", "from_object_type": "res_partner", "to_object_type": "res_partner"}
OBSERVED |= {"association_category": "PLASTICOS_LOAD", "association_type_id": 1}
REQUESTS = [
    ("supply_opportunity_to_buyer_facility", {"polymer_type": "HDPE"}),
    ("supply_opportunity_to_buyer_facility", {"polymer_type": "HDPE", "form": "REGRIND", "mfi": 4.5, "density": 0.955}),
    ("supply_opportunity_to_buyer_facility", {"polymer_type": "PP"}),
    ("buyer_demand_to_supply_opportunity", {"polymer_type": "HDPE"}),
]
PER_CALL = {"query_id", "execution_time_ms", "match_id"}


def _trade(one: int, other: int) -> dict[str, Any]:
    pair = {"from_id": f"res.partner:{one}", "to_id": f"res.partner:{other}"}
    ref = {"evidence_ref": f"odoo:load:{one}-{other}", "source_ref": "synthetic", "confidence": 0.9}
    return pair | ref | {"assertion_status": "observed", "polarity": "positive"}


def _batches() -> list[dict[str, Any]]:
    sites = [
        facility_row(1, [full_line("11")], name="full", capacity_tons_month=100.0),
        facility_row(2, [line("21"), line("22", code="PP")], name="two lines"),
        facility_row(3, [line("31", form=None)], name="no form", capacity_tons_month=5.0),
    ]
    supply = [{"opportunity_id": f"supply:{n}", "polymer_type": code} for n, code in enumerate(("HDPE", "PP", "HDPE"))]
    # An older row last: PlasticOS declares no guard, so it is written as before.
    late = [facility_row(2, [line("21")], version=0, name="late")]
    return [
        {"entity_type": "polymerfamilies", "batch": [{"code": "HDPE"}, {"code": "PP"}]},
        {"entity_type": "facilities", "batch": sites},
        {"entity_type": "supply-opportunities", "batch": supply},
        {"entity_type": "transacted-with", "batch": [_trade(1, 2), _trade(2, 3)]},
        {"entity_type": "transacted-with", "batch": [_trade(1, 2)]},
        {"entity_type": "facilities", "batch": late},
    ]


async def _run(graph: Any, monkeypatch: pytest.MonkeyPatch, on: bool, writer: str | None) -> dict[str, Any]:
    """PlasticOS from empty: every acknowledgement, answer, stored element and match statement."""
    from engine.config.settings import settings
    from engine.handlers import handle_match, handle_sync

    await graph.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=PLASTICOS)
    statements: list[str] = []
    plain = type(graph).execute_query

    async def noted(self: Any, cypher: str, *args: Any, **kwargs: Any) -> Any:
        statements.append(cypher)
        return await plain(self, cypher, *args, **kwargs)

    with monkeypatch.context() as patch:
        for flag in FLAGS:
            patch.setattr(settings, flag, on)
        with writer_node(writer):
            acks = [await handle_sync(PLASTICOS, payload) for payload in _batches()]
        patch.setattr(type(graph), "execute_query", noted)
        answers = [
            await handle_match(PLASTICOS, {"query": query, "match_direction": direction, "top_n": 50})
            for direction, query in REQUESTS
        ]
    stored = await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS k, properties(n) AS p UNION ALL "
        "MATCH ()-[r]->() RETURN [type(r)] AS k, properties(r) AS p",
        parameters={},
        database=PLASTICOS,
    )
    return {
        "acks": acks,
        "answers": [{k: v for k, v in answer.items() if k not in PER_CALL} for answer in answers],
        "stored": sorted(([row["k"], row["p"]] for row in stored), key=repr),
        "statements": statements,
    }


@pytest.mark.parametrize("writer", [None, "enrichment-engine"])
async def test_plasticos_is_the_same_with_the_currentness_settings_on(
    design_pack_deps: None, graph_driver: Any, monkeypatch: pytest.MonkeyPatch, writer: str | None
) -> None:
    off = await _run(graph_driver, monkeypatch, False, writer)
    on = await _run(graph_driver, monkeypatch, True, writer)
    assert any(answer["candidates"] for answer in off["answers"])
    assert on["answers"] == off["answers"]  # rows, order, scores, dimensions and every other key

    # What does differ, exactly: the withdrawal contract's own acknowledgement and writer mark on a trade.
    for before, after in zip(off["acks"], on["acks"], strict=True):
        extra = {k: after.pop(k) for k in ("relationship_ack_schema", "relationship_rows") if k in after}
        assert bool(extra) == (before["entity_type"] == "transacted-with")
        assert after == before
    marks = [p.pop("_asserted_by") for _, p in on["stored"] if "_asserted_by" in p]
    assert marks == ([] if writer is None else [writer] * 2)
    assert on["stored"] == off["stored"]
    # The status channel adds no statement and changes none: a pack without the block is not asked.
    assert not [s for s in on["statements"] if "fact_status" in s or "fs_" in s]
    assert len(on["statements"]) == len(off["statements"])
