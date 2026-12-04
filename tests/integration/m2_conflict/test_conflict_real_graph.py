"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, m2b, conflict-carrier, sync, consumer-contract, neo4j]
owner: engine-team
status: active
--- /L9_META ---

M2-L5B (CEG-M2B-EVIDENCE-INTEGRITY, census row M2-P04 gap 2): conflict carrier v1 on a real graph.

Testcontainers Neo4j; ``handle_sync`` / ``handle_match`` on the TEST_ONLY ``synthneutral`` pack as
committed, through the two writers of the FROZEN two-writer contract v1. Five stations, each
handling kind ``K1``:

* ``st-enriched``  no observed ``max_load``; the enriched writer sends 800 and marks it conflicting;
* ``st-twin``      the same enriched 800, unmarked (the uncontested twin of ``st-enriched``);
* ``st-conflict``  observed ``max_load = 300``; the enriched writer contradicts it with 800 and marks
  the field conflicting (the M2-L5A P04-(2) case, flipped under the flags);
* ``st-plain``     observed ``max_load = 300``, never contradicted;
* ``st-unknown``   observed ``max_load = 300``; the enriched writer says it could not determine it.

The request is ``kind_code K1``, ``load 0``. Every flag is set here; no default changes.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings
from tests.integration.m2_first_proof.test_first_proof_real_graph import (
    DIRECTION,
    EIE_NODE,
    ENRICHED,
    OBSERVED,
    ODOO_NODE,
    TENANT,
    enriched,
    observed,
)

pytestmark = pytest.mark.integration

PACKS = Path(__file__).resolve().parents[2] / "fixtures" / "test_only_packs"
STORE, PROJECT = "sync_conflict_marker_enabled", "match_consumer_conflicting_evidence_enabled"
ENR, TWIN, CONFLICT, PLAIN, UNKNOWN = "st-enriched", "st-twin", "st-conflict", "st-plain", "st-unknown"
REQUEST = {"query": {"kind_code": "K1", "load": 0.0}, "match_direction": DIRECTION, "top_n": 10}
CANDIDATES = [
    {"value": 300, "source": "observation", "confidence": 0.9},
    {"value": 800, "source": "claim", "confidence": 0.6},
]
# Independent oracle: w_load 0.5 (the pack default) * log(1 + max_load) / log(1 + 1000).
LOAD_300 = 0.5 * math.log(301) / math.log(1001)
LOAD_800 = 0.5 * math.log(801) / math.log(1001)
ORACLE = [
    (ENR, pytest.approx(LOAD_800)),
    (TWIN, pytest.approx(LOAD_800)),
    (CONFLICT, pytest.approx(LOAD_300)),
    (PLAIN, pytest.approx(LOAD_300)),
    (UNKNOWN, pytest.approx(LOAD_300)),
]


def conflicting(station: str, version: int, **values: Any) -> dict[str, Any]:
    """An enriched row marking ``max_load`` conflicting (contract v1)."""
    row = enriched(station, version, **values)
    row["max_load_state"] = "conflicting"
    row["max_load_conflict"] = {"candidates": CANDIDATES, "evidence_ref": f"ev-{station}"}
    return row


@pytest.fixture
def flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", False)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)
    monkeypatch.setattr(settings, "match_consumer_contract_enabled", True)
    monkeypatch.setattr(settings, "match_consumer_knownness_missing_evidence_enabled", True)
    monkeypatch.setattr(settings, "dimension_knownness_projection_enabled", True)
    monkeypatch.setattr(settings, "zero_weight_dimension_excluded_enabled", True)
    monkeypatch.setattr(settings, "match_candidate_tiebreak_enabled", True)
    monkeypatch.setattr(settings, "match_null_pass_gate_marker_enabled", False)
    monkeypatch.setattr(settings, STORE, True)
    monkeypatch.setattr(settings, PROJECT, True)


class Graph:
    """The two writers and the match, on one disposable tenant database."""

    def __init__(self, driver: Any) -> None:
        self.driver = driver

    async def sync(self, node: str, *rows: dict[str, Any]) -> dict[str, Any]:
        from engine.handlers import handle_sync
        from engine.sync.writer_context import writer_node

        with writer_node(node):
            result = await handle_sync(TENANT, {"entity_type": "stations", "batch": list(rows)})
        assert result["status"] == "success", result
        return result

    async def station(self, station: str) -> dict[str, Any]:
        [record] = await self.driver.execute_query(
            cypher="MATCH (s:Station {station_id: $id}) RETURN properties(s) AS p",
            parameters={"id": station},
            database=TENANT,
        )
        return dict(record["p"])

    @staticmethod
    async def match() -> dict[str, Any]:
        from engine.handlers import handle_match

        return await handle_match(TENANT, copy.deepcopy(REQUEST))


@pytest_asyncio.fixture
async def graph(graph_driver: Any, flags: None) -> AsyncGenerator[Graph, None]:
    """The five stations, synced through the two writers; the database wiped before and after."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, TENANT)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(PACKS)))
    world = Graph(graph_driver)
    await world.sync(
        ODOO_NODE,
        observed(ENR, 1, title="Enriched"),
        observed(TWIN, 1, title="Twin"),
        observed(CONFLICT, 1, title="Conflict", max_load=300.0),
        observed(PLAIN, 1, title="Plain", max_load=300.0),
        observed(UNKNOWN, 1, title="Unknown", max_load=300.0),
    )
    unknown = enriched(UNKNOWN, 2)
    unknown["max_load_state"] = "unknown"
    await world.sync(
        EIE_NODE,
        conflicting(ENR, 2, max_load=800.0),
        enriched(TWIN, 2, max_load=800.0),
        conflicting(CONFLICT, 2, max_load=800.0),  # contradicts the observed 300
        unknown,
    )
    yield world
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


def _by_id(response: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["candidate"]["station_id"]: row for row in response["candidates"]}


def _ranking(response: dict[str, Any]) -> list[tuple[str, Any]]:
    return [(row["candidate"]["station_id"], row["score"]) for row in response["candidates"]]


def _contested(row: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(c["feature_id"], c["contested"]) for c in row["feature_contributions"]]


def _marker(stored: dict[str, Any]) -> tuple[Any, Any]:
    conflict = stored.get("max_load_conflict")
    return stored.get("max_load_state"), json.loads(conflict) if conflict is not None else None


EXPECTED = {"candidates": CANDIDATES, "evidence_ref": f"ev-{ENR}"}


# ── L5B-1 ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l5b1_an_enriched_conflicting_marker_is_stored_projected_and_contested(
    graph: Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = await graph.station(ENR)
    assert (stored["max_load"], stored["max_load_provenance"]) == (800.0, ENRICHED)
    assert _marker(stored) == ("conflicting", EXPECTED)

    on = await graph.match()
    rows = _by_id(on)
    assert rows[ENR]["conflicting_evidence"] == [
        {"field": "max_load", "state": "conflicting", "candidates": CANDIDATES, "evidence_ref": f"ev-{ENR}"}
    ]
    assert _contested(rows[ENR]) == [("load_headroom", True)]
    assert rows[TWIN]["conflicting_evidence"] == []  # the same 800, unmarked
    assert _contested(rows[TWIN]) == [("load_headroom", False)]

    monkeypatch.setattr(settings, PROJECT, False)
    off = await graph.match()
    assert _ranking(on) == _ranking(off) == ORACLE  # ranking unchanged: same candidates, scores and order
    assert not any("conflicting_evidence" in row for row in off["candidates"])
    assert not any("contested" in c for row in off["candidates"] for c in row["feature_contributions"])
    stripped = [
        {
            **{k: v for k, v in row.items() if k != "conflicting_evidence"},
            "feature_contributions": [
                {k: v for k, v in c.items() if k != "contested"} for c in row["feature_contributions"]
            ],
            "missing_evidence": [m for m in row["missing_evidence"] if isinstance(m, str)],
        }
        for row in on["candidates"]
    ]
    assert json.dumps(stripped, sort_keys=True, default=str) == json.dumps(
        off["candidates"], sort_keys=True, default=str
    )  # the projection only adds; every other byte of every row is the flag-off row


# ── L5B-2 and the P04-(2) flip ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l5b2_a_marker_on_an_observed_field_never_changes_its_value_or_provenance(graph: Graph) -> None:
    """The M2-L5A P04-(2) characterization, flipped under the flags: the contradiction is now visible."""
    stored = await graph.station(CONFLICT)
    assert (stored["max_load"], stored["max_load_provenance"]) == (300.0, OBSERVED)  # never overwritten
    assert stored["max_load_state"] == "conflicting"  # an annotation: observed, contested by enriched evidence

    rows = _by_id(await graph.match())
    conflict, plain = rows[CONFLICT], rows[PLAIN]
    assert conflict["score"] == plain["score"] == pytest.approx(LOAD_300)  # the observed 300 is what is scored
    assert [entry["field"] for entry in conflict["conflicting_evidence"]] == ["max_load"]
    assert _contested(conflict) == [("load_headroom", True)]
    assert (plain["conflicting_evidence"], _contested(plain)) == ([], [("load_headroom", False)])
    without_candidate = [{k: v for k, v in row.items() if k not in {"candidate", "rank"}} for row in (conflict, plain)]
    assert without_candidate[0] != without_candidate[1]  # the contested value is now told apart from the twin

    # A later observed write changes the value and keeps it observed; it never clears the enriched marker.
    await graph.sync(ODOO_NODE, observed(CONFLICT, 2, title="Conflict", max_load=310.0))
    stored = await graph.station(CONFLICT)
    assert (stored["max_load"], stored["max_load_provenance"]) == (310.0, OBSERVED)
    assert stored["max_load_state"] == "conflicting"


# ── L5B-3 ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l5b3_only_a_strictly_newer_enriched_row_resets_the_marker(graph: Graph) -> None:
    # Equal version, no marker: a no-op for the marker (the value is replayed unchanged).
    equal = await graph.sync(EIE_NODE, enriched(ENR, 2, max_load=800.0))
    assert equal["stale_count"] == 0, equal
    assert _marker(await graph.station(ENR)) == ("conflicting", EXPECTED)

    # Lower version: refused stale_sync_version; nothing is written.
    lower = await graph.sync(EIE_NODE, enriched(ENR, 1, max_load=10.0))
    assert [(r["id"], r["outcome"], r["reason"]) for r in lower["rows"]] == [(ENR, "stale", "stale_sync_version")]
    stored = await graph.station(ENR)
    assert stored["max_load"] == 800.0
    assert _marker(stored) == ("conflicting", EXPECTED)

    # Strictly greater, no F_state: the marker resets to known.
    newer = await graph.sync(EIE_NODE, enriched(ENR, 3, max_load=800.0))
    assert newer["stale_count"] == 0, newer
    stored = await graph.station(ENR)
    assert _marker(stored) == (None, None)
    assert (stored["max_load"], stored["max_load_provenance"]) == (800.0, ENRICHED)
    rows = _by_id(await graph.match())
    assert rows[ENR]["conflicting_evidence"] == []
    assert _contested(rows[ENR]) == [("load_headroom", False)]


# ── L5B-4 ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l5b4_unknown_is_missing_evidence_and_neither_clears_nor_is_cleared_by_observed_data(
    graph: Graph,
) -> None:
    stored = await graph.station(UNKNOWN)
    assert (stored["max_load"], stored["max_load_provenance"]) == (300.0, OBSERVED)  # unknown never clears it
    assert _marker(stored) == ("unknown", None)
    row = _by_id(await graph.match())[UNKNOWN]
    assert {"field": "max_load", "reason": "unknown_by_source"} in row["missing_evidence"]
    assert row["conflicting_evidence"] == []
    assert row["score"] == pytest.approx(LOAD_300)

    await graph.sync(ODOO_NODE, observed(UNKNOWN, 2, title="Unknown", max_load=320.0))
    stored = await graph.station(UNKNOWN)
    assert (stored["max_load"], stored["max_load_provenance"]) == (320.0, OBSERVED)
    assert stored["max_load_state"] == "unknown"  # observed data never clears it
    row = _by_id(await graph.match())[UNKNOWN]
    assert {"field": "max_load", "reason": "unknown_by_source"} in row["missing_evidence"]


# ── L5B-5 on the real write path ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l5b5_a_refused_marker_row_writes_nothing_and_is_named_in_the_ack(graph: Graph) -> None:
    before = await graph.station(TWIN)
    bad = enriched(TWIN, 5, max_load=900.0)
    bad["max_load_state"] = "conflicting"  # without max_load_conflict
    ungoverned = enriched(TWIN, 6, max_load=900.0)
    ungoverned["sync_version_state"] = "unknown"
    result = await graph.sync(EIE_NODE, bad, ungoverned)
    assert [(r["id"], r["outcome"], r["reason"]) for r in result["rows"]] == [
        (TWIN, "refused", "conflict_marker_invalid"),
        (TWIN, "refused", "conflict_marker_field_not_governed"),
    ]
    assert await graph.station(TWIN) == before
