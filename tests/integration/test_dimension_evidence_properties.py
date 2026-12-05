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

GR-EVREF R3 part 3 on real Neo4j: a property-sourced dimension cites the record stored on the
candidate, through ``evidence_edges.properties`` and ``match_dimension_evidence_edges_enabled``.
Synthetic fixture: a temporary copy of the l9-org pack shape with a declared ``evidence_ref``
string property on Intervention (the frozen pack is not edited). A value that is not a
namespaced ref is dropped and counted, never rewritten; a candidate with no stored record cites
nothing.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tests.integration.test_l9_org_s3_evaluation import w

pytestmark = pytest.mark.integration
TENANT = "l9-org"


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
    intervention = next(n for n in spec["ontology"]["nodes"] if n["label"] == "Intervention")
    intervention["properties"].append({"name": "evidence_ref", "type": "string"})
    for dimension in spec["scoring"]["dimensions"]:
        if dimension["name"] == "effort_efficiency":
            dimension["evidence_edges"] = {"properties": ["evidence_ref"]}
    (tmp_path / TENANT).mkdir()
    (tmp_path / TENANT / "spec.yaml").write_text(yaml.safe_dump(spec))
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    yield graph_driver
    get_state().reset()


async def _effort() -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match, handle_sync

    def intervention(cid: str, ref: str | None) -> dict[str, Any]:
        row = {"intervention_id": cid, "objective_id": "OBJ-1", "intervention_kind": "change", "estimated_effort": 10.0}
        return {**row, "evidence_ref": ref} if ref is not None else row

    for entity_type, batch in (
        ("objectives", [{"objective_id": "OBJ-1"}]),
        ("interventions", [intervention("C1", "curated:Intervention:C1"), intervention("C2", "BAD REF"), intervention("C3", None)]),
    ):  # fmt: skip
        assert (await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch}))["status"] == "success"
    request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "strategic_unblock", "top_n": 10}
    rows = (await handle_match(TENANT, request))["candidates"]
    return {
        row["candidate"]["intervention_id"]: next(
            c for c in row["feature_contributions"] if c["feature_id"] == "effort_efficiency"
        )
        for row in rows
    }


async def test_a_property_sourced_value_cites_its_stored_record(l9_org: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    effort = await _effort()
    assert (effort["C1"]["evidence_refs"], effort["C1"]["evidence_refs_dropped"]) == (["curated:Intervention:C1"], 0)
    assert (effort["C2"]["evidence_refs"], effort["C2"]["evidence_refs_dropped"]) == ([], 1)  # never rewritten
    assert (effort["C3"]["evidence_refs"], effort["C3"]["evidence_refs_dropped"]) == ([], 0)  # no record: nothing


async def test_flag_off_contributions_are_unchanged(l9_org: Any) -> None:
    for contribution in (await _effort()).values():
        assert contribution["evidence_refs"] == []
        assert "evidence_refs_dropped" not in contribution
