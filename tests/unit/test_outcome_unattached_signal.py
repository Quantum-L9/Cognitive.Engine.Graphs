"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, resulted-in, outcome-unattached]
owner: engine-team
status: active
--- /L9_META ---

OUTCOME-UNATTACHED: ``outcomes`` records the outcome node and links it to the candidate with a
``RESULTED_IN`` edge found by the candidate's declared id. A ``candidate_id`` that matches no node
was recorded with no edge and a response identical to an attached one.

Under ``outcome_unattached_signal_enabled`` both outcome writes (plain and keyed) also return
``resulted_in_edges``, the candidate ``RESULTED_IN`` edges the creating write made, and the response
adds ``outcome_not_attached: true`` when the causal gate allowed the edge and the outcome has none.
A causal rejection keeps its ``rejected_count`` and gets no signal. A keyed write also stores the
count and its causal decision on the outcome; a keyed replay creates nothing and is judged by the
stored edges and decision, so it keeps the first write's signal whatever causal inputs it sends.

Off, the handler is byte-identical to before: goldens taken on main b8b2e98, before the change, pin
every query, parameter map and response. Fixture: the synthetic ``orbital-logistics`` pack.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from engine.config import loader as loader_module
from engine.config.settings import settings
from engine.handlers import handle_outcomes, init_dependencies
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

FLAG = "outcome_unattached_signal_enabled"
TENANT = "orbital-logistics"
OUTCOME = {
    "match_id": "q_0123456789ab",
    "candidate_id": "depot-1",
    "outcome": "success",
    "value": 0.5,
    "fingerprint": {"match_direction": "window_to_depot", "candidate_count": 2},
}
STORED = {
    "stored_match_id": OUTCOME["match_id"],
    "stored_candidate_id": OUTCOME["candidate_id"],
    "stored_outcome": "success",
    "stored_tenant": TENANT,
    "stored_match_direction": "window_to_depot",
}

# sha256 of the canonical transcript (every query, parameter map, then the response), on main b8b2e98.
GOLDEN_OFF = {
    "idempotent": "4109a1ecdee469d31cd0d7fa313c49f8829c9673e0633e9edc679c45ee904c7a",
    "plain": "e230031dcd8058f9c15346b6b763dab382f1efafe706bcda2375cc62c475fe7c",
    "rejected": "4b57e2a5dd50f36de9f0528ad3512da76e27470b757349fb83aae1b80139cb5f",
}


class _Recorder:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any] | None = None, database: str = "") -> Any:
        self.calls.append({"cypher": cypher, "parameters": list((parameters or {}).items()), "database": database})
        return [dict(row) for row in self.rows]


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), default=repr).encode()).hexdigest()


def _transcript(response: dict[str, Any], driver: _Recorder) -> str:
    """Random per-call values (a minted out_ id, the request token) replaced by a placeholder."""

    def _value(key: str, value: Any) -> Any:
        random = key == "request_token" or (key == "outcome_id" and str(value).startswith("out_"))
        return "<random>" if random else value

    calls = [{**call, "parameters": [(k, _value(k, v)) for k, v in call["parameters"]]} for call in driver.calls]
    stable = {k: _value(k, v) for k, v in response.items()}
    return _sha({"calls": calls, "response": stable})


def _driver(*, keyed: bool, created: bool = True, **extra: Any) -> _Recorder:
    row: dict[str, Any] = {"outcome_id": "outcome-1" if keyed else "out_x", **extra}
    if keyed:
        row |= {"created": created, **STORED}
    driver = _Recorder([row])
    init_dependencies(driver, synthetic_loader())  # type: ignore[arg-type]
    return driver


def _payload(*, keyed: bool) -> dict[str, Any]:
    return {**OUTCOME, "outcome_id": "outcome-1"} if keyed else dict(OUTCOME)


def _reject_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    """The causal gate's verdict (``_resulted_in_permitted``) is a rejection."""
    from engine import handlers

    monkeypatch.setattr(handlers, "_resulted_in_permitted", lambda _spec, _record: False)


def _write(driver: _Recorder) -> dict[str, Any]:
    (write,) = [call for call in driver.calls if "RESULTED_IN" in call["cypher"]]
    return write


@pytest.mark.parametrize("mode", sorted(GOLDEN_OFF))
async def test_flag_off_is_byte_identical(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    # Neighbouring outcome flags ship on since founder decisions 2026-12-31; pin them off
    # so this file's golden transcripts isolate the flag under test.
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", False)
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", False)
    monkeypatch.setattr(settings, "feedback_enabled", False)

    if mode == "rejected":
        _reject_edges(monkeypatch)
    keyed = mode == "idempotent"
    # Even a write that attached nothing gets no signal with the flag off.
    driver = _driver(keyed=keyed, resulted_in_edges=0)
    response = await handle_outcomes(TENANT, _payload(keyed=keyed))
    assert "outcome_not_attached" not in response
    assert "resulted_in_edges" not in _write(driver)["cypher"]
    assert _transcript(response, driver) == GOLDEN_OFF[mode]


@pytest.mark.parametrize("keyed", [False, True])
async def test_flag_on_returns_the_edge_count_from_both_writes(monkeypatch: pytest.MonkeyPatch, keyed: bool) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    driver = _driver(keyed=keyed, resulted_in_edges=1)
    response = await handle_outcomes(TENANT, _payload(keyed=keyed))
    cypher = _write(driver)["cypher"]
    assert "AS resulted_in_edges" in cypher
    assert cypher.index("CREATE (c)-[:RESULTED_IN]->(o)") < cypher.index("AS resulted_in_edges")
    assert "outcome_not_attached" not in response


@pytest.mark.parametrize("keyed", [False, True])
async def test_flag_on_signals_an_outcome_with_no_edge(monkeypatch: pytest.MonkeyPatch, keyed: bool) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _driver(keyed=keyed, resulted_in_edges=0)
    response = await handle_outcomes(TENANT, _payload(keyed=keyed))
    assert response["status"] == "recorded"
    assert response["outcome_not_attached"] is True
    assert "rejected_count" not in response


async def test_flag_on_leaves_a_causal_rejection_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _reject_edges(monkeypatch)
    _driver(keyed=False, resulted_in_edges=0)
    response = await handle_outcomes(TENANT, _payload(keyed=False))
    assert response["rejected_count"] == 1
    assert "outcome_not_attached" not in response


def test_keyed_write_stores_the_causal_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import _PREFERENCE_RESERVED_OUTCOME_FIELDS, _build_outcome_write

    monkeypatch.setattr(settings, FLAG, True)
    spec = synthetic_loader().load_domain(TENANT)
    kwargs = dict(OUTCOME, outcome_id="outcome-1", create_resulted_in=True)
    keyed, params = _build_outcome_write(spec, TENANT, **kwargs, keyed=True)
    assert "o.resulted_in_permitted = $create_resulted_in" in keyed
    assert "o.resulted_in_permitted AS stored_resulted_in_permitted" in keyed
    assert params["create_resulted_in"] is True
    plain, _ = _build_outcome_write(spec, TENANT, **kwargs)
    assert "resulted_in_permitted" not in plain  # a plain outcome is never replayed
    assert "o.resulted_in_candidate_edges = created_edges" in keyed
    assert "resulted_in_candidate_edges" not in plain
    assert {"resulted_in_permitted", "resulted_in_candidate_edges"} <= _PREFERENCE_RESERVED_OUTCOME_FIELDS


@pytest.mark.parametrize(
    ("stored_permitted", "edges", "rejected_now", "signalled"),
    [
        (True, 0, False, True),  # first write unattached
        (True, 0, True, True),  # ... and the replay's own causal inputs are rejected
        (True, 1, False, False),  # first write attached
        (False, 0, False, False),  # first write causally rejected, replayed with accepted inputs
        (None, 0, False, False),  # first written with the flag off: nothing stored, nothing claimed
    ],
)
async def test_keyed_replay_keeps_the_first_writes_signal(
    monkeypatch: pytest.MonkeyPatch, stored_permitted: bool | None, edges: int, rejected_now: bool, signalled: bool
) -> None:
    """A replay signals from the first write's stored causal decision, not its own inputs (Codex, #705)."""
    monkeypatch.setattr(settings, FLAG, True)
    if rejected_now:
        _reject_edges(monkeypatch)
    _driver(keyed=True, created=False, resulted_in_edges=edges, stored_resulted_in_permitted=stored_permitted)
    response = await handle_outcomes(TENANT, _payload(keyed=True))
    assert response["replayed"] is True
    assert response.get("outcome_not_attached", False) is signalled


async def test_flag_on_without_a_count_claims_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """No ``resulted_in_edges`` in the row is not evidence of a missing edge."""
    monkeypatch.setattr(settings, FLAG, True)
    _driver(keyed=False)
    response = await handle_outcomes(TENANT, _payload(keyed=False))
    assert "outcome_not_attached" not in response
