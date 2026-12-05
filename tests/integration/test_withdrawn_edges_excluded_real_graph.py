"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, withdrawal, m2-l9, withdrawn-readers]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS (PR-A) on Neo4j Enterprise: with ``withdrawn_edges_excluded_enabled`` (and the
M2-L9 withdrawal contract it requires) an edge relationship sync withdrew no longer

* admits a candidate through a traversal gate,
* excludes a candidate through an exclusion gate,
* binds a traversal step whose alias a scoring dimension reads,

and a strictly newer re-assertion (reinstatement) makes it count again. With the new flag off the
withdrawn edge is read as before.

Fixture: a variant of the neutral ``match-profile`` pack (tests/fixtures/match_profile), written to
a temporary root: its SERVES step is optional (so the traversal gate alone decides admission), and
an optional USES step feeds a ``resource_bound`` dimension.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

pytestmark = pytest.mark.integration

TENANT = "match-profile"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "match_profile" / TENANT / "spec.yaml"
REQUEST = {"query": {"goal_id": "G1"}, "match_direction": "ready_work", "top_n": 10}
FLAG = "withdrawn_edges_excluded_enabled"


def _edge(source: str, target: str, ref: str, version: int = 1, **extra: Any) -> dict[str, Any]:
    return {"from_id": source, "to_id": target, "evidence_ref": ref, "source_ref": "synthetic:withdrawn-readers",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive",
            "evidence_version": version, **extra}  # fmt: skip


def _withdraw(edge_type: str, source: str, target: str, ref: str, version: int) -> dict[str, Any]:
    return {"relationship_type": edge_type, "evidence_ref": ref, "from_id": source, "to_id": target,
            "evidence_version": version, "op": "withdraw", "reason": "source_invalidated"}  # fmt: skip


BATCHES: list[tuple[str, list[dict[str, Any]]]] = [
    ("goals", [{"goal_id": "G1"}]),
    ("approvals", [{"approval_id": "A1", "granted": False}]),
    ("resources", [{"resource_id": "R1"}]),
    ("categories", [{"category_id": "K1"}]),
    ("tasks", [{"task_id": t, "category_id": "K1", "effort": 20.0} for t in ("T1", "T2")]),
    ("serves", [_edge(t, "G1", f"synthetic:serves:{t}") for t in ("T1", "T2")]),
    ("needs-approval", [_edge("T2", "A1", "synthetic:needs-approval:T2")]),
    ("uses", [_edge("T1", "R1", "synthetic:uses:T1")]),
]


def _variant(root: Path) -> None:
    raw = yaml.safe_load(FIXTURE.read_text())
    raw["traversal"]["steps"][0]["required"] = False
    raw["traversal"]["steps"].append(
        {
            "name": "task_resource",
            "pattern": "(candidate:Task)-[:USES]->(res:Resource)",
            "required": False,
            "matchdirections": ["ready_work"],
        }
    )
    for dim in raw["scoring"]["dimensions"]:
        dim["defaultweight"] = 0.25  # three dimensions, weights summing to 1.0
    raw["scoring"]["dimensions"].append(
        {
            "name": "resource_bound",
            "description": "1 when the USES step binds a resource.",
            "source": "computed",
            "computation": "customcypher",
            "expression": "CASE WHEN res IS NULL THEN 0.0 ELSE 1.0 END",
            "weightkey": "w_resource_bound",
            "defaultweight": 0.5,
        }
    )
    (root / TENANT).mkdir(parents=True)
    (root / TENANT / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))


@pytest_asyncio.fixture
async def engine(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    _variant(tmp_path)
    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system"
    )
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": tmp_path,
        "gds_enabled": False,
        "init_schema_at_boot_enabled": True,
        "relationship_sync_enabled": True,
        "relationship_withdrawal_enabled": True,
        "match_gate_exclusion_diagnostics_enabled": True,
        FLAG: True,
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        for entity_type, batch in BATCHES:
            result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
            assert result["status"] == "success", result
        yield graph_driver
    finally:
        await lifecycle.shutdown()
        get_state().reset()


async def _sync(entity_type: str, row: dict[str, Any]) -> str:
    from engine.handlers import handle_sync

    result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": [row]})
    assert result["status"] == "success", result
    [ack] = result["relationship_rows"]
    return str(ack["outcome"])


async def _rows() -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match

    response = await handle_match(TENANT, dict(REQUEST))
    return {row["candidate"]["task_id"]: row for row in response["candidates"]}


def _failed(row: dict[str, Any]) -> list[str]:
    return sorted(gate["gate_id"] for gate in row.get("failed_gates") or [])


async def test_a_withdrawn_edge_no_longer_admits_through_a_traversal_gate(engine: Any) -> None:
    assert (await _rows())["T1"]["eligible"] is True
    assert await _sync("serves", _withdraw("SERVES", "T1", "G1", "synthetic:serves:T1", 2)) == "withdrawn"
    withdrawn = (await _rows())["T1"]
    assert withdrawn["eligible"] is False
    assert _failed(withdrawn) == ["serves_goal"]
    assert await _sync("serves", _edge("T1", "G1", "synthetic:serves:T1", 3)) == "reinstated"
    assert (await _rows())["T1"]["eligible"] is True


async def test_a_withdrawn_edge_no_longer_excludes_through_an_exclusion_gate(engine: Any) -> None:
    before = (await _rows())["T2"]
    assert before["eligible"] is False
    assert _failed(before) == ["approvals_granted"]
    assert await _sync("needs-approval", _withdraw("NEEDS_APPROVAL", "T2", "A1", "synthetic:needs-approval:T2", 2)) == (
        "withdrawn"
    )
    assert (await _rows())["T2"]["eligible"] is True
    assert await _sync("needs-approval", _edge("T2", "A1", "synthetic:needs-approval:T2", 3)) == "reinstated"
    assert _failed((await _rows())["T2"]) == ["approvals_granted"]


async def test_a_withdrawn_edge_no_longer_binds_a_traversal_step_scoring_reads(engine: Any) -> None:
    assert (await _rows())["T1"]["dimension_scores"]["resource_bound"] == 1.0
    assert await _sync("uses", _withdraw("USES", "T1", "R1", "synthetic:uses:T1", 2)) == "withdrawn"
    withdrawn = (await _rows())["T1"]
    assert withdrawn["eligible"] is True  # an optional step keeps the row
    assert withdrawn["dimension_scores"]["resource_bound"] == 0.0
    assert await _sync("uses", _edge("T1", "R1", "synthetic:uses:T1", 3)) == "reinstated"
    assert (await _rows())["T1"]["dimension_scores"]["resource_bound"] == 1.0


async def test_flag_off_a_withdrawn_edge_is_read_as_before(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, FLAG, False)
    assert await _sync("serves", _withdraw("SERVES", "T1", "G1", "synthetic:serves:T1", 2)) == "withdrawn"
    assert await _sync("uses", _withdraw("USES", "T1", "R1", "synthetic:uses:T1", 2)) == "withdrawn"
    rows = await _rows()
    assert rows["T1"]["eligible"] is True
    assert rows["T1"]["dimension_scores"]["resource_bound"] == 1.0


async def test_evidence_readers_cite_no_withdrawn_edge(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    for name in (
        "match_edge_evidence_refs_enabled",
        "match_dimension_evidence_edges_enabled",
        "match_gate_blocking_nodes_enabled",
    ):
        monkeypatch.setattr(settings, name, True)

    def _dimension_refs(row: dict[str, Any]) -> list[str]:
        [use] = [c for c in row["feature_contributions"] if c["feature_id"] == "resource_use"]
        return list(use.get("evidence_refs") or [])

    before = await _rows()
    assert "synthetic:uses:T1" in before["T1"]["evidence_refs"]
    assert _dimension_refs(before["T1"]) == ["synthetic:uses:T1"]
    [gate] = [g for g in before["T2"]["failed_gates"] if g["gate_id"] == "approvals_granted"]
    assert [node["node_id"] for node in gate["blocking_nodes"]] == ["A1"]

    assert await _sync("uses", _withdraw("USES", "T1", "R1", "synthetic:uses:T1", 2)) == "withdrawn"
    after = (await _rows())["T1"]
    assert "synthetic:uses:T1" not in after["evidence_refs"]  # the USES step's ref
    assert "synthetic:serves:T1" in after["evidence_refs"]  # the live SERVES gate and step are still cited
    assert _dimension_refs(after) == []
