"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, echo, inference, provenance, neo4j]
owner: engine-team
status: active
--- /L9_META ---

M2-L4 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE): what CEG does today when evidence
arrives twice or comes back as an echo of its own finding (census row M2-P03).

Testcontainers Neo4j; ``handle_sync`` / ``handle_match`` on the TEST_ONLY
``synthneutral`` pack exactly as committed on ``main``. The graph-read trigger is
on and delivers to a recording Gate double (``RecordingGate``, imported from
``tests/integration/test_obligation_key_content.py``) that acknowledges intake.
Every enriched row is written by the test as the enrichment writer would send it.
Every flag is set here; no default changes.

The rule is ``infer_geography_from_postal_code`` with USPS zones: ZIP ``94105``
gives ``region = West``. Ranking reads ``max_load`` only (``load_headroom``).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.m2_first_proof.test_first_proof_real_graph import (
    DIRECTION,
    EIE_NODE,
    ENRICHED,
    GEO,
    HEAVY,
    LIGHT,
    OBSERVED,
    ODOO_NODE,
    TENANT,
    enriched,
)
from tests.integration.test_obligation_key_content import RecordingGate

pytestmark = pytest.mark.integration

PACKS = Path(__file__).resolve().parents[2] / "fixtures" / "test_only_packs"
LINES = [{"code": "K1", "slot_id": "s1", "direction": "in", "provenance": OBSERVED}]


def observed(station: str, version: int | None, **values: Any) -> dict[str, Any]:
    """A system-of-record row; ``version=None`` sends no ``sync_version`` at all."""
    row: dict[str, Any] = {"station_id": station, "line_provenance": OBSERVED, "handled_kinds": list(LINES)}
    if version is not None:
        row["sync_version"] = version
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = OBSERVED
    return row


async def sync(*rows: dict[str, Any]) -> dict[str, Any]:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    node = EIE_NODE if rows[0].get("line_provenance") == ENRICHED else ODOO_NODE
    with writer_node(node):
        result = await handle_sync(TENANT, {"entity_type": "stations", "batch": list(rows)})
    await trigger.drain_inflight()
    return result


async def ranking() -> list[str]:
    from engine.handlers import handle_match

    response = await handle_match(
        TENANT, {"query": {"kind_code": "K1"}, "match_direction": DIRECTION, "top_n": 10, "weights": {"w_load": 0.5}}
    )
    return [row["candidate"]["station_id"] for row in response["candidates"]]


async def station(graph_driver: Any, station_id: str) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        cypher="MATCH (s:Station {station_id: $id}) RETURN properties(s) AS p",
        parameters={"id": station_id},
        database=TENANT,
    )
    return dict(rows[0]["p"])


async def obligations(graph_driver: Any) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        cypher="MATCH (o:CegInferenceObligation) RETURN properties(o) AS o ORDER BY o.entity_id",
        parameters={},
        database=TENANT,
    )
    return [dict(r["o"]) for r in rows]


async def reevaluation(graph_driver: Any) -> Any:
    """The trigger's own evaluation of the stored node (``evaluate_entity``, the function the sync ran)."""
    from engine.config.loader import DomainPackLoader

    spec = DomainPackLoader(config_path=str(PACKS)).load_domain(TENANT)
    return trigger.evaluate_entity(
        tenant=TENANT, domain_spec=spec, entity_id=LIGHT, props=await station(graph_driver, LIGHT), rules=[GEO]
    )


async def light_obligation(graph_driver: Any) -> dict[str, Any]:
    [only] = [o for o in await obligations(graph_driver) if o["entity_id"] == LIGHT]
    return only


@pytest.fixture
def flags(monkeypatch: pytest.MonkeyPatch) -> RecordingGate:
    """The two-writer contract live, the graph-read trigger on, a recording Gate that acknowledges intake."""
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_evidence_excludes_sync_version_enabled", True)
    monkeypatch.setattr(settings, "inference_geo_usps_zones_enabled", True)
    monkeypatch.setattr(settings, "zero_weight_dimension_excluded_enabled", True)
    monkeypatch.setattr(settings, "match_candidate_tiebreak_enabled", True)
    fake = RecordingGate()
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


@pytest_asyncio.fixture
async def served(graph_driver: Any) -> AsyncGenerator[None, None]:
    """``synthneutral`` from the committed bytes; its database wiped before and after."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, TENANT)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    await graph_driver.execute_query(cypher=trigger.obligation_constraint_cypher(), parameters={}, database=TENANT)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(PACKS)))
    yield
    await trigger.drain_inflight()
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


async def _emit_finding(graph_driver: Any, gate: RecordingGate, *, light_load: float | None = 300.0) -> dict[str, Any]:
    """Base rows; the observed ZIP makes CEG emit F = (region, West) once, accepted at intake."""
    light = {"title": "Light", "postal_code": "94105"}
    if light_load is not None:
        light["max_load"] = light_load
    result = await sync(observed(HEAVY, 1, title="Heavy", max_load=900.0), observed(LIGHT, 1, **light))
    assert result["status"] == "success", result
    assert len(gate.sent) == 1, gate.sent
    [output] = gate.sent[0]["payload"]["inference_outputs"]
    assert (output["entity_id"], output["field"], output["value"], output["rule"]) == (LIGHT, "region", "West", GEO)
    accepted = await light_obligation(graph_driver)
    assert (accepted["decision"], accepted["status"]) == ("emit", "accepted"), accepted
    return accepted


def _accepted(obligation: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in obligation.items() if k.startswith("accepted_")}


# ── step 1: exact duplicate ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_p03_exact_duplicate_from_either_writer_keeps_one_obligation_and_one_emission(
    served: None, flags: RecordingGate, graph_driver: Any
) -> None:
    """An identical observed replay (same ``sync_version``), then the same values from the enrichment writer."""
    accepted = await _emit_finding(graph_driver, flags)
    before = await station(graph_driver, LIGHT)

    replay = await sync(observed(LIGHT, 1, title="Light", max_load=300.0, postal_code="94105"))
    assert (replay["status"], replay["synced_count"], replay["stale_count"]) == ("success", 1, 0), replay
    assert await station(graph_driver, LIGHT) == before
    assert await light_obligation(graph_driver) == accepted  # decision ``unchanged``: nothing is written
    assert len(await obligations(graph_driver)) == 2  # one per station
    assert len(flags.sent) == 1

    other = await sync(enriched(LIGHT, 1, title="Light", max_load=300.0, postal_code="94105"))
    assert other["status"] == "success", other
    after = await station(graph_driver, LIGHT)
    # Precedence keeps every observed value and companion; only the enrichment writer's own version is new.
    assert {k: v for k, v in after.items() if not k.startswith("sync_version")} == {
        k: v for k, v in before.items() if not k.startswith("sync_version")
    }
    assert await light_obligation(graph_driver) == accepted
    assert len(flags.sent) == 1


# ── step 2: value echo ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_p03_value_echo_of_a_ceg_finding_sends_nothing_more(
    served: None, flags: RecordingGate, graph_driver: Any
) -> None:
    """EIE returns F unchanged at a higher ``sync_version``: no second emission, ``accepted_*`` kept.

    Today the echo is a first-party change (``region`` goes from absent to ``West``), so the entity is
    re-evaluated: the rule fires again, its finding is skipped as ``already_in_graph`` and the
    obligation records ``no_findings``. The obligation's ``decision`` / ``status`` therefore move from
    ``emit`` / ``accepted`` to ``no_findings``; ``accepted_*`` and the sent key do not.
    """
    accepted = await _emit_finding(graph_driver, flags)

    echo = await sync(enriched(LIGHT, 2, region="West"))
    assert (echo["status"], echo["synced_count"], echo["stale_count"]) == ("success", 1, 0), echo
    stored = await station(graph_driver, LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("West", ENRICHED), stored
    after = await light_obligation(graph_driver)
    assert after["evidence_revision"] != accepted["evidence_revision"], after
    assert (after["decision"], after["status"]) == ("no_findings", "no_findings"), after
    # The rule fired again on the echoed node; its finding was skipped because the graph already holds it.
    evaluation = await reevaluation(graph_driver)
    assert evaluation.evidence_revision == after["evidence_revision"], evaluation  # the evaluation the sync recorded
    assert evaluation.findings == [], evaluation
    assert evaluation.skipped == [{"rule": GEO, "reason": "already_in_graph"}], evaluation
    assert _accepted(after) == _accepted(accepted)
    assert after["last_sent_key"] == accepted["last_sent_key"], after
    assert len(await obligations(graph_driver)) == 2
    assert len(flags.sent) == 1


# ── step 3: derived echo (characterization of census gap P03-(2)) ───────────────


@pytest.mark.asyncio
async def test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support(
    served: None, flags: RecordingGate, graph_driver: Any
) -> None:
    """CHARACTERIZATION of census gap P03-(2): today this property does NOT hold.

    CEG emits F = (region, West). The enrichment writer returns F plus ``max_load`` it derived
    from F (synthetic: the pack has no other field a score reads), at a higher ``sync_version``,
    labelled only ``enriched`` (EIE sends no graph-origin label, EIE ``handlers.py:348-350``).

    Today, pinned below:
    * ``evidence_revision`` changes, so the entity is re-evaluated (the rule fires again; its
      finding is skipped as ``already_in_graph``; decision ``no_findings``);
    * one obligation for the station and one emission in total;
    * the derived value is stored as ordinary enriched evidence and moves the ranking
      (light, previously with no load, overtakes heavy).

    Under the fix (an origin label from a cross-owner contract decision) the assertion would be:
    a value derived from CEG's own finding is recognised as graph-origin; it does not change
    ``evidence_revision`` or record a re-evaluation, and it does not move the ranking as if it
    were independent support (light stays below heavy until independent evidence arrives).
    """
    accepted = await _emit_finding(graph_driver, flags, light_load=None)
    assert await ranking() == [HEAVY, LIGHT]  # light has no load: log(1 + 0) = 0

    echo = await sync(enriched(LIGHT, 2, region="West", max_load=950.0))
    assert (echo["status"], echo["synced_count"], echo["stale_count"]) == ("success", 1, 0), echo
    stored = await station(graph_driver, LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("West", ENRICHED), stored
    assert (stored["max_load"], stored["max_load_provenance"]) == (950.0, ENRICHED), stored

    after = await light_obligation(graph_driver)
    assert after["evidence_revision"] != accepted["evidence_revision"], after  # re-evaluated
    assert (after["decision"], after["status"]) == ("no_findings", "no_findings"), after
    # The rule fired again on the echoed node; its finding was skipped because the graph already holds it.
    evaluation = await reevaluation(graph_driver)
    assert evaluation.evidence_revision == after["evidence_revision"], evaluation  # the evaluation the sync recorded
    assert evaluation.findings == [], evaluation
    assert evaluation.skipped == [{"rule": GEO, "reason": "already_in_graph"}], evaluation
    assert _accepted(after) == _accepted(accepted)
    assert len([o for o in await obligations(graph_driver) if o["entity_id"] == LIGHT]) == 1
    assert len(flags.sent) == 1
    assert await ranking() == [LIGHT, HEAVY]  # the derived echo moved the ranking (the gap)


# ── step 4: unversioned replay (census gap P03-(3)) ─────────────────────────────


@pytest.mark.asyncio
async def test_p03_unversioned_replay_is_refused_while_the_stale_write_guard_is_on(
    served: None, flags: RecordingGate, graph_driver: Any
) -> None:
    """Precedence on (the guard on): a row without ``sync_version`` on a versioned target is refused whole."""
    from engine.handlers import ValidationError

    accepted = await _emit_finding(graph_driver, flags)
    await sync(observed(LIGHT, 2, title="Light", max_load=300.0, postal_code="10001"))  # region Northeast
    assert len(flags.sent) == 2, flags.sent
    before, current = await station(graph_driver, LIGHT), await light_obligation(graph_driver)
    assert current["evidence_revision"] != accepted["evidence_revision"]

    unversioned = observed(LIGHT, None, title="Light", max_load=300.0, postal_code="94105")
    with pytest.raises(ValidationError, match="sync_version"):
        await sync(unversioned)
    assert await station(graph_driver, LIGHT) == before
    assert await light_obligation(graph_driver) == current
    assert len(flags.sent) == 2


@pytest.mark.asyncio
async def test_p03_unversioned_replay_of_an_older_row_is_applied_while_the_guard_is_off(
    served: None, flags: RecordingGate, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Precedence off (the shipped default; the guard off): an unversioned replay of an older row is applied.

    CEG cannot tell it from a new row: the older ZIP overwrites the newer one, the stored
    ``sync_version`` stays at the newer value, and the entity is re-evaluated and emits again.
    """
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    await _emit_finding(graph_driver, flags)  # v1: 94105, region West sent
    await sync(observed(LIGHT, 2, title="Light", max_load=300.0, postal_code="10001"))  # v2: Northeast sent
    assert [s["payload"]["inference_outputs"][0]["value"] for s in flags.sent] == ["West", "Northeast"]

    replay = await sync(observed(LIGHT, None, title="Light", max_load=300.0, postal_code="94105"))  # the v1 row
    assert (replay["status"], replay["synced_count"]) == ("success", 1), replay
    stored = await station(graph_driver, LIGHT)
    assert (stored["postal_code"], stored["sync_version"]) == ("94105", 2), stored
    after = await light_obligation(graph_driver)
    assert after["decision"] == "emit", after
    assert [s["payload"]["inference_outputs"][0]["value"] for s in flags.sent] == ["West", "Northeast", "West"]
    assert len(await obligations(graph_driver)) == 2
