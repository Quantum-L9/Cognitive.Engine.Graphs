"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, resulted-in, outcome-unattached]
owner: engine-team
status: active
--- /L9_META ---

OUTCOME-UNATTACHED on a real Neo4j: with ``outcome_unattached_signal_enabled`` an outcome whose
``candidate_id`` names a candidate is linked by ``RESULTED_IN`` and carries no signal; one whose
``candidate_id`` matches no node is still recorded, with no edge, and the response says
``outcome_not_attached: true``. A causal rejection is unchanged (``rejected_count``, no signal).
A keyed replay keeps the first write's signal. Off, the unattached outcome looks as before.

Neutral synthetic fixture: the shared minimal ``Widget`` spec, its declared outcome label
``WidgetOutcome`` and causal validation of RESULTED_IN, as the CEG-FIX-001 integration tests.
The domain database is ``neo4j``; every test works under its own tag.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio

from engine.config.schema import DomainSpec

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

pytestmark = pytest.mark.integration

_DB = "neo4j"
FLAG = "outcome_unattached_signal_enabled"
VALID_EDGE = {"source_ts": "2026-03-01T00:00:00+00:00", "target_ts": "2026-03-02T00:00:00+00:00", "confidence": 0.9}
INVALID_EDGE = {**VALID_EDGE, "source_ts": "2026-03-03T00:00:00+00:00"}  # the outcome precedes its cause


class _Loader:
    def __init__(self, spec: DomainSpec) -> None:
        self._spec = spec

    def load_domain(self, _tenant: str) -> DomainSpec:
        return self._spec


@pytest_asyncio.fixture
async def tag(graph_driver: Any, minimal_domain_spec: DomainSpec) -> AsyncGenerator[str, None]:
    """Bind the handler to the real driver, seed one Widget candidate, clean up after."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    raw = minimal_domain_spec.model_dump(by_alias=True)
    raw["domain"]["id"] = _DB
    raw["causal"] = {
        "enabled": True,
        "causal_edges": [
            {
                "edge_type": "RESULTED_IN",
                "source_label": "Widget",
                "target_label": "WidgetOutcome",
                "temporal_validation": True,
                "confidence_threshold": 0.5,
            }
        ],
    }
    raw["feedbackloop"] = {**raw.get("feedbackloop", {}), "outcome_node_label": "WidgetOutcome"}
    run = f"outcome_unattached_{uuid.uuid4().hex[:12]}"
    await graph_driver.execute_write(
        cypher="CREATE (c:Widget {widget_id: $cid, entity_id: $cid, run_tag: $run})",
        parameters={"cid": f"{run}_cand", "run": run},
        database=_DB,
    )
    get_state().reset()
    init_dependencies(graph_driver, _Loader(DomainSpec.model_validate(raw)))
    yield run
    get_state().reset()
    await graph_driver.execute_write(
        cypher="MATCH (n) WHERE n.run_tag = $run OR (n:WidgetOutcome AND n.match_id = $match) DETACH DELETE n",
        parameters={"run": run, "match": f"{run}_match"},
        database=_DB,
    )


def _payload(run: str, candidate: str, **extra: Any) -> dict[str, Any]:
    return {"match_id": f"{run}_match", "candidate_id": candidate, "outcome": "success", **VALID_EDGE, **extra}


async def _edges(graph_driver: Any, outcome_id: str) -> int:
    rows = await graph_driver.execute_query(
        cypher="MATCH (o:WidgetOutcome {outcome_id: $oid}) OPTIONAL MATCH ()-[r:RESULTED_IN]->(o) RETURN count(r) AS n",
        parameters={"oid": outcome_id},
        database=_DB,
    )
    assert rows, "the outcome observation must be recorded"
    return int(rows[0]["n"])


@pytest.mark.asyncio
async def test_known_candidate_attaches_and_an_unknown_one_is_signalled(
    tag: str, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, True)
    attached = await handle_outcomes(_DB, _payload(tag, f"{tag}_cand"))
    assert await _edges(graph_driver, attached["outcome_id"]) == 1
    assert "outcome_not_attached" not in attached

    unattached = await handle_outcomes(_DB, _payload(tag, f"{tag}_no_such_candidate"))
    assert unattached["status"] == "recorded"
    assert await _edges(graph_driver, unattached["outcome_id"]) == 0
    assert unattached["outcome_not_attached"] is True
    assert "rejected_count" not in unattached


@pytest.mark.asyncio
async def test_causal_rejection_is_unchanged(tag: str, graph_driver: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, True)
    rejected = await handle_outcomes(_DB, _payload(tag, f"{tag}_cand", **INVALID_EDGE))
    assert await _edges(graph_driver, rejected["outcome_id"]) == 0
    assert rejected["rejected_count"] == 1
    assert "outcome_not_attached" not in rejected


@pytest.mark.asyncio
async def test_keyed_replay_keeps_the_first_writes_signal(
    tag: str, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    for candidate, signalled in ((f"{tag}_no_such_candidate", True), (f"{tag}_cand", False)):
        keyed = _payload(tag, candidate, outcome_id=f"{candidate}-outcome")
        first = await handle_outcomes(_DB, keyed)
        replay = await handle_outcomes(_DB, keyed)
        assert first.get("replayed") is None
        assert replay["replayed"] is True
        assert await _edges(graph_driver, keyed["outcome_id"]) == (0 if signalled else 1)
        assert first.get("outcome_not_attached", False) is signalled, candidate
        assert replay.get("outcome_not_attached", False) is signalled, candidate


@pytest.mark.asyncio
async def test_keyed_replay_is_judged_by_the_first_writes_causal_decision(
    tag: str, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The replay's own causal inputs are not part of the outcome's identity (Codex, #705)."""
    from engine.config.settings import settings
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    # First write causally rejected; a replay with accepted inputs is not "unattached".
    rejected = _payload(tag, f"{tag}_cand", outcome_id=f"{tag}-rejected", **INVALID_EDGE)
    assert (await handle_outcomes(_DB, rejected))["rejected_count"] == 1
    replay = await handle_outcomes(_DB, {**rejected, **VALID_EDGE})
    assert replay["replayed"] is True
    assert "outcome_not_attached" not in replay
    assert await _edges(graph_driver, rejected["outcome_id"]) == 0
    # First write unattached; a replay with rejected inputs keeps the signal.
    unattached = _payload(tag, f"{tag}_no_such_candidate", outcome_id=f"{tag}-unattached")
    assert (await handle_outcomes(_DB, unattached))["outcome_not_attached"] is True
    replay = await handle_outcomes(_DB, {**unattached, **INVALID_EDGE})
    assert replay["replayed"] is True
    assert replay["outcome_not_attached"] is True


@pytest.mark.asyncio
async def test_flag_off_an_unattached_outcome_looks_as_before(
    tag: str, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, False)
    # On by default since #977: it adds `scoring_context` to the reply, whatever FLAG says.
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", False)
    unattached = await handle_outcomes(_DB, _payload(tag, f"{tag}_no_such_candidate"))
    assert await _edges(graph_driver, unattached["outcome_id"]) == 0
    assert set(unattached) == {"status", "outcome_id"}

    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", True)
    with_context = await handle_outcomes(_DB, _payload(tag, f"{tag}_no_such_candidate"))
    assert set(with_context) == {"status", "outcome_id", "scoring_context"}
