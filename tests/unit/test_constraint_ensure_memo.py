"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, relationship, outcomes, schema, state]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_constraint_ensure_memo.py
``constraint_ensure_memo_enabled``: relationship sync and a keyed outcome write
ensure their uniqueness constraint once per (driver, database, constraint
statement) per process within the memo's TTL, instead of once per request.
Flag off: one ensure per request, the statements and their order unchanged.

What the memo may never do: cover a request whose ensure failed, cover another
database, type or driver, outlive its TTL or its bound, or survive a failed
guarded write. The real-graph proof (the uniqueness guarantee holds, a dropped
constraint comes back) is tests/integration/test_constraint_ensure_memo.py.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from neo4j.exceptions import ConstraintError

from engine import handlers
from engine.config.schema import DomainSpec
from engine.config.settings import Settings, settings
from engine.handlers import ExecutionError, ValidationError, handle_outcomes, handle_sync, init_dependencies
from engine.state import CONSTRAINT_MEMO_MAX_ENTRIES, CONSTRAINT_MEMO_TTL_SECONDS, EngineState, get_state
from engine.sync.generator import relationship_uniqueness_constraint_query, resolve_relationship_declaration
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT, synthetic_loader

pytestmark = pytest.mark.unit

FLAG = "constraint_ensure_memo_enabled"
CAVES = "cheese-aging"
OTHER_CAVES = "cheese-aging-two"
TENDED_BY = {"path": "/v1/sync/tended-by", "targetedge": "TENDED_BY", "fromnode": "AgingCave", "tonode": "Affineur"}
INSPECTED_BY = {
    "path": "/v1/sync/inspected-by",
    "targetedge": "INSPECTED_BY",
    "fromnode": "AgingCave",
    "tonode": "Affineur",
}


def _spec(domain_id: str = CAVES) -> DomainSpec:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / CAVES / "spec.yaml").read_text())
    raw["domain"]["id"] = domain_id
    raw["ontology"]["edges"].append(
        {
            "type": "INSPECTED_BY",
            "from": "AgingCave",
            "to": "Affineur",
            "direction": "DIRECTED",
            "category": "capability",
            "managedby": "sync",
        }
    )
    for endpoint in (TENDED_BY, INSPECTED_BY):
        raw["sync"]["endpoints"].append({"method": "POST", "batchstrategy": "UNWINDMERGE", **endpoint})
    return DomainSpec(**raw)


def _row(ref: str = "evidence:1") -> dict[str, Any]:
    return {
        "from_id": "creamery.cave:101",
        "to_id": "creamery.affineur:7",
        "evidence_ref": ref,
        "source_ref": "source:1",
        "confidence": 0.8,
        "assertion_status": "observed",
        "polarity": "positive",
    }


class _Graph:
    """A GraphDriver double: records schema statements; each write commits unless ``write_errors`` says otherwise."""

    def __init__(self) -> None:
        self.ensures: list[tuple[str, str]] = []  # (database, statement)
        self.writes: list[str] = []  # database of each managed write attempt
        self.ensure_errors: list[Exception | None] = []
        self.write_errors: list[Exception | None] = []

    async def execute_query(self, cypher: str = "", parameters: Any = None, *, database: str = "") -> list[Any]:
        self.ensures.append((database, cypher))
        error = self.ensure_errors.pop(0) if self.ensure_errors else None
        if error is not None:
            raise error
        return []

    async def execute_write(self, write: Any, *, database: str) -> Any:
        self.writes.append(database)
        error = self.write_errors.pop(0) if self.write_errors else None
        if error is not None:
            raise error
        return await write(_Tx())


class _Tx:
    """Answers the precheck (both endpoints exist, nothing stored) and echoes the written rows."""

    async def run(self, cypher: str, params: dict[str, Any]) -> MagicMock:
        rows = params["batch"]
        if "MERGE" in cypher:
            data = [
                {"evidence_ref": r["evidence_ref"], "stored": {**r["props"], "_tenant": params["tenant"]}} for r in rows
            ]
        else:
            data = [
                {
                    "evidence_ref": r["evidence_ref"],
                    "from_count": 1,
                    "from_any": 1,
                    "to_count": 1,
                    "to_any": 1,
                    "existing": [],
                }
                for r in rows
            ]
        result = MagicMock()
        result.data = AsyncMock(return_value=data)
        return result


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(settings, "relationship_sync_enabled", True)
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", False)
    get_state().reset()
    yield
    get_state().reset()


@pytest.fixture
def memo_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)


@pytest.fixture
def memo_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, False)


def _install(graph: Any) -> None:
    specs = {CAVES: _spec(CAVES), OTHER_CAVES: _spec(OTHER_CAVES)}
    loader = MagicMock()
    loader.load_domain.side_effect = specs.__getitem__
    init_dependencies(graph, loader)


async def _sync(ref: str, *, tenant: str = CAVES, entity_type: str = "tended-by") -> dict[str, Any]:
    return await handle_sync(tenant, {"entity_type": entity_type, "batch": [_row(ref)]})


def _statement(edge: dict[str, str] = TENDED_BY) -> str:
    spec = _spec()
    endpoint = next(e for e in spec.sync.endpoints if e.path == edge["path"])  # type: ignore[union-attr]
    return relationship_uniqueness_constraint_query(resolve_relationship_declaration(spec, endpoint))


# ── The flag ───────────────────────────────────────────────────────────────────


def test_the_flag_ships_off() -> None:
    assert Settings.model_fields[FLAG].default is False
    assert Settings.model_fields[FLAG].annotation is bool


# ── Relationship sync: handle_sync on a targetedge endpoint ────────────────────


@pytest.mark.usefixtures("memo_off")
async def test_flag_off_every_relationship_sync_ensures_before_its_write() -> None:
    graph = _Graph()
    _install(graph)
    for i in range(5):
        await _sync(f"evidence:{i}")
    assert graph.ensures == [(CAVES, _statement())] * 5
    assert graph.writes == [CAVES] * 5
    assert get_state()._confirmed_constraints == {}


@pytest.mark.usefixtures("memo_on")
async def test_flag_on_one_database_and_type_ensures_once() -> None:
    graph = _Graph()
    _install(graph)
    for i in range(5):
        assert (await _sync(f"evidence:{i}"))["created_count"] == 1
    assert graph.ensures == [(CAVES, _statement())]
    assert graph.writes == [CAVES] * 5


@pytest.mark.usefixtures("memo_on")
async def test_the_versioned_relationship_path_shares_the_memo(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = _Graph()
    _install(graph)
    await _sync("evidence:1")
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    monkeypatch.setattr(handlers, "_write_relationships_once_retried", AsyncMock(return_value=([], [])))
    await _sync("evidence:2")
    assert graph.ensures == [(CAVES, _statement())]


@pytest.mark.usefixtures("memo_on")
async def test_another_database_or_another_type_ensures_again() -> None:
    graph = _Graph()
    _install(graph)
    await _sync("evidence:1")
    await _sync("evidence:2", tenant=OTHER_CAVES)
    await _sync("evidence:3", entity_type="inspected-by")
    await _sync("evidence:4")
    await _sync("evidence:5", tenant=OTHER_CAVES)
    await _sync("evidence:6", entity_type="inspected-by")
    assert graph.ensures == [(CAVES, _statement()), (OTHER_CAVES, _statement()), (CAVES, _statement(INSPECTED_BY))]
    assert _statement() != _statement(INSPECTED_BY)


@pytest.mark.usefixtures("memo_on")
async def test_another_driver_ensures_again() -> None:
    first, second = _Graph(), _Graph()
    _install(first)
    await _sync("evidence:1")
    # init_dependencies replaces the driver without a reset: the confirmation was the first driver's.
    _install(second)
    await _sync("evidence:2")
    await _sync("evidence:3")
    assert (len(first.ensures), len(second.ensures)) == (1, 1)


@pytest.mark.usefixtures("memo_on")
async def test_a_failed_ensure_writes_nothing_and_is_not_remembered() -> None:
    graph = _Graph()
    graph.ensure_errors = [RuntimeError("Enterprise Edition required")]
    _install(graph)
    with pytest.raises(ExecutionError, match=r"Enterprise 5\.7\+"):
        await _sync("evidence:1")
    assert graph.writes == []
    assert get_state()._confirmed_constraints == {}
    await _sync("evidence:1")
    await _sync("evidence:2")
    assert len(graph.ensures) == 2  # the failed one and its retry; the third request rides the memo
    assert graph.writes == [CAVES, CAVES]


@pytest.mark.usefixtures("memo_on")
async def test_an_unconfirmed_ensure_in_flight_covers_no_other_request() -> None:
    import asyncio

    release = asyncio.Event()
    graph = _Graph()
    real = graph.execute_query

    async def slow(cypher: str = "", parameters: Any = None, *, database: str = "") -> list[Any]:
        await real(cypher, parameters, database=database)
        await release.wait()
        return []

    graph.execute_query = slow  # type: ignore[method-assign]
    _install(graph)
    requests = [asyncio.ensure_future(_sync(f"evidence:{i}")) for i in range(3)]
    for _ in range(5):
        await asyncio.sleep(0)
    # All three reached the ensure; none wrote while no ensure had returned.
    assert (len(graph.ensures), graph.writes) == (3, [])
    release.set()
    await asyncio.gather(*requests)
    assert graph.writes == [CAVES] * 3
    await _sync("evidence:after")
    assert len(graph.ensures) == 3


@pytest.mark.usefixtures("memo_on")
async def test_an_expired_confirmation_ensures_again() -> None:
    graph = _Graph()
    _install(graph)
    await _sync("evidence:1")
    # Age the confirmation past the TTL (the same call the handler makes, with an old stamp).
    get_state().confirm_constraint(graph, CAVES, _statement(), time.monotonic() - CONSTRAINT_MEMO_TTL_SECONDS - 0.001)
    await _sync("evidence:2")
    await _sync("evidence:3")
    assert len(graph.ensures) == 2


@pytest.mark.usefixtures("memo_on")
@pytest.mark.parametrize(
    ("write_errors", "raised", "match"),
    [
        (
            [ConstraintError("ConstraintValidationFailed"), ConstraintError("ConstraintValidationFailed")],
            ValidationError,
            "already recorded",
        ),
        ([RuntimeError("no such database")], ExecutionError, "Relationship sync failed"),
    ],
    ids=["constraint-violation", "write-failure"],
)
async def test_a_failed_guarded_write_drops_the_confirmation(
    write_errors: list[Exception], raised: type[Exception], match: str
) -> None:
    graph = _Graph()
    _install(graph)
    await _sync("evidence:1")
    graph.write_errors = list(write_errors)
    with pytest.raises(raised, match=match):
        await _sync("evidence:2")
    assert len(graph.ensures) == 1  # the failing request itself rode the memo
    await _sync("evidence:3")
    await _sync("evidence:4")
    assert len(graph.ensures) == 2  # the next request ensured again, then the memo holds


@pytest.mark.usefixtures("memo_on")
async def test_a_lost_identity_race_that_replays_still_drops_the_confirmation() -> None:
    graph = _Graph()
    _install(graph)
    await _sync("evidence:1")
    graph.write_errors = [ConstraintError("ConstraintValidationFailed")]
    assert (await _sync("evidence:2"))["status"] == "success"  # the single retry committed
    await _sync("evidence:3")
    assert len(graph.ensures) == 2


# ── Keyed outcomes: handle_outcomes with a caller outcome_id ───────────────────

ORBITAL = "orbital-logistics"
OUTCOME_CONSTRAINT = "CREATE CONSTRAINT ceg_outcome_id_DockingResult IF NOT EXISTS"


class _OutcomeDriver:
    """Records every statement; answers the keyed MERGE and SHOW CONSTRAINTS."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []  # (database, statement head)
        self.errors: dict[str, list[Exception]] = {}

    def _fail(self, cypher: str) -> None:
        for marker, errors in self.errors.items():
            if marker in cypher and errors:
                raise errors.pop(0)

    async def execute_query(self, cypher: str = "", parameters: Any = None, *, database: str = "") -> list[Any]:
        self.calls.append((database, cypher))
        self._fail(cypher)
        if cypher.startswith("SHOW CONSTRAINTS"):
            return [{"name": "ceg_outcome_id_DockingResult"}]
        if "MERGE (o:" in cypher:
            return [{"outcome_id": (parameters or {})["outcome_id"], "created": True}]
        return []

    async def execute_write(self, *_a: Any, **_k: Any) -> Any:  # pragma: no cover - not reached: constraint present
        raise AssertionError("no schema write expected")

    def schema(self) -> list[tuple[str, str]]:
        return [
            (db, c.split(" IF ")[0]) for db, c in self.calls if c.startswith(("CREATE CONSTRAINT", "SHOW CONSTRAINTS"))
        ]

    def merges(self) -> int:
        return sum(1 for _, c in self.calls if "MERGE (o:" in c)


def _wire_outcomes(driver: Any) -> None:
    spec = synthetic_loader().load_domain(ORBITAL)
    loader = MagicMock()
    loader.load_domain.return_value = spec
    init_dependencies(driver, loader)


async def _outcome(key: str) -> dict[str, Any]:
    return await handle_outcomes(
        ORBITAL, {"match_id": "m-1", "candidate_id": "c-1", "outcome": "success", "outcome_id": key}
    )


@pytest.mark.usefixtures("memo_off")
async def test_flag_off_every_keyed_outcome_ensures_before_its_write(monkeypatch: pytest.MonkeyPatch) -> None:
    # Founder decisions D1/D3 (2026-12-31) ship feedback + fingerprint-from-recorded-match
    # on; this test pins its subject flag's off-path in isolation, neighbours off.
    monkeypatch.setattr(settings, "feedback_enabled", False)
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", False)
    driver = _OutcomeDriver()
    _wire_outcomes(driver)
    for i in range(4):
        await _outcome(f"k{i}")
    assert driver.schema() == [(ORBITAL, "CREATE CONSTRAINT ceg_outcome_id_DockingResult")] * 4
    # ensure, write, ensure, write, ...: the order is today's.
    order = ["ensure" if c.startswith("CREATE CONSTRAINT") else "write" for _, c in driver.calls]
    assert order == ["ensure", "write"] * 4


@pytest.mark.usefixtures("memo_on")
async def test_flag_on_keyed_outcomes_ensure_once() -> None:
    driver = _OutcomeDriver()
    _wire_outcomes(driver)
    for i in range(4):
        assert (await _outcome(f"k{i}"))["status"] == "recorded"
    assert driver.schema() == [(ORBITAL, "CREATE CONSTRAINT ceg_outcome_id_DockingResult")]
    assert driver.merges() == 4


@pytest.mark.usefixtures("memo_on")
async def test_flag_on_the_schema_read_variant_reads_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outcome_id_constraint_ensure_enabled", True)
    driver = _OutcomeDriver()
    _wire_outcomes(driver)
    for i in range(4):
        await _outcome(f"k{i}")
    assert [head for _, head in driver.schema()] == ["SHOW CONSTRAINTS YIELD name WHERE name = $name RETURN name"]


@pytest.mark.usefixtures("memo_on")
async def test_a_failed_outcome_ensure_writes_nothing_and_is_not_remembered() -> None:
    driver = _OutcomeDriver()
    driver.errors = {"CREATE CONSTRAINT": [RuntimeError("deadlock")]}
    _wire_outcomes(driver)
    with pytest.raises(ExecutionError, match="could not enforce outcome_id uniqueness"):
        await _outcome("k0")
    assert driver.merges() == 0
    await _outcome("k0")
    await _outcome("k1")
    assert len(driver.schema()) == 2
    assert driver.merges() == 2


@pytest.mark.usefixtures("memo_on")
async def test_a_failed_outcome_write_drops_the_confirmation() -> None:
    driver = _OutcomeDriver()
    _wire_outcomes(driver)
    await _outcome("k0")
    driver.errors = {"MERGE (o:": [ConstraintError("ConstraintValidationFailed")]}
    with pytest.raises(ExecutionError, match="Outcome write failed"):
        await _outcome("k1")
    await _outcome("k1")
    await _outcome("k2")
    assert len(driver.schema()) == 2


@pytest.mark.usefixtures("memo_on")
async def test_an_unkeyed_outcome_needs_no_constraint_and_no_memo() -> None:
    driver = _OutcomeDriver()
    _wire_outcomes(driver)
    await handle_outcomes(ORBITAL, {"match_id": "m-1", "candidate_id": "c-1", "outcome": "success"})
    assert driver.schema() == []
    assert get_state()._confirmed_constraints == {}


@pytest.mark.usefixtures("memo_on")
async def test_the_outcome_memo_is_per_database_and_label(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = _OutcomeDriver()
    spec_a: Any = SimpleNamespace(domain=SimpleNamespace(id="db-a"))
    spec_b: Any = SimpleNamespace(domain=SimpleNamespace(id="db-b"))
    label = {"value": "DockingResult"}
    monkeypatch.setattr(handlers, "_outcome_label", lambda *_a: label["value"])

    async def ensure(spec: Any) -> None:
        await handlers._ensure_keyed_outcome_constraint(driver, spec, "t", keyed=True)  # type: ignore[arg-type]

    await ensure(spec_a)
    await ensure(spec_a)
    await ensure(spec_b)
    label["value"] = "BerthResult"
    await ensure(spec_a)
    await ensure(spec_a)
    assert driver.schema() == [
        ("db-a", "CREATE CONSTRAINT ceg_outcome_id_DockingResult"),
        ("db-b", "CREATE CONSTRAINT ceg_outcome_id_DockingResult"),
        ("db-a", "CREATE CONSTRAINT ceg_outcome_id_BerthResult"),
    ]


# ── The memo itself (EngineState): bounded, expiring, owned by one driver ──────


class TestMemo:
    def test_a_confirmation_counts_until_its_ttl(self) -> None:
        state, driver = EngineState(), object()
        now = time.monotonic()
        state.confirm_constraint(driver, "db", "S", now - CONSTRAINT_MEMO_TTL_SECONDS + 5)
        assert state.constraint_confirmed(driver, "db", "S")
        state.confirm_constraint(driver, "db", "S", now - CONSTRAINT_MEMO_TTL_SECONDS)
        assert not state.constraint_confirmed(driver, "db", "S")
        assert state._confirmed_constraints == {}  # an expired entry is dropped, not kept

    def test_the_documented_bounds_are_the_ones_in_force(self) -> None:
        # FEATURE_GATES "Constraint ensure memo" states both; a change here is a change there.
        assert (CONSTRAINT_MEMO_TTL_SECONDS, CONSTRAINT_MEMO_MAX_ENTRIES) == (30.0, 1024)
        gates = (Path(__file__).resolve().parents[2] / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")
        section = gates.split("### Constraint ensure memo", 1)[1].split("\n### ", 1)[0]
        assert "not ensured again for 30 s" in section
        assert "at most 1024" in section

    def test_the_key_is_database_and_statement(self) -> None:
        state, driver = EngineState(), object()
        state.confirm_constraint(driver, "db-a", "S1", time.monotonic())
        assert state.constraint_confirmed(driver, "db-a", "S1")
        assert not state.constraint_confirmed(driver, "db-b", "S1")
        assert not state.constraint_confirmed(driver, "db-a", "S2")

    def test_a_confirmation_belongs_to_the_driver_that_made_it(self) -> None:
        state, first, second = EngineState(), object(), object()
        state.confirm_constraint(first, "db", "S", time.monotonic())
        assert not state.constraint_confirmed(second, "db", "S")
        state.confirm_constraint(second, "db", "T", time.monotonic())
        # The memo now belongs to the second driver; the first driver's entries are gone.
        assert not state.constraint_confirmed(first, "db", "S")
        assert set(state._confirmed_constraints) == {("db", "T")}

    def test_the_memo_is_bounded_and_evicts_the_oldest_confirmation(self) -> None:
        state, driver = EngineState(), object()
        now = time.monotonic()
        for i in range(CONSTRAINT_MEMO_MAX_ENTRIES + 10):
            state.confirm_constraint(driver, f"db-{i}", "S", now + i * 1e-6)
        assert len(state._confirmed_constraints) == CONSTRAINT_MEMO_MAX_ENTRIES
        assert not state.constraint_confirmed(driver, "db-0", "S")
        assert not state.constraint_confirmed(driver, "db-9", "S")
        assert state.constraint_confirmed(driver, "db-10", "S")
        assert state.constraint_confirmed(driver, f"db-{CONSTRAINT_MEMO_MAX_ENTRIES + 9}", "S")

    def test_forgetting_a_database_keeps_the_others(self) -> None:
        state, driver = EngineState(), object()
        for database, statement in (("db-a", "S1"), ("db-a", "S2"), ("db-b", "S1")):
            state.confirm_constraint(driver, database, statement, time.monotonic())
        state.forget_constraints("db-a")
        assert set(state._confirmed_constraints) == {("db-b", "S1")}

    def test_reset_clears_the_memo(self) -> None:
        state, driver = EngineState(), object()
        state.confirm_constraint(driver, "db", "S", time.monotonic())
        state.reset()
        assert not state.constraint_confirmed(driver, "db", "S")

    async def test_shutdown_clears_the_memo(self) -> None:
        state = EngineState()
        driver = MagicMock()
        driver.close = AsyncMock()
        await state.initialize(driver, MagicMock(), tenant_allowlist=set())
        state.confirm_constraint(driver, "db", "S", time.monotonic())
        await state.shutdown()
        assert not state.constraint_confirmed(driver, "db", "S")
