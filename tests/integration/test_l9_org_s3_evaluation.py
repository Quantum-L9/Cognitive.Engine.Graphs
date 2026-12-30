"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-org, ceg-domain-neutral-dogfood, s3]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S3: the graph-derived evaluation of C0-C3 on the frozen S2 snapshot and
the FIRST-PROOF section 5 witnesses W1-W7, on real Neo4j Enterprise. The evaluation is ``match``
only, in both directions, with the four AG-04R flags on in the test process only. Each witness
asserts the consequence pre-registered in lanes/VERIFY/PREREG.md section 2.2. "Identical"
excludes ``query_id`` and ``execution_time_ms``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.action_graph.producer import DIRECTION as AP_DIRECTION
from tests.fixtures.action_graph.producer import DOMAIN_ID as AP_TENANT
from tests.fixtures.action_graph.producer import SPEC_PATH as AP_SPEC
from tests.fixtures.action_graph.producer import abstain, offer
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.integration

_SPEC = importlib.util.spec_from_file_location(
    "l9_org_s3_witness", DESIGN_PACKS_ROOT / "l9-org" / "s3-witnesses" / "witness.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
w = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(w)
RECORD = Path(__file__).resolve().parents[2] / (
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S3/REPRODUCTION.json"
)
Evaluation = dict[str, dict[str, Any]]


@pytest.fixture
async def engine(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Callable[[str], Any]]:
    """Boot over a root holding l9-org and the commercial action-proof pack (D8 strict init_schema)."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    shutil.copytree(w.PACK, tmp_path / w.TENANT, ignore=shutil.ignore_patterns("s2-*", "s3-*"))
    (tmp_path / AP_TENANT).mkdir()
    shutil.copy(AP_SPEC, tmp_path / AP_TENANT / "spec.yaml")
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": tmp_path,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        **dict.fromkeys(w.FLAGS, True),
    }.items():
        monkeypatch.setattr(settings, name, value)

    async def reset(database: str) -> None:
        cypher = f"CREATE OR REPLACE DATABASE `{database}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")

    for database in (w.TENANT, AP_TENANT):
        await reset(database)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    yield reset
    await lifecycle.shutdown()
    get_state().reset()


async def _materialize(payloads: list[dict[str, Any]], tenant: str = w.TENANT) -> None:
    from engine.handlers import handle_sync

    for payload in payloads:
        result = await handle_sync(tenant, payload)
        assert result.get("status") == "success", result


async def _evaluate() -> Evaluation:
    from engine.handlers import handle_match

    out = {}
    for direction in w.DIRECTIONS:
        request = {"query": {"objective_id": w.OBJECTIVE}, "match_direction": direction, "top_n": 10}
        out[direction] = w.normalized(await handle_match(w.TENANT, request))
    return out


async def _run(name: str) -> Evaluation:
    await _materialize(w.variant(name))
    return await _evaluate()


def _rows(evaluation: Evaluation, direction: str) -> dict[str, dict[str, Any]]:
    return {row["candidate"]["intervention_id"]: row for row in evaluation[direction]["candidates"]}


def _order(evaluation: Evaluation, direction: str) -> list[str]:
    rows = evaluation[direction]["candidates"]
    eligible = [r for r in rows if r["eligible"]]
    return [r["candidate"]["intervention_id"] for r in sorted(eligible, key=lambda r: r["rank"])]


def _without_rank(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "rank"}


async def test_base_evaluation_matches_the_reproduction_record(engine: Any) -> None:
    """The caller-side reproduction record (lanes/S3/REPRODUCTION.json) reproduces on this run."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    digest = hashlib.sha256((w.SNAPSHOT / "manifest.jsonl").read_bytes()).hexdigest()
    # The snapshot was redacted on 2026-12-30: the record names the original, REDACTION.md binds both files.
    original = record["snapshot_manifest_sha256"].removeprefix("sha256:")
    row = f"| `tests/fixtures/design_packs/l9-org/s2-snapshot/manifest.jsonl` | `{original}` | `{digest}` |"
    assert (RECORD.parents[2] / "REDACTION.md").read_text(encoding="utf-8").count(row) == 1
    assert record["flags"] == dict.fromkeys(w.FLAGS, True)
    for direction in w.DIRECTIONS:
        assert record["requests"][direction]["match_direction"] == direction
        assert record["result_sha256"][direction] == w.sha256(evaluation[direction]), direction


async def test_w1_dq3_decided_changes_only_c1_and_only_through_the_decision(engine: Any) -> None:
    base = await _run("base")
    await engine(w.TENANT)
    decided = await _run("w1")
    before, after = _rows(base, "executable_now"), _rows(decided, "executable_now")
    # (a) C1 becomes eligible and its decision-gate failure disappears.
    assert [g["gate_id"] for g in before["C1"]["failed_gates"]] == ["required_decisions_decided"]
    assert after["C1"]["eligible"] is True
    assert after["C1"]["failed_gates"] == []
    # (b) readiness stays unknown: the snapshot holds no readiness evidence for C1 (RESULT.md W1).
    assert after["C1"]["dimension_known"]["readiness"] is False
    assert "readiness" not in after["C1"]["candidate"]
    # (c) C3 stays excluded on DN-D1; (d) C0 and C2 rows identical but for rank, same relative order.
    assert after["C3"] == before["C3"]
    for cid in ("C0", "C2"):
        assert _without_rank(after[cid]) == _without_rank(before[cid])
    assert [c for c in _order(decided, "executable_now") if c != "C1"] == _order(base, "executable_now")
    # (e) strategic_unblock: no row changes (C1's readiness evidence is unchanged).
    assert decided["strategic_unblock"] == base["strategic_unblock"]


async def test_w2_a_fact_outside_every_traversal_changes_nothing(engine: Any) -> None:
    base = await _run("base")
    await engine(w.TENANT)
    assert await _run("w2") == base


async def test_w3_controlled_dependency_edges_reverse_exactly_the_warranted_pair(engine: Any) -> None:
    base = await _run("base")
    await engine(w.TENANT)
    controlled = await _run("w3")
    before, after = _rows(base, "strategic_unblock"), _rows(controlled, "strategic_unblock")
    assert after["C1"]["dimension_scores"]["downstream_reach"] > before["C1"]["dimension_scores"]["downstream_reach"]
    assert _order(base, "strategic_unblock")[:2] == ["C0", "C1"]
    assert _order(controlled, "strategic_unblock")[:2] == ["C1", "C0"]
    rest = [c for c in _order(base, "strategic_unblock") if c not in ("C0", "C1")]
    assert [c for c in _order(controlled, "strategic_unblock") if c not in ("C0", "C1")] == rest
    for cid, row in after.items():  # own scalars fixed: only C1's reach (and what it feeds) moves
        for dim in ("readiness", "effort_efficiency"):
            assert row["dimension_scores"][dim] == before[cid]["dimension_scores"][dim], (cid, dim)
        assert row["dimension_known"] == before[cid]["dimension_known"], cid
        if cid != "C1":
            assert _without_rank(row) == _without_rank(before[cid]), cid
    assert controlled["executable_now"] == base["executable_now"]  # C1 is excluded there


async def test_w4_declared_zero_effort_is_known_and_absent_effort_is_missing(engine: Any) -> None:
    rows = _rows(await _run("base"), "strategic_unblock")
    c0, c3 = rows["C0"], rows["C3"]
    assert c0["candidate"]["estimated_effort"] == 0.0
    assert c0["dimension_known"]["effort_efficiency"] is True
    assert "effort_efficiency" not in c0["missing_evidence"]
    assert any(f["feature_id"] == "effort_efficiency" for f in c0["feature_contributions"])
    assert c3["dimension_known"]["effort_efficiency"] is False
    assert "effort_efficiency" in c3["missing_evidence"]
    assert all(f["feature_id"] != "effort_efficiency" for f in c3["feature_contributions"])


async def _commercial() -> list[dict[str, Any]]:
    from engine.handlers import handle_match

    request = {"query": {"context_id": "ctx-1", "account_id": "acc-1"}, "match_direction": AP_DIRECTION}
    return list((await handle_match(AP_TENANT, {**request, "top_n": 10}))["candidates"])


async def test_w5_l9_and_commercial_tenants_do_not_affect_each_other(engine: Any) -> None:
    await _materialize([{"entity_type": "accounts", "batch": [{"account_id": "acc-1"}]}], AP_TENANT)
    contexts = {"entity_type": "commercial-contexts", "batch": [{"context_id": "ctx-1", "value_at_stake": 100.0}]}
    actions = [offer("acc-1", "ctx-1", dp=0.3, cost=0.0), abstain("acc-1", "ctx-1")]
    await _materialize([contexts, {"entity_type": "actions", "batch": actions}], AP_TENANT)
    commercial_alone = await _commercial()
    l9_beside = await _run("base")
    assert await _commercial() == commercial_alone
    assert {r["candidate"]["_tenant"] for r in commercial_alone} == {AP_TENANT}
    for direction in w.DIRECTIONS:
        assert {r["candidate"].get("_tenant", w.TENANT) for r in l9_beside[direction]["candidates"]} == {w.TENANT}
    await engine(AP_TENANT)  # the commercial tenant removed
    assert await _evaluate() == l9_beside


async def test_w6_insertion_order_does_not_change_rows_or_order(engine: Any) -> None:
    base = await _run("base")
    await engine(w.TENANT)
    assert await _run("w6") == base


async def test_w7_without_positive_known_utility_c0_leads(engine: Any) -> None:
    evaluation = await _run("w7")
    for direction in w.DIRECTIONS:
        rows = _rows(evaluation, direction)
        assert _order(evaluation, direction)[0] == "C0", direction
        for cid, row in rows.items():
            if cid != "C0" and row["eligible"]:
                assert row["dimension_scores"]["downstream_reach"] == 0.0
                assert row["score"] <= rows["C0"]["score"], (direction, cid)
