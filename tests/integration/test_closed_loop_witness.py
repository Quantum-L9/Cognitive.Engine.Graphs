"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, closed-loop, witness, evidence-gaps, outcomes, signal-weights, packet-store, postgres]
owner: engine-team
status: active
--- /L9_META ---

Integration — the cross-step witness of the closed loop, CEG leg (work package 6).

One walk through the whole loop on a real Neo4j and a real PostgreSQL, under the
campaign's qualification flag set (``QUALIFICATION_FLAGS`` in
tests/fixtures/closed_loop.py) and nothing else:

1. ``match`` names a field-level evidence gap for one candidate;
2. ``sync`` stores the missing field (this sync stands in for research by the
   enrichment engine);
3. the next ``match`` no longer names it and the candidate's row carries it;
4. that match's response is stored in the PacketStore the way the chassis stores
   it (``inflate_ingress`` / ``deflate_egress`` / ``persist``), and one
   ``outcomes`` request per served candidate, carrying ids and a result and no
   scores, is written with the scoring context CEG recorded for that match;
5. the outcome handler's own loop recalculates on the last outcome and records
   value-lift candidates, which change nothing by themselves;
6. admin ``apply_weight_proposal`` admits the candidate, and the next ``match``
   applies other weights and ranks differently;
7. the revert restores the applied weights and the ranking exactly.

The pack is ``orbital-logistics`` as shipped (dimensions ``depot_reliability``
0.6 and ``port_capacity`` 0.3) with its feedback loop switched on. 24 depots are
planted so that reliability goes with success and port capacity with failure,
the pattern tests/integration/test_weight_admission.py plants as caller scores.
Here no caller supplies a score: they come from the depots' stored properties,
through the real match and CEG's own record of it.

Requires ``PACKET_STORE_TEST_DSN`` (a superuser DSN for a PostgreSQL 16 server,
see tests/integration/test_packet_store_pg.py) and the Neo4j fixture. Without
the DSN the module is skipped, as the other PacketStore integration tests are.
The test creates a throw-away database, applies the shipped
engine/packet/packet_store.sql, and drops it again.

Not covered here: the tenant on the stored match row is the tenant this test
passes to both ``inflate_ingress`` and ``handle_outcomes``. That the two are
equal for a Gate-routed packet is assumed, not proven by this test.
"""

from __future__ import annotations

import json
import logging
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
from tests.fixtures.closed_loop import (
    NEVER_ON,
    QUALIFICATION_FLAGS,
    RevisionLoader,
    flags,
    learning_spec,
    ranked_rows,
    sync,
)
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, depot

asyncpg = pytest.importorskip("asyncpg")

_ADMIN_DSN = os.getenv("PACKET_STORE_TEST_DSN")
_DDL = (Path(__file__).resolve().parents[2] / "engine" / "packet" / "packet_store.sql").read_text()

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

logger = logging.getLogger(__name__)

_RELIABILITY = "depot_reliability"
_PORTS = "port_capacity"
_SPEC_WEIGHTS = {_RELIABILITY: 0.6, _PORTS: 0.3}
_DEPOTS = 24
_REQUEST = {"query": {"min_ports": 1}, "match_direction": DIRECTION, "top_n": 30}
# The candidate whose reliability is not stored at first.
_UNRATED = "wp6-d7"
_OUTCOME_NODE = """
MATCH (o:DockingResult {outcome_id: $outcome_id})
OPTIONAL MATCH (c:OrbitalDepot)-[:RESULTED_IN]->(o)
RETURN o.dimension_scores AS dimension_scores, o.dimension_weights AS dimension_weights,
       o.active_dimensions AS active_dimensions, o.candidate_count AS candidate_count,
       o.match_id AS match_id, o.evaluation_id AS evaluation_id, o.spec_digest AS spec_digest,
       o.scoring_context_source AS source, o.scoring_context_weights_recorded AS weights_recorded,
       o.scoring_context_candidate_rank AS candidate_rank, o.scoring_context_match_packet_id AS match_packet_id,
       c.depot_id AS linked_depot
"""


def _planted(i: int) -> tuple[str, dict[str, Any]]:
    """Depot ``i`` of 24 and its outcome: 12 wins; reliable on a win (one pair excepted), roomy on a failure (three)."""
    outcome = "success" if i % 2 else "failure"
    reliable = (outcome == "success") != (i <= 2)
    roomy = (outcome == "failure") != (i <= 6)
    row = depot(
        f"wp6-d{i}",
        reliability=0.9 - i / 1000 if reliable else 0.1 + i / 1000,
        docking_ports=600 + 10 * i if roomy else 2,
    )
    return outcome, row


_OUTCOMES = {row["depot_id"]: outcome for outcome, row in map(_planted, range(1, _DEPOTS + 1))}
_ROWS = {row["depot_id"]: row for _, row in map(_planted, range(1, _DEPOTS + 1))}


@pytest.fixture
async def packet_db() -> AsyncIterator[str]:
    """A fresh database with packet_store.sql applied; yields its owner DSN and drops it afterwards."""
    assert _ADMIN_DSN is not None
    name = f"ceg_wp6_witness_{uuid.uuid4().hex[:12]}"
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
async def wired(graph_driver: Any, domain_loader: Any, domain_spec: Any, domain_database: Any, clean_db: Any) -> Any:
    """The handlers over the pack as shipped with its feedback loop on, on an empty tenant graph."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    spec = learning_spec(domain_spec, min_outcomes=_DEPOTS)
    get_state().reset()
    init_dependencies(graph_driver, RevisionLoader(domain_loader, spec))
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=ORBITAL)
    yield spec
    get_state().reset()


@pytest.fixture
async def loop(wired: Any, packet_db: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[ps_mod.PacketStore]:
    """The qualification flags, and the module's own store singleton pointed at the test database."""
    # The store reads its switch once, at import: the module constant is set beside the setting.
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", True)
    manager = ps_mod._PoolManager()
    monkeypatch.setattr(ps_mod, "_pool_manager", manager)
    pool = {"packet_store_dsn": packet_db, "packet_store_pool_min": 1, "packet_store_pool_max": 2}
    with flags({**QUALIFICATION_FLAGS, **pool}):
        assert not any(getattr(settings, name) for name in NEVER_ON)
        assert settings.outcome_schema_unified, "dimension_scores is written only by the unified outcome schema"
        try:
            yield ps_mod.get_packet_store()
        finally:
            await manager.close()


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return await handle_match(ORBITAL, dict(_REQUEST))


async def _stored(store: ps_mod.PacketStore, body: dict[str, Any]) -> str:
    """Store a match response the way the chassis does; returns the packet_store row id."""
    request = inflate_ingress(
        action="match", payload=dict(_REQUEST), tenant=ORBITAL, trace_id=f"tr-{uuid.uuid4().hex[:8]}"
    )
    response = deflate_egress(
        request=request,
        engine_data=body,
        status="success",
        processing_ms=1.0,
        engine_version="1.1.0",
        responding_node="graph-engine",
    )
    await store.persist(request, response)
    return str(response.header.packet_id)


async def _admin(**payload: Any) -> dict[str, Any]:
    from engine.handlers import handle_admin

    return await handle_admin(ORBITAL, {"subaction": "apply_weight_proposal", **payload})


def _row(response: dict[str, Any], depot_id: str) -> dict[str, Any]:
    (row,) = [row for row in response["candidates"] if row["candidate"]["depot_id"] == depot_id]
    return row


def _order(response: dict[str, Any]) -> list[tuple[str, float]]:
    return [(row["candidate"]["depot_id"], row["score"]) for row in ranked_rows(response)]


async def _node(graph_driver: Any, outcome_id: str) -> dict[str, Any]:
    (row,) = await graph_driver.execute_query(
        cypher=_OUTCOME_NODE, parameters={"outcome_id": outcome_id}, database=ORBITAL
    )
    return dict(row)


async def _candidates(graph_driver: Any) -> dict[str, dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (c:DimensionWeightChange {tenant: $tenant}) WHERE c.change_kind IS NULL RETURN properties(c) AS record",
        parameters={"tenant": ORBITAL},
        database=ORBITAL,
    )
    return {row["record"]["dimension"]: dict(row["record"]) for row in rows}


async def _stored_weights(graph_driver: Any) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        "MATCH (dw:DimensionWeight {tenant: $tenant}) RETURN dw.dimension AS dimension, dw.weight AS weight",
        parameters={"tenant": ORBITAL},
        database=ORBITAL,
    )
    return {row["dimension"]: row["weight"] for row in rows}


async def _outcome_jsonb(dsn: str, packet_id: str) -> dict[str, Any] | None:
    conn = await asyncpg.connect(dsn)
    try:
        raw = await conn.fetchval("SELECT outcome_jsonb FROM packet_store WHERE packet_id = $1::uuid", packet_id)
    finally:
        await conn.close()
    return None if raw is None else json.loads(raw)


async def _gap_is_named_filled_and_gone() -> dict[str, Any]:
    """Steps 1 to 3; returns the match response after the field was stored."""
    # Every depot is stored through the sync handler; one arrives without its reliability.
    rows = [
        {k: v for k, v in row.items() if not (row["depot_id"] == _UNRATED and k == "reliability")}
        for row in _ROWS.values()
    ]
    assert await sync("orbital-depots", rows) == _DEPOTS

    # 1. The match names the gap: the stored field behind the missing dimension, for that row only.
    first = await _match()
    assert first["scoring_meta"]["weights_used"] == pytest.approx(_SPEC_WEIGHTS)
    assert first["query_evidence_gaps"] == []
    assert len(ranked_rows(first)) == first["total_candidates"] == _DEPOTS
    gaps = {row["candidate"]["depot_id"]: row["evidence_gaps"] for row in first["candidates"]}
    assert {depot_id for depot_id, named in gaps.items() if named} == {_UNRATED}
    assert gaps[_UNRATED] == [
        {
            "field": "reliability",
            "owner": "candidate",
            "node_label": "OrbitalDepot",
            "source": "dimension",
            "source_ids": [_RELIABILITY],
            "gate_critical": False,
            "priority_score": pytest.approx(40.0),  # the applied weight 0.6: 0.6 * 50 + 10
            "researchable": True,
        }
    ]
    unrated = _row(first, _UNRATED)
    assert unrated["missing_evidence"] == [_RELIABILITY]
    assert unrated["dimension_known"][_RELIABILITY] is False
    assert unrated["dimension_scores"][_RELIABILITY] == 0.0
    assert "reliability" not in unrated["candidate"]

    # 2. The named field is stored through the sync handler (in place of EIE's research).
    truth = _ROWS[_UNRATED]["reliability"]
    assert await sync("orbital-depots", [{"depot_id": _UNRATED, "reliability": truth}]) == 1

    # 3. The next match names nothing, and the row carries the value.
    second = await _match()
    assert [row["evidence_gaps"] for row in second["candidates"]] == [[]] * _DEPOTS
    rated = _row(second, _UNRATED)
    assert rated["missing_evidence"] == []
    assert rated["dimension_known"][_RELIABILITY] is True
    assert rated["dimension_scores"][_RELIABILITY] == pytest.approx(truth)
    assert rated["candidate"]["reliability"] == pytest.approx(truth)
    assert rated["score"] == pytest.approx(unrated["score"] + 0.6 * truth)
    assert rated["rank"] < unrated["rank"]
    # Nothing else moved: every other row scores what it scored before.
    assert {k: v for k, v in _order(second) if k != _UNRATED} == {k: v for k, v in _order(first) if k != _UNRATED}
    return second


async def _outcomes_take_the_recorded_context(
    graph_driver: Any, body: dict[str, Any], row_packet_id: str
) -> dict[str, Any]:
    """Steps 4 and 5; returns the last outcome reply."""
    from engine.handlers import handle_outcomes

    reply: dict[str, Any] = {}
    for position, (depot_id, outcome) in enumerate(_OUTCOMES.items(), start=1):
        # What a consumer sends: the match, the candidate, the result, the evaluation it answers. No scores.
        reply = await handle_outcomes(
            ORBITAL,
            {
                "match_id": body["match_id"],
                "candidate_id": depot_id,
                "outcome": outcome,
                "outcome_id": f"wp6-out-{depot_id}",
                "evaluation_id": body["evaluation"]["evaluation_id"],
                "spec_digest": body["evaluation"]["spec_digest"],
            },
        )
        assert reply["status"] == "recorded"
        assert reply["scoring_context"] == "recorded", depot_id
        served = _row(body, depot_id)
        node = await _node(graph_driver, reply["outcome_id"])
        assert decode_outcome_map(node["dimension_scores"]) == served["dimension_scores"]
        assert decode_outcome_map(node["dimension_weights"]) == body["scoring_meta"]["weights_used"]
        assert node["active_dimensions"] == sorted([_PORTS, _RELIABILITY])
        assert node["candidate_count"] == _DEPOTS
        assert node["match_id"] == body["match_id"]
        assert (node["evaluation_id"], node["spec_digest"]) == (
            body["evaluation"]["evaluation_id"],
            body["evaluation"]["spec_digest"],
        )
        assert (node["source"], node["weights_recorded"]) == ("ceg_recorded_match", True)
        assert node["candidate_rank"] == served["rank"]
        assert node["match_packet_id"] == row_packet_id
        assert node["linked_depot"] == depot_id
        # 5. The handler's own loop recalculates once, on the last outcome, and applies nothing.
        assert reply["feedback"]["weights_recalculated"] is (position == _DEPOTS), position
        assert reply["feedback"]["weights_applied"] is False
    return reply


async def test_the_loop_from_a_named_gap_to_an_admitted_and_reverted_weight(
    loop: ps_mod.PacketStore, wired: Any, graph_driver: Any, packet_db: str
) -> None:
    body = await _gap_is_named_filled_and_gone()

    # 4. The response is stored as the chassis stores it; outcomes then cite it by match_id alone.
    assert body["match_id"] == body["query_id"]
    row_packet_id = await _stored(loop, body)
    last = await _outcomes_take_the_recorded_context(graph_driver, body, row_packet_id)
    # The scores an outcome was written with are the stored properties the match read.
    filled = await _node(graph_driver, f"wp6-out-{_UNRATED}")
    assert decode_outcome_map(filled["dimension_scores"])[_RELIABILITY] == pytest.approx(_ROWS[_UNRATED]["reliability"])
    # The PacketStore row of the match links the most recent outcome written for it.
    linked = await _outcome_jsonb(packet_db, row_packet_id)
    assert linked is not None
    assert linked["outcome_id"] == last["outcome_id"]

    # 5. The recalculation recorded one value-lift candidate per dimension, and moved nothing.
    candidates = await _candidates(graph_driver)
    assert {name: (c["evidence_status"], c["applied"]) for name, c in candidates.items()} == {
        _RELIABILITY: ("value_lift", False),
        _PORTS: ("value_lift", False),
    }
    for record in candidates.values():
        assert record["method"] == "value_lift/agresti_coull/v1"
        assert (record["outcome_count"], record["win_count"]) == (_DEPOTS, _DEPOTS // 2)
    (recalculation_id,) = {record["recalculation_id"] for record in candidates.values()}
    learned = {name: record["new_weight"] for name, record in candidates.items()}
    # Multipliers, both clear of the penalty branch: reliability up, port capacity down.
    assert learned[_RELIABILITY] > 1.0 > learned[_PORTS] > wired.feedbackloop.signal_weights.penalty_threshold
    assert await _stored_weights(graph_driver) == {}
    before = await _match()
    assert before["scoring_meta"]["weights_used"] == body["scoring_meta"]["weights_used"]
    assert _order(before) == _order(body)

    # 6. Admission: the next match applies the learned multipliers, rescaled to the pre-learning sum (C-22).
    admitted = await _admin(recalculation_id=recalculation_id, approver="ops lead", reason="reviewed the lift")
    assert (admitted["status"], admitted["persisted"]) == ("weights_admitted", True)
    assert await _stored_weights(graph_driver) == {name: pytest.approx(weight) for name, weight in learned.items()}
    after = await _match()
    raw = {name: _SPEC_WEIGHTS[name] * learned[name] for name in _SPEC_WEIGHTS}
    scale = sum(_SPEC_WEIGHTS.values()) / sum(raw.values())
    used = after["scoring_meta"]["weights_used"]
    assert used == {name: pytest.approx(value * scale) for name, value in raw.items()}
    assert used[_RELIABILITY] > _SPEC_WEIGHTS[_RELIABILITY]
    assert used[_PORTS] < _SPEC_WEIGHTS[_PORTS]
    assert [depot_id for depot_id, _ in _order(after)] != [depot_id for depot_id, _ in _order(before)]

    # 7. Revert: the applied weights and the ranking are restored exactly.
    reverted = await _admin(revert_recalculation_id=recalculation_id, approver="ops lead", reason="rollback")
    assert reverted["status"] == "weights_reverted"
    assert await _stored_weights(graph_driver) == {_RELIABILITY: None, _PORTS: None}
    restored = await _match()
    assert restored["scoring_meta"]["weights_used"] == before["scoring_meta"]["weights_used"]
    assert _order(restored) == _order(before)

    # Shown with --log-cli-level=INFO: the numbers the campaign report quotes.
    logger.info("WP6 witness learned multipliers %s", learned)
    logger.info("WP6 witness before   weights=%s top3=%s", before["scoring_meta"]["weights_used"], _order(before)[:3])
    logger.info("WP6 witness admitted weights=%s top3=%s", used, _order(after)[:3])
    logger.info(
        "WP6 witness reverted weights=%s top3=%s", restored["scoring_meta"]["weights_used"], _order(restored)[:3]
    )
