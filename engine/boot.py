"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [engine, boot, lifecycle]
owner: engine-team
status: active
--- /L9_META ---

engine/boot.py — Graph Cognitive Engine LifecycleHook

Concrete implementation of chassis.chassis_app.LifecycleHook for the
Graph Cognitive Engine.  This is the ONLY file that couples
engine internals to the chassis contract.

    L9_LIFECYCLE_HOOK=engine.boot:GraphLifecycle

NOTE: chassis/engine_boot.py was removed (was a stale duplicate of this file).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from neo4j.exceptions import DriverError, Neo4jError

from chassis.chassis_app import LifecycleHook
from engine.config.loader import DomainPackLoader
from engine.config.settings import (
    domain_declares_line_provenance,
    line_provenance_check_applies,
    line_provenance_configuration_defect,
    settings,
)
from engine.graph.driver import GraphDriver
from engine.handlers import init_dependencies
from engine.state import get_state

logger = logging.getLogger(__name__)

# How often the schema step boot skipped asks whether Neo4j is back (D8).
_SCHEMA_RETRY_INTERVAL_SECONDS = 10.0

# C-22: the scoring weight ceiling is checked per domain, per match direction,
# when a spec loads (DomainSpec cross-reference validation). Boot asserts no
# engine-wide weight set: scoring dimensions are the domain's declaration.


class SchemaInitAtBootError(RuntimeError):
    """D8: one or more domains' schema could not be initialised at boot."""

    def __init__(self, failures: dict[str, str]) -> None:
        self.failures = dict(failures)
        detail = "; ".join(f"{domain}: {reason}" for domain, reason in sorted(failures.items()))
        super().__init__(
            f"init_schema at boot failed for {len(failures)} domain(s): {detail} "
            "(INIT_SCHEMA_AT_BOOT_ENABLED=false restores the pre-D8 boot)"
        )


class DomainSettingOverridesError(RuntimeError):
    """DOMAIN-SETTINGS: an override names a domain this deployment does not carry."""


class LineProvenanceConfigurationError(RuntimeError):
    """D37 (M-P22): the flag combination would let one writer delete another's lines."""


class GraphLifecycle(LifecycleHook):
    """
    Wires Neo4j, domain packs, handler dependencies, and GDS scheduler
    lifecycle for the L9 Graph Cognitive Engine.
    """

    def __init__(self) -> None:
        self._graph_driver: GraphDriver | None = None
        self._domain_loader: DomainPackLoader | None = None
        self._schedulers: list[Any] = []
        self._compliance_flush_task: asyncio.Task[None] | None = None
        self._gate_reregistration_task: asyncio.Task[None] | None = None
        self._db_pool: Any | None = None
        self._neo4j_connected = False
        self._schema_pending = False
        self._schema_retry_task: asyncio.Task[None] | None = None

    @property
    def schema_ready(self) -> bool:
        """False from the moment boot skips the D8 schema step until it has succeeded."""
        return not self._schema_pending

    # --- lifecycle ----------------------------------------------------------

    async def startup(self) -> None:
        from engine.gds.scheduler import GDSScheduler

        await self._connect_neo4j()
        self._domain_loader = DomainPackLoader(
            config_path=str(settings.domains_root),
        )
        await self._connect_postgres_pool()

        graph_driver = self._graph_driver
        domain_loader = self._domain_loader
        if graph_driver is None or domain_loader is None:
            msg = "GraphLifecycle.startup requires a graph driver and domain loader"
            raise RuntimeError(msg)
        init_dependencies(graph_driver, domain_loader, db_pool=self._db_pool)

        # DOMAIN-SETTINGS: an override for a domain this deployment does not carry is a mistake.
        self._check_domain_setting_overrides(domain_loader)

        # D37 (M-P22): refuse the precedence-only half-configuration over a line_provenance domain.
        self._check_line_provenance_configuration()

        # D8: schema before serving or registering with Gate.
        if settings.init_schema_at_boot_enabled:
            await self._init_domain_schemas()
            if self._schema_pending:
                self._schema_retry_task = asyncio.create_task(self._retry_domain_schemas())

        await self._register_with_gate_if_needed()
        self._start_gds_schedulers(GDSScheduler)

        # W4-04: Start periodic compliance audit flush task
        self._compliance_flush_task = asyncio.create_task(self._compliance_flush_loop())
        logger.info(
            "W4-04: Compliance flush task started (interval=%ds, buffer_max=%d)",
            settings.compliance_flush_interval,
            settings.compliance_buffer_max,
        )

        # W6-03: Register GDS health probe
        if settings.gds_enabled and self._registered_schedulers():
            self._register_gds_health_probe()

        # M2-L7 (D4 = A): obligation recovery runs as a background task; it never blocks startup.
        if settings.graph_inference_obligation_recovery_enabled:
            from engine.feedback.obligation_recovery import start_recovery

            start_recovery(self._graph_driver, self._domain_loader)

        logger.info("GraphLifecycle.startup complete")

    async def _connect_neo4j(self) -> None:
        """Connect the graph driver; an unreachable Neo4j does not stop the container."""
        logger.info("GraphLifecycle.startup → connecting Neo4j")
        self._graph_driver = GraphDriver(
            uri=settings.neo4j_uri,
            username=settings.neo4j_username,
            password=settings.neo4j_password,
        )
        try:
            await self._graph_driver.connect()
            self._neo4j_connected = True
            logger.info("GraphLifecycle.startup → Neo4j connected")
        # broad-except retained (#642): Neo4j unreachable at startup must not stop the container
        except Exception as exc:
            # Neo4j unreachable at startup — container comes up anyway.
            # Health endpoint will report neo4j=error:connection_failed.
            # The driver retries on first query; no need to crash here.
            logger.warning("GraphLifecycle.startup → Neo4j unavailable: %s", exc)

    async def _connect_postgres_pool(self) -> None:
        """Optional Postgres pool for ComplianceEngine audit-flush persistence."""
        # W4-04: Optional Postgres pool for ComplianceEngine audit-flush persistence.
        # Soft dependency — None (disabled flush) if DSN unset or Postgres unreachable.
        if not settings.postgres_dsn:
            logger.info("POSTGRES_DSN not set — compliance audit flush disabled")
            return
        try:
            import asyncpg

            self._db_pool = await asyncpg.create_pool(dsn=settings.postgres_dsn, min_size=1, max_size=5)
            logger.info("GraphLifecycle.startup → Postgres audit pool connected")
        # broad-except retained (#642): any audit-pool failure leaves the pool unset; startup continues
        except Exception as exc:
            logger.warning("GraphLifecycle.startup → Postgres audit pool unavailable: %s", exc)
            self._db_pool = None

    async def _register_with_gate_if_needed(self) -> None:
        """SDK participation is the default; the CEG loop runs only when that flag is off."""
        if not settings.sdk_participation_enabled:
            from engine.gate_registration import register_node_with_gate, reregister_with_gate_forever

            await register_node_with_gate()
            if settings.gate_reregistration_enabled and settings.gate_reregistration_interval_seconds > 0:
                self._gate_reregistration_task = asyncio.create_task(
                    reregister_with_gate_forever(settings.gate_reregistration_interval_seconds)
                )
            return

    def _start_gds_schedulers(self, scheduler_cls: Any) -> None:
        """Start GDS schedulers for all loaded domains when GDS is enabled."""
        # RU-007: with gds_shared_scheduler_registry each started scheduler is
        # registered in EngineState.gds_schedulers (init_dependencies ran above),
        # the one registry admin gds_* reuses and EngineState.shutdown stops.
        if not settings.gds_enabled:
            logger.info("GDS disabled via settings.gds_enabled=False — skipping scheduler startup")
            return
        if self._domain_loader is None:
            return
        for domain_id in self._domain_loader.list_domains():
            self._start_one_gds_scheduler(domain_id, scheduler_cls)

    def _start_one_gds_scheduler(self, domain_id: str, scheduler_cls: Any) -> None:
        """Start one domain's GDS scheduler; a failure is logged and startup continues."""
        if self._domain_loader is None:
            return
        try:
            spec = self._domain_loader.load_domain(domain_id)
            if spec.gdsjobs and self._start_domain_scheduler(domain_id, spec, scheduler_cls):
                logger.info(
                    "GDS scheduler started for domain=%s (%d jobs)",
                    domain_id,
                    len(spec.gdsjobs),
                )
        # broad-except retained (#642): one domain's scheduler failing must not stop startup
        except Exception as exc:
            logger.warning(
                "Failed to start GDS scheduler for domain=%s: %s",
                domain_id,
                exc,
            )

    @staticmethod
    def _check_domain_setting_overrides(domain_loader: DomainPackLoader) -> None:
        """DOMAIN-SETTINGS: fail startup when ``DOMAIN_SETTING_OVERRIDES`` names a domain with no pack directory.

        A misspelled id would otherwise switch nothing on and say nothing. A pack that is there but
        withheld does not stop the process: the other domains are still served.
        """
        if not settings.domain_setting_overrides:
            return
        unknown = sorted(set(settings.domain_setting_overrides) - domain_loader.pack_directories())
        if unknown:
            msg = f"DOMAIN_SETTING_OVERRIDES names domains without a pack directory: {', '.join(unknown)}"
            raise DomainSettingOverridesError(msg)

    def _check_line_provenance_configuration(self) -> None:
        """D37 (M-P22): fail startup on precedence on, writer-scoped line delete off, and a
        served domain declaring ``line_provenance`` (the legacy stale-line delete crosses
        writers there). Under any other flag combination nothing is loaded or checked.

        Only domains the loader serves (``list_domains``) are inspected: a pack the loader
        withholds is never served, so it cannot be synced and the delete is unreachable.
        A pack served under ``UNVALIDATED_DOMAIN_PACKS_ENABLED`` is listed, so it is checked.
        """
        if self._domain_loader is None or not line_provenance_check_applies(settings):
            return
        declaring: list[str] = []
        for domain_id in self._domain_loader.list_domains():
            try:
                spec = self._domain_loader.load_domain(domain_id)
            # broad-except retained (#642): a domain that no longer loads is skipped and reported
            except Exception as exc:
                # Listed but no longer loadable (e.g. changed on disk): not served; reported where loaded.
                logger.warning("D37: line_provenance check could not load domain=%s: %s", domain_id, exc)
                continue
            if domain_declares_line_provenance(spec):
                declaring.append(domain_id)
        defect = line_provenance_configuration_defect(settings, declaring)
        if defect is not None:
            raise LineProvenanceConfigurationError(defect)

    async def _init_domain_schemas(self) -> None:
        """D8: run ``init_schema`` for every loaded domain at startup.

        Idempotent (``CREATE ... IF NOT EXISTS``), so several engines booting
        against one database at once each succeed. Failure policy: a domain whose
        schema cannot be initialised while Neo4j is reachable fails startup with
        ``SchemaInitAtBootError`` naming every failed domain. ``strict=True``
        makes every constraint failure count (admin ``init_schema`` logs and
        skips them), except the Community-edition existence skip. When Neo4j was
        unreachable at connect, the boot contract above stands (the container
        comes up; health reports neo4j=error): the skip is logged at ERROR,
        ``schema_ready`` is False, and ``_retry_domain_schemas`` runs the same
        strict path once Neo4j is back
        (``admin init_schema`` is best-effort and keeps the name heuristic).
        """
        from engine.handlers import _init_schema

        if self._domain_loader is None or self._graph_driver is None:
            return
        domain_ids = self._domain_loader.list_domains()
        if not self._neo4j_connected:
            self._schema_pending = True
            logger.error(
                "D8: init_schema at boot skipped, Neo4j unavailable; not ready until it has run for: %s",
                ", ".join(domain_ids) or "(no domains)",
            )
            return
        failures: dict[str, str] = {}
        for domain_id in domain_ids:
            try:
                spec = self._domain_loader.load_domain(domain_id)
                count = await _init_schema(self._graph_driver, spec, strict=True)
            # broad-except retained (#642): any init_schema failure is recorded per domain (D8)
            except Exception as exc:
                failures[domain_id] = f"{type(exc).__name__}: {exc}"
                logger.exception("D8: init_schema at boot failed for domain=%s", domain_id)
                continue
            logger.info("D8: init_schema at boot for domain=%s (%d constraints ensured)", domain_id, count)
        if failures:
            raise SchemaInitAtBootError(failures)
        self._schema_pending = False

    async def _retry_domain_schemas(self) -> None:
        """D8: run the schema step boot skipped, once Neo4j answers; ends when it has succeeded.

        A failure keeps ``schema_ready`` False and is retried: right after a
        Neo4j start a tenant database can still be coming online, and an operator
        can repair a missing one without restarting this process.
        """
        while self._schema_pending and self._graph_driver is not None:
            await asyncio.sleep(_SCHEMA_RETRY_INTERVAL_SECONDS)
            try:
                await self._graph_driver.get_driver().verify_connectivity()
                self._neo4j_connected = True
                await self._init_domain_schemas()
            except SchemaInitAtBootError as exc:
                logger.error("D8: Neo4j is back but the schema step failed; not ready, retrying: %s", exc)
            except (Neo4jError, DriverError, OSError, RuntimeError) as exc:
                logger.warning("D8: schema step still waiting for Neo4j: %s", exc)
            else:
                logger.info("D8: schema step completed after Neo4j came back")

    def _start_domain_scheduler(self, domain_id: str, spec: Any, scheduler_cls: Any) -> bool:
        """Start one domain's GDS scheduler and record it; False if already registered.

        RU-007: with gds_shared_scheduler_registry the scheduler goes into
        EngineState.gds_schedulers (one per domain id); otherwise the boot-local list.
        """
        shared_registry = settings.gds_shared_scheduler_registry
        if shared_registry and domain_id in get_state().gds_schedulers:
            return False
        scheduler = scheduler_cls(spec, self._graph_driver)
        scheduler.register_jobs()
        scheduler.start()
        if shared_registry:
            get_state().gds_schedulers[domain_id] = scheduler
        else:
            self._schedulers.append(scheduler)
        return True

    def _registered_schedulers(self) -> list[Any]:
        """Schedulers the W6-03 probe inspects.

        RU-007: the EngineState registry when gds_shared_scheduler_registry is on;
        the boot-local list otherwise. Read at probe time, not captured.
        """
        if settings.gds_shared_scheduler_registry:
            return list(get_state().gds_schedulers.values())
        return list(self._schedulers)

    def _register_gds_health_probe(self) -> None:
        """W6-03: Register a health probe that checks GDS algorithm staleness."""

        async def gds_health_check() -> dict[str, Any]:
            from datetime import UTC, datetime

            from engine.gds.staleness import StalenessPolicy

            policy = StalenessPolicy.from_settings()
            now = datetime.now(tz=UTC)
            if settings.gds_health_last_attempt_enabled:
                return await self._gds_health_by_last_attempt(policy, now)
            return await self._gds_health_by_newest_entry(policy, now)

        self._gds_health_check = gds_health_check
        logger.info("W6-03: GDS health probe registered")

    @staticmethod
    def _history_key(entry: dict[str, Any], per_schedule: bool) -> Any:
        """GDS-STALE-01: job name per schedule; off keeps the legacy algorithm key."""
        if per_schedule:
            return entry.get("job") or entry.get("algorithm", "unknown")
        return entry.get("algorithm") or entry.get("job", "unknown")

    async def _gds_health_by_newest_entry(self, policy: Any, now: Any) -> dict[str, Any]:
        """W6-03 legacy verdict (gds_health_last_attempt_enabled off): newest entry per key."""
        from engine.gds.staleness import job_staleness, parse_history_timestamp

        stale_jobs: list[str] = []
        for scheduler in self._registered_schedulers():
            history = await scheduler.get_job_history()
            jobs = {job.name: job for job in scheduler.domain_spec.gdsjobs}
            # Most recent entry per job. GDS-STALE-01 keys by job name, so two
            # jobs sharing an algorithm are judged separately; off keeps the
            # legacy algorithm key.
            seen: set[str] = set()
            for entry in reversed(history):
                key = self._history_key(entry, policy.per_schedule)
                if key in seen:
                    continue
                seen.add(key)
                verdict = job_staleness(
                    jobs.get(entry.get("job", "")),
                    parse_history_timestamp(entry.get("timestamp")),
                    now,
                    policy,
                )
                if verdict.stale:
                    stale_jobs.append(key)
        if stale_jobs:
            return {"gds": f"degraded: stale jobs: {', '.join(stale_jobs)}"}
        return {"gds": "ok"}

    async def _gds_health_by_last_attempt(self, policy: Any, now: Any) -> dict[str, Any]:
        """CEG-NATIVE-CLOSURE-001 F07: every declared job, judged by assess_gds_health.

        A job with no successful run (never run after boot included) or whose
        latest success is past its deadline is stale; a job whose success is
        fresh but whose latest attempt is not ``success`` is unhealthy.
        """
        from engine.gds.staleness import assess_gds_health

        stale_jobs: list[str] = []
        unhealthy: list[str] = []
        for scheduler in self._registered_schedulers():
            history = await scheduler.get_job_history()
            jobs = list(scheduler.domain_spec.gdsjobs)
            verdicts = assess_gds_health(jobs, history, now, policy)
            self._classify_gds_verdicts(jobs, verdicts, policy, stale_jobs, unhealthy)
        problems = []
        if stale_jobs:
            problems.append(f"stale jobs: {', '.join(stale_jobs)}")
        if unhealthy:
            problems.append(f"unhealthy jobs: {', '.join(unhealthy)}")
        return {"gds": f"degraded: {'; '.join(problems)}"} if problems else {"gds": "ok"}

    @staticmethod
    def _classify_gds_verdicts(
        jobs: list[Any],
        verdicts: dict[str, Any],
        policy: Any,
        stale_jobs: list[str],
        unhealthy: list[str],
    ) -> None:
        """Append each stale label (once) and each unhealthy ``label (status)``."""
        # GDS-STALE-01 off keeps the legacy algorithm key in the message.
        algorithm = {job.name: job.algorithm for job in jobs}
        for name, verdict in verdicts.items():
            label = name if policy.per_schedule else algorithm.get(name, name)
            if verdict.stale:
                if label not in stale_jobs:
                    stale_jobs.append(label)
            elif not verdict.healthy:
                unhealthy.append(f"{label} ({verdict.last_attempt_status})")

    async def shutdown(self) -> None:
        logger.info("GraphLifecycle.shutdown → stopping schedulers and closing Neo4j pool")

        # M2-L7: cancel obligation recovery; durable obligation state carries what it had not finished.
        if get_state().inference_recovery_task is not None:
            from engine.feedback.obligation_recovery import stop_recovery

            await stop_recovery()

        if self._schema_retry_task is not None:
            self._schema_retry_task.cancel()
            await asyncio.gather(self._schema_retry_task, return_exceptions=True)
            self._schema_retry_task = None

        if self._gate_reregistration_task is not None:
            self._gate_reregistration_task.cancel()
            await asyncio.gather(self._gate_reregistration_task, return_exceptions=True)
            self._gate_reregistration_task = None

        # W4-04: Cancel compliance flush task
        if self._compliance_flush_task is not None:
            self._compliance_flush_task.cancel()
            # gather() absorbs the cancelled task's CancelledError, so shutdown
            # continues; a cancellation of shutdown itself still propagates.
            # python:S7497: CancelledError is never swallowed on either flag path.
            await asyncio.gather(self._compliance_flush_task, return_exceptions=True)
            self._compliance_flush_task = None
            logger.info("W4-04: Compliance flush task stopped")

        # Final flush of all compliance engines before shutdown
        state = get_state()
        for domain_id, ce in state.compliance_engines.items():
            try:
                await ce.flush_audit()
            # broad-except retained (#642): a failed final flush must not skip the other domains
            except Exception as exc:
                logger.warning("Final compliance flush failed for %s: %s", domain_id, exc)

        # W4-04: state.shutdown() closes the shared Postgres audit pool (state._db_pool,
        # same object as self._db_pool below) — do not close it a second time here.
        await state.shutdown()
        self._db_pool = None

        logger.info("GraphLifecycle.shutdown complete")

    # --- W4-04: compliance flush loop ----------------------------------------

    async def _compliance_flush_loop(self) -> None:
        """Periodically flush audit entries from all compliance engine singletons."""
        interval = settings.compliance_flush_interval
        while True:
            try:
                await asyncio.sleep(interval)
                state = get_state()
                for domain_id, ce in tuple(state.compliance_engines.items()):
                    try:
                        await ce.flush_audit()
                    # broad-except retained (#642): one domain's flush failure must not stop the loop
                    except Exception as exc:
                        logger.warning("Compliance flush failed for domain=%s: %s", domain_id, exc)
            # broad-except retained (#642): the flush loop must survive any iteration error
            except Exception as exc:
                logger.warning("Compliance flush loop error: %s", exc)

    # --- action routing -----------------------------------------------------

    async def execute(
        self,
        action: str,
        payload: dict[str, Any],
        tenant: str,
        trace_id: str,
    ) -> dict[str, Any]:
        """Delegate to chassis.actions.execute_action (PacketEnvelope bridge)."""
        from chassis.actions import execute_action

        return await execute_action(
            action=action,
            payload=payload,
            tenant=tenant,
            trace_id=trace_id,
        )
