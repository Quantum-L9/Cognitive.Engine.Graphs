"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, gates, scoring, arbitration]
owner: engine-team
status: active
--- /L9_META ---

AG-02 / AG-03 evaluation witnesses (A05-A16) on a real Neo4j.

Graph state is written by ``handle_sync`` unless a test is marked
**DIRECT SEEDING (focused evaluation)**: those add an edge the supported sync
path would not write, to probe one evaluation property, and are never
materialization evidence. Expected results come from the producer's oracle
(``utility`` / ``expected_score``), computed before the engine runs.
"""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

from tests.fixtures.action_graph.producer import abstain, expected_score, offer, utility

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["candidate"]["action_id"] for row in rows]


async def _base(world: Any, contexts: dict[str, float | None], tenant: str = "action-proof") -> None:
    await world.sync("accounts", [{"account_id": "acc-1"}, {"account_id": "acc-2"}], tenant=tenant)
    rows = [
        {"context_id": ctx} if value is None else {"context_id": ctx, "value_at_stake": value}
        for ctx, value in contexts.items()
    ]
    await world.sync("commercial-contexts", rows, tenant=tenant)


def _drop_gates(*names: str) -> Any:
    def mutate(raw: dict[str, Any]) -> None:
        raw["gates"] = [g for g in raw["gates"] if g["name"] not in names]

    return mutate


def _original_context_guard(raw: dict[str, Any]) -> None:
    """The CTO pack's original binding: EXISTS gate + ``ctx.context_id = $context_id`` guard only."""
    _drop_gates("context_property")(raw)
    dim = raw["scoring"]["dimensions"][0]
    dim["expression"] = dim["expression"].replace(" AND candidate.context_id = ctx.context_id", "")


def _optional_context(raw: dict[str, Any]) -> None:
    raw["traversal"]["steps"][0]["required"] = False


def _no_arbitration(raw: dict[str, Any]) -> None:
    raw["decision_arbitration"] = {"enabled": False}


# ── AG-01 / AG-02: tenant ownership ────────────────────────────────────────────


async def test_a05_another_tenants_context_and_actions_cannot_satisfy_the_request(world: Any) -> None:
    await _base(world, {"ctx-1": 100.0})
    await _base(world, {"ctx-1": 1000.0}, tenant="action-proof-b")
    mine = offer("acc-1", "ctx-1", dp=0.3, cost=0.0)
    theirs = offer("acc-1", "ctx-1", dp=0.9, cost=0.0)
    await world.sync("actions", [mine])
    await world.sync("actions", [theirs], tenant="action-proof-b")

    rows = await world.match("ctx-1", "acc-1", label="A05 tenant A")
    assert world.last_match["database"] == "action-proof"
    assert _ids(rows) == [mine["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.3, 100.0, 0.0, 0.0)))  # A's ctx, not B's 1000

    rows = await world.match("ctx-1", "acc-1", tenant="action-proof-b", label="A05 tenant B")
    assert world.last_match["database"] == "action-proof-b"
    assert _ids(rows) == [theirs["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.9, 1000.0, 0.0, 0.0)))
    stamped = await world.read("MATCH (n) RETURN DISTINCT n._tenant AS t")
    assert [r["t"] for r in stamped] == ["action-proof"]


# ── AG-02: eligibility ────────────────────────────────────────────────────────


async def test_a06_terms_gate_excludes_unconfirmed_or_missing_terms(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0})
    unconfirmed = offer("acc-1", "ctx-1", dp=0.9, cost=0.0, requires_terms=True, terms_confirmed=False)
    confirmation_missing = offer("acc-1", "ctx-1", dp=0.8, cost=0.0, requires_terms=True)
    confirmed = offer("acc-1", "ctx-1", dp=0.2, cost=0.0, requires_terms=True, terms_confirmed=True)
    no_terms = offer("acc-1", "ctx-1", dp=0.1, cost=0.0, requires_terms=False)
    requirement_missing = offer("acc-1", "ctx-1", dp=0.7, cost=0.0, requires_terms=None)
    await world.sync("actions", [unconfirmed, confirmation_missing, confirmed, no_terms, requirement_missing])
    rows = await world.match("ctx-1", "acc-1", label="A06 terms gate")
    assert _ids(rows) == [confirmed["action_id"], no_terms["action_id"]]
    assert "(candidate.requires_terms = $gate_no_terms_required_value)" in world.last_match["cypher"]
    assert world.last_match["parameters"]["gate_no_terms_required_value"] is False
    assert world.last_match["parameters"]["gate_terms_confirmed_value"] is True


async def test_a07_hard_failing_candidate_cannot_regain_rank_through_score_or_top_n(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0})
    unavailable = offer("acc-1", "ctx-1", dp=1.0, cost=0.0, available=False)  # U = 1000, score 1.0
    availability_unknown = offer("acc-1", "ctx-1", dp=0.95, cost=0.0, available=None)
    modest = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)
    weak = offer("acc-1", "ctx-1", dp=0.05, cost=0.0)
    await world.sync("actions", [unavailable, availability_unknown, modest, weak])
    for top_n in (1, 2, 1000):
        rows = await world.match("ctx-1", "acc-1", top_n=top_n, label=f"A07 top_n={top_n}")
        assert _ids(rows) == [modest["action_id"], weak["action_id"]][:top_n]
    cypher = world.last_match["cypher"]
    assert cypher.index("candidate.available = $gate_available_value") < cypher.index("LIMIT $top_n")


async def test_a08_high_value_decoy_context_cannot_raise_a_requested_context_candidate(world: Any) -> None:
    """DIRECT SEEDING (focused evaluation): extra FOR_CONTEXT edges to a decoy context."""
    await _base(world, {"ctx-1": 10.0, "ctx-9": 1000.0})
    bound = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    foreign = offer("acc-1", "ctx-9", dp=0.5, cost=0.0)
    await world.sync("actions", [bound, foreign])
    await world.seed(
        "MATCH (a:Action {action_id: $bound}), (d:CommercialContext {context_id: 'ctx-9'}) CREATE (a)-[:FOR_CONTEXT]->(d)"
        " WITH 1 AS _ MATCH (f:Action {action_id: $foreign}), (c:CommercialContext {context_id: 'ctx-1'})"
        " CREATE (f)-[:FOR_CONTEXT]->(c)",
        {"bound": bound["action_id"], "foreign": foreign["action_id"]},
    )
    rows = await world.match("ctx-1", "acc-1", label="A08 revised binding")
    assert _ids(rows) == [bound["action_id"]]  # foreign: EXISTS(FOR_CONTEXT->ctx-1) true, still excluded
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.5, 10.0, 0.0, 0.0)))  # not the 1000 decoy

    # Counter-witness: the original fixture's binding (EXISTS + ctx guard only) lets the foreign
    # action borrow the requested context through the extra edge.
    world.serve(mutate_a=_original_context_guard)
    rows = await world.match("ctx-1", "acc-1", label="A08 original binding counter-witness")
    assert set(_ids(rows)) == {bound["action_id"], foreign["action_id"]}


async def test_a09_optional_relationship_keeps_unknowns_and_cannot_bypass_material_gates(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0})
    linked = offer("acc-1", "ctx-1", dp=0.2, cost=0.0)
    unlinked = offer("acc-1", "ctx-1", dp=0.9, cost=0.0)
    await world.sync("actions", [linked])
    # ``unlinked`` declares ctx-1 but its FOR_CONTEXT edge is absent: written before its endpoint existed.
    await world.sync("actions", [{**unlinked, "context_id": "ctx-absent"}])
    await world.seed(
        "MATCH (a:Action {action_id: $id}) SET a.context_id = 'ctx-1'", {"id": unlinked["action_id"]}
    )  # DIRECT SEEDING (focused evaluation): property without its relationship

    world.serve(mutate_a=_optional_context)
    rows = await world.match("ctx-1", "acc-1", label="A09 optional step, gates on")
    assert "OPTIONAL MATCH (candidate:Action)-[:FOR_CONTEXT]->(ctx:CommercialContext)" in world.last_match["cypher"]
    assert _ids(rows) == [linked["action_id"]]

    world.serve(mutate_a=lambda raw: (_optional_context(raw), _drop_gates("correct_context")(raw)))
    rows = await world.match("ctx-1", "acc-1", label="A09 optional step, EXISTS gate removed, hard knownness on")
    assert _ids(rows) == [linked["action_id"]]  # unknown utility fails the hard constraint, never a zero

    world.serve(
        mutate_a=lambda raw: (_optional_context(raw), _drop_gates("correct_context")(raw), _no_arbitration(raw))
    )
    rows = await world.match("ctx-1", "acc-1", label="A09 optional step, no gate, no arbitration")
    by_id = {r["candidate"]["action_id"]: r for r in rows}
    assert by_id[unlinked["action_id"]]["dimension_known"]["expected_utility"] is False
    assert by_id[linked["action_id"]]["dimension_known"]["expected_utility"] is True


async def test_a10_duplicate_paths_give_one_row_from_the_requested_context(world: Any) -> None:
    """DIRECT SEEDING (focused evaluation): parallel duplicate edges the MERGE-based sync never writes."""
    await _base(world, {"ctx-1": 200.0, "ctx-9": 1000.0})
    action = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    await world.sync("actions", [action, abstain("acc-1", "ctx-1")])
    await world.seed(
        "MATCH (a:Action {action_id: $id}), (c:CommercialContext {context_id: 'ctx-1'}),"
        " (d:CommercialContext {context_id: 'ctx-9'}), (t:Account {account_id: 'acc-1'})"
        " CREATE (a)-[:FOR_CONTEXT]->(c), (a)-[:FOR_CONTEXT]->(c), (a)-[:FOR_CONTEXT]->(d), (a)-[:TARGETS]->(t)",
        {"id": action["action_id"]},
    )
    paths = await world.read(
        "MATCH (a:Action {action_id: $id})-[:FOR_CONTEXT]->(c) RETURN count(*) AS n", {"id": action["action_id"]}
    )
    assert paths[0]["n"] == 4
    rows = await world.match("ctx-1", "acc-1", label="A10 duplicate paths")
    assert _ids(rows).count(action["action_id"]) == 1
    assert len(rows) == len(set(_ids(rows))) == 2
    hit = rows[0]
    assert hit["candidate"]["action_id"] == action["action_id"]
    assert hit["score"] == pytest.approx(expected_score(utility(0.5, 200.0, 0.0, 0.0)))
    cypher = world.last_match["cypher"]
    assert "ORDER BY score DESC, dimension_scores.expected_utility DESC" in cypher
    assert "WITH candidate, head(collect(" in cypher


# ── AG-03: utility, unknowns, abstention ──────────────────────────────────────


async def test_a11_one_related_fact_reverses_ranking_with_scalars_fixed(world: Any) -> None:
    await _base(world, {"ctx-1": 100.0})
    bold = offer("acc-1", "ctx-1", dp=0.5, cost=100.0)
    safe = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)
    await world.sync("actions", [bold, safe])
    snapshot = "MATCH (a:Action) RETURN a.action_id AS id, properties(a) AS props ORDER BY id"
    before = await world.read(snapshot)

    rows = await world.match("ctx-1", "acc-1", label="A11 value_at_stake=100")
    assert _ids(rows) == [safe["action_id"], bold["action_id"]]  # U: 10 vs -50
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 1000.0}])
    rows = await world.match("ctx-1", "acc-1", label="A11 value_at_stake=1000")
    assert _ids(rows) == [bold["action_id"], safe["action_id"]]  # U: 400 vs 100
    assert [r["score"] for r in rows] == pytest.approx(
        [expected_score(utility(0.5, 1000.0, 100.0, 0.0)), expected_score(utility(0.1, 1000.0, 0.0, 0.0))]
    )
    assert await world.read(snapshot) == before  # candidates' own scalar inputs unchanged


async def test_a12_observed_zero_is_known_missing_operand_is_unknown(world: Any) -> None:
    await _base(world, {"ctx-zero": 0.0, "ctx-missing": None})
    zero_value = offer("acc-1", "ctx-zero", dp=0.5, cost=10.0)  # U = -10, known
    zero_dp = offer("acc-1", "ctx-zero", dp=0.0, cost=0.0, kind="call")  # U = 0, known
    missing_value = offer("acc-1", "ctx-missing", dp=0.5, cost=10.0)
    await world.sync("actions", [zero_value, zero_dp, missing_value])

    rows = await world.match("ctx-zero", "acc-1", label="A12 known zeros")
    assert _ids(rows) == [zero_dp["action_id"], zero_value["action_id"]]
    assert [r["score"] for r in rows] == pytest.approx([expected_score(0.0), expected_score(-10.0)])
    assert all(r["dimension_known"]["expected_utility"] is True for r in rows)

    assert await world.match("ctx-missing", "acc-1", label="A12 missing operand, hard knownness") == []
    world.serve(mutate_a=_no_arbitration)
    rows = await world.match("ctx-missing", "acc-1", label="A12 missing operand, arbitration off")
    assert _ids(rows) == [missing_value["action_id"]]
    assert rows[0]["dimension_known"]["expected_utility"] is False
    assert rows[0]["score"] == 0.0  # the defaulted value the knownness column distinguishes from a known zero


async def test_a13_invalid_numeric_inputs_never_acquire_a_valid_score(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0, "ctx-big": 5000.0, "ctx-neg": -10.0, "ctx-huge": 1e20})
    out_of_domain_dp = offer("acc-1", "ctx-1", dp=1.5, cost=0.0)
    negative_cost = offer("acc-1", "ctx-1", dp=0.5, cost=-5.0)
    null_dp = offer("acc-1", "ctx-1", dp=None, cost=0.0)
    ceiling = offer("acc-1", "ctx-1", dp=1.0, cost=0.0)  # U = 1000 exactly: valid, score 1.0
    over_range = offer("acc-1", "ctx-big", dp=0.5, cost=0.0)  # U = 2500 > 1000: must not clamp to 1.0
    negative_value = offer("acc-1", "ctx-neg", dp=0.5, cost=0.0)
    # Large operands that cancel to an in-range U = 0: the score is 0.5, the +1000 offset is not rounded away.
    cancelling = offer("acc-1", "ctx-huge", dp=1.0, cost=1e20)
    await world.sync(
        "actions", [out_of_domain_dp, negative_cost, null_dp, ceiling, over_range, negative_value, cancelling]
    )

    rows = await world.match("ctx-1", "acc-1", label="A13 invalid operands")
    assert _ids(rows) == [ceiling["action_id"]]
    assert rows[0]["score"] == pytest.approx(1.0)
    assert await world.match("ctx-big", "acc-1", label="A13 utility above declared range") == []
    assert await world.match("ctx-neg", "acc-1", label="A13 negative value_at_stake") == []
    rows = await world.match("ctx-huge", "acc-1", label="A13 large cancelling operands")
    assert _ids(rows) == [cancelling["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(1.0, 1e20, 1e20, 0.0)))


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
async def test_a13_non_finite_inputs_are_refused_at_sync(world: Any, bad: float) -> None:
    """The typed sync row contract refuses a non-finite float; nothing reaches the graph to be scored."""
    from engine.handlers import SyncRowRejectedError

    await _base(world, {"ctx-1": 1000.0})
    row = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    row["delta_probability"] = bad
    with pytest.raises(SyncRowRejectedError, match=r"delta_probability: expected float, got float \(non-finite\)"):
        await world.sync("actions", [row])
    assert await world.read("MATCH (a:Action) RETURN count(a) AS n") == [{"n": 0}]
    assert await world.match("ctx-1", "acc-1", label=f"A13 non-finite {bad} refused") == []


async def test_a14_abstention_beats_negative_utility_and_zero_ties_follow_identity(world: Any) -> None:
    await _base(world, {"ctx-1": 100.0})
    worse = offer("acc-1", "ctx-1", dp=0.1, cost=50.0)  # U = -40
    bad = offer("acc-1", "ctx-1", dp=0.0, cost=5.0, kind="call")  # U = -5
    hold = abstain("acc-1", "ctx-1")
    await world.sync("actions", [worse, bad, hold])
    rows = await world.match("ctx-1", "acc-1", label="A14 only negative actions")
    assert _ids(rows) == [hold["action_id"], bad["action_id"], worse["action_id"]]
    assert rows[0]["score"] == pytest.approx(0.5)

    # Zero-utility tie (score 0.5 each): the declared identity breaks it, lexicographically.
    late = offer("acc-1", "ctx-1", dp=0.1, cost=10.0, kind="offer")  # "offer|…" > "abstain|…"
    early = offer("acc-1", "ctx-1", dp=0.1, cost=10.0, kind="aaa-nudge")  # "aaa-nudge|…" < "abstain|…"
    await world.sync("actions", [late, early])
    rows = await world.match("ctx-1", "acc-1", label="A14 zero-utility ties")
    assert _ids(rows)[:3] == [early["action_id"], hold["action_id"], late["action_id"]]
    assert [r["score"] for r in rows[:3]] == pytest.approx([0.5, 0.5, 0.5])
    assert "ORDER BY score DESC, candidate.action_id ASC" in world.last_match["cypher"]


async def test_a15_score_order_equals_utility_order_across_the_declared_range(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0})
    cases = {  # dp, cost -> U = dp * 1000 - cost
        "u-1000": (-1.0, 0.0),
        "u-500": (-0.5, 0.0),
        "u-1": (0.0, 1.0),
        "u0": (0.0, 0.0),
        "u1": (0.25, 249.0),
        "u500": (0.5, 0.0),
        "u1000": (1.0, 0.0),
    }
    rows_in = {kind: offer("acc-1", "ctx-1", dp=dp, cost=cost, kind=kind) for kind, (dp, cost) in cases.items()}
    await world.sync("actions", list(rows_in.values()))
    expected = sorted(((utility(dp, 1000.0, cost, 0.0), kind) for kind, (dp, cost) in cases.items()), reverse=True)
    rows = await world.match("ctx-1", "acc-1", label="A15 utility range")
    assert _ids(rows) == [rows_in[kind]["action_id"] for _, kind in expected]
    for row, (u, _) in zip(rows, expected, strict=True):
        assert row["score"] == pytest.approx(expected_score(u), abs=1e-12)
        assert row["dimension_scores"]["expected_utility"] == pytest.approx(expected_score(u), abs=1e-12)


async def test_a16_frozen_inputs_give_identical_distinct_order_regardless_of_insertion(world: Any) -> None:
    contexts = {"ctx-1": 500.0}
    actions = [
        offer("acc-1", "ctx-1", dp=0.4, cost=0.0),  # U = 200
        offer("acc-1", "ctx-1", dp=0.2, cost=0.0, kind="call"),  # U = 100 (tie)
        offer("acc-1", "ctx-1", dp=0.3, cost=50.0, kind="email"),  # U = 100 (tie)
        offer("acc-1", "ctx-1", dp=0.1, cost=0.0, kind="visit"),  # U = 50
        offer("acc-1", "ctx-1", dp=1.0, cost=0.0, kind="gift", available=False),  # ineligible, would top
        abstain("acc-1", "ctx-1"),
    ]
    observed: list[list[str]] = []
    for seed in (1, 2, 3):
        await world.seed("MATCH (n) DETACH DELETE n")  # reset between frozen replays (no state carried)
        order = actions[:]
        random.Random(seed).shuffle(order)
        await _base(world, contexts)
        for row in order:  # one row per batch: insertion order differs per replay
            await world.sync("actions", [row])
        rows = await world.match("ctx-1", "acc-1", top_n=3, label=f"A16 replay seed={seed}")
        observed.append(_ids(rows))
    tie = sorted([actions[1]["action_id"], actions[2]["action_id"]])
    assert observed == [[actions[0]["action_id"], *tie]] * 3
    cypher = world.last_match["cypher"]
    # Eligibility (gates) and hard arbitration precede ORDER BY / LIMIT.
    assert cypher.index("candidate.available = $gate_available_value") < cypher.index("WHERE NOT (")
    assert cypher.index("WHERE NOT (") < cypher.index("ORDER BY") < cypher.index("LIMIT $top_n")
