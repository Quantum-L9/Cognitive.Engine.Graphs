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
from tests.fixtures.action_graph.producer import DIRECTION, abstain, expected_score, offer, utility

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
