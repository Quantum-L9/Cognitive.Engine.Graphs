"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, match, ops-profile, feature-gates]
owner: engine-team
status: active
--- /L9_META ---

OPS-PROFILE on real Neo4j: the match intelligence profile in
``docs/runbooks/match-intelligence-profile.md``, enabled together.

* With every profile flag on, the engine boots, one sync reports the unlinked taxonomy edge and
  one ``handle_match`` returns every field the runbook documents.
* The documented dependencies hold: ``blocking_nodes`` appears only with the exclusion
  diagnostics on, and dimension evidence refs only with the consumer contract on.
* Rollback, every profile flag back at its default, returns a response byte-identical (but for
  the per-call ``query_id`` and ``execution_time_ms``) to a run that never enabled it.
* OUTCOME-BIND (#10): ``match`` names its ``match_id``, and an ``outcomes`` call carrying that
  response's ``evaluation_id`` / ``spec_digest`` stores the binding on the outcome node; a stale
  digest is refused and writes nothing.
* OUTCOME-UNATTACHED (#11): that outcome attaches to T1 by its declared id, so it carries no
  ``outcome_not_attached`` signal.
* CONTRACT-ENVELOPE: a contract-form request's response carries ``contract_version``, ``domain``,
  ``domain_spec_version`` and ``model_version``; a legacy-form request's response is unchanged.
* Withdrawal pair (``relationship_withdrawal_enabled`` + ``withdrawn_edges_excluded_enabled``): a
  withdrawn relationship-evidence edge is marked, never deleted, and stops admitting its candidate.
* Conflicting evidence (``match_consumer_conflicting_evidence_enabled``): with no stored conflict,
  each ranked row carries ``conflicting_evidence: []`` and each feature contribution ``contested:
  false``; the gate-excluded diagnostic row is not annotated.

Fixture: the neutral synthetic pack ``tests/fixtures/match_profile/match-profile`` (not l9-org,
l9-org-r or plasticos). T1 is ranked with both dimensions known, T2 needs an approval not yet
granted (excluded, blocked by A1), T3 has no declared effort (half its weight unknown, abstains).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

pytestmark = pytest.mark.integration

TENANT = "match-profile"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "match_profile" / TENANT
REQUEST = {"query": {"goal_id": "G1"}, "match_direction": "ready_work", "top_n": 10}
VOLATILE = ("query_id", "execution_time_ms")
ENVELOPE_KEYS = ("contract_version", "domain", "domain_spec_version", "model_version")


def _contract_request() -> dict[str, Any]:
    """The same match, sent in contract form (admitted as ``MatchRequest``)."""
    return {
        "contract_version": "1.0.0-draft",
        "domain": TENANT,
        "query_id": "profile-envelope-1",
        "direction": "ready_work",
        "query_entity_ref": "match-profile.request:1",
        "query": {"facts": dict(REQUEST["query"]), "evidence_summary": [], "governed_filters": {}},
        "top_n": REQUEST["top_n"],
        "projection_version": "1.0.0",
        "policy_ref": {"id": "match-profile.match-policy", "version": "1.0.0"},
    }


# The profile, in the runbook's enable order: each flag the runbook lists, set to "on".
PROFILE: dict[str, bool] = {
    "match_evaluation_coordinates_enabled": True,
    "match_knownness_coverage_enabled": True,
    "match_knownness_abstain_enabled": True,
    "match_edge_evidence_refs_enabled": True,
    "match_dimension_evidence_edges_enabled": True,
    "match_gate_exclusion_diagnostics_enabled": True,
    "match_gate_blocking_nodes_enabled": True,
    "match_explanation_catalog_enabled": True,
    "sync_taxonomy_unlinked_report_enabled": True,
    "outcome_evaluation_binding_enabled": True,
    "outcome_unattached_signal_enabled": True,
    # CONTRACT-ENVELOPE: adds the envelope only to a contract-form request.
    "match_response_contract_envelope_enabled": True,
    # Withdrawal pair: the contract that marks edges, and the readers that skip them.
    "relationship_withdrawal_enabled": True,
    "withdrawn_edges_excluded_enabled": True,
    # Conflict carrier projection: reads the stored markers onto each ranked row.
    "match_consumer_conflicting_evidence_enabled": True,
}
# Prerequisites the runbook names, which ship on.
PREREQUISITES = (
    "match_consumer_contract_enabled",
    "match_dimension_projection",
    "dimension_knownness_projection_enabled",
)


def _edge(source: str, target: str, ref: str) -> dict[str, Any]:
    return {"from_id": source, "to_id": target, "evidence_ref": ref, "source_ref": "synthetic:ops-profile",
            "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}  # fmt: skip


BATCHES: list[tuple[str, list[dict[str, Any]]]] = [
    ("goals", [{"goal_id": "G1"}]),
    ("approvals", [{"approval_id": "A1", "granted": False}]),
    ("resources", [{"resource_id": "R1"}]),
    ("categories", [{"category_id": "K1"}]),
    (
        "tasks",
        [
            {"task_id": "T1", "category_id": "K1", "effort": 20.0, "record_evidence_ref": "synthetic:task:T1"},
            {"task_id": "T2", "category_id": "K1", "effort": 10.0},
            {"task_id": "T3", "category_id": "K-missing"},  # its category was never synced
        ],
    ),
    ("serves", [_edge(t, "G1", f"synthetic:serves:{t}") for t in ("T1", "T2", "T3")]),
    ("needs-approval", [_edge("T2", "A1", "synthetic:needs-approval:T2")]),
    ("uses", [_edge("T1", "R1", "synthetic:uses:T1")]),
]


@asynccontextmanager
async def _engine(
    flags: dict[str, bool], neo4j: dict[str, str], driver: Any, root: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    """A fresh database and an engine booted with ``flags``, the fixture synced; yields the task sync response."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import Settings, settings
    from engine.handlers import handle_sync
    from engine.state import get_state

    Settings(**flags)  # the flags validate together
    shutil.copytree(FIXTURE, root / TENANT)
    await driver.execute_query(cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system")
    for name, value in {
        "neo4j_uri": neo4j["uri"],
        "neo4j_username": neo4j["user"],
        "neo4j_password": neo4j["password"],
        "domains_root": root,
        "gds_enabled": False,
        "init_schema_at_boot_enabled": True,
        **flags,
    }.items():
        monkeypatch.setattr(settings, name, value)
    for name in PREREQUISITES:
        assert getattr(settings, name) is True, name
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        responses = {}
        for entity_type, batch in BATCHES:
            responses[entity_type] = await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})
            assert responses[entity_type]["status"] == "success", responses[entity_type]
        yield responses["tasks"]
    finally:
        await lifecycle.shutdown()
        get_state().reset()


def _defaults() -> dict[str, bool]:
    from engine.config.settings import Settings

    return {name: Settings.model_fields[name].default for name in PROFILE}


@pytest_asyncio.fixture
async def booted(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    """The engine booted with every profile flag on."""
    async with _engine(PROFILE, neo4j_container, graph_driver, tmp_path, monkeypatch) as tasks:
        yield tasks


@pytest_asyncio.fixture
async def booted_at_defaults(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    """An independent engine booted with every profile flag at its default: the profile never enabled."""
    async with _engine(_defaults(), neo4j_container, graph_driver, tmp_path, monkeypatch) as tasks:
        yield tasks


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return json.loads(json.dumps(await handle_match(TENANT, json.loads(json.dumps(REQUEST)))))


async def _contract_match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return json.loads(json.dumps(await handle_match(TENANT, json.loads(json.dumps(_contract_request())))))


def _stable(response: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in response.items() if k not in VOLATILE}


def _by_id(response: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["candidate"]["task_id"]: row for row in response["candidates"]}


async def test_the_whole_profile_returns_every_documented_field(booted: dict[str, Any]) -> None:
    # Sync taxonomy probe: the edge to the never-synced category is reported, not silently lost.
    assert booted["taxonomy_unlinked"] == {"IN_CATEGORY": 1}

    response = await _match()
    # Evaluation coordinates.
    assert set(response["evaluation"]) == {"served_revision", "spec_digest", "evaluation_id"}
    assert response["scoring_meta"]["weights_used"] == {"resource_use": 0.5, "effort_efficiency": 0.5}
    rows = _by_id(response)
    assert list(rows) == ["T1", "T3", "T2"]  # ranked, then abstained, then gate-excluded

    t1 = rows["T1"]
    assert (t1["eligible"], t1["rank"], t1["known_weight_fraction"]) == (True, 1, 1.0)
    assert (t1["evidence_refs"], t1["evidence_refs_dropped"]) == (["synthetic:serves:T1"], 0)  # row level
    contributions = {c["feature_id"]: c for c in t1["feature_contributions"]}
    assert list(contributions) == sorted(contributions)  # the catalog's deterministic_feature_id order
    assert contributions["resource_use"]["evidence_refs"] == ["synthetic:uses:T1"]  # by path
    assert contributions["effort_efficiency"]["evidence_refs"] == ["synthetic:task:T1"]  # by property
    assert t1["recommended_actions"] == []
    # Conflict carrier: nothing stored a conflict, so the row names none and no contribution is contested.
    assert t1["conflicting_evidence"] == []
    assert {c["feature_id"]: c["contested"] for c in t1["feature_contributions"]} == {
        "resource_use": False,
        "effort_efficiency": False,
    }

    t3 = rows["T3"]  # half its score weight is unknown, above the 0.4 bound
    assert (t3["eligible"], t3["rank"], t3["abstained"]) == (False, None, "insufficient_evidence")
    assert t3["known_weight_fraction"] == 0.5
    assert t3["conflicting_evidence"] == []
    assert [a["action_id"] for a in t3["recommended_actions"]] == ["do_not_rank"]

    t2 = rows["T2"]  # the exclusion diagnostic row, with the node that blocked it
    (failed,) = t2["failed_gates"]
    assert failed["gate_id"] == "approvals_granted"
    assert failed["blocking_nodes"] == [{"node_id": "A1", "label": "Approval", "edge_type": "NEEDS_APPROVAL"}]
    assert failed["blocking_nodes_truncated"] is False
    # A diagnostic row is never scored, so every active dimension is missing evidence on it.
    assert t2["missing_evidence"] == ["resource_use", "effort_efficiency"]
    assert "conflicting_evidence" not in t2  # diagnostic rows are appended, never annotated
    assert [a["action_id"] for a in t2["recommended_actions"]] == ["supply_evidence", "clear_gate", "do_not_rank"]
    assert t2["recommended_actions"][1]["message"] == "Clear the failed gate, or choose another task."
    assert response["total_candidates"] == 1


async def test_blocking_nodes_need_the_exclusion_diagnostics(
    booted: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_gate_exclusion_diagnostics_enabled", False)
    rows = _by_id(await _match())
    assert "T2" not in rows  # no diagnostic row, so nowhere for blocking_nodes to appear


async def test_dimension_refs_need_the_consumer_contract(
    booted: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_consumer_contract_enabled", False)
    t1 = _by_id(await _match())["T1"]
    assert "feature_contributions" not in t1


async def test_a_contract_form_response_carries_the_envelope(booted: dict[str, Any]) -> None:
    from engine import __version__

    response = await _contract_match()
    assert {name: response[name] for name in ENVELOPE_KEYS} == {
        "contract_version": "1.0.0-draft",
        "domain": TENANT,
        "domain_spec_version": "0.1.0-proposed",
        "model_version": f"ceg-{__version__}",
    }
    # A legacy-form request's response is unchanged by the envelope flag.
    assert not set(ENVELOPE_KEYS) & set(await _match())


async def test_a_withdrawn_edge_stops_admitting_its_candidate(booted: dict[str, Any], graph_driver: Any) -> None:
    from engine.handlers import handle_sync

    assert "T1" in _by_id(await _match())  # T1 is admitted through its SERVES edge

    ack = await handle_sync(
        TENANT,
        {
            "entity_type": "serves",
            "batch": [
                {
                    "relationship_type": "SERVES",
                    "evidence_ref": "synthetic:serves:T1",
                    "from_id": "T1",
                    "to_id": "G1",
                    "evidence_version": 1,
                    "op": "withdraw",
                    "reason": "source_invalidated",
                }
            ],
        },
    )
    assert ack["status"] == "success", ack
    assert ack["relationship_rows"][0]["outcome"] == "withdrawn"

    [edge] = await graph_driver.execute_query(
        cypher="MATCH (:Task)-[r:SERVES {evidence_ref: $ref}]->(:Goal) RETURN r._withdrawn AS withdrawn",
        parameters={"ref": "synthetic:serves:T1"},
        database=TENANT,
    )
    assert edge["withdrawn"] is True

    # The withdrawn edge admits nothing: T1's required SERVES step and its gate both skip it.
    assert "T1" not in _by_id(await _match())


async def test_rollback_is_byte_identical_to_a_run_that_never_enabled_it(
    booted_at_defaults: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    # Baseline from an engine booted with the profile off, before anything enabled it.
    never_enabled = _stable(await _match())
    for name, value in PROFILE.items():
        monkeypatch.setattr(settings, name, value)
    profile_on = _stable(await _match())
    assert profile_on != never_enabled
    for name, value in _defaults().items():  # rollback: every flag back at its default
        monkeypatch.setattr(settings, name, value)
    rolled_back = _stable(await _match())
    assert json.dumps(rolled_back, sort_keys=True) == json.dumps(never_enabled, sort_keys=True)
    assert "evaluation" not in rolled_back
    for row in rolled_back["candidates"]:
        for key in (
            "evidence_refs",
            "known_weight_fraction",
            "abstained",
            "recommended_actions",
            "conflicting_evidence",
        ):
            assert key not in row, (key, row["candidate"])
        for contribution in row.get("feature_contributions") or []:
            assert "contested" not in contribution, (contribution, row["candidate"])
    assert "match_id" not in rolled_back
    assert not set(ENVELOPE_KEYS) & set(rolled_back)


async def test_an_outcome_binds_to_the_match_evaluation(booted: dict[str, Any], graph_driver: Any) -> None:
    from engine.handlers import OutcomeEvaluationMismatchError, handle_outcomes

    response = await _match()
    assert response["match_id"] == response["query_id"]
    evaluation = response["evaluation"]
    outcome = {"match_id": response["match_id"], "candidate_id": "T1", "outcome": "success"}

    with pytest.raises(OutcomeEvaluationMismatchError):  # a stale digest writes nothing
        await handle_outcomes(
            TENANT, {**outcome, "evaluation_id": evaluation["evaluation_id"], "spec_digest": "sha256:" + "0" * 64}
        )
    recorded = await handle_outcomes(
        TENANT, {**outcome, "evaluation_id": evaluation["evaluation_id"], "spec_digest": evaluation["spec_digest"]}
    )
    assert recorded["status"] == "recorded"
    assert "outcome_not_attached" not in recorded  # #11: attached to T1 by its declared id
    rows = await graph_driver.execute_query(
        cypher="MATCH (o:TaskOutcome) RETURN o.outcome_id AS outcome_id, o.match_id AS match_id, "
        "o.evaluation_id AS evaluation_id, o.spec_digest AS spec_digest",
        parameters={},
        database=TENANT,
    )
    assert [dict(row) for row in rows] == [
        {
            "outcome_id": recorded["outcome_id"],
            "match_id": response["match_id"],
            "evaluation_id": evaluation["evaluation_id"],
            "spec_digest": evaluation["spec_digest"],
        }
    ]
