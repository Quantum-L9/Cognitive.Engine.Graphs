"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, feedback-loop, feed-verification]
owner: engine-team
status: active
--- /L9_META ---

The first real closed-loop learning use case for the l9-ops domain (roadmap
``docs/roadmap/l9/l9-domain-intelligence-roadmap-12-31-26.md`` in
Cursor-Governance PR #2476, §9.1 and §15 Horizon 0): feed verification.
``topology_ceg.py verify`` compares the graph's ``capability_providers`` match
answers against the providers the run's own packets name; each per-kind
verdict is deterministic ground truth. This test exercises that producer
contract end to end on the real 0.12.0-proposed pack with shipped defaults:
sync the slice-1 batches, match per capability kind, record one outcome per
(kind, repository) — success when the graph returned the provider the packets
name, failure when it did not (one provider is planted missing by withholding
its PROVIDES edge) — and prove the outcomes are consumed by the existing
feedback machinery: recalculation records an evidence-backed
``DimensionWeightChange`` candidate once ``min_outcomes_for_recalculation``
(20) is crossed, and no weight moves (``learned_weight_auto_apply`` stays off;
admission is human).

All data here is the synthetic slice-1 fixture. Nothing in this file is
operational evidence; it qualifies the repeatable path only.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from engine.config.settings import settings
from tests.integration.test_l9_ops_topology_sync import EVIDENCE, TENANT, driver  # noqa: F401

pytestmark = pytest.mark.integration

DIRECTION = "capability_providers"
RUN_ID = "run-feed-verification-qualification"


def _key(run: str, kind: str, repo: str, suffix: str = "") -> str:
    # outcome_id charset is [A-Za-z0-9_.:-]; repository ids carry '/' and ':'.
    return f"{run}:{kind}:{repo.replace('/', '_')}{suffix}"[:128]


def _payloads() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (EVIDENCE / "batches.jsonl").read_text().splitlines()[1:]]


async def _materialize(payloads: list[dict[str, Any]]) -> None:
    from engine.handlers import handle_sync

    for payload in payloads:
        result = await handle_sync(TENANT, payload)
        assert result.get("status") == "success", result


def _expected_providers(payloads: list[dict[str, Any]]) -> dict[str, set[str]]:
    """What the packets name, per capability kind: the verify ground truth."""
    kinds = {
        row["capability_id"]: row.get("capability_kind")
        for payload in payloads[:2]
        for row in payload["batch"]
        if "capability_id" in row
    }
    expected: dict[str, set[str]] = {}
    for payload in payloads:
        if payload["entity_type"] != "provides":
            continue
        for row in payload["batch"]:
            kind = kinds.get(row["to_id"])
            if kind:
                expected.setdefault(kind, set()).add(row["from_id"])
    return expected


def _withhold_one_provider(payloads: list[dict[str, Any]], kinds: dict[str, Any]) -> tuple[str, str]:
    """Remove every PROVIDES edge of one (kind, repo) pair: the graph then disagrees
    with the packets for that pair (some pairs provide via several capabilities)."""
    target: tuple[str, str] | None = None
    for payload in payloads:
        if payload["entity_type"] != "provides":
            continue
        kept = []
        for row in payload["batch"]:
            pair = (kinds.get(row["to_id"]), row["from_id"])
            if target is None and pair[0] is not None:
                target = pair  # type: ignore[assignment]
            if pair == target:
                continue
            kept.append(row)
        payload["batch"] = kept
    assert target is not None
    return target


def _fingerprint(response: dict[str, Any], row: dict[str, Any] | None) -> dict[str, Any]:
    if row is None:
        return {"match_direction": DIRECTION}
    return {
        "active_dimensions": sorted(row["dimension_scores"]),
        "candidate_count": response["total_candidates"],
        "dimension_scores": row["dimension_scores"],
        "dimension_weights": response["scoring_meta"]["weights_used"],
        "match_direction": DIRECTION,
    }


async def _verify_run(run: str, expected: dict[str, set[str]], tally: dict[str, Any]) -> None:
    """One verify pass: match per kind, record one outcome per (kind, repository)."""
    from engine.handlers import handle_match, handle_outcomes

    for kind in sorted(expected):
        response = await handle_match(
            TENANT,
            {"query": {"capability_kind": kind}, "match_direction": DIRECTION, "top_n": 50},
        )
        assert response["match_id"] == response["query_id"]
        tally.setdefault("match_ids", {}).setdefault(kind, response["match_id"])
        returned = {row["candidate"]["repository_id"]: row for row in response["candidates"]}
        verdicts = [(repo, returned.get(repo)) for repo in sorted(expected[kind])]
        verdicts += [
            (repo, row) for repo, row in sorted(returned.items()) if repo not in expected[kind]
        ]  # graph over-claims the packets do not name: failure verdicts
        for repo, row in verdicts:
            reply = await handle_outcomes(
                TENANT,
                {
                    "match_id": response["match_id"],
                    "candidate_id": repo,
                    "outcome": "success" if row is not None and repo in expected[kind] else "failure",
                    "outcome_id": _key(run, kind, repo, "" if repo in expected[kind] else ":overclaim"),
                    "evaluation_id": response["evaluation"]["evaluation_id"],
                    "spec_digest": response["evaluation"]["spec_digest"],
                    "fingerprint": _fingerprint(response, row),
                },
            )
            assert reply["status"] == "recorded", reply
            # A served row carries caller scores; a missing provider has none to carry.
            assert reply["scoring_context"] in {"caller", "none"}, reply
            tally["recorded"] += 1
            tally["applied"] = tally["applied"] or bool(reply["feedback"]["weights_applied"])
            if reply["feedback"]["weights_recalculated"]:
                assert tally["recalculated_at"] is None, "recalculation must fire once, at the threshold"
                tally["recalculated_at"] = tally["recorded"]


async def test_feed_verification_outcomes_are_consumed_and_no_weight_moves(
    driver: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.handlers import handle_outcomes

    # Shipped defaults carry the loop (PR #977): feedback on, admission on,
    # auto-apply off. Pin the two safeguards explicitly so this qualification
    # cannot silently pass under a future default flip.
    assert settings.feedback_enabled is True
    assert settings.learned_weight_admission_enabled is True
    assert settings.learned_weight_auto_apply_enabled is False
    # match_id/evaluation coordinates in match answers are gated on
    # outcome_evaluation_binding_enabled (default off, not part of D1-D5);
    # the closed-loop fixtures pin it the same way. The l9-ops deployment must
    # enable it for the verify producer to bind outcomes to recorded matches.
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    monkeypatch.setattr(settings, "match_evaluation_coordinates_enabled", True)
    monkeypatch.setattr(settings, "signal_weight_dimension_scores_enabled", True)
    monkeypatch.setattr(settings, "match_consumer_contract_enabled", True)

    payloads = _payloads()
    expected = _expected_providers(payloads)
    kinds = {
        row["capability_id"]: row.get("capability_kind")
        for payload in payloads[:2]
        for row in payload["batch"]
        if "capability_id" in row
    }
    missing_kind, missing_repo = _withhold_one_provider(payloads, kinds)
    await _materialize(payloads)

    # One slice-1 verify run yields 14 (kind, repo) verdicts — below the pack
    # threshold of 20. The real producer crosses it by accumulating across
    # runs (weekly cadence); simulate the second run with fresh match_ids.
    tally: dict[str, Any] = {"recorded": 0, "recalculated_at": None, "applied": False, "match_ids": {}}
    for run in (f"{RUN_ID}-a", f"{RUN_ID}-b"):
        await _verify_run(run, expected, tally)

    recorded = tally["recorded"]
    recalculated_at = tally["recalculated_at"]
    assert recorded >= 20, recorded  # pack min_outcomes_for_recalculation
    assert recalculated_at is not None, recalculated_at
    assert recalculated_at >= 20, recalculated_at
    assert tally["applied"] is False

    # The planted miss really was a failure verdict against a named provider.
    outcomes = await driver.execute_query(
        cypher="MATCH (n:ProviderOutcome) RETURN n.outcome_id AS oid, n.outcome AS outcome, "
        "n.candidate_id AS candidate ORDER BY oid",
        parameters={},
        database=TENANT,
    )
    by_id = {row["oid"]: (row["outcome"], row["candidate"]) for row in outcomes}
    assert len(by_id) == recorded
    failures = {oid: cand for oid, (outc, cand) in by_id.items() if outc == "failure"}
    assert failures, "expected at least the planted missing-provider failure"
    assert any(cand == missing_repo for cand in failures.values())

    # Candidate learning is traceable to the recorded outcomes, and unapplied.
    changes = await driver.execute_query(
        cypher="MATCH (n:DimensionWeightChange) RETURN n.dimension AS dim, n.applied AS applied, "
        "n.new_weight AS new_weight, n.prior_weight AS prior_weight, "
        "n.outcome_count AS outcomes, n.evidence_outcome_ids AS evidence_ids",
        parameters={},
        database=TENANT,
    )
    assert changes, "recalculation must record at least one candidate"
    assert any(row["dim"] in {"capability_breadth", "observed_dependents"} for row in changes), changes
    for row in changes:
        assert row["applied"] is False, row  # human admission only; never auto-applied
        assert row["new_weight"] is not None, row
        if row["outcomes"] is not None:
            assert int(row["outcomes"]) >= 20, row

    # Idempotent replay: the same producer key records nothing new.
    # (Same match_id: a conflicting match_id under a recorded key is refused.)
    again = await handle_outcomes(
        TENANT,
        {
            "match_id": tally["match_ids"][missing_kind],
            "candidate_id": missing_repo,
            "outcome": "failure",
            "outcome_id": _key(f"{RUN_ID}-a", missing_kind, missing_repo),
            "fingerprint": {"match_direction": DIRECTION},
        },
    )
    assert again["status"] in {"recorded", "replayed", "duplicate"}, again
    count = await driver.execute_query(
        cypher="MATCH (n:ProviderOutcome) RETURN count(n) AS n", parameters={}, database=TENANT
    )
    assert int(count[0]["n"]) == recorded


async def test_the_pack_declares_the_loop_it_qualifies() -> None:
    from engine.config.loader import validate_native_bytes
    from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

    spec = validate_native_bytes((DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml").read_bytes(), "l9-ops", complete=True)
    assert spec.domain.version == "0.12.0-proposed"
    assert spec.feedbackloop.enabled is True
    assert spec.feedbackloop.signal_weights is not None
    assert spec.feedbackloop.signal_weights.enabled is True
    assert spec.feedbackloop.signal_weights.min_outcomes_for_recalculation == 20
    assert spec.feedbackloop.outcome_node_label == "ProviderOutcome"
