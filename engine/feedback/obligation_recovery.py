"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [feedback]
tags: [inference, feedback, obligation, recovery, boot]
owner: engine-team
status: active
--- /L9_META ---

engine/feedback/obligation_recovery.py — M2-L7 (census row M2-P06, operator decision D4 = A):
recovery of graph-inference obligations after an idle restart. Active only with
``graph_inference_obligation_recovery_enabled``; with it off nothing here runs.

One background task per process, started by ``GraphLifecycle.startup`` after the driver connects
and cancelled by ``GraphLifecycle.shutdown``. It runs a pass at once and then every
``graph_inference_recovery_interval_seconds``. For each served domain whose graph-read trigger is
active (tenant = domain id), a pass:

1. **obligation sweep** — re-delivers at most ``graph_inference_recovery_batch_size`` of the tenant's
   ``pending`` / ``blocked`` / ``unconfirmed`` obligations, oldest evaluation first, each through
   ``retry_pending``: the stored key, the zero-intake rotation unchanged, and the delivery claim of
   ``graph_inference_delivery_ordering_enabled``. Recovery never mints a key and never sends around
   the claim; a refused claim is left for the holder and the next pass.
2. **reconciler** — re-evaluates at most as many committed entities through
   ``evaluate_and_record``, paging each sync endpoint's ids in id order (an ordered index scan of the
   endpoint's uniqueness constraint, ``read_entity_ids_page``). An entity with no obligation, or with
   stored revisions that differ from its current ones, is decided and recorded exactly as a sync would
   do it; an entity already evaluated decides ``unchanged`` and writes nothing. What it emits is
   delivered through ``deliver``. The cursor lives in the task and wraps at the end of the ids.

A failed pass is logged and retried at the next pass. Nothing here awaits the Gate round trip at
startup, and nothing changes ``drain_inflight``. In-flight sends are left to the durable obligation
state: a send cancelled at shutdown stays not-accepted and the next process recovers it.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from dataclasses import dataclass, field
from typing import Any

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger

logger = logging.getLogger(__name__)

# The obligation sweep's cursor key in the task's cursor map (beside one per (tenant, label, id property)).
OBLIGATION_SWEEP_CURSOR = ":obligations"


@dataclass
class RecoveryPass:
    """What one pass did for one tenant."""

    tenant: str
    retried: int = 0
    evaluated: int = 0
    emitted: int = 0
    dispositions: dict[str, int] = field(default_factory=dict)

    def count(self, result: dict[str, Any] | None) -> None:
        status = str((result or {}).get("delivery_status") or "none")
        self.dispositions[status] = self.dispositions.get(status, 0) + 1


def recovery_enabled() -> bool:
    return bool(settings.graph_inference_obligation_recovery_enabled)


@dataclass
class _RecoveryLoopRecord:
    """The recovery loop's lifecycle, remembered after ``EngineState`` forgets the task.

    ``EngineState.cancel_inference_recovery_task`` clears its own slot when it cancels the loop
    (``stop_recovery``, shutdown or reset), and ``engine/state.py`` is outside this module's
    writable scope. The loop's task is recorded here when it is started, together with a lifecycle
    marker (the current ``EngineState``'s ``lifecycle_token``), and kept when the loop is
    stopped, so once a loop has been started in the current lifecycle the health action still
    reports ``stopped`` with the reason instead of degrading to ``disabled``/``not_started``. A
    loop never started in the current lifecycle still reports the latter: ``EngineState.reset()``
    replaces the state's ``lifecycle_token``, so a loop recorded in a previous lifecycle no longer
    matches and is ignored.
    """

    task: asyncio.Task[Any] | None = None
    lifecycle_token: object | None = None


# One recovery loop per process. Module-level on purpose: it must outlive
# EngineState.cancel_inference_recovery_task() so recovery_loop_status() can still describe the
# stopped loop. The reason it stopped is the task's own terminal state (cancelled, an exception,
# or completed), read by recovery_loop_status(). The recorded lifecycle_token ties the task to the
# EngineState lifecycle it was started in: reset() replaces the token, so a previous lifecycle's
# loop is ignored.
_recovery_loop = _RecoveryLoopRecord()


def _reset_recovery_loop() -> None:
    """Forget the recorded loop: no recovery loop has been started in this lifecycle."""
    _recovery_loop.task = None
    _recovery_loop.lifecycle_token = None


def recovery_loop_status() -> dict[str, str]:
    """Describe the obligation recovery loop for the ``health`` action (M2-L7 health exposure).

    ``state`` is ``running`` (a recovery task exists and has not finished), ``stopped`` (the
    task finished or was cancelled, with the reason), or ``disabled`` (recovery is not enabled
    or no task was started). The live recovery task is held in ``EngineState``
    (``engine/state.py``); when EngineState has forgotten it (cancel on stop/shutdown/reset), the
    task recorded here still lets a loop that was started in the current lifecycle report
    ``stopped``. The recorded task is used only while its lifecycle marker still matches the
    current ``EngineState`` (``reset()`` replaces ``lifecycle_token``), so a previous lifecycle's
    loop is ignored and reports ``disabled``/``not_started``. The enabled/disabled decision is the
    ``graph_inference_obligation_recovery_enabled`` flag read here.
    """
    from engine.state import get_state

    if not recovery_enabled():
        return {"state": "disabled", "reason": "obligation_recovery_disabled"}
    state = get_state()
    task = state.inference_recovery_task
    if task is None:
        # EngineState forgot the task when it was cancelled (stop_recovery / shutdown / reset);
        # the loop started in the current lifecycle is still described by the record kept here,
        # but only while its lifecycle marker still matches the current EngineState. reset()
        # replaces state.lifecycle_token, so a previous lifecycle's loop is ignored.
        if _recovery_loop.lifecycle_token is not None and _recovery_loop.lifecycle_token is state.lifecycle_token:
            task = _recovery_loop.task
    if task is None:
        return {"state": "disabled", "reason": "obligation_recovery_task_not_started"}
    if not task.done():
        return {"state": "running", "reason": "obligation_recovery_task_running"}
    if task.cancelled():
        return {"state": "stopped", "reason": "obligation_recovery_task_cancelled"}
    exc = task.exception()
    if exc is not None:
        return {"state": "stopped", "reason": f"obligation_recovery_task_failed: {type(exc).__name__}"}
    return {"state": "stopped", "reason": "obligation_recovery_task_completed"}


def _endpoints(domain_spec: Any) -> list[tuple[str, str]]:
    """The (label, id property) of every node sync endpoint: the entities the trigger evaluates."""
    sync = getattr(domain_spec, "sync", None)
    if sync is None:
        return []
    return [(str(e.targetnode), str(e.idproperty)) for e in sync.endpoints if e.targetnode and e.idproperty]


async def sweep_obligations(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    limit: int,
    cursors: dict[tuple[str, str, str], Any],
    report: RecoveryPass,
) -> None:
    """Re-deliver the tenant's next ``limit`` not-accepted obligations, oldest first, through ``retry_pending``.

    Pages on from the previous pass (a delivery attempt does not move ``evaluated_at``, so obligations that keep
    failing would otherwise be reread first on every pass and starve newer ones); wraps at the end.
    """
    cursor_key = (tenant, OBLIGATION_SWEEP_CURSOR, "")
    page = await trigger.read_recoverable_obligations(
        driver, domain_spec, tenant=tenant, limit=limit, after=cursors.get(cursor_key)
    )
    cursors[cursor_key] = page[-1] if len(page) == limit else None
    for _at, label, entity_id in page:
        result = await trigger.retry_pending(
            driver, domain_spec, tenant=tenant, label=label, entity_id=entity_id, watch_deferred=False
        )
        report.retried += 1
        report.count(result)


async def reconcile_evaluations(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    limit: int,
    cursors: dict[tuple[str, str, str], Any],
    report: RecoveryPass,
) -> None:
    """Re-evaluate the next ``limit`` entities across the domain's sync endpoints; deliver what emits.

    Pages are cut at ``MAX_TRIGGER_ENTITIES`` too, the most ``evaluate_and_record`` takes in one call, so no
    id the cursor passes is left unevaluated.
    """
    budget = limit
    for label, id_property in _endpoints(domain_spec):
        cursor_key = (tenant, label, id_property)
        while budget > 0:
            size = min(budget, trigger.MAX_TRIGGER_ENTITIES)
            ids = await trigger.read_entity_ids_page(
                driver,
                domain_spec,
                tenant=tenant,
                label=label,
                id_property=id_property,
                after=cursors.get(cursor_key),
                limit=size,
            )
            # Wrap to the start once the end of the ids is reached.
            cursors[cursor_key] = ids[-1] if len(ids) == size else None
            budget -= len(ids)
            if ids:
                await _evaluate_and_deliver(
                    driver, domain_spec, tenant=tenant, label=label, id_property=id_property, ids=ids, report=report
                )
            if len(ids) < size:
                break  # this endpoint's ids are exhausted for this pass


async def _evaluate_and_deliver(
    driver: Any,
    domain_spec: Any,
    *,
    tenant: str,
    label: str,
    id_property: str,
    ids: list[Any],
    report: RecoveryPass,
) -> None:
    evaluation = await trigger.evaluate_and_record(
        driver, domain_spec, tenant=tenant, label=label, id_property=id_property, ids=[str(i) for i in ids]
    )
    report.evaluated += evaluation.evaluated
    for pending in evaluation.pending:
        result = await trigger.deliver(
            driver, domain_spec, tenant=tenant, label=label, pending=pending, watch_deferred=False
        )
        report.emitted += 1
        report.count(result)


def _recoverable() -> tuple[type[Exception], ...]:
    """RATCHET-EXCEPTS (#642): the failures a pass absorbs and the next pass retries.

    The driver's operational failures (``GraphDriver.query_failures``) and the loader's refusals of a
    pack (``DomainNotFoundError``, ``DomainSpecError``, pydantic ``ValidationError``). Anything else
    is a programming error: it propagates, and ``recovery_loop`` logs that it stopped.
    """
    from pydantic import ValidationError

    from engine.config.loader import DomainNotFoundError, DomainSpecError
    from engine.graph.driver import GraphDriver

    return (*GraphDriver.query_failures(), DomainNotFoundError, DomainSpecError, ValidationError)


async def run_pass(
    driver: Any,
    domain_loader: Any,
    *,
    cursors: dict[tuple[str, str, str], Any] | None = None,
    progress: dict[str, str | None] | None = None,
) -> list[RecoveryPass]:
    """One recovery pass over every served domain whose graph-read trigger is active.

    ``progress["tenant"]`` names the tenant being recovered, for the log of a loop an unexpected
    failure stops.
    """
    from engine.state import get_state

    limit = int(settings.graph_inference_recovery_batch_size)
    allowlist = get_state().tenant_allowlist
    cursors = {} if cursors is None else cursors
    reports: list[RecoveryPass] = []
    for domain_id in domain_loader.list_domains():
        tenant = str(domain_id)
        if allowlist is not None and tenant not in allowlist:
            continue
        if progress is not None:
            progress["tenant"] = tenant
        report = await _recover_one_tenant(driver, domain_loader, domain_id, tenant, limit=limit, cursors=cursors)
        if report is None:
            continue
        reports.append(report)
    return reports


async def _recover_one_tenant(
    driver: Any,
    domain_loader: Any,
    domain_id: Any,
    tenant: str,
    *,
    limit: int,
    cursors: dict[tuple[str, str, str], Any],
) -> RecoveryPass | None:
    """Sweep and reconcile one tenant; operational failures are retried next pass."""
    try:
        domain_spec = domain_loader.load_domain(domain_id)
        if not trigger.trigger_active(settings, domain_spec):
            return None
        report = RecoveryPass(tenant=tenant)
        await sweep_obligations(driver, domain_spec, tenant=tenant, limit=limit, cursors=cursors, report=report)
        await reconcile_evaluations(driver, domain_spec, tenant=tenant, limit=limit, cursors=cursors, report=report)
    except asyncio.CancelledError:
        raise
    except _recoverable():  # one tenant's operational failure never stops the others (#642)
        logger.warning("graph inference recovery: pass failed for tenant=%s; next pass retries", tenant, exc_info=True)
        return None
    if report.retried or report.emitted:
        logger.info(
            "graph inference recovery tenant=%s retried=%d evaluated=%d emitted=%d dispositions=%s",
            tenant,
            report.retried,
            report.evaluated,
            report.emitted,
            report.dispositions,
        )
    return report


async def recovery_loop(driver: Any, domain_loader: Any) -> None:
    """A pass now, then one every ``graph_inference_recovery_interval_seconds``, until cancelled."""
    cursors: dict[tuple[str, str, str], Any] = {}
    progress: dict[str, str | None] = {"tenant": None}
    try:
        while True:
            try:
                await run_pass(driver, domain_loader, cursors=cursors, progress=progress)
            except asyncio.CancelledError:
                raise
            except _recoverable():
                logger.warning("graph inference recovery: pass failed; next pass retries", exc_info=True)
            progress["tenant"] = None
            await asyncio.sleep(int(settings.graph_inference_recovery_interval_seconds))
    finally:
        # #642: a programming error is not absorbed; it ends the task, and an operator sees why.
        stopped = sys.exception()
        if stopped is not None and not isinstance(stopped, asyncio.CancelledError):
            logger.error(
                "graph inference recovery loop stopped by an unexpected failure (tenant=%s)",
                progress["tenant"],
                exc_info=stopped,
            )


def start_recovery(driver: Any, domain_loader: Any) -> asyncio.Task[None] | None:
    """Start the recovery task when the flag is on (else nothing at all); held in ``EngineState``."""
    if not recovery_enabled() or driver is None or domain_loader is None:
        _reset_recovery_loop()
        return None
    from engine.state import get_state

    state = get_state()
    state.cancel_inference_recovery_task()
    task = asyncio.get_running_loop().create_task(recovery_loop(driver, domain_loader))
    state.set_inference_recovery_task(task)
    _recovery_loop.task = task
    _recovery_loop.lifecycle_token = state.lifecycle_token
    logger.info(
        "graph inference recovery started (interval=%ds, batch=%d)",
        settings.graph_inference_recovery_interval_seconds,
        settings.graph_inference_recovery_batch_size,
    )
    return task


async def stop_recovery() -> None:
    """Cancel the recovery task, if any, and wait for it to end."""
    from engine.state import get_state

    task = get_state().cancel_inference_recovery_task()
    if task is None:
        return
    # gather absorbs the task's CancelledError (the expected end); any other error is reported.
    outcomes: list[BaseException | None] = await asyncio.gather(task, return_exceptions=True)
    outcome = outcomes[0]
    if isinstance(outcome, Exception):
        logger.warning("graph inference recovery: task ended with an error: %r", outcome)
    # EngineState has forgotten the task; keep its terminal state in the record so
    # recovery_loop_status() still reports ``stopped`` with the reason for the loop started here.
    _recovery_loop.task = task
