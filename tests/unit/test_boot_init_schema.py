"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, boot, schema]
owner: engine-team
status: active
--- /L9_META ---

Unit tests — init_schema at boot (lane l-schema, operator decision D8).

Flag ``init_schema_at_boot_enabled`` on/off, the boot failure policy, and the
``_init_schema`` changes (edition-aware property-existence constraints, retry of
concurrent-DDL deadlocks). Real-Neo4j witnesses: tests/integration/test_boot_init_schema.py.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import pytest
from neo4j.exceptions import ClientError, ServiceUnavailable, TransientError

from engine.config.settings import Settings, settings
from engine.handlers import _init_schema

pytestmark = pytest.mark.unit

DEADLOCK = "Neo.TransientError.Transaction.DeadlockDetected"


def _transient() -> TransientError:
    exc = TransientError("deadlock")
    exc.code = DEADLOCK  # type: ignore[misc]
    return exc


def _spec(domain_id: str = "synthneutral", *, extra: list[Any] | None = None) -> Any:
    """A DomainSpec-shaped object: Station with required station_id and title.

    The node sync endpoint declares ``station_id`` as Station's ``idproperty``.
    """
    props = [
        SimpleNamespace(name="station_id", required=True),
        SimpleNamespace(name="title", required=True),
        SimpleNamespace(name="band", required=False),
        *(extra or []),
    ]
    return SimpleNamespace(
        domain=SimpleNamespace(id=domain_id),
        ontology=SimpleNamespace(nodes=[SimpleNamespace(label="Station", properties=props)]),
        sync=SimpleNamespace(endpoints=[SimpleNamespace(targetnode="Station", idproperty="station_id")]),
    )


class FakeDriver:
    """Records statements; ``edition`` answers dbms.components(); ``failures`` maps a substring to raises."""

    def __init__(self, edition: str = "enterprise", failures: dict[str, list[Exception]] | None = None) -> None:
        self.edition = edition
        self.failures = failures or {}
        self.statements: list[str] = []

    async def execute_query(self, cypher: str, parameters: Any = None, database: str | None = None) -> list[Any]:
        self.statements.append(cypher)
        for needle, queue in self.failures.items():
            if needle in cypher and queue:
                raise queue.pop(0)
        if "dbms.components" in cypher:
            return [{"edition": self.edition}]
        return []


def _ddl(driver: FakeDriver) -> list[str]:
    return [s for s in driver.statements if s.startswith("CREATE CONSTRAINT")]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """No retry back-off; the graph-inference trigger defaults off (tests that need it turn it on)."""

    async def _instant(_: float) -> None:
        return None

    monkeypatch.setattr("asyncio.sleep", _instant)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)


def test_flag_defaults_on() -> None:
    assert Settings.model_fields["init_schema_at_boot_enabled"].default is True


class _Loader:
    def __init__(self, domains: list[str]) -> None:
        self.domains = domains

    def list_domains(self) -> list[str]:
        return list(self.domains)

    def pack_directories(self) -> set[str]:
        return {*self.domains, "withheld"}

    def load_domain(self, domain_id: str) -> Any:
        return _spec(domain_id)


async def _startup(
    monkeypatch: pytest.MonkeyPatch, *, enabled: bool, connect_fails: bool = False, refuse: bool = False
) -> list[str]:
    """Run GraphLifecycle.startup with every dependency faked; return the domains init_schema ran on."""
    from engine import boot, handlers

    ran: list[str] = []

    class _Driver:
        def __init__(self, **_: Any) -> None:
            pass

        async def connect(self) -> None:
            if connect_fails:
                msg = "neo4j down"
                raise ConnectionError(msg)

    async def _fake_init_schema(_driver: Any, spec: Any, *, strict: bool = False) -> int:
        assert strict, "boot must call _init_schema(strict=True)"
        ran.append(spec.domain.id)
        if refuse:
            msg = "refused"
            raise RuntimeError(msg)
        return 1

    monkeypatch.setattr(boot, "GraphDriver", _Driver)
    monkeypatch.setattr(boot, "DomainPackLoader", lambda **_: _Loader(["alpha", "beta"]))
    monkeypatch.setattr(boot, "init_dependencies", lambda *a, **k: None)
    monkeypatch.setattr(handlers, "_init_schema", _fake_init_schema)
    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", enabled)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "postgres_dsn", None)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)

    lifecycle = boot.GraphLifecycle()
    try:
        await lifecycle.startup()
    finally:
        if lifecycle._compliance_flush_task is not None:
            lifecycle._compliance_flush_task.cancel()
    return ran


@pytest.mark.asyncio
async def test_flag_on_runs_init_schema_for_every_loaded_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _startup(monkeypatch, enabled=True) == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_flag_off_restores_the_pre_d8_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _startup(monkeypatch, enabled=False) == []


@pytest.mark.asyncio
async def test_schema_failure_with_neo4j_reachable_fails_startup_naming_each_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine import boot, handlers

    attempted: list[str] = []

    async def _init_schema(_driver: Any, spec: Any, *, strict: bool = False) -> int:
        attempted.append(spec.domain.id)
        if spec.domain.id == "alpha":
            msg = "database alpha not provisioned"
            raise RuntimeError(msg)
        return 3

    monkeypatch.setattr(handlers, "_init_schema", _init_schema)
    lifecycle = boot.GraphLifecycle()
    lifecycle._domain_loader = _Loader(["alpha", "beta"])  # type: ignore[assignment]
    lifecycle._graph_driver = object()  # type: ignore[assignment]
    lifecycle._neo4j_connected = True
    with pytest.raises(boot.SchemaInitAtBootError, match="alpha: RuntimeError: database alpha not provisioned") as info:
        await lifecycle._init_domain_schemas()
    assert attempted == ["alpha", "beta"]  # one failed domain does not hide another's result
    assert set(info.value.failures) == {"alpha"}
    assert "INIT_SCHEMA_AT_BOOT_ENABLED=false" in str(info.value)


@pytest.mark.asyncio
async def test_startup_propagates_the_schema_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine import boot

    with pytest.raises(boot.SchemaInitAtBootError, match="alpha: RuntimeError: refused"):
        await _startup(monkeypatch, enabled=True, refuse=True)


@pytest.mark.asyncio
async def test_neo4j_unreachable_keeps_the_boot_contract_and_logs_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="engine.boot"):
        ran = await _startup(monkeypatch, enabled=True, connect_fails=True)
    assert ran == []
    assert any("init_schema at boot skipped" in r.message and "alpha, beta" in r.message for r in caplog.records)


class _RecoveringNeo4j:
    """The driver after a failed boot connect: ``up`` decides whether it answers."""

    def __init__(self) -> None:
        self.up = False
        self.probes = 0

    def get_driver(self) -> _RecoveringNeo4j:
        return self

    async def verify_connectivity(self) -> None:
        self.probes += 1
        if not self.up:
            raise ServiceUnavailable("neo4j down")


async def _down_at_boot(monkeypatch: pytest.MonkeyPatch, init_schema: Any) -> tuple[Any, _RecoveringNeo4j, Any]:
    """A lifecycle that skipped the schema step, its driver, and ``step``: one turn of the retry loop.

    The loop's sleep is the only thing it waits on, so ``step`` releases one
    sleep and returns when the loop sleeps again or ends.
    """
    from engine import boot, handlers

    release, sleeping = asyncio.Event(), asyncio.Event()

    async def _gated_sleep(_: float) -> None:
        sleeping.set()
        await release.wait()
        release.clear()

    monkeypatch.setattr("asyncio.sleep", _gated_sleep)
    monkeypatch.setattr(handlers, "_init_schema", init_schema)
    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", True)
    lifecycle = boot.GraphLifecycle()
    neo4j = _RecoveringNeo4j()
    lifecycle._domain_loader = _Loader(["alpha", "beta"])  # type: ignore[assignment]
    lifecycle._graph_driver = neo4j  # type: ignore[assignment]
    await lifecycle._init_domain_schemas()
    assert lifecycle.schema_ready is False
    task = asyncio.create_task(lifecycle._retry_domain_schemas())
    await sleeping.wait()

    async def step() -> bool:
        """True while the loop is still retrying."""
        sleeping.clear()
        release.set()
        waiter = asyncio.create_task(sleeping.wait())
        await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED, timeout=5)
        waiter.cancel()
        if task.done():
            task.result()
        return not task.done()

    return lifecycle, neo4j, step


@pytest.mark.asyncio
async def test_schema_runs_without_a_restart_once_neo4j_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    async def _init_schema(_driver: Any, spec: Any, *, strict: bool = False) -> int:
        assert strict, "recovery must run the same strict step as boot"
        ran.append(spec.domain.id)
        return 1

    lifecycle, neo4j, step = await _down_at_boot(monkeypatch, _init_schema)
    assert await step()  # Neo4j still down
    assert (neo4j.probes, ran, lifecycle.schema_ready) == (1, [], False)
    neo4j.up = True
    assert not await step()  # ran once, and the loop is over
    assert (ran, lifecycle.schema_ready) == (["alpha", "beta"], True)


@pytest.mark.asyncio
async def test_schema_failure_after_recovery_stays_not_ready_and_names_the_domain(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    refused = {"alpha"}

    async def _init_schema(_driver: Any, spec: Any, *, strict: bool = False) -> int:
        if spec.domain.id in refused:
            raise RuntimeError("no privilege")
        return 1

    lifecycle, neo4j, step = await _down_at_boot(monkeypatch, _init_schema)
    neo4j.up = True
    with caplog.at_level(logging.ERROR, logger="engine.boot"):
        assert await step()
    assert lifecycle.schema_ready is False
    assert any("not ready" in r.message and "alpha: RuntimeError: no privilege" in r.message for r in caplog.records)
    refused.clear()  # the operator fixes it: no restart needed
    assert not await step()
    assert lifecycle.schema_ready is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "connect_fails", "retrying"), [(True, True, True), (True, False, False), (False, True, False)]
)
async def test_only_a_skipped_schema_step_is_retried(
    monkeypatch: pytest.MonkeyPatch, enabled: bool, connect_fails: bool, retrying: bool
) -> None:
    from engine import boot

    seen: list[Any] = []
    startup = boot.GraphLifecycle.startup

    async def _spy(self: Any) -> None:
        await startup(self)
        seen.append((self._schema_retry_task is not None, self.schema_ready))
        if self._schema_retry_task is not None:
            self._schema_retry_task.cancel()

    monkeypatch.setattr(boot.GraphLifecycle, "startup", _spy)
    await _startup(monkeypatch, enabled=enabled, connect_fails=connect_fails)
    assert seen == [(retrying, not retrying)]


@pytest.mark.asyncio
async def test_enterprise_creates_existence_constraints_for_required_properties() -> None:
    driver = FakeDriver("enterprise")
    count = await _init_schema(driver, _spec())  # type: ignore[arg-type]
    ddl = _ddl(driver)
    assert "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Station) REQUIRE n.title IS NOT NULL" in ddl
    assert "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Station) REQUIRE n.station_id IS NOT NULL" in ddl
    assert not any("band" in s for s in ddl)
    assert count == 3  # two existence + station_id uniqueness


@pytest.mark.asyncio
async def test_community_reports_existence_not_enforceable_and_still_creates_the_rest(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver("community")
    with caplog.at_level(logging.WARNING, logger="engine.handlers"):
        count = await _init_schema(driver, _spec())  # type: ignore[arg-type]
    ddl = _ddl(driver)
    assert not any("IS NOT NULL" in s for s in ddl)
    assert any("station_id IS UNIQUE" in s for s in ddl)
    assert any("ceg_inference_obligation_key" in s for s in ddl)
    assert count == 2
    assert any(
        "not enforceable on Neo4j community" in r.message and "Station.title" in r.message for r in caplog.records
    )


@pytest.mark.asyncio
async def test_unknown_edition_attempts_existence_constraints() -> None:
    """A failed probe keeps the pre-D8 behaviour: attempt, and log a refusal."""
    driver = FakeDriver(failures={"dbms.components": [RuntimeError("no procedure")]})
    await _init_schema(driver, _spec())  # type: ignore[arg-type]
    assert any("title IS NOT NULL" in s for s in _ddl(driver))


@pytest.mark.asyncio
async def test_deadlock_on_obligation_constraint_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver(failures={"ceg_inference_obligation_key": [_transient(), _transient()]})
    count = await _init_schema(driver, _spec(), strict=True)  # type: ignore[arg-type]
    assert sum("ceg_inference_obligation_key" in s for s in driver.statements) == 3
    assert count == 4


@pytest.mark.asyncio
async def test_deadlock_on_existence_constraint_is_retried() -> None:
    driver = FakeDriver(failures={"title IS NOT NULL": [_transient()]})
    count = await _init_schema(driver, _spec(), strict=True)  # type: ignore[arg-type]
    assert sum("title IS NOT NULL" in s for s in driver.statements) == 2
    assert count == 3


@pytest.mark.asyncio
async def test_persistent_deadlock_gives_up_after_four_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bounded: 4 attempts keep consecutive breaker failures below the default threshold of 5."""
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver(failures={"ceg_inference_obligation_key": [_transient() for _ in range(10)]})
    _s5778_arg8 = _spec()
    with pytest.raises(RuntimeError, match="ceg_inference_obligation_key: TransientError"):
        await _init_schema(driver, _s5778_arg8, strict=True)  # type: ignore[arg-type]
    assert sum("ceg_inference_obligation_key" in s for s in driver.statements) == 4


@pytest.mark.asyncio
async def test_non_transient_error_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver(failures={"ceg_inference_obligation_key": [ClientError("unsupported")]})
    _s5778_arg7 = _spec()
    with pytest.raises(ClientError):
        await _init_schema(driver, _s5778_arg7)  # type: ignore[arg-type]
    assert sum("ceg_inference_obligation_key" in s for s in driver.statements) == 1


@pytest.mark.asyncio
async def test_strict_raises_on_a_constraint_failure_after_attempting_every_statement() -> None:
    """Codex P1 on #603: with the trigger off, boot must not swallow a failed constraint."""
    refused = ClientError("database synthneutral does not exist")
    driver = FakeDriver(failures={"title IS NOT NULL": [refused], "IS UNIQUE": [ClientError("no privilege")]})
    _s5778_arg6 = _spec()
    with pytest.raises(RuntimeError, match=r"2 constraint\(s\)") as info:
        await _init_schema(driver, _s5778_arg6, strict=True)  # type: ignore[arg-type]
    assert "Station.title IS NOT NULL" in str(info.value)
    assert "Station.station_id IS UNIQUE" in str(info.value)
    assert any("station_id IS NOT NULL" in s for s in _ddl(driver))  # the rest was still attempted


@pytest.mark.asyncio
async def test_best_effort_default_keeps_the_admin_behaviour() -> None:
    driver = FakeDriver(failures={"title IS NOT NULL": [ClientError("refused")]})
    assert await _init_schema(driver, _spec()) == 2  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_strict_keeps_the_community_existence_skip() -> None:
    driver = FakeDriver("community")
    assert await _init_schema(driver, _spec(), strict=True) == 1  # type: ignore[arg-type]


class BreakerDriver(FakeDriver):
    """FakeDriver whose every statement passes the real CircuitBreaker, as GraphDriver.execute_query does."""

    def __init__(self, failures: dict[str, list[Exception]] | None = None) -> None:
        from engine.graph.circuit_breaker import CircuitBreaker
        from engine.graph.driver import _is_breaker_failure

        super().__init__("enterprise", failures)
        self.circuit_breaker = CircuitBreaker(
            name="neo4j",
            failure_threshold=settings.neo4j_circuit_threshold,
            recovery_timeout=settings.neo4j_circuit_cooldown,
            is_failure=_is_breaker_failure,
        )

    async def execute_query(self, cypher: str, parameters: Any = None, database: str | None = None) -> list[Any]:
        return await self.circuit_breaker.call(super().execute_query, cypher, parameters, database)


def test_default_breaker_threshold_is_five() -> None:
    """The scenarios below are written against the shipped default."""
    assert Settings.model_fields["neo4j_circuit_threshold"].default == 5


@pytest.mark.asyncio
async def test_deadlocks_across_two_constraints_recover_with_the_breaker_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = BreakerDriver(
        failures={
            "title IS NOT NULL": [_transient(), _transient(), _transient()],
            "station_id IS UNIQUE": [_transient(), _transient(), _transient()],
        }
    )
    count = await _init_schema(driver, _spec(), strict=True)  # type: ignore[arg-type]
    assert count == 4
    assert driver.circuit_breaker.is_closed


@pytest.mark.asyncio
async def test_persistent_deadlock_never_opens_the_breaker_and_fails_strict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Schema DDL stops at threshold - 1 consecutive failures; it reports, it does not trip the breaker."""
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = BreakerDriver(failures={"IS NOT NULL": [_transient() for _ in range(20)]})
    _s5778_arg5 = _spec()
    with pytest.raises(RuntimeError, match="schema DDL not sent: Neo4j circuit breaker at 4/5") as info:
        await _init_schema(driver, _s5778_arg5, strict=True)  # type: ignore[arg-type]
    assert driver.circuit_breaker.is_closed
    assert driver.circuit_breaker.get_metrics().consecutive_failures == 4
    assert "ceg_inference_obligation_key" in str(info.value)  # attempted (and refused), not skipped


@pytest.mark.asyncio
async def test_strict_attempts_the_obligation_constraint_before_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver(failures={"title IS NOT NULL": [ClientError("refused")]})
    _s5778_arg4 = _spec()
    with pytest.raises(RuntimeError, match=r"1 constraint\(s\)"):
        await _init_schema(driver, _s5778_arg4, strict=True)  # type: ignore[arg-type]
    assert any("ceg_inference_obligation_key" in s for s in _ddl(driver))


@pytest.mark.asyncio
async def test_strict_collects_an_obligation_failure_with_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    driver = FakeDriver(
        failures={"title IS NOT NULL": [ClientError("refused")], "ceg_inference_obligation_key": [ClientError("no")]}
    )
    _s5778_arg3 = _spec()
    with pytest.raises(RuntimeError, match=r"2 constraint\(s\)") as info:
        await _init_schema(driver, _s5778_arg3, strict=True)  # type: ignore[arg-type]
    assert "ceg_inference_obligation_key: ClientError" in str(info.value)


@pytest.mark.asyncio
async def test_strict_uniqueness_only_for_the_declared_sync_idproperty() -> None:
    """A required property whose name merely contains ``id`` is not identity at boot."""
    extra = [SimpleNamespace(name="provider_id", required=True), SimpleNamespace(name="valid", required=True)]
    driver = FakeDriver()
    await _init_schema(driver, _spec(extra=extra), strict=True)  # type: ignore[arg-type]
    unique = [s for s in _ddl(driver) if "IS UNIQUE" in s]
    assert unique == ["CREATE CONSTRAINT IF NOT EXISTS FOR (n:Station) REQUIRE n.station_id IS UNIQUE"]


@pytest.mark.asyncio
async def test_best_effort_keeps_the_name_heuristic() -> None:
    """admin init_schema is unchanged: required and the name contains ``id``."""
    extra = [SimpleNamespace(name="provider_id", required=True)]
    driver = FakeDriver()
    await _init_schema(driver, _spec(extra=extra))  # type: ignore[arg-type]
    unique = {s for s in _ddl(driver) if "IS UNIQUE" in s}
    assert any("provider_id IS UNIQUE" in s for s in unique)
    assert any("station_id IS UNIQUE" in s for s in unique)


@pytest.mark.asyncio
async def test_strict_without_a_sync_endpoint_creates_no_uniqueness() -> None:
    spec = _spec()
    spec.sync = None
    driver = FakeDriver()
    await _init_schema(driver, spec, strict=True)  # type: ignore[arg-type]
    assert not any("IS UNIQUE" in s for s in _ddl(driver))


@pytest.mark.asyncio
async def test_best_effort_makes_one_attempt_per_statement() -> None:
    """Admin calls may overlap; without retries they send no more DDL than before D8."""
    driver = FakeDriver(failures={"title IS NOT NULL": [_transient(), _transient()]})
    await _init_schema(driver, _spec())  # type: ignore[arg-type]
    assert sum("title IS NOT NULL" in s for s in driver.statements) == 1


async def _seed_streak(driver: BreakerDriver, failures: int) -> None:
    """Leave the real breaker with ``failures`` consecutive counted failures, as a previous domain would."""

    async def _deadlock() -> None:
        raise _transient()

    for _ in range(failures):
        with pytest.raises(TransientError):
            await driver.circuit_breaker.call(_deadlock)


@pytest.mark.asyncio
async def test_edition_probe_honours_the_breaker_after_a_previous_domain() -> None:
    """A streak of threshold - 1 left by an earlier domain: the probe is not sent and the breaker stays closed."""
    driver = BreakerDriver(failures={"dbms.components": [_transient()]})
    await _seed_streak(driver, settings.neo4j_circuit_threshold - 1)
    _s5778_arg2 = _spec()
    with pytest.raises(RuntimeError, match="schema DDL not sent"):
        await _init_schema(driver, _s5778_arg2, strict=True)  # type: ignore[arg-type]
    assert not any("dbms.components" in s for s in driver.statements)
    assert driver.statements == []  # nothing reached the server
    assert driver.circuit_breaker.is_closed


@pytest.mark.asyncio
async def test_threshold_one_opens_on_the_first_counted_failure_as_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decided policy: a statement from a clean streak is ordinary traffic.

    With NEO4J_CIRCUIT_THRESHOLD=1 the breaker is configured to open on any
    single counted failure; the first DDL statement can open it, nothing further
    is sent past the open breaker, and strict boot reports every statement.
    """

    monkeypatch.setattr(settings, "neo4j_circuit_threshold", 1)
    driver = BreakerDriver(failures={"station_id IS NOT NULL": [_transient()]})
    _s5778_arg1 = _spec()
    with pytest.raises(RuntimeError, match="schema DDL not sent: Neo4j circuit breaker is open") as info:
        await _init_schema(driver, _s5778_arg1, strict=True)  # type: ignore[arg-type]
    assert driver.circuit_breaker.is_open
    ddl = _ddl(driver)
    assert ddl == ["CREATE CONSTRAINT IF NOT EXISTS FOR (n:Station) REQUIRE n.station_id IS NOT NULL"]
    assert "Station.title IS NOT NULL" in str(info.value)


@pytest.mark.asyncio
async def test_schema_ddl_is_the_recovery_probe_once_the_open_window_passes() -> None:
    """CodeRabbit on #603: an OPEN breaker past recovery_timeout admits schema DDL as its HALF_OPEN probe."""
    driver = BreakerDriver()
    await _seed_streak(driver, settings.neo4j_circuit_threshold)
    assert driver.circuit_breaker.is_open
    driver.circuit_breaker.recovery_timeout = 0.0  # the window has passed
    assert await _init_schema(driver, _spec(), strict=True) == 3  # type: ignore[arg-type]
    assert driver.circuit_breaker.is_closed


@pytest.mark.asyncio
async def test_ddl_itself_is_the_probe_when_no_edition_probe_runs() -> None:
    """No required property, so no edition probe: the uniqueness DDL is the HALF_OPEN probe."""
    spec = _spec()
    spec.ontology.nodes[0].properties = [SimpleNamespace(name="station_id", required=False)]
    driver = BreakerDriver()
    await _seed_streak(driver, settings.neo4j_circuit_threshold)
    driver.circuit_breaker.recovery_timeout = 0.0
    assert await _init_schema(driver, spec, strict=True) == 1  # type: ignore[arg-type]
    assert driver.statements == ["CREATE CONSTRAINT IF NOT EXISTS FOR (n:Station) REQUIRE n.station_id IS UNIQUE"]
    assert driver.circuit_breaker.is_closed


@pytest.mark.asyncio
async def test_startup_refuses_a_domain_setting_for_a_domain_it_does_not_carry(monkeypatch: pytest.MonkeyPatch) -> None:
    """DOMAIN-SETTINGS: through the real startup, before any schema is written; a withheld pack is no mistake."""
    from engine.boot import DomainSettingOverridesError

    on = {"MATCH_FACT_STATUS_ENABLED": True}
    monkeypatch.setattr(settings, "domain_setting_overrides", {"alpha": on, "withheld": on})
    assert await _startup(monkeypatch, enabled=True) == ["alpha", "beta"]
    monkeypatch.setattr(settings, "domain_setting_overrides", {"alpha": on, "alhpa": on})
    with pytest.raises(DomainSettingOverridesError, match="alhpa"):
        await _startup(monkeypatch, enabled=True)
