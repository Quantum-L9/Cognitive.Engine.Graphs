"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, first-proof, provenance, inference, neo4j]
owner: engine-team
status: active
--- /L9_META ---

M2-L1: the CEG-local leg of the M2 first proof (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE),
on testcontainers Neo4j, through ``handle_sync`` / ``handle_match`` /
``handle_outcomes`` only. No Gate (a recording double where the trigger is on),
no EIE: every enriched row is written by the test as the enrichment writer would.

Pack: the committed TEST_ONLY ``synthneutral`` bytes (r9). Two Stations with fixed
``max_load`` (900 and 300) are ranked by ``load_headroom`` and by ``region_fit``,
which reads the governed, versioned ``region`` against the request's ``region``.
The request sends ``w_load`` 0.5 and ``w_region`` 0.5, so the independent oracle is
``clamp01(0.5 * log(1 + max_load) / log(1001) + 0.5 * R)`` with R = 1.0 (same
region), 0.2 (different) or 0.5 (either unknown).

Every flag a test needs is set in that test's fixtures; no default changes.
Disposable graph only: databases ``synthneutral`` and ``synthneutral-b`` are wiped
before and after each test.
"""

from __future__ import annotations

import copy
import math
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from engine.config.settings import settings
from engine.feedback import graph_inference_trigger as trigger
from tests.integration.action_graph.conftest import RecordingDriver
from tests.integration.test_obligation_key_content import RecordingGate

pytestmark = pytest.mark.integration

PACKS = Path(__file__).resolve().parents[2] / "fixtures" / "test_only_packs"
SPEC = PACKS / "synthneutral" / "spec.yaml"
TENANT = "synthneutral"
TENANT_B = "synthneutral-b"
TENANTS = (TENANT, TENANT_B)
LABEL = "Station"
DIRECTION = "request_to_station"
OBSERVED = "observed"
ENRICHED = "enriched"
# The deployment's writer map (empty in code); the same node names as tests/integration/test_two_writer_lines.py.
ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"
HEAVY, LIGHT = "st-heavy", "st-light"
LOADS = {HEAVY: 900.0, LIGHT: 300.0}
WEIGHTS = {"w_load": 0.5, "w_region": 0.5}
REQUEST_REGION = "West"
GEO = "infer_geography_from_postal_code"


# ── independent oracle ──────────────────────────────────────────────────────────


def region_term(candidate: str | None, requested: str | None) -> float:
    if candidate is None or requested is None:
        return 0.5
    return 1.0 if candidate == requested else 0.2


def oracle(station: str, region: str | None, requested: str | None = REQUEST_REGION) -> float:
    load = math.log(1 + LOADS[station]) / math.log(1001)
    return min(1.0, max(0.0, WEIGHTS["w_load"] * load + WEIGHTS["w_region"] * region_term(region, requested)))


def expected_order(regions: dict[str, str | None]) -> list[str]:
    """Stations by oracle score, highest first; ties by id (the engine's declared tiebreak)."""
    return sorted(regions, key=lambda s: (-oracle(s, regions[s]), s))


# ── rows (the two writers of the FROZEN two-writer contract v1) ─────────────────


def observed(station: str, version: int, *, lines: bool = True, **values: Any) -> dict[str, Any]:
    """A system-of-record row: every governed value sent with its observed companion."""
    row: dict[str, Any] = {"station_id": station, "sync_version": version, "line_provenance": OBSERVED}
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = OBSERVED
    if lines:
        row["handled_kinds"] = [{"code": "K1", "slot_id": "s1", "direction": "in", "provenance": OBSERVED}]
    return row


def enriched(station: str, version: int, **values: Any) -> dict[str, Any]:
    """An enrichment-writer row (as EIE would send it); it carries no line list."""
    row: dict[str, Any] = {"station_id": station, "sync_version": version, "line_provenance": ENRICHED}
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = ENRICHED
    return row


def base_rows(version: int = 1) -> list[dict[str, Any]]:
    return [
        observed(station, version, title=f"Station {station}", max_load=load) for station, load in LOADS.items()
    ]


# ── harness ─────────────────────────────────────────────────────────────────────


class Loader:
    """``synthneutral`` from the exact committed bytes; ``synthneutral-b`` a re-identified copy."""

    def __init__(self, root: Path) -> None:
        from engine.config.loader import DomainPackLoader

        a_dir = root / TENANT
        a_dir.mkdir()
        (a_dir / "spec.yaml").write_bytes(SPEC.read_bytes())
        raw = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
        raw["domain"]["id"] = TENANT_B
        for capability in raw.get("capabilities") or []:
            capability["allowed_subjects"] = [TENANT_B]
        b_dir = root / TENANT_B
        b_dir.mkdir()
        (b_dir / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        self._inner = DomainPackLoader(config_path=str(root))

    def load_domain(self, domain_id: str) -> Any:
        return self._inner.load_domain(domain_id)


class World:
    """Handler-level access to the two served tenants, recording every executed query."""

    def __init__(self, driver: Any) -> None:
        self.driver = driver
        self.recorder = RecordingDriver(driver)
        self.records: list[dict[str, Any]] = []

    async def sync(self, *rows: dict[str, Any], tenant: str = TENANT) -> dict[str, Any]:
        from engine.handlers import handle_sync
        from engine.sync.writer_context import writer_node

        node = EIE_NODE if rows[0].get("line_provenance") == ENRICHED else ODOO_NODE
        with writer_node(node):
            result = await handle_sync(tenant, {"entity_type": "stations", "batch": list(rows)})
        assert result["status"] == "success", result
        await trigger.drain_inflight()
        return result

    async def match(self, *, tenant: str = TENANT, region: str | None = REQUEST_REGION) -> dict[str, Any]:
        """``handle_match``; the executed Cypher and parameters are kept as the caller-side reproduction record."""
        from engine.handlers import handle_match

        query: dict[str, Any] = {"kind_code": "K1"}
        if region is not None:
            query["region"] = region
        payload = {"query": query, "match_direction": DIRECTION, "top_n": 10, "weights": dict(WEIGHTS)}
        before = len(self.recorder.calls)
        response = await handle_match(tenant, copy.deepcopy(payload))
        executed = [c for c in self.recorder.calls[before:] if "MATCH (candidate:" in c["cypher"]]
        assert len(executed) == 1, executed
        rows = list(response["candidates"])
        self.records.append(
            {
                "tenant": tenant,
                "request": payload,
                "database": executed[0]["database"],
                "cypher": executed[0]["cypher"],
                "parameters": executed[0]["parameters"],
                "ids": ids(rows),
                "scores": [row["score"] for row in rows],
            }
        )
        return response

    async def reproduce(self, record: dict[str, Any]) -> None:
        """Replay a caller-side record against the graph as it then stood: same ids, order and scores."""
        rows = await self.driver.execute_query(
            cypher=record["cypher"], parameters=record["parameters"], database=record["database"]
        )
        assert [dict(r)["candidate"]["station_id"] for r in rows] == record["ids"], record
        assert [dict(r)["score"] for r in rows] == pytest.approx(record["scores"]), record

    async def read(self, cypher: str, tenant: str = TENANT, **params: Any) -> list[dict[str, Any]]:
        rows = await self.driver.execute_query(cypher=cypher, parameters=params, database=tenant)
        return [dict(r) for r in rows]

    async def station(self, station: str, tenant: str = TENANT) -> dict[str, Any]:
        [row] = await self.read("MATCH (s:Station {station_id: $id}) RETURN properties(s) AS p", tenant, id=station)
        return dict(row["p"])

    async def observed_truth(self, tenant: str = TENANT) -> list[dict[str, Any]]:
        """The independent observed facts: max_load and title with their companions, and the observed lines."""
        return await self.read(
            "MATCH (s:Station) OPTIONAL MATCH (s)-[h:HANDLES]->(k:Kind) "
            "RETURN s.station_id AS id, s.max_load AS max_load, s.max_load_provenance AS max_load_provenance, "
            "s.title AS title, s.title_provenance AS title_provenance, "
            "collect([k.code, h.slot_id, h.direction, h.provenance]) AS lines ORDER BY id",
            tenant,
        )

    async def obligations(self, tenant: str = TENANT) -> list[dict[str, Any]]:
        rows = await self.read(
            "MATCH (o:CegInferenceObligation) RETURN properties(o) AS o ORDER BY o.entity_id", tenant
        )
        return [dict(r["o"]) for r in rows]

    async def graph(self, tenant: str = TENANT) -> list[dict[str, Any]]:
        """Every node with its properties and outgoing relationships (a whole-tenant snapshot)."""
        return await self.read(
            "MATCH (n) OPTIONAL MATCH (n)-[r]->(m) "
            "WITH n, r, m ORDER BY type(r), properties(r).slot_id "
            "RETURN labels(n) AS labels, properties(n) AS props, "
            "collect([type(r), properties(r), properties(m)]) AS out "
            "ORDER BY labels, coalesce(props.station_id, props.code, props.entity_id, props.outcome_id)",
            tenant,
        )


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["candidate"]["station_id"] for row in rows]


async def _fresh(graph_driver: Any, database: str) -> None:
    from tests.conftest import _create_database

    await _create_database(graph_driver, database)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)


@pytest.fixture
def proof_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    """FIRST-PROOF.md "Proof configuration": the two-writer contract live, set here, never by default."""
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})
    monkeypatch.setattr(settings, "zero_weight_dimension_excluded_enabled", True)
    monkeypatch.setattr(settings, "match_candidate_tiebreak_enabled", True)
    monkeypatch.setattr(settings, "score_clamp_enabled", True)
    # Trigger off unless a test turns it on with the recording Gate (``gate``).
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", False)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch, proof_flags: None) -> RecordingGate:
    """The graph-read trigger on, delivering to a recording Gate double that acknowledges intake."""
    fake = RecordingGate()
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_content_key_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", True)
    monkeypatch.setattr(settings, "inference_geo_usps_zones_enabled", True)
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: fake)
    return fake


@pytest_asyncio.fixture
async def world(graph_driver: Any, tmp_path: Path, proof_flags: None) -> AsyncGenerator[World, None]:
    from engine.handlers import init_dependencies
    from engine.state import get_state

    for database in TENANTS:
        await _fresh(graph_driver, database)
        await graph_driver.execute_query(
            cypher=trigger.obligation_constraint_cypher(), parameters={}, database=database
        )
    get_state().reset()
    w = World(graph_driver)
    init_dependencies(w.recorder, Loader(tmp_path))  # type: ignore[arg-type]
    yield w
    await trigger.drain_inflight()
    get_state().reset()
    for database in TENANTS:
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)


async def _assert_ranking(world: World, regions: dict[str, str | None]) -> dict[str, Any]:
    """Match, then check order and every score against the oracle and replay the caller-side record."""
    response = await world.match()
    rows = list(response["candidates"])
    assert ids(rows) == expected_order(regions), rows
    assert [row["score"] for row in rows] == pytest.approx([oracle(s, regions[s]) for s in ids(rows)])
    await world.reproduce(world.records[-1])
    return response


# ── L1-1 (P01) ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_p01_enriched_fact_with_higher_sync_version_reranks_eligible_candidates(world: World) -> None:
    """An enriched ``region`` at a higher ``sync_version`` reverses two fixed-scalar candidates."""
    await world.sync(*base_rows())
    truth = await world.observed_truth()
    await _assert_ranking(world, {HEAVY: None, LIGHT: None})  # heavy first: 0.746 vs 0.663

    result = await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    assert (result["synced_count"], result.get("stale_count", 0)) == (1, 0), result
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == (REQUEST_REGION, ENRICHED), stored
    # Independently expected direction: light gains 0.5 * (1.0 - 0.5) = 0.25 and overtakes heavy.
    await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})
    assert await world.observed_truth() == truth  # max_load, title and the lines were not touched


# ── L1-2 (P02 contradiction) and L1-4 (history) ─────────────────────────────────


@pytest.mark.asyncio
async def test_p02_observed_contradiction_wins_precedence_and_ranking_follows(world: World) -> None:
    """An observed ``region`` contradicts the enriched one; a later enriched value cannot displace it."""
    from engine.handlers import handle_outcomes

    await world.sync(*base_rows())
    truth = await world.observed_truth()
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    p01 = await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})

    # History: an outcome recorded after the P01 step, with that match's fingerprint.
    fingerprint = {
        "active_dimensions": ["load_headroom", "region_fit"],
        "dimension_weights": dict(WEIGHTS),
        "gates_passed": ["load_threshold", "kind_capability_gate"],
        "match_direction": DIRECTION,
        "candidate_count": len(p01["candidates"]),
    }
    outcome = await handle_outcomes(
        TENANT,
        {"match_id": p01["query_id"], "candidate_id": LIGHT, "outcome": "success", "fingerprint": fingerprint},
    )
    recorded = await world.read("MATCH (o:StationOutcome) RETURN properties(o) AS o")
    assert len(recorded) == 1, (outcome, recorded)

    # Contradiction (a): the system of record says East; observed wins precedence.
    await world.sync(observed(LIGHT, 2, title=f"Station {LIGHT}", max_load=LOADS[LIGHT], region="East"))
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("East", OBSERVED), stored
    await _assert_ranking(world, {HEAVY: None, LIGHT: "East"})

    # A later enriched West, even at a higher enriched version, never overwrites the observed value.
    await world.sync(enriched(LIGHT, 3, region=REQUEST_REGION))
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("East", OBSERVED), stored
    await _assert_ranking(world, {HEAVY: None, LIGHT: "East"})

    assert await world.observed_truth() == truth
    assert await world.read("MATCH (o:StationOutcome) RETURN properties(o) AS o") == recorded  # append-only
    for record in world.records[:-1]:  # every earlier step's record still names the ranking it produced
        assert record["ids"] in (
            expected_order({HEAVY: None, LIGHT: REQUEST_REGION}),
            expected_order({HEAVY: None, LIGHT: "East"}),
        ), record


@pytest.mark.asyncio
async def test_p02_higher_version_enriched_contradiction_and_lower_version_is_refused(world: World) -> None:
    """Enriched West at v2, contradicted by enriched East at v3; a replayed v2 is refused as stale."""
    await world.sync(*base_rows())
    truth = await world.observed_truth()
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})

    await world.sync(enriched(LIGHT, 3, region="East"))
    await _assert_ranking(world, {HEAVY: None, LIGHT: "East"})
    before = await world.graph()

    stale = await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    assert (stale["synced_count"], stale["stale_count"]) == (0, 1), stale
    assert "stale_sync_version" in repr(stale), stale
    assert await world.graph() == before  # nothing written
    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == ("East", ENRICHED), stored
    await _assert_ranking(world, {HEAVY: None, LIGHT: "East"})
    assert await world.observed_truth() == truth


# ── L1-3 (P02 dependent inference: characterization of the recorded gap F8/F9) ──


@pytest.mark.asyncio
async def test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback(
    world: World, gate: RecordingGate
) -> None:
    """CHARACTERIZATION of recorded gap F8/F9 (FIRST-PROOF.md), pending operator decision D3.

    This pins today's behaviour; it is not a claim of withdrawal. An accepted ``region``
    finding whose premise (``postal_code``) is superseded so the rule no longer fires:
    the obligation turns ``no_findings``, ``accepted_*`` stays, nothing is emitted, and
    the written-back inferred value stays stored and keeps ranking the station first.
    """
    await world.sync(*base_rows())
    # The observed premise: a US ZIP whose USPS zone is West.
    await world.sync(observed(LIGHT, 2, title=f"Station {LIGHT}", max_load=LOADS[LIGHT], postal_code="94105"))
    truth = await world.observed_truth()
    assert len(gate.sent) == 1, gate.sent
    [output] = gate.sent[0]["payload"]["inference_outputs"]
    assert (output["entity_id"], output["field"], output["value"], output["rule"]) == (
        LIGHT,
        "region",
        REQUEST_REGION,
        GEO,
    ), output
    [accepted] = [o for o in await world.obligations() if o["entity_id"] == LIGHT]
    assert (accepted["entity_id"], accepted["status"], accepted["decision"]) == (LIGHT, "accepted", "emit"), accepted
    accepted_fields = {k: v for k, v in accepted.items() if k.startswith("accepted_")}
    assert accepted_fields, accepted

    # The write-back, seeded by this test as the enrichment writer would send it.
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    assert len(gate.sent) == 1, gate.sent  # the finding is already in the graph: echo suppressed
    await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})

    # The premise is superseded by the system of record: a non-US postal code, so the rule no longer fires.
    await world.sync(observed(LIGHT, 3, title=f"Station {LIGHT}", max_load=LOADS[LIGHT], postal_code="SW1A 1AA"))
    [after] = [o for o in await world.obligations() if o["entity_id"] == LIGHT]
    assert (after["decision"], after["status"]) == ("no_findings", "no_findings"), after
    assert {k: v for k, v in after.items() if k.startswith("accepted_")} == accepted_fields
    assert after.get("pending_key") is None, after
    assert len(gate.sent) == 1, gate.sent  # no emission: CEG sends no retraction (F9)

    stored = await world.station(LIGHT)
    assert (stored["region"], stored["region_provenance"]) == (REQUEST_REGION, ENRICHED), stored  # F8: kept
    assert stored["postal_code"] == "SW1A 1AA", stored
    # The unsupported inferred value still decides the ranking (the recorded gap).
    await _assert_ranking(world, {HEAVY: None, LIGHT: REQUEST_REGION})
    assert await world.observed_truth() == truth


# ── L1-5 (P08) ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_p08_an_enriched_row_for_another_tenant_changes_nothing_here(
    world: World, gate: RecordingGate
) -> None:
    """The same evidence row sent to tenant B leaves tenant A's graph, ranking and obligations as they were."""
    await world.sync(*base_rows())
    await world.sync(observed(LIGHT, 2, title=f"Station {LIGHT}", max_load=LOADS[LIGHT], postal_code="10001"))
    graph_a = await world.graph()
    obligations_a = await world.obligations()
    await _assert_ranking(world, {HEAVY: None, LIGHT: None})
    sent = len(gate.sent)

    await world.sync(*base_rows(), tenant=TENANT_B)
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION), tenant=TENANT_B)

    assert await world.graph() == graph_a
    assert await world.obligations() == obligations_a
    await _assert_ranking(world, {HEAVY: None, LIGHT: None})
    assert all(s["tenant"] == TENANT_B for s in gate.sent[sent:]), gate.sent[sent:]
    stored_b = await world.station(LIGHT, TENANT_B)
    assert (stored_b["region"], stored_b["region_provenance"]) == (REQUEST_REGION, ENRICHED), stored_b
