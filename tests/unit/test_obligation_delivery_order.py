"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, inference, feedback, gate, ordering]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-order (D29, D30, D33; docs/campaigns/last-mile-11-30-26/lanes/l-obl-order.md):
per-obligation delivery ordering across processes, arbitrated by the stored obligation.
With ``graph_inference_delivery_ordering_enabled`` every ``emit`` increments ``emit_seq``
in the statement that sets the pending key, a sender claims sequence n in its own
write-locked statement before it sends, and ``record_delivery`` settles the claim and
schedules the newest pending emission. Off: today's statements byte for byte.

These drive the flow against a scripted driver; the claim semantics on a real graph
(refused while an earlier claim is unsettled, granted past an unclaimed earlier
sequence, lease takeover) are witnessed in tests/integration/test_obligation_delivery_order.py,
and cross-process ordering in tests/integration/test_obligation_delivery_order_multiprocess.py.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger

pytestmark = pytest.mark.unit

TENANT, LABEL, ENTITY = "t1", "Facility", "f-1"
OUTPUTS = [{"field": "region", "value": "Northeast", "confidence": 0.82, "rule": "geo"}]

# sha256 of the statements on main 4b010654 (#622), before this lane: flag off must reproduce them.
RECORD_EVALUATIONS_SHA = "a71a9cdd85aa66cad99905d96f6324cd29089038dc5f7bb54878a63bdc6f9ee8"
RECORD_DELIVERY_SHA = "fa6595e192e351840c4f6563a3231f84390777746906b3f0612972a317ac5742"
RECORD_DELIVERY_PARAMS = [
    "detail",
    "entity_id",
    "label",
    "pending_key",
    "sent_outputs_digest",
    "status",
    "tenant",
    "wire_key",
]


class ScriptedDriver:
    """Records every statement; answers by its ``// ceg:inference:<tag>`` from ``answers``."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> Any:
        tag = cypher.split("\n", 1)[0].removeprefix("// ceg:inference:")
        self.calls.append((tag, cypher, parameters))
        return self.answers.get(tag, [])

    def tags(self) -> list[str]:
        return [tag for tag, _, _ in self.calls]

    def one(self, tag: str) -> tuple[str, dict[str, Any]]:
        [(cypher, params)] = [(c, p) for t, c, p in self.calls if t == tag]
        return cypher, params


@pytest.fixture
def spec() -> Any:
    spec = MagicMock()
    spec.domain.id = "dom"
    return spec


@pytest.fixture
def ordering_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", True)


@pytest.fixture
def emitted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def emit(**kwargs: Any) -> dict[str, Any]:
        sent.append(kwargs)
        n = len(kwargs["results"])
        return {"status": "ok", "sent_outputs": n, "payload": {"status": "accepted", "targets_queued": n}}

    monkeypatch.setattr("engine.gate_egress.emit_graph_inference_result", emit)
    return sent


def _obligation(**fields: Any) -> list[dict[str, Any]]:
    return [{"entity_id": ENTITY, "obligation": {"pending_key": "K2", **fields}}]


def _pending(key: str = "K2") -> trigger.PendingDelivery:
    return trigger.PendingDelivery(entity_id=ENTITY, pending_key=key, outputs=list(OUTPUTS))


# ── Flag off: today's statements ──────────────────────────────────────────────


def test_the_flag_exists_and_the_lease_is_the_delivery_timeout_plus_a_margin() -> None:
    from engine.config.settings import Settings
    from engine.gate_egress import DEFAULT_INFERENCE_TIMEOUT_MS

    assert Settings.model_fields["graph_inference_delivery_ordering_enabled"].default is True  # D33, D38
    assert DEFAULT_INFERENCE_TIMEOUT_MS == 10_000
    assert trigger.delivery_claim_lease_seconds() == 30 == DEFAULT_INFERENCE_TIMEOUT_MS // 1000 + 20


@pytest.mark.asyncio
async def test_flag_off_statements_and_parameters_are_todays(
    spec: Any, emitted: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", False)
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2)})
    await trigger.record_evaluations(driver, spec, tenant=TENANT, label=LABEL, rows=[{"entity_id": ENTITY}])
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    assert driver.tags() == ["record_evaluations", "read_obligations", "record_delivery"]  # no claim
    evaluations, params = driver.one("record_evaluations")
    assert hashlib.sha256(evaluations.encode()).hexdigest() == RECORD_EVALUATIONS_SHA
    assert sorted(params) == ["label", "rows", "tenant"]
    delivery, params = driver.one("record_delivery")
    assert hashlib.sha256(delivery.encode()).hexdigest() == RECORD_DELIVERY_SHA
    assert sorted(params) == RECORD_DELIVERY_PARAMS
    assert len(emitted) == 1


# ── Flag on ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_an_emit_increments_emit_seq_in_the_statement_that_sets_the_pending_key(
    spec: Any, ordering_on: None
) -> None:
    driver = ScriptedDriver()
    await trigger.record_evaluations(driver, spec, tenant=TENANT, label=LABEL, rows=[{"entity_id": ENTITY}])
    cypher, _ = driver.one("record_evaluations")
    increment = "o.emit_seq = CASE WHEN emit THEN coalesce(o.emit_seq, 0) + 1 ELSE o.emit_seq END"
    assert increment in cypher
    assert cypher.index("o.pending_key = CASE WHEN emit") < cypher.index(increment)  # one SET, one statement


@pytest.mark.asyncio
async def test_a_refused_claim_defers_and_sends_nothing(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trigger, "_watch_deferred", lambda *a, **k: None)
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": []})
    result = await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    assert result["delivery_status"] == "deferred"
    assert emitted == []
    assert driver.tags() == ["read_obligations", "claim_send"]  # nothing recorded: it stays pending


@pytest.mark.asyncio
async def test_the_claim_names_the_sequence_read_with_the_obligation_and_its_guards(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]]
) -> None:
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": [{"claim_id": "c"}]})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    cypher, params = driver.one("claim_send")
    assert (params["pending_key"], params["seq"], params["lease_seconds"]) == ("K2", 2, 30)
    assert params["owner"]
    assert params["claim_id"]
    for guard in (
        "SET o._ceg_lock = true REMOVE o._ceg_lock",
        "o.pending_key = $pending_key",
        "coalesce(o.emit_seq, 0) = $seq",
        "NOT coalesce(o.claim_open, false)",
        "o.claimed_at < datetime.realtime() - duration({seconds: $lease_seconds})",  # clock read after the lock
        "o.claimed_at = datetime.realtime()",
        "o.claim_detail = CASE WHEN expired THEN 'claim_expired'",
    ):
        assert guard in cypher, guard
    assert driver.tags().index("claim_send") < driver.tags().index("record_delivery")
    assert len(emitted) == 1  # claimed, then sent, then recorded


@pytest.mark.asyncio
async def test_a_legacy_obligation_without_emit_seq_claims_sequence_zero(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]]
) -> None:
    driver = ScriptedDriver({"read_obligations": _obligation(), "claim_send": [{"claim_id": "c"}]})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    assert driver.one("claim_send")[1]["seq"] == 0
    assert driver.one("record_delivery")[1]["seq"] == 0


@pytest.mark.asyncio
async def test_record_delivery_settles_its_own_claim_whether_or_not_it_is_still_pending(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]]
) -> None:
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": [{"claim_id": "c"}]})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    cypher, params = driver.one("record_delivery")
    assert params["seq"] == 2
    assert params["claim_id"] == driver.one("claim_send")[1]["claim_id"]  # the claim this send holds
    settle = "o.settled_seq = CASE WHEN ours THEN $seq ELSE o.settled_seq END"
    assert "coalesce(o.claim_id, '') = $claim_id AS ours" in cypher
    assert "o.claim_open = CASE WHEN ours THEN false ELSE o.claim_open END" in cypher
    assert settle in cypher
    # The settle precedes the pending-key filter: a sent claim is settled even when superseded meanwhile.
    assert cypher.index(settle) < cypher.index("o.pending_key = $pending_key")


@pytest.mark.asyncio
async def test_after_settling_the_newest_pending_emission_is_scheduled(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    newest = {
        "emit_seq": 3,
        "settled_seq": 2,
        "pending_key": "K3",
        "pending_outputs_json": json.dumps(OUTPUTS),
    }
    driver = ScriptedDriver(
        {"read_obligations": _obligation(emit_seq=2), "claim_send": [{"claim_id": "c"}], "record_delivery": [newest]}
    )
    scheduled: list[trigger.TriggerReport] = []
    monkeypatch.setattr(trigger, "schedule_deliveries", lambda *a, report, **k: scheduled.append(report) or 1)
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    [report] = scheduled
    assert [(p.entity_id, p.pending_key, p.outputs) for p in report.pending] == [(ENTITY, "K3", OUTPUTS)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "after",
    [
        {"emit_seq": 2, "settled_seq": 2, "pending_key": "K2", "pending_outputs_json": "[]"},  # nothing newer
        {"emit_seq": 3, "settled_seq": 2, "pending_key": None, "pending_outputs_json": None},  # retired
    ],
    ids=["settled-newest", "retired"],
)
async def test_nothing_is_scheduled_without_a_newer_pending_emission(
    spec: Any,
    ordering_on: None,
    emitted: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    after: dict[str, Any],
) -> None:
    driver = ScriptedDriver(
        {"read_obligations": _obligation(emit_seq=2), "claim_send": [{"claim_id": "c"}], "record_delivery": [after]}
    )
    scheduled: list[Any] = []
    monkeypatch.setattr(trigger, "schedule_deliveries", lambda *a, report, **k: scheduled.append(report) or 1)
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    assert scheduled == []


@pytest.mark.asyncio
async def test_a_superseded_delivery_neither_claims_nor_sends(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]]
) -> None:
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=3), "claim_send": [{"claim_id": "c"}]})
    result = await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending("K1"))
    assert result["delivery_status"] == "superseded"
    assert driver.tags() == ["read_obligations"]
    assert emitted == []


# ── A deferred delivery is not stranded (CodeRabbit #631 4760167135) ──────────


@pytest.mark.asyncio
async def test_a_refused_claim_starts_a_watcher_for_the_obligation(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    watched: list[str] = []
    monkeypatch.setattr(trigger, "_watch_deferred", lambda *a, entity_id, **k: watched.append(entity_id))
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": []})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    assert watched == [ENTITY]
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": []})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending(), watch_deferred=False)
    assert watched == [ENTITY]  # a watcher's own retry does not start another


@pytest.mark.asyncio
async def test_the_claim_refuses_an_obligation_that_is_no_longer_to_be_sent(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trigger, "_watch_deferred", lambda *a, **k: None)
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": []})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    cypher, _ = driver.one("claim_send")
    assert "o.status IN ['pending', 'blocked', 'unconfirmed']" in cypher  # accepted / partial: never resent


class _Sequence:
    """``read_obligations`` answers in turn (the last repeats); ``retry_pending`` results in turn."""

    def __init__(self, obligations: list[dict[str, Any] | None], retries: list[dict[str, Any] | None]) -> None:
        self.obligations = obligations
        self.retries = retries
        self.retried = 0

    async def read(self, *a: Any, **k: Any) -> dict[str, Any]:
        found = self.obligations.pop(0) if len(self.obligations) > 1 else self.obligations[0]
        return {ENTITY: found} if found is not None else {}

    async def retry(self, *a: Any, watch_deferred: bool = True, **k: Any) -> dict[str, Any] | None:
        assert watch_deferred is False
        self.retried += 1
        return self.retries.pop(0) if len(self.retries) > 1 else self.retries[0]


async def _no_sleep(_seconds: float) -> None:
    return None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("obligations", "retries", "retried"),
    [
        ([{"status": "accepted"}], [None], 0),  # the settle path delivered it: nothing to do
        ([None], [None], 0),  # gone
        (
            [{"status": "pending", "claim_open": True}, {"status": "pending", "claim_open": False}],
            [{"delivery_status": "accepted"}],
            1,
        ),  # claim released: retried once, sent
        (
            [{"status": "pending", "claim_open": False}],
            [
                {"delivery_status": "deferred"},
                {"delivery_status": "accepted"},
            ],
            2,
        ),  # retried until it is no longer deferred
    ],
    ids=["already-accepted", "gone", "released-then-sent", "deferred-again"],
)
@pytest.mark.usefixtures("ordering_on")
async def test_the_watcher_retries_until_the_obligation_is_sent_or_settled(
    spec: Any,
    monkeypatch: pytest.MonkeyPatch,
    obligations: list[dict[str, Any] | None],
    retries: list[dict[str, Any] | None],
    retried: int,
) -> None:
    script = _Sequence(obligations, retries)
    monkeypatch.setattr(trigger, "read_obligations", script.read)
    monkeypatch.setattr(trigger, "retry_pending", script.retry)
    monkeypatch.setattr(trigger.asyncio, "sleep", _no_sleep)
    await trigger._watch_deferred_until_sent(ScriptedDriver(), spec, tenant=TENANT, label=LABEL, entity_id=ENTITY)
    assert script.retried == retried


@pytest.mark.asyncio
async def test_the_watcher_retries_an_open_claim_only_once_its_lease_may_have_expired(
    spec: Any, ordering_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An open claim is retried every poll only through the claim itself (which takes it over past the lease),
    and the watcher gives up after twice the lease: it never loops for ever."""
    script = _Sequence([{"status": "pending", "claim_open": True}], [{"delivery_status": "deferred"}])
    monkeypatch.setattr(trigger, "read_obligations", script.read)
    monkeypatch.setattr(trigger, "retry_pending", script.retry)
    monkeypatch.setattr(trigger.asyncio, "sleep", _no_sleep)
    await trigger._watch_deferred_until_sent(ScriptedDriver(), spec, tenant=TENANT, label=LABEL, entity_id=ENTITY)
    assert script.retried == trigger.watch_max_polls() - trigger.delivery_claim_lease_seconds()


@pytest.mark.asyncio
async def test_a_takeover_leaves_the_delivery_disposition_alone(
    spec: Any, ordering_on: None, emitted: list[dict[str, Any]]
) -> None:
    """CodeRabbit #631: ``last_detail`` carries the zero-intake marker ``retry_pending`` derives the wire key
    from; a takeover records its expiry in ``claim_detail`` and never writes ``last_detail``."""
    driver = ScriptedDriver({"read_obligations": _obligation(emit_seq=2), "claim_send": [{"claim_id": "c"}]})
    await trigger.deliver(driver, spec, tenant=TENANT, label=LABEL, pending=_pending())
    cypher, _ = driver.one("claim_send")
    assert "last_detail" not in cypher
