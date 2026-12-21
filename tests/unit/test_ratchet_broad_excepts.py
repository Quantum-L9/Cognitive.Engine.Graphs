"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, exceptions, ratchet, l9-python-broad-except]
owner: engine-team
status: active
--- /L9_META ---

RATCHET-EXCEPTS (#642): the nightly scan's new ``L9-PYTHON-BROAD-EXCEPT`` sites catch only what the
guarded call raises, and an unexpected exception propagates.

``engine/handlers.py`` ``_dimension_candidate_reads`` (M2-L5B): a scoring compiler refusal is a
``ValueError``. Every ``raise`` reachable through ``ScoringAssembler._compile_dimension`` (the
assembler and the ``engine.utils.security`` helpers it calls) raises ``ValueError``; the first test
pins that, so a new refusal type cannot slip past the narrowed handler unnoticed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.gds.scheduler import GDSScheduler
from engine.handlers import _dimension_candidate_reads
from engine.scoring.assembler import ScoringAssembler

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "tests" / "fixtures" / "domains" / "orbital-logistics" / "spec.yaml"
COMPILER_MODULES = ("engine/scoring/assembler.py", "engine/utils/security.py")


def _spec() -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(SPEC.read_text(encoding="utf-8")))


@pytest.mark.parametrize("module", COMPILER_MODULES)
def test_every_compiler_refusal_is_a_value_error(module: str) -> None:
    tree = ast.parse((REPO / module).read_text(encoding="utf-8"))
    raised = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            raised.add(target.id if isinstance(target, ast.Name) else ast.unparse(target))
    assert raised == {"ValueError"}, f"{module} raises {sorted(raised)}; widen the handler's tuple to match"


def test_a_refused_dimension_reads_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec()
    assert _dimension_candidate_reads(spec)["depot_reliability"] is not None  # compiles as shipped

    def _refuse(self: ScoringAssembler, dimension: object) -> str:
        raise ValueError("refused")

    monkeypatch.setattr(ScoringAssembler, "_compile_dimension", _refuse)
    reads = _dimension_candidate_reads(spec)
    assert reads
    assert all(value is None for value in reads.values())


def test_an_unexpected_compiler_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def _bug(self: ScoringAssembler, dimension: object) -> str:
        raise RuntimeError("a compiler bug, not a refusal")

    monkeypatch.setattr(ScoringAssembler, "_compile_dimension", _bug)
    _s5778_arg4 = _spec()
    with pytest.raises(RuntimeError, match="compiler bug"):
        _dimension_candidate_reads(_s5778_arg4)


# --- engine/graph/driver.py GraphDriver.query_failures; engine/gds/scheduler.py _drop_projection (#665)


def _operational_failures() -> list[Exception]:
    """One instance of every failure a statement can leave the driver as (GraphDriver.query_failures)."""
    from neo4j.exceptions import Neo4jError, ServiceUnavailable, SessionExpired

    from engine.graph.circuit_breaker import CircuitOpenError
    from engine.graph.driver import DatabaseNotProvisionedError, GraphDriver

    timeout = Neo4jError.hydrate(code="Neo.ClientError.Transaction.TransactionTimedOut", message="terminated")
    absent = Neo4jError.hydrate(code="Neo.ClientError.Database.DatabaseNotFound", message="database does not exist")
    return [
        Neo4jError.hydrate(code="Neo.TransientError.General.Unknown", message="transient"),
        ServiceUnavailable("down"),
        SessionExpired("expired"),
        CircuitOpenError("neo4j", retry_after=1.0),
        DatabaseNotProvisionedError("Neo4j database 'tenant-a' does not exist"),
        GraphDriver._translate_query_failure(timeout, "tenant-a"),  # the engine ExecutionError
        GraphDriver._translate_query_failure(absent, "tenant-a"),  # DatabaseNotProvisionedError
        TimeoutError("socket"),
        ConnectionResetError("reset"),  # an OSError
    ]


def test_query_failures_name_every_failure_the_driver_produces() -> None:
    from engine.graph.driver import DatabaseNotProvisionedError, GraphDriver
    from engine.handlers import ExecutionError

    failures = _operational_failures()
    assert isinstance(failures[5], ExecutionError)
    assert isinstance(failures[6], DatabaseNotProvisionedError)
    for failure in failures:
        assert isinstance(failure, GraphDriver.query_failures()), type(failure)
    # Anything the translation does not recognise passes through unchanged and is not operational.
    bug = RuntimeError("a bug")
    assert GraphDriver._translate_query_failure(bug, "tenant-a") is bug
    assert not isinstance(bug, GraphDriver.query_failures())


def _scheduler(exc: Exception) -> GDSScheduler:
    from unittest.mock import AsyncMock, MagicMock

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=exc)
    return GDSScheduler(MagicMock(), driver)


@pytest.mark.parametrize("failure", _operational_failures(), ids=lambda exc: type(exc).__name__)
async def test_a_failed_projection_drop_is_logged_not_raised(failure: Exception) -> None:
    scheduler = _scheduler(failure)
    await scheduler._drop_projection("g", "tenant-a", stale=False)


async def test_an_unexpected_projection_drop_error_propagates() -> None:
    scheduler = _scheduler(RuntimeError("a bug in the drop"))
    with pytest.raises(RuntimeError, match="bug in the drop"):
        await scheduler._drop_projection("g", "tenant-a", stale=False)


# --- engine/feedback/obligation_recovery.py run_pass (per tenant) and recovery_loop (#659)


def _loader_failures() -> list[Exception]:
    from pydantic import ValidationError

    from engine.config.loader import DomainNotFoundError, DomainSpecError

    return [
        *_operational_failures(),
        DomainNotFoundError("gone"),
        DomainSpecError("refused"),
        ValidationError.from_exception_data("DomainSpec", []),
    ]


def _recovery_world(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> tuple[object, list[str]]:
    """Two tenants: ``a``'s domain load fails with ``failure``, ``b``'s pass runs."""
    from unittest.mock import MagicMock

    from engine.feedback import obligation_recovery
    from engine.state import get_state

    swept: list[str] = []
    domain_loader = MagicMock()
    domain_loader.list_domains.return_value = ["a", "b"]

    def _load(domain_id: str) -> object:
        if domain_id == "a":
            raise failure
        return MagicMock()

    async def _sweep(_driver: object, _spec: object, *, tenant: str, **_: object) -> None:
        swept.append(tenant)

    async def _reconcile(*_: object, **__: object) -> None:
        return None

    domain_loader.load_domain.side_effect = _load
    monkeypatch.setattr(get_state(), "_tenant_allowlist", None)
    monkeypatch.setattr(obligation_recovery.trigger, "trigger_active", lambda _settings, _spec: True)
    monkeypatch.setattr(obligation_recovery, "sweep_obligations", _sweep)
    monkeypatch.setattr(obligation_recovery, "reconcile_evaluations", _reconcile)
    return domain_loader, swept


@pytest.mark.parametrize("failure", _loader_failures(), ids=lambda exc: type(exc).__name__)
async def test_one_tenants_operational_failure_never_stops_the_others(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    from unittest.mock import MagicMock

    from engine.feedback import obligation_recovery

    domain_loader, swept = _recovery_world(monkeypatch, failure)
    reports = await obligation_recovery.run_pass(MagicMock(), domain_loader)
    assert swept == ["b"]
    assert [report.tenant for report in reports] == ["b"]


async def test_an_unexpected_failure_stops_the_loop_and_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging
    from unittest.mock import MagicMock

    from engine.feedback import obligation_recovery

    domain_loader, swept = _recovery_world(monkeypatch, RuntimeError("a bug in tenant a's pass"))
    _s5778_arg3 = MagicMock()
    with caplog.at_level(logging.ERROR, logger=obligation_recovery.logger.name), pytest.raises(RuntimeError):
        await obligation_recovery.recovery_loop(_s5778_arg3, domain_loader)
    (record,) = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "recovery loop stopped" in record.getMessage()
    assert "tenant=a" in record.getMessage()
    assert record.exc_info is not None
    assert isinstance(record.exc_info[1], RuntimeError)
    assert swept == []  # the bug ended the task before tenant b


async def test_an_operational_failure_keeps_the_loop_running(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import asyncio
    import logging
    from unittest.mock import MagicMock

    from neo4j.exceptions import ServiceUnavailable

    from engine.feedback import obligation_recovery

    passes = 0

    async def _run_pass(*_: object, **__: object) -> list[object]:
        nonlocal passes
        passes += 1
        if passes == 1:
            raise ServiceUnavailable("list_domains could not reach Neo4j")
        raise asyncio.CancelledError  # shutdown

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(obligation_recovery, "run_pass", _run_pass)
    monkeypatch.setattr(obligation_recovery.asyncio, "sleep", _no_sleep)
    _s5778_arg2 = MagicMock()
    _s5778_arg1 = MagicMock()
    with (
        caplog.at_level(logging.WARNING, logger=obligation_recovery.logger.name),
        pytest.raises(asyncio.CancelledError),
    ):
        await obligation_recovery.recovery_loop(_s5778_arg2, _s5778_arg1)
    assert passes == 2
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]  # a cancellation is not a stop
