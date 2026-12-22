"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [state, lifecycle, sel4]
owner: engine-team
status: active
--- /L9_META ---

engine/state.py — Explicit Engine State Management (seL4 W4-01)

Single, explicit container for all CEG engine shared mutable state.
Replaces module-level globals in engine/handlers.py with a well-defined
EngineState class accessible via get_state().

seL4 Analogue: seL4 requires that all kernel mutable state is fully
explicit — no hidden globals, no partially-initialised singletons.
EngineState is the CEG equivalent.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from engine.compliance.engine import ComplianceEngine
    from engine.config.loader import DomainPackLoader
    from engine.gds.scheduler import GDSScheduler
    from engine.graph.driver import GraphDriver

logger = logging.getLogger(__name__)

# M2-L6 (graph_inference_stage_counters_enabled): the fixed key set counted per tenant. Decisions are
# graph_inference_trigger's DECISION_* values; dispositions are gate_egress.classify_intake_ack's statuses
# ("pending" is a send failure or a zero intake, left pending). Nothing outside these keys is stored.
INFERENCE_STAGE_KEYS: dict[str, tuple[str, ...]] = {
    "decisions": (
        "unchanged",
        "no_findings",
        "same_findings",
        "emit",
        "entity_not_found_for_tenant",
        "superseded_by_concurrent_evaluation",
        "obligation_constraint_missing",
        "retract",  # M2-L3: graph_inference_retraction_enabled
    ),
    "dispositions": ("accepted", "partial", "unconfirmed", "blocked", "skipped", "pending"),
    # M2-L3 (L3-x): a committed node sync's rows written or refused stale, and under contract v1 Half B
    # (sync_enriched_withdrawal_enabled) the fields withdrawn or left because their stored value is observed.
    "graph_application": ("synced", "stale", "withdrawn", "withdrawal_not_applicable_observed"),
}
# Tenants counted when no allowlist bounds them; activity of further tenants is not counted (overflow).
MAX_STAGE_COUNTER_TENANTS = 256
# What the counters do not and cannot say: stages EIE observes, never inferred by CEG.
INFERENCE_STAGE_BOUNDARY: dict[str, str] = {
    "accepted": "eie_intake_acknowledgement_only",
    "consumption": "not_observed_by_ceg",
    "retention": "not_observed_by_ceg",
    "result_persistence": "not_observed_by_ceg",
}
# constraint_ensure_memo_enabled: how long a request-path constraint this process confirmed is not
# ensured again, and how many confirmations are kept (C-24: bounded and expiring). The TTL is the
# bound an operator can rely on: a constraint dropped while the process runs is ensured again by
# the first request that needs it more than this many seconds after the last confirmation.
CONSTRAINT_MEMO_TTL_SECONDS = 30.0
CONSTRAINT_MEMO_MAX_ENTRIES = 1024


class EngineState:
    """Explicit, async-safe container for all CEG engine shared mutable state.

    All public attributes are accessed via properties that raise RuntimeError
    if the state has not been initialized. Mutation only through dedicated
    lifecycle methods (initialize, shutdown, reset).
    """

    def __init__(self) -> None:
        self._lock: asyncio.Lock = asyncio.Lock()
        # Public read-only marker via lifecycle_token: replaced only by reset().
        self._lifecycle_token: object = object()
        self._initialized: bool = False
        self._initialize_time: float = 0.0
        self._shutdown_time: float = 0.0

        # Core dependencies (None until initialized)
        self._graph_driver: GraphDriver | None = None
        self._domain_loader: DomainPackLoader | None = None
        self._gds_schedulers: dict[str, GDSScheduler] = {}
        self._compliance_engines: dict[str, ComplianceEngine] = {}
        self._tenant_allowlist: set[str] | None = None  # None = all tenants allowed
        self._db_pool: Any | None = None  # optional asyncpg pool for compliance audit flush
        # graph_inference_trigger: running deliveries (bounded); constraint-confirmed dbs.
        self._inference_deliveries: set[asyncio.Task[Any]] = set()
        self._inference_constraint_databases: set[str] = set()
        # M2-L6: per-tenant stage counters (fixed keys, bounded tenants) and the uncounted overflow.
        self._inference_stage_counts: dict[str, dict[str, dict[str, int]]] = {}
        self._inference_stage_overflow: int = 0
        # M2-L7: the obligation recovery task (graph_inference_obligation_recovery_enabled), if started.
        self._inference_recovery_task: asyncio.Task[Any] | None = None
        # constraint_ensure_memo_enabled: (database, constraint statement) -> monotonic time of the
        # confirmation, and the driver that made them. Bounded and expiring (constants above).
        self._confirmed_constraints: dict[tuple[str, str], float] = {}
        self._confirmed_constraints_driver: object | None = None

    # ------------------------------------------------------------------
    # Properties (read-only after initialization)
    # ------------------------------------------------------------------

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    @property
    def lifecycle_token(self) -> object:
        """Read-only marker that changes exactly when the engine lifecycle is reset.

        A fresh ``object()`` is assigned in ``__init__`` and again in ``reset()``;
        nothing else changes it. Callers (``engine/feedback/obligation_recovery.py``)
        compare identities to tell a loop recorded in a previous lifecycle apart from
        one in the current lifecycle.
        """
        return self._lifecycle_token

    @property
    def graph_driver(self) -> GraphDriver:
        if self._graph_driver is None:
            msg = "EngineState.graph_driver accessed before initialize(). Call await state.initialize() first."
            raise RuntimeError(msg)
        return self._graph_driver

    @property
    def domain_loader(self) -> DomainPackLoader:
        if self._domain_loader is None:
            msg = "EngineState.domain_loader accessed before initialize(). Call await state.initialize() first."
            raise RuntimeError(msg)
        return self._domain_loader

    @property
    def gds_schedulers(self) -> dict[str, Any]:
        return self._gds_schedulers

    @property
    def compliance_engines(self) -> dict[str, ComplianceEngine]:
        return self._compliance_engines

    @property
    def tenant_allowlist(self) -> set[str] | None:
        return self._tenant_allowlist

    @property
    def inference_deliveries(self) -> set[asyncio.Task[Any]]:
        return self._inference_deliveries

    @property
    def inference_constraint_databases(self) -> set[str]:
        return self._inference_constraint_databases

    @property
    def inference_recovery_task(self) -> asyncio.Task[Any] | None:
        return self._inference_recovery_task

    def set_inference_recovery_task(self, task: asyncio.Task[Any] | None) -> None:
        """M2-L7: hold the recovery task so shutdown and reset can cancel it."""
        self._inference_recovery_task = task

    def cancel_inference_recovery_task(self) -> asyncio.Task[Any] | None:
        """M2-L7: cancel and forget the recovery task; returns it so an async caller can await it."""
        task, self._inference_recovery_task = self._inference_recovery_task, None
        if task is not None and not task.done():
            try:
                task.cancel()
            except RuntimeError:  # its event loop is already closed (reset between test loops)
                logger.debug("recovery task's loop is closed; nothing to cancel")
        return task

    @property
    def db_pool(self) -> Any | None:
        """Optional asyncpg pool for ComplianceEngine audit flush.

        Unlike graph_driver/domain_loader, this is a soft dependency —
        returns None (never raises) when Postgres is not configured or
        unreachable. Callers must handle the None case (see
        ComplianceEngine.flush_audit()).
        """
        return self._db_pool

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def initialize(
        self,
        graph_driver: GraphDriver,
        domain_loader: DomainPackLoader,
        tenant_allowlist: set[str] | None = None,
        db_pool: Any | None = None,
    ) -> None:
        """Initialize the engine state. Idempotent — second call logs warning and returns."""
        async with self._lock:
            if self._initialized:
                logger.warning("EngineState.initialize() called on already-initialized state")
                return

            self._graph_driver = graph_driver
            self._domain_loader = domain_loader
            self._gds_schedulers = {}
            self._compliance_engines = {}
            self._db_pool = db_pool

            # Resolve tenant allowlist from parameter or environment
            if tenant_allowlist is not None:
                self._tenant_allowlist = tenant_allowlist
            else:
                allowlist_raw = os.getenv("TENANT_ALLOWLIST", "")
                if allowlist_raw.strip():
                    self._tenant_allowlist = {t.strip() for t in allowlist_raw.split(",") if t.strip()}
                    logger.info("Tenant allowlist configured: %s", self._tenant_allowlist)
                else:
                    self._tenant_allowlist = None
                    logger.warning("No TENANT_ALLOWLIST configured — all tenants accessible")

            self._initialize_time = time.time()
            self._initialized = True
            logger.info("EngineState initialized at %.3f", self._initialize_time)

    async def shutdown(self) -> None:
        """Gracefully shut down: stop schedulers, close driver, clear state."""
        async with self._lock:
            if not self._initialized:
                return

            logger.info("Shutting down EngineState...")

            # Stop GDS schedulers
            for domain_id, scheduler in self._gds_schedulers.items():
                # RU-007: with GDS disabled admin registers a scheduler for manual
                # trigger without starting APScheduler; there is nothing to stop.
                if getattr(getattr(scheduler, "scheduler", None), "running", True) is False:
                    logger.info("GDS scheduler for domain=%s was never started", domain_id)
                    continue
                try:
                    scheduler.shutdown()
                    logger.info("GDS scheduler stopped for domain=%s", domain_id)
                # broad-except retained (#642): one scheduler failing to stop must not skip the remaining closes
                except Exception as exc:
                    logger.warning("Scheduler shutdown error for %s: %s", domain_id, exc)
            self._gds_schedulers.clear()

            # Clear compliance engines
            self._compliance_engines.clear()

            # M2-L7: stop obligation recovery before its driver closes (durable state resumes it next boot)
            self.cancel_inference_recovery_task()

            # Close graph driver
            if self._graph_driver is not None:
                try:
                    await self._graph_driver.close()
                # broad-except retained (#642): a driver failing to close must not skip the pool close and reset
                except Exception as exc:
                    logger.warning("Error closing graph driver: %s", exc)

            # Close Postgres pool (compliance audit flush)
            if self._db_pool is not None:
                try:
                    await self._db_pool.close()
                # broad-except retained (#642): a pool failing to close must not skip the state reset
                except Exception as exc:
                    logger.warning("Error closing db_pool: %s", exc)

            self._graph_driver = None
            self._domain_loader = None
            self._tenant_allowlist = None
            self._db_pool = None
            self._inference_constraint_databases.clear()  # confirmations belong to the old driver
            self._clear_confirmed_constraints()
            self._shutdown_time = time.time()
            self._initialized = False
            logger.info("EngineState shut down at %.3f", self._shutdown_time)

    def reset(self) -> None:
        """Synchronous reset for test isolation. Does NOT close driver."""
        self._initialized = False
        self._initialize_time = 0.0
        self._graph_driver = None
        self._domain_loader = None
        self._gds_schedulers = {}
        self._compliance_engines = {}
        self._tenant_allowlist = None
        self._db_pool = None
        self._inference_deliveries = set()
        self._inference_constraint_databases = set()
        self._inference_stage_counts = {}
        self._inference_stage_overflow = 0
        self._clear_confirmed_constraints()
        self.cancel_inference_recovery_task()
        self._lock = asyncio.Lock()
        self._lifecycle_token = object()

    # ------------------------------------------------------------------
    # Confirmed request-path constraints (constraint_ensure_memo_enabled)
    # ------------------------------------------------------------------

    def constraint_confirmed(self, driver: object, database: str, statement: str) -> bool:
        """Whether ``driver`` confirmed ``statement``'s constraint in ``database`` within the TTL.

        ``statement`` is the whole ``CREATE CONSTRAINT`` text (name, label or
        relationship type, properties), so one constraint never answers for
        another and one database never answers for another. An expired entry is
        dropped and reads as unconfirmed; so does every entry of another driver.
        """
        if driver is not self._confirmed_constraints_driver:
            return False
        key = (database, statement)
        confirmed_at = self._confirmed_constraints.get(key)
        if confirmed_at is None:
            return False
        if time.monotonic() - confirmed_at >= CONSTRAINT_MEMO_TTL_SECONDS:
            del self._confirmed_constraints[key]
            return False
        return True

    def confirm_constraint(self, driver: object, database: str, statement: str, asked_at: float) -> None:
        """Record that ``driver`` confirmed ``statement``'s constraint in ``database``.

        Call only after the ensure returned. ``asked_at`` is ``time.monotonic()``
        taken before the ensure was sent, so a confirmation is never counted for
        longer than the TTL after the moment the database last answered for it.
        Another driver's confirmations are discarded; at the bound the oldest
        confirmation is.
        """
        if driver is not self._confirmed_constraints_driver:
            self._confirmed_constraints = {}
            self._confirmed_constraints_driver = driver
        memo = self._confirmed_constraints
        key = (database, statement)
        if key not in memo and len(memo) >= CONSTRAINT_MEMO_MAX_ENTRIES:
            del memo[min(memo, key=memo.__getitem__)]
        memo[key] = asked_at

    def forget_constraints(self, database: str) -> None:
        """Drop every confirmation for ``database``: its next guarded request ensures again."""
        for key in [key for key in self._confirmed_constraints if key[0] == database]:
            del self._confirmed_constraints[key]

    def _clear_confirmed_constraints(self) -> None:
        self._confirmed_constraints = {}
        self._confirmed_constraints_driver = None

    # ------------------------------------------------------------------
    # M2-L6: graph-read inference stage counters (graph_inference_stage_counters_enabled)
    # ------------------------------------------------------------------

    def count_inference_stages(self, tenant: str, group: str, counts: Mapping[str, int]) -> None:
        """Add ``counts`` to ``tenant``'s ``group`` counters. Keys outside the fixed set are not stored.

        A tenant outside the allowlist is not counted. Without an allowlist at most
        ``MAX_STAGE_COUNTER_TENANTS`` tenants are; activity of further tenants only
        increments the overflow count.
        """
        keys = INFERENCE_STAGE_KEYS.get(group)
        if keys is None:
            return
        tenant_counts = self._inference_stage_counts.get(tenant)
        if tenant_counts is None:
            if self._tenant_allowlist is not None:
                if tenant not in self._tenant_allowlist:
                    return
            elif len(self._inference_stage_counts) >= MAX_STAGE_COUNTER_TENANTS:
                self._inference_stage_overflow += 1
                return
            tenant_counts = {name: dict.fromkeys(names, 0) for name, names in INFERENCE_STAGE_KEYS.items()}
            self._inference_stage_counts[tenant] = tenant_counts
        bucket = tenant_counts[group]
        for key, value in counts.items():
            if key in bucket and value > 0:
                bucket[key] += value

    def inference_stage_snapshot(self, tenant: str) -> dict[str, Any]:
        """``tenant``'s counters (zeros when none were recorded) and what CEG cannot observe."""
        counted = self._inference_stage_counts.get(tenant)
        return {
            "tenant": tenant,
            "tracked": counted is not None,
            **{
                group: dict(counted[group]) if counted is not None else dict.fromkeys(names, 0)
                for group, names in INFERENCE_STAGE_KEYS.items()
            },
            "boundary": dict(INFERENCE_STAGE_BOUNDARY),
        }

    @property
    def inference_stage_overflow(self) -> int:
        """Stage events not counted because the tenant cap was reached (process-wide, never per tenant)."""
        return self._inference_stage_overflow

    def health_check(self) -> dict[str, Any]:
        """Return a health snapshot for monitoring."""
        return {
            "initialized": self._initialized,
            "initialize_time": self._initialize_time,
            "shutdown_time": self._shutdown_time,
            "graph_driver_present": self._graph_driver is not None,
            "domain_loader_present": self._domain_loader is not None,
            "db_pool_present": self._db_pool is not None,
            "tenant_count": len(self._tenant_allowlist) if self._tenant_allowlist else 0,
            "gds_scheduler_count": len(self._gds_schedulers),
            "compliance_engine_count": len(self._compliance_engines),
        }


# ---------------------------------------------------------------------------
# Process-singleton accessor
# ---------------------------------------------------------------------------

_ENGINE_STATE: EngineState | None = None
_ENGINE_STATE_LOCK = threading.Lock()


def get_state() -> EngineState:
    """Return the process-singleton EngineState instance (lazy-created)."""
    global _ENGINE_STATE
    if _ENGINE_STATE is None:
        with _ENGINE_STATE_LOCK:
            if _ENGINE_STATE is None:  # Double-check under the lock
                _ENGINE_STATE = EngineState()
    return _ENGINE_STATE


def _reset_singleton() -> None:
    """Reset the process-singleton for test isolation. Do NOT call in production."""
    global _ENGINE_STATE
    with _ENGINE_STATE_LOCK:
        if _ENGINE_STATE is not None:
            _ENGINE_STATE.reset()
        _ENGINE_STATE = None
