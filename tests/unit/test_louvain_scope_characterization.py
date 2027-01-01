"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, characterization, gds, louvain, communitymatch, p-11, p-12, eie-ceg-conv]
owner: engine-team
status: active
--- /L9_META ---

CEG-P11-P12-DISPOSITION: characterization of EIE findings P-11 and P-12 on current code.

Evidence document: docs/evidence/p11-p12-louvain-disposition.md. These tests change
no behaviour; each pins one fact that document's dispositions rest on, without a
database (a recording driver and the compiled Cypher text only).

P-11 (Louvain scope):
* With every flag at its default, the projection is GDS's native
  ``gds.graph.project(name, labels, types)``: no tenant, expiry, withdrawn or
  polarity predicate can apply, and ``gds.louvain.write`` takes no weight.
* With ``gds_tenant_scoped_projection_enabled`` the Cypher projection is scoped to
  ``$tenant`` on both endpoints and the relationship; with
  ``gds_projection_evidence_filter_enabled`` expired relationships are left out;
  with ``withdrawn_edges_excluded(domain)`` withdrawn ones are.
* With ``gds_projection_qualified_evidence_enabled`` off (its default), in no flag
  combination does a projection filter on ``polarity`` or ``assertion_status``.
  No combination projects a relationship weight.
* LANE-D (fix option P-11 B): with ``gds_projection_qualified_evidence_enabled``
  the Cypher projection keeps only positive, observed evidence, in every
  combination of the other flags, and a default job is routed to it.
* Reachability inputs: ``gds_enabled`` defaults to True and a ``cron`` Louvain job is
  registered on the scheduler; ``manual`` jobs are not.

P-12 (``communitymatch``):
* With the singleton flag at its default, a null community scores 0.5, an equal one
  the declared ``bias`` and any other (a Louvain singleton included) 0.2.
* With ``communitymatch_singleton_as_unknown_enabled`` a singleton scores 0.5.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

import pytest

from engine.config.schema import DomainSpec, GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec, ScoringDimensionSpec
from engine.config.settings import settings
from engine.gds.scheduler import (
    QUALIFIED_EVIDENCE_PARAMS,
    GDSScheduler,
    louvain_projection_cypher,
    qualified_evidence_predicates,
)
from engine.scoring.assembler import ScoringAssembler

pytestmark = pytest.mark.unit

DB = "p11-p12-unit"
PROJECTION_FLAGS = (
    "gds_tenant_scoped_projection_enabled",
    "gds_projection_evidence_filter_enabled",
)
WITHDRAWN_FLAGS = ("relationship_withdrawal_enabled", "withdrawn_edges_excluded_enabled")
QUALIFIED_FLAG = "gds_projection_qualified_evidence_enabled"
QUALIFIED_PREDICATES = (
    "(r.polarity IS NULL OR r.polarity = $qualified_polarity)",
    "(r.assertion_status IS NULL OR r.assertion_status = $qualified_assertion_status)",
)
# Words that would show a negative-evidence or weight filter in a projection.
NEGATIVE_EVIDENCE_MARKERS = ("polarity", "assertion_status", "negative")
WEIGHT_MARKERS = ("relationshipWeightProperty", "relationshipProperties", "weight")


def _job(schedule: str = "manual") -> GDSJobSpec:
    """The PlasticOS fixture's ``louvain_community`` shape (Facility, TRANSACTED_WITH)."""
    return GDSJobSpec(
        name="louvain_community",
        algorithm="louvain",
        schedule=GDSJobScheduleSpec(type=schedule, cron="0 2 * * *" if schedule == "cron" else None),
        projection=GDSProjectionSpec(nodelabels=["Facility"], edgetypes=["TRANSACTED_WITH"]),
        writeproperty="community_id",
    )


def _spec(jobs: list[GDSJobSpec] | None = None, dimensions: list[dict[str, Any]] | None = None) -> DomainSpec:
    node = {"managedby": "sync", "matchdirection": "d1"}
    return DomainSpec(
        domain={"id": DB, "name": "P-11/P-12 characterization", "version": "0.0.1"},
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
    """Records every statement; Louvain calls answer with fixed statistics."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute_query(self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None):
        self.calls.append((cypher, dict(parameters or {})))
        if "gds.louvain" in cypher:
            return [{"communityCount": 1, "modularity": 0.0}]
        if "RETURN n._tenant AS tenant" in cypher:
            return [{"tenant": "t1", "nodes": 2}]
        return []

    def statements(self, marker: str) -> list[str]:
        return [cypher for cypher, _ in self.calls if marker in cypher]

    def parameters(self, marker: str) -> list[dict[str, Any]]:
        return [params for cypher, params in self.calls if marker in cypher]


@pytest.fixture
def flags(monkeypatch: pytest.MonkeyPatch):
    """Set the M2-L8, WITHDRAWN-READERS and LANE-D flags for one test; all default False."""

    def apply(
        *, tenant: bool = False, evidence: bool = False, withdrawn: bool = False, qualified: bool = False
    ) -> None:
        monkeypatch.setattr(settings, "gds_tenant_scoped_projection_enabled", tenant)
        monkeypatch.setattr(settings, "gds_projection_evidence_filter_enabled", evidence)
        monkeypatch.setattr(settings, QUALIFIED_FLAG, qualified)
        for flag in WITHDRAWN_FLAGS:
            monkeypatch.setattr(settings, flag, withdrawn)

    return apply


def _projection_statements(driver: RecordingDriver) -> list[str]:
    return driver.statements("gds.graph.project")


# ── P-11: defaults ───────────────────────────────────────────────────────────


def test_every_scope_and_evidence_flag_defaults_off() -> None:
    fields = type(settings).model_fields
    for flag in (*PROJECTION_FLAGS, *WITHDRAWN_FLAGS, QUALIFIED_FLAG, "communitymatch_singleton_as_unknown_enabled"):
        assert fields[flag].default is False, flag


@pytest.mark.asyncio
async def test_default_louvain_is_the_native_unscoped_unweighted_projection(flags: Any) -> None:
    flags()
    driver = RecordingDriver()
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "success"
    (project,) = _projection_statements(driver)
    # GDS native projection: every Facility node and TRANSACTED_WITH edge in the database.
    assert 'gds.graph.project($graph_name, ["Facility"], ["TRANSACTED_WITH"])' in project
    for marker in ("_tenant", "expires_at", "_withdrawn", *NEGATIVE_EVIDENCE_MARKERS, *WEIGHT_MARKERS):
        assert marker not in project, marker
    (write,) = driver.statements("gds.louvain.write")
    assert "{writeProperty: $write_prop}" in write
    for marker in WEIGHT_MARKERS:
        assert marker not in write, marker


# ── P-11: flag-gated scope and evidence state ────────────────────────────────


def test_tenant_flag_scopes_both_endpoints_and_the_relationship(flags: Any) -> None:
    flags(tenant=True)
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=True, evidence_filter=False)
    assert "source._tenant = $tenant" in cypher
    assert "target._tenant = $tenant" in cypher
    assert "(r._tenant IS NULL OR r._tenant = $tenant)" in cypher


def test_evidence_flag_leaves_out_expired_relationships(flags: Any) -> None:
    flags(evidence=True)
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=False, evidence_filter=True)
    assert "(r.expires_at IS NULL OR datetime(r.expires_at) > datetime($as_of))" in cypher
    assert "_tenant" not in cypher


def test_withdrawn_flags_leave_out_withdrawn_relationships(flags: Any) -> None:
    flags(withdrawn=True)
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=False, evidence_filter=False)
    assert "coalesce(r._withdrawn, false) = false" in cypher


@pytest.mark.asyncio
@pytest.mark.parametrize(("tenant", "evidence", "withdrawn"), list(itertools.product([False, True], repeat=3)))
async def test_no_flag_combination_filters_polarity_or_weights_edges(
    flags: Any, tenant: bool, evidence: bool, withdrawn: bool
) -> None:
    # LANE-D: holds with gds_projection_qualified_evidence_enabled off, its default.
    flags(tenant=tenant, evidence=evidence, withdrawn=withdrawn)
    driver = RecordingDriver()
    job = _job()

    await GDSScheduler(_spec([job]), driver).execute_job(job)

    projections = _projection_statements(driver)
    assert projections, "no projection was sent"
    for cypher in projections + driver.statements("gds.louvain"):
        for marker in (*NEGATIVE_EVIDENCE_MARKERS, *WEIGHT_MARKERS):
            assert marker not in cypher, (marker, tenant, evidence, withdrawn)


# ── LANE-D: qualified evidence only (fix option P-11 B) ──────────────────────


def test_qualified_predicates_admit_positive_observed_and_unmarked_edges() -> None:
    assert tuple(qualified_evidence_predicates("r")) == QUALIFIED_PREDICATES
    assert QUALIFIED_EVIDENCE_PARAMS == {"qualified_polarity": "positive", "qualified_assertion_status": "observed"}
    with pytest.raises(ValueError):
        qualified_evidence_predicates("r) DETACH DELETE (x")


def test_qualified_flag_leaves_out_negative_and_unobserved_relationships(flags: Any) -> None:
    flags(qualified=True)
    cypher = louvain_projection_cypher(_job(), domain_id="example-domain", tenant_scoped=False, evidence_filter=False)
    for predicate in QUALIFIED_PREDICATES:
        assert predicate in cypher
    for marker in ("_tenant", "expires_at", "_withdrawn"):
        assert marker not in cypher, marker


@pytest.mark.asyncio
async def test_qualified_flag_alone_routes_a_default_job_to_the_cypher_projection(flags: Any) -> None:
    flags(qualified=True)
    driver = RecordingDriver()
    job = _job()

    result = await GDSScheduler(_spec([job]), driver).execute_job(job)

    assert result["status"] == "success"
    assert result["qualified_evidence"] is True
    (project,) = _projection_statements(driver)
    assert "gds.graph.project($graph_name, source, target," in project
    for predicate in QUALIFIED_PREDICATES:
        assert predicate in project
    (bound,) = driver.parameters("gds.graph.project")
    assert QUALIFIED_EVIDENCE_PARAMS.items() <= bound.items()
    assert driver.statements("gds.louvain.write")


@pytest.mark.asyncio
@pytest.mark.parametrize(("tenant", "evidence", "withdrawn"), list(itertools.product([False, True], repeat=3)))
async def test_qualified_flag_filters_polarity_and_status_in_every_combination_and_never_weights(
    flags: Any, tenant: bool, evidence: bool, withdrawn: bool
) -> None:
    flags(tenant=tenant, evidence=evidence, withdrawn=withdrawn, qualified=True)
    driver = RecordingDriver()
    job = _job()

    await GDSScheduler(_spec([job]), driver).execute_job(job)

    projections = _projection_statements(driver)
    assert projections, "no projection was sent"
    for cypher in projections:
        for predicate in QUALIFIED_PREDICATES:
            assert predicate in cypher, (predicate, tenant, evidence, withdrawn)
    for bound in driver.parameters("gds.graph.project"):
        assert QUALIFIED_EVIDENCE_PARAMS.items() <= bound.items(), (tenant, evidence, withdrawn)
    for cypher in projections + driver.statements("gds.louvain"):
        for marker in WEIGHT_MARKERS:
            assert marker not in cypher, (marker, tenant, evidence, withdrawn)


# ── P-11: reachability inputs ────────────────────────────────────────────────


def test_gds_is_enabled_by_default() -> None:
    assert type(settings).model_fields["gds_enabled"].default is True


@pytest.mark.parametrize(("schedule", "registered"), [("cron", 1), ("manual", 0)])
def test_a_cron_louvain_job_is_registered_and_a_manual_one_is_not(
    monkeypatch: pytest.MonkeyPatch, schedule: str, registered: int
) -> None:
    scheduler = GDSScheduler(_spec([_job(schedule)]), RecordingDriver())
    seen: list[str] = []
    monkeypatch.setattr(scheduler, "_register_cron_job", lambda job_spec: seen.append(job_spec.name))

    scheduler.register_jobs()

    assert len(seen) == registered


# ── P-12: communitymatch values ──────────────────────────────────────────────

_CASE = re.compile(
    r"^CASE\s+WHEN candidate\.(?P<prop>\w+) IS NULL OR \$(?P<query>\w+) IS NULL(?P<singleton>.*?) THEN (?P<unknown>[\d.]+)\s+"
    r"WHEN candidate\.(?P=prop) = \$(?P=query) THEN (?P<equal>[\d.]+)\s+ELSE (?P<other>[\d.]+)\s+END$"
)


def _community_dim(bias: float | None) -> ScoringDimensionSpec:
    return ScoringDimensionSpec(
        name="community_match",
        source="candidateproperty",
        computation="communitymatch",
        candidateprop="community_id",
        queryprop="community_id",
        bias=bias,
        weightkey="w_community",
        defaultweight=0.1,
    )


def _score(compiled: str, candidate: int | None, query: int | None, *, singleton: bool) -> float:
    """Evaluate exactly the binary ``communitymatch`` CASE; anything else fails the parse.

    ``singleton`` is the truth of the compiled singleton predicate, when there is one.
    """
    match = _CASE.match(compiled.strip())
    assert match is not None, f"unexpected communitymatch shape: {compiled}"
    has_singleton = bool(match["singleton"].strip())
    if candidate is None or query is None or (has_singleton and singleton):
        return float(match["unknown"])
    if candidate == query:
        return float(match["equal"])
    return float(match["other"])


def _compile(bias: float | None) -> str:
    dim = _community_dim(bias)
    return ScoringAssembler(_spec(dimensions=[dim.model_dump()]))._compile_communitymatch(dim)


def test_default_communitymatch_branch_values(flags: Any) -> None:
    flags()
    compiled = _compile(0.92)  # the PlasticOS fixture's declared bias
    assert "COUNT" not in compiled  # no singleton predicate by default
    assert _score(compiled, None, 7, singleton=False) == 0.5  # null candidate community
    assert _score(compiled, 7, None, singleton=False) == 0.5  # null query community
    assert _score(compiled, 7, 7, singleton=False) == 0.92  # equal: the declared bias
    assert _score(compiled, 7, 3, singleton=False) == 0.2  # any other community


def test_an_undeclared_bias_is_the_legacy_1_5(flags: Any) -> None:
    flags()
    assert _score(_compile(None), 7, 7, singleton=False) == 1.5


def test_default_singleton_scores_mismatch_not_unknown(flags: Any) -> None:
    """P-12: a facility with no TRANSACTED_WITH edge is a one-member community after Louvain."""
    flags()
    compiled = _compile(0.92)
    before_louvain = _score(compiled, None, 3, singleton=False)
    after_louvain = _score(compiled, 11, 3, singleton=True)  # its own singleton id 11
    assert (before_louvain, after_louvain) == (0.5, 0.2)


def test_singleton_flag_scores_a_singleton_as_unknown(flags: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    flags()
    monkeypatch.setattr(settings, "communitymatch_singleton_as_unknown_enabled", True)
    compiled = _compile(0.92)
    assert "AND peer._tenant = candidate._tenant } = 1" in compiled
    assert _score(compiled, 11, 3, singleton=True) == 0.5
    assert _score(compiled, 7, 7, singleton=False) == 0.92
    assert _score(compiled, 7, 3, singleton=False) == 0.2


# ── planted self-checks: the markers and the parser can fire ─────────────────


def test_markers_fire_on_a_planted_weighted_polarity_projection() -> None:
    planted = (
        "MATCH (source)-[r]->(target) WHERE r.polarity = 'positive' "
        "WITH gds.graph.project($graph_name, source, target, {relationshipProperties: {weight: r.w}}) AS g"
    )
    assert any(marker in planted for marker in NEGATIVE_EVIDENCE_MARKERS)
    assert any(marker in planted for marker in WEIGHT_MARKERS)


def test_parser_rejects_a_shape_it_does_not_know() -> None:
    with pytest.raises(AssertionError, match="unexpected communitymatch shape"):
        _score("CASE WHEN true THEN 1.0 END", 1, 1, singleton=False)
