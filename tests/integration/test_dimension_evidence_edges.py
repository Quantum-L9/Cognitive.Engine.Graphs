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

GR-EVREF option B (F-S4-5, S4-R R3) on real Neo4j: with ``match_dimension_evidence_edges_enabled``
a feature contribution carries the ``evidence_ref`` of the edges its dimension declares in
``evidence_edges``: the edges on a declared path from the candidate, its steps in order, each a
declared type in its declared direction, ending on its declared label and filter.

Synthetic fixture: the l9-org pack shape with ``evidence_edges`` declared on ``downstream_reach``
in a temporary copy (the frozen ``l9-org`` pack is not edited; ``l9-org-r`` is not on main yet),
and a small graph lowered through native sync. The frozen S2 snapshot proves flag-off
byte-identity against the S3 reproduction record.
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
REACH_EDGES = {
    # Mirrors downstream_reach: an open finding the candidate resolves, the capability it blocks and
    # its dependents within three hops; or a capability it delivers and its dependents.
    "paths": [
        [
            {"type": "RESOLVES", "direction": "out", "to_label": "Finding", "where": {"finding_state": "open"}},
            {"type": "BLOCKS", "direction": "out", "to_label": "Capability"},
            {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
        ],
        [
            {"type": "DELIVERS", "direction": "out", "to_label": "Capability"},
            {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
        ],
    ]
}


@pytest_asyncio.fixture
async def l9_org(graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    from engine.config.loader import DomainPackLoader
    from engine.config.settings import settings
    from engine.handlers import init_dependencies
    from engine.state import get_state

    for flag in w.FLAGS:
        monkeypatch.setattr(settings, flag, True)
    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system"
    )
    spec = yaml.safe_load((DESIGN_PACKS_ROOT / TENANT / "spec.yaml").read_text(encoding="utf-8"))
    for dimension in spec["scoring"]["dimensions"]:
        if dimension["name"] == "downstream_reach":
            dimension["evidence_edges"] = REACH_EDGES
    (tmp_path / TENANT).mkdir()
    (tmp_path / TENANT / "spec.yaml").write_text(yaml.safe_dump(spec))
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    yield graph_driver
    get_state().reset()


def _edge(source: str, target: str, ref: str) -> dict[str, Any]:
    return {"from_id": source, "to_id": target, "evidence_ref": ref, "source_ref": "controlled:gr-evref-b",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


async def _graph() -> None:
    from engine.handlers import handle_sync

    def intervention(cid: str) -> dict[str, Any]:
        return {"intervention_id": cid, "objective_id": "OBJ-1", "intervention_kind": "change"}

    batches = [
        ("objectives", [{"objective_id": "OBJ-1"}]),
        ("interventions", [intervention("C1"), intervention("C2")]),
        ("findings", [{"finding_id": "F-1", "finding_state": "open"}]),
        ("capabilities", [{"capability_id": cap} for cap in ("CAP-A", "CAP-B", "CAP-C", "CAP-D")]),
        ("resolves", [_edge("C1", "F-1", "controlled:resolves:C1"), _edge("C2", "F-1", "controlled:resolves:C2")]),
        ("blocks", [_edge("F-1", "CAP-A", "controlled:blocks:F-1")]),
        # CAP-B depends on CAP-A; the stored reference is not a namespaced ref.
        ("depends-on", [_edge("CAP-B", "CAP-A", "BAD REF")]),
        ("delivers", [_edge("C1", "CAP-C", "controlled:delivers:C1")]),
        # CAP-A depends on CAP-D: DEPENDS_ON walked outward, against its declared direction.
        ("depends-on", [_edge("CAP-A", "CAP-D", "controlled:depends-on:CAP-A")]),
    ]
    for entity_type, batch in batches:
        result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
        assert result["status"] == "success", result


async def _reach(cid: str) -> dict[str, Any]:
    from engine.handlers import handle_match

    request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "strategic_unblock", "top_n": 10}
    result = await handle_match(TENANT, request)
    (row,) = [r for r in result["candidates"] if r["candidate"]["intervention_id"] == cid]
    (contribution,) = [c for c in row["feature_contributions"] if c["feature_id"] == "downstream_reach"]
    return contribution


async def test_a_contribution_carries_the_refs_of_its_declared_edges(
    l9_org: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    await _graph()
    reach = await _reach("C1")
    # C1 -RESOLVES-> F-1 -BLOCKS-> CAP-A <-DEPENDS_ON- CAP-B, and C1 -DELIVERS-> CAP-C.
    # Not C2's RESOLVES and not CAP-A -DEPENDS_ON-> CAP-D: neither lies on a declared path.
    assert reach["evidence_refs"] == [
        "controlled:blocks:F-1",
        "controlled:delivers:C1",
        "controlled:resolves:C1",
    ]
    assert reach["evidence_refs_dropped"] == 1  # BAD REF: dropped, never rewritten


async def test_refs_are_capped_per_contribution(l9_org: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    monkeypatch.setattr(settings, "match_dimension_evidence_edges_limit", 2)
    await _graph()
    reach = await _reach("C1")
    assert reach["evidence_refs"] == ["controlled:blocks:F-1", "controlled:delivers:C1"]
    assert reach["evidence_refs_dropped"] == 1


async def test_flag_off_contributions_are_unchanged(l9_org: Any) -> None:
    await _graph()
    reach = await _reach("C1")
    assert reach["evidence_refs"] == []
    assert "evidence_refs_dropped" not in reach


async def test_flag_off_is_byte_identical_to_the_reproduction_record(engine: Any) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction


async def test_flag_on_without_a_declaration_is_byte_identical(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The frozen l9-org pack declares no evidence_edges, so the flag alone changes nothing."""
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction
