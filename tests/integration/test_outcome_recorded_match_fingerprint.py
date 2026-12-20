"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, feedback-loop, scoring-context, packet-store, postgres]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_outcome_recorded_match_fingerprint.py
WP3 phase B end to end, on a real Neo4j and a real PostgreSQL: an outcome that
carries no scores is written with the scores CEG itself served for that
candidate.

One run: ``handle_match`` ranks seeded depots on Neo4j; its response is wrapped
and stored through ``PacketStore.persist`` exactly as the chassis stores it
(``chassis/actions.py``: ``inflate_ingress`` / ``deflate_egress`` / ``persist``);
``handle_outcomes`` then receives ``match_id``, ``candidate_id`` and ``outcome``
and nothing else. Nothing is faked: the module's own store singleton reads the
row back through ``get_match_response``.

Requires ``PACKET_STORE_TEST_DSN`` (a superuser DSN for a PostgreSQL 16 server;
see tests/integration/test_packet_store_pg.py) and the Neo4j fixture. Without
the DSN the module is skipped. The test creates a throw-away database, applies
the shipped engine/packet/packet_store.sql, and drops it again.

Synthetic ``orbital-logistics`` pack, as the other outcomes handler integration
tests.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import pytest

import engine.packet.packet_store as ps_mod
from engine.config.settings import settings
from engine.models.outcomes import decode_outcome_map
from engine.packet.chassis_contract import deflate_egress, inflate_ingress
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot

asyncpg = pytest.importorskip("asyncpg")

_ADMIN_DSN = os.getenv("PACKET_STORE_TEST_DSN")
_DDL = (Path(__file__).resolve().parents[2] / "engine" / "packet" / "packet_store.sql").read_text()
FLAG = "outcome_fingerprint_from_recorded_match_enabled"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

SEED_CYPHER = """
UNWIND $batch AS row
MERGE (n:OrbitalDepot {depot_id: row.depot_id})
SET n += row
"""
OUTCOME_NODE = """
MATCH (o:DockingResult {outcome_id: $outcome_id})
OPTIONAL MATCH (c:OrbitalDepot)-[:RESULTED_IN]->(o)
RETURN o.dimension_scores AS dimension_scores, o.dimension_weights AS dimension_weights,
       o.active_dimensions AS active_dimensions, o.candidate_count AS candidate_count,
       o.match_id AS match_id, o.match_direction AS match_direction,
       o.scoring_context_source AS source, o.scoring_context_weights_recorded AS weights_recorded,
       o.scoring_context_candidate_rank AS candidate_rank, o.scoring_context_match_packet_id AS match_packet_id,
       c.depot_id AS linked_depot
"""


@pytest.fixture
async def packet_db() -> AsyncIterator[str]:
    """A fresh database with packet_store.sql applied; yields its owner DSN and drops it afterwards."""
    assert _ADMIN_DSN is not None
    name = f"ceg_wp3_outcomes_{uuid.uuid4().hex[:12]}"
    parts = urlsplit(_ADMIN_DSN)
    dsn = urlunsplit((parts.scheme, parts.netloc, f"/{name}", parts.query, parts.fragment))

    async def _admin(template: str) -> None:
        # CREATE/DROP DATABASE take no bind parameter: PostgreSQL quotes the identifier (%I) itself.
        admin = await asyncpg.connect(_ADMIN_DSN)
        try:
            await admin.execute(await admin.fetchval("SELECT format($1, $2::text)", template, name))
        finally:
            await admin.close()

    await _admin("CREATE DATABASE %I")
    try:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(_DDL)
        finally:
            await conn.close()
        yield dsn
    finally:
        await _admin("DROP DATABASE IF EXISTS %I WITH (FORCE)")


@pytest.fixture
async def live_store(monkeypatch: pytest.MonkeyPatch, packet_db: str) -> AsyncIterator[ps_mod.PacketStore]:
    """The module's own store singleton, enabled and pointed at the test database."""
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    monkeypatch.setattr(settings, "packet_store_dsn", packet_db)
    monkeypatch.setattr(settings, "packet_store_pool_min", 1)
    monkeypatch.setattr(settings, "packet_store_pool_max", 2)
    manager = ps_mod._PoolManager()
    monkeypatch.setattr(ps_mod, "_pool_manager", manager)
    try:
        yield ps_mod.get_packet_store()
    finally:
        await manager.close()


async def _match_and_store(store: ps_mod.PacketStore, graph_driver: Any) -> tuple[dict[str, Any], str]:
    """Run a real match and store its response the way the chassis does; returns the body and the row id."""
    from engine.handlers import handle_match

    await graph_driver.execute_write(
        cypher=SEED_CYPHER,
        parameters={
            "batch": [
                depot("d1", docking_ports=6, reliability=0.9),
                depot("d2", docking_ports=3, reliability=0.5),
                depot("d3", accepts_hazmat=False),  # fails the pack's hazmat gate: never served
            ]
        },
        database=ORBITAL,
    )
    payload = {"query": {"min_ports": 2}, "match_direction": DIRECTION, "top_n": 10}
    body = await handle_match(ORBITAL, payload)
    request = inflate_ingress(action="match", payload=payload, tenant=ORBITAL, trace_id=f"tr-{uuid.uuid4().hex[:8]}")
    response = deflate_egress(
        request=request,
        engine_data=body,
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    await store.persist(request, response)
    return body, str(response.header.packet_id)


async def _node(graph_driver: Any, outcome_id: str) -> dict[str, Any]:
    (row,) = await graph_driver.execute_query(
        cypher=OUTCOME_NODE, parameters={"outcome_id": outcome_id}, database=ORBITAL
    )
    return dict(row)


async def _outcome_jsonb(dsn: str, packet_id: str) -> dict[str, Any] | None:
    conn = await asyncpg.connect(dsn)
    try:
        raw = await conn.fetchval("SELECT outcome_jsonb FROM packet_store WHERE packet_id = $1::uuid", packet_id)
    finally:
        await conn.close()
    return None if raw is None else json.loads(raw)


def _served(body: dict[str, Any], depot_id: str) -> dict[str, Any]:
    (row,) = [row for row in body["candidates"] if row["candidate"]["depot_id"] == depot_id]
    return row


class _Stored:
    """A real match, stored: its body, the packet_store row of its response, and every store read since."""

    def __init__(self, body: dict[str, Any], row_packet_id: str, reads: list[tuple[str, str]]) -> None:
        self.body = body
        self.match_id: str = body["query_id"]
        self.row_packet_id = row_packet_id
        self.reads = reads


@pytest.fixture
async def stored_match(
    engine_deps: Any,
    graph_driver: Any,
    clean_db: Any,
    live_store: ps_mod.PacketStore,
    monkeypatch: pytest.MonkeyPatch,
) -> _Stored:
    """Match with evaluation coordinates on (so effective weights are recorded), stored, flag on."""
    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    reads: list[tuple[str, str]] = []
    real_read = ps_mod.PacketStore.get_match_response

    async def _counting_read(self: ps_mod.PacketStore, tenant: str, query_id: str) -> Any:
        reads.append((tenant, query_id))
        return await real_read(self, tenant, query_id)

    monkeypatch.setattr(ps_mod.PacketStore, "get_match_response", _counting_read)
    body, row_packet_id = await _match_and_store(live_store, graph_driver)
    assert [row["candidate"]["depot_id"] for row in body["candidates"]] == ["d1", "d2"]
    return _Stored(body, row_packet_id, reads)


async def test_an_outcome_without_scores_is_written_with_the_scores_ceg_served(
    stored_match: _Stored, graph_driver: Any, packet_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, "outcome_persistence_enabled", True)
    body = stored_match.body
    served = _served(body, "d2")
    assert set(served["dimension_scores"]) == {"depot_reliability", "port_capacity"}
    assert served["dimension_scores"] != _served(body, "d1")["dimension_scores"]

    # The outcome as a consumer sends it: ids and the result, no fingerprint.
    bare = {"match_id": stored_match.match_id, "candidate_id": "d2", "outcome": "success"}
    reply = await handle_outcomes(ORBITAL, bare)

    assert reply["status"] == "recorded"
    assert reply["scoring_context"] == "recorded"
    assert stored_match.reads == [(ORBITAL, stored_match.match_id)]
    node = await _node(graph_driver, reply["outcome_id"])
    assert decode_outcome_map(node["dimension_scores"]) == served["dimension_scores"]
    assert node["active_dimensions"] == sorted(served["dimension_scores"])
    assert decode_outcome_map(node["dimension_weights"]) == body["scoring_meta"]["weights_used"]
    assert node["candidate_count"] == body["total_candidates"] == 2
    assert node["match_id"] == stored_match.match_id
    assert node["source"] == "ceg_recorded_match"
    assert node["weights_recorded"] is True
    assert node["candidate_rank"] == 2
    assert node["match_packet_id"] == stored_match.row_packet_id
    assert node["match_direction"] is None  # the caller named none; the record's direction is not written
    assert node["linked_depot"] == "d2"
    # The packet-store linkage hit the row CEG stored, with no packet id from the caller.
    linked = await _outcome_jsonb(packet_db, stored_match.row_packet_id)
    assert linked is not None
    assert (linked["outcome_id"], linked["candidate_id"], linked["outcome"]) == (reply["outcome_id"], "d2", "success")


async def test_nothing_is_taken_for_a_candidate_or_a_match_the_record_does_not_hold(
    stored_match: _Stored, graph_driver: Any
) -> None:
    from engine.handlers import handle_outcomes

    # d3 failed the hazmat gate and was never served; d-unknown is no node at all.
    for unserved in ("d3", "d-unknown"):
        payload = {"match_id": stored_match.match_id, "candidate_id": unserved, "outcome": "failure"}
        reply = await handle_outcomes(ORBITAL, payload)
        assert reply["scoring_context"] == "none"
        node = await _node(graph_driver, reply["outcome_id"])
        assert node["dimension_scores"] is None
        assert (node["source"], node["match_packet_id"]) == ("none", None)

    # A match CEG never stored: the caller's scores are kept and marked as the caller's.
    claimed = {"dimension_scores": {"depot_reliability": 0.11}}
    reply = await handle_outcomes(
        ORBITAL, {"match_id": "q_000000000000", "candidate_id": "d2", "outcome": "partial", "fingerprint": claimed}
    )
    assert reply["scoring_context"] == "caller"
    node = await _node(graph_driver, reply["outcome_id"])
    assert decode_outcome_map(node["dimension_scores"]) == claimed["dimension_scores"]
    assert node["source"] == "caller"


async def test_a_keyed_replay_reads_no_store_and_reports_the_first_writes_source(
    stored_match: _Stored, graph_driver: Any
) -> None:
    from engine.handlers import handle_outcomes

    keyed = {
        "match_id": stored_match.match_id,
        "candidate_id": "d1",
        "outcome": "success",
        "outcome_id": "wp3-outcome-1",
    }
    first = await handle_outcomes(ORBITAL, dict(keyed))
    assert first["scoring_context"] == "recorded"
    assert first.get("replayed") is None
    assert stored_match.reads == [(ORBITAL, stored_match.match_id)]

    stored_match.reads.clear()
    replay = await handle_outcomes(ORBITAL, dict(keyed))

    assert replay["replayed"] is True
    assert replay["scoring_context"] == "recorded"
    assert stored_match.reads == []
    node = await _node(graph_driver, "wp3-outcome-1")
    assert decode_outcome_map(node["dimension_scores"]) == _served(stored_match.body, "d1")["dimension_scores"]
    assert (node["candidate_rank"], node["match_packet_id"]) == (1, stored_match.row_packet_id)


async def test_flag_off_stores_no_scores_and_reads_no_store(
    stored_match: _Stored, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, FLAG, False)
    bare = {"match_id": stored_match.match_id, "candidate_id": "d2", "outcome": "success"}
    reply = await handle_outcomes(ORBITAL, bare)

    assert "scoring_context" not in reply
    assert stored_match.reads == []
    node = await _node(graph_driver, reply["outcome_id"])
    assert node["dimension_scores"] is None
    assert (node["source"], node["candidate_rank"], node["match_packet_id"]) == (None, None, None)


async def test_a_match_recorded_without_evaluation_coordinates_gives_scores_but_no_weights(
    engine_deps: Any,
    graph_driver: Any,
    clean_db: Any,
    live_store: ps_mod.PacketStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.handlers import handle_outcomes

    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", False)
    monkeypatch.setattr(settings, FLAG, True)
    body, row_packet_id = await _match_and_store(live_store, graph_driver)
    assert "evaluation" not in body

    reply = await handle_outcomes(ORBITAL, {"match_id": body["query_id"], "candidate_id": "d1", "outcome": "success"})

    assert reply["scoring_context"] == "recorded"
    node = await _node(graph_driver, reply["outcome_id"])
    assert decode_outcome_map(node["dimension_scores"]) == _served(body, "d1")["dimension_scores"]
    assert decode_outcome_map(node["dimension_weights"]) == {}
    assert node["weights_recorded"] is False
    assert (node["source"], node["match_packet_id"]) == ("ceg_recorded_match", row_packet_id)
