"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, plasticos, withdrawal, fact-status, two-writer, qualification]
owner: engine-team
status: active
--- /L9_META ---

Two things the load lane left open: a second writer that states a relation the Topology feed states too, and a trade
PlasticOS would withdraw. Every repository and site is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.sync.writer_context import writer_node
from tests.fixtures.two_tenants import (
    ALL_ON,
    L9_OPS,
    PLASTICOS,
    deployed,
    last_write,
    reviewed_0_12,
    running,
)
from tests.integration.test_l9_ops_currentness import _lower, _match, _states
from tests.integration.test_l9_ops_currentness_isolation import _batches
from tests.unit.test_lower_topology_packets import ALPHA, CAP_CMD, CAP_UNRECORDED

pytestmark = pytest.mark.integration

FEED, OTHER = "topology-feed", "other-writer"


async def _send(tenant: str, writer: str | None, *payloads: dict[str, Any]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    with writer_node(writer):
        return [await handle_sync(tenant, payload) for payload in payloads]


def _provides(ref: str, **more: Any) -> dict[str, Any]:
    row = {"from_id": ALPHA, "to_id": CAP_CMD, "evidence_ref": ref, "evidence_version": 1, "confidence": 0.9}
    row |= {"source_ref": "synthetic", "assertion_status": "observed", "polarity": "positive"}
    return {"entity_type": "provides", "batch": [row | more]}


def _withdraw(edge_type: str, entity_type: str, row: dict[str, Any], version: int) -> dict[str, Any]:
    kept = {key: row[key] for key in ("from_id", "to_id", "evidence_ref")}
    ending = {"relationship_type": edge_type, "evidence_version": version, "op": "withdraw"}
    return {"entity_type": entity_type, "batch": [kept | ending | {"reason": "source_invalidated"}]}


async def test_a_second_writer_keeps_its_own_statement_and_cannot_end_the_feeds(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    (tmp_path / "lowered").mkdir()
    first = _lower(tmp_path / "lowered", 10, {ALPHA: {"provides": [CAP_CMD, CAP_UNRECORDED]}})
    second = _lower(tmp_path / "lowered", 11, {ALPHA: {"provides": [CAP_UNRECORDED]}}, first)
    packs = {L9_OPS: reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}
    switches = {"domain_setting_overrides": {L9_OPS: ALL_ON}}
    async with running(graph_driver, neo4j_container, tmp_path / "packs", packs, switches=switches):
        await _send(L9_OPS, FEED, *first.batches)
        (fed,) = [
            r for p in first.batches if p["entity_type"] == "provides" for r in p["batch"] if r["to_id"] == CAP_CMD
        ]

        # It cannot end the feed's statement, however new its version.
        (ack,) = await _send(L9_OPS, OTHER, _withdraw("PROVIDES", "provides", fed, 2_000_000_000))
        assert [row["outcome"] for row in ack["relationship_rows"]] == ["withdrawal_not_owner"]
        assert _states(await _match()) == {ALPHA: "confirmed"}

        # Its own statement of the same relation is an edge of its own beside the feed's.
        (ack,) = await _send(L9_OPS, OTHER, _provides("other:1"))
        assert [row["outcome"] for row in ack["relationship_rows"]] == ["created"]
        answer = await _match()
        assert _states(answer) == {ALPHA: "confirmed"}
        assert len(answer["candidates"]) == 1

        # The feed ends the fact. The other statement stands, so it is not retired; no packet states it, so not confirmed.
        await _send(L9_OPS, FEED, *second.batches, *second.withdrawals)
        assert _states(await _match()) == {ALPHA: "unconfirmed"}
        other = _provides("other:1")["batch"][0]
        (ack,) = await _send(L9_OPS, FEED, _withdraw("PROVIDES", "provides", other, 2))
        assert [row["outcome"] for row in ack["relationship_rows"]] == ["withdrawal_not_owner"]
        await _send(L9_OPS, OTHER, _withdraw("PROVIDES", "provides", other, 2))
        assert _states(await _match()) == {ALPHA: "retired"}


async def test_a_trade_plasticos_withdraws_is_refused_while_its_setting_is_off(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    """The control case: ``l9-ops`` has withdrawal, PlasticOS has not. The row is refused whole and nothing is written."""
    from engine.handlers import ValidationError

    packs = {L9_OPS: reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}
    switches = {"domain_setting_overrides": {L9_OPS: ALL_ON}}
    async with running(graph_driver, neo4j_container, tmp_path, packs, switches=switches):
        await _send(PLASTICOS, None, *_batches())
        (trade, *_) = [p["batch"][0] for p in _batches() if p["entity_type"] == "transacted-with"]
        ending = _withdraw("TRANSACTED_WITH", "transacted-with", trade, 2)
        written = await last_write(graph_driver, PLASTICOS)
        with pytest.raises(ValidationError, match="unsupported keys"):
            await _send(PLASTICOS, None, ending)
        assert await last_write(graph_driver, PLASTICOS) == written
