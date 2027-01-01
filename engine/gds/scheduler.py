"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [gds, scheduler, louvain]
owner: engine-team
status: active
--- /L9_META ---

engine/gds/scheduler.py
APScheduler-based background job execution for graph algorithms.
Manages Louvain community detection, co-occurrence, reinforcement
learning edge weights, and temporal recency pruning.

All algorithms execute real Cypher against Neo4j — no stubs.

Domain neutrality (Stage 2, R01): every node label, relationship type and
property name an algorithm touches comes from the job spec (``projection``,
``sourceedge``, ``writeedge``, ``writeto``, ``writeproperties``) or the domain
ontology. There is no built-in vocabulary. A job that needs a value its spec
does not declare fails explicitly with a ``ValueError`` naming the job and the
missing key; it never falls back to a built-in recipe.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
from collections import Counter, defaultdict, deque
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from engine.config.schema import AggregationStrategy, DomainSpec, EdgeCategory, GDSJobSpec
from engine.config.structural_vocabulary import (
    STRUCTURAL_DEFECT_PREFIX,
    UndeclaredStructuralPropertyError,
    declared,
)
from engine.config.structural_vocabulary import required as structural_required
from engine.gds.cron import crontab_trigger
from engine.gds.node_similarity import (
    LIVE_PROJECT_CYPHER,
    NODE_SIMILARITY_ALGORITHM,
    NODE_SIMILARITY_ALGORITHMS,
    OWNER_PROPERTY,
    PROJECT_CYPHER,
    NodeSimilarityPlan,
    build_node_similarity_plan,
    build_tenant_node_similarity_plan,
    unscoped_output_cleanup_cypher,
)
from engine.gds.staleness import next_fire_after
from engine.graph.driver import GraphDriver
from engine.utils.security import cypher_number, sanitize_label
from engine.utils.withdrawn_edges import live_edge, live_path, withdrawn_edges_excluded

# S2-10: EdgeCategory → recommended GDS configuration mapping.
# Paper: different relation types benefit from different algorithms/aggregation.
_EDGE_CATEGORY_DEFAULTS: dict[str, dict[str, str]] = {
    EdgeCategory.TRANSACTION: {"algorithm": "reinforcement", "aggregation": "attention_weighted"},
    EdgeCategory.CAPABILITY: {"algorithm": "louvain", "aggregation": "mean"},
    EdgeCategory.TAXONOMY: {"algorithm": "louvain", "aggregation": "mean"},
    EdgeCategory.MARKET: {"algorithm": "cooccurrence", "aggregation": "attention_weighted"},
    EdgeCategory.CONTEXT: {"algorithm": "temporalrecency", "aggregation": "sample_aggregate"},
    EdgeCategory.REFERRAL: {"algorithm": "reinforcement", "aggregation": "attention_weighted"},
    EdgeCategory.INTENT: {"algorithm": "cooccurrence", "aggregation": "attention_weighted"},
    EdgeCategory.PRECOMPUTED: {"algorithm": "louvain", "aggregation": "mean"},
    EdgeCategory.EXCLUSION: {"algorithm": "louvain", "aggregation": "mean"},
}

logger = logging.getLogger(__name__)

_MAX_HISTORY_SIZE = 1000

# Algorithms execute_job dispatches. A job naming anything else has nothing to run.
_KNOWN_ALGORITHMS: frozenset[str] = frozenset(
    {
        "louvain",
        "cooccurrence",
        "reinforcement",
        "temporalrecency",
        "geoproximity",
        "equipmentsync",
        "feedback_recalculation",
        "causal_chain_scoring",
        *NODE_SIMILARITY_ALGORITHMS,
    }
)


# ── M2-L8: tenant-scoped / evidence-filtered Louvain projection ──────────────
# GDS Cypher aggregation projection `gds.graph.project(graphName, sourceNode,
# targetNode, dataConfig, configuration)` (GDS 2.6 manual, "Projecting graphs
# using Cypher"; verified on GDS 2.6.2 / Neo4j 5.18.1). A null target (from the
# OPTIONAL MATCH) projects the source as an unconnected node, as the native
# projection projects an edgeless node of a listed label.

_LOUVAIN_MUTATE_PROPERTY = "m2l8_community"
# Server messages for a projection that is already gone (drop of a missing graph).
_GRAPH_ABSENT_MARKERS = ("not found", "does not exist")  # in-memory only; dropped with the projection


class TenantSetUndeterminableError(ValueError):
    """M2-L8: the tenants a Louvain job would write cannot be established; nothing is written."""


def _label_predicate(var: str, labels: list[str]) -> str:
    """``(var:A OR var:B)`` over sanitized labels; ``true`` for the native wildcard ``*``."""
    if "*" in labels:
        return "true"
    return "(" + " OR ".join(f"{var}:{sanitize_label(label)}" for label in labels) + ")"


def _projected_labels(var: str, labels: list[str]) -> str:
    """The node's labels the job projects (only the listed ones, as the native projection does)."""
    if "*" in labels:
        return f"labels({var})"
    return f"[label IN labels({var}) WHERE label IN $node_labels]"


def _live_t(domain_id: str) -> str:
    """WITHDRAWN-READERS: `` AND`` the source edge ``t`` is not withdrawn, or nothing (flag off)."""
    return f" AND {live_edge('t')}" if withdrawn_edges_excluded(domain_id) else ""


def _live_path_clause(domain_id: str) -> str:
    """WITHDRAWN-READERS: `` WHERE`` no edge of ``path`` is withdrawn, or nothing (flag off)."""
    return f" WHERE {live_path('path')}" if withdrawn_edges_excluded(domain_id) else ""


def withdrawn_in_projection_cypher(job_spec: GDSJobSpec) -> str:
    """Whether a relationship the job's native projection would read is withdrawn, as one row.

    The same labels and types as the projection, in the job's own database. ``NOT`` of the readers' shared
    predicate, so a mark with any value a reader skips is found here too. ``EXISTS`` stops at the first one.
    """
    types = job_spec.projection.edgetypes
    of_types = "" if "*" in types else ":" + "|".join(sanitize_label(edge) for edge in types)
    labels = job_spec.projection.nodelabels
    where = [f"NOT ({live_edge('r')})", _label_predicate("source", labels), _label_predicate("target", labels)]
    return (
        "RETURN EXISTS { MATCH (source)-[r" + of_types + "]->(target)\nWHERE " + " AND ".join(where) + " } AS withdrawn"
    )


def projection_evidence_predicates(rel: str) -> list[str]:
    """Conditions a relationship's evidence state must meet to be projected.

    One list, so a later evidence state (M2-L9 withdrawn evidence) is one more
    entry, not a reshaped projection. ``expires_at`` is the ISO-8601 string with
    a UTC offset sync writes (``engine/sync/generator.py`` ``_row_expiry``).
    """
    return [f"({rel}.expires_at IS NULL OR datetime({rel}.expires_at) > datetime($as_of))"]


# LANE-D: the evidence a community may be built from, bound as ``$parameters`` (C-009).
QUALIFIED_EVIDENCE_PARAMS: dict[str, str] = {
    "qualified_polarity": "positive",
    "qualified_assertion_status": "observed",
}


def qualified_evidence_only() -> bool:
    """Whether a Louvain projection keeps only positive, observed evidence (LANE-D flag)."""
    from engine.config.settings import settings

    return bool(settings.gds_projection_qualified_evidence_enabled)


def qualified_evidence_predicates(rel: str) -> list[str]:
    """Conditions a relationship's evidence must meet to shape a community (LANE-D, P-11 option B).

    Relationship evidence sync writes ``polarity`` and ``assertion_status`` on
    every edge it creates (``engine/sync/generator.py`` ``validate_relationship_batch``).
    Scoring already admits only positive evidence
    (``engine/scoring/evidence_priority.py`` ``_contribution``); this is the same
    rule for the projection. An edge that carries neither property was not
    written by relationship evidence sync and keeps today's handling. The two
    values are ``QUALIFIED_EVIDENCE_PARAMS``, which the caller binds.
    """
    variable = sanitize_label(rel)
    return [
        f"({variable}.polarity IS NULL OR {variable}.polarity = $qualified_polarity)",
        f"({variable}.assertion_status IS NULL OR {variable}.assertion_status = $qualified_assertion_status)",
    ]


def louvain_tenant_cypher(job_spec: GDSJobSpec) -> str:
    """Every ``_tenant`` value among the job's projected nodes, with its node count (null included)."""
    return (
        "MATCH (n) WHERE " + _label_predicate("n", job_spec.projection.nodelabels) + "\n"
        "RETURN n._tenant AS tenant, count(*) AS nodes"
    )


def louvain_projection_cypher(
    job_spec: GDSJobSpec,
    *,
    domain_id: str,
    tenant_scoped: bool,
    evidence_filter: bool,
    shared_targets: bool = False,
) -> str:
    """Cypher aggregation projection of the job's labels and types, optionally per tenant and evidence state.

    Tenant-scoped: the source and target carry ``_tenant = $tenant`` and a
    relationship's own ``_tenant``, when present, is the same tenant.
    ``shared_targets`` (LANE-D, nodeSimilarity) drops the condition on the
    target: the node a tenant's relationship points at may be reference data
    child sync stamped for another tenant, and it only identifies a neighbour.
    """
    labels = job_spec.projection.nodelabels
    types = job_spec.projection.edgetypes
    source_where = [_label_predicate("source", labels)]
    rel_where = [_label_predicate("target", labels)]
    if "*" not in types:
        rel_where.insert(0, "type(r) IN $edge_types")
    if tenant_scoped:
        source_where.append("source._tenant = $tenant")
        if not shared_targets:
            rel_where.append("target._tenant = $tenant")
        rel_where.append("(r._tenant IS NULL OR r._tenant = $tenant)")
    if evidence_filter:
        rel_where += projection_evidence_predicates("r")
    if withdrawn_edges_excluded(domain_id):
        rel_where.append(live_edge("r"))  # WITHDRAWN-READERS: a withdrawn edge shapes no community
    if qualified_evidence_only():
        rel_where += qualified_evidence_predicates("r")  # LANE-D: nor does negative or unobserved evidence
    data_config = (
        f"{{sourceNodeLabels: {_projected_labels('source', labels)}, "
        f"targetNodeLabels: {_projected_labels('target', labels)}, relationshipType: type(r)}}"
    )
    return (
        "MATCH (source) WHERE " + " AND ".join(source_where) + "\n"
        "OPTIONAL MATCH (source)-[r]->(target) WHERE " + " AND ".join(rel_where) + "\n"
        "WITH gds.graph.project($graph_name, source, target, " + data_config + ") AS g\n"
        "RETURN g.graphName AS graphName, g.nodeCount AS nodeCount, g.relationshipCount AS relationshipCount"
    )


def louvain_tenant_write_cypher(write_prop: str) -> str:
    """Write this run's community (offset) onto the projected nodes of ``$tenant`` only."""
    return (
        "CALL gds.graph.nodeProperty.stream($graph_name, $mutate_prop) YIELD nodeId, propertyValue\n"
        "WITH gds.util.asNode(nodeId) AS n, propertyValue\n"
        "WHERE n._tenant = $tenant\n"
        f"SET n.{sanitize_label(write_prop)} = $offset + toInteger(propertyValue)\n"
        "RETURN count(n) AS written"
    )


_TENANT_COMMUNITY_SPAN = 1 << 31  # community ids a tenant can hold; Louvain's consecutive ids stay below it


def tenant_community_base(tenant: str) -> int:
    """First community id of ``tenant``'s range: ``slot * 2**31``, slot in [1, 2**31 - 1] from sha256.

    A tenant's ids depend on its id alone, never on which other tenants ran or
    failed, so ids a failed tenant keeps from an earlier run cannot be reused by
    another tenant. Slot 0 is never used: ids a native (flag-off) run wrote are
    below 2**31 and cannot meet a tenant range. Two present tenants sharing a
    slot fail the job closed (``GDSScheduler._louvain_tenants``).
    """
    digest = int.from_bytes(hashlib.sha256(tenant.encode()).digest()[:8], "big")
    return (digest % (_TENANT_COMMUNITY_SPAN - 1) + 1) * _TENANT_COMMUNITY_SPAN


def tenant_projection_name(job_name: str, tenant: str) -> str:
    """Unique per (job, tenant); the tenant id enters only as a digest."""
    return f"{sanitize_label(job_name)}_graph_t{hashlib.sha256(tenant.encode()).hexdigest()[:16]}"


def _algorithm_dag_edges(
    jobs: list[GDSJobSpec], job_map: dict[str, GDSJobSpec]
) -> tuple[dict[str, int], dict[str, list[str]]]:
    in_degree: dict[str, int] = {j.algorithm: 0 for j in jobs}
    dependents: dict[str, list[str]] = defaultdict(list)
    for job in jobs:
        deps = job.depends_on if job.depends_on else []
        for dep in deps:
            if dep in job_map:
                in_degree[job.algorithm] += 1
                dependents[dep].append(job.algorithm)
            else:
                logger.warning(
                    "Job '%s' depends on unknown algorithm '%s'; ignoring dependency",
                    job.name,
                    dep,
                )
    return in_degree, dependents


def _job_dag_edges(job_map: dict[str, GDSJobSpec], names: list[str]) -> tuple[dict[str, int], dict[str, list[str]]]:
    by_algorithm: dict[str, list[str]] = defaultdict(list)
    for name in names:
        by_algorithm[job_map[name].algorithm].append(name)
    in_degree: dict[str, int] = dict.fromkeys(names, 0)
    dependents: dict[str, list[str]] = defaultdict(list)
    for name in names:
        job = job_map[name]
        for dep in job.depends_on or []:
            providers = by_algorithm.get(dep)
            if not providers:
                logger.warning(
                    "Job '%s' depends on unknown algorithm '%s'; ignoring dependency",
                    job.name,
                    dep,
                )
                continue
            for provider in providers:
                in_degree[name] += 1
                dependents[provider].append(name)
    return in_degree, dependents


def _kahn_waves(
    job_map: dict[str, GDSJobSpec],
    in_degree: dict[str, int],
    dependents: dict[str, list[str]],
    *,
    order: dict[str, int] | None = None,
) -> list[list[GDSJobSpec]]:
    waves: list[list[GDSJobSpec]] = []
    queue = [key for key, deg in in_degree.items() if deg == 0]
    while queue:
        waves.append([job_map[key] for key in queue])
        next_queue: list[str] = []
        for key in queue:
            for dependent in dependents[key]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    next_queue.append(dependent)
        queue = sorted(next_queue, key=order.__getitem__) if order is not None else next_queue
    return waves


class GDSScheduler:
    """
    Schedules and executes GDS jobs defined in domain spec YAML.

    Supported algorithms:
        - louvain: Community detection via GDS Louvain
        - cooccurrence: Bipartite projection → co-occurrence edges
        - reinforcement: Outcome-weighted positive/negative edge scoring over a
          declared interaction edge
        - temporalrecency: Recency-decay overlay edge creation + pruning over a
          declared interaction edge
        - geoproximity: Haversine distance-based proximity edges
        - equipmentsync: Boolean property → edge to a declared type node
          (the algorithm id is historical; the vocabulary is the job spec's)
        - nodeSimilarity (alias node_similarity): GDS node similarity over the job's projection,
          written as ``writeedge`` relationships scored in ``writeproperty``
          (gated by ``gds_node_similarity_enabled``; see node_similarity.py)

    Dependencies (``gds_dependency_barrier_enabled``, CEG-NATIVE-CLOSURE-001
    F04): ``depends_on`` names algorithms; every declared job running one of
    them is a provider. A dependent job — fired by cron or ``trigger_job`` —
    starts its graph effect only when every provider has no run in flight, no
    cron fire due since its last start, and a latest attempt of ``success``.
    While a provider runs or is due the dependent waits, at most
    ``dependency_wait_timeout_sec``; otherwise it records ``blocked`` with the
    unsatisfied providers and writes nothing. A dependency on an undeclared
    algorithm, a dependency cycle, and any job downstream of either are
    ``refused``: never cron-registered, and refused on manual trigger.
    Provider state is this scheduler's own (it starts empty, like the job
    history), so after a restart a dependent waits for its providers' next
    successful run. A job counts as running from the moment it is triggered,
    including while it waits on its own providers, and once per concurrent
    attempt; a run cancelled after its effect started records ``cancelled``.
    """

    # Upper bound on how long a dependent job waits for a running or due provider.
    dependency_wait_timeout_sec: float = 3600.0

    def __init__(self, domain_spec: DomainSpec, graph_driver: GraphDriver):
        self.domain_spec = domain_spec
        self.graph_driver = graph_driver
        self.scheduler = AsyncIOScheduler()
        self._job_history: deque[dict[str, Any]] = deque(maxlen=_MAX_HISTORY_SIZE)
        self._history_lock = asyncio.Lock()
        # F04 run-time barrier state, keyed by job name.
        self._state_changed = asyncio.Condition()
        self._in_flight: Counter[str] = Counter()
        self._last_started: dict[str, datetime] = {}
        self._last_attempt_status: dict[str, str] = {}
        self._started_at: datetime | None = None
        # Attempts are numbered at entry; only the latest-started attempt of a
        # job sets its status, so an older attempt finishing last cannot hide a
        # newer one's failure.
        self._attempt_seq = 0
        self._status_seq: dict[str, int] = {}
        self._refused_jobs: dict[str, str] | None = None

    @property
    def refused_jobs(self) -> dict[str, str]:
        """F04: declared jobs that can never execute, by name, with the reason (computed once)."""
        if self._refused_jobs is None:
            self._refused_jobs = self.dependency_refusals(list(self.domain_spec.gdsjobs))
        return self._refused_jobs

    @staticmethod
    def _get_job_parameter(job_spec: GDSJobSpec, param_name: str, default: float) -> float:
        """Extract a numeric parameter from job_spec.writeproperties."""
        if not job_spec.writeproperties:
            return default
        for prop in job_spec.writeproperties:
            if param_name in prop:
                try:
                    return float(prop[param_name])
                except (ValueError, TypeError):
                    logger.warning(f"Invalid {param_name} in job {job_spec.name}, using default")
                    return default
        return default

    @staticmethod
    def _get_job_setting(job_spec: GDSJobSpec, key: str) -> Any | None:
        """Return a named entry from ``job_spec.writeproperties``, or None."""
        for prop in job_spec.writeproperties or []:
            if key in prop:
                return prop[key]
        return None

    @staticmethod
    def _declared_job_setting(job_spec: GDSJobSpec, key: str, kind: str) -> str:
        """A structural ``writeproperties`` entry the domain must declare (Stage 2 follow-up, item 8)."""
        return declared(
            GDSScheduler._get_job_setting(job_spec, key),
            kind,
            f"GDS job {job_spec.name!r} ({job_spec.algorithm}) declares no writeproperties entry {key!r}",
        )

    @staticmethod
    def _require_job_setting(job_spec: GDSJobSpec, key: str) -> Any:
        """Return a named ``writeproperties`` entry or fail explicitly.

        The domain owns the vocabulary an algorithm runs over. When a job does
        not declare a value the algorithm needs, that is a configuration error
        the pack author must fix — not a cue to guess.
        """
        value = GDSScheduler._get_job_setting(job_spec, key)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValueError(
                f"Job {job_spec.name}: algorithm {job_spec.algorithm!r} requires writeproperties entry {key!r}; "
                "the domain spec must declare it (no built-in default)"
            )
        return value

    @staticmethod
    def _require_edge(job_spec: GDSJobSpec, field: str) -> str:
        """Return a sanitized relationship type from a job-spec field or fail explicitly."""
        value = getattr(job_spec, field, None)
        if not value:
            raise ValueError(
                f"Job {job_spec.name}: algorithm {job_spec.algorithm!r} requires {field!r}; "
                "the domain spec must declare the relationship type (no built-in default)"
            )
        return sanitize_label(str(value))

    def _get_candidate_label(self, job_spec: GDSJobSpec) -> str:
        """
        Get the node label a job operates over.

        Resolution order: the job's own ``projection.nodelabels``, then the
        domain's declared candidate match entity, then an ontology node marked
        ``candidate``. There is no further fallback: a domain that declares none
        of these has not told the engine what to compute over, and the job fails
        explicitly rather than running against a label the engine invented.
        """
        if job_spec.projection and job_spec.projection.nodelabels:
            return sanitize_label(job_spec.projection.nodelabels[0])

        if self.domain_spec.matchentities and self.domain_spec.matchentities.candidate:
            return sanitize_label(self.domain_spec.matchentities.candidate[0].label)

        for node in self.domain_spec.ontology.nodes:
            if getattr(node, "candidate", False):
                return sanitize_label(node.label)

        raise ValueError(
            f"Job {job_spec.name}: no node label declared — set projection.nodelabels on the job "
            "or declare a candidate match entity in the domain spec"
        )

    def resolve_aggregation_strategy(self, job_spec: GDSJobSpec) -> str:
        """S2-03: Auto-select aggregation strategy based on edge category and node role.

        HGKR paper (p.6): GAT aggregator for bipartite graphs tailed with
        recommendation item type; GraphSAGE for the rest.

        Rule: Edges terminating at candidate nodes → attention_weighted
              Edges terminating at taxonomy/auxiliary nodes → mean
        """
        if job_spec.aggregation_strategy != AggregationStrategy.AUTO:
            return job_spec.aggregation_strategy.value

        # Check if any target node in the projection is a candidate
        for label in job_spec.projection.nodelabels:
            node_spec = self._find_node_spec(label)
            if node_spec and node_spec.candidate:
                return AggregationStrategy.ATTENTION_WEIGHTED.value

        return AggregationStrategy.MEAN.value

    def _find_node_spec(self, label: str) -> Any:
        """Find NodeSpec by label in domain ontology."""
        for node in self.domain_spec.ontology.nodes:
            if node.label == label:
                return node
        return None

    def register_jobs(self) -> None:
        """Register all GDS jobs from domain spec using DAG ordering.

        Jobs are topologically sorted by depends_on relationships.
        Jobs without depends_on are placed in wave 0 (backward compatible).
        """
        from engine.config.settings import settings

        barrier = settings.gds_dependency_barrier_enabled
        waves = self._build_execution_dag(self.domain_spec.gdsjobs)
        registered = 0
        for wave_idx, wave in enumerate(waves):
            for job_spec in wave:
                refusal = self._refusal(job_spec) if barrier else None
                if refusal is not None:
                    # F04: no fallback wave — an unexecutable job is never scheduled.
                    logger.error("GDS job %s refused, not scheduled: %s", job_spec.name, refusal)
                    continue
                if job_spec.schedule.type == "cron":
                    self._register_cron_job(job_spec)
                    registered += 1
                elif job_spec.schedule.type == "manual":
                    logger.info("Job %s (wave %d) is manual-trigger only", job_spec.name, wave_idx)
        # RU-096: report what was registered, not how many jobs the spec declares.
        logger.info(
            "Registered %d GDS cron jobs (of %d declared) across %d execution waves",
            registered,
            len(self.domain_spec.gdsjobs),
            len(waves),
        )

    @staticmethod
    def _build_execution_dag(jobs: list[GDSJobSpec]) -> list[list[GDSJobSpec]]:
        """Build execution waves via Kahn's topological sort algorithm.

        Args:
            jobs: List of GDS job specs with optional depends_on fields.

        Returns:
            List of waves, where each wave is a list of jobs that can
            execute in parallel. Wave N completes before wave N+1 starts.

        Backward compatibility:
            Jobs without depends_on are placed in wave 0 (parallel execution),
            matching pre-enhancement behavior exactly.

        Cycle handling:
            Circular dependencies are detected and logged as errors.
            Cycle members are placed in a fallback wave at the end.
        """
        if not jobs:
            return []

        from engine.config.settings import settings

        # The dependency barrier needs every provider job registered, so it
        # implies the name-keyed DAG (an algorithm key collapses same-algorithm jobs).
        if settings.gds_dag_job_identity_by_name or settings.gds_dependency_barrier_enabled:
            return GDSScheduler._build_execution_dag_by_job(jobs)

        job_map: dict[str, GDSJobSpec] = {j.algorithm: j for j in jobs}
        in_degree, dependents = _algorithm_dag_edges(jobs, job_map)
        waves = _kahn_waves(job_map, in_degree, dependents)
        placed = {alg for wave in waves for alg in [j.algorithm for j in wave]}
        cycle_members = {j.algorithm for j in jobs} - placed
        if cycle_members:
            logger.error(
                "Circular dependency detected among GDS jobs: %s. Placing in fallback wave.",
                sorted(cycle_members),
            )
            waves.append([job_map[alg] for alg in sorted(cycle_members)])
        return waves

    @staticmethod
    def _build_execution_dag_by_job(jobs: list[GDSJobSpec]) -> list[list[GDSJobSpec]]:
        """RU-096 / CEG-COR-036: Kahn's sort with jobs (keyed by name) as nodes.

        Keying by algorithm collapsed every same-algorithm job into the last
        one declared, so only one of two ``louvain`` cron jobs was scheduled.
        ``depends_on`` keeps its schema meaning — algorithm names — and resolves
        to every job whose algorithm matches. Waves preserve declaration order;
        an unknown dependency is ignored with a warning and cycle members go to
        a final fallback wave, exactly as before.
        """
        job_map: dict[str, GDSJobSpec] = {}
        for job in jobs:
            job_map[job.name] = job
        names = list(job_map)
        in_degree, dependents = _job_dag_edges(job_map, names)
        order = {name: idx for idx, name in enumerate(names)}
        waves = _kahn_waves(job_map, in_degree, dependents, order=order)
        placed = {job.name for wave in waves for job in wave}
        cycle_members = [name for name in names if name not in placed]
        if cycle_members:
            logger.error(
                "Circular dependency detected among GDS jobs: %s. Placing in fallback wave.",
                sorted(cycle_members),
            )
            waves.append([job_map[name] for name in sorted(cycle_members)])
        return waves

    @staticmethod
    def dependency_refusals(jobs: list[GDSJobSpec]) -> dict[str, str]:
        """F04: jobs whose ``depends_on`` can never be satisfied, with the reason.

        A job name declared more than once (provider state is keyed by name),
        a dependency on an algorithm no declared job runs, membership of a
        dependency cycle (including a job depending on its own algorithm), and
        depending on a job refused for any of these reasons. Keyed by job name; an
        independent job is never listed.
        """
        refused, providers = GDSScheduler._declaration_refusals(jobs)
        dependents = GDSScheduler._dependents_of(providers)
        unplaced = GDSScheduler._unplaced_by_kahn(providers, dependents)
        cycle = sorted(name for name in unplaced if GDSScheduler._reaches(dependents, name, name))
        for name in cycle:
            refused.setdefault(name, f"dependency cycle among jobs {cycle}")
        GDSScheduler._propagate_refusals(providers, refused)
        return refused

    @staticmethod
    def _declaration_refusals(jobs: list[GDSJobSpec]) -> tuple[dict[str, str], dict[str, list[str]]]:
        """Duplicate names and undeclared algorithm deps, plus each job's provider jobs."""
        by_algorithm: dict[str, list[str]] = defaultdict(list)
        for job in jobs:
            by_algorithm[job.algorithm].append(job.name)

        refused: dict[str, str] = {}
        # Provider state is keyed by job name: a name declared twice is ambiguous.
        declared_names = Counter(job.name for job in jobs)
        for name, count in declared_names.items():
            if count > 1:
                refused[name] = f"job name declared {count} times; dependency state needs a unique name"
        providers: dict[str, list[str]] = {}
        for job in jobs:
            names: list[str] = []
            for dep in job.depends_on or []:
                if dep not in by_algorithm:
                    refused.setdefault(job.name, f"depends on undeclared algorithm {dep!r}")
                names.extend(by_algorithm.get(dep, []))
            providers[job.name] = names
        return refused, providers

    @staticmethod
    def _dependents_of(providers: dict[str, list[str]]) -> dict[str, list[str]]:
        dependents: dict[str, list[str]] = defaultdict(list)
        for name, deps in providers.items():
            for provider in set(deps):
                dependents[provider].append(name)
        return dependents

    @staticmethod
    def _unplaced_by_kahn(providers: dict[str, list[str]], dependents: dict[str, list[str]]) -> list[str]:
        """Kahn over the provider graph: jobs never reaching in-degree 0 are in, or downstream of, a cycle."""
        in_degree = {name: len(set(deps)) for name, deps in providers.items()}
        queue = [name for name, degree in in_degree.items() if degree == 0]
        placed: set[str] = set()
        while queue:
            name = queue.pop()
            placed.add(name)
            for dependent in dependents[name]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)
        return [name for name in providers if name not in placed]

    @staticmethod
    def _reaches(dependents: dict[str, list[str]], start: str, target: str) -> bool:
        """True when ``target`` is reachable from ``start`` (a cycle member reaches itself)."""
        seen: set[str] = set()
        stack = list(dependents[start])
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node not in seen:
                seen.add(node)
                stack.extend(dependents[node])
        return False

    @staticmethod
    def _propagate_refusals(providers: dict[str, list[str]], refused: dict[str, str]) -> None:
        """Refuse, to a fixed point, every job depending on a refused job."""
        changed = True
        while changed:
            changed = False
            for name, deps in providers.items():
                if name in refused:
                    continue
                blocker = next((p for p in deps if p in refused), None)
                if blocker is not None:
                    refused[name] = f"depends on unexecutable job {blocker!r}"
                    changed = True

    def _register_cron_job(self, job_spec: GDSJobSpec) -> None:
        if not job_spec.schedule.cron:
            raise ValueError(f"Job {job_spec.name}: cron expression required")
        trigger = crontab_trigger(job_spec.schedule.cron)
        self.scheduler.add_job(
            func=self.execute_job,
            trigger=trigger,
            args=[job_spec],
            id=job_spec.name,
            name=job_spec.name,
            replace_existing=True,
        )
        logger.info(f"Scheduled job {job_spec.name} with cron {job_spec.schedule.cron}")

    async def execute_job(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Execute GDS job and record result.

        S2-03: Resolves aggregation strategy before execution.
        S2-15: Supports stability_runs for non-deterministic algorithms.
        """
        resolved_agg = self.resolve_aggregation_strategy(job_spec)
        logger.info(f"Starting GDS job {job_spec.name} — algorithm={job_spec.algorithm}, aggregation={resolved_agg}")
        from engine.config.settings import settings

        # RU-100 / CEG-COR-086: start, duration and the history timestamp share
        # one clock — timezone-aware UTC unless the flag restores naive local.
        utc = settings.gds_history_utc_timestamps

        def _now() -> datetime:
            return datetime.now(tz=UTC) if utc else datetime.now()

        barrier = settings.gds_dependency_barrier_enabled
        name = job_spec.name
        # In flight from entry, while waiting on its own providers too, so a job
        # depending on this one never reads an older success (one count per attempt).
        self._in_flight[name] += 1
        self._attempt_seq += 1
        seq = self._attempt_seq
        effect_started = False
        try:
            if barrier:
                refusal = self._refusal(job_spec)
                if refusal is not None:
                    logger.error("GDS job %s refused: %s", name, refusal)
                    return await self._record(job_spec, {"status": "refused", "reason": refusal}, _now, seq)
                unsatisfied = await self._await_dependencies(job_spec)
                if unsatisfied:
                    logger.warning("GDS job %s blocked by dependencies: %s", name, unsatisfied)
                    return await self._record(
                        job_spec,
                        {
                            "status": "blocked",
                            "reason": "declared dependencies not satisfied",
                            "unsatisfied": unsatisfied,
                        },
                        _now,
                        seq,
                    )
            self._last_started[name] = datetime.now(tz=UTC)
            effect_started = True
            return await self._execute_effect(job_spec, resolved_agg, _now, seq)
        except asyncio.CancelledError:
            # Every cancelled attempt is in the history as ``cancelled``, so health
            # never reads it as a success.
            self._job_history.append(
                {
                    "job": name,
                    "algorithm": job_spec.algorithm,
                    "timestamp": _now().isoformat(),
                    "status": "cancelled",
                    "effect_started": effect_started,
                }
            )
            if effect_started and seq >= self._status_seq.get(name, 0):
                # The effect may be half-written: the previous success no longer stands.
                # Cancelled before the effect started, nothing was written and the
                # provider's earlier success keeps satisfying its dependents.
                self._status_seq[name] = seq
                self._last_attempt_status[name] = "cancelled"
            raise
        finally:
            self._in_flight[name] -= 1
            if self._in_flight[name] <= 0:
                del self._in_flight[name]
            with contextlib.suppress(asyncio.CancelledError):
                async with self._state_changed:
                    self._state_changed.notify_all()

    async def _execute_effect(self, job_spec: GDSJobSpec, resolved_agg: str, _now: Any, seq: int) -> dict[str, Any]:
        """Run the job's algorithm and record the attempt (status from the algorithm)."""
        start = _now()
        result: dict[str, Any] = {}

        try:
            result = await self._run_algorithm(job_spec)

            duration = (_now() - start).total_seconds()
            logger.info(f"Completed job {job_spec.name} in {duration:.2f}s")
            result["duration_sec"] = duration
            result["status"] = result.get("status", "success")
            result["aggregation_strategy"] = resolved_agg

        # broad-except retained (#642): one failed GDS job is recorded failed; others still run
        except Exception as e:
            logger.exception(f"Job {job_spec.name} failed")
            result = {"status": "failed", "error": str(e)}

        return await self._record(job_spec, result, _now, seq)

    async def _run_algorithm(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        # S2-15: Multi-run stability averaging
        runs = max(1, getattr(job_spec, "stability_runs", 1))
        if runs > 1 and job_spec.algorithm == "louvain":
            return await self._run_stable_louvain(job_spec, runs)
        algo = job_spec.algorithm
        runners = {
            "louvain": self._run_louvain,
            "cooccurrence": self._run_cooccurrence,
            "reinforcement": self._run_reinforcement,
            "temporalrecency": self._run_temporal_recency,
            "geoproximity": self._run_geoproximity,
            "equipmentsync": self._run_equipment_sync,
            "feedback_recalculation": self._run_feedback_recalculation,
            "causal_chain_scoring": self._run_causal_chain_scoring,
        }
        runner = runners.get(algo)
        if runner is not None:
            return await runner(job_spec)
        if algo in NODE_SIMILARITY_ALGORITHMS:
            return await self._run_node_similarity(job_spec)
        # Barrier off only: with it on, _refusal stopped this job first.
        logger.warning(f"Unknown algorithm: {algo}")
        return {"status": "skipped", "reason": f"unknown algorithm: {algo}"}

    async def _record(self, job_spec: GDSJobSpec, result: dict[str, Any], _now: Any, seq: int) -> dict[str, Any]:
        """Append one attempt to the history; the latest-started attempt sets the provider state."""
        async with self._history_lock:
            self._job_history.append(
                {
                    "job": job_spec.name,
                    "algorithm": job_spec.algorithm,
                    "timestamp": _now().isoformat(),
                    **result,
                }
            )
        async with self._state_changed:
            if seq >= self._status_seq.get(job_spec.name, 0):
                self._status_seq[job_spec.name] = seq
                self._last_attempt_status[job_spec.name] = str(result.get("status"))
            self._state_changed.notify_all()
        return result

    def _refusal(self, job_spec: GDSJobSpec) -> str | None:
        """F04: why this job can never execute, or None."""
        if job_spec.name in self.refused_jobs:
            return self.refused_jobs[job_spec.name]
        if job_spec.algorithm not in _KNOWN_ALGORITHMS:
            return f"unknown algorithm: {job_spec.algorithm}"
        return None

    def _providers(self, job_spec: GDSJobSpec) -> list[GDSJobSpec]:
        """Every declared job running an algorithm ``job_spec`` depends on (declaration order)."""
        deps = set(job_spec.depends_on or [])
        return [job for job in self.domain_spec.gdsjobs if job.algorithm in deps and job.name != job_spec.name]

    def _provider_wait(self, provider: GDSJobSpec, now: datetime) -> str | None:
        """Why the dependent must keep waiting on ``provider``, or None."""
        if self._in_flight.get(provider.name):
            return f"{provider.name}: running"
        if provider.schedule.type != "cron" or not self.scheduler.running:
            return None
        if self._refusal(provider) is not None:
            return None  # never cron-registered, so never due: block on its status instead
        reference = self._last_started.get(provider.name, self._started_at)
        if reference is None:
            return None
        fire = next_fire_after(provider.schedule.cron, reference)
        if fire is not None and fire <= now:
            return f"{provider.name}: due"
        return None

    def _provider_unsatisfied(self, provider: GDSJobSpec) -> str | None:
        status = self._last_attempt_status.get(provider.name)
        if status is None:
            return f"{provider.name}: never run"
        if status != "success":
            return f"{provider.name}: last attempt {status}"
        return None

    async def _await_dependencies(self, job_spec: GDSJobSpec) -> list[str]:
        """Wait for running/due providers; return the unsatisfied ones (empty = go)."""
        providers = self._providers(job_spec)
        if not providers:
            return []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.dependency_wait_timeout_sec
        async with self._state_changed:
            while True:
                now = datetime.now(tz=UTC)
                waiting = [w for p in providers if (w := self._provider_wait(p, now)) is not None]
                if not waiting:
                    return [u for p in providers if (u := self._provider_unsatisfied(p)) is not None]
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return waiting
                # Re-check at least every second: a cron fire becomes due without a notification.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._state_changed.wait(), min(remaining, 1.0))

    # ── Algorithm Implementations ──────────────────────────────

    async def _run_louvain(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Run Louvain community detection via GDS."""
        from engine.config.settings import settings

        # M2-L8: either flag routes to the Cypher projection; both off is the native projection below.
        # WITHDRAWN-READERS: a native projection cannot test `_withdrawn`, so a job that would read a withdrawn
        # relationship routes there too. Any other keeps the native one: both project the same graph, but
        # Louvain groups it differently (CEG-COMMUNITY-NATIVE).
        if (
            settings.gds_tenant_scoped_projection_enabled
            or settings.gds_projection_evidence_filter_enabled
            or qualified_evidence_only()  # LANE-D: a native projection cannot test polarity either
            or await self._may_project_withdrawn(job_spec)
        ):
            return await self._run_projected_louvain(
                job_spec,
                tenant_scoped=settings.gds_tenant_scoped_projection_enabled,
                evidence_filter=settings.gds_projection_evidence_filter_enabled,
            )
        db = self.domain_spec.domain.id
        # Sanitize job name for use in graph projection name
        safe_job_name = sanitize_label(job_spec.name)
        graph_name = f"{safe_job_name}_graph"

        # Pre-cleanup: drop stale projection if it exists (fixes crash on re-run)
        gds_params = {"graph_name": graph_name}
        pre_drop = """
        CALL gds.graph.exists($graph_name) YIELD exists
        WITH exists WHERE exists
        CALL gds.graph.drop($graph_name) YIELD graphName
        RETURN graphName
        """
        try:
            await self.graph_driver.execute_query(pre_drop, parameters=gds_params, database=db)
        # broad-except retained (#642): pre-drop via execute_query (open set); only absent-graph is ignored
        except Exception as exc:
            exc_msg = str(exc).lower()
            if "not found" in exc_msg or "does not exist" in exc_msg:
                pass  # Graph didn't exist; expected on first run
            else:
                logger.exception("GDS pre-drop failed unexpectedly for %s", graph_name)
                raise

        # Use json.dumps for proper Cypher array syntax
        node_labels = json.dumps(job_spec.projection.nodelabels)
        edge_types = json.dumps(job_spec.projection.edgetypes)
        # Sanitize write property name
        # Stage 2 follow-up (item 8, M8): the community property Louvain writes is
        # the job's declaration, the same one the community scoring readers declare.
        write_prop = sanitize_label(
            declared(
                job_spec.writeproperty,
                "louvain_write",
                f"GDS job {job_spec.name!r} (louvain) declares no writeproperty",
            )
        )

        gds_params["write_prop"] = write_prop
        project_cypher = f"""
        CALL gds.graph.project($graph_name, {node_labels}, {edge_types})
        YIELD graphName, nodeCount, relationshipCount
        RETURN graphName, nodeCount, relationshipCount
        """
        louvain_cypher = """
            CALL gds.louvain.write($graph_name, {writeProperty: $write_prop})
            YIELD communityCount, modularity
            RETURN communityCount, modularity
            """
        try:
            await self.graph_driver.execute_query(project_cypher, parameters=gds_params, database=db)

            # Asked again over the finished projection: a withdrawal that landed after the first answer may be in it.
            if not await self._may_project_withdrawn(job_spec):
                result = await self.graph_driver.execute_query(louvain_cypher, parameters=gds_params, database=db)
                data = result[0] if result else {}
                logger.info(f"Louvain: {data}")
                return {"communities": data.get("communityCount"), "modularity": data.get("modularity")}
        finally:
            drop_cypher = "CALL gds.graph.drop($graph_name) YIELD graphName RETURN graphName"
            try:
                await self.graph_driver.execute_query(drop_cypher, parameters=gds_params, database=db)
            # broad-except retained (#642): cleanup drop after the run; any driver failure is logged only
            except Exception:
                logger.exception(f"Failed to drop projected graph '{graph_name}'")
        return await self._run_projected_louvain(job_spec, tenant_scoped=False, evidence_filter=False)

    async def _may_project_withdrawn(self, job_spec: GDSJobSpec) -> bool:
        """Whether the job's native projection could hold a withdrawn relationship.

        False with the filter off, without asking, and when the job's database answers that it holds none.
        Everything else is True: one is withdrawn, the read failed, or its answer is not a plain ``false``.
        """
        if not withdrawn_edges_excluded(self.domain_spec.domain.id):
            return False
        try:
            found = await self.graph_driver.execute_query(
                withdrawn_in_projection_cypher(job_spec), parameters={}, database=self.domain_spec.domain.id
            )
        except GraphDriver.query_failures():  # an operational failure; a programming error propagates (#642)
            logger.exception("GDS job %s: withdrawn relationships not checked; filtered projection used", job_spec.name)
            return True
        withdrawn = found[0].get("withdrawn") if found else None
        if withdrawn is not False:
            logger.info("GDS job %s: filtered projection used (withdrawn: %s)", job_spec.name, withdrawn)
        return withdrawn is not False

    async def _drop_projection(self, graph_name: str, db: str, *, stale: bool) -> None:
        """Drop ``graph_name`` if present; a stale-drop error other than not-found propagates."""
        params = {"graph_name": graph_name}
        if stale:
            pre_drop = (
                "CALL gds.graph.exists($graph_name) YIELD exists\n"
                "WITH exists WHERE exists\n"
                "CALL gds.graph.drop($graph_name) YIELD graphName\n"
                "RETURN graphName"
            )
            try:
                await self.graph_driver.execute_query(pre_drop, parameters=params, database=db)
            # broad-except retained (#642): stale-projection drop via execute_query; only absent-graph ignored
            except Exception as exc:
                if not any(marker in str(exc).lower() for marker in _GRAPH_ABSENT_MARKERS):
                    logger.exception("GDS stale-projection drop failed for %s", graph_name)
                    raise
            return
        drop = "CALL gds.graph.drop($graph_name, false) YIELD graphName RETURN graphName"
        try:
            await self.graph_driver.execute_query(drop, parameters=params, database=db)
        except GraphDriver.query_failures():  # an operational failure; a programming error propagates (#642)
            logger.exception("Failed to drop projected graph '%s'", graph_name)

    async def _louvain_tenants(self, job_spec: GDSJobSpec, db: str) -> tuple[list[str], int]:
        """M2-L8: the tenants to run, sorted, and how many found tenants the allowlist excludes.

        Tenants are the distinct ``_tenant`` of the job's projected nodes (sync
        stamps it on every node it writes), narrowed to ``EngineState``'s tenant
        allowlist when one is configured. Raises ``TenantSetUndeterminableError``
        (logged, counts only) when the read fails or a projected node has no
        ``_tenant``: such a node belongs to no tenant's projection.
        """
        from engine.state import get_state

        try:
            found = await self.graph_driver.execute_query(louvain_tenant_cypher(job_spec), parameters={}, database=db)
        # broad-except retained (#642): any tenant-read failure becomes TenantSetUndeterminableError
        except Exception as exc:
            msg = f"tenant set undeterminable for job {job_spec.name}: tenant read failed ({type(exc).__name__})"
            logger.warning(msg)
            raise TenantSetUndeterminableError(msg) from exc
        unattributed = sum(int(row["nodes"]) for row in found if not isinstance(row.get("tenant"), str))
        if unattributed:
            msg = (
                f"tenant set undeterminable for job {job_spec.name}: "
                f"{unattributed} projected node(s) carry no string _tenant; nothing written"
            )
            logger.warning(msg)
            raise TenantSetUndeterminableError(msg)
        tenants = sorted({row["tenant"] for row in found})
        if len({tenant_community_base(tenant) for tenant in tenants}) != len(tenants):
            msg = (
                f"tenant set undeterminable for job {job_spec.name}: two of {len(tenants)} tenants "
                "share a community id range; nothing written"
            )
            logger.warning(msg)
            raise TenantSetUndeterminableError(msg)
        allowlist = get_state().tenant_allowlist
        if allowlist is None:
            return tenants, 0
        allowed = [tenant for tenant in tenants if tenant in allowlist]
        return allowed, len(tenants) - len(allowed)

    async def _run_projected_louvain(
        self, job_spec: GDSJobSpec, *, tenant_scoped: bool, evidence_filter: bool
    ) -> dict[str, Any]:
        """M2-L8: Louvain over a Cypher projection, per tenant and/or without expired relationships.

        Database-wide (evidence filter only): one projection, ``gds.louvain.write``
        as the native path does. Tenant-scoped: per tenant, project only that
        tenant, ``gds.louvain.mutate`` with consecutive ids, then write each
        node's id plus the tenant's own range base (``tenant_community_base``,
        so no two tenants share a community id, across runs too) onto that
        tenant's nodes only. Every
        projection is dropped, also on failure. A tenant that fails leaves the
        others written: the job is ``partial``; all failing is ``failed``.
        """
        db = self.domain_spec.domain.id
        write_prop = sanitize_label(
            declared(
                job_spec.writeproperty,
                "louvain_write",
                f"GDS job {job_spec.name!r} (louvain) declares no writeproperty",
            )
        )
        project_cypher = louvain_projection_cypher(
            job_spec, domain_id=db, tenant_scoped=tenant_scoped, evidence_filter=evidence_filter
        )
        params: dict[str, Any] = {
            "node_labels": job_spec.projection.nodelabels,
            "edge_types": job_spec.projection.edgetypes,
            "write_prop": write_prop,
        }
        if evidence_filter:
            params["as_of"] = datetime.now(tz=UTC).isoformat()
        qualified = qualified_evidence_only()
        if qualified:
            params.update(QUALIFIED_EVIDENCE_PARAMS)

        if not tenant_scoped:
            outcome = await self._run_database_louvain(job_spec, project_cypher, params, db)
            if qualified:
                outcome["qualified_evidence"] = True  # LANE-D: the run's own witness of the filter
            return outcome

        tenants, excluded = await self._louvain_tenants(job_spec, db)
        if not tenants:
            reason = f"no allowlisted tenant among the projected nodes ({excluded} excluded)"
            logger.info("Louvain %s: %s", job_spec.name, reason)
            return {"status": "skipped", "reason": reason, "tenants": 0, "tenants_excluded": excluded}

        per_tenant: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        for tenant in tenants:
            run = {**params, "tenant": tenant, "offset": tenant_community_base(tenant)}
            try:
                outcome = await self._run_tenant_louvain(job_spec, project_cypher, write_prop, run, db)
            # broad-except retained (#642): one tenant's Louvain failure is recorded; other tenants still run
            except Exception as exc:
                logger.exception("Louvain %s: tenant run failed", job_spec.name)
                errors[tenant] = str(exc)
                continue
            per_tenant.append(outcome)

        modularities = [float(t["modularity"]) for t in per_tenant if t["modularity"] is not None]
        result: dict[str, Any] = {
            "communities": sum(t["communities"] for t in per_tenant),
            "modularity": sum(modularities) / len(modularities) if modularities else None,
            "tenants": len(per_tenant),
            "tenants_excluded": excluded,
            "tenant_results": per_tenant,
            "evidence_filter": evidence_filter,
        }
        if qualified:
            result["qualified_evidence"] = True  # LANE-D
        if errors:
            result["status"] = "partial" if per_tenant else "failed"
            result["error"] = f"{len(errors)} tenant run(s) failed"
            result["tenant_errors"] = errors
        logger.info("Louvain %s (tenant-scoped): %s", job_spec.name, {k: result[k] for k in ("communities", "tenants")})
        return result

    async def _run_database_louvain(
        self, job_spec: GDSJobSpec, project_cypher: str, params: dict[str, Any], db: str
    ) -> dict[str, Any]:
        """M2-L8 evidence filter without tenant scope: one projection, ``gds.louvain.write`` as natively."""
        graph_name = f"{sanitize_label(job_spec.name)}_graph"
        run = {**params, "graph_name": graph_name}
        await self._drop_projection(graph_name, db, stale=True)
        try:
            await self.graph_driver.execute_query(project_cypher, parameters=run, database=db)
            result = await self.graph_driver.execute_query(
                "CALL gds.louvain.write($graph_name, {writeProperty: $write_prop})\n"
                "YIELD communityCount, modularity\n"
                "RETURN communityCount, modularity",
                parameters=run,
                database=db,
            )
        finally:
            await self._drop_projection(graph_name, db, stale=False)
        data = result[0] if result else {}
        return {
            "communities": data.get("communityCount"),
            "modularity": data.get("modularity"),
            "evidence_filter": True,
        }

    async def _run_tenant_louvain(
        self, job_spec: GDSJobSpec, project_cypher: str, write_prop: str, run: dict[str, Any], db: str
    ) -> dict[str, Any]:
        """M2-L8: one tenant's projection, mutate and offset write; the projection is always dropped."""
        tenant = run["tenant"]
        graph_name = tenant_projection_name(job_spec.name, tenant)
        run = {**run, "graph_name": graph_name, "mutate_prop": _LOUVAIN_MUTATE_PROPERTY}
        await self._drop_projection(graph_name, db, stale=True)
        try:
            await self.graph_driver.execute_query(project_cypher, parameters=run, database=db)
            mutated = await self.graph_driver.execute_query(
                "CALL gds.louvain.mutate($graph_name, {mutateProperty: $mutate_prop, consecutiveIds: true})\n"
                "YIELD communityCount, modularity\n"
                "RETURN communityCount, modularity",
                parameters=run,
                database=db,
            )
            stats = mutated[0] if mutated else {}
            if int(stats.get("communityCount") or 0) >= _TENANT_COMMUNITY_SPAN:
                msg = f"tenant community count {stats.get('communityCount')} exceeds its id range; not written"
                raise ValueError(msg)
            written = await self.graph_driver.execute_query(
                louvain_tenant_write_cypher(write_prop), parameters=run, database=db
            )
        finally:
            await self._drop_projection(graph_name, db, stale=False)
        return {
            "tenant": tenant,
            "communities": int(stats.get("communityCount") or 0),
            "modularity": stats.get("modularity"),
            "nodes_written": (written[0] if written else {}).get("written", 0),
            "community_offset": run["offset"],
        }

    async def _run_node_similarity(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """CEG-GDS-SIM: run ``gds.nodeSimilarity.write`` over the job's projection.

        Flag off → skipped with an explicit reason and no database call. On:
        drop any stale projection, clear this job's leftover staging edges,
        project, write into the job's staging type, then swap: one statement
        deletes the edges this job wrote last time (ownership marker) and
        promotes the staged ones. The previous result survives any failure
        before the swap. The projection is always dropped. All statements
        target the tenant's domain database.
        """
        from engine.config.settings import settings

        if not settings.gds_node_similarity_enabled:
            return {
                "status": "skipped",
                "reason": "gds_node_similarity_enabled is off; nodeSimilarity job not run",
            }

        if settings.gds_node_similarity_tenant_scoped_enabled:
            return await self._run_tenant_scoped_node_similarity(job_spec)

        plan = build_node_similarity_plan(job_spec, domain_id=self.domain_spec.domain.id)
        db = self.domain_spec.domain.id
        native_for = None
        if withdrawn_edges_excluded(self.domain_spec.domain.id) and not await self._may_project_withdrawn(job_spec):
            plan, native_for = replace(plan, project_cypher=PROJECT_CYPHER), job_spec
        data, swap = await self._run_similarity_plan(plan, db, native_for=native_for)
        deleted = swap.get("relationships_deleted", 0)
        logger.info(
            "nodeSimilarity %s: %s nodes compared, %s relationships written, %s replaced",
            job_spec.name,
            data.get("nodesCompared"),
            data.get("relationshipsWritten"),
            deleted,
        )
        return {
            "algorithm": NODE_SIMILARITY_ALGORITHM,
            "nodes_compared": data.get("nodesCompared"),
            "relationships_written": swap.get("relationships_written", 0),
            "relationships_deleted": deleted,
            "write_edge": plan.write_edge,
            "write_property": plan.write_property,
            "top_k": plan.config["topK"],
        }

    async def _run_similarity_plan(
        self, plan: NodeSimilarityPlan, db: str, *, native_for: GDSJobSpec | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Run one plan's statements in order; returns the write row and the swap row.

        The previous result survives any failure before the swap, and the
        projection is always dropped. ``native_for``: the job whose native projection
        was chosen because nothing it reads was withdrawn; asked again once it stands.
        """
        try:
            await self.graph_driver.execute_query(plan.pre_drop_cypher, parameters=plan.params, database=db)
        # broad-except retained (#642): pre-drop via execute_query (open set); only absent-graph is ignored
        except Exception as exc:
            exc_msg = str(exc).lower()
            if "not found" not in exc_msg and "does not exist" not in exc_msg:
                logger.exception("GDS pre-drop failed unexpectedly for %s", plan.graph_name)
                raise

        await self.graph_driver.execute_query(plan.clear_staging_cypher, parameters=plan.params, database=db)
        try:
            # Inside the cleanup scope: a projection the server registered
            # before the call failed is still dropped.
            await self.graph_driver.execute_query(plan.project_cypher, parameters=plan.params, database=db)
            if native_for is not None and await self._may_project_withdrawn(native_for):
                await self.graph_driver.execute_query(plan.drop_cypher, parameters=plan.params, database=db)
                await self.graph_driver.execute_query(LIVE_PROJECT_CYPHER, parameters=plan.params, database=db)
            written = await self.graph_driver.execute_query(plan.write_cypher, parameters=plan.params, database=db)
            data = written[0] if written else {}
            swapped = await self.graph_driver.execute_query(plan.swap_cypher, parameters=plan.params, database=db)
            swap = swapped[0] if swapped else {}
        finally:
            try:
                await self.graph_driver.execute_query(plan.drop_cypher, parameters=plan.params, database=db)
            # broad-except retained (#642): cleanup drop after the run; any driver failure is logged only
            except Exception:
                logger.exception("Failed to drop projected graph '%s'", plan.graph_name)
        return data, swap

    async def _similarity_tenants(self, job_spec: GDSJobSpec, db: str) -> tuple[list[str], int, int]:
        """LANE-D: the tenants to compare, how many the allowlist excludes, and the unattributed node count.

        Tenants are the distinct string ``_tenant`` of the job's projected
        nodes, narrowed to ``EngineState``'s tenant allowlist when one is
        configured. A projected node with no string ``_tenant`` is in no
        tenant's projection as a compared node; it is counted, never compared.
        """
        from engine.state import get_state

        found = await self.graph_driver.execute_query(louvain_tenant_cypher(job_spec), parameters={}, database=db)
        unattributed = sum(int(row["nodes"]) for row in found if not isinstance(row.get("tenant"), str))
        tenants = sorted({row["tenant"] for row in found if isinstance(row.get("tenant"), str)})
        allowlist = get_state().tenant_allowlist
        if allowlist is None:
            return tenants, 0, unattributed
        allowed = [tenant for tenant in tenants if tenant in allowlist]
        return allowed, len(tenants) - len(allowed), unattributed

    async def _run_tenant_scoped_node_similarity(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """LANE-D: ``gds.nodeSimilarity.write`` once per tenant, over that tenant's qualified evidence.

        Each tenant gets its own projection (its nodes as compared nodes; the
        evidence switches Louvain honours), its own staging clear and its own
        swap, so no relationship joins two tenants and one tenant's failure
        leaves the others written: the job is ``partial``; all failing is
        ``failed``. This job's earlier relationships that cross tenants are
        deleted first.
        """
        from engine.config.settings import settings

        db = self.domain_spec.domain.id
        base = build_node_similarity_plan(job_spec, domain_id=db)  # a job missing a field fails before any read
        evidence_filter = bool(settings.gds_projection_evidence_filter_enabled)
        project_cypher = louvain_projection_cypher(
            job_spec, domain_id=db, tenant_scoped=True, evidence_filter=evidence_filter, shared_targets=True
        )
        projection_params: dict[str, Any] = {}
        if evidence_filter:
            projection_params["as_of"] = datetime.now(tz=UTC).isoformat()
        qualified = qualified_evidence_only()
        if qualified:
            projection_params.update(QUALIFIED_EVIDENCE_PARAMS)

        tenants, excluded, unattributed = await self._similarity_tenants(job_spec, db)
        if not tenants:
            reason = f"no allowlisted tenant among the projected nodes ({excluded} excluded)"
            logger.info("nodeSimilarity %s: %s", job_spec.name, reason)
            return {
                "status": "skipped",
                "reason": reason,
                "tenants": 0,
                "tenants_excluded": excluded,
                "unattributed_nodes": unattributed,
            }

        cleaned = await self.graph_driver.execute_query(
            unscoped_output_cleanup_cypher(base.write_edge), parameters={"job_id": job_spec.name}, database=db
        )
        per_tenant: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        for tenant in tenants:
            plan = build_tenant_node_similarity_plan(
                job_spec,
                domain_id=db,
                tenant=tenant,
                graph_name=tenant_projection_name(job_spec.name, tenant),
                project_cypher=project_cypher,
                projection_params=projection_params,
            )
            try:
                data, swap = await self._run_similarity_plan(plan, db)
            # broad-except retained (#642): one tenant's nodeSimilarity failure is recorded; other tenants still run
            except Exception as exc:
                logger.exception("nodeSimilarity %s: tenant run failed", job_spec.name)
                errors[tenant] = str(exc)
                continue
            per_tenant.append(
                {
                    "tenant": tenant,
                    "nodes_compared": data.get("nodesCompared"),
                    "relationships_written": swap.get("relationships_written", 0),
                    "relationships_deleted": swap.get("relationships_deleted", 0),
                }
            )

        result: dict[str, Any] = {
            "algorithm": NODE_SIMILARITY_ALGORITHM,
            "nodes_compared": sum(int(t["nodes_compared"] or 0) for t in per_tenant),
            "relationships_written": sum(int(t["relationships_written"]) for t in per_tenant),
            "relationships_deleted": sum(int(t["relationships_deleted"]) for t in per_tenant),
            "unscoped_relationships_deleted": (cleaned[0] if cleaned else {}).get("relationships_deleted", 0),
            "write_edge": base.write_edge,
            "write_property": base.write_property,
            "top_k": base.config["topK"],
            "tenant_scoped": True,
            "tenants": len(per_tenant),
            "tenants_excluded": excluded,
            "unattributed_nodes": unattributed,
            "tenant_results": per_tenant,
            "evidence_filter": evidence_filter,
        }
        if qualified:
            result["qualified_evidence"] = True
        if errors:
            result["status"] = "partial" if per_tenant else "failed"
            result["error"] = f"{len(errors)} tenant run(s) failed"
            result["tenant_errors"] = errors
        logger.info(
            "nodeSimilarity %s (tenant-scoped): %s",
            job_spec.name,
            {k: result[k] for k in ("relationships_written", "tenants")},
        )
        return result

    async def _run_cooccurrence(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Build co-occurrence edges from bipartite projection.

        Applies OmniSage power-law pruning: for high-degree nodes (>10 edges),
        retain only d^0.86 edges to prevent hub dominance in community detection.
        """
        if not job_spec.sourceedge or not job_spec.writeedge:
            raise ValueError(f"Job {job_spec.name}: sourceedge and writeedge required")
        source_edge = sanitize_label(job_spec.sourceedge)
        write_edge = sanitize_label(job_spec.writeedge)
        db = self.domain_spec.domain.id
        pruning_alpha = 0.86
        from engine.config.settings import settings

        # G10/X06: pair only the job's label and own what it writes.
        owned = settings.gds_cooccurrence_owned_edges_enabled
        node_label = self._get_candidate_label(job_spec) if owned else None
        params: dict[str, Any] = {"job_id": job_spec.name} if owned else {}
        a_node, b_node = "(a)", "(b)"
        merge = f"MERGE (a)-[r:{write_edge}]->(b)"
        if node_label is not None:
            label = sanitize_label(node_label)
            owner = sanitize_label(OWNER_PROPERTY)
            a_node, b_node = f"(a:{label})", f"(b:{label})"
            # Never adopt an unmarked edge: it may be another producer's (X06).
            merge = f"MERGE (a)-[r:{write_edge} {{{owner}: $job_id}}]->(b)"

        # Step 1: Build co-occurrence edges. WITHDRAWN-READERS: a withdrawn edge links nothing.
        live = withdrawn_edges_excluded(self.domain_spec.domain.id)
        cooc_rels = ("_wa", "_wb") if live else ("", "")
        cooc_live = f" AND {live_edge('_wa')} AND {live_edge('_wb')}" if live else ""
        cypher = f"""
        MATCH {a_node}-[{cooc_rels[0]}:{source_edge}]->(common)<-[{cooc_rels[1]}:{source_edge}]-{b_node}
        WHERE id(a) < id(b){cooc_live}
        WITH a, b, count(common) AS weight
        WHERE weight >= 2
        {merge}
        SET r.weight = weight, r.updated_at = datetime()
        RETURN count(r) AS edges_created
        """
        result = await self.graph_driver.execute_query(cypher, parameters=params, database=db)
        edges = result[0]["edges_created"] if result else 0

        # Step 2: Power-law pruning — prune high-degree nodes to d^0.86 edges
        # Only prune nodes with >10 co-occurrence edges to avoid over-pruning
        if settings.gds_cooccurrence_deterministic_prune:
            prune_cypher = self._deterministic_cooccurrence_prune_cypher(write_edge, pruning_alpha, node_label)
        else:
            prune_cypher = self._legacy_cooccurrence_prune_cypher(write_edge, pruning_alpha, node_label)
        try:
            prune_result = await self.graph_driver.execute_query(prune_cypher, parameters=params, database=db)
            pruned = prune_result[0]["pruned_edges"] if prune_result else 0
        # broad-except retained (#642): F05: any prune failure after edges are written may report partial
        except Exception as e:
            if settings.gds_prune_failure_partial_enabled:
                # F05: the edges are written but the declared bound is not applied.
                logger.exception("Co-occurrence prune failed after %s edges were written", edges)
                return {
                    "status": "partial",
                    "edges_created": edges,
                    "edges_pruned": None,
                    "pruning_alpha": pruning_alpha,
                    "prune_error": str(e),
                }
            logger.warning(f"Power-law pruning skipped: {e}")
            pruned = 0

        logger.info(f"Co-occurrence: {edges} edges created/updated, {pruned} pruned (alpha={pruning_alpha})")
        return {"edges_created": edges, "edges_pruned": pruned, "pruning_alpha": pruning_alpha}

    @staticmethod
    def _owned_pattern(edge: str, node_label: str | None) -> str:
        """The prune's MATCH: any edge of the type, or (G10) this job's own edges between its label."""
        edge = sanitize_label(edge)
        if node_label is None:
            return f"""
        MATCH (n)-[r:{edge}]-()"""
        label = sanitize_label(node_label)
        owner = sanitize_label(OWNER_PROPERTY)
        return f"""
        MATCH (n:{label})-[r:{edge}]-(:{label})
        WHERE r.{owner} = $job_id"""

    @staticmethod
    def _deterministic_cooccurrence_prune_cypher(
        write_edge: str, pruning_alpha: float, node_label: str | None = None
    ) -> str:
        """RU-098 / CEG-COR-168: weight-ordered, deterministic power-law pruning.

        Every node with degree > 10 keeps its strongest
        ``keep_count = floor(degree ^ alpha)`` edges, ordered by ``r.weight``
        DESC with ``elementId(r)`` as the tie-break. An edge is deleted only
        when *both* endpoints prune and neither keeps it (two rejection votes),
        so a node never ends below its keep count and a node with degree <= 10
        keeps all of its edges. Identical input gives an identical result.
        ``write_edge`` arrives sanitized and is re-validated here. With
        ``node_label`` (G10) degree and deletion cover only edges this job
        owns (``$job_id``) between nodes of that label.
        """
        edge = sanitize_label(write_edge)
        alpha = cypher_number(pruning_alpha)
        return f"""
        {GDSScheduler._owned_pattern(edge, node_label)}
        WITH n, r
        ORDER BY r.weight DESC, elementId(r)
        WITH n, collect(r) AS edges
        WITH n, edges, size(edges) AS degree
        WHERE degree > 10
        WITH n, edges[toInteger(degree ^ {alpha})..] AS rejected
        UNWIND rejected AS r
        WITH r, count(*) AS votes
        WHERE votes = 2
        DELETE r
        RETURN count(r) AS pruned_edges
        """

    @staticmethod
    def _legacy_cooccurrence_prune_cypher(write_edge: str, pruning_alpha: float, node_label: str | None = None) -> str:
        """Pre-RU-098 prune: unordered collect, per-endpoint deletion."""
        edge = sanitize_label(write_edge)
        alpha = cypher_number(pruning_alpha)
        return f"""
        {GDSScheduler._owned_pattern(edge, node_label)}
        WITH n, collect(r) AS edges, count(r) AS degree
        WHERE degree > 10
        WITH n, edges, degree, toInteger(degree ^ {alpha}) AS keep_count
        WITH n, edges[keep_count..] AS to_prune
        UNWIND to_prune AS r
        DELETE r
        RETURN count(r) AS pruned_edges
        """

    async def _run_reinforcement(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """
        Weight edges by outcome feedback recorded on a declared interaction edge.

        Aggregates per (source, target) pair over ``sourceedge`` relationships:
        - a positive edge (``writeedge``) where at least one interaction carried
          ``success_value`` in ``outcome_property``;
        - a negative edge (``negative_writeedge``) where at least one carried
          ``failure_value``.

        Each edge gets ``count``, ``success_rate`` (positive edge only),
        ``last_event_date`` and ``recency_score = exp(-age_days / half_life)``.
        Optional aggregates are written only when the job names the property:
        ``value_property`` → ``aggregate_value``, ``quality_property`` →
        ``avg_quality``, ``reason_property`` → ``primary_reason``.

        Required job spec: ``sourceedge``, ``writeedge``, and the
        ``writeproperties`` entry ``negative_writeedge``. Optional entries with
        generic defaults: ``outcome_property`` (``outcome``), ``success_value``
        (``success``), ``failure_value`` (``failure``), ``timestamp_property``
        (``created_at``), ``positive_half_life_days`` (180), ``negative_half_life_days``
        (90), ``prune_below`` (0.1).
        """
        db = self.domain_spec.domain.id
        node_label = self._get_candidate_label(job_spec)
        source_edge = self._require_edge(job_spec, "sourceedge")
        positive_edge = self._require_edge(job_spec, "writeedge")
        negative_edge = sanitize_label(str(self._require_job_setting(job_spec, "negative_writeedge")))
        outcome_prop = sanitize_label(str(self._get_job_setting(job_spec, "outcome_property") or "outcome"))
        ts_prop = sanitize_label(str(self._get_job_setting(job_spec, "timestamp_property") or "created_at"))
        positive_half_life = self._get_job_parameter(job_spec, "positive_half_life_days", 180.0)
        negative_half_life = self._get_job_parameter(job_spec, "negative_half_life_days", 90.0)
        prune_below = self._get_job_parameter(job_spec, "prune_below", 0.1)

        # Outcome values are data and travel as $parameters, never as literals (C-009).
        params: dict[str, Any] = {
            "success_value": self._get_job_setting(job_spec, "success_value") or "success",
            "failure_value": self._get_job_setting(job_spec, "failure_value") or "failure",
            "positive_half_life": positive_half_life,
            "negative_half_life": negative_half_life,
            "prune_below": prune_below,
        }

        optional_sets: list[str] = []
        optional_with: list[str] = []
        value_prop = self._get_job_setting(job_spec, "value_property")
        if value_prop:
            safe = sanitize_label(str(value_prop))
            optional_with.append(
                f"sum(CASE WHEN t.{outcome_prop} = $success_value THEN coalesce(t.{safe}, 0) ELSE 0 END) AS total_value"
            )
            optional_sets.append("r.aggregate_value = total_value")
        quality_prop = self._get_job_setting(job_spec, "quality_property")
        if quality_prop:
            safe = sanitize_label(str(quality_prop))
            optional_with.append(
                f"avg(CASE WHEN t.{outcome_prop} = $success_value THEN t.{safe} ELSE null END) AS avg_quality"
            )
            optional_sets.append("r.avg_quality = avg_quality")
        extra_with = "".join(f",\n             {clause}" for clause in optional_with)
        extra_set = "".join(f",\n            {clause}" for clause in optional_sets)

        # Phase 1: positive reinforcement edges
        positive_cypher = f"""
        MATCH (src:{node_label})-[t:{source_edge}]->(dst:{node_label})
        WHERE t.{outcome_prop} IS NOT NULL{_live_t(db)}
        WITH src, dst,
             sum(CASE WHEN t.{outcome_prop} = $success_value THEN 1 ELSE 0 END) AS accepted,
             sum(CASE WHEN t.{outcome_prop} = $failure_value THEN 1 ELSE 0 END) AS rejected,
             max(CASE WHEN t.{outcome_prop} = $success_value THEN t.{ts_prop} ELSE null END) AS last_accept{extra_with}
        WHERE accepted > 0
        MERGE (src)-[r:{positive_edge}]->(dst)
        SET r.count = accepted,
            r.success_rate = toFloat(accepted) / (accepted + rejected),
            r.last_event_date = last_accept,
            r.recency_score = CASE
                WHEN last_accept IS NOT NULL
                THEN exp(-1.0 * duration.inDays(last_accept, datetime()).days / $positive_half_life)
                ELSE 0.0
            END{extra_set}
        RETURN count(r) AS accepted_edges
        """

        # Phase 2: negative signal edges
        reason_prop = self._get_job_setting(job_spec, "reason_property")
        reason_with = (
            f",\n             head(collect(t.{sanitize_label(str(reason_prop))})) AS primary_reason"
            if reason_prop
            else ""
        )
        reason_set = ",\n            r.primary_reason = primary_reason" if reason_prop else ""
        negative_cypher = f"""
        MATCH (src:{node_label})-[t:{source_edge}]->(dst:{node_label})
        WHERE t.{outcome_prop} = $failure_value{_live_t(db)}
        WITH src, dst,
             count(t) AS rejected,
             max(t.{ts_prop}) AS last_reject{reason_with}
        MERGE (src)-[r:{negative_edge}]->(dst)
        SET r.count = rejected,
            r.last_event_date = last_reject,
            r.recency_score = CASE
                WHEN last_reject IS NOT NULL
                THEN exp(-1.0 * duration.inDays(last_reject, datetime()).days / $negative_half_life)
                ELSE 0.0
            END{reason_set}
        RETURN count(r) AS rejected_edges
        """

        # Phase 3: prune stale reinforcement edges — split into separate queries
        prune_positive_cypher = f"""
        MATCH ()-[r:{positive_edge}]-()
        WHERE r.recency_score < $prune_below
        DELETE r
        RETURN count(r) AS pruned
        """
        prune_negative_cypher = f"""
        MATCH ()-[r:{negative_edge}]-()
        WHERE r.recency_score < $prune_below
        DELETE r
        RETURN count(r) AS pruned
        """

        accepted_result = await self.graph_driver.execute_query(positive_cypher, parameters=params, database=db)
        rejected_result = await self.graph_driver.execute_query(negative_cypher, parameters=params, database=db)

        accepted_count = accepted_result[0]["accepted_edges"] if accepted_result else 0
        rejected_count = rejected_result[0]["rejected_edges"] if rejected_result else 0

        from engine.config.settings import settings

        try:
            await self.graph_driver.execute_query(prune_positive_cypher, parameters=params, database=db)
            await self.graph_driver.execute_query(prune_negative_cypher, parameters=params, database=db)
        # broad-except retained (#642): F05: any prune failure after edges are written may report partial
        except Exception as e:
            if settings.gds_prune_failure_partial_enabled:
                # F05: edges are written, the stale-edge prune is not applied.
                logger.exception("Reinforcement prune failed after edges were written")
                return {
                    "status": "partial",
                    "accepted_edges": accepted_count,
                    "rejected_edges": rejected_count,
                    "prune_error": str(e),
                }
            logger.warning(f"Prune step skipped: {e}")

        logger.info(f"Reinforcement: {accepted_count} accepted edges, {rejected_count} rejected edges")
        return {
            "accepted_edges": accepted_count,
            "rejected_edges": rejected_count,
        }

    async def _run_temporal_recency(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """
        Create/update a recency overlay edge over a declared interaction edge.

        For each ``sourceedge`` whose ``timestamp_property`` is within
        ``max_age_days``, MERGE a ``writeedge`` carrying ``last_event_date`` and
        ``recency_score = exp(-age_days / half_life_days)``; overlay edges whose
        score fell below ``prune_below`` are deleted. ``count_property`` (optional)
        names an interaction-count property to carry over as ``recent_count``.

        Required job spec: ``sourceedge``, ``writeedge`` and the
        ``writeproperties`` entry ``timestamp_property``. Optional entries with
        generic defaults: ``half_life_days`` (90), ``max_age_days`` (207),
        ``prune_below`` (0.1).
        """
        db = self.domain_spec.domain.id
        node_label = self._get_candidate_label(job_spec)
        source_edge = self._require_edge(job_spec, "sourceedge")
        overlay_edge = self._require_edge(job_spec, "writeedge")
        ts_prop = sanitize_label(str(self._require_job_setting(job_spec, "timestamp_property")))
        params: dict[str, Any] = {
            "half_life": self._get_job_parameter(job_spec, "half_life_days", 90.0),
            "max_age_days": self._get_job_parameter(job_spec, "max_age_days", 207.0),
            "prune_below": self._get_job_parameter(job_spec, "prune_below", 0.1),
        }
        count_prop = self._get_job_setting(job_spec, "count_property")
        from engine.config.settings import settings

        if settings.gds_temporal_recency_decay_existing:
            return await self._run_temporal_recency_decaying(
                db=db,
                node_label=node_label,
                source_edge=source_edge,
                overlay_edge=overlay_edge,
                ts_prop=ts_prop,
                count_prop=count_prop,
                params=params,
            )
        count_set = (
            f",\n            r.recent_count = CASE WHEN age_days <= $half_life THEN coalesce(t.{sanitize_label(str(count_prop))}, 1) ELSE 0 END"
            if count_prop
            else ""
        )

        create_cypher = f"""
        MATCH (src:{node_label})-[t:{source_edge}]->(dst:{node_label})
        WHERE t.{ts_prop} IS NOT NULL{_live_t(db)}
        WITH src, dst, t,
             duration.inDays(t.{ts_prop}, datetime()).days AS age_days
        WHERE age_days <= $max_age_days
        MERGE (src)-[r:{overlay_edge}]->(dst)
        SET r.last_event_date = t.{ts_prop},
            r.recency_score = exp(-1.0 * age_days / $half_life){count_set}
        RETURN count(r) AS edges_created
        """

        prune_cypher = f"""
        MATCH ()-[r:{overlay_edge}]-()
        WHERE r.recency_score < $prune_below
        DELETE r
        RETURN count(r) AS edges_pruned
        """

        create_result = await self.graph_driver.execute_query(create_cypher, parameters=params, database=db)
        prune_result = await self.graph_driver.execute_query(prune_cypher, parameters=params, database=db)

        created = create_result[0]["edges_created"] if create_result else 0
        pruned = prune_result[0]["edges_pruned"] if prune_result else 0

        logger.info(f"Temporal recency: {created} edges created, {pruned} pruned")
        return {"edges_created": created, "edges_pruned": pruned}

    async def _run_temporal_recency_decaying(
        self,
        *,
        db: str,
        node_label: str,
        source_edge: str,
        overlay_edge: str,
        ts_prop: str,
        count_prop: Any | None,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """RU-097 / CEG-COR-037: per-pair aggregation and decay of existing edges.

        1. create — one row per (src, dst): the newest interaction within
           ``max_age_days`` is ``last_event_date`` and its age drives
           ``recency_score``; ``recent_count`` (only when ``count_property`` is
           declared) sums ``coalesce(t.<count_property>, 1)`` over the pair's
           interactions within ``half_life_days``.
        2. refresh — every existing overlay edge has ``recency_score``
           recomputed from its own ``last_event_date``, so an edge whose
           interactions aged out keeps decaying instead of freezing.
        3. prune — delete edges whose score fell below ``prune_below`` or whose
           ``last_event_date`` is older than ``max_age_days``.

        Refresh and prune match ``(:node_label)-[r:writeedge]->(:node_label)``,
        the same endpoints the create step MERGEs: the schema does not make
        ``writeedge`` unique per job, so a job sharing the type with another
        job over a different label must not rescale or delete that job's edges
        with its own ``half_life_days`` / ``max_age_days``. The directed pattern
        also counts each pruned relationship once.

        Labels and types arrive sanitized and are re-validated here; every
        value is a ``$param``.
        """
        node_label = sanitize_label(node_label)
        source_edge = sanitize_label(source_edge)
        overlay_edge = sanitize_label(overlay_edge)
        ts_prop = sanitize_label(ts_prop)
        count_agg = (
            ",\n             sum(CASE WHEN age_days <= $half_life "
            f"THEN coalesce(t.{sanitize_label(str(count_prop))}, 1) ELSE 0 END) AS recent_count"
            if count_prop
            else ""
        )
        count_set = ",\n            r.recent_count = recent_count" if count_prop else ""

        create_cypher = f"""
        MATCH (src:{node_label})-[t:{source_edge}]->(dst:{node_label})
        WHERE t.{ts_prop} IS NOT NULL{_live_t(db)}
        WITH src, dst, t,
             duration.inDays(t.{ts_prop}, datetime()).days AS age_days
        WHERE age_days <= $max_age_days
        WITH src, dst,
             max(t.{ts_prop}) AS last_event_date,
             min(age_days) AS newest_age_days{count_agg}
        MERGE (src)-[r:{overlay_edge}]->(dst)
        SET r.last_event_date = last_event_date,
            r.recency_score = exp(-1.0 * newest_age_days / $half_life){count_set}
        RETURN count(r) AS edges_created
        """

        refresh_cypher = f"""
        MATCH (:{node_label})-[r:{overlay_edge}]->(:{node_label})
        WHERE r.last_event_date IS NOT NULL
        WITH r, duration.inDays(r.last_event_date, datetime()).days AS age_days
        SET r.recency_score = exp(-1.0 * age_days / $half_life)
        RETURN count(r) AS edges_refreshed
        """

        prune_cypher = f"""
        MATCH (:{node_label})-[r:{overlay_edge}]->(:{node_label})
        WHERE r.recency_score < $prune_below
           OR (r.last_event_date IS NOT NULL
               AND duration.inDays(r.last_event_date, datetime()).days > $max_age_days)
        DELETE r
        RETURN count(r) AS edges_pruned
        """

        create_result = await self.graph_driver.execute_query(create_cypher, parameters=params, database=db)
        await self.graph_driver.execute_query(refresh_cypher, parameters=params, database=db)
        prune_result = await self.graph_driver.execute_query(prune_cypher, parameters=params, database=db)

        created = create_result[0]["edges_created"] if create_result else 0
        pruned = prune_result[0]["edges_pruned"] if prune_result else 0

        logger.info(f"Temporal recency: {created} edges created, {pruned} pruned")
        return {"edges_created": created, "edges_pruned": pruned}

    async def _run_geoproximity(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Build proximity edges based on haversine distance.

        Generic graph algorithm: the only vocabulary it needs is the node label,
        the output edge (``writeedge``, default ``COLOCATED_WITH``) and the
        coordinate properties (``lat_property``/``lon_property``). Nodes are paired
        by ``id_property``. The three properties are the domain's declarations
        (Stage 2 follow-up, item 8; the former ``lat``/``lon``/``entity_id``
        defaults return only with declared_structural_properties_required_enabled off).
        """
        db = self.domain_spec.domain.id

        max_km = self._get_job_parameter(job_spec, "max_km", 500.0)
        decay_km = self._get_job_parameter(job_spec, "decay_km", 200.0)
        node_label = self._get_candidate_label(job_spec)
        edge = sanitize_label(job_spec.writeedge or "COLOCATED_WITH")
        lat = sanitize_label(self._declared_job_setting(job_spec, "lat_property", "latitude"))
        lon = sanitize_label(self._declared_job_setting(job_spec, "lon_property", "longitude"))
        id_prop = sanitize_label(self._declared_job_setting(job_spec, "id_property", "geo_id"))

        # Use directional MERGE to avoid duplicate edges
        cypher = f"""
        MATCH (a:{node_label}), (b:{node_label})
        WHERE a.{id_prop} < b.{id_prop}
          AND a.{lat} IS NOT NULL AND b.{lat} IS NOT NULL
        WITH a, b,
             point.distance(
                 point({{latitude: a.{lat}, longitude: a.{lon}}}),
                 point({{latitude: b.{lat}, longitude: b.{lon}}})
             ) / 1000.0 AS dist_km
        WHERE dist_km <= $max_km
        MERGE (a)-[r:{edge}]->(b)
        SET r.distance_km = dist_km,
            r.proximity_score = 1.0 / (1.0 + dist_km / $decay_km)
        RETURN count(r) AS edges_created
        """
        result = await self.graph_driver.execute_query(
            cypher,
            parameters={"max_km": max_km, "decay_km": decay_km},
            database=db,
        )
        edges = result[0]["edges_created"] if result else 0
        logger.info(f"Geo-proximity: {edges} {edge} edges for {node_label}")
        return {"edges_created": edges}

    async def _run_equipment_sync(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Materialize boolean entity properties as edges to a declared type node.

        For every ``(property, type_name)`` pair in the ``property_mappings``
        entry, an entity whose boolean ``property`` is true gets a ``writeedge``
        to the ``writeto`` node whose ``type_key_property`` (default ``name``)
        equals ``type_name``. Required job spec: ``writeedge``, ``writeto`` and the
        ``writeproperties`` entry ``property_mappings`` — there is no built-in
        mapping table.
        """
        db = self.domain_spec.domain.id
        node_label = self._get_candidate_label(job_spec)
        edge = self._require_edge(job_spec, "writeedge")
        type_label = self._require_edge(job_spec, "writeto")
        type_key = sanitize_label(str(self._get_job_setting(job_spec, "type_key_property") or "name"))
        mappings = self._get_property_mappings(job_spec)

        # Property names are structural and pass sanitize_label; type names are
        # data (they may legitimately contain spaces or dashes) and travel as
        # $parameters, never as quoted literals (C-009).
        type_params: dict[str, Any] = {}
        case_statements = []
        for index, (prop, name) in enumerate(mappings):
            safe_prop = sanitize_label(prop)
            param_key = sanitize_label(f"type_name_{index}")
            type_params[param_key] = name
            case_statements.append(f"CASE WHEN f.{safe_prop} = true THEN ${param_key} END")
        case_list = ",\n            ".join(case_statements)

        cypher = f"""
        MATCH (f:{node_label})
        WITH f, [
            {case_list}
        ] AS type_names
        UNWIND type_names AS type_name
        WITH f, type_name WHERE type_name IS NOT NULL
        MATCH (e:{type_label} {{{type_key}: type_name}})
        MERGE (f)-[:{edge}]->(e)
        RETURN count(*) AS edges_created
        """
        result = await self.graph_driver.execute_query(cypher, parameters=type_params, database=db)
        edges = result[0]["edges_created"] if result else 0
        logger.info(f"Property edge sync: {edges} {edge} edges for {node_label}")
        return {"edges_created": edges}

    def _get_property_mappings(self, job_spec: GDSJobSpec) -> list[tuple[str, str]]:
        """Return the declared ``(boolean_property, type_name)`` pairs for a job.

        Declared under ``writeproperties`` as ``property_mappings: {prop: type}``.
        Fails explicitly when absent or empty — the engine carries no default
        table for any industry.
        """
        raw = self._require_job_setting(job_spec, "property_mappings")
        if not isinstance(raw, dict) or not raw:
            raise ValueError(
                f"Job {job_spec.name}: writeproperties entry 'property_mappings' must be a non-empty mapping "
                "of boolean property name to type name"
            )
        return [(str(k), str(v)) for k, v in raw.items()]

    async def _run_feedback_recalculation(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """Recalculate dimension weights based on accumulated outcomes."""
        del job_spec  # algorithm dispatch always passes the job spec
        from engine.feedback.signal_weights import SignalWeightCalculator, learned_weights_applied

        calculator = SignalWeightCalculator(self.graph_driver, self.domain_spec)
        weights = await calculator.recalculate_weights()
        # CEG-462: a recalculation writes DimensionWeight only under learned_weight_auto_apply_enabled.
        applied = len(weights) if learned_weights_applied() else 0
        logger.info(f"Feedback recalculation: {len(weights)} weights computed, {applied} applied")
        return {"algorithm": "feedback_recalculation", "weights_computed": len(weights), "weights_updated": applied}

    async def _run_causal_chain_scoring(self, job_spec: GDSJobSpec) -> dict[str, Any]:
        """
        Score entities by their causal chain depth and strength.

        Entities that appear in deeper, validated causal chains get higher
        causal_influence_score. This score becomes a scoring dimension
        available to the ScoringAssembler.
        """
        db = self.domain_spec.domain.id
        node_label = self._get_candidate_label(job_spec)
        write_prop = sanitize_label(job_spec.writeproperty or "causal_influence_score")

        # Build edge pattern from causal spec
        causal_spec = self.domain_spec.causal
        depth = int(causal_spec.chain_depth_limit)
        if causal_spec.causal_edges:
            safe_types = [sanitize_label(e.edge_type) for e in causal_spec.causal_edges]
            edge_pattern = "|".join(safe_types)
            rel_pattern = f"[:{edge_pattern}*1..{depth}]"
        elif structural_required():
            # CEG-NATIVE-CLOSURE-001 G22: with no declared causal edge type the
            # any-relationship pattern below scored every path as causation.
            raise UndeclaredStructuralPropertyError(
                f"{STRUCTURAL_DEFECT_PREFIX}GDS job {job_spec.name!r} (causal_chain_scoring) runs over a domain "
                "that declares no causal.causal_edges (the edge types it may read as causation)"
            )
        else:
            rel_pattern = f"[*1..{depth}]"

        # Calculate causal influence score per entity
        cypher = f"""
        MATCH (n:{node_label})
        OPTIONAL MATCH path = (n)-{rel_pattern}->(effect){_live_path_clause(db)}
        WITH n,
             count(DISTINCT effect) AS downstream_effects,
             max(length(path)) AS max_chain_depth,
             avg(CASE WHEN length(path) > 0 THEN
                 reduce(conf = 1.0, r IN relationships(path) | conf * coalesce(r.confidence, 0.5))
                 ELSE 0.0 END) AS avg_chain_confidence
        SET n.{write_prop} = CASE
            WHEN downstream_effects > 0
            THEN (toFloat(downstream_effects) * 0.4 +
                  toFloat(coalesce(max_chain_depth, 0)) * 0.3 +
                  coalesce(avg_chain_confidence, 0.0) * 0.3)
            ELSE 0.0
        END
        RETURN count(n) AS nodes_scored
        """
        result = await self.graph_driver.execute_query(cypher, database=db)
        scored = result[0]["nodes_scored"] if result else 0
        logger.info(f"Causal chain scoring: {scored} nodes scored for {node_label}")
        return {"algorithm": "causal_chain_scoring", "nodes_scored": scored}

    async def _run_stable_louvain(self, job_spec: GDSJobSpec, runs: int) -> dict[str, Any]:
        """S2-15: Run Louvain N times and report averaged stability metrics.

        HGKR paper runs each experiment 16 times and averages results.
        Louvain is non-deterministic, so each of the N runs writes its own
        community labels to the same ``writeproperty``: the persisted labels
        are from the last successful run. No per-node consensus is computed
        (community ids are not aligned across runs), and the result says so
        with ``consensus=False`` (RU-099 / CEG-COR-085, DEC-39 option A).

        Args:
            job_spec: GDS job specification.
            runs: Number of stability runs (default from job_spec.stability_runs).

        Returns:
            Result dict with the averaged ``communities`` and ``modularity``,
            ``stability_runs`` (successful runs), ``stability_coefficient``
            (1 - modularity range) and ``consensus`` (always False).
        """
        logger.info(f"Running stable Louvain with {runs} runs for {job_spec.name}")
        collected = await self._collect_stability_runs(job_spec, runs)
        if "results" not in collected:
            return collected
        all_results = collected["results"]
        partial = collected["partial"]

        if not all_results:
            return {"status": "failed", "error": "All stability runs failed"}

        # Aggregate: average community count and modularity
        avg_communities = sum(r.get("communities", 0) or 0 for r in all_results) / len(all_results)
        avg_modularity = sum(r.get("modularity", 0.0) or 0.0 for r in all_results) / len(all_results)

        return {
            "communities": round(avg_communities),
            "modularity": round(avg_modularity, 6),
            "stability_runs": len(all_results),
            "stability_coefficient": round(
                1.0
                - (
                    max(r.get("modularity", 0.0) or 0.0 for r in all_results)
                    - min(r.get("modularity", 0.0) or 0.0 for r in all_results)
                ),
                6,
            ),
            # Labels on the graph are the last successful run's, not a consensus.
            "consensus": False,
        } | ({"status": "partial", "error": "a stability run left a tenant unwritten"} if partial else {})

    async def _collect_stability_runs(self, job_spec: GDSJobSpec, runs: int) -> dict[str, Any]:
        all_results: list[dict[str, Any]] = []
        partial = False
        for i in range(runs):
            try:
                result = await self._run_louvain(job_spec)
            # broad-except retained (#642): one failed stability run is skipped; the others still decide
            except Exception as e:
                logger.warning(f"Stability run {i + 1}/{runs} failed: {e}")
                continue
            # M2-L8: the tenant-scoped path reports a status instead of raising; the native path never does.
            status = result.get("status")
            if status == "skipped":
                return result
            if status == "failed":
                logger.warning(f"Stability run {i + 1}/{runs} failed: {result.get('error')}")
                continue
            partial = partial or status == "partial"
            all_results.append(result)
        return {"results": all_results, "partial": partial}

    # ── Lifecycle ──────────────────────────────────────────

    async def trigger_job(self, job_name: str) -> dict[str, Any]:
        """Manually trigger a registered job by name."""
        for job_spec in self.domain_spec.gdsjobs:
            if job_spec.name == job_name:
                return await self.execute_job(job_spec)
        raise ValueError(f"Job '{job_name}' not found in domain spec")

    def start(self) -> None:
        self._started_at = datetime.now(tz=UTC)
        self.scheduler.start()
        logger.info("GDS scheduler started")

    def shutdown(self) -> None:
        self.scheduler.shutdown()
        logger.info("GDS scheduler shut down")

    async def get_job_history(self) -> list[dict[str, Any]]:
        """Get copy of job history (thread-safe)."""
        async with self._history_lock:
            return list(self._job_history)

    @property
    def job_history(self) -> list[dict[str, Any]]:
        """Synchronous access to job history. Use get_job_history() in async contexts."""
        return list(self._job_history)
