"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, schema]
owner: engine-team
status: active
--- /L9_META ---

Which rows of a sync are asked about, left out and counted when they lack a required property.

The statements themselves run on Neo4j in ``tests/integration/test_sync_incomplete_row_update_only.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from neo4j.exceptions import ClientError

from engine.config.loader import DomainPackLoader
from engine.config.schema import SyncStrategy
from engine.config.settings import Settings, settings
from engine.handlers import _rows_with_a_node, handle_sync, init_dependencies
from engine.state import get_state
from engine.sync.generator import SyncGenerator

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "action_graph"
TENANT = "action-proof"
WHOLE = {"action_kind": "call", "account_id": "acc", "context_id": "ctx"}  # what an Action requires beside its id


class Graph:
    """A database that enforces ``enforced`` and holds ``held``; every other statement answers nothing."""

    enforced: Any = (["action_id"], ["account_id"])

    def __init__(self, *held: str) -> None:
        self.held = held
        self.asked: list[list[str]] = []
        self.written: list[list[str]] = []

    async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        assert database == TENANT
        if "label" in parameters:
            assert parameters["label"] == "Action"
            if isinstance(self.enforced, Exception):
                raise self.enforced
            return [{"properties": names} for names in self.enforced]
        if "ids" in parameters:
            self.asked.append(parameters["ids"])
            return [{"id": name} for name in parameters["ids"] if name not in self.held]
        if "tenant" in parameters:
            self.written.append([row["node"]["action_id"] for row in parameters["batch"]])
        return []


def generator() -> SyncGenerator:
    return SyncGenerator(DomainPackLoader(config_path=str(PACKS)).load_domain(TENANT))


async def kept(graph: Graph, *rows: Any, **endpoint_changes: Any) -> list[Any]:
    built = generator()
    [endpoint] = [e for e in built.domain_spec.sync.endpoints if e.targetnode == "Action"]  # type: ignore[union-attr]
    projected = [{"node": dict(row)} for row in rows]
    batch, write_batch = await _rows_with_a_node(
        graph,  # type: ignore[arg-type]
        built,
        endpoint.model_copy(update=endpoint_changes),
        list(rows),
        projected,
        tenant=TENANT,
    )
    assert [row["node"] for row in write_batch] == batch
    return [row.get("action_id") for row in batch]


async def test_only_an_incomplete_row_is_asked_about_and_only_an_absent_one_is_left_out() -> None:
    graph = Graph("held")
    rows = [{"action_id": "new", **WHOLE}, {"action_id": "held"}, {"action_id": "gone"}, {"action_id": "gone"}]
    assert await kept(graph, *rows) == ["new", "held"]
    assert graph.asked == [["gone", "held"]]


async def test_a_row_an_earlier_one_creates_the_node_for_is_kept() -> None:
    rows = [{"action_id": "a"}, {"action_id": "a", **WHOLE}, {"action_id": "a"}]
    assert await kept(Graph(), *rows) == ["a", "a"]


@pytest.mark.parametrize(
    "row",
    [
        {"action_id": "a", **WHOLE, "account_id": None},
        {**WHOLE},
        {"action_id": None},
        {"action_id": "a", "line_provenance": "enriched"},
        {"action_id": "a", "estimate_provenance": "enriched"},
    ],
    ids=["states a null", "no id", "null id", "enriched writer", "enriched value"],
)
async def test_every_other_row_goes_to_the_write_unasked(row: dict[str, Any]) -> None:
    graph = Graph()
    assert await kept(graph, row) == [row.get("action_id")]
    assert graph.asked == []


async def test_nothing_is_asked_for_a_write_that_creates_no_node_or_with_the_flag_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = Graph()
    assert await kept(graph, {"action_id": "a"}, batchstrategy=SyncStrategy.UNWINDMATCHSET) == ["a"]
    monkeypatch.setattr(settings, "sync_incomplete_row_update_only_enabled", False)
    assert await kept(graph, {"action_id": "a"}) == ["a"]
    assert graph.asked == []
    assert Settings.model_fields["sync_incomplete_row_update_only_enabled"].default is True


@pytest.mark.parametrize(
    "enforced",
    [[], [["action_id"]], ClientError("not readable")],
    ids=["no constraint", "only the id", "unreadable"],
)
async def test_a_row_the_database_would_not_refuse_goes_to_the_write_unasked(enforced: Any) -> None:
    graph = Graph()
    graph.enforced = enforced
    assert await kept(graph, {"action_id": "a"}) == ["a"]
    assert graph.asked == []


async def test_the_answer_settles_every_row_and_counts_those_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = Graph()
    get_state().reset()
    init_dependencies(graph, DomainPackLoader(config_path=str(PACKS)))  # type: ignore[arg-type]
    try:
        whole = {"action_id": "new", **WHOLE}
        ack = await handle_sync(TENANT, {"entity_type": "actions", "batch": [whole, {"action_id": "gone"}]})
    finally:
        get_state().reset()
    assert (ack["synced_count"], ack["unmatched_count"]) == (2, 1)
    assert graph.written == [["new"]]
