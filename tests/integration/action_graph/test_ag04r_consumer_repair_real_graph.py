"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, consumer-contract, ag-04r]
owner: engine-team
status: active
--- /L9_META ---

AG-04R consumer-field repair witnesses on a real Neo4j.

The lane repairs AG-04's GAP-1 (knownness -> missing evidence) and GAP-5 (weighted
contribution) behind flags that default off. R1 pins the flags-off output byte for byte
against rows recorded from the base engine (``84bd422d``) for the same scenario
(``golden/ag04r_flags_off_rows.json``); R2 and R4 show each repair with its flag on.
The AG-04 characterization tests (``test_gap_1_*``, ``test_audit_ag04_contribution.py``)
keep running with the flags at their defaults and still hold.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import settings
from tests.fixtures.action_graph.producer import DIRECTION, DOMAIN_ID, abstain, expected_score, offer, utility

DOMAIN_TENANT = DOMAIN_ID

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

GOLDEN = Path(__file__).resolve().parent / "golden" / "ag04r_flags_off_rows.json"
KNOWNNESS_FLAG = "match_consumer_knownness_missing_evidence_enabled"
WEIGHTED_FLAG = "match_consumer_weighted_contribution_enabled"
AG04R_FLAGS = (KNOWNNESS_FLAG, WEIGHTED_FLAG)


def _request(context_id: str, account_id: str, top_n: int = 20, weights: dict[str, float] | None = None) -> Any:
    payload: dict[str, Any] = {
        "query": {"context_id": context_id, "account_id": account_id},
        "match_direction": DIRECTION,
        "top_n": top_n,
    }
    if weights is not None:
        payload["weights"] = weights
    return payload


# The R1 scenario: the AG-SLICE-1 fixture with known, abstaining, terms-gated, unavailable,
# unknown-operand, other-target and other-context actions, matched three ways.
REQUESTS: dict[str, dict[str, Any]] = {
    "default": _request("ctx-1", "acc-1"),
    "weight-0.5": _request("ctx-1", "acc-1", weights={"w_utility": 0.5}),
    "top_n-2": _request("ctx-1", "acc-1", top_n=2),
}


async def build_scenario(world: Any) -> None:
    await world.sync("accounts", [{"account_id": "acc-1"}, {"account_id": "acc-2"}])
    await world.sync(
        "commercial-contexts",
        [{"context_id": "ctx-1", "value_at_stake": 600.0}, {"context_id": "ctx-2", "value_at_stake": 900.0}],
    )
    await world.sync(
        "actions",
        [
            offer("acc-1", "ctx-1", dp=0.4, cost=40.0),
            offer("acc-1", "ctx-1", dp=0.4, cost=40.0, kind="call"),
            offer("acc-1", "ctx-1", dp=0.2, cost=0.0, downside=5.0),
            abstain("acc-1", "ctx-1"),
            offer("acc-1", "ctx-1", dp=0.3, cost=0.0, requires_terms=True, terms_confirmed=True),
            offer("acc-1", "ctx-1", dp=0.9, cost=0.0, available=False),
            offer("acc-1", "ctx-1", dp=0.5, cost=None),
            offer("acc-2", "ctx-1", dp=0.9, cost=0.0),
            offer("acc-1", "ctx-2", dp=0.5, cost=0.0),
        ],
    )


def canonical_rows(response: dict[str, Any]) -> str:
    """The response rows as one canonical JSON text (sorted keys, no whitespace)."""
    return json.dumps(response["candidates"], sort_keys=True, separators=(",", ":"))


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["candidate"]["action_id"] for row in rows]


def _unknown_utility_reaches_the_response(raw: dict[str, Any]) -> None:
    """Variant (AG-04 GAP-1's): optional context step, no EXISTS gate, no arbitration."""
    raw["traversal"]["steps"][0]["required"] = False
    raw["gates"] = [g for g in raw["gates"] if g["name"] != "correct_context"]
    raw["decision_arbitration"] = {"enabled": False}


# ── R1: flags off is byte-identical to the base engine ─────────────────────────


async def test_r1_flags_off_rows_are_byte_identical_to_the_base_revision(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in AG04R_FLAGS:
        monkeypatch.setattr(settings, name, False)
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert golden["base_revision"] == "84bd422d45d01b86fc92034ccacf92307a766346"
    await build_scenario(world)
    for label, payload in REQUESTS.items():
        response = await world.match_payload(payload, label=f"R1 {label}")
        assert canonical_rows(response) == golden["rows"][label], label


# ── R2: GAP-1, a known-unknown dimension is missing evidence ───────────────────


async def test_r2_flag_on_an_unknown_dimension_is_missing_evidence_not_a_contribution(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, KNOWNNESS_FLAG, True)
    world.serve(mutate_a=_unknown_utility_reaches_the_response)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 100.0}])
    known = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    cost_missing = offer("acc-1", "ctx-1", dp=0.5, cost=None)
    await world.sync("actions", [known, cost_missing])

    rows = await world.match("ctx-1", "acc-1", label="R2 GAP-1 flag on")
    by_id = {row["candidate"]["action_id"]: row for row in rows}
    unknown = by_id[cost_missing["action_id"]]
    assert unknown["dimension_known"] == {"expected_utility": False}
    assert unknown["feature_contributions"] == []
    assert unknown["missing_evidence"] == ["expected_utility"]
    # The known row is unchanged: one contribution at the oracle value, nothing missing.
    present = by_id[known["action_id"]]
    assert present["dimension_known"] == {"expected_utility": True}
    assert [(c["feature_id"], c["contribution"]) for c in present["feature_contributions"]] == [
        ("expected_utility", pytest.approx(expected_score(utility(0.5, 100.0, 0.0, 0.0))))
    ]
    assert present["missing_evidence"] == []
    # Ranking is untouched by the consumer fields.
    assert _ids(rows) == [known["action_id"], cost_missing["action_id"]]
    assert [row["rank"] for row in rows] == [1, 2]


async def test_r2_flag_off_keeps_the_gap_1_characterization(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, KNOWNNESS_FLAG, False)
    world.serve(mutate_a=_unknown_utility_reaches_the_response)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 100.0}])
    cost_missing = offer("acc-1", "ctx-1", dp=0.5, cost=None)
    await world.sync("actions", [cost_missing])
    (row,) = await world.match("ctx-1", "acc-1", label="R2 GAP-1 flag off")
    assert row["dimension_known"] == {"expected_utility": False}
    assert row["missing_evidence"] == []
    assert [(c["feature_id"], c["contribution"]) for c in row["feature_contributions"]] == [("expected_utility", 0.0)]


# ── R4: GAP-5, contributions are weighted and sum to the score ─────────────────


async def test_r4_flag_on_contribution_is_weighted_and_sums_to_the_score(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, WEIGHTED_FLAG, True)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 400.0}])
    await world.sync(
        "actions",
        [
            offer("acc-1", "ctx-1", dp=0.25, cost=30.0, downside=20.0),
            offer("acc-1", "ctx-1", dp=0.6, cost=10.0),
            abstain("acc-1", "ctx-1"),
        ],
    )
    for weight in (0.5, 0.8, 1.0):
        response = await world.match_payload(
            _request("ctx-1", "acc-1", weights={"w_utility": weight}), label=f"R4 weight {weight}"
        )
        rows = response["candidates"]
        assert len(rows) == 3
        for row in rows:
            raw = row["dimension_scores"]["expected_utility"]
            (contribution,) = row["feature_contributions"]
            assert contribution["contribution"] == pytest.approx(weight * raw)
            assert sum(c["contribution"] for c in row["feature_contributions"]) == pytest.approx(row["score"])
        if weight == 0.5:
            auditor = next(row for row in rows if row["dimension_scores"]["expected_utility"] == pytest.approx(0.525))
            assert auditor["dimension_scores"] == {"expected_utility": pytest.approx(0.525)}
            assert auditor["score"] == pytest.approx(0.2625)
            assert auditor["feature_contributions"][0]["contribution"] == pytest.approx(0.2625)


async def test_r4_flags_on_together_known_contributions_still_sum_to_the_score(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GAP-1 and GAP-5 together: an unknown dimension adds nothing and is listed missing."""
    monkeypatch.setattr(settings, KNOWNNESS_FLAG, True)
    monkeypatch.setattr(settings, WEIGHTED_FLAG, True)
    world.serve(mutate_a=_unknown_utility_reaches_the_response)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 100.0}])
    await world.sync("actions", [offer("acc-1", "ctx-1", dp=0.5, cost=0.0), offer("acc-1", "ctx-1", dp=0.5, cost=None)])
    response = await world.match_payload(_request("ctx-1", "acc-1", weights={"w_utility": 0.5}), label="R4 + R2")
    for row in response["candidates"]:
        assert sum(c["contribution"] for c in row["feature_contributions"]) == pytest.approx(row["score"])
        if row["dimension_known"]["expected_utility"] is False:
            assert row["missing_evidence"] == ["expected_utility"]
            assert row["feature_contributions"] == []


# ── R8: GAP-2, evidence references from the declared candidate property ───────

EVIDENCE_FLAG = "match_consumer_evidence_refs_enabled"


def _evidence_property_declared(raw: dict[str, Any]) -> None:
    """Variant: Action carries ``evidence_ref`` and the catalog names it (in-memory; the committed fixture is unchanged)."""
    action = next(node for node in raw["ontology"]["nodes"] if node["label"] == "Action")
    action["properties"].append({"name": "evidence_ref", "type": "string"})
    raw["feature_catalog"][0]["evidence_ref_property"] = "evidence_ref"


def _with_evidence(row: dict[str, Any], ref: str | None) -> dict[str, Any]:
    return row if ref is None else {**row, "evidence_ref": ref}


async def test_r8_flag_on_valid_invalid_and_missing_references(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, EVIDENCE_FLAG, True)
    world.serve(mutate_a=_evidence_property_declared)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 100.0}])
    valid = offer("acc-1", "ctx-1", dp=0.9, cost=0.0)
    invalid = offer("acc-1", "ctx-1", dp=0.6, cost=0.0)
    missing = offer("acc-1", "ctx-1", dp=0.3, cost=0.0)
    await world.sync(
        "actions",
        [
            _with_evidence(valid, "evidence:uplift-model-7"),
            _with_evidence(invalid, "uplift model 7"),
            _with_evidence(missing, None),
        ],
    )
    stored = await world.read("MATCH (a:Action) RETURN a.action_id AS id, a.evidence_ref AS ref")
    assert {r["id"]: r["ref"] for r in stored} == {
        valid["action_id"]: "evidence:uplift-model-7",
        invalid["action_id"]: "uplift model 7",
        missing["action_id"]: None,
    }

    rows = await world.match("ctx-1", "acc-1", label="R8 GAP-2 flag on")
    assert _ids(rows) == [valid["action_id"], invalid["action_id"], missing["action_id"]]  # ranking untouched
    by_id = {row["candidate"]["action_id"]: row for row in rows}
    assert by_id[valid["action_id"]]["feature_contributions"][0]["evidence_refs"] == ["evidence:uplift-model-7"]
    assert by_id[valid["action_id"]]["missing_evidence"] == []
    for unsupported in (invalid, missing):
        row = by_id[unsupported["action_id"]]
        assert row["feature_contributions"][0]["evidence_refs"] == []  # never emitted as valid evidence
        assert row["missing_evidence"] == ["expected_utility"]  # the catalog requires evidence


async def test_r8_flag_off_or_property_absent_keeps_empty_references(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 100.0}])
    action = offer("acc-1", "ctx-1", dp=0.9, cost=0.0)

    # Flag on, but the committed fixture declares no evidence property.
    monkeypatch.setattr(settings, EVIDENCE_FLAG, True)
    await world.sync("actions", [action])
    (row,) = await world.match("ctx-1", "acc-1", label="R8 property absent")
    assert row["feature_contributions"][0]["evidence_refs"] == []
    assert row["missing_evidence"] == []

    # Property declared and stored, flag off.
    monkeypatch.setattr(settings, EVIDENCE_FLAG, False)
    world.serve(mutate_a=_evidence_property_declared)
    await world.sync("actions", [_with_evidence(action, "evidence:uplift-model-7")])
    (row,) = await world.match("ctx-1", "acc-1", label="R8 flag off")
    assert row["candidate"]["evidence_ref"] == "evidence:uplift-model-7"
    assert row["feature_contributions"][0]["evidence_refs"] == []
    assert row["missing_evidence"] == []


def _soft_utility_constraint(raw: dict[str, Any]) -> None:
    """Variant: a soft arbitration constraint halves any score whose utility is below 0.6."""
    raw["decision_arbitration"] = {
        "enabled": True,
        "constraints": [{"dimension": "expected_utility", "threshold": 0.6, "hard": False, "penalty": 0.5}],
    }


async def test_r4_flag_on_contributions_follow_a_soft_arbitration_penalty(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review (CodeRabbit): a penalty changes score after the weighted sum; contributions follow it."""
    monkeypatch.setattr(settings, WEIGHTED_FLAG, True)
    world.serve(mutate_a=_soft_utility_constraint)
    await world.sync("accounts", [{"account_id": "acc-1"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 400.0}])
    above = offer("acc-1", "ctx-1", dp=0.6, cost=0.0)  # utility (1000 + 240) / 2000 = 0.62
    below = offer("acc-1", "ctx-1", dp=0.25, cost=30.0, downside=20.0)  # utility 0.525, penalised
    await world.sync("actions", [above, below])
    response = await world.match_payload(_request("ctx-1", "acc-1", weights={"w_utility": 0.8}), label="R4 soft")
    by_id = {row["candidate"]["action_id"]: row for row in response["candidates"]}
    unpenalised, penalised = by_id[above["action_id"]], by_id[below["action_id"]]
    assert unpenalised["score"] == pytest.approx(0.8 * 0.62)
    assert unpenalised["feature_contributions"][0]["contribution"] == pytest.approx(0.8 * 0.62)
    assert penalised["dimension_scores"] == {"expected_utility": pytest.approx(0.525)}
    assert penalised["score"] == pytest.approx(0.8 * 0.525 * 0.5)
    for row in (unpenalised, penalised):
        assert sum(c["contribution"] for c in row["feature_contributions"]) == pytest.approx(row["score"])


# ── R3: GAP-3, gate-excluded candidates reported as ineligible rows ───────────

EXCLUSION_FLAG = "match_gate_exclusion_diagnostics_enabled"
EXCLUSION_LIMIT = "match_gate_exclusion_diagnostics_limit"


async def _exclusion_scenario(world: Any, namespace: str | None = None) -> dict[str, dict[str, Any]]:
    await world.sync("accounts", [{"account_id": "acc-1"}, {"account_id": "acc-2"}])
    await world.sync("commercial-contexts", [{"context_id": "ctx-1", "value_at_stake": 1000.0}])
    actions = {
        "kept-high": offer("acc-1", "ctx-1", dp=0.3, cost=0.0, namespace=namespace),
        "kept-low": offer("acc-1", "ctx-1", dp=0.1, cost=0.0, namespace=namespace),
        # Decoys: each would outrank every kept action if a gate did not exclude it.
        "unavailable": offer("acc-1", "ctx-1", dp=1.0, cost=0.0, available=False, namespace=namespace),
        "other-account": offer("acc-2", "ctx-1", dp=0.95, cost=0.0, namespace=namespace),
        "unconfirmed-terms": offer(
            "acc-1", "ctx-1", dp=0.9, cost=0.0, requires_terms=True, terms_confirmed=False, namespace=namespace
        ),
        # Passes every gate; removed by the hard knownness arbitration, not by a gate.
        "unknown-utility": offer("acc-1", "ctx-1", dp=0.8, cost=None, namespace=namespace),
    }
    await world.sync("actions", list(actions.values()))
    return actions


EXPECTED_FAILURES = {
    "unavailable": [("available", "boolean gate 'available' not satisfied")],
    "other-account": [
        ("correct_target", "traversal gate 'correct_target' not satisfied"),
        ("target_property", "boolean gate 'target_property' not satisfied"),
    ],
    "unconfirmed-terms": [("terms_eligibility", "composite gate 'terms_eligibility' not satisfied")],
}


async def test_r3_flag_on_reports_gate_excluded_decoys_after_unchanged_ranked_rows(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = await _exclusion_scenario(world)
    monkeypatch.setattr(settings, EXCLUSION_FLAG, False)
    off = await world.match_payload(_request("ctx-1", "acc-1"), label="R3 flag off")
    monkeypatch.setattr(settings, EXCLUSION_FLAG, True)
    on = await world.match_payload(_request("ctx-1", "acc-1"), label="R3 flag on")

    ranked = [row for row in on["candidates"] if row["eligible"]]
    excluded = on["candidates"][len(ranked) :]
    # Ranked rows: same membership, order, rank and score as with the flag off; first in the list.
    assert json.dumps(ranked, sort_keys=True) == json.dumps(off["candidates"], sort_keys=True)
    assert _ids(ranked) == [actions["kept-high"]["action_id"], actions["kept-low"]["action_id"]]
    assert [row["rank"] for row in ranked] == [1, 2]
    assert on["total_candidates"] == off["total_candidates"] == 2
    # Excluded rows: after every ranked row, ineligible, unranked, unscored, with their failed gates.
    assert all(row["eligible"] is False and row["rank"] is None and row["score"] is None for row in excluded)
    by_id = {row["candidate"]["action_id"]: row for row in excluded}
    expected_ids = {actions[name]["action_id"]: name for name in EXPECTED_FAILURES}
    assert set(by_id) == set(expected_ids)
    assert actions["unknown-utility"]["action_id"] not in {r["candidate"]["action_id"] for r in on["candidates"]}
    for action_id, name in expected_ids.items():
        row = by_id[action_id]
        assert [(g["gate_id"], g["reason"]) for g in row["failed_gates"]] == EXPECTED_FAILURES[name]
        assert all(g["evidence_refs"] == [] for g in row["failed_gates"])
        assert row["feature_contributions"] == []
        assert row["missing_evidence"] == ["expected_utility"]
    assert _ids(excluded) == sorted(expected_ids)  # bounded diagnostic, ordered by candidate id


async def test_r3_top_n_and_the_diagnostic_limit_bound_each_list_separately(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = await _exclusion_scenario(world)
    monkeypatch.setattr(settings, EXCLUSION_FLAG, True)
    monkeypatch.setattr(settings, EXCLUSION_LIMIT, 2)
    response = await world.match_payload(_request("ctx-1", "acc-1", top_n=1), label="R3 top_n=1 limit=2")
    rows = response["candidates"]
    assert _ids(rows[:1]) == [actions["kept-high"]["action_id"]]  # top_n counts ranked rows only
    assert rows[0]["rank"] == 1
    assert len(rows) == 3  # one ranked row and the two first excluded rows by id
    decoys = sorted(actions[name]["action_id"] for name in EXPECTED_FAILURES)
    assert _ids(rows[1:]) == decoys[:2]
    assert response["total_candidates"] == 1


async def test_r3_every_emitted_row_validates_as_match_candidate(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """With namespaced ids every row's contract fields admit as MatchCandidate (eligible_rank_rule included)."""
    from engine.models.payloads import MatchCandidate

    def namespaced(raw: dict[str, Any]) -> None:
        for endpoint in raw["sync"]["endpoints"]:
            if endpoint["targetnode"] == "Action":
                endpoint["refnamespace"] = "action"

    world.serve(mutate_a=namespaced)
    for name in (EXCLUSION_FLAG, KNOWNNESS_FLAG, WEIGHTED_FLAG, "match_consumer_evidence_refs_enabled"):
        monkeypatch.setattr(settings, name, True)
    await _exclusion_scenario(world, namespace="action")
    response = await world.match_payload(_request("ctx-1", "acc-1"), label="R3 MatchCandidate")
    contract_fields = set(MatchCandidate.model_fields)
    assert [row["eligible"] for row in response["candidates"]] == [True, True, False, False, False]
    for row in response["candidates"]:
        MatchCandidate.model_validate({key: value for key, value in row.items() if key in contract_fields})


async def test_r3_excluded_rows_carry_identity_only_and_never_repeat_a_ranked_candidate(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review (CodeRabbit): no filtered-out property reaches the caller; a ranked id is never re-reported."""
    from engine import handlers

    actions = await _exclusion_scenario(world)
    monkeypatch.setattr(settings, EXCLUSION_FLAG, True)
    response = await world.match_payload(_request("ctx-1", "acc-1"), label="R3 identity only")
    excluded = [row for row in response["candidates"] if row["eligible"] is False]
    assert excluded
    for row in excluded:
        assert set(row["candidate"]) == {"action_id"}  # no account, context, parameters or status
    other = next(r for r in excluded if r["candidate"]["action_id"] == actions["other-account"]["action_id"])
    assert "account_id" not in other["candidate"]
    assert world.evidence[-1]["diagnostic"]["observed"]  # the diagnostic is recorded for replay

    # A concurrent write between the two reads: the diagnostic also reports a ranked candidate.
    original = handlers._gate_exclusion_rows
    ranked_id = actions["kept-high"]["action_id"]

    async def racing(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        rows = await original(*args, **kwargs)
        stale = {**rows[0], "candidate": {"action_id": ranked_id}}
        return [stale, *rows]

    monkeypatch.setattr(handlers, "_gate_exclusion_rows", racing)
    response = await world.match_payload(_request("ctx-1", "acc-1"), label="R3 racing diagnostic")
    ids = [row["candidate"]["action_id"] for row in response["candidates"]]
    assert ids.count(ranked_id) == 1
    assert response["candidates"][ids.index(ranked_id)]["eligible"] is True


async def test_r3_the_diagnostic_limit_never_overwrites_a_request_parameter(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review (CodeRabbit): the LIMIT binds a name no request or gate parameter uses."""
    await _exclusion_scenario(world)
    monkeypatch.setattr(settings, EXCLUSION_FLAG, True)
    payload = _request("ctx-1", "acc-1")
    payload["query"]["gate_exclusion_limit"] = "a request value"
    await world.match_payload(payload, label="R3 parameter collision")
    params = world.last_diagnostic["parameters"]
    cypher = world.last_diagnostic["cypher"]
    assert params["gate_exclusion_limit"] == "a request value"  # the request value is bound unchanged
    assert cypher.endswith("LIMIT $gate_exclusion_limit_1")
    assert params["gate_exclusion_limit_1"] == 20


async def test_r3_admin_evaluation_never_scores_a_gate_excluded_row_as_retrieved(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review (CodeRabbit): appended diagnostic rows never fill Precision/Recall/NDCG@K slots."""
    from engine.handlers import handle_admin

    actions = await _exclusion_scenario(world)
    decoy = actions["unavailable"]["action_id"]

    async def evaluate() -> dict[str, Any]:
        return await handle_admin(
            DOMAIN_TENANT,
            {
                "subaction": "evaluate",
                "domain_id": DOMAIN_TENANT,
                "k": 5,
                "test_set": [
                    {
                        "query": {"context_id": "ctx-1", "account_id": "acc-1"},
                        "match_direction": DIRECTION,
                        "expected_ids": [decoy],
                    }
                ],
            },
        )

    monkeypatch.setattr(settings, EXCLUSION_FLAG, False)
    off = await evaluate()
    monkeypatch.setattr(settings, EXCLUSION_FLAG, True)
    on = await evaluate()
    assert on["per_case"][0].get("error") is None, on["per_case"][0]
    assert on["aggregate"] == off["aggregate"]  # the diagnostic changes no metric
    assert on["aggregate"]["recall_at_k"] == 0.0  # the excluded decoy was never retrieved
