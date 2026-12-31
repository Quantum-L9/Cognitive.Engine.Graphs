"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, fact-status, match]
owner: engine-team
status: active
--- /L9_META ---

FACT-STATUS on a real graph when a write lands between the ranking and the read of the retired candidates.
The pack and its declared facts are those of ``tests/unit/test_fact_status.py``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from tests.fixtures.match_response_contract import schema_text
from tests.unit.test_fact_status import DIRECTION, _pack

pytestmark = pytest.mark.integration

SEED = """
MERGE (t:Capability {capability_id: 'cap'}) SET t.capability_kind = 'command'
WITH t UNWIND [['a', true], ['b', false], ['c', true]] AS row
MERGE (r:Repository {repository_id: row[0]}) SET r.packet_id = 'p'
MERGE (r)-[e:PROVIDES]->(t) SET e.evidence_ref = 'topology:p/' + row[0], e._withdrawn = row[1]
"""


@pytest.fixture
async def graph(graph_driver: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    from engine import handlers
    from engine.config.settings import settings

    spec = _pack()
    for flag in ("relationship_withdrawal_enabled", "withdrawn_edges_excluded_enabled", "match_fact_status_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(handlers, "_require_deps", lambda: (graph_driver, SimpleNamespace(load_domain=lambda _: spec)))
    monkeypatch.setattr(handlers, "_validate_tenant_access", lambda *_, **__: None)
    fresh = f"CREATE OR REPLACE DATABASE `{spec.domain.id}` WAIT"
    await graph_driver.execute_query(cypher=fresh, parameters={}, database="system")
    await graph_driver.execute_query(cypher=SEED, parameters={}, database=spec.domain.id)
    return graph_driver


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    payload = {"query": {"capability_kind": "command"}, "match_direction": DIRECTION, "top_n": 50}
    return await handle_match("l9-ops", payload)


def _named(answer: dict[str, Any]) -> list[str]:
    rows = [*answer["candidates"], *answer["retired_candidates"]["rows"]]
    return sorted([*(r["candidate"]["repository_id"] for r in rows), *answer.get("fact_status_gaps", [])])


async def test_a_candidate_that_returns_between_the_two_reads_is_not_lost(
    graph: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-938-4: ``a`` is retired when the ranking is read and live when the retired list is: it is named somewhere."""
    assert _named(await _match()) == ["a", "b", "c"]
    plain = type(graph).execute_query
    landed: list[str] = []

    async def racing(self: Any, cypher: str, *args: Any, **kwargs: Any) -> Any:
        if "fs_live" in cypher and not landed:
            landed.append("returned")
            back = "MATCH (:Repository {repository_id: 'a'})-[e:PROVIDES]->() SET e._withdrawn = false"
            await plain(self, cypher=back, parameters={}, database="l9-ops")
        return await plain(self, cypher, *args, **kwargs)

    monkeypatch.setattr(type(graph), "execute_query", racing)
    answer = await _match()
    assert landed
    assert _named(answer) == ["a", "b", "c"]


async def test_the_status_keys_are_declared_in_the_response_contract(graph: Any) -> None:
    """F-938-5: CEG's own match-response contract refuses every undeclared key, so it must name these."""
    contract = yaml.safe_load(schema_text())
    answer = await _match()
    assert contract["additionalProperties"] is False
    assert contract["properties"]["candidates"]["items"]["additionalProperties"] is False
    assert {"retired_candidates", "fact_status_gaps"} <= contract["properties"].keys()
    assert "fact_status" in contract["properties"]["candidates"]["items"]["properties"]
    assert answer.keys() <= contract["properties"].keys()
