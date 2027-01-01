"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, match, evaluation-binding, ceg-domain-neutral-dogfood]
owner: engine-team
status: active
--- /L9_META ---

OUTCOME-BIND (VERIFY PREREG F4, for S5): ``outcomes`` requires a caller-supplied ``match_id``,
but the ``match`` response has no field of that name, and nothing ties an outcome to the
evaluation it came from.

Under ``outcome_evaluation_binding_enabled``:

* ``match`` adds ``match_id``, equal to its per-call ``query_id``;
* ``outcomes`` accepts ``evaluation_id`` and ``spec_digest`` (from GAP-4's ``evaluation``
  coordinates) as a pair and stores both on the outcome node. A ``spec_digest`` that is not the
  tenant's served revision is refused (``OutcomeEvaluationMismatchError``) before any write. No
  binding is ever invented: without the pair nothing is stored.

Off, both handlers are byte-identical to before. Goldens taken on main 925dff3, before the change,
pin every query, parameter map and response.

Fixtures: ``match`` on the S2R ``l9-org-r`` pack (read only); ``outcomes`` on the synthetic
``orbital-logistics`` pack, because ``l9-org-r`` declares no outcome node label.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_match, handle_outcomes, init_dependencies
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT, synthetic_loader

pytestmark = pytest.mark.unit

FLAG = "outcome_evaluation_binding_enabled"
MATCH_TENANT = "l9-org-r"
OUTCOME_TENANT = "orbital-logistics"
VOLATILE = ("query_id", "execution_time_ms")
EVALUATION_ID = "e_" + "a" * 64
OUTCOME = {
    "match_id": "q_0123456789ab",
    "candidate_id": "depot-1",
    "outcome": "success",
    "value": 0.5,
    "fingerprint": {"match_direction": "window_to_depot", "candidate_count": 2},
}

# sha256 of the canonical transcript (every query, parameter map, then the response), on main 925dff3.
GOLDEN_MATCH_OFF = "86ce309f6b6e82486c59e25d007f1e057ff6f17469e2743e162defc304f05f1d"
GOLDEN_OUTCOME_OFF = {
    "plain": "e230031dcd8058f9c15346b6b763dab382f1efafe706bcda2375cc62c475fe7c",
    "idempotent": "4109a1ecdee469d31cd0d7fa313c49f8829c9673e0633e9edc679c45ee904c7a",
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


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), default=repr).encode()).hexdigest()


def _scrub(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Random per-call values (a minted out_ id, the request token) replaced by a placeholder."""

    def _value(key: str, value: Any) -> Any:
        random = key == "request_token" or (key == "outcome_id" and str(value).startswith("out_"))
        return "<random>" if random else value

    return [{**call, "parameters": [(k, _value(k, v)) for k, v in call["parameters"]]} for call in calls]


# ── match ────────────────────────────────────────────────────────────────────────


async def _match(tmp_path: Path) -> tuple[dict[str, Any], _Recorder]:
    root = tmp_path / "packs"
    (root / MATCH_TENANT).mkdir(parents=True)
    shutil.copy(DESIGN_PACKS_ROOT / MATCH_TENANT / "spec.yaml", root / MATCH_TENANT / "spec.yaml")
    driver = _Recorder([{"candidate": {"intervention_id": "C0"}, "score": 0.25}])
    init_dependencies(driver, DomainPackLoader(str(root)))  # type: ignore[arg-type]
    request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "strategic_unblock", "top_n": 10}
    return await handle_match(MATCH_TENANT, request), driver


async def test_match_flag_off_is_byte_identical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    response, driver = await _match(tmp_path)
    assert "match_id" not in response
    stable = {k: v for k, v in response.items() if k not in VOLATILE}
    assert _sha({"calls": driver.calls, "response": stable}) == GOLDEN_MATCH_OFF


async def test_match_flag_on_names_its_match_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    response, _ = await _match(tmp_path)
    assert re.fullmatch(r"q_[0-9a-f]{12}", response["query_id"])
    assert response["match_id"] == response["query_id"]


# ── outcomes ────────────────────────────────────────────────────────────────────


def _outcome_driver(*, keyed: bool) -> _Recorder:
    row: dict[str, Any] = {"outcome_id": "out_x"}
    if keyed:
        row |= {"created": True, "stored_match_id": OUTCOME["match_id"], "stored_candidate_id": OUTCOME["candidate_id"]}
        row |= {
            "stored_outcome": "success",
            "stored_tenant": OUTCOME_TENANT,
            "stored_match_direction": "window_to_depot",
        }
    driver = _Recorder([row])
    init_dependencies(driver, synthetic_loader())  # type: ignore[arg-type]
    return driver


def _served_digest() -> str:
    _spec, revision = synthetic_loader().load_domain_revision(OUTCOME_TENANT)
    return f"sha256:{revision['sha256']}"


def _payload(*, keyed: bool, **extra: Any) -> dict[str, Any]:
    payload = {**OUTCOME, **extra}
    if keyed:
        payload["outcome_id"] = "outcome-1"
    return payload


async def _record(monkeypatch: pytest.MonkeyPatch, *, keyed: bool, **extra: Any) -> tuple[dict[str, Any], _Recorder]:
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    # Pin the neighbouring outcome flags off: their shipped defaults changed (founder
    # decisions 2026-12-31), and this file's golden transcripts isolate the binding flag.
    monkeypatch.setattr(settings, "outcome_fingerprint_from_recorded_match_enabled", False)
    monkeypatch.setattr(settings, "outcome_unattached_signal_enabled", False)
    monkeypatch.setattr(settings, "feedback_enabled", False)
    driver = _outcome_driver(keyed=keyed)
    response = await handle_outcomes(OUTCOME_TENANT, _payload(keyed=keyed, **extra))
    return response, driver


def _transcript(response: dict[str, Any], driver: _Recorder) -> str:
    scrubbed = (
        {**response, "outcome_id": "<random>"} if str(response.get("outcome_id")).startswith("out_") else response
    )
    return _sha({"calls": _scrub(driver.calls), "response": scrubbed})


@pytest.mark.parametrize("mode", ["plain", "idempotent"])
async def test_outcomes_flag_off_is_byte_identical(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, FLAG, False)
    keyed = mode == "idempotent"
    response, driver = await _record(monkeypatch, keyed=keyed)
    assert _transcript(response, driver) == GOLDEN_OUTCOME_OFF[mode]
    # Off, a supplied binding is ignored: nothing is stored or checked.
    ignored, ignored_driver = await _record(
        monkeypatch, keyed=keyed, evaluation_id=EVALUATION_ID, spec_digest="sha256:" + "0" * 64
    )
    assert _transcript(ignored, ignored_driver) == GOLDEN_OUTCOME_OFF[mode]


@pytest.mark.parametrize("mode", ["plain", "idempotent"])
async def test_outcomes_flag_on_stores_the_binding(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    digest = _served_digest()
    response, driver = await _record(
        monkeypatch, keyed=mode == "idempotent", evaluation_id=EVALUATION_ID, spec_digest=digest
    )
    assert response["status"] == "recorded"
    (write,) = [c for c in driver.calls if "outcome_id" in dict(c["parameters"]) and "evaluation_id" in c["cypher"]]
    params = dict(write["parameters"])
    assert params["evaluation_id"] == EVALUATION_ID
    assert params["spec_digest"] == digest
    assert "$evaluation_id" in write["cypher"]
    assert "$spec_digest" in write["cypher"]
    assert EVALUATION_ID not in write["cypher"]  # bound, never interpolated


@pytest.mark.parametrize("mode", ["plain", "idempotent"])
async def test_outcomes_flag_on_without_a_binding_invents_none(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    response, driver = await _record(monkeypatch, keyed=mode == "idempotent")
    assert _transcript(response, driver) == GOLDEN_OUTCOME_OFF[mode]


async def test_outcomes_refuse_a_spec_digest_that_is_not_served(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import OutcomeEvaluationMismatchError

    monkeypatch.setattr(settings, FLAG, True)
    driver = _outcome_driver(keyed=False)
    stale = "sha256:" + "0" * 64
    assert stale != _served_digest()
    _s5778_arg3 = _payload(keyed=False, evaluation_id=EVALUATION_ID, spec_digest=stale)
    with pytest.raises(OutcomeEvaluationMismatchError, match="served revision"):
        await handle_outcomes(OUTCOME_TENANT, _s5778_arg3)
    assert driver.calls == []


@pytest.mark.parametrize(
    "extra",
    [
        {"evaluation_id": EVALUATION_ID},
        {"spec_digest": "sha256:" + "0" * 64},
        {"evaluation_id": "not-an-evaluation", "spec_digest": "sha256:" + "0" * 64},
        {"evaluation_id": EVALUATION_ID, "spec_digest": "cf83c837"},
        {"evaluation_id": 7, "spec_digest": None},
    ],
)
async def test_outcomes_refuse_a_partial_or_malformed_binding(monkeypatch: pytest.MonkeyPatch, extra: dict) -> None:
    from engine.handlers import ValidationError

    monkeypatch.setattr(settings, FLAG, True)
    driver = _outcome_driver(keyed=False)
    _s5778_arg2 = _payload(keyed=False, **extra)
    with pytest.raises(ValidationError, match="evaluation"):
        await handle_outcomes(OUTCOME_TENANT, _s5778_arg2)
    assert driver.calls == []


def test_binding_fields_are_reserved_on_the_outcome_node() -> None:
    from engine.handlers import _PREFERENCE_RESERVED_OUTCOME_FIELDS

    assert {"evaluation_id", "spec_digest"} <= _PREFERENCE_RESERVED_OUTCOME_FIELDS


# ── keyed replay (Codex review on #700) ──────────────────────────────────────────


def _replay_driver(*, stored_binding: dict[str, Any]) -> _Recorder:
    row: dict[str, Any] = {"outcome_id": "outcome-1", "created": False}
    row |= {"stored_match_id": OUTCOME["match_id"], "stored_candidate_id": OUTCOME["candidate_id"]}
    row |= {"stored_outcome": "success", "stored_tenant": OUTCOME_TENANT, "stored_match_direction": "window_to_depot"}
    row |= {f"stored_{name}": value for name, value in stored_binding.items()}
    driver = _Recorder([row])
    init_dependencies(driver, synthetic_loader())  # type: ignore[arg-type]
    return driver


async def test_keyed_replay_with_the_stored_binding_is_a_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    digest = _served_digest()
    driver = _replay_driver(stored_binding={"evaluation_id": EVALUATION_ID, "spec_digest": digest})
    response = await handle_outcomes(
        OUTCOME_TENANT, _payload(keyed=True, evaluation_id=EVALUATION_ID, spec_digest=digest)
    )
    assert response["replayed"] is True
    (write,) = [call for call in driver.calls if "MERGE (o:" in call["cypher"]]
    assert "o.evaluation_id AS stored_evaluation_id" in write["cypher"]


@pytest.mark.parametrize(
    "stored",
    [
        {"evaluation_id": "e_" + "c" * 64},  # another evaluation
        {"evaluation_id": None, "spec_digest": None},  # first recorded without a binding
    ],
)
async def test_keyed_replay_cannot_change_or_add_a_binding(monkeypatch: pytest.MonkeyPatch, stored: dict) -> None:
    from engine.handlers import ValidationError

    monkeypatch.setattr(settings, FLAG, True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    digest = _served_digest()
    _replay_driver(stored_binding={"spec_digest": digest, **stored})
    _s5778_arg1 = _payload(keyed=True, evaluation_id=EVALUATION_ID, spec_digest=digest)
    with pytest.raises(ValidationError, match="different evaluation binding"):
        await handle_outcomes(OUTCOME_TENANT, _s5778_arg1)
