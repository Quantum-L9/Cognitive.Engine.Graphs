"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, feedback-loop, scoring-context, packet-store]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_outcome_recorded_match_fingerprint.py
WP3 phase B: ``handle_outcomes`` attaches the scoring context CEG itself served.

An outcome cites a match (``match_id`` = the ``query_id`` the engine returned) and
a candidate, and need carry no scores. Under
``outcome_fingerprint_from_recorded_match_enabled`` the handler reads CEG's own
audited response to that match (``PacketStore.get_match_response``) and writes
the outcome with the candidate's recorded scores.

Coverage:
  - Flag off: the Cypher, parameters and reply are the goldens taken before
    OUTCOME-BIND (the same payload as tests/unit/test_outcome_evaluation_binding.py),
    and the store is never read
  - Resolved: recorded ``dimension_scores``, ``active_dimensions``,
    ``candidate_count`` are written, in both writer forms, as parameters
  - The record wins over caller scores; other caller keys pass through
  - ``dimension_weights`` only when the match recorded its effective weights
  - Nothing is taken when: the store has no record (incl. the real, disabled
    store), the candidate was not recommended, the recorded direction is not a
    declared one, or the payload's spec_digest / evaluation_id / direction
    contradicts the record
  - A request the writer refuses reads no store
  - A keyed replay reads no store and reports what the stored outcome says
  - Provenance properties: present with the flag on, absent with it off, reserved
  - ``record_outcome`` receives the resolved row's packet id
  - The reply member ``scoring_context``

The real-service proof is tests/integration/test_outcome_recorded_match_fingerprint.py.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import pytest

import engine.packet.packet_store as ps_mod
from engine.config import loader as loader_module
from engine.config.settings import settings
from engine.handlers import (
    _PREFERENCE_RESERVED_OUTCOME_FIELDS,
    _SCORING_CONTEXT_FIELDS,
    ExecutionError,
    ValidationError,
    _build_outcome_write,
    handle_outcomes,
    init_dependencies,
)
from engine.models.outcomes import decode_outcome_map
from engine.packet.packet_store import RecordedMatch
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

FLAG = "outcome_fingerprint_from_recorded_match_enabled"
TENANT = "orbital-logistics"
DIRECTION = "window_to_depot"
MATCH_ID = "q_0123456789ab"
ROW_PACKET_ID = "550e8400-e29b-41d4-a716-446655440000"
WIRE_PACKET_ID = "11111111-2222-4333-8444-555555555555"
EVALUATION_ID = "e_" + "b" * 64
OTHER_DIGEST = "sha256:" + "0" * 64
# The payload of tests/unit/test_outcome_evaluation_binding.py, whose goldens (taken on main
# 925dff3, before any of these flags) pin the flag-off Cypher, parameters and reply.
GOLDEN_PAYLOAD: dict[str, Any] = {
    "match_id": MATCH_ID,
    "candidate_id": "depot-1",
    "outcome": "success",
    "value": 0.5,
    "fingerprint": {"match_direction": DIRECTION, "candidate_count": 2},
}
GOLDEN_OFF = {
    "plain": "e230031dcd8058f9c15346b6b763dab382f1efafe706bcda2375cc62c475fe7c",
    "idempotent": "4109a1ecdee469d31cd0d7fa313c49f8829c9673e0633e9edc679c45ee904c7a",
}
# An outcome as a consumer reports it: ids and the result, no scores.
BARE: dict[str, Any] = {"match_id": MATCH_ID, "candidate_id": "depot-1", "outcome": "success"}
RECORDED_SCORES = {"proximity": 0.4, "grade_fit": 0.9}
RECORDED_WEIGHTS = {"proximity": 0.6, "grade_fit": 0.4}


def _served_digest() -> str:
    _spec, revision = synthetic_loader().load_domain_revision(TENANT)
    return f"sha256:{revision['sha256']}"


def _body(*, evaluation: bool = True, direction: Any = DIRECTION, spec_digest: str | None = None) -> dict[str, Any]:
    """CEG's response to MATCH_ID: depot-1 ranked second of two recommended rows, one row excluded."""
    body: dict[str, Any] = {
        "status": "success",
        "query_id": MATCH_ID,
        "match_direction": direction,
        "candidates": [
            {"candidate": {"depot_id": "depot-9"}, "score": 0.9, "dimension_scores": {"proximity": 0.8}},
            {"candidate": {"depot_id": "depot-1"}, "score": 0.7, "dimension_scores": dict(RECORDED_SCORES)},
            {"candidate": {"depot_id": "depot-5"}, "eligible": False},
        ],
        "total_candidates": 2,
        "scoring_meta": {"weights_used": dict(RECORDED_WEIGHTS)},
    }
    if evaluation:
        body["evaluation"] = {"evaluation_id": EVALUATION_ID, "spec_digest": spec_digest or _served_digest()}
    return body


class _Store:
    """A packet store that holds one recorded match, or none, and records every call."""

    def __init__(self, body: dict[str, Any] | None) -> None:
        self.body = body
        self.reads: list[tuple[str, Any]] = []
        self.outcomes: list[dict[str, Any]] = []

    async def get_match_response(self, tenant: str, query_id: Any) -> RecordedMatch | None:
        self.reads.append((tenant, query_id))
        if self.body is None:
            return None
        return RecordedMatch(
            packet_id=ROW_PACKET_ID, created_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC), data=self.body
        )

    async def record_outcome(self, **kwargs: Any) -> bool:
        self.outcomes.append(kwargs)
        return True


class _Driver:
    """Answers the three statements an outcome write issues; ``recorded`` is the prior-recording check."""

    def __init__(self, *, keyed: bool, created: bool = True, recorded: bool = False, **stored: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self.recorded = recorded
        self.fail_check = False
        self.row: dict[str, Any] = {"outcome_id": "outcome-1" if keyed else "out_x"}
        if keyed:
            self.row |= {
                "created": created,
                "stored_match_id": MATCH_ID,
                "stored_candidate_id": "depot-1",
                "stored_outcome": "success",
                "stored_tenant": TENANT,
                "stored_match_direction": stored.pop("stored_match_direction", None),
                **stored,
            }

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any] | None = None, database: str = "") -> Any:
        self.calls.append({"cypher": cypher, "parameters": list((parameters or {}).items()), "database": database})
        if "AS recorded" in cypher:
            if self.fail_check:
                raise TimeoutError("graph unavailable")
            return [{"recorded": self.recorded}]
        if cypher.startswith("CREATE CONSTRAINT"):
            return []
        return [dict(self.row)]

    @property
    def write(self) -> dict[str, Any]:
        (write,) = [call for call in self.calls if "RESULTED_IN" in call["cypher"]]
        return {"cypher": write["cypher"], "params": dict(write["parameters"])}

    @property
    def checks(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if "AS recorded" in call["cypher"]]


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)


def _install(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, Any] | None, **driver_kwargs: Any
) -> tuple[_Store, _Driver]:
    store = _Store(body)
    monkeypatch.setattr(ps_mod, "get_packet_store", lambda: store)
    driver = _Driver(**driver_kwargs)
    init_dependencies(driver, synthetic_loader())  # type: ignore[arg-type]
    return store, driver


def _payload(base: dict[str, Any], *, keyed: bool, **extra: Any) -> dict[str, Any]:
    payload = {**base, **extra}
    if keyed:
        payload["outcome_id"] = "outcome-1"
    return payload


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), default=repr).encode()).hexdigest()


def _transcript(response: dict[str, Any], driver: _Driver) -> str:
    """Random per-call values (a minted out_ id, the request token) replaced by a placeholder."""

    def _value(key: str, value: Any) -> Any:
        random = key == "request_token" or (key == "outcome_id" and str(value).startswith("out_"))
        return "<random>" if random else value

    calls = [{**call, "parameters": [(k, _value(k, v)) for k, v in call["parameters"]]} for call in driver.calls]
    return _sha({"calls": calls, "response": {k: _value(k, v) for k, v in response.items()}})


# ── flag off ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", sorted(GOLDEN_OFF))
async def test_flag_off_is_byte_identical_and_reads_no_store(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    keyed = mode == "idempotent"
    # A record exists and would resolve: off, it is never looked at.
    store, driver = _install(monkeypatch, _body(), keyed=keyed, stored_match_direction=DIRECTION)
    response = await handle_outcomes(TENANT, _payload(GOLDEN_PAYLOAD, keyed=keyed))
    assert _transcript(response, driver) == GOLDEN_OFF[mode]
    assert store.reads == []
    assert driver.checks == []
    assert "scoring_context" not in response
    assert "scoring_context" not in driver.write["cypher"]
    assert not any(name.startswith("scoring_context") for name in driver.write["params"])


@pytest.mark.parametrize("keyed", [False, True])
def test_flag_off_writer_names_no_provenance_property(keyed: bool) -> None:
    spec = synthetic_loader().load_domain(TENANT)
    cypher, params = _build_outcome_write(
        spec, TENANT, outcome_id="outcome-1", **BARE, value=None, fingerprint={}, create_resulted_in=True, keyed=keyed
    )
    assert "scoring_context" not in cypher
    assert "stored_dimension_scores_present" not in cypher
    assert not set(_SCORING_CONTEXT_FIELDS) & set(params)


# ── resolved ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("keyed", [False, True])
async def test_recorded_scores_are_attached_to_an_outcome_that_carries_none(
    monkeypatch: pytest.MonkeyPatch, keyed: bool
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=keyed)
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=keyed))

    assert store.reads == [(TENANT, MATCH_ID)]
    assert response["status"] == "recorded"
    assert response["scoring_context"] == "recorded"
    params = driver.write["params"]
    assert decode_outcome_map(params["dimension_scores"]) == RECORDED_SCORES
    assert params["active_dimensions"] == sorted(RECORDED_SCORES)
    assert params["candidate_count"] == 2
    assert decode_outcome_map(params["dimension_weights"]) == RECORDED_WEIGHTS
    assert params["scoring_context_source"] == "ceg_recorded_match"
    assert params["scoring_context_weights_recorded"] is True
    assert params["scoring_context_candidate_rank"] == 2
    assert params["scoring_context_match_packet_id"] == ROW_PACKET_ID
    cypher = driver.write["cypher"]
    for name in _SCORING_CONTEXT_FIELDS:
        assert f"${name}" in cypher  # bound, in the CREATE map or the ON CREATE SET
    assert ROW_PACKET_ID not in cypher
    assert "ceg_recorded_match" not in cypher
    if keyed:
        assert "o.scoring_context_source AS stored_scoring_context_source" in cypher
        assert cypher.index("ON CREATE SET") < cypher.index("o.scoring_context_source = $scoring_context_source")
        assert cypher.index("o.scoring_context_source = $scoring_context_source") < cypher.index("WITH o, coalesce(")


async def test_the_record_replaces_caller_scores_and_keeps_the_callers_other_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _store, driver = _install(monkeypatch, _body(), keyed=False)
    claimed = {
        "dimension_scores": {"proximity": 1.0, "invented": 1.0},
        "active_dimensions": ["invented"],
        "candidate_count": 99,
        "dimension_weights": {"invented": 1.0},
        "gates_passed": ["docking_port"],
        "match_direction": DIRECTION,
        "was_selected": True,
    }
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=False, fingerprint=claimed))
    params = driver.write["params"]
    assert response["scoring_context"] == "recorded"
    assert decode_outcome_map(params["dimension_scores"]) == RECORDED_SCORES
    assert params["active_dimensions"] == sorted(RECORDED_SCORES)
    assert params["candidate_count"] == 2
    assert decode_outcome_map(params["dimension_weights"]) == RECORDED_WEIGHTS
    assert params["gates_passed"] == ["docking_port"]
    assert params["match_direction"] == DIRECTION
    assert params["was_selected"] is True
    assert claimed["candidate_count"] == 99  # the caller's map is not modified


@pytest.mark.parametrize(
    ("caller_weights", "stored"),
    [(None, {}), ({"proximity": 0.25}, {"proximity": 0.25})],
)
async def test_weights_the_match_did_not_record_are_not_taken(
    monkeypatch: pytest.MonkeyPatch, caller_weights: dict[str, float] | None, stored: dict[str, float]
) -> None:
    """Without an evaluation block ``weights_used`` is the request's weights, not the effective ones."""
    monkeypatch.setattr(settings, FLAG, True)
    _store, driver = _install(monkeypatch, _body(evaluation=False), keyed=False)
    fingerprint = {} if caller_weights is None else {"dimension_weights": caller_weights}
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=False, fingerprint=fingerprint))
    params = driver.write["params"]
    assert response["scoring_context"] == "recorded"
    assert decode_outcome_map(params["dimension_scores"]) == RECORDED_SCORES
    assert decode_outcome_map(params["dimension_weights"]) == stored
    assert params["scoring_context_weights_recorded"] is False
    assert params["scoring_context_source"] == "ceg_recorded_match"


async def test_a_record_without_dimension_scores_removes_the_callers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    body = _body()
    del body["candidates"][1]["dimension_scores"]
    _store, driver = _install(monkeypatch, body, keyed=False)
    fingerprint = {"dimension_scores": {"proximity": 1.0}}
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=False, fingerprint=fingerprint))
    params = driver.write["params"]
    assert response["scoring_context"] == "recorded"
    assert params["dimension_scores"] is None
    assert params["active_dimensions"] == sorted(RECORDED_WEIGHTS)
    assert params["scoring_context_candidate_rank"] == 2


# ── unresolved: today's behaviour ────────────────────────────────────────────────


def _same_write_as_flag_off(on: _Driver, off: _Driver) -> None:
    """The flag-on write is the flag-off write plus the provenance, and nothing else."""
    on_params = {k: v for k, v in on.write["params"].items() if k not in _SCORING_CONTEXT_FIELDS}
    off_params = dict(off.write["params"])
    for params in (on_params, off_params):
        params.pop("request_token", None)
        if str(params["outcome_id"]).startswith("out_"):
            params["outcome_id"] = "<random>"
    assert on_params == off_params


async def _unresolved(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, Any] | None, payload: dict[str, Any], *, keyed: bool = False
) -> tuple[dict[str, Any], _Driver, _Store]:
    """Run the payload flag off, then flag on against ``body``; the writes must agree."""
    monkeypatch.setattr(settings, FLAG, False)
    _unused, off = _install(monkeypatch, body, keyed=keyed)
    await handle_outcomes(TENANT, dict(payload))
    monkeypatch.setattr(settings, FLAG, True)
    store, on = _install(monkeypatch, body, keyed=keyed)
    response = await handle_outcomes(TENANT, dict(payload))
    _same_write_as_flag_off(on, off)
    params = on.write["params"]
    assert params["scoring_context_weights_recorded"] is None
    assert params["scoring_context_candidate_rank"] is None
    assert params["scoring_context_match_packet_id"] is None
    return response, on, store


CALLER_FINGERPRINT = {"dimension_scores": {"proximity": 0.1}, "candidate_count": 7, "match_direction": DIRECTION}


@pytest.mark.parametrize("keyed", [False, True])
@pytest.mark.parametrize(
    ("fingerprint", "source"),
    [(None, "none"), ({"candidate_count": 7}, "none"), (CALLER_FINGERPRINT, "caller")],
)
async def test_no_recorded_match_keeps_the_callers_fingerprint(
    monkeypatch: pytest.MonkeyPatch, keyed: bool, fingerprint: dict[str, Any] | None, source: str
) -> None:
    extra = {} if fingerprint is None else {"fingerprint": fingerprint}
    response, driver, store = await _unresolved(monkeypatch, None, _payload(BARE, keyed=keyed, **extra), keyed=keyed)
    assert store.reads == [(TENANT, MATCH_ID)]
    assert response["scoring_context"] == source
    assert driver.write["params"]["scoring_context_source"] == source


async def test_the_real_store_disabled_resolves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """No fake: the module singleton, with the store off, answers None and the outcome is written as before."""
    monkeypatch.setattr(ps_mod, "_PACKET_STORE_ENABLED", False)
    monkeypatch.setattr(settings, FLAG, True)
    driver = _Driver(keyed=False)
    init_dependencies(driver, synthetic_loader())  # type: ignore[arg-type]
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=False, fingerprint=CALLER_FINGERPRINT))
    params = driver.write["params"]
    assert response["scoring_context"] == "caller"
    assert decode_outcome_map(params["dimension_scores"]) == {"proximity": 0.1}
    assert params["candidate_count"] == 7


@pytest.mark.parametrize(
    "candidate_id",
    ["depot-404", "depot-5", 1],  # never served; served but gate-excluded; a number is not the string id
)
async def test_a_candidate_the_match_did_not_recommend_gets_no_context(
    monkeypatch: pytest.MonkeyPatch, candidate_id: Any
) -> None:
    payload = _payload(BARE, keyed=False, candidate_id=candidate_id, fingerprint=CALLER_FINGERPRINT)
    response, _driver, store = await _unresolved(monkeypatch, _body(), payload)
    assert len(store.reads) == 1
    assert response["scoring_context"] == "caller"


@pytest.mark.parametrize("direction", ["depot_to_window", None, 7])
async def test_a_recorded_direction_the_spec_does_not_declare_resolves_nothing(
    monkeypatch: pytest.MonkeyPatch, direction: Any
) -> None:
    response, _driver, _store = await _unresolved(monkeypatch, _body(direction=direction), _payload(BARE, keyed=False))
    assert response["scoring_context"] == "none"


async def test_a_caller_direction_that_contradicts_the_record_resolves_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _payload(BARE, keyed=False, fingerprint={"match_direction": "express_window_to_depot"})
    response, _driver, _store = await _unresolved(monkeypatch, _body(), payload)
    assert response["scoring_context"] == "none"


@pytest.mark.parametrize("binding_flag", [False, True])
async def test_spec_digest_guard_attaches_nothing_from_another_revision(
    monkeypatch: pytest.MonkeyPatch, binding_flag: bool
) -> None:
    """The outcome names the served revision; the match was recorded under another one."""
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", binding_flag)
    payload = _payload(BARE, keyed=False, evaluation_id=EVALUATION_ID, spec_digest=_served_digest())
    response, driver, store = await _unresolved(monkeypatch, _body(spec_digest=OTHER_DIGEST), payload)
    assert len(store.reads) == 1
    assert response["scoring_context"] == "none"
    assert driver.write["params"]["dimension_scores"] is None
    assert ("spec_digest" in driver.write["params"]) is binding_flag  # OUTCOME-BIND itself is unchanged


async def test_an_evaluation_id_that_is_not_the_recorded_one_attaches_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    payload = _payload(BARE, keyed=False, evaluation_id="e_" + "c" * 64, spec_digest=_served_digest())
    response, _driver, _store = await _unresolved(monkeypatch, _body(), payload)
    assert response["scoring_context"] == "none"


@pytest.mark.parametrize("binding_flag", [False, True])
async def test_a_binding_that_names_the_recorded_evaluation_resolves(
    monkeypatch: pytest.MonkeyPatch, binding_flag: bool
) -> None:
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", binding_flag)
    monkeypatch.setattr(settings, FLAG, True)
    _store, driver = _install(monkeypatch, _body(), keyed=False)
    payload = _payload(BARE, keyed=False, evaluation_id=EVALUATION_ID, spec_digest=_served_digest())
    response = await handle_outcomes(TENANT, payload)
    assert response["scoring_context"] == "recorded"
    assert decode_outcome_map(driver.write["params"]["dimension_scores"]) == RECORDED_SCORES


async def test_a_recorded_match_without_a_digest_is_not_guarded(monkeypatch: pytest.MonkeyPatch) -> None:
    """A match stored without evaluation coordinates has no digest to contradict the binding."""
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    _store, driver = _install(monkeypatch, _body(evaluation=False), keyed=False)
    payload = _payload(BARE, keyed=False, evaluation_id=EVALUATION_ID, spec_digest=_served_digest())
    response = await handle_outcomes(TENANT, payload)
    assert response["scoring_context"] == "recorded"
    assert driver.write["params"]["scoring_context_weights_recorded"] is False


# ── refusals read no store ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "fingerprint",
    [{"dimension_scores": {"proximity": "high"}}, {"dimension_scores": [0.4]}, {"was_selected": "yes"}, "not-a-map"],
)
async def test_a_fingerprint_the_writer_refuses_reads_no_store(
    monkeypatch: pytest.MonkeyPatch, fingerprint: Any
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=False)
    with pytest.raises(ValidationError, match="fingerprint"):
        await handle_outcomes(TENANT, _payload(BARE, keyed=False, fingerprint=fingerprint))
    assert store.reads == []
    assert driver.calls == []


async def test_a_failed_prior_recording_check_writes_and_reads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=True)
    driver.fail_check = True
    with pytest.raises(ExecutionError, match="prior recording"):
        await handle_outcomes(TENANT, _payload(BARE, keyed=True))
    assert store.reads == []
    assert [call for call in driver.calls if "RESULTED_IN" in call["cypher"]] == []


# ── replay ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("stored", "reply"),
    [
        ({"stored_scoring_context_source": "ceg_recorded_match", "stored_dimension_scores_present": True}, "recorded"),
        ({"stored_scoring_context_source": "caller", "stored_dimension_scores_present": True}, "caller"),
        ({"stored_scoring_context_source": "none", "stored_dimension_scores_present": False}, "none"),
        # Recorded before the flag: no source; stored scores can only be the caller's.
        ({"stored_scoring_context_source": None, "stored_dimension_scores_present": True}, "caller"),
        ({"stored_scoring_context_source": None, "stored_dimension_scores_present": False}, "none"),
    ],
)
async def test_a_keyed_replay_reads_no_store_and_reports_the_stored_source(
    monkeypatch: pytest.MonkeyPatch, stored: dict[str, Any], reply: str
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=True, created=False, recorded=True, **stored)
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=True))
    assert response["replayed"] is True
    assert store.reads == []
    assert store.outcomes == []
    assert response["scoring_context"] == reply
    (check,) = driver.checks
    assert dict(check["parameters"]) == {"outcome_id": "outcome-1"}
    assert "outcome-1" not in check["cypher"]
    assert "MATCH (o:DockingResult {outcome_id: $outcome_id})" in check["cypher"]
    # The check precedes the write, and is a read.
    assert driver.calls.index(check) < next(i for i, c in enumerate(driver.calls) if "RESULTED_IN" in c["cypher"])
    assert not any(word in check["cypher"] for word in ("MERGE", "CREATE", "SET", "DELETE"))


async def test_an_unkeyed_outcome_runs_no_prior_recording_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=False)
    await handle_outcomes(TENANT, _payload(BARE, keyed=False))
    assert driver.checks == []
    assert len(store.reads) == 1


async def test_outcome_idempotency_off_treats_an_outcome_id_as_unkeyed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", False)
    monkeypatch.setattr(settings, FLAG, True)
    store, driver = _install(monkeypatch, _body(), keyed=False)
    response = await handle_outcomes(TENANT, _payload(BARE, keyed=True))
    assert driver.checks == []
    assert len(store.reads) == 1
    assert response["scoring_context"] == "recorded"


# ── provenance properties ────────────────────────────────────────────────────────


def test_provenance_properties_are_reserved_outcome_fields() -> None:
    assert _SCORING_CONTEXT_FIELDS == (
        "scoring_context_source",
        "scoring_context_weights_recorded",
        "scoring_context_candidate_rank",
        "scoring_context_match_packet_id",
    )
    assert set(_SCORING_CONTEXT_FIELDS) <= _PREFERENCE_RESERVED_OUTCOME_FIELDS


# ── packet store linkage ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("flag", "body_present", "linked"),
    [
        (True, True, ROW_PACKET_ID),  # resolved: the row CEG stored
        (True, False, WIRE_PACKET_ID),  # nothing resolved: as before
        (False, True, WIRE_PACKET_ID),  # flag off: as before
    ],
)
async def test_record_outcome_receives_the_resolved_rows_packet_id(
    monkeypatch: pytest.MonkeyPatch, flag: bool, body_present: bool, linked: str
) -> None:
    monkeypatch.setattr(settings, "outcome_persistence_enabled", True)
    monkeypatch.setattr(settings, FLAG, flag)
    store, _driver = _install(monkeypatch, _body() if body_present else None, keyed=False)
    await handle_outcomes(TENANT, _payload(BARE, keyed=False, match_packet_id=WIRE_PACKET_ID))
    (recorded,) = store.outcomes
    assert recorded["match_packet_id"] == linked
    assert recorded["tenant"] == TENANT
    assert recorded["match_id"] == MATCH_ID


async def test_record_outcome_links_a_resolved_match_without_a_caller_packet_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "outcome_persistence_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    store, _driver = _install(monkeypatch, _body(), keyed=False)
    await handle_outcomes(TENANT, _payload(BARE, keyed=False))
    assert [call["match_packet_id"] for call in store.outcomes] == [ROW_PACKET_ID]


async def test_nothing_resolved_and_no_caller_packet_id_links_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outcome_persistence_enabled", True)
    monkeypatch.setattr(settings, FLAG, True)
    store, _driver = _install(monkeypatch, None, keyed=False)
    await handle_outcomes(TENANT, _payload(BARE, keyed=False))
    assert store.outcomes == []


# ── logging ──────────────────────────────────────────────────────────────────────


async def test_the_log_names_ids_and_a_reason_never_scores_or_the_candidate(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    caplog.set_level("INFO", logger="engine.handlers")
    _install(monkeypatch, _body(), keyed=True)
    await handle_outcomes(TENANT, _payload(BARE, keyed=True))
    _install(monkeypatch, _body(), keyed=False)
    await handle_outcomes(TENANT, _payload(BARE, keyed=False, candidate_id="depot-404"))
    text = "\n".join(record.getMessage() for record in caplog.records if "scoring context" in record.getMessage())
    assert "taken from the recorded match" in text
    assert "reason=candidate_not_recommended" in text
    assert "outcome_id=outcome-1" in text
    for private in ("depot-1", "depot-404", "proximity", "0.4", MATCH_ID):
        assert private not in text
