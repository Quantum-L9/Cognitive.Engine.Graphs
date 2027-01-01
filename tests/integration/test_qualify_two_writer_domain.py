"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, plasticos, two-writer, isolation, qualification]
owner: engine-team
status: active
--- /L9_META ---

The two-writer contract on for the process, with ``l9-ops`` outside it (``SYNC_LINE_PROVENANCE_MARKER_ENABLED`` false in
its entry of ``DOMAIN_SETTING_OVERRIDES``) and PlasticOS inside. ``l9-ops`` must store what it stores with the contract
off. PlasticOS must do what v2.9.0 does with the same settings; its digests come from a checkout of v2.9.0.
Evidence: docs/campaigns/l9-domain-operationalization-01-12-26-26/DOMAIN-QUALIFICATION.md.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from engine.sync.writer_context import writer_node
from tests.fixtures import plasticos_record
from tests.fixtures.plasticos_lines import facility_row, line
from tests.fixtures.plasticos_record import digests, record, timeless
from tests.fixtures.two_tenants import ALL_ON, L9_OPS, PLASTICOS, deployed, reviewed_0_12, running, stored, two_loads
from tests.integration.test_qualify_plasticos_isolation import SIMILARITY, _l9_ops_work

pytestmark = pytest.mark.integration

ODOO, ENRICHMENT, FEED = "odoo-plasticos-sync", "enrichment-engine", "l9-ops-topology"
MAPPED: dict[str, Any] = {
    "sync_provenance_precedence_enabled": True,
    "sync_writer_scoped_line_delete_enabled": True,
    "sync_writer_node_provenance": {ODOO: "observed", ENRICHMENT: "enriched"},
}
STATES: dict[str, dict[str, Any]] = {
    "map": MAPPED,
    "map, capture": MAPPED | {"sync_enriched_extension_capture_enabled": True},
}
OUTSIDE = {"domain_setting_overrides": {L9_OPS: ALL_ON | {"SYNC_LINE_PROVENANCE_MARKER_ENABLED": False}}}
GOLDEN: dict[tuple[str, bool], dict[str, str]] = {
    ("map", False): {
        "acks": "3612e9e82ad3a2fe0d2823057fc43f78ee1f82596cb9d6b62d115807063c386f",
        "answers": "b48961d5f98375a8656065deca82988d1e3fea914b31834cd2bcb821d3bba742",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "59e3366f86dbe73d43349b1ec3466b6160857f12155cb12745bacfbd219fae1e",
        "second writer": "1bb88f49eafb0cae705a1209a34a56390d27eff33590138a6691973e3020c363",
        "statements": "dea8d7fdea4baa6b22496c1aee20b545498908d806750c2bc16071df554ac3ea",
        "stored": "0e3928eaa260147bf72bbac027f2736a5e31526e1e25201216c32ba3dab25242",
        "stored after": "73e2b49ccc7d566e5971e3562c9961d3bd3f8970d4ab00b405770f7c33b8eef7",
    },
    ("map", True): {
        "acks": "3612e9e82ad3a2fe0d2823057fc43f78ee1f82596cb9d6b62d115807063c386f",
        "answers": "b48961d5f98375a8656065deca82988d1e3fea914b31834cd2bcb821d3bba742",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "3a5a278ed8cba214d847367d7c2aac2b8dc7b4f2ff1a4187fda4a9d864cd32dd",
        "second writer": "1bb88f49eafb0cae705a1209a34a56390d27eff33590138a6691973e3020c363",
        "statements": "48f857f4582aae1a142169bc3d6e5fda3f77c18f375233bf4ad88d9a8be377dc",
        "stored": "955b83458e514521cb50a4c07c41290cd4c33711f8174c66d25053a42f39bc7a",
        "stored after": "68570e8084ad867750c378ec943e2c786a754000d753e632a8790a24f383d5a1",
    },
    ("map, capture", False): {
        "acks": "ab31b7f5e8d41d62cf4f4bc5e97f4d9ce88decd41f275a5a266f689fa6226adf",
        "answers": "b48961d5f98375a8656065deca82988d1e3fea914b31834cd2bcb821d3bba742",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "59e3366f86dbe73d43349b1ec3466b6160857f12155cb12745bacfbd219fae1e",
        "second writer": "89aadce1d47854897c6396b275a018400d89fa38758c6fd53d3057c2bfd0bc37",
        "statements": "3e2163ff21ef58de90cd1055c017b86eca3f2651768664a898e5b33852e99a20",
        "stored": "0e3928eaa260147bf72bbac027f2736a5e31526e1e25201216c32ba3dab25242",
        "stored after": "e12cc7d33dd51152b2d62ce1c59eb3029571b345bf36a8421f95fc67f475831d",
    },
    ("map, capture", True): {
        "acks": "ab31b7f5e8d41d62cf4f4bc5e97f4d9ce88decd41f275a5a266f689fa6226adf",
        "answers": "b48961d5f98375a8656065deca82988d1e3fea914b31834cd2bcb821d3bba742",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "3a5a278ed8cba214d847367d7c2aac2b8dc7b4f2ff1a4187fda4a9d864cd32dd",
        "second writer": "89aadce1d47854897c6396b275a018400d89fa38758c6fd53d3057c2bfd0bc37",
        "statements": "39b9d731d6cbefcacfce514684baeadc061797eda82412ef652f7ec41a63a03c",
        "stored": "955b83458e514521cb50a4c07c41290cd4c33711f8174c66d25053a42f39bc7a",
        "stored after": "9a881471356711ac3d0a94c89324b9a9ed750ee60c56b114e7da693e06e86dec",
    },
}


async def _graphs(graph_driver: Any, container: dict[str, str], root: Path, loads: Any, **how: Any) -> list[list[str]]:
    """What ``l9-ops`` stores after each of: a load, the same again, the next, its withdrawals, the first again, late."""
    from engine.handlers import handle_sync

    first, second = loads
    packs = {L9_OPS: reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}
    kept = []
    async with running(graph_driver, container, root, packs, switches=how["switches"], fresh=how.get("fresh", True)):
        for batches in (first.batches, first.batches, second.batches, second.withdrawals, first.batches):
            with writer_node(how["writer"]):
                acks = [await handle_sync(L9_OPS, payload) for payload in copy.deepcopy(batches)]
            assert {(ack["status"], ack.get("rows") is None) for ack in acks} == {("success", True)}
            kept.append(await stored(graph_driver, L9_OPS, without=["_withdrawn_at"]))
    return kept


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("writer", [None, FEED, ODOO], ids=["no writer", "unmapped writer", "mapped writer"])
async def test_outside_the_contract_the_feed_stores_what_it_stores_with_the_contract_off(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, *, state: str, writer: str | None
) -> None:
    loads = two_loads(tmp_path / "loads")
    off = {"domain_setting_overrides": {L9_OPS: ALL_ON}}
    expected = await _graphs(graph_driver, neo4j_container, tmp_path / "off", loads, switches=off, writer=writer)
    on = STATES[state] | OUTSIDE
    # The contract comes on over the graph that is there, and the same loads arrive once more: nothing changes.
    over = await _graphs(graph_driver, neo4j_container, tmp_path / "on", loads, switches=on, writer=writer, fresh=False)
    assert over == [expected[-1]] * 5
    # And from the start.
    got = await _graphs(graph_driver, neo4j_container, tmp_path / "on", loads, switches=on, writer=writer)
    assert got == expected
    assert got[0] == got[1]  # the same load again
    assert got[3] == got[4]  # the late one
    assert sum('"_withdrawn": true' in row for row in got[4]) == 16


def _second_writer() -> list[tuple[str, dict[str, Any]]]:
    """PlasticOS' enrichment fills values, adds a line and names a property nobody declared; then it comes late."""

    def row(site: int, version: int, **more: Any) -> dict[str, Any]:
        guessed = [{**line(f"e{site}", code="PP"), "provenance": "enriched", "surprise_line": "x"}]
        kept = {"facility_id": f"res.partner:{site}", "sync_version": version, "line_provenance": "enriched"}
        values = {"lat": 30.5, "lat_provenance": "enriched", "name": "guess", "name_provenance": "enriched"}
        return kept | {"processed_polymers": guessed, "surprise": "new"} | values | more

    batches = [[row(3, 5), row(4, 5)], [row(3, 4, lat=1.0)], [facility_row(3, [line("3")], version=9, name="later")]]
    writers = (ENRICHMENT, ENRICHMENT, ODOO)
    return [(w, {"entity_type": "facilities", "batch": b}) for w, b in zip(writers, batches, strict=True)]


@pytest.mark.parametrize("similarity", [False, True])
@pytest.mark.parametrize("state", STATES)
async def test_plasticos_inside_the_contract_is_what_it_was_in_v2_9_0(
    graph_driver: Any,
    neo4j_container: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    state: str,
    similarity: bool,
) -> None:
    from engine.handlers import handle_sync

    loads = plasticos_record._loads()
    for load in loads:
        if load["entity_type"] == "supply-opportunities":  # the contract wants a version on every row
            load["batch"] = [row | {"sync_version": 1} for row in load["batch"]]
    monkeypatch.setattr(plasticos_record, "_loads", lambda: loads)
    packs = {L9_OPS: reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}
    switches = STATES[state] | OUTSIDE | {SIMILARITY: similarity}
    async with running(graph_driver, neo4j_container, tmp_path / "packs", packs, switches=switches):
        work, beside = _l9_ops_work(graph_driver, tmp_path / "loads"), []  # type: ignore[var-annotated]

        async def between(step: str) -> None:
            if beside:
                await beside.pop()
            with writer_node(FEED):
                beside.append(asyncio.ensure_future(work(step)))
            await asyncio.sleep(0)

        with writer_node(ODOO):
            got = await record(graph_driver, between=between)
        got["second writer"] = []
        for writer, load in _second_writer():
            await between("sync")
            with writer_node(writer):
                got["second writer"].append(timeless(await handle_sync(PLASTICOS, load)))
        for task in beside:
            await task
        rows = [json.dumps(timeless(json.loads(row)), sort_keys=True) for row in await stored(graph_driver, PLASTICOS)]
        got["stored after"] = sorted(rows)
    assert [ack["synced_count"] for ack in got["second writer"]] == [2, 0, 1]
    assert digests(got) == GOLDEN[state, similarity]


@pytest.mark.parametrize("label", ["line_provenance", "revision_provenance"])
async def test_outside_the_contract_an_enriched_row_is_refused_and_nothing_is_written(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, label: str
) -> None:
    """The domain has one writer. The process-wide refusal setting does not open a way for a second."""
    from engine.handlers import TwoWriterContractNotLiveError, handle_sync

    first, _ = two_loads(tmp_path / "loads")
    packs = {L9_OPS: reviewed_0_12(), PLASTICOS: deployed(PLASTICOS)}
    switches = MAPPED | OUTSIDE | {"sync_unlive_contract_refusal_enabled": False}
    async with running(graph_driver, neo4j_container, tmp_path / "packs", packs, switches=switches):
        for payload in copy.deepcopy(first.batches):
            await handle_sync(L9_OPS, payload)
        before = await stored(graph_driver, L9_OPS)
        row = {"repository_id": "repo:synthetic-org/beta", "sync_version": 2_000_000_000, "revision": "git:guess"}
        labelled = {"entity_type": "repositories", "batch": [row | {label: "enriched"}]}
        with writer_node(ENRICHMENT), pytest.raises(TwoWriterContractNotLiveError):
            await handle_sync(L9_OPS, labelled)
        assert await stored(graph_driver, L9_OPS) == before
