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

import asyncio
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
    withdrawal = _withdraw_row(KEPT, 2)
    with pytest.raises(ValidationError, match="unsupported keys"):
        await _sync(withdrawal)
    versioned_assertion = _assert_row(WITHDRAWN, version=1)
    with pytest.raises(ValidationError, match="unsupported keys"):
        await _sync(versioned_assertion)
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


# ── Auditor findings (independent audit of #666 @ 054b37f; failing by design until fixed) ──
#
# A-1 (ordering, SPEC "Apply": a change applies only when strictly greater): the
#     apply statement's version guard is a plain read, so a concurrent request that
#     read the edge before a newer change committed still writes. A stale
#     withdrawal then regresses ``evidence_version`` below an acknowledged newer
#     one, and a duplicate withdrawal re-stamps ``_withdrawn_at`` while both are
#     acked ``withdrawn``. The interleaving is forced deterministically below; the
#     same result occurs unforced (2 of 12 plain ``asyncio.gather`` races).
# A-2 (hand-off contract, EVIDENCE.md: the ack keeps "today's ... created_count
#     and replayed_count"): under the flag these count input indexes, not edges, so
#     an identical repeated row reports two creations for one edge, where today's
#     path (and the flag-off path) reports one.
#
# Product code is not changed by the auditor. Builder: do not edit, move or delete these tests.


class _PausingTx:
    """Wraps one write transaction; lets the test order the first request's two reads against the second's write."""

    def __init__(self, tx: Any, plan: dict[str, Any]) -> None:
        self._tx = tx
        self._plan = plan
        self._role: str | None = None

    async def run(self, query: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        params = params or {}
        if self._role is None and "batch" in params:
            roles = self._plan["roles"]
            if roles is None:
                # Same version on both sides: the first request to read is the late one.
                self._role = "late" if not self._plan["arrived"] else "early"
                self._plan["arrived"].append(self._role)
            else:
                self._role = roles.get(params["batch"][0].get("evidence_version"))
        if self._role == "late" and "changes" not in params:
            result = await self._tx.run(query, params, **kwargs)
            self._plan["late_prechecked"].set()
            return result
        if self._role == "late" and "changes" in params:
            # Read the edge only once the early request holds its uncommitted write.
            await self._plan["early_applied"].wait()
            return await self._tx.run(query, params, **kwargs)
        if self._role == "early" and "changes" not in params:
            await self._plan["late_prechecked"].wait()
            return await self._tx.run(query, params, **kwargs)
        if self._role == "early" and "changes" in params:
            result = await self._tx.run(query, params, **kwargs)
            # `run` returns on the RUN header, before the statement has executed, so the early
            # request may not yet hold the edge's write lock. Peeking the first record waits for
            # the statement to execute (and for the lock) without consuming what the engine reads.
            await result.peek()
            self._plan["early_applied"].set()
            # Keep the write uncommitted while the late request's guard reads the edge.
            await asyncio.sleep(1.5)
            return result
        return await self._tx.run(query, params, **kwargs)


def _interleave(graph: Any, monkeypatch: pytest.MonkeyPatch, *, early: int, late: int) -> None:
    plan: dict[str, Any] = {
        "roles": {early: "early", late: "late"} if early != late else None,
        "arrived": [],
        "late_prechecked": asyncio.Event(),
        "early_applied": asyncio.Event(),
    }
    original = graph.execute_write

    async def execute_write(write: Any = None, *args: Any, **kwargs: Any) -> Any:
        if callable(write):
            return await original(lambda tx: write(_PausingTx(tx, plan)), *args, **kwargs)
        return await original(write, *args, **kwargs)

    monkeypatch.setattr(graph, "execute_write", execute_write)


async def test_audit_a1_a_stale_withdrawal_racing_a_newer_one_never_regresses_the_version(
    graph: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = "evidence:odoo:race-regress"
    assert _outcomes(await _sync(_assert_row(ref))) == [(ref, "created")]

    _interleave(graph, monkeypatch, early=3, late=2)
    newer, stale = await asyncio.gather(
        _sync(_withdraw_row(ref, 3)), _sync(_withdraw_row(ref, 2)), return_exceptions=True
    )

    assert isinstance(newer, dict), newer
    assert _outcomes(newer) == [(ref, "withdrawn")]
    edge = (await _edges(graph))[ref]
    violations = []
    # v3 was acknowledged as applied: the stored version must never go back below it.
    if edge["evidence_version"] != 3 or edge["_withdrawn_version"] != 3:
        violations.append(f"stored version regressed: {edge['evidence_version']}/{edge['_withdrawn_version']}")
    # v2 is lower than the acknowledged v3: it must not also be acknowledged as applied.
    if isinstance(stale, dict) and _outcomes(stale) != [(ref, "stale_evidence_version")]:
        violations.append(f"stale v2 acknowledged as {stale['relationship_rows']}")
    assert not violations, violations


async def test_audit_a1_a_concurrent_duplicate_withdrawal_is_idempotent(
    graph: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = "evidence:odoo:race-duplicate"
    assert _outcomes(await _sync(_assert_row(ref))) == [(ref, "created")]

    _interleave(graph, monkeypatch, early=2, late=2)
    results = await asyncio.gather(_sync(_withdraw_row(ref, 2)), _sync(_withdraw_row(ref, 2)), return_exceptions=True)
    stamps = [r for r in results if not isinstance(r, dict)]
    assert not stamps, stamps
    outcomes = sorted(o for r in results for _, o in _outcomes(r))
    # Exactly one withdrawal happened; the duplicate is withdrawal_not_newer (contract v1).
    assert outcomes == ["withdrawal_not_newer", "withdrawn"], results


async def test_audit_a2_flag_on_ack_counts_edges_like_todays_path(graph: Any) -> None:
    ref = "evidence:odoo:dup-ack"
    result = await _sync(_assert_row(ref), _assert_row(ref))

    assert len(await _edges(graph)) == 1
    # Today's path (and this branch with the flag off) reports created_count 1 here.
    assert result["created_count"] == 1, result
    assert result["replayed_count"] == 0, result

    again = await _sync(_assert_row(ref), _assert_row(ref), _assert_row("evidence:odoo:dup-ack-new"))
    # Today's path: one edge replayed, one created.
    assert (again["created_count"], again["replayed_count"]) == (1, 1), again
