"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, gds, louvain, tenant-isolation, communitymatch]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY), no database:

* L8-4: with every M2-L8 flag off, ``_run_louvain`` sends main's statements,
  parameters and database byte for byte, and communitymatch compiles main's
  expression; the three flags default to False.
* L8-5: a tenant read that fails, or a projected node without ``_tenant``,
  sends no projection and no write; the reason is logged with counts only.
* The tenant-scoped run: one projection per (job, tenant), always dropped,
  community ids offset across tenants, a failing tenant makes the job partial.
* Projection Cypher: labels sanitized, values as ``$params``, evidence predicates
  one list (M2-L9 extends it).
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

import pytest

from engine.config.schema import DomainSpec, GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec, ScoringDimensionSpec
from engine.config.settings import settings
from engine.gds.scheduler import (
    GDSScheduler,
    louvain_projection_cypher,
    louvain_tenant_cypher,
    projection_evidence_predicates,
    tenant_community_base,
    tenant_projection_name,
)
from engine.scoring.assembler import ScoringAssembler
from engine.state import get_state

pytestmark = pytest.mark.unit

DB = "unit-domain"
FLAGS = (
    "gds_tenant_scoped_projection_enabled",
    "gds_projection_evidence_filter_enabled",
    "communitymatch_singleton_as_unknown_enabled",
)


def _job(**fields: Any) -> GDSJobSpec:
    return GDSJobSpec(
        name=fields.pop("name", "facility_communities"),
        algorithm="louvain",
        schedule=GDSJobScheduleSpec(type="manual"),
        projection=GDSProjectionSpec(
            nodelabels=fields.pop("nodelabels", ["Facility"]), edgetypes=fields.pop("edgetypes", ["TRANSACTED_WITH"])
        ),
        writeproperty="cluster",
        **fields,
    )


def _spec(jobs: list[GDSJobSpec] | None = None, dimensions: list[dict[str, Any]] | None = None) -> DomainSpec:
    node = {"managedby": "sync", "matchdirection": "d1"}
    return DomainSpec(
        domain={"id": DB, "name": "M2-L8 unit", "version": "0.0.1"},
        ontology={
            "nodes": [
                {**node, "label": "Facility", "candidate": True, "properties": [{"name": "fid", "type": "string"}]},
                {**node, "label": "Query", "queryentity": True, "properties": [{"name": "qid", "type": "string"}]},
            ],
            "edges": [
                {
                    "type": "TRANSACTED_WITH",
                    "from": "Facility",
                    "to": "Facility",
                    "direction": "DIRECTED",
                    "category": "transaction",
                    "managedby": "sync",
                }
            ],
        },
        matchentities={
            "candidate": [{"label": "Facility", "matchdirection": "d1"}],
            "queryentity": [{"label": "Query", "matchdirection": "d1"}],
        },
        queryschema={"matchdirections": ["d1"], "fields": []},
        traversal={"steps": []},
        gates=[],
        scoring={"dimensions": dimensions or []},
        gdsjobs=[j.model_dump() for j in (jobs or [])],
    )


class RecordingDriver:
    """Records every statement; answers by the first matching marker."""

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []
        self.answers = answers or {}

    async def execute_query(self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None):
        self.calls.append((cypher, dict(parameters or {}), database))
        for marker, answer in self.answers.items():
            if marker in cypher:
                if isinstance(answer, Exception):
                    raise answer
                return answer(parameters or {}) if callable(answer) else answer
        return []

    def statements(self, marker: str) -> list[tuple[str, dict[str, Any], str | None]]:
        return [call for call in self.calls if marker in call[0]]


@pytest.fixture
def allowlist() -> Any:
    state = get_state()
    previous = state._tenant_allowlist
    yield state
    state._tenant_allowlist = previous


# ── L8-4: flags off is main ──────────────────────────────────────────────────

# main 90a4ba5c engine/gds/scheduler.py _run_louvain, verbatim (indentation included).
MAIN_PRE_DROP = """
        CALL gds.graph.exists($graph_name) YIELD exists
        WITH exists WHERE exists
        CALL gds.graph.drop($graph_name) YIELD graphName
        RETURN graphName
        """
MAIN_PROJECT = """
        CALL gds.graph.project($graph_name, ["Facility"], ["TRANSACTED_WITH"])
        YIELD graphName, nodeCount, relationshipCount
        RETURN graphName, nodeCount, relationshipCount
        """
MAIN_LOUVAIN = """
            CALL gds.louvain.write($graph_name, {writeProperty: $write_prop})
            YIELD communityCount, modularity
            RETURN communityCount, modularity
            """
MAIN_DROP = "CALL gds.graph.drop($graph_name) YIELD graphName RETURN graphName"


def test_flags_default_off() -> None:
    for flag in FLAGS:
        assert type(settings).model_fields[flag].default is False, flag


@pytest.mark.asyncio
async def test_all_flags_off_sends_mains_louvain_statements_byte_for_byte() -> None:
    for flag in FLAGS:
        assert getattr(settings, flag) is False
    driver = RecordingDriver({"gds.louvain.write": [{"communityCount": 2, "modularity": 0.5}]})
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "success"
    pre = {"graph_name": "facility_communities_graph"}
    full = {**pre, "write_prop": "cluster"}
    assert driver.calls == [
        (MAIN_PRE_DROP, pre, DB),
        (MAIN_PROJECT, full, DB),
        (MAIN_LOUVAIN, full, DB),
        (MAIN_DROP, full, DB),
    ]


def _community_dim() -> ScoringDimensionSpec:
    return ScoringDimensionSpec(
        name="community",
        source="candidateproperty",
        computation="communitymatch",
        candidateprop="cluster",
        queryprop="community_id",
        weightkey="w_community",
        defaultweight=0.2,
    )


def test_singleton_flag_off_compiles_mains_communitymatch() -> None:
    dim = _community_dim()
    compiled = ScoringAssembler(_spec(dimensions=[dim.model_dump()]))._compile_communitymatch(dim)
    assert compiled == (
        "CASE "
        "  WHEN candidate.cluster IS NULL OR $community_id IS NULL THEN 0.5 "
        "  WHEN candidate.cluster = $community_id THEN 1.5 "
        "  ELSE 0.2 "
        "END"
    )


def test_singleton_flag_on_routes_a_one_member_community_to_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", True)
    dim = _community_dim()
    compiled = ScoringAssembler(_spec(dimensions=[dim.model_dump()]))._compile_communitymatch(dim)
    assert compiled == (
        "CASE "
        "  WHEN candidate.cluster IS NULL OR $community_id IS NULL"
        " OR COUNT { MATCH (peer:Facility) WHERE peer.cluster = candidate.cluster"
        " AND peer._tenant = candidate._tenant } = 1 THEN 0.5 "
        "  WHEN candidate.cluster = $community_id THEN 1.5 "
        "  ELSE 0.2 "
        "END"
    )


# ── Projection Cypher ────────────────────────────────────────────────────────


def test_tenant_projection_scopes_both_endpoints_and_the_relationship() -> None:
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=True, evidence_filter=False)
    assert cypher == (
        "MATCH (source) WHERE (source:Facility) AND source._tenant = $tenant\n"
        "OPTIONAL MATCH (source)-[r]->(target) WHERE type(r) IN $edge_types AND (target:Facility)"
        " AND target._tenant = $tenant AND (r._tenant IS NULL OR r._tenant = $tenant)\n"
        "WITH gds.graph.project($graph_name, source, target, {sourceNodeLabels: [label IN labels(source)"
        " WHERE label IN $node_labels], targetNodeLabels: [label IN labels(target) WHERE label IN $node_labels],"
        " relationshipType: type(r)}) AS g\n"
        "RETURN g.graphName AS graphName, g.nodeCount AS nodeCount, g.relationshipCount AS relationshipCount"
    )


def test_evidence_filter_is_one_predicate_list_on_the_relationship() -> None:
    predicates = projection_evidence_predicates("r")
    assert predicates == ["(r.expires_at IS NULL OR datetime(r.expires_at) > datetime($as_of))"]
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=False, evidence_filter=True)
    assert predicates[0] in cypher
    assert "$tenant" not in cypher


def test_labels_are_sanitized_and_wildcards_mean_any() -> None:
    injected = _job(nodelabels=["Facility) DETACH DELETE (x"])
    with pytest.raises(ValueError):
        louvain_projection_cypher(injected, domain_id="example-domain", tenant_scoped=True, evidence_filter=False)
    cypher = louvain_projection_cypher(
        _job(nodelabels=["*"], edgetypes=["*"]), domain_id="example-domain", tenant_scoped=False, evidence_filter=True
    )
    assert "type(r) IN" not in cypher
    assert "sourceNodeLabels: labels(source)" in cypher
    assert louvain_tenant_cypher(_job(nodelabels=["*"])).startswith("MATCH (n) WHERE true\n")


def test_projection_names_are_unique_per_job_and_tenant() -> None:
    names = {tenant_projection_name(job, tenant) for job in ("j1", "j2") for tenant in ("a", "b", "a b")}
    assert len(names) == 6
    assert all(name.startswith(("j1_graph_t", "j2_graph_t")) for name in names)
    assert "a b" not in "".join(names)


# ── L8-5: undeterminable tenant set fails closed ─────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tenant_answer",
    [
        RuntimeError("Neo.ClientError.Statement.SyntaxError"),
        [{"tenant": "a", "nodes": 3}, {"tenant": None, "nodes": 2}],
    ],
    ids=["tenant-read-failed", "unattributed-nodes"],
)
async def test_undeterminable_tenant_set_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tenant_answer: Any
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    driver = RecordingDriver({"RETURN n._tenant AS tenant": tenant_answer})
    job = _job()

    with caplog.at_level(logging.WARNING, logger="engine.gds.scheduler"):
        result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "failed"
    assert result["error"].startswith("tenant set undeterminable for job facility_communities")
    assert [call[0] for call in driver.calls] == [louvain_tenant_cypher(job)]  # no projection, no write
    assert any("tenant set undeterminable" in record.getMessage() for record in caplog.records)


# ── Tenant-scoped run ────────────────────────────────────────────────────────


def _tenant_driver(fail_tenant: str | None = None) -> RecordingDriver:
    counts = {"a": 2, "b": 3, "c": 1}

    def mutate(params: dict[str, Any]) -> list[dict[str, Any]]:
        if params["tenant"] == fail_tenant:
            msg = "injected mutate failure"
            raise RuntimeError(msg)
        return [{"communityCount": counts[params["tenant"]], "modularity": 0.4}]

    return RecordingDriver(
        {
            "RETURN n._tenant AS tenant": [{"tenant": t, "nodes": 4} for t in ("b", "a", "c")],
            "gds.louvain.mutate": mutate,
            "gds.graph.nodeProperty.stream": [{"written": 4}],
        }
    )


@pytest.mark.asyncio
async def test_each_allowlisted_tenant_is_projected_written_and_dropped_with_offset_ids(
    monkeypatch: pytest.MonkeyPatch, allowlist: Any
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    allowlist._tenant_allowlist = {"a", "b"}
    driver = _tenant_driver()
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "success"
    assert result["tenants"] == 2
    assert result["tenants_excluded"] == 1
    assert result["communities"] == 5
    writes = driver.statements("gds.graph.nodeProperty.stream")
    assert [(w[1]["tenant"], w[1]["offset"]) for w in writes] == [
        ("a", tenant_community_base("a")),
        ("b", tenant_community_base("b")),
    ]
    assert all(w[1]["graph_name"] == tenant_projection_name(job.name, w[1]["tenant"]) for w in writes)
    assert "c" not in {call[1].get("tenant") for call in driver.calls}
    drops = [call[1]["graph_name"] for call in driver.statements("CALL gds.graph.drop($graph_name, false)")]
    assert drops == [tenant_projection_name(job.name, "a"), tenant_projection_name(job.name, "b")]
    assert "SET n.cluster = $offset + toInteger(propertyValue)" in writes[0][0]
    assert "WHERE n._tenant = $tenant" in writes[0][0]


@pytest.mark.asyncio
async def test_a_failing_tenant_is_partial_and_its_projection_is_still_dropped(
    monkeypatch: pytest.MonkeyPatch, allowlist: Any
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    allowlist._tenant_allowlist = None
    driver = _tenant_driver(fail_tenant="b")
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "partial"
    assert sorted(result["tenant_errors"]) == ["b"]
    assert [t["tenant"] for t in result["tenant_results"]] == ["a", "c"]
    # Each tenant's range is its own: the failed tenant b shifts nobody's ids.
    assert [t["community_offset"] for t in result["tenant_results"]] == [
        tenant_community_base("a"),
        tenant_community_base("c"),
    ]
    drops = [call[1]["graph_name"] for call in driver.statements("CALL gds.graph.drop($graph_name, false)")]
    assert tenant_projection_name(job.name, "b") in drops
    assert len(drops) == 3


@pytest.mark.asyncio
async def test_no_allowlisted_tenant_is_skipped_without_a_projection(
    monkeypatch: pytest.MonkeyPatch, allowlist: Any
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    allowlist._tenant_allowlist = {"z"}
    driver = _tenant_driver()
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "skipped"
    assert result["tenants_excluded"] == 3
    assert len(driver.calls) == 1


# ── Review findings on #665 (Codex P2) ───────────────────────────────────────


def test_tenant_community_ranges_are_disjoint_and_above_native_ids() -> None:
    bases = [tenant_community_base(f"tenant-{i}") for i in range(500)]
    assert len(set(bases)) == len(bases)
    assert all(base >= 2**31 and base % 2**31 == 0 for base in bases)
    assert max(bases) + 2**31 <= 2**63 - 1  # fits a Neo4j integer
    # The documented derivation: slot from the first 8 bytes of sha256(tenant), never another tenant.
    slot = int.from_bytes(hashlib.sha256(b"a").digest()[:8], "big") % (2**31 - 1) + 1
    assert tenant_community_base("a") == slot * 2**31


@pytest.mark.asyncio
async def test_colliding_tenant_ranges_write_nothing(monkeypatch: pytest.MonkeyPatch, allowlist: Any) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    monkeypatch.setattr("engine.gds.scheduler.tenant_community_base", lambda tenant: 2**31)
    allowlist._tenant_allowlist = None
    driver = _tenant_driver()
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "failed"
    assert "share a community id range" in result["error"]
    assert len(driver.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fail_tenant", "tenants", "expected"),
    [("b", None, "partial"), ("a", {"a"}, "failed")],
    ids=["one-tenant-failed-each-run", "every-tenant-failed-each-run"],
)
async def test_stability_runs_keep_tenant_failure_status(
    monkeypatch: pytest.MonkeyPatch, allowlist: Any, fail_tenant: str, tenants: set[str] | None, expected: str
) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    allowlist._tenant_allowlist = tenants
    driver = _tenant_driver(fail_tenant=fail_tenant)
    job = _job(stability_runs=3)

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == expected


@pytest.mark.asyncio
async def test_stability_runs_with_no_tenant_are_skipped(monkeypatch: pytest.MonkeyPatch, allowlist: Any) -> None:
    monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", True)
    allowlist._tenant_allowlist = {"z"}
    driver = _tenant_driver()
    job = _job(stability_runs=3)

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "skipped"
    assert len(driver.calls) == 1
