"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, evidence-refs, gr-evref]
owner: engine-team
status: active
--- /L9_META ---

GR-EVREF (F-S4-5) on real Neo4j: with ``match_edge_evidence_refs_enabled`` a returned match row
carries the ``evidence_ref`` of the traversal-step and traversal-gate edges that admitted it.

Two fixtures:

* the l9-org pack shape (S1) with ``ADVANCES`` written by relationship sync, so the edge the
  traversal step and the ``advances_objective`` gate bind carries an ``evidence_ref``;
* the frozen S2 snapshot, whose ``ADVANCES`` is a taxonomy edge written by node sync and holds no
  ``evidence_ref``: flag off, the evaluation is byte-identical to the S3 reproduction record;
  flag on, every row carries ``[]`` because no such edge has a reference (nothing is invented).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.integration.test_l9_org_s3_evaluation import RECORD, _run, engine, w

pytestmark = pytest.mark.integration
__all__ = ["engine"]  # the S3 fixture, imported for use here

TENANT = "l9-org"


def _advances_by_relationship_sync(spec: dict[str, Any]) -> dict[str, Any]:
    """The l9-org pack with ADVANCES lowered as relationship evidence instead of a taxonomy edge."""
    endpoints = spec["sync"]["endpoints"]
    for endpoint in endpoints:
        endpoint.pop("taxonomyedges", None)
    endpoints.append(
        {
            "path": "/v1/sync/advances",
            "targetedge": "ADVANCES",
            "fromnode": "Intervention",
            "tonode": "Objective",
            "batchstrategy": "UNWINDMERGE",
        }
    )
    return spec


@pytest_asyncio.fixture
async def l9_org(graph_driver: Any, tmp_path: Path) -> AsyncIterator[Any]:
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system"
    )
    spec = yaml.safe_load((DESIGN_PACKS_ROOT / TENANT / "spec.yaml").read_text(encoding="utf-8"))
    (tmp_path / TENANT).mkdir()
    (tmp_path / TENANT / "spec.yaml").write_text(yaml.safe_dump(_advances_by_relationship_sync(spec)))
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    yield graph_driver
    get_state().reset()


def _intervention(cid: str, effort: float) -> dict[str, Any]:
    kind = "no_intervention" if cid == "C0" else "change"
    return {"intervention_id": cid, "objective_id": "OBJ-1", "intervention_kind": kind, "estimated_effort": effort}


def _advances(cid: str, objective: str, ref: str) -> dict[str, Any]:
    return {"from_id": cid, "to_id": objective, "evidence_ref": ref, "source_ref": "controlled:gr-evref",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


async def _graph() -> None:
    from engine.handlers import handle_sync

    batches = [
        ("objectives", [{"objective_id": "OBJ-1"}, {"objective_id": "OBJ-2"}]),
        ("interventions", [_intervention(cid, 10.0 * i) for i, cid in enumerate(("C0", "C1", "C2", "C3"))]),
        (
            "advances",
            [
                _advances("C0", "OBJ-1", "controlled:advances:C0"),
                _advances("C1", "OBJ-1", "BAD REF"),  # stored, but not a namespaced ref
                _advances("C2", "OBJ-1", "controlled:advances:C2-b"),
                _advances("C2", "OBJ-1", "controlled:advances:C2-a"),
                _advances("C3", "OBJ-1", "controlled:advances:C3"),
                _advances("C3", "OBJ-2", "controlled:advances:C3-other"),
            ],
        ),
    ]
    for entity_type, batch in batches:
        result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
        assert result["status"] == "success", result


async def _rows() -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match

    request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "strategic_unblock", "top_n": 10}
    result = await handle_match(TENANT, request)
    return {row["candidate"]["intervention_id"]: row for row in result["candidates"]}


async def test_rows_carry_the_refs_of_the_edges_that_admitted_them(
    l9_org: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    await _graph()
    rows = await _rows()
    assert set(rows) == {"C0", "C1", "C2", "C3"}
    # Step and gate bind the same edge: its reference is reported once.
    assert rows["C0"]["evidence_refs"] == ["controlled:advances:C0"]
    assert rows["C0"]["evidence_refs_dropped"] == 0
    # A stored value that is not a namespaced ref is dropped, never rewritten, and counted.
    assert rows["C1"]["evidence_refs"] == []
    assert rows["C1"]["evidence_refs_dropped"] == 1
    # Deduplicated and ordered.
    assert rows["C2"]["evidence_refs"] == ["controlled:advances:C2-a", "controlled:advances:C2-b"]
    # Every gate-admitted traversal row of the candidate counts: C3's step to OBJ-2 passes the
    # same gates (the objective is bound by the traversal gate and the property gate, not by the
    # step), so its edge admitted C3 too. The traversal gate alone names only the OBJ-1 edge.
    assert rows["C3"]["evidence_refs"] == ["controlled:advances:C3", "controlled:advances:C3-other"]


async def test_refs_are_capped_per_row(l9_org: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    monkeypatch.setattr(settings, "match_edge_evidence_refs_limit", 1)
    await _graph()
    rows = await _rows()
    assert rows["C2"]["evidence_refs"] == ["controlled:advances:C2-a"]
    assert rows["C2"]["evidence_refs_dropped"] == 0  # capped is not dropped: both refs are valid


async def test_flag_off_rows_carry_no_new_key(l9_org: Any) -> None:
    await _graph()
    for row in (await _rows()).values():
        assert "evidence_refs" not in row
        assert "evidence_refs_dropped" not in row
        assert "evidence_ref_summary" not in row


async def test_flag_off_is_byte_identical_to_the_reproduction_record(engine: Any) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction


async def test_taxonomy_edges_hold_no_ref_so_none_is_reported(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        ranked = [row for row in evaluation[direction]["candidates"] if row["eligible"]]
        assert ranked, direction
        for row in ranked:
            assert row["evidence_refs"] == [], (direction, row["candidate"])
            assert row["evidence_refs_dropped"] == 0
