"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, withdrawal, m2-l9, gds, causal, match, withdrawal-activation]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWAL-ACTIVATION: the runbook's Set 2 step 3 end to end, on Neo4j Enterprise with GDS, with
``relationship_withdrawal_enabled`` and ``withdrawn_edges_excluded_enabled`` both on.

One relationship-evidence edge, ``(T1)-[:PRECEDES]->(T2)``, is asserted by relationship sync, then
withdrawn by sync, then reinstated by a strictly newer re-assertion. It feeds three readers:

* **match**: a ``type: traversal`` gate on PRECEDES admits T1 only through it;
* **GDS**: the Louvain job projects PRECEDES, so T1 and T2 share a community only through it;
* **causal attribution**: T2's outcome reaches the touchpoint T1 only over it
  (``T1 -PRECEDES-> T2 -RESULTED_IN-> outcome``).

Withdrawn, the edge counts in none of the three; reinstated, it counts in all three again.

Fixture: a variant of the neutral ``match-profile`` pack (tests/fixtures/match_profile), written to
a temporary root, with a PRECEDES edge, its relationship sync endpoint, the gate, a Louvain job
and causal edges.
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
REF = "synthetic:precedes:T1-T2"
JOB = "task_communities"


def _variant(root: Path) -> None:
    raw = yaml.safe_load(FIXTURE.read_text())
    raw["ontology"]["edges"].append(
        {"type": "PRECEDES", "from": "Task", "to": "Task", "direction": "DIRECTED"}
        | {"category": "transaction", "managedby": "sync"}
    )
    raw["ontology"]["nodes"][0]["properties"].append({"name": "community", "type": "int"})
    raw["sync"]["endpoints"].append(
        {"path": "/v1/sync/precedes", "targetedge": "PRECEDES", "fromnode": "Task", "tonode": "Task"}
        | {"batchstrategy": "UNWINDMERGE"}
    )
    raw["gates"].append(
        {"name": "precedes_work", "type": "traversal", "edgetype": "PRECEDES", "tonode": "Task"}
        | {"nullbehavior": "fail", "matchdirections": ["ready_work"]}
    )
    raw["gdsjobs"] = [
        {
            "name": JOB,
            "algorithm": "louvain",
            "schedule": {"type": "manual"},
            "projection": {"nodelabels": ["Task"], "edgetypes": ["PRECEDES"]},
            "writeproperty": "community",
        }
    ]
    raw["causal"] = {
        "enabled": True,
        "causal_edges": [
            {"edge_type": "PRECEDES", "source_label": "Task", "target_label": "Task", "temporal_validation": False},
            {"edge_type": "RESULTED_IN", "source_label": "Task", "target_label": "TaskOutcome"}
            | {"temporal_validation": False},
        ],
    }
    (root / TENANT).mkdir(parents=True)
    (root / TENANT / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))


def _edge(version: int) -> dict[str, Any]:
    return {"from_id": "T1", "to_id": "T2", "evidence_ref": REF, "source_ref": "synthetic:withdrawal-activation",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive",
            "evidence_version": version}  # fmt: skip


def _withdraw(version: int) -> dict[str, Any]:
    return {"relationship_type": "PRECEDES", "evidence_ref": REF, "from_id": "T1", "to_id": "T2",
            "evidence_version": version, "op": "withdraw", "reason": "source_invalidated"}  # fmt: skip


@pytest_asyncio.fixture
async def engine(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    from engine.boot import GraphLifecycle
    from engine.config.settings import Settings, settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    flags = {"relationship_withdrawal_enabled": True, "withdrawn_edges_excluded_enabled": True}
    Settings(**flags)  # the runbook's pair validates together
    _variant(tmp_path)
    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system"
    )
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": tmp_path,
        "gds_enabled": False,  # the job is run explicitly below, not on the boot scheduler
        "init_schema_at_boot_enabled": True,
        "relationship_sync_enabled": True,
        **flags,
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        for entity_type, batch in (
            ("goals", [{"goal_id": "G1"}]),
            ("tasks", [{"task_id": t, "effort": 20.0} for t in ("T1", "T2", "T3")]),
            ("serves", [_serves(t) for t in ("T1", "T2", "T3")]),
        ):
            result = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
            assert result["status"] == "success", result
        yield graph_driver
    finally:
        await lifecycle.shutdown()
        get_state().reset()


def _serves(task: str) -> dict[str, Any]:
    return {"from_id": task, "to_id": "G1", "evidence_ref": f"synthetic:serves:{task}", "source_ref": "synthetic",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


async def _sync_precedes(row: dict[str, Any]) -> str:
    from engine.handlers import handle_sync

    result = await handle_sync(TENANT, {"entity_type": "precedes", "batch": [row]})
    assert result["status"] == "success", result
    [ack] = result["relationship_rows"]
    return str(ack["outcome"])


async def _matched() -> list[str]:
    """Task ids the match ranks (only T1 can pass the PRECEDES gate)."""
    from engine.handlers import handle_match

    response = await handle_match(TENANT, dict(REQUEST))
    return sorted(row["candidate"]["task_id"] for row in response["candidates"] if row.get("eligible", True))


async def _communities(driver: Any) -> dict[str, Any]:
    from engine.gds.scheduler import GDSScheduler
    from engine.handlers import _require_deps

    _, loader = _require_deps()
    spec = loader.load_domain(TENANT)
    [job] = spec.gdsjobs
    result = await GDSScheduler(spec, driver).execute_job(job)
    assert result["status"] == "success", result
    rows = await driver.execute_query(
        cypher="MATCH (t:Task) RETURN t.task_id AS task, t.community AS community", parameters={}, database=TENANT
    )
    return {row["task"]: row["community"] for row in rows}


async def _attributed_touchpoints(driver: Any, outcome_id: str) -> list[str]:
    from engine.causal.attribution import AttributionCalculator
    from engine.handlers import _require_deps

    _, loader = _require_deps()
    result = await AttributionCalculator(driver, loader.load_domain(TENANT)).compute_attribution(outcome_id)
    return sorted(str(tp) for tp in result["touchpoints"])


async def test_a_withdrawn_edge_leaves_match_gds_and_attribution_until_reinstated(engine: Any) -> None:
    from engine.handlers import handle_outcomes

    assert await _sync_precedes(_edge(1)) == "created"
    outcome = await handle_outcomes(TENANT, {"match_id": "q_activation", "candidate_id": "T2", "outcome": "success"})

    # Asserted: the edge counts in all three readers.
    assert await _matched() == ["T1"]
    found = await _communities(engine)
    assert found["T1"] == found["T2"]
    assert "T1" in await _attributed_touchpoints(engine, outcome["outcome_id"])

    # Withdrawn by sync: marked, never deleted, and read by none of them.
    assert await _sync_precedes(_withdraw(2)) == "withdrawn"
    [edge] = await engine.execute_query(
        cypher="MATCH (:Task)-[r:PRECEDES {evidence_ref: $ref}]->(:Task) RETURN r._withdrawn AS withdrawn",
        parameters={"ref": REF},
        database=TENANT,
    )
    assert edge["withdrawn"] is True
    assert await _matched() == []
    found = await _communities(engine)
    assert found["T1"] != found["T2"]
    assert "T1" not in await _attributed_touchpoints(engine, outcome["outcome_id"])

    # Reinstated by a strictly newer re-assertion: it counts again everywhere.
    assert await _sync_precedes(_edge(3)) == "reinstated"
    assert await _matched() == ["T1"]
    found = await _communities(engine)
    assert found["T1"] == found["T2"]
    assert "T1" in await _attributed_touchpoints(engine, outcome["outcome_id"])
