"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, plasticos, feedback-loop, two-writer, isolation, qualification]
owner: engine-team
status: active
--- /L9_META ---

What the ``l9-ops`` 0.12.0 pack brings into a CEG that also serves PlasticOS, measured before its approval: the
feedback loop, and the two settings that matter since ``Repository`` declares ``line_provenance``. The packs are the
bytes offered for approval and the bytes production declares; the settings are those of ``.l9/deployment.yaml``.
Evidence: docs/campaigns/l9-domain-operationalization-01-12-26-26/DOMAIN-QUALIFICATION.md.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from engine.sync.writer_context import writer_node
from tests.fixtures.two_tenants import (
    L9_OPS,
    PLASTICOS,
    comparable,
    deployed,
    last_write,
    reviewed_0_12,
    running,
    stored,
)
from tests.integration.test_l9_ops_currentness import _lower
from tests.integration.test_l9_ops_currentness_isolation import REQUESTS, _batches
from tests.integration.test_l9_ops_feedback_loop import _expected_providers, _materialize, _payloads, _verify_run
from tests.unit.test_lower_topology_packets import ALPHA, BETA, CAP_CMD, CAP_ROUTE

pytestmark = pytest.mark.integration

FIRST, SECOND = "sync_provenance_precedence_enabled", "sync_writer_scoped_line_delete_enabled"
FEED = "topology-feed"


def _packs(l9_ops: bytes | None = None) -> dict[str, bytes]:
    return {L9_OPS: l9_ops or reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}


async def _load(tenant: str, batches: list[dict[str, Any]], writer: str | None = None) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    with writer_node(writer):
        return [await handle_sync(tenant, copy.deepcopy(batch)) for batch in batches]


async def _plasticos_answers() -> list[dict[str, Any]]:
    from engine.handlers import handle_match

    return [
        comparable(await handle_match(PLASTICOS, {"query": query, "match_direction": direction, "top_n": 50}))
        for direction, query in REQUESTS
    ]


# ── The feedback loop ────────────────────────────────────────────────────────


async def test_outcomes_make_proposals_and_change_no_answer_and_nothing_of_plasticos(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    from engine.handlers import handle_match

    payloads = _payloads()
    expected = _expected_providers(payloads)
    repositories = sorted({name for names in expected.values() for name in names})

    async def answers() -> list[dict[str, Any]]:
        asked = [("capability_providers", {"capability_kind": kind}) for kind in sorted(expected)]
        asked += [("repository_references", {"repository_id": name}) for name in repositories]
        return [
            comparable(await handle_match(L9_OPS, {"query": query, "match_direction": direction, "top_n": 50}))
            for direction, query in asked
        ]

    async with running(graph_driver, neo4j_container, tmp_path, _packs()):
        await _materialize(payloads)
        await _load(PLASTICOS, _batches())
        before, plasticos_before = await answers(), await _plasticos_answers()
        facts = await stored(graph_driver, L9_OPS)
        written = await last_write(graph_driver, PLASTICOS)
        assert any(answer["candidates"] for answer in before)

        tally: dict[str, Any] = {"recorded": 0, "recalculated_at": None, "applied": False}
        for run in ("qualify-a", "qualify-b"):
            await _verify_run(run, expected, tally)
        assert tally["recorded"] > 20
        assert tally["recalculated_at"] is not None
        assert tally["applied"] is False

        assert await answers() == before  # repositories, order, scores, dimensions and weights
        after = await stored(graph_driver, L9_OPS)
        assert [row for row in facts if row not in set(after)] == []  # no fact changed
        added = {row.split('"')[1] for row in after if row not in set(facts)}
        assert "DimensionWeightChange" in added
        assert "DimensionWeight" not in added  # a weight that match would read exists only after a person applies one
        changes = await graph_driver.execute_query(
            cypher="MATCH (c:DimensionWeightChange) RETURN collect(DISTINCT c.applied) AS applied",
            parameters={},
            database=L9_OPS,
        )
        assert changes[0]["applied"] == [False]

        assert await last_write(graph_driver, PLASTICOS) == written  # not one transaction
        assert await _plasticos_answers() == plasticos_before


# ── The two settings of the two-writer contract ──────────────────────────────


async def test_with_both_off_a_load_is_the_load_of_the_deployed_pack(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    graphs = []
    for name, pack in {"0.12": reviewed_0_12(), "0.8": deployed(L9_OPS)}.items():
        async with running(graph_driver, neo4j_container, tmp_path / name, _packs(pack)) as ceg:
            assert ceg._domain_loader.list_domains() == [L9_OPS, PLASTICOS]
            acks = await _load(L9_OPS, _payloads())
            assert all(ack["status"] == "success" and ack["synced_count"] for ack in acks)
            graphs.append((acks, await stored(graph_driver, L9_OPS)))
    assert graphs[0] == graphs[1]


@pytest.mark.parametrize("pack", ["0.12", "0.8"])
async def test_with_the_first_alone_ceg_starts_and_serves_no_domain_that_declares_the_marker(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, pack: str
) -> None:
    """It does not refuse to start. PlasticOS declares the marker as well, so it is not served either."""
    from engine.config.loader import DomainNotFoundError

    packs = _packs(reviewed_0_12() if pack == "0.12" else deployed(L9_OPS))
    async with running(graph_driver, neo4j_container, tmp_path, packs, switches={FIRST: True}) as ceg:
        assert ceg._domain_loader.list_domains() == ([] if pack == "0.12" else [L9_OPS])
        assert ceg.schema_ready
        batches = _batches()[:1]
        with pytest.raises(DomainNotFoundError, match="line_provenance"):
            await _load(PLASTICOS, batches)


def test_the_second_alone_is_refused_at_start() -> None:
    from engine.config.settings import Settings

    with pytest.raises(ValueError, match=f"{SECOND} requires {FIRST}"):
        Settings(**{SECOND: True})


async def test_with_both_on_the_feed_as_it_is_loads_no_repository_and_is_answered_success(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    """The lowering sends no marker. Each repository row is refused in ``rows``; ``status`` stays success."""
    (tmp_path / "lowered").mkdir()
    load = _lower(tmp_path / "lowered", 10, {ALPHA: {"provides": [CAP_CMD, CAP_ROUTE]}, BETA: {"provides": [CAP_CMD]}})
    repositories = [b for b in load.batches if b["entity_type"] == "repositories"]
    switches: dict[str, Any] = {FIRST: True, SECOND: True, "sync_writer_node_provenance": {FEED: "observed"}}

    async def refused(batches: list[dict[str, Any]], writer: str | None) -> set[str]:
        acks = await _load(L9_OPS, batches, writer)
        assert {(ack["status"], ack["synced_count"]) for ack in acks} == {("success", 0)}
        return {row["reason"] for ack in acks for row in ack["rows"]}

    async with running(graph_driver, neo4j_container, tmp_path / "packs", _packs(), switches=switches):
        assert await refused(repositories, None) == {"writer_node_unmapped"}
        assert await refused(repositories, FEED) == {"line_provenance_absent"}
        assert await stored(graph_driver, L9_OPS) == []
        # PlasticOS, from a writer that is not mapped, is refused in the same way.
        (sites,) = [b for b in _batches() if b["entity_type"] == "facilities"][:1]
        (ack,) = await _load(PLASTICOS, [sites])
        assert (ack["synced_count"], {row["reason"] for row in ack["rows"]}) == (0, {"writer_node_unmapped"})

        # What it takes: the row's marker, and a marker for each value that declares its own.
        for batch in repositories:
            for row in batch["batch"]:
                row["line_provenance"] = "observed"
        last = repositories[-1]
        assert await refused([last], FEED) == {"node_provenance_not_observed"}
        for row in last["batch"]:
            row |= {"revision_provenance": "observed", "packet_id_provenance": "observed"}
        (ack,) = await _load(L9_OPS, [last], FEED)
        assert (ack["synced_count"], ack["rows"]) == (2, [])
