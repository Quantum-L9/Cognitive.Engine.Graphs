"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, gds, node-similarity, tenant-scope, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D: ``gds_node_similarity_tenant_scoped_enabled`` runs a nodeSimilarity job once per tenant.

All Neo4j calls are mocked; ``tests/integration/test_gds_node_similarity_tenant_scope.py``
proves the relationships against a live GDS. Covered here:

* the flag ships off, and off the job's statements carry no tenant;
* the per-tenant plan: its own projection name, a staging clear and a swap that
  match ``$tenant``'s nodes only, and the database-wide plan's write statement;
* the projection compares only ``$tenant``'s nodes, lets a relationship point at a
  node stamped for another tenant, and honours the evidence switches Louvain honours;
* the run: this job's cross-tenant relationships are deleted once, each tenant gets
  the six statements with its own parameters, a node without a tenant is counted and
  never compared, the allowlist narrows the tenants, and one tenant's failure leaves
  the others written (``partial``).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock

import pytest

from engine.config.schema import GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec
from engine.config.settings import Settings, settings
from engine.gds.node_similarity import (
    OWNER_PROPERTY,
    WRITE_CYPHER,
    build_node_similarity_plan,
    build_tenant_node_similarity_plan,
    staging_edge_for,
    unscoped_output_cleanup_cypher,
)
from engine.gds.scheduler import (
    QUALIFIED_EVIDENCE_PARAMS,
    GDSScheduler,
    louvain_projection_cypher,
    tenant_projection_name,
)
from engine.state import get_state
from tests.unit.test_gds_scheduler import _minimal_spec

pytestmark = pytest.mark.unit

DB = "test-domain"
FLAG = "gds_node_similarity_tenant_scoped_enabled"
JOB = "site_similarity"
STAGE = staging_edge_for(JOB)
TENANT_ROWS = [{"tenant": "t-a", "nodes": 3}, {"tenant": "t-b", "nodes": 2}, {"tenant": None, "nodes": 4}]
PER_TENANT_MARKERS = [
    "gds.graph.exists",
    "staging_deleted",
    "gds.graph.project",
    "gds.nodeSimilarity.write",
    "relationships_deleted, relationships_written",
    "gds.graph.drop",
]


def _job(**overrides: Any) -> GDSJobSpec:
    fields: dict[str, Any] = {
        "name": JOB,
        "algorithm": "nodeSimilarity",
        "schedule": GDSJobScheduleSpec(type="manual"),
        "projection": GDSProjectionSpec(nodelabels=["Site", "Query"], edgetypes=["INTERACTED_WITH"]),
        "writeedge": "SIMILAR_TO",
        "writeproperty": "similarity",
    }
    fields.update(overrides)
    return GDSJobSpec(**fields)


def _driver(tenant_rows: list[dict[str, Any]] | None = None, failing_tenant: str | None = None) -> AsyncMock:
    rows = TENANT_ROWS if tenant_rows is None else tenant_rows

    async def _answer(cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None) -> Any:
        if "RETURN n._tenant AS tenant" in cypher:
            return rows
        if failing_tenant and (parameters or {}).get("tenant") == failing_tenant and "nodeSimilarity.write" in cypher:
            msg = "procedure failed"
            raise RuntimeError(msg)
        if "gds.nodeSimilarity.write" in cypher:
            return [{"nodesCompared": 3, "relationshipsWritten": 4}]
        if "relationships_deleted, relationships_written" in cypher:
            return [{"relationships_deleted": 1, "relationships_written": 4}]
        if "a._tenant <> b._tenant" in cypher:
            return [{"relationships_deleted": 2}]
        return []

    driver = AsyncMock()
    driver.execute_query = AsyncMock(side_effect=_answer)
    return driver


@pytest.fixture(autouse=True)
def _state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    get_state().reset()
    monkeypatch.setattr(settings, "gds_node_similarity_enabled", True)
    for flag in (
        "gds_projection_evidence_filter_enabled",
        "gds_projection_qualified_evidence_enabled",
        "withdrawn_edges_excluded_enabled",
        "relationship_withdrawal_enabled",
    ):
        monkeypatch.setattr(settings, flag, False)
    yield
    get_state().reset()


@pytest.fixture
def scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)


async def _run(driver: AsyncMock, job: GDSJobSpec | None = None) -> dict[str, Any]:
    job = job or _job()
    return await GDSScheduler(_minimal_spec([job], domain_id=DB), driver).execute_job(job)


def _calls(driver: AsyncMock) -> list[tuple[str, dict[str, Any]]]:
    return [(str(call.args[0]), call.kwargs["parameters"]) for call in driver.execute_query.call_args_list]


# ── The flag ──────────────────────────────────────────────────────────────────


def test_the_flag_ships_off() -> None:
    assert Settings.model_fields[FLAG].default is False


async def test_off_the_job_runs_once_and_carries_no_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    driver = _driver()
    result = await _run(driver)
    assert result["status"] == "success"
    assert "tenant_scoped" not in result
    calls = _calls(driver)
    assert [marker in statement for (statement, _), marker in zip(calls, PER_TENANT_MARKERS, strict=True)] == [True] * 6
    assert all("tenant" not in params and "$tenant" not in statement for statement, params in calls)
    assert all(params["graph_name"] == f"{JOB}_graph" for _, params in calls)


# ── The per-tenant plan ───────────────────────────────────────────────────────


def test_the_tenant_plan_scopes_the_clear_and_the_swap_and_keeps_the_write() -> None:
    base = build_node_similarity_plan(_job(), domain_id="example-domain")
    plan = build_tenant_node_similarity_plan(
        _job(),
        domain_id="example-domain",
        tenant="t-a",
        graph_name="g_t_a",
        project_cypher="PROJECT",
        projection_params={"as_of": "2026-12-20T00:00:00+00:00"},
    )
    assert plan.write_cypher == WRITE_CYPHER == base.write_cypher
    assert plan.config == base.config
    assert (plan.graph_name, plan.project_cypher) == ("g_t_a", "PROJECT")
    assert plan.params == {
        **base.params,
        "graph_name": "g_t_a",
        "tenant": "t-a",
        "as_of": "2026-12-20T00:00:00+00:00",
    }
    assert f"MATCH (a)-[s:{STAGE}]->()\nWHERE a._tenant = $tenant\nDELETE s" in plan.clear_staging_cypher
    assert "MATCH (a)-[old:SIMILAR_TO]->()" in plan.swap_cypher
    assert f"WHERE old.{OWNER_PROPERTY} = $job_id AND a._tenant = $tenant" in plan.swap_cypher
    assert f"MATCH (a)-[s:{STAGE}]->(b)\n  WHERE a._tenant = $tenant AND b._tenant = $tenant" in plan.swap_cypher
    assert f"r.{OWNER_PROPERTY} = $job_id, r._tenant = $tenant" in plan.swap_cypher
    assert "t-a" not in plan.clear_staging_cypher + plan.swap_cypher  # the tenant is a parameter


def test_the_cleanup_deletes_only_this_jobs_cross_tenant_relationships() -> None:
    cypher = unscoped_output_cleanup_cypher("SIMILAR_TO")
    assert "MATCH (a)-[old:SIMILAR_TO]->(b)" in cypher
    assert f"WHERE old.{OWNER_PROPERTY} = $job_id" in cypher
    assert "(a._tenant IS NULL OR b._tenant IS NULL OR a._tenant <> b._tenant)" in cypher
    with pytest.raises(ValueError, match="Invalid label"):
        unscoped_output_cleanup_cypher("SIMILAR TO")


@pytest.mark.parametrize("missing", ["writeedge", "writeproperty"])
def test_a_job_missing_a_write_target_has_no_tenant_plan(missing: str) -> None:
    with pytest.raises(ValueError, match=f"requires {missing!r}"):
        build_tenant_node_similarity_plan(
            _job(**{missing: None}),
            domain_id="example-domain",
            tenant="t-a",
            graph_name="g",
            project_cypher="P",
            projection_params={},
        )


# ── The projection ────────────────────────────────────────────────────────────


def test_the_projection_compares_one_tenant_and_leaves_the_target_open() -> None:
    cypher = louvain_projection_cypher(
        _job(), domain_id="example-domain", tenant_scoped=True, evidence_filter=False, shared_targets=True
    )
    assert "source._tenant = $tenant" in cypher
    assert "(r._tenant IS NULL OR r._tenant = $tenant)" in cypher
    assert "target._tenant" not in cypher
    # Louvain's own projection is unchanged: the target is the tenant's too.
    louvain = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=True, evidence_filter=False)
    assert "target._tenant = $tenant" in louvain
    assert louvain.replace("target._tenant = $tenant AND ", "") == cypher


async def test_the_evidence_switches_reach_the_projection(scoped: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "gds_projection_evidence_filter_enabled", True)
    monkeypatch.setattr(settings, "gds_projection_qualified_evidence_enabled", True)
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)  # the reader switch needs it
    monkeypatch.setattr(settings, "withdrawn_edges_excluded_enabled", True)
    driver = _driver()
    result = await _run(driver)
    assert (result["evidence_filter"], result["qualified_evidence"]) == (True, True)
    projections = [(statement, params) for statement, params in _calls(driver) if "gds.graph.project" in statement]
    assert len(projections) == 2
    for statement, params in projections:
        assert "datetime(r.expires_at) > datetime($as_of)" in statement
        assert "r.polarity = $qualified_polarity" in statement
        assert "r.assertion_status = $qualified_assertion_status" in statement
        assert "coalesce(r._withdrawn, false) = false" in statement
        assert QUALIFIED_EVIDENCE_PARAMS.items() <= params.items()
        assert "as_of" in params


# ── The run ───────────────────────────────────────────────────────────────────


async def test_each_tenant_gets_its_own_six_statements(scoped: None) -> None:
    driver = _driver()
    result = await _run(driver)

    assert result["status"] == "success", result
    assert result["tenant_scoped"] is True
    assert (result["tenants"], result["tenants_excluded"], result["unattributed_nodes"]) == (2, 0, 4)
    assert result["unscoped_relationships_deleted"] == 2
    assert (result["nodes_compared"], result["relationships_written"], result["relationships_deleted"]) == (6, 8, 2)
    assert [t["tenant"] for t in result["tenant_results"]] == ["t-a", "t-b"]
    assert "qualified_evidence" not in result

    calls = _calls(driver)
    assert all(call.kwargs["database"] == DB for call in driver.execute_query.call_args_list)
    assert "RETURN n._tenant AS tenant" in calls[0][0]
    assert "a._tenant <> b._tenant" in calls[1][0]
    assert calls[1][1] == {"job_id": JOB}
    for index, tenant in enumerate(("t-a", "t-b")):
        chunk = calls[2 + 6 * index : 8 + 6 * index]
        for (statement, params), marker in zip(chunk, PER_TENANT_MARKERS, strict=True):
            assert marker in statement
            assert params["tenant"] == tenant
            assert params["graph_name"] == tenant_projection_name(JOB, tenant)
            assert params["job_id"] == JOB
    assert len(calls) == 2 + 12
    assert tenant_projection_name(JOB, "t-a") != tenant_projection_name(JOB, "t-b")


async def test_one_tenants_failure_leaves_the_other_written(scoped: None) -> None:
    driver = _driver(failing_tenant="t-a")
    result = await _run(driver)

    assert result["status"] == "partial"
    assert result["error"] == "1 tenant run(s) failed"
    assert set(result["tenant_errors"]) == {"t-a"}
    assert [t["tenant"] for t in result["tenant_results"]] == ["t-b"]
    failed = [(statement, params) for statement, params in _calls(driver) if params.get("tenant") == "t-a"]
    assert not any("relationships_deleted, relationships_written" in statement for statement, _ in failed)
    assert "gds.graph.drop" in failed[-1][0]  # the failed tenant's projection is still dropped


async def test_every_tenant_failing_is_a_failed_job(scoped: None) -> None:
    driver = _driver(tenant_rows=[{"tenant": "t-a", "nodes": 3}], failing_tenant="t-a")
    result = await _run(driver)
    assert result["status"] == "failed"
    assert result["tenant_results"] == []


async def test_the_allowlist_narrows_the_tenants(scoped: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_state(), "_tenant_allowlist", {"t-b"})
    driver = _driver()
    result = await _run(driver)
    assert (result["tenants"], result["tenants_excluded"]) == (1, 1)
    assert {params["tenant"] for _, params in _calls(driver) if "tenant" in params} == {"t-b"}


async def test_no_tenant_means_nothing_is_written(scoped: None) -> None:
    driver = _driver(tenant_rows=[{"tenant": None, "nodes": 5}])
    result = await _run(driver)
    assert result["status"] == "skipped"
    assert (result["tenants"], result["unattributed_nodes"]) == (0, 5)
    assert len(_calls(driver)) == 1  # the tenant read only: no cleanup, no projection, no write


async def test_an_invalid_job_fails_before_any_query(scoped: None) -> None:
    driver = _driver()
    result = await _run(driver, _job(writeedge=None))
    assert result["status"] == "failed"
    driver.execute_query.assert_not_called()
