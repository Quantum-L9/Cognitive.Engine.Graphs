"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, knownness, gates, consumer-contract, neo4j]
owner: engine-team
status: active
--- /L9_META ---

M2-L5A (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P04): unknown, known-zero,
conflicting and null-passed evidence as the consumer sees them in the match row.

Testcontainers Neo4j; ``handle_sync`` / ``handle_match`` on the TEST_ONLY
``synthneutral`` pack as committed. Four stations, each handling kind ``K1``:

* ``st-zero``      observed ``max_load = 0`` (a known zero);
* ``st-absent``    no ``max_load`` at all (unknown);
* ``st-conflict``  observed ``max_load = 300``, then contradicted by an enriched 800
  (precedence keeps the observed value);
* ``st-plain``     observed ``max_load = 300``, never contradicted (the uncontested twin).

The request is ``kind_code K1``, ``load 0``. ``load_threshold`` (``max_load >= $load``,
``nullbehavior: pass``) therefore lets ``st-absent`` through only because its own
``max_load`` is null. Every flag is set here; no default changes.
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
ZERO, ABSENT, CONFLICT, PLAIN = "st-zero", "st-absent", "st-conflict", "st-plain"
REQUEST = {"query": {"kind_code": "K1", "load": 0.0}, "match_direction": DIRECTION, "top_n": 10}
# Independent oracle: w_load 0.5 (the pack default) * log(1 + 300) / log(1 + 1000).
LOAD_300 = 0.5 * math.log(301) / math.log(1001)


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


@pytest_asyncio.fixture
async def stations(graph_driver: Any, flags: None) -> AsyncGenerator[None, None]:
    """The four stations, synced through the two writers; the database wiped before and after."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import handle_sync, init_dependencies
    from engine.state import get_state
    from engine.sync.writer_context import writer_node
    from tests.conftest import _create_database

    await _create_database(graph_driver, TENANT)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(PACKS)))

    async def sync(node: str, *rows: dict[str, Any]) -> None:
        with writer_node(node):
            result = await handle_sync(TENANT, {"entity_type": "stations", "batch": list(rows)})
        assert result["status"] == "success", result

    await sync(
        ODOO_NODE,
        observed(ZERO, 1, title="Zero", max_load=0.0),
        observed(ABSENT, 1, title="Absent"),
        observed(CONFLICT, 1, title="Conflict", max_load=300.0),
        observed(PLAIN, 1, title="Plain", max_load=300.0),
    )
    await sync(EIE_NODE, enriched(CONFLICT, 2, max_load=800.0))  # contradicts the observed 300
    yield
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


async def _match() -> dict[str, Any]:
    from engine.handlers import handle_match

    return await handle_match(TENANT, copy.deepcopy(REQUEST))


def _by_id(response: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["candidate"]["station_id"]: row for row in response["candidates"]}


def _ranking(response: dict[str, Any]) -> list[tuple[str, Any]]:
    return [(row["candidate"]["station_id"], row["score"]) for row in response["candidates"]]


@pytest.mark.asyncio
@pytest.mark.usefixtures("stations")
async def test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row(graph_driver: Any) -> None:
    """A known zero and an absent value are distinct; the conflicting case is a CHARACTERIZATION of P04-(2).

    Known zero (``st-zero``): ``load_headroom`` is known (``dimension_known`` true), contributes 0.0,
    and is not missing evidence. Absent (``st-absent``): ``load_headroom`` is unknown, contributes
    nothing, and is listed in ``missing_evidence``.

    Conflicting (``st-conflict``), census gap P04-(2): there is no conflict carrier in sync or match
    today. The row is indistinguishable from its uncontested twin ``st-plain`` (observed 300,
    never contradicted): the observed 300 that precedence kept is scored, nothing marks the
    contradicting enriched 800, and every field except the candidate itself is equal. Under the fix (a cross-owner conflict carrier) the
    assertion would be: the row marks ``load_headroom`` as conflicting (for example in a
    ``conflicting_evidence`` list) and does not present its contribution as uncontested support.
    """
    rows = _by_id(await _match())
    zero, absent, conflict = rows[ZERO], rows[ABSENT], rows[CONFLICT]

    assert zero["dimension_known"]["load_headroom"] is True, zero
    assert [(c["feature_id"], c["contribution"]) for c in zero["feature_contributions"]] == [("load_headroom", 0.0)]
    assert zero["missing_evidence"] == [], zero

    assert absent["dimension_known"]["load_headroom"] is False, absent
    assert absent["feature_contributions"] == [], absent
    assert absent["missing_evidence"] == ["load_headroom"], absent

    assert (zero["score"], absent["score"]) == (0.0, 0.0)  # equal scores, distinct representations

    # Characterization of P04-(2): the contradiction is invisible in the row.
    [stored] = await graph_driver.execute_query(
        cypher="MATCH (s:Station {station_id: $id}) RETURN s.max_load AS v, s.max_load_provenance AS p",
        parameters={"id": CONFLICT},
        database=TENANT,
    )
    assert (stored["v"], stored["p"]) == (300.0, OBSERVED)
    assert conflict["dimension_known"]["load_headroom"] is True, conflict
    assert conflict["missing_evidence"] == [], conflict
    assert [c["feature_id"] for c in conflict["feature_contributions"]] == ["load_headroom"]
    plain = rows[PLAIN]
    # Identity and position aside (the twins tie; rank follows id order), every field is equal.
    without_candidate = [{k: v for k, v in row.items() if k not in {"candidate", "rank"}} for row in (conflict, plain)]
    assert json.dumps(without_candidate[0], sort_keys=True, default=str) == json.dumps(
        without_candidate[1], sort_keys=True, default=str
    )  # no field tells the contested value from the uncontested one
    assert not any("conflict" in key for key in conflict), sorted(conflict)


@pytest.mark.asyncio
@pytest.mark.usefixtures("stations")
async def test_p04_a_null_passed_gate_is_named_in_the_row_with_the_marker_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """``st-absent`` passes ``load_threshold`` only because its ``max_load`` is null; the marker names it."""
    monkeypatch.setattr(settings, "match_null_pass_gate_marker_enabled", True)
    rows = _by_id(await _match())
    assert rows[ABSENT]["null_passed_gates"] == ["load_threshold"], rows[ABSENT]
    assert rows[ZERO]["null_passed_gates"] == [], rows[ZERO]  # 0 >= 0: passed on a known value
    assert rows[CONFLICT]["null_passed_gates"] == [], rows[CONFLICT]
    assert rows[PLAIN]["null_passed_gates"] == [], rows[PLAIN]


@pytest.mark.asyncio
@pytest.mark.usefixtures("stations")
async def test_p04_the_marker_changes_no_candidate_score_or_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flag off: no marker key at all. Flag on: the same candidates, scores and order, plus the marker."""
    monkeypatch.setattr(settings, "match_null_pass_gate_marker_enabled", False)
    off = await _match()
    assert not any("null_passed_gates" in row for row in off["candidates"]), off["candidates"]
    monkeypatch.setattr(settings, "match_null_pass_gate_marker_enabled", True)
    on = await _match()
    assert (
        _ranking(on)
        == _ranking(off)
        == [(CONFLICT, pytest.approx(LOAD_300)), (PLAIN, pytest.approx(LOAD_300)), (ABSENT, 0.0), (ZERO, 0.0)]
    )
    stripped = [{k: v for k, v in row.items() if k != "null_passed_gates"} for row in on["candidates"]]
    assert json.dumps(stripped, sort_keys=True, default=str) == json.dumps(
        off["candidates"], sort_keys=True, default=str
    )
