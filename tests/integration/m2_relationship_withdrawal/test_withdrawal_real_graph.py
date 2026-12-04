"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, relationship, evidence, withdrawal, scoring, m2-l9]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/m2_relationship_withdrawal/test_withdrawal_real_graph.py
M2-L9 (relationship-evidence withdrawal contract v1, CEG side) against a real Neo4j.

The tenant is the repository's synthetic ``cheese-aging`` verification domain,
copied under a new id with one relationship sync endpoint added for an edge its
ontology already declares (as ``tests/integration/test_graph_evidence_score.py``
does). Two evidence_refs link the same two nodes; withdrawing one must leave the
other untouched and scoring must stop counting only the withdrawn one.

Acceptance ids: L9-1 (independent edge untouched, scoring stops counting),
L9-2 (version and owner refusals, idempotent duplicate), L9-3 (reinstatement),
L9-4 (nothing deleted, history fields present), L9-5 (flag off is today's
behaviour, byte for byte).
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from engine.handlers import ValidationError, _require_deps, handle_score, handle_sync, init_dependencies
from engine.scoring.graph_evidence import GraphEvidenceBinding, approved_relevance_from_spec
from engine.state import get_state
from engine.sync.writer_context import writer_node
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.integration

TENANT = "it-m2-l9-withdrawal"
SOURCE = "cheese-aging"
EDGE_TYPE = "TENDED_BY"
EDGE_ENTITY = "tended-by"
SUBJECT = "creamery.cave:101"
OTHER_SUBJECT = "creamery.cave:102"
OBJECT = "creamery.affineur:7"
KEPT = "evidence:odoo:assoc-1"
WITHDRAWN = "evidence:odoo:assoc-2"
WRITER = "odoo-node-a"
OTHER_WRITER = "eie-node-b"


@pytest.fixture(scope="module")
def domains_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("m2-l9-domains")
    spec = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / SOURCE / "spec.yaml").read_text())
    spec["domain"]["id"] = TENANT
    spec["domain"]["version"] = "1.0.0-reviewed"
    for edge in spec["ontology"]["edges"]:
        if edge["type"] == EDGE_TYPE:
            edge["evidencerelevance"] = 1.0
    spec["sync"]["endpoints"] += [
        {
            "method": "POST",
            "batchstrategy": "UNWINDMERGE",
            "path": "/v1/sync/affineurs",
            "targetnode": "Affineur",
            "idproperty": "affineur_id",
        },
        {
            "method": "POST",
            "batchstrategy": "UNWINDMERGE",
            "path": f"/v1/sync/{EDGE_ENTITY}",
            "targetedge": EDGE_TYPE,
            "fromnode": "AgingCave",
            "tonode": "Affineur",
        },
    ]
    (root / TENANT).mkdir()
    (root / TENANT / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    for extra in (SYNTHETIC_DOMAINS_ROOT / SOURCE).iterdir():
        if extra.name != "spec.yaml" and extra.is_file():
            shutil.copy(extra, root / TENANT / extra.name)
    return root


async def _wipe(driver: GraphDriver) -> None:
    await driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


@pytest_asyncio.fixture
async def graph(
    graph_driver: GraphDriver, domains_root: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[GraphDriver, None]:
    monkeypatch.setattr(settings, "relationship_sync_enabled", True)
    # On main the setting does not exist; the tests then fail on behaviour (the new keys are refused), not here.
    if "relationship_withdrawal_enabled" in type(settings).model_fields:
        monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    await graph_driver.execute_query(f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", database="system")
    await _wipe(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(domains_root)))
    await handle_sync(
        TENANT, {"entity_type": "aging-caves", "batch": [{"cave_id": SUBJECT}, {"cave_id": OTHER_SUBJECT}]}
    )
    await handle_sync(TENANT, {"entity_type": "affineurs", "batch": [{"affineur_id": OBJECT}]})
    yield graph_driver
    await _wipe(graph_driver)
    get_state().reset()


def _assert_row(evidence_ref: str, version: int | None = 1, **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "from_id": SUBJECT,
        "to_id": OBJECT,
        "evidence_ref": evidence_ref,
        "source_ref": f"odoo:res.partner.facility:{evidence_ref}",
        "confidence": 0.9 if evidence_ref == WITHDRAWN else 0.5,
        "assertion_status": "observed",
        "polarity": "positive",
    }
    if version is not None:
        row["evidence_version"] = version
    row.update(overrides)
    return row


def _withdraw_row(
    evidence_ref: str, version: int, reason: str = "facility_deactivated", **overrides: Any
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "relationship_type": EDGE_TYPE,
        "evidence_ref": evidence_ref,
        "from_id": SUBJECT,
        "to_id": OBJECT,
        "evidence_version": version,
        "op": "withdraw",
        "reason": reason,
    }
    row.update(overrides)
    return row


async def _sync(*rows: dict[str, Any], writer: str | None = WRITER) -> dict[str, Any]:
    with writer_node(writer):
        return await handle_sync(TENANT, {"entity_type": EDGE_ENTITY, "batch": list(rows)})


async def _edges(driver: GraphDriver) -> dict[str, dict[str, Any]]:
    rows = await driver.execute_query(
        f"MATCH (:AgingCave)-[r:{EDGE_TYPE}]->(:Affineur) RETURN properties(r) AS props", database=TENANT
    )
    return {row["props"]["evidence_ref"]: row["props"] for row in rows}


async def _score(driver: GraphDriver) -> dict[str, Any]:
    _, loader = _require_deps()
    binding = GraphEvidenceBinding(
        driver, approved_relevance_from_spec(loader.load_domain(TENANT)), relationship_types=(EDGE_TYPE,)
    )
    result = await handle_score(TENANT, {"entity_refs": [SUBJECT], "top_n": 1}, binding=binding)
    assert result["status"] == "ok"
    [entity] = result["scored"] + result["abstained"]
    return entity


def _outcomes(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [(row["evidence_ref"], row["outcome"]) for row in result["relationship_rows"]]


async def _two_supported_edges(driver: GraphDriver) -> None:
    result = await _sync(_assert_row(KEPT), _assert_row(WITHDRAWN))
    assert _outcomes(result) == [(KEPT, "created"), (WITHDRAWN, "created")]
    entity = await _score(driver)
    # The withdrawn-to-be edge carries the higher confidence, so it is the one scoring counts.
    assert entity["score"] == pytest.approx(90.0)
    assert entity["qualifying_evidence_refs"] == [KEPT, WITHDRAWN]


# ── L9-1 ───────────────────────────────────────────────────────────────────────


async def test_l9_1_withdrawing_one_evidence_ref_leaves_the_other_and_scoring_stops_counting_it(
    graph: GraphDriver,
) -> None:
    await _two_supported_edges(graph)
    kept_before = (await _edges(graph))[KEPT]

    result = await _sync(_withdraw_row(WITHDRAWN, 2))

    assert result["status"] == "success"
    assert _outcomes(result) == [(WITHDRAWN, "withdrawn")]
    edges = await _edges(graph)
    assert edges[KEPT] == kept_before
    assert edges[WITHDRAWN]["_withdrawn"] is True
    entity = await _score(graph)
    assert entity["score"] == pytest.approx(50.0)
    assert entity["qualifying_evidence_refs"] == [KEPT]


# ── L9-2 ───────────────────────────────────────────────────────────────────────


async def test_l9_2_equal_version_is_withdrawal_not_newer_and_changes_nothing(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    before = await _edges(graph)
    result = await _sync(_withdraw_row(WITHDRAWN, 1))
    assert _outcomes(result) == [(WITHDRAWN, "withdrawal_not_newer")]
    assert await _edges(graph) == before


async def test_l9_2_lower_version_is_stale_evidence_version(graph: GraphDriver) -> None:
    await _sync(_assert_row(KEPT), _assert_row(WITHDRAWN, version=5))
    before = await _edges(graph)
    result = await _sync(_withdraw_row(WITHDRAWN, 3))
    assert _outcomes(result) == [(WITHDRAWN, "stale_evidence_version")]
    [row] = result["relationship_rows"]
    assert (row["stored_version"], row["incoming_version"]) == (5, 3)
    assert await _edges(graph) == before


async def test_l9_2_absent_edge_is_withdrawal_evidence_not_found(graph: GraphDriver) -> None:
    await _sync(_assert_row(KEPT))
    before = await _edges(graph)
    result = await _sync(_withdraw_row("evidence:odoo:never-asserted", 2))
    assert _outcomes(result) == [("evidence:odoo:never-asserted", "withdrawal_evidence_not_found")]
    # The same evidence_ref named on other endpoints is not the recorded edge either.
    result = await _sync(_withdraw_row(KEPT, 2, from_id=OTHER_SUBJECT))
    assert _outcomes(result) == [(KEPT, "withdrawal_evidence_not_found")]
    assert await _edges(graph) == before


async def test_l9_2_other_writer_is_withdrawal_not_owner(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    before = await _edges(graph)
    assert before[WITHDRAWN]["_asserted_by"] == WRITER
    result = await _sync(_withdraw_row(WITHDRAWN, 2), writer=OTHER_WRITER)
    assert _outcomes(result) == [(WITHDRAWN, "withdrawal_not_owner")]
    result = await _sync(_withdraw_row(WITHDRAWN, 2), writer=None)
    assert _outcomes(result) == [(WITHDRAWN, "withdrawal_not_owner")]
    assert await _edges(graph) == before


async def test_l9_2_duplicate_withdrawal_is_idempotent(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    first = await _sync(_withdraw_row(WITHDRAWN, 2))
    after_first = await _edges(graph)
    second = await _sync(_withdraw_row(WITHDRAWN, 2))
    assert _outcomes(first) == [(WITHDRAWN, "withdrawn")]
    assert _outcomes(second) == [(WITHDRAWN, "withdrawal_not_newer")]
    assert await _edges(graph) == after_first


async def test_l9_2_malformed_row_is_refused_alone(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    result = await _sync(
        _withdraw_row(WITHDRAWN, 2, reason="because"),
        _withdraw_row(KEPT, 2),
    )
    assert _outcomes(result) == [(WITHDRAWN, "withdrawal_row_invalid"), (KEPT, "withdrawn")]
    edges = await _edges(graph)
    assert "_withdrawn" not in edges[WITHDRAWN]
    assert edges[KEPT]["_withdrawn"] is True


# ── L9-3 ───────────────────────────────────────────────────────────────────────


async def test_l9_3_strictly_greater_reassertion_reinstates_and_scoring_counts_it_again(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    await _sync(_withdraw_row(WITHDRAWN, 2))

    not_newer = await _sync(_assert_row(WITHDRAWN, version=2))
    assert _outcomes(not_newer) == [(WITHDRAWN, "assertion_not_newer")]
    assert (await _edges(graph))[WITHDRAWN]["_withdrawn"] is True

    result = await _sync(_assert_row(WITHDRAWN, version=3))
    assert _outcomes(result) == [(WITHDRAWN, "reinstated")]
    edge = (await _edges(graph))[WITHDRAWN]
    assert edge["evidence_version"] == 3
    assert not {"_withdrawn", "_withdrawn_version", "_withdrawn_reason", "_withdrawn_at"} & set(edge)
    entity = await _score(graph)
    assert entity["score"] == pytest.approx(90.0)
    assert entity["qualifying_evidence_refs"] == [KEPT, WITHDRAWN]


# ── L9-4 ───────────────────────────────────────────────────────────────────────


async def test_l9_4_nothing_is_deleted_and_history_fields_are_present(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    nodes_before = await graph.execute_query("MATCH (n) RETURN count(n) AS n", database=TENANT)
    await _sync(_withdraw_row(WITHDRAWN, 2, reason="partner_merged"))
    nodes_after = await graph.execute_query("MATCH (n) RETURN count(n) AS n", database=TENANT)
    assert nodes_after == nodes_before
    edges = await _edges(graph)
    assert set(edges) == {KEPT, WITHDRAWN}
    edge = edges[WITHDRAWN]
    assert edge["_withdrawn"] is True
    assert edge["_withdrawn_version"] == 2
    assert edge["evidence_version"] == 2
    assert edge["_withdrawn_reason"] == "partner_merged"
    assert isinstance(edge["_withdrawn_at"], str)
    assert edge["_withdrawn_at"]
    # The asserted evidence itself is still on the edge.
    assert edge["source_ref"] == f"odoo:res.partner.facility:{WITHDRAWN}"
    assert edge["confidence"] == pytest.approx(0.9)


# ── L9-5 ───────────────────────────────────────────────────────────────────────


async def test_l9_5_flag_off_keeps_todays_relationship_sync_ack_and_score(
    graph: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", False)
    legacy = dict(_assert_row(KEPT, version=None))
    result = await _sync(legacy)
    assert result == {
        "status": "success",
        "entity_type": EDGE_ENTITY,
        "synced_count": 1,
        "created_count": 1,
        "replayed_count": 0,
    }
    edge = (await _edges(graph))[KEPT]
    assert "_asserted_by" not in edge
    assert "evidence_version" not in edge
    # The new keys stay unknown keys: refused with today's message, nothing written.
    with pytest.raises(ValidationError, match="unsupported keys"):
        await _sync(_withdraw_row(KEPT, 2))
    with pytest.raises(ValidationError, match="unsupported keys"):
        await _sync(_assert_row(WITHDRAWN, version=1))
    assert set(await _edges(graph)) == {KEPT}
    entity = await _score(graph)
    assert entity["score"] == pytest.approx(50.0)


async def test_review_identical_duplicate_rows_are_each_acknowledged(graph: GraphDriver) -> None:
    await _two_supported_edges(graph)
    result = await _sync(_withdraw_row(WITHDRAWN, 2), _withdraw_row(KEPT, 2), _withdraw_row(WITHDRAWN, 2))
    assert [(row["index"], row["evidence_ref"], row["outcome"]) for row in result["relationship_rows"]] == [
        (0, WITHDRAWN, "withdrawn"),
        (1, KEPT, "withdrawn"),
        (2, WITHDRAWN, "withdrawn"),
    ]
    assert result["synced_count"] == 3
