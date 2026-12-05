"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, gate-exclusion, diag-bound, differential]
owner: engine-team
status: active
--- /L9_META ---

DIAG-BOUND on real Neo4j: the bounded exclusion-diagnostics query (each candidate judged in its
own ``CALL`` subquery, walked in id order, so ``LIMIT`` stops the walk) returns exactly what the
single-aggregation query it replaced returned.

A randomized differential test. For several seeded graphs of the neutral ``match-profile`` pack
(tests/fixtures/match_profile), including one where most candidates pass every gate and one with
candidates that have no traversal row, every ``handle_match`` response is compared, whole, with
the response produced by ``_reference_exclusion_cypher`` (the pre-DIAG-BOUND builder, frozen
below), across diagnostics limits, with blocking nodes on and off and their cap low enough to
truncate.
"""

from __future__ import annotations

import json
import random
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

TENANT = "match-profile"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "match_profile" / TENANT
REQUEST = {"query": {"goal_id": "G1"}, "match_direction": "ready_work", "top_n": 5}
VOLATILE = ("query_id", "execution_time_ms")

# (seed, tasks, goals, P(serves G1), P(needs an approval), P(approval granted), P(no SERVES edge))
SCENARIOS = {
    "mixed": (11, 120, 5, 0.3, 0.4, 0.5, 0.05),
    "most_excluded": (23, 150, 20, 0.05, 0.3, 0.5, 0.0),
    "most_pass": (37, 150, 3, 0.95, 0.1, 0.8, 0.0),
    "no_traversal_rows": (41, 100, 4, 0.4, 0.5, 0.3, 0.3),
}


def _reference_exclusion_cypher(
    *,
    candidate_label: str,
    traversal_clauses: list[str],
    gate_row_boundary: str,
    checks: list[str],
    blocking: dict[int, Any],
    gate_count: int,
) -> str:
    """The pre-DIAG-BOUND exclusion query, frozen verbatim as the differential reference."""
    from engine.utils.security import sanitize_label

    blocking_return = ""
    if blocking:
        blocking_return = (
            ", [" + ", ".join(blocking[i][0] if i in blocking else "null" for i in range(gate_count)) + "] AS blocking"
        )
    return (
        f"MATCH (candidate:{sanitize_label(candidate_label)})\n"
        + "\n".join(traversal_clauses)
        + "\n"
        + gate_row_boundary
        + f"WITH candidate, [x IN [{', '.join(checks)}] WHERE x IS NOT NULL] AS failed\n"
        + "WITH candidate, collect(failed) AS per_row\n"
        + "WHERE all(f IN per_row WHERE size(f) > 0)\n"
        + "WITH candidate, reduce(best = head(per_row), f IN per_row | "
        + "CASE WHEN size(f) < size(best) THEN f ELSE best END) AS failed\n"
        + "RETURN candidate, failed"
        + blocking_return
        + " ORDER BY {id_ref} ASC LIMIT ${limit_param}"
    )


def _edge(source: str, target: str, ref: str) -> dict[str, Any]:
    return {"from_id": source, "to_id": target, "evidence_ref": ref, "source_ref": "synthetic:diag-bound",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


def _batches(scenario: tuple[int, int, int, float, float, float, float]) -> list[tuple[str, list[dict[str, Any]]]]:
    seed, n, goals, p_g1, p_needs, p_granted, p_none = scenario
    rng = random.Random(seed)
    approval_ids = [f"A{i}" for i in range(max(4, n // 10))]
    approvals: list[dict[str, Any]] = [{"approval_id": a, "granted": rng.random() < p_granted} for a in approval_ids]
    # Ids are zero-padded and shuffled, so the sync order is not the id order.
    tasks = [f"T{i:04d}" for i in rng.sample(range(n * 3), n)]
    serves: list[dict[str, Any]] = []
    needs: list[dict[str, Any]] = []
    for task in tasks:
        if rng.random() >= p_none:
            targets = {"G1"} if rng.random() < p_g1 else set()
            targets |= {f"G{rng.randrange(2, goals + 2)}" for _ in range(rng.randint(0 if targets else 1, 2))}
            serves += [_edge(task, goal, f"synthetic:serves:{task}:{goal}") for goal in sorted(targets)]
        if rng.random() < p_needs:
            for approval in rng.sample(approval_ids, rng.randint(1, 3)):
                needs.append(_edge(task, approval, f"synthetic:needs:{task}:{approval}"))
    return [
        ("goals", [{"goal_id": f"G{i}"} for i in range(1, goals + 2)]),
        ("approvals", approvals),
        ("tasks", [{"task_id": task, "effort": 50.0} for task in tasks]),
        ("serves", serves),
        ("needs-approval", needs),
    ]


@asynccontextmanager
async def _engine(
    batches: list[tuple[str, list[dict[str, Any]]]],
    neo4j: dict[str, str],
    driver: Any,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[None]:
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    shutil.copytree(FIXTURE, root / TENANT)
    await driver.execute_query(cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system")
    for name, value in {
        "neo4j_uri": neo4j["uri"],
        "neo4j_username": neo4j["user"],
        "neo4j_password": neo4j["password"],
        "domains_root": root,
        "gds_enabled": False,
        "init_schema_at_boot_enabled": True,
        "match_gate_exclusion_diagnostics_enabled": True,
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        for entity_type, batch in batches:
            if batch:
                response = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
                assert response["status"] == "success", response
        yield
    finally:
        await lifecycle.shutdown()
        get_state().reset()


async def _stable_match() -> dict[str, Any]:
    from engine.handlers import handle_match

    response = json.loads(json.dumps(await handle_match(TENANT, json.loads(json.dumps(REQUEST)))))
    return {key: value for key, value in response.items() if key not in VOLATILE}


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
async def test_the_bounded_query_returns_what_the_reference_returned(
    scenario: str, neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine import handlers
    from engine.config.settings import settings

    bounded = handlers._gate_exclusion_cypher
    excluded_seen = 0
    async with _engine(_batches(SCENARIOS[scenario]), neo4j_container, graph_driver, tmp_path, monkeypatch):
        for limit in (1, 3, 20, 1000):
            for blocking, cap in ((False, 10), (True, 1), (True, 10)):
                monkeypatch.setattr(settings, "match_gate_exclusion_diagnostics_limit", limit)
                monkeypatch.setattr(settings, "match_gate_blocking_nodes_enabled", blocking)
                monkeypatch.setattr(settings, "match_gate_blocking_nodes_limit", cap)
                monkeypatch.setattr(handlers, "_gate_exclusion_cypher", bounded)
                actual = await _stable_match()
                monkeypatch.setattr(handlers, "_gate_exclusion_cypher", _reference_exclusion_cypher)
                expected = await _stable_match()
                assert actual == expected, (scenario, limit, blocking, cap)
                excluded_seen = max(excluded_seen, sum(not row["eligible"] for row in actual["candidates"]))
    assert excluded_seen > 0, f"{scenario} must exercise the exclusion diagnostics"
