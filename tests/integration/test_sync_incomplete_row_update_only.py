"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, schema, two-writer]
owner: engine-team
status: active
--- /L9_META ---

A sync row without a required property updates a node that exists and creates none.

The system of record retires an entity by sending its id, a version and an empty line list. The
target's required properties are database existence constraints (``_init_schema``), so when the graph
does not hold the entity the ``MERGE`` created a node the database refused, and the whole batch failed
with it. Real Neo4j Enterprise, the TEST_ONLY synthneutral pack (``Station`` requires ``title``), every
write path a node endpoint has: the legacy row, the declared projection, the versioned write and the
two-writer write.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from neo4j.exceptions import TransientError

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from engine.handlers import ExecutionError
from tests.integration.test_obligation_key_content import RecordingGate

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

TENANT = "synthneutral"
SPEC = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs" / TENANT / "spec.yaml"
OBSERVED, ENRICHED = "observed", "enriched"
RECORD_NODE, ENRICHMENT_NODE = "odoo-plasticos-sync", "enrichment-engine"
FLAG = "sync_incomplete_row_update_only_enabled"
TAXONOMY = (
    "batchstrategy: UNWINDMERGE\n    taxonomyedges:\n"
    "    - {field: band, edgetype: HANDLES, targetlabel: Kind, targetid: code}"
)
# Write path -> (declared projection, provenance precedence and stored version, two-writer contract).
MODES = {
    "legacy": (False, False, False),
    "declared": (True, False, False),
    "versioned": (True, True, False),
    "two-writer": (True, True, True),
}


# The legacy row neither keys nor removes lines, so it has no part in a case that reads them.
LINE_MODES = ["declared", "versioned", "two-writer"]


@pytest.fixture(params=list(MODES))
def mode(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    projection, precedence, two_writer = MODES[request.param]
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", projection)
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", precedence)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", two_writer)
    monkeypatch.setattr(
        settings,
        "sync_writer_node_provenance",
        {RECORD_NODE: OBSERVED, ENRICHMENT_NODE: ENRICHED} if two_writer else {},
    )
    return str(request.param)


@pytest.fixture
def inference(monkeypatch: pytest.MonkeyPatch) -> RecordingGate:
    """Graph inference after a sync, on, delivering to a recording double. Requested before ``graph``."""
    gate = RecordingGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: gate)
    return gate


class Graph:
    """The served tenant's database, recording every statement the handler sends."""

    def __init__(self, driver: Any) -> None:
        self.driver = driver
        self.sent: list[str] = []

    async def execute_query(self, cypher: str, parameters: Any = None, database: str | None = None) -> Any:
        self.sent.append(cypher)
        return await self.driver.execute_query(cypher=cypher, parameters=parameters, database=database)

    async def execute_write(self, *, cypher: str, parameters: Any, database: str) -> Any:
        self.sent.append(cypher)
        return await self.driver.execute_write(cypher=cypher, parameters=parameters, database=database)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.driver, name)

    async def read(self, cypher: str) -> list[dict[str, Any]]:
        return [dict(row) for row in await self.driver.execute_query(cypher=cypher, parameters={}, database=TENANT)]

    async def stations(self) -> dict[str, tuple[Any, list[str]]]:
        """``{station id: (title, its line ids)}`` for every node of the label."""
        rows = await self.read(
            "MATCH (s:Station) OPTIONAL MATCH (s)-[h:HANDLES]->() "
            "RETURN s.station_id AS id, s.title AS title, collect(h.slot_id) AS slots"
        )
        return {row["id"]: (row["title"], sorted(row["slots"])) for row in rows}


@pytest_asyncio.fixture
async def graph(graph_driver: Any, tmp_path: Path, mode: str) -> AsyncGenerator[Graph, None]:
    """The pack served on an empty database that enforces its required properties."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import _init_schema, init_dependencies
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, TENANT)
    served = Graph(graph_driver)
    await served.read("MATCH (n) DETACH DELETE n")
    before = {row["name"] for row in await served.read("SHOW CONSTRAINTS YIELD name")}
    (tmp_path / TENANT).mkdir()
    # A taxonomy edge, so a sync also runs the check for its target nodes.
    text = SPEC.read_text(encoding="utf-8").replace("    batchstrategy: UNWINDMERGE\n", f"    {TAXONOMY}\n", 1)
    spec = text.splitlines(keepends=True)
    if mode != "two-writer":
        # One writer: a pack that declares the row writer needs the two-writer contract on.
        spec = [part for part in spec if "{name: line_provenance," not in part]
    (tmp_path / TENANT / "spec.yaml").write_text("".join(spec), encoding="utf-8")
    loader = DomainPackLoader(config_path=str(tmp_path))
    get_state().reset()
    init_dependencies(served, loader)
    await _init_schema(graph_driver, loader.load_domain(TENANT), strict=True)
    yield served
    get_state().reset()
    await served.read("MATCH (n) DETACH DELETE n")
    for row in await served.read("SHOW CONSTRAINTS YIELD name"):
        if row["name"] not in before:
            await served.read(f"DROP CONSTRAINT `{row['name']}` IF EXISTS")


def station(name: str, version: int = 1, **values: Any) -> dict[str, Any]:
    """A complete row of the system of record, with one line."""
    row = retired(name, version)
    row |= {"title": f"Station {name}", "title_provenance": OBSERVED, **values}
    row["handled_kinds"] = [{"code": "K1", "slot_id": f"{name}-1", "direction": "in", "provenance": OBSERVED}]
    return row


def retired(name: str, version: int = 1) -> dict[str, Any]:
    """What a system of record sends for an entity it no longer has: no properties and no lines."""
    row: dict[str, Any] = {"station_id": name, "sync_version": version, "handled_kinds": []}
    return row | ({"line_provenance": OBSERVED} if settings.sync_writer_scoped_line_delete_enabled else {})


async def sync(*rows: dict[str, Any], node: str = RECORD_NODE) -> dict[str, Any]:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    with writer_node(node):
        return await handle_sync(TENANT, {"entity_type": "stations", "batch": list(rows)})


async def test_a_retired_entity_the_graph_lacks_does_not_block_its_batch(graph: Graph, mode: str) -> None:
    ack = await sync(station("a"), retired("gone"), station("b"))

    stored = await graph.stations()
    assert {name: title for name, (title, _) in stored.items()} == {"a": "Station a", "b": "Station b"}
    if mode in LINE_MODES:
        assert {name: slots for name, (_, slots) in stored.items()} == {"a": ["a-1"], "b": ["b-1"]}
    # Every row is settled, so a sender comparing counts reads a complete delivery.
    assert (ack["status"], ack["synced_count"], ack["unmatched_count"]) == ("success", 3, 1)
    if mode == "two-writer":
        assert ack["rows"] == []
        assert (ack["stale_count"], ack["rows_truncated"], ack["lines"]["upserted"]) == (0, False, 2)


async def test_a_batch_of_only_unknown_retired_entities_writes_nothing(
    inference: RecordingGate, graph: Graph, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing is left to write: the target check, the write, the ack and the inference step take an empty batch."""
    ack = await sync(retired("gone"), retired("lost"))
    await trigger.drain_inflight()

    expected: dict[str, Any] = {"status": "success", "entity_type": "stations", "synced_count": 2, "unmatched_count": 2}
    if mode in {"versioned", "two-writer"}:
        expected["stale_count"] = 0
    if mode == "two-writer":
        lines = dict.fromkeys(
            ("upserted", "removed_stale", "retained_foreign", "retained_legacy", "unkeyed_skipped"), 0
        )
        expected |= {"ack_schema": "l9.ceg.sync-ack/v1", "rows": [], "rows_truncated": False, "lines": lines}
    assert ack == expected
    assert await graph.read("MATCH (n) RETURN n") == []
    assert any("AS missing" in cypher for cypher in graph.sent)  # the taxonomy target check ran
    assert inference.sent == []
    assert "not evaluated" not in caplog.text


@pytest.mark.parametrize("mode", LINE_MODES, indirect=True)
async def test_a_retired_entity_the_graph_holds_loses_its_lines_and_keeps_its_values(graph: Graph, mode: str) -> None:
    await sync(station("a", max_load=9.0, max_load_provenance=OBSERVED), station("b"))
    ack = await sync(retired("a", 2), station("b", 2))

    assert await graph.stations() == {"a": ("Station a", []), "b": ("Station b", ["b-1"])}
    assert await graph.read("MATCH (s:Station {station_id: 'a'}) RETURN s.max_load AS load") == [{"load": 9.0}]
    assert ack["synced_count"] == 2
    assert "unmatched_count" not in ack


# Only these two writes apply a batch row by row; the others read the lines of every row first.
@pytest.mark.parametrize("mode", ["versioned", "two-writer"], indirect=True)
async def test_rows_for_one_entity_apply_in_batch_order(graph: Graph, mode: str) -> None:
    ack = await sync(station("made", 1), retired("made", 2), retired("back", 1), station("back", 2))

    assert await graph.stations() == {"made": ("Station made", []), "back": ("Station back", ["back-1"])}
    assert (ack["synced_count"], ack["unmatched_count"]) == (4, 1)


async def test_a_required_property_stated_as_null_still_fails_the_batch(graph: Graph, mode: str) -> None:
    with pytest.raises(ExecutionError, match="Sync query execution failed"):
        await sync(station("a"), {**retired("gone"), "title": None, "title_provenance": OBSERVED})
    assert await graph.stations() == {}


@pytest.mark.parametrize("mode", ["two-writer"], indirect=True)
async def test_an_enriched_row_that_cannot_create_its_node_still_fails(graph: Graph, mode: str) -> None:
    """An enrichment writer must not read values the graph never stored as delivered: its sender retries."""
    row = {"station_id": "new", "sync_version": 1, "line_provenance": ENRICHED}
    with pytest.raises(ExecutionError, match="Sync query execution failed"):
        await sync({**row, "max_load": 5.0, "max_load_provenance": ENRICHED}, node=ENRICHMENT_NODE)
    assert await graph.stations() == {}


@pytest.mark.parametrize("mode", LINE_MODES, indirect=True)
async def test_the_check_waits_for_a_creation_that_is_not_committed_yet(graph: Graph, mode: str) -> None:
    """A creation still in flight when the retirement arrives is waited for, so its lines do not survive it."""
    async with graph.driver.get_driver().session(database=TENANT) as session:
        creation = await session.begin_transaction()
        await creation.run(
            "MERGE (k:Kind {code: 'K1'}) CREATE (:Station {station_id: 'a', title: 'Station a', sync_version: 1})"
            "-[:HANDLES {slot_id: 'a-1', provenance: 'observed'}]->(k)"
        )
        retirement = asyncio.create_task(sync(retired("a", 2)))
        done, _ = await asyncio.wait({retirement}, timeout=1.5)
        assert not done
        await creation.commit()
    ack = await retirement

    assert "unmatched_count" not in ack
    assert await graph.stations() == {"a": ("Station a", [])}


async def test_simultaneous_syncs_naming_the_same_entities_all_settle(graph: Graph, mode: str) -> None:
    """Two retirements of the same absent entities at once, and a creation of them in the opposite order.

    No retirement fails. The creation is one write statement, run once: a deadlock can fail it whole, as
    it can any two overlapping syncs, and its sender's retry writes it.
    """

    async def created(rows: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            return await sync(*rows)
        except ExecutionError as failure:
            if not isinstance(failure.__cause__, TransientError):
                raise
            return await sync(*rows)

    names = [f"s{number:02d}" for number in range(40)]
    for _ in range(4):
        await graph.read("MATCH (s:Station) DETACH DELETE s")
        first, second, _ = await asyncio.gather(
            sync(*[retired(name, 2) for name in names]),
            sync(*[retired(name, 2) for name in names]),
            created([station(name) for name in reversed(names)]),
        )
        assert (first["synced_count"], second["synced_count"]) == (40, 40)
        assert {name: title for name, (title, _) in (await graph.stations()).items()} == {
            name: f"Station {name}" for name in names
        }
        assert await graph.read("MATCH (n) WHERE n._tenant STARTS WITH 'absent-' RETURN n") == []


@pytest.mark.parametrize("mode", LINE_MODES, indirect=True)
async def test_a_deadlock_with_a_creation_does_not_fail_the_retirement(graph: Graph, mode: str) -> None:
    """The check holds ``a`` and waits for ``b``; the creation holds ``b`` and asks for ``a``."""
    create = "MERGE (s:Station {station_id: $id}) SET s.title = 'Station ' + $id, s.sync_version = 1"
    async with graph.driver.get_driver().session(database=TENANT) as session:
        creation = await session.begin_transaction()
        await (await creation.run(create, id="b")).consume()
        retirement = asyncio.create_task(sync(retired("a", 2), retired("b", 2)))
        assert not (await asyncio.wait({retirement}, timeout=1.5))[0]
        try:
            await (await creation.run(create, id="a")).consume()
            await creation.commit()
            created = {"a", "b"}
        except TransientError:  # the server failed the creation; when it fails the check, the check runs again
            created = set()
    answer = await retirement
    assert answer["synced_count"] == 2
    assert set(await graph.stations()) == created


async def test_a_batch_of_complete_rows_sends_no_check(graph: Graph, mode: str) -> None:
    ack = await sync(station("a"), station("b"))
    assert not any("$probe" in cypher for cypher in graph.sent)
    assert "unmatched_count" not in ack


async def test_flag_off_restores_the_failed_batch(graph: Graph, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    with pytest.raises(ExecutionError, match="Sync query execution failed"):
        await sync(station("a"), retired("gone"))
    assert await graph.stations() == {}
