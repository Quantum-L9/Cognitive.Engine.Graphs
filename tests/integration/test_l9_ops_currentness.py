"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, currentness, fact-status, withdrawal, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

Currentness of the ``l9-ops`` facts on a real graph: confirmed, unconfirmed and retired in one answer, what may
retire a fact and what may not, return, order, replay and interruption. Every packet is synthetic and passes through
the real lowering (``--reconcile``), the real ``sync`` action and the real ``match`` action, with the flags on that
this needs. Lane spec: docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.match_response_contract import schema_messages
from tests.integration.test_l9_ops_second_load import _deployed_pack
from tests.integration.test_l9_ops_topology_sync import TENANT, driver  # noqa: F401
from tests.unit.test_lower_topology_packets import (
    ALPHA,
    BETA,
    CAP_CMD,
    CAP_ROUTE,
    CAP_UNRECORDED,
    _rows,
    write_index,
)
from tests.unit.test_reconcile_topology_packets import FULL, V1, coverage, family, packet, run
from tools import lower_topology_packets as lowering

pytestmark = pytest.mark.integration

GAMMA = "repo:synthetic-org/gamma"
FLAGS = (
    "relationship_withdrawal_enabled",
    "withdrawn_edges_excluded_enabled",
    "sync_stale_row_guard_enabled",
    "match_fact_status_enabled",
)
CHANGED = {"created", "version_advanced", "reinstated", "withdrawn"}
Load = dict[str, dict[str, Any]]


@pytest.fixture
def graph(driver: Any, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: F811
    from engine.config.settings import settings

    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, True)
    return driver


async def _send(*payloads: dict[str, Any]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    return [await handle_sync(TENANT, payload) for payload in payloads]


async def _apply(result: lowering.Reconciliation) -> list[dict[str, Any]]:
    return await _send(*result.batches, *result.withdrawals)


def _lower(
    root: Path, day: int, load: Load, previous: lowering.Reconciliation | None = None, *, complete: bool = True
) -> lowering.Reconciliation:
    where = root / f"{day}-{len(list(root.iterdir()))}"
    where.mkdir(parents=True)
    entries = [packet(where, name, day=day, **options) for name, options in load.items()]
    return run(where, entries, previous, complete=complete)


async def _match(direction: str = "capability_providers", **query: str) -> dict[str, Any]:
    from engine.handlers import handle_match

    query = query or {"capability_kind": "command"}
    answer = await handle_match(TENANT, {"query": query, "match_direction": direction, "top_n": 50})
    # The response contract names every key; what it still misses is the envelope, sent on request only.
    assert all(
        m.endswith("is a required property") for m in schema_messages(json.loads(json.dumps(answer, default=str)))
    )
    return answer


def _states(answer: dict[str, Any]) -> dict[str, str]:
    """Repository -> status, over the ranking and the retired list; each repository in one of them only."""
    rows = [*answer["candidates"], *answer["retired_candidates"]["rows"]]
    states = {row["candidate"]["repository_id"]: row["fact_status"]["status"] for row in rows}
    assert len(states) == len(rows)
    assert {r["fact_status"]["status"] for r in answer["candidates"]} <= {"confirmed", "unconfirmed"}
    assert {r["fact_status"]["status"] for r in answer["retired_candidates"]["rows"]} <= {"retired"}
    assert "fact_status_gaps" not in answer
    best = ("confirmed", "unconfirmed", "retired")
    for status in (row["fact_status"] for row in rows):  # contract v1: no row contradicts its whole list
        assert not status["truncated"]
        assert status["status"] == min((f["status"] for f in status["facts"]), key=best.index)
        assert all(("withdrawn" in f) == (f["status"] == "retired") for f in status["facts"])
    return states


async def _stored(graph: Any) -> dict[str, Any]:
    """The whole tenant graph by content. ``_withdrawn_at`` is the clock of the write, not content."""
    nodes = await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n)[0] AS l, properties(n) AS p", parameters={}, database=TENANT
    )
    edges = await graph.execute_query(
        cypher="MATCH ()-[r]->() RETURN type(r) AS t, properties(r) AS p", parameters={}, database=TENANT
    )
    out = {f"{n['l']}|{n['p'].get('repository_id')}|{n['p'].get('capability_id')}|{n['p'].get('reference_id')}": n["p"] for n in nodes}  # fmt: skip
    assert len(out) == len(nodes)
    return out | {e["p"]["evidence_ref"]: {k: v for k, v in e["p"].items() if k != "_withdrawn_at"} for e in edges}


async def _empty(graph: Any) -> None:
    await graph.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


async def _three_states(tmp_path: Path) -> lowering.Reconciliation:
    """alpha still states its command, beta's newest packet cannot say, gamma's shows that its command ended."""
    before = _lower(tmp_path, 10, {r: {"provides": [CAP_CMD, CAP_UNRECORDED]} for r in (ALPHA, BETA, GAMMA)})
    after = _lower(
        tmp_path,
        11,
        {
            ALPHA: {"provides": [CAP_CMD]},
            BETA: {"provides": [CAP_UNRECORDED], "version": "1.3.0"},
            GAMMA: {"provides": [CAP_UNRECORDED]},
        },
        before,
    )
    await _apply(before)
    await _apply(after)
    return after


# ── 1. Three states in one answer, beside the score ──────────────────────────


async def test_one_answer_tells_the_three_states_apart_and_the_score_holds_none(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    after = await _three_states(tmp_path)
    answer = await _match()
    assert _states(answer) == {ALPHA: "confirmed", BETA: "unconfirmed", GAMMA: "retired"}
    (gone,) = answer["retired_candidates"]["rows"]
    (fact,) = gone["fact_status"]["facts"]
    assert (fact["type"], fact["object"]) == ("PROVIDES", {"label": "Capability", "id": CAP_CMD})
    (retired,) = [o for o in after.outcomes if o["outcome"] == "retired" and o["from_id"] == GAMMA]
    assert fact["withdrawn"]["version"] == retired["observation"]["evidence_version"]  # the observation it rests on
    assert fact["withdrawn"]["reason"] == "source_invalidated"

    for row in answer["candidates"]:
        assert set(row["dimension_scores"]) == {"capability_breadth", "observed_dependents"}
        row.pop("fact_status")
    monkeypatch.setattr(settings, "match_fact_status_enabled", False)
    silent = await _match()
    assert "retired_candidates" not in silent
    assert silent["candidates"] == answer["candidates"]  # same rows, order, scores and dimensions


async def test_a_reference_has_the_same_three_states(graph: Any, tmp_path: Path) -> None:
    beta: Load = {BETA: {"provides": []}}
    before = _lower(tmp_path, 10, {ALPHA: {"provides": [], "refers_to_beta_at": (3, 9)}, GAMMA: {"provides": [], "refers_to_beta_at": (5,)}} | beta)  # fmt: skip
    after = _lower(tmp_path, 11, {ALPHA: {"provides": [], "refers_to_beta_at": (3,)}, GAMMA: {"provides": [], "version": "1.3.0"}} | beta, before)  # fmt: skip
    await _apply(before)
    await _apply(after)
    answer = await _match("repository_references", repository_id=BETA)
    found = {
        (r["candidate"]["declaring_repository_id"], r["candidate"]["source_line"]): (
            r["fact_status"]["status"],
            r["score"],
        )
        for r in answer["candidates"]
    }
    assert found == {(ALPHA, 3): ("confirmed", 0.4), (GAMMA, 5): ("unconfirmed", 0.4)}  # no score says which
    (ended,) = answer["retired_candidates"]["rows"]
    second = max(_rows(before.batches, "references"), key=lambda r: r["source_line"])
    assert ended["candidate"] == {"reference_id": second["reference_id"]}
    assert ended["fact_status"]["status"] == "retired"
    named = {f["type"]: f["object"]["id"] for f in ended["fact_status"]["facts"]}
    assert named == {"DECLARED_IN": ALPHA, "REFERS_TO": BETA}  # whose reference it was, and to what


# ── 2. and 3. What retires and what does not ─────────────────────────────────


async def test_no_unqualified_omission_retires_and_the_repository_is_still_answered(graph: Any, tmp_path: Path) -> None:
    def record(name: str, *families: dict[str, Any], **extra: Any) -> dict[str, Any]:
        return {"record": coverage(name, *families, **extra)}

    cases: dict[str, Any] = {
        "older-packet": lambda _: {"version": "1.3.0"},
        "partial": lambda n: record(n, family("manifest", "partial"), family("route")),
        "not-consulted": lambda n: record(n, family("manifest", "not_consulted"), family("route")),
        "policy": lambda n: record(n, family("manifest", excluded=None), policy=V1),
        "exclusion-policy": lambda n: record(n, exclusion_policy="l9.secret-path-policy/v2@2.0.0"),
        "exclusions-grew": lambda n: record(n, family("manifest", excluded=1), family("route")),
        "family-unknown": lambda n: record(n, family("route")),
    }
    names = {f"repo:synthetic-org/{case}": options for case, options in cases.items()}
    before = _lower(tmp_path, 10, {n: {"provides": [CAP_CMD, CAP_ROUTE]} for n in names})
    after = _lower(tmp_path, 11, {n: {"provides": []} | options(n) for n, options in names.items()}, before)
    await _apply(before)
    await _apply(after)
    answer = await _match()
    assert _states(answer) == dict.fromkeys(names, "unconfirmed")
    for row in answer["candidates"]:  # nothing confirmed and no dependents: known by name, not dropped, not a zero
        assert row["eligible"]
        assert row["dimension_known"] == {"capability_breadth": False, "observed_dependents": False}
    # The route is another family's fact: where its family was read in full it is retired, the command never is.
    marked = {p["_object_ref"] for p in (await _stored(graph)).values() if p.get("_withdrawn")}
    assert marked == {CAP_ROUTE}


async def test_a_qualified_omission_retires_that_fact_only_and_keeps_its_history(graph: Any, tmp_path: Path) -> None:
    before = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE]}})
    after = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD]}}, before)
    await _apply(before)
    first = await _stored(graph)
    await _apply(after)
    assert _states(await _match(capability_kind="http-route")) == {ALPHA: "retired"}
    assert _states(await _match()) == {ALPHA: "confirmed"}
    stored = await _stored(graph)
    (route,) = [r for r in _rows(before.batches, "provides") if r["to_id"] == CAP_ROUTE]
    history = stored[route["evidence_ref"]]
    assert history["_withdrawn_version"] == lowering._seconds("2026-12-11T00:00:00Z")
    kept = {k: v for k, v in history.items() if not k.startswith("_withdrawn") and k != "evidence_version"}
    assert kept == {k: v for k, v in first[route["evidence_ref"]].items() if k != "evidence_version"}


# ── 4. A fact that returns ───────────────────────────────────────────────────


@pytest.mark.parametrize("seed", ["later-packet", "10"], ids=["a-new-packet", "the-first-packet-again"])
async def test_a_fact_that_returns_is_confirmed_again(graph: Any, tmp_path: Path, seed: str) -> None:
    both = {"provides": [CAP_CMD, CAP_ROUTE]}
    first = _lower(tmp_path, 10, {ALPHA: both})
    second = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD]}}, first)
    third = _lower(tmp_path, 12, {ALPHA: both | {"seed": seed}}, second)
    for result in (first, second, third):
        await _apply(result)
    answer = await _match(capability_kind="http-route")
    assert _states(answer) == {ALPHA: "confirmed"}
    (fact,) = answer["candidates"][0]["fact_status"]["facts"]
    assert fact["object"]["id"] == CAP_ROUTE  # the same (type, from, to)
    live = [e for e in (await _stored(graph)).values() if e.get("_object_ref") == CAP_ROUTE and not e.get("_withdrawn")]
    assert len(live) == 1


# ── 5. Order and replay ──────────────────────────────────────────────────────


async def test_an_older_run_sent_late_and_the_same_run_sent_again_change_nothing(graph: Any, tmp_path: Path) -> None:
    before = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE], "refers_to_beta_at": (3, 9)}, BETA: {"provides": []}})  # fmt: skip
    # beta's route goes unconfirmed: a late row must not make the packet that stated it current again.
    after = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD], "refers_to_beta_at": (3,)}, BETA: {"provides": []}}, before)  # fmt: skip
    await _apply(before)
    await _apply(after)
    settled = await _stored(graph)
    for result in (after, before, after):
        acks = await _apply(result)
        assert await _stored(graph) == settled
        changed = [r for a in acks for r in a.get("relationship_rows", []) if r["outcome"] in CHANGED]
        assert changed == []
        if result is before:
            # Refused as stale, and reported so. (A capability only the old run stated is an equal replay.)
            nodes = [a for a in acks if a["entity_type"] == "repositories"]
            assert [(a["synced_count"], a["stale_count"]) for a in nodes] == [(0, 2), (0, 2)]


async def test_without_the_guard_a_late_row_would_make_an_old_packet_current(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Why the guard exists: the withdrawals are safe without it, a fact that stayed unconfirmed is not."""
    from engine.config.settings import settings

    before = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD]}})
    after = _lower(tmp_path, 11, {ALPHA: {"provides": [], "version": "1.3.0"}}, before)
    await _apply(before)
    await _apply(after)
    await _apply(before)
    assert _states(await _match()) == {ALPHA: "unconfirmed"}
    monkeypatch.setattr(settings, "sync_stale_row_guard_enabled", False)
    await _apply(before)
    assert _states(await _match()) == {ALPHA: "confirmed"}


# ── 6. A run that stops ──────────────────────────────────────────────────────


async def test_a_run_that_stops_after_any_batch_leaves_no_wrong_state_and_the_next_repairs_it(
    graph: Any, tmp_path: Path
) -> None:
    beta: Load = {BETA: {"provides": []}}
    first = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE], "refers_to_beta_at": (3, 9)}} | beta)
    second = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD, CAP_UNRECORDED], "refers_to_beta_at": (3,)}} | beta, first)  # fmt: skip
    third = _lower(tmp_path, 12, {ALPHA: {"provides": [CAP_CMD, CAP_UNRECORDED], "refers_to_beta_at": (3,)}} | beta, second, complete=False)  # fmt: skip
    steps = [*second.batches, *second.withdrawals]
    current = len(second.batches)  # the last batch makes the new packet the current one
    kinds = {"command": CAP_CMD, "http-route": CAP_ROUTE, "library-export": CAP_UNRECORDED}
    finals: list[Any] = []
    for stop in range(len(steps) + 1):
        await _empty(graph)
        await _apply(first)
        await _send(*steps[:stop])
        seen = {kind: _states(await _match(capability_kind=kind)).get(ALPHA) for kind in kinds}
        ended = {r["to_id"] for p in steps[current:stop] if p["entity_type"] == "provides" for r in p["batch"]}
        if stop < current:  # still the old packet: what it states is confirmed, what only the new one states is not
            assert (seen["command"], seen["http-route"]) == ("confirmed", "confirmed"), stop
            assert seen["library-export"] in (None, "unconfirmed"), stop
        else:
            assert (seen["command"], seen["library-export"]) == ("confirmed", "confirmed"), stop
            assert seen["http-route"] == ("retired" if CAP_ROUTE in ended else "unconfirmed"), stop
        lines = await _match("repository_references", repository_id=BETA)
        by_line = {r["candidate"]["source_line"]: r["fact_status"]["status"] for r in lines["candidates"]}
        assert by_line[3] == "confirmed", stop
        gone = [r["fact_status"]["status"] for r in lines["retired_candidates"]["rows"]]
        assert [s for s in (by_line.get(9), *gone) if s] in (["confirmed"], ["unconfirmed"], ["retired"]), stop
        # The same run again, then the next one; or the next one alone, lowered against the run that stopped.
        await _apply(second)
        repaired = await _stored(graph)
        await _apply(third)
        finals.append((repaired, await _stored(graph)))
    assert all(final == finals[-1] for final in finals)


@pytest.mark.parametrize("first_edge", ["reference-declared-in", "reference-to"])
async def test_a_stop_between_the_two_edges_of_a_reference_never_loses_it(
    graph: Any, tmp_path: Path, first_edge: str
) -> None:
    """Both ways and in both orders: a reference is ranked or named retired, and confirmed only on both edges."""
    beta: Load = {BETA: {"provides": []}}
    stated: Load = {ALPHA: {"provides": [], "refers_to_beta_at": (3,), "seed": "same"}} | beta
    first = _lower(tmp_path, 10, stated)
    second = _lower(tmp_path, 11, {ALPHA: {"provides": []}} | beta, first)
    third = _lower(tmp_path, 12, stated, second)  # the first packet again: both edges are reinstated
    (reference,) = _rows(first.batches, "references")

    async def state() -> str | None:
        answer = await _match("repository_references", repository_id=BETA)
        assert "fact_status_gaps" not in answer
        rows = [*answer["candidates"], *answer["retired_candidates"]["rows"]]
        assert [r["candidate"]["reference_id"] for r in rows] == [reference["reference_id"]]
        assert (rows[0]["fact_status"]["status"] == "retired") == (not answer["candidates"])
        assert len({f["status"] for f in rows[0]["fact_status"]["facts"]}) == 1
        return str(rows[0]["fact_status"]["status"])

    def ordered(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
        edges = [p for p in payloads if p["entity_type"] in ("reference-declared-in", "reference-to")]
        return sorted(edges, key=lambda p: p["entity_type"] != first_edge)

    await _apply(first)
    assert await state() == "confirmed"
    await _send(*second.batches)
    assert await state() == "unconfirmed"
    for payload in ordered(second.withdrawals):
        await _send(payload)
        assert await state() == "retired"
    await _send(*(p for p in third.batches if p["entity_type"] in ("repositories", "references")))
    assert await state() == "retired"  # its packet is current again, its edges are not back yet
    one, other = ordered(third.batches)
    await _send(one)
    assert await state() == "retired"
    await _send(other)
    assert await state() == "confirmed"


async def test_the_next_run_alone_settles_what_a_stopped_run_left(graph: Any, tmp_path: Path) -> None:
    """Also when it stopped between the two withdrawals of a reference."""
    beta: Load = {BETA: {"provides": []}}
    first = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE], "refers_to_beta_at": (3,)}} | beta)
    second = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD]}} | beta, first)
    third = _lower(tmp_path, 12, {ALPHA: {"provides": [CAP_CMD]}} | beta, second, complete=False)
    steps = [*second.batches, *second.withdrawals]
    ends = [p["entity_type"] for p in second.withdrawals]
    between = len(second.batches) + ends.index("reference-declared-in") + 1
    assert steps[between]["entity_type"] == "reference-to"
    finals = []
    for stop in (0, 3, len(second.batches), between, len(steps)):
        await _empty(graph)
        await _apply(first)
        await _send(*steps[:stop])
        await _apply(third)
        assert _states(await _match(capability_kind="http-route")) == {ALPHA: "retired"}
        assert _states(await _match()) == {ALPHA: "confirmed"}
        lines = await _match("repository_references", repository_id=BETA)
        assert (lines["candidates"], len(lines["retired_candidates"]["rows"])) == ([], 1)
        finals.append({k: v.get("_withdrawn") for k, v in (await _stored(graph)).items() if k.startswith("topology:")})
    # A stop before an edge was sent leaves that edge out; every edge of the first packet ends withdrawn either way.
    old = [k for k, withdrawn in finals[0].items() if withdrawn]
    assert all(final[k] for final in finals for k in old)


# ── The accepted vector is kept outside the graph ────────────────────────────


async def test_a_missing_older_or_foreign_vector_only_ever_retires_less(graph: Any, tmp_path: Path) -> None:
    both = {"provides": [CAP_CMD, CAP_ROUTE]}
    more = {"record": coverage(ALPHA, family("route", excluded=3), *FULL)}
    first = _lower(tmp_path, 10, {ALPHA: both | more})  # three files excluded
    second = _lower(tmp_path, 11, {ALPHA: both}, first)  # none: the route is still there
    newest: Load = {ALPHA: {"provides": [CAP_CMD], "record": coverage(ALPHA, family("route", excluded=2), *FULL)}}
    foreign = _lower(tmp_path, 10, {GAMMA: both})
    # The right vector: two excluded files are more than when the route was last present, so nothing is shown.
    for name, vector in {"right": second, "missing": None, "older": first, "foreign": foreign}.items():
        await _empty(graph)
        await _apply(first)
        await _apply(second)
        await _apply(_lower(tmp_path, 12, newest, vector))
        # The older vector knows three excluded files and withdraws its own packet's edge. The later sighting keeps
        # its edge, so the fact stays.
        assert _states(await _match(capability_kind="http-route")) == {ALPHA: "unconfirmed"}, name
        assert _states(await _match()) == {ALPHA: "confirmed"}, name


async def test_a_graph_loaded_before_this_change_is_taken_over_without_losing_anything(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today's rows carry no version and today's packets no coverage: the first run confirms and supersedes only."""
    from engine.config.settings import settings

    where = tmp_path / "today"
    entries = [packet(where, ALPHA, [CAP_CMD, CAP_ROUTE], 10, version="1.3.0")]
    today = lowering.lower(lowering.read_index(write_index(where, entries), where))[0]
    with monkeypatch.context() as patch:
        for flag in FLAGS:
            patch.setattr(settings, flag, False)
        await _send(*today)
    assert _states(await _match(capability_kind="http-route")) == {ALPHA: "confirmed"}  # readable before any new load
    vector = lowering.Reconciliation([], [], lowering.accepted_from_batches(today))
    first = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD]}}, vector)
    await _apply(first)
    assert _states(await _match()) == {ALPHA: "confirmed"}
    assert _states(await _match(capability_kind="http-route")) == {ALPHA: "unconfirmed"}  # its family was never stated
    second = _lower(tmp_path, 12, {ALPHA: {"provides": []}}, first)
    await _apply(second)
    assert _states(await _match()) == {ALPHA: "retired"}  # stated under coverage since, so a real end shows


# ── 7. Breadth ───────────────────────────────────────────────────────────────


async def test_breadth_counts_the_distinct_confirmed_capabilities(graph: Any, tmp_path: Path) -> None:
    before = _lower(tmp_path, 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE, CAP_UNRECORDED]}, BETA: {"provides": [CAP_CMD, CAP_ROUTE]}})  # fmt: skip
    partial = coverage(BETA, family("route", "partial"), family("manifest"))
    after = _lower(tmp_path, 11, {ALPHA: {"provides": [CAP_CMD, CAP_UNRECORDED]}, BETA: {"provides": [CAP_CMD], "record": partial}}, before)  # fmt: skip
    await _apply(before)
    await _apply(after)
    scores = {r["candidate"]["repository_id"]: r["dimension_scores"]["capability_breadth"] for r in (await _match())["candidates"]}  # fmt: skip
    assert scores == {ALPHA: pytest.approx(2 / 4), BETA: pytest.approx(1 / 3)}  # n/(n+2): 2 and 1, not 3 and 2


async def _scores(direction: str, identity: str, **query: str) -> dict[str, dict[str, Any]]:
    """Every dimension of every ranked row; None where the dimension is not known."""
    rows = (await _match(direction, **query))["candidates"]
    return {
        row["candidate"][identity]: {
            name: round(value, 4) if row["dimension_known"][name] else None
            for name, value in row["dimension_scores"].items()
        }
        for row in rows
    }


async def test_every_score_that_moves_against_the_deployed_pack(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The before-and-after table of PACK-REVIEW-0.10.0.md: one graph, answered by 0.8.0 as signed and by this pack."""
    from engine.config.loader import DomainPackLoader, validate_native_bytes

    load: Load = {name: {"provides": [CAP_CMD, CAP_UNRECORDED]} for name in (ALPHA, GAMMA)}
    before = _lower(tmp_path, 10, load | {BETA: {"provides": [CAP_CMD, CAP_UNRECORDED]}})
    newer: Load = {ALPHA: {"provides": [CAP_CMD]}, GAMMA: {"provides": [CAP_UNRECORDED], "refers_to_beta_at": (3,)}}
    after = _lower(tmp_path, 11, newer | {BETA: {"provides": [CAP_UNRECORDED], "version": "1.3.0"}}, before)
    await _apply(before)
    await _apply(after)
    revision = "plan:synthetic@1"
    await _send({"entity_type": "strategic-plan-revisions", "batch": [{"plan_revision_ref": revision}]})
    for name in (ALPHA, BETA):
        node = f"{revision}#{name}"
        await _send({"entity_type": "strategic-nodes", "batch": [{"strategic_node_id": node, "plan_revision_ref": revision}]})  # fmt: skip
        for entity, target in (("in-revision", revision), ("relies-on", name)):
            row = {"from_id": node, "to_id": target, "evidence_ref": f"plan:{entity}:{name}", "source_ref": "plan:x"}
            await _send({"entity_type": entity, "batch": [row | {"confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}]})  # fmt: skip

    async def table() -> dict[str, Any]:
        return {
            "providers": await _scores("capability_providers", "repository_id", capability_kind="command"),
            "references": await _scores("repository_references", "declaring_repository_id", repository_id=BETA),
            "plan": {k.split("#")[1]: v for k, v in (await _scores("strategic_frontier", "strategic_node_id", plan_revision_ref=revision)).items()},
        }  # fmt: skip

    now = await table()
    deployed = validate_native_bytes(_deployed_pack(), TENANT, complete=True)
    monkeypatch.setattr(DomainPackLoader, "load_domain", lambda _loader, _domain: deployed)
    then = await table()
    moved = {
        (question, name, dimension): (then[question][name][dimension], value)
        for question, rows in now.items()
        for name, row in rows.items()
        for dimension, value in row.items()
        if then[question][name][dimension] != value
    }
    assert {q: rows.keys() for q, rows in now.items()} == {q: rows.keys() for q, rows in then.items()}
    assert moved == {
        # Two capabilities ever, one of them retired; and two ever, one of them unconfirmed.
        ("providers", ALPHA, "capability_breadth"): (0.5, 0.3333),
        ("providers", BETA, "capability_breadth"): (0.5, 0.3333),
        # The retired one is no longer counted for the Plan either.
        ("plan", ALPHA, "capability_support"): (0.5, 0.3333),
    }
    # The score part of references that said whether the newest packet states them is gone; nothing replaces it.
    assert {name for row in then["references"].values() for name in row} - {
        name for row in now["references"].values() for name in row
    } == {"current_statement"}
    # Shown, not changed: capability_support still counts the unconfirmed capability of beta.
    assert now["plan"][BETA]["capability_support"] == 0.5


# ── What the answer says when it cannot know ─────────────────────────────────


async def test_a_sync_between_the_two_reads_is_stated_as_not_known(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _lower(tmp_path, 10, {r: {"provides": [CAP_CMD]} for r in (ALPHA, BETA)})
    after = _lower(tmp_path, 11, {ALPHA: {"provides": []}, BETA: {"provides": [CAP_CMD]}}, before)
    await _apply(before)
    await _send(*after.batches)
    plain = type(graph).execute_query
    landed: list[str] = []

    async def racing(self: Any, cypher: str, *args: Any, **kwargs: Any) -> Any:
        if "fs_live" in cypher and not landed:
            landed.append("withdrawn")
            await _send(*after.withdrawals)
        return await plain(self, cypher, *args, **kwargs)

    monkeypatch.setattr(type(graph), "execute_query", racing)
    answer = await _match()
    assert landed
    rows = {r["candidate"]["repository_id"]: r.get("fact_status", {}).get("status") for r in answer["candidates"]}
    assert rows == {ALPHA: None, BETA: "confirmed"}  # alpha was live when it was ranked and is not now
    assert answer["fact_status_gaps"] == [ALPHA]
    assert answer["retired_candidates"] == {"rows": [], "truncated": False}
    assert _states(await _match()) == {ALPHA: "retired", BETA: "confirmed"}


async def test_a_failed_or_cut_read_is_stated_and_never_reads_as_confirmed(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    await _three_states(tmp_path)
    plain = type(graph).execute_query

    async def failing(self: Any, cypher: str, *args: Any, **kwargs: Any) -> Any:
        if "fs_live" in cypher:
            raise TimeoutError("synthetic")
        return await plain(self, cypher, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(graph), "execute_query", failing)
        answer = await _match()
    assert "retired_candidates" not in answer
    assert answer["fact_status_gaps"] == ["retired_candidates"]
    assert {r["fact_status"]["status"] for r in answer["candidates"]} == {"confirmed", "unconfirmed"}

    # delta provides two commands; only the one sorted last is confirmed. A cut keeps the row's own status right.
    await _empty(graph)
    other = "capability:command:" + "0" * 64
    before = _lower(tmp_path, 20, {ALPHA: {"provides": [other, CAP_CMD]}, BETA: {"provides": [CAP_CMD]}, GAMMA: {"provides": [CAP_CMD]}})  # fmt: skip
    after = _lower(tmp_path, 21, {ALPHA: {"provides": [CAP_CMD]}, BETA: {"provides": []}, GAMMA: {"provides": []}}, before)  # fmt: skip
    await _apply(before)
    await _apply(after)
    monkeypatch.setattr(settings, "match_fact_status_limit", 1)
    answer = await _match()
    (row,) = answer["candidates"]
    assert row["fact_status"]["status"] == "confirmed"
    assert row["fact_status"]["truncated"]
    assert len(answer["retired_candidates"]["rows"]) == 1
    assert answer["retired_candidates"]["truncated"]
