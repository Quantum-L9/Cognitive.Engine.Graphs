"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-org-s5, ceg-domain-neutral-dogfood, s5, outcomes]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD lane S5-OUT: the S5 outcome path on the L9 domain, on Neo4j Enterprise
through the engine handlers. ``l9-org-s5`` is the frozen ``l9-org-r`` pack plus an outcome node label
and an outcomes capability (``tests/unit/test_l9_org_s5_pack.py``), so S5 can record an outcome
without editing frozen S1/S3/S4/S4-R evidence.

1. Regression: on the S2R batches, ``l9-org-s5`` evaluates exactly as ``l9-org-r`` in both
   directions, apart from the tenant stamp. The label and the capability move no row.
2. Bound outcome (FIRST-PROOF section 8.2, PREREG F4): with GAP-4 coordinates and OUTCOME-BIND on, an
   outcome for a candidate chosen from a recorded ``match`` is written with the response's
   ``match_id`` and its ``evaluation_id`` / ``spec_digest`` pair, and reads back from the
   ``InterventionOutcome`` node.
3. A stale ``spec_digest`` is refused and nothing is written.
4. ``RESULTED_IN`` attaches the outcome to the chosen Intervention node.

The AG-04R flags are on in the test process only (FIRST-PROOF section 5), as in S3 and S2R.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
S2R = REPO / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2R"
S5_TENANT = "l9-org-s5"
OUTCOME_LABEL = "InterventionOutcome"
CHOSEN = "C2"  # any eligible candidate serves; C2 is the one S5 can implement in CEG alone
DIRECTION = "executable_now"


def _module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lower = _module("l9_org_s5_s2r_lower", S2R / "lower.py")
w = _module("l9_org_s5_witness", DESIGN_PACKS_ROOT / "l9-org" / "s3-witnesses" / "witness.py")
R_TENANT = lower.TENANT


def _batches() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (S2R / "batches.jsonl").read_text(encoding="utf-8").splitlines()[1:]]


@pytest.fixture
async def engine(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root holding the frozen l9-org-r pack and its l9-org-s5 overlay, both materialized."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    for tenant in (R_TENANT, S5_TENANT):
        (tmp_path / tenant).mkdir()
        shutil.copy(DESIGN_PACKS_ROOT / tenant / "spec.yaml", tmp_path / tenant / "spec.yaml")
        cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")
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
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    for tenant in (R_TENANT, S5_TENANT):
        for payload in _batches():
            result = await handle_sync(tenant, payload)
            assert result.get("status") == "success", (tenant, result)
    yield graph_driver
    await lifecycle.shutdown()
    get_state().reset()


def _request(direction: str) -> dict[str, Any]:
    return {"query": {"objective_id": w.OBJECTIVE}, "match_direction": direction, "top_n": 10}


def _untenanted(response: dict[str, Any], tenant: str) -> dict[str, Any]:
    """The response without its volatile fields and with each row's tenant stamp checked and removed."""
    out = w.normalized(response)
    rows = []
    for row in out["candidates"]:
        candidate = dict(row["candidate"])
        assert candidate.pop("_tenant", tenant) == tenant, candidate
        rows.append({**row, "candidate": candidate})
    return {**out, "candidates": rows}


async def _bound_match(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], dict[str, Any]]:
    """A recorded ``match`` on l9-org-s5 with coordinates and OUTCOME-BIND on, and the chosen row."""
    from engine.config.settings import settings
    from engine.handlers import handle_match

    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", True)
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    response = await handle_match(S5_TENANT, _request(DIRECTION))
    (row,) = [r for r in response["candidates"] if r["candidate"].get("intervention_id") == CHOSEN]
    assert row["eligible"] is True, row
    return response, row


async def _outcomes(graph: Any) -> list[dict[str, Any]]:
    return [
        rec["p"]
        for rec in await graph.execute_query(
            cypher=f"MATCH (o:{OUTCOME_LABEL}) RETURN properties(o) AS p", parameters={}, database=S5_TENANT
        )
    ]


async def test_overlay_evaluates_exactly_as_the_frozen_revision(engine: Any) -> None:
    from engine.handlers import handle_match

    for direction in w.DIRECTIONS:
        frozen = _untenanted(await handle_match(R_TENANT, _request(direction)), R_TENANT)
        overlay = _untenanted(await handle_match(S5_TENANT, _request(direction)), S5_TENANT)
        assert frozen["candidates"], direction
        assert overlay == frozen, direction


_BINDING = ("evaluation_id", "spec_digest")


async def test_bound_outcome_is_recorded_on_the_l9_domain(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import OutcomeVocabularyUndeclaredError, handle_outcomes

    response, _row = await _bound_match(monkeypatch)
    assert response["match_id"] == response["query_id"], response
    evaluation = response["evaluation"]
    payload = {
        "outcome_id": "s5-out-1",
        "match_id": response["match_id"],
        "candidate_id": CHOSEN,
        "outcome": "success",
        "evaluation_id": evaluation["evaluation_id"],
        "spec_digest": evaluation["spec_digest"],
    }
    # Why the overlay exists: the frozen revision declares no outcome label and refuses the write.
    with pytest.raises(OutcomeVocabularyUndeclaredError):
        await handle_outcomes(R_TENANT, {k: v for k, v in payload.items() if k not in _BINDING})
    result = await handle_outcomes(S5_TENANT, payload)
    assert result["status"] == "recorded", result

    (stored,) = await _outcomes(engine)
    assert stored["outcome_id"] == "s5-out-1"
    assert stored["match_id"] == response["match_id"]
    assert stored["candidate_id"] == CHOSEN
    assert stored["evaluation_id"] == evaluation["evaluation_id"]
    assert stored["spec_digest"] == evaluation["spec_digest"]


async def test_a_stale_spec_digest_is_refused_and_nothing_is_written(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import OutcomeEvaluationMismatchError, handle_outcomes

    response, _row = await _bound_match(monkeypatch)
    stale = "sha256:" + "0" * 64
    assert response["evaluation"]["spec_digest"] != stale
    payload = {
        "outcome_id": "s5-out-stale",
        "match_id": response["match_id"],
        "candidate_id": CHOSEN,
        "outcome": "success",
        "evaluation_id": response["evaluation"]["evaluation_id"],
        "spec_digest": stale,
    }
    with pytest.raises(OutcomeEvaluationMismatchError):
        await handle_outcomes(S5_TENANT, payload)
    assert await _outcomes(engine) == []


async def test_resulted_in_attaches_the_outcome_to_the_chosen_intervention(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import handle_outcomes

    response, _row = await _bound_match(monkeypatch)
    payload = {
        "outcome_id": "s5-out-edge",
        "match_id": response["match_id"],
        "candidate_id": CHOSEN,
        "outcome": "success",
        "evaluation_id": response["evaluation"]["evaluation_id"],
        "spec_digest": response["evaluation"]["spec_digest"],
    }
    assert (await handle_outcomes(S5_TENANT, payload))["status"] == "recorded"
    edges = await engine.execute_query(
        cypher=f"MATCH (c:Intervention)-[:RESULTED_IN]->(o:{OUTCOME_LABEL} {{outcome_id: $oid}}) "
        "RETURN c.intervention_id AS cid",
        parameters={"oid": "s5-out-edge"},
        database=S5_TENANT,
    )
    assert [rec["cid"] for rec in edges] == [CHOSEN]
