"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, retraction, withdrawal, inference, sync]
owner: engine-team
status: active
--- /L9_META ---

M2-L3 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P02, gaps F8/F9): the CEG side of the
joint retraction contract v1, on a real Neo4j (the session testcontainer, neo4j:5.18-enterprise).

The harness is M2-L1's (``tests/integration/m2_first_proof``), imported: the TEST_ONLY synthneutral
pack from its committed bytes, the two writers of the two-writer contract, a recording Gate double
that acknowledges intake, and the independent ranking oracle.

* L3-1 (Half A, F9): an accepted finding that loses its support is retracted once, under the flag:
  one ``op: retract`` element naming the accepted emission's wire key; nothing more on replay.
* L3-2 (Half B, F8): an enriched row's ``withdrawn_fields`` removes the stored enriched value only,
  and the ranking follows; an observed value is never removed.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.m2_first_proof import test_first_proof_real_graph as m2_l1
from tests.integration.m2_first_proof.test_first_proof_real_graph import (
    ENRICHED,
    GEO,
    HEAVY,
    LIGHT,
    LOADS,
    OBSERVED,
    REQUEST_REGION,
    World,
    _assert_ranking,
    base_rows,
    enriched,
    observed,
)
from tests.integration.test_obligation_key_content import RecordingGate

pytestmark = pytest.mark.integration

# M2-L1's fixtures, by reference (the harness this lane flips the characterization of).
proof_flags = m2_l1.proof_flags
gate = m2_l1.gate
world = m2_l1.world

RETRACTION_FLAG = "graph_inference_retraction_enabled"
WITHDRAWAL_FLAG = "sync_enriched_withdrawal_enabled"
WEST_ZIP = "94105"  # a US ZIP whose USPS zone is West: the rule finds region West
NON_US = "SW1A 1AA"  # not a US ZIP: the rule no longer fires


def set_flag(monkeypatch: pytest.MonkeyPatch, name: str, value: bool) -> None:
    """Set a lane flag where it exists; before M2-L3 there is no such setting (main's behaviour)."""
    if name in type(settings).model_fields:
        monkeypatch.setattr(settings, name, value)


def premise(station: str, version: int, postal_code: str, **values: Any) -> dict[str, Any]:
    return observed(
        station, version, title=f"Station {station}", max_load=LOADS[station], postal_code=postal_code, **values
    )


def outputs(sent: dict[str, Any]) -> list[dict[str, Any]]:
    return list(sent["payload"]["inference_outputs"])


async def obligation(world: World, station: str) -> dict[str, Any]:
    [only] = [o for o in await world.obligations() if o["entity_id"] == station]
    return only


async def accept_west_for_light(world: World, gate: RecordingGate) -> str:
    """LIGHT's observed premise yields an accepted ``region`` West; EIE writes it back. Returns the wire key."""
    await world.sync(*base_rows())
    await world.sync(premise(LIGHT, 2, WEST_ZIP))
    assert len(gate.sent) == 1, gate.sent
    [asserted] = outputs(gate.sent[0])
    assert (asserted["field"], asserted["value"], asserted["rule"]) == ("region", REQUEST_REGION, GEO), asserted
    accepted = await obligation(world, LIGHT)
    assert accepted["status"] == "accepted", accepted
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))  # the write-back; its echo is suppressed
    assert len(gate.sent) == 1, gate.sent
    return str(gate.sent[0]["idempotency_key"])


# ── L3-1 (Half A, F9) ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_p02_accepted_finding_losing_support_emits_one_retraction_under_the_flag(
    world: World, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(monkeypatch, RETRACTION_FLAG, True)
    accepted_key = await accept_west_for_light(world, gate)

    # The premise is superseded by the system of record: the rule no longer fires.
    await world.sync(premise(LIGHT, 3, NON_US))
    assert len(gate.sent) == 2, gate.sent
    [retraction] = outputs(gate.sent[1])
    assert retraction == {
        "entity_id": LIGHT,
        "field": "region",
        "rule": GEO,
        "op": "retract",
        "value": None,
        "retracts_key": accepted_key,
        "reason": "premise_superseded",
        "confidence": 1.0,
        "provenance": "inference",
    }, retraction
    assert gate.sent[1]["idempotency_key"] != accepted_key
    after = await obligation(world, LIGHT)
    assert after["decision"] == "retract", after
    assert after["status"] == "accepted", after  # EIE's intake accepted the retraction ...
    assert after.get("accepted_key") is None, after  # ... so the accepted finding is gone
    assert after.get("accepted_findings_digest") is None, after

    # Replay and identical resync send nothing more.
    assert (
        await trigger.retry_pending(
            world.recorder, await_spec(), tenant="synthneutral", label="Station", entity_id=LIGHT
        )
        is None
    )
    await world.sync(premise(LIGHT, 3, NON_US))
    await world.sync(premise(LIGHT, 4, NON_US))
    assert len(gate.sent) == 2, gate.sent


def await_spec() -> Any:
    from engine.state import get_state

    return get_state().domain_loader.load_domain("synthneutral")


@pytest.mark.asyncio
async def test_p02_a_never_accepted_finding_is_never_retracted(
    world: World, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(monkeypatch, RETRACTION_FLAG, True)
    await world.sync(*base_rows())
    gate.refuse = True  # the finding is emitted but never accepted
    await world.sync(premise(LIGHT, 2, WEST_ZIP))
    assert (await obligation(world, LIGHT))["status"] != "accepted"
    gate.refuse = False
    sent = len(gate.sent)
    await world.sync(premise(LIGHT, 3, NON_US))
    assert gate.sent[sent:] == []
    assert (await obligation(world, LIGHT))["decision"] == "no_findings"


@pytest.mark.asyncio
async def test_p02_no_retraction_when_the_field_is_now_held_by_an_observed_value(
    world: World, gate: RecordingGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(monkeypatch, RETRACTION_FLAG, True)
    await accept_west_for_light(world, gate)
    # The system of record now asserts the region itself, and the premise no longer supports the finding.
    await world.sync(premise(LIGHT, 3, NON_US, region="East"))
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("East", OBSERVED), stored
    assert len(gate.sent) == 1, gate.sent  # nothing retracted: the field is observed data now


# ── L3-2 (Half B, F8) ───────────────────────────────────────────────────────────


def withdrawal(station: str, version: int, *fields: str) -> dict[str, Any]:
    """An enrichment-writer row withdrawing ``fields`` (contract v1, Half B)."""
    return {
        "station_id": station,
        "sync_version": version,
        "line_provenance": ENRICHED,
        "withdrawn_fields": list(fields),
    }


@pytest.mark.asyncio
async def test_p02_enriched_withdrawal_removes_only_the_enriched_value_and_ranking_follows(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(monkeypatch, WITHDRAWAL_FLAG, True)
    await world.sync(*base_rows())
    truth = await world.observed_truth()
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})

    # The enriched region is withdrawn: it is gone and the ranking reverts (light loses its 0.25 gain).
    result = await world.sync(withdrawal(LIGHT, 3, "region"))
    assert (result["synced_count"], result["stale_count"]) == (1, 0), result
    assert result["withdrawals"] == {"withdrawn": [{"id": LIGHT, "field": "region"}], "not_applicable_observed": []}
    stored = await world.station(LIGHT)
    assert stored.get("region") is None, stored
    await _assert_ranking(world, {HEAVY: None, LIGHT: None})

    # An observed region listed for withdrawal is untouched and reported.
    await world.sync(observed(HEAVY, 2, title=f"Station {HEAVY}", max_load=LOADS[HEAVY], region="East"))
    result = await world.sync(withdrawal(HEAVY, 5, "region"))
    assert result["withdrawals"] == {
        "withdrawn": [],
        "not_applicable_observed": [{"id": HEAVY, "field": "region"}],
    }, result
    assert "withdrawal_not_applicable_observed" in repr(result["rows"]), result
    stored = await world.station(HEAVY)
    assert (stored["region"], stored["region_provenance"]) == ("East", OBSERVED), stored

    # A lower sync_version is refused as stale, with nothing written.
    await world.sync(enriched(LIGHT, 4, region=REQUEST_REGION))
    before = await world.graph()
    stale = await world.sync(withdrawal(LIGHT, 1, "region"))
    assert (stale["synced_count"], stale["stale_count"]) == (0, 1), stale
    assert "stale_sync_version" in repr(stale["rows"]), stale
    assert await world.graph() == before

    # A field that is not provenance-governed refuses the row.
    refused = await world.sync(withdrawal(LIGHT, 6, "station_id"))
    assert refused["synced_count"] == 0, refused
    assert [(r["id"], r["outcome"], r["reason"]) for r in refused["rows"]] == [
        (LIGHT, "refused", "withdrawal_field_not_governed")
    ], refused
    assert await world.graph() == before

    observed_after = await world.observed_truth()
    assert [(r["id"], r["max_load"], r["title"]) for r in observed_after] == [
        (r["id"], r["max_load"], r["title"]) for r in truth
    ]


# ── L3-5 (L3-x): graph application in the stage counters ─────────────────────────


@pytest.mark.asyncio
async def test_p02_graph_application_is_counted_per_tenant_under_the_stage_counter_flag(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import handle_health
    from engine.state import INFERENCE_STAGE_KEYS

    async def counted(tenant: str = "synthneutral") -> dict[str, int]:
        return (await handle_health(tenant, {}))["graph_inference_stages"]["graph_application"]

    set_flag(monkeypatch, WITHDRAWAL_FLAG, True)
    monkeypatch.setattr(settings, "graph_inference_stage_counters_enabled", True)
    await world.sync(*base_rows())  # 2 rows written
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))  # 1 written
    await world.sync(withdrawal(LIGHT, 3, "region"))  # 1 written, 1 field withdrawn
    await world.sync(observed(HEAVY, 2, title=f"Station {HEAVY}", max_load=LOADS[HEAVY], region="East"))  # 1
    await world.sync(withdrawal(HEAVY, 5, "region"))  # 1 written, 1 field left observed
    await world.sync(withdrawal(LIGHT, 1, "region"))  # 1 stale
    assert await counted() == {
        **dict.fromkeys(INFERENCE_STAGE_KEYS["graph_application"], 0),
        "synced": 6,
        "stale": 1,
        "withdrawn": 1,
        "withdrawal_not_applicable_observed": 1,
    }
    assert await counted("synthneutral-b") == dict.fromkeys(INFERENCE_STAGE_KEYS["graph_application"], 0)


@pytest.mark.asyncio
async def test_p02_a_withdrawal_not_above_the_stored_version_is_a_reported_no_op(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #660: an equal enriched version withdraws nothing, is not refused, and is reported."""
    set_flag(monkeypatch, WITHDRAWAL_FLAG, True)
    await world.sync(*base_rows())
    await world.sync(enriched(LIGHT, 3, region=REQUEST_REGION))
    before = await world.graph()
    result = await world.sync(withdrawal(LIGHT, 3, "region"))
    assert (result["synced_count"], result["stale_count"]) == (1, 0), result
    assert result["withdrawals"] == {"withdrawn": [], "not_applicable_observed": []}, result
    assert [(r["id"], r["outcome"], r["reason"], r["field"]) for r in result["rows"]] == [
        (LIGHT, "no_op", "withdrawal_not_newer", "region")
    ], result
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == (REQUEST_REGION, ENRICHED), stored
    assert await world.graph() == before
