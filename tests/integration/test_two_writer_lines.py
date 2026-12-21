"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, provenance, two-writer]
owner: engine-team
status: active
--- /L9_META ---

FROZEN two-writer contract v1 (L5, operator D14) executed on Neo4j.

Two writers sync the same buyer (``Site``) of the synthetic ``twowriter`` pack
(``tests/fixtures/two_writer_packs``) through ``handle_sync`` against
testcontainers Neo4j 5.18 Enterprise: the system of record (rows
``line_provenance: observed``, every governed value ``observed``) and the
enrichment writer (``line_provenance: enriched``). Witnesses:

* W1 an observed line survives an enriched sync that omits it;
* W2 the observed writer removes its own dropped line, never an enriched one;
* W3 enriched fills a null on an observed line, which stays observed;
* W4 an identical resync from either writer changes nothing (edges,
  properties, both versions, the inference evidence revision);
* W5 both writers in parallel, 24 rounds in random order;
* W6 ``[]`` from each writer removes only its own lines (legacy counts observed);

plus whole-row refusal for every reason and the flag-off baseline. Every case
reads the stored graph back.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings

pytestmark = pytest.mark.integration

DOMAIN = "twowriter"
PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"
OBSERVED = "observed"
ENRICHED = "enriched"
# The default verified writer nodes (settings.sync_writer_node_provenance, A1).
ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"


@pytest_asyncio.fixture
async def two_writer_deps(graph_driver: Any) -> AsyncGenerator[None, None]:
    """handle_sync over the twowriter pack; wipes its database before and after the test."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, DOMAIN)
    # Start empty: an interrupted earlier run can leave nodes behind in this fixed database.
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=DOMAIN)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(PACKS)))
    yield
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=DOMAIN)


@pytest.fixture
def two_writer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    # The deployment's writer map (empty in code).
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})


def line(line_id: str, provenance: str, *, code: str = "K1", **values: Any) -> dict[str, Any]:
    return {"code": code, "line_id": line_id, "provenance": provenance, **values}


def odoo(site: str, version: int, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    """An observed row: every governed value sent with its observed companion."""
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": OBSERVED}
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = OBSERVED
    if lines is not None:
        row["lines"] = lines
    return row


def eie(site: str, version: int, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": ENRICHED}
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = ENRICHED
    if lines is not None:
        row["lines"] = lines
    return row


async def sync(*rows: Any, node: str | None = None) -> dict[str, Any]:
    """``handle_sync`` as the verified writer node; by default the node of the first row's writer."""
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    if node is None:
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        node = EIE_NODE if first.get("line_provenance") == ENRICHED else ODOO_NODE
    with writer_node(node):
        result = await handle_sync(DOMAIN, {"entity_type": "sites", "batch": list(rows)})
    assert result["status"] == "success", result
    return result


async def lines_of(graph_driver: Any, site: str) -> list[dict[str, Any]]:
    """Every HANDLES relationship of ``site``, keyed or not, ordered."""
    return await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r:HANDLES]->(k:Kind) "
        "RETURN r.line_id AS line_id, k.code AS code, r.direction AS direction, r.form AS form, "
        "r.provenance AS provenance ORDER BY coalesce(r.line_id, ''), k.code",
        parameters={"site": site},
        database=DOMAIN,
    )


async def keyed(graph_driver: Any, site: str) -> dict[str, tuple[Any, Any, Any]]:
    rows = await lines_of(graph_driver, site)
    found = [row for row in rows if row["line_id"] is not None]
    by_id = {row["line_id"]: (row["direction"], row["form"], row["provenance"]) for row in found}
    assert len(by_id) == len(found), f"duplicate keyed line: {found}"
    return by_id


async def site_props(graph_driver: Any, site: str) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site}) RETURN properties(s) AS props",
        parameters={"site": site},
        database=DOMAIN,
    )
    assert len(rows) == 1, rows
    return dict(rows[0]["props"])


async def site_count(graph_driver: Any, site: str) -> int:
    rows = await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site}) RETURN count(s) AS n", parameters={"site": site}, database=DOMAIN
    )
    return int(rows[0]["n"])


# ── W1-W3 ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_w1_an_observed_line_survives_an_enriched_sync_without_it(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("w1", 10, [line("1", OBSERVED, direction="in", form="FLAKE")], title="Odoo title", capacity=40.0))
    # Enriched writer, lower sequence (F-L5-2): its own line, different facility values, line 1 omitted.
    result = await sync(eie("w1", 3, [line("2", ENRICHED, direction="out", form="BALE")], title="EIE", capacity=99.0))
    assert result["stale_count"] == 0
    assert result["synced_count"] == 1
    assert result["rows"] == []
    assert result["lines"] == {
        "upserted": 1, "removed_stale": 0, "retained_foreign": 1, "retained_legacy": 0, "unkeyed_skipped": 0,
    }  # fmt: skip
    assert await keyed(graph_driver, "w1") == {
        "1": ("in", "FLAKE", OBSERVED),
        "2": ("out", "BALE", ENRICHED),
    }
    props = await site_props(graph_driver, "w1")
    assert (props["title"], props["title_provenance"]) == ("Odoo title", OBSERVED)
    assert (props["capacity"], props["capacity_provenance"]) == (40.0, OBSERVED)
    assert (props["sync_version_observed"], props["sync_version_enriched"]) == (10, 3)
    assert "line_provenance" not in props


@pytest.mark.asyncio
async def test_w2_the_observed_writer_removes_only_its_own_dropped_line(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("w2", 1, [line("A", OBSERVED, direction="in"), line("B", OBSERVED, direction="in")]))
    await sync(eie("w2", 1, [line("C", ENRICHED, direction="out")]))
    result = await sync(odoo("w2", 2, [line("A", OBSERVED, direction="in")]))
    assert result["lines"] == {
        "upserted": 1, "removed_stale": 1, "retained_foreign": 1, "retained_legacy": 0, "unkeyed_skipped": 0,
    }  # fmt: skip
    assert set(await keyed(graph_driver, "w2")) == {"A", "C"}


@pytest.mark.asyncio
async def test_w3_enriched_fills_a_null_on_an_observed_line(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("w3", 1, [line("1", OBSERVED, direction="in", form=None)], title="Odoo"))
    await sync(eie("w3", 1, [line("1", ENRICHED, direction="out", form="PELLET")], title=None))
    assert await keyed(graph_driver, "w3") == {"1": ("in", "PELLET", OBSERVED)}
    # A later enriched value never overwrites the value it filled: it is an observed line's value now.
    await sync(eie("w3", 2, [line("1", ENRICHED, direction="out", form="REGRIND")]))
    assert await keyed(graph_driver, "w3") == {"1": ("in", "PELLET", OBSERVED)}
    # The observed writer still replaces its own values.
    await sync(odoo("w3", 2, [line("1", OBSERVED, direction="out", form="FLAKE")]))
    assert await keyed(graph_driver, "w3") == {"1": ("out", "FLAKE", OBSERVED)}


@pytest.mark.asyncio
async def test_enriched_fills_a_null_node_value_under_an_observed_companion(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("w3n", 1, title="Odoo"))
    await graph_driver.execute_write(
        cypher="MATCH (s:Site {site_id: 'w3n'}) SET s.capacity_provenance = 'observed'", parameters={}, database=DOMAIN
    )
    await sync(eie("w3n", 1, title="EIE", capacity=12.0))
    props = await site_props(graph_driver, "w3n")
    assert (props["title"], props["title_provenance"]) == ("Odoo", OBSERVED)
    assert (props["capacity"], props["capacity_provenance"]) == (12.0, ENRICHED)


# ── W4 ────────────────────────────────────────────────────────────────────────


async def _snapshot(graph_driver: Any, site: str) -> tuple[Any, ...]:
    from engine.feedback.graph_inference_trigger import evidence_revision

    props = await site_props(graph_driver, site)
    props.pop("_tenant", None)
    rows = await lines_of(graph_driver, site)
    count = await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r]-() RETURN count(r) AS edges", parameters={"site": site}, database=DOMAIN
    )
    return (
        count[0]["edges"],
        [dict(row) for row in rows],
        props,
        (props.get("sync_version_observed"), props.get("sync_version_enriched")),
        evidence_revision(props),
    )


@pytest.mark.asyncio
async def test_w4_an_identical_resync_from_either_writer_changes_nothing(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    observed = odoo("w4", 5, [line("1", OBSERVED, direction="in", form=None)], title="Odoo", capacity=10.0)
    enriched = eie("w4", 7, [line("1", ENRICHED, form="BALE"), line("2", ENRICHED, direction="out")], title="EIE")
    await sync(observed)
    await sync(enriched)
    before = await _snapshot(graph_driver, "w4")
    assert before[3] == (5, 7)
    for row in (observed, enriched, observed, enriched):
        result = await sync(row)
        assert (result["stale_count"], result["rows"]) == (0, [])
        assert await _snapshot(graph_driver, "w4") == before


# ── W5 ────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_w5_concurrent_writers_keep_every_invariant(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    """Both writers sync one site in parallel, 24 rounds, random order and jitter.

    A uniqueness constraint on the id stands in for the deployed schema, so the
    first concurrent MERGE of the site creates one node.
    """
    await graph_driver.execute_query(
        "CREATE CONSTRAINT two_writer_site_id IF NOT EXISTS FOR (s:Site) REQUIRE s.site_id IS UNIQUE",
        parameters={},
        database=DOMAIN,
    )
    rng = random.Random(20261130)
    try:
        for round_ in range(1, 25):
            observed = odoo(
                "w5",
                round_,
                [line("A", OBSERVED, direction="in", form=None), line("B", OBSERVED, direction="in", form="FLAKE")],
                title=f"odoo-{round_}",
            )
            enriched = eie(
                "w5",
                round_,
                [line("A", ENRICHED, direction="out", form="PELLET"), line("C", ENRICHED, direction="out")],
                title=f"eie-{round_}",
            )
            writers = [observed, enriched]
            rng.shuffle(writers)

            async def run(row: dict[str, Any]) -> dict[str, Any]:
                await asyncio.sleep(rng.random() / 100)
                return await sync(row)

            results = await asyncio.gather(*(run(row) for row in writers))
            for result in results:
                assert (result["synced_count"], result["stale_count"], result["rows"]) == (1, 0, []), round_
            assert await site_count(graph_driver, "w5") == 1
            assert await keyed(graph_driver, "w5") == {
                "A": ("in", "PELLET", OBSERVED),
                "B": ("in", "FLAKE", OBSERVED),
                "C": ("out", None, ENRICHED),
            }, round_
            props = await site_props(graph_driver, "w5")
            assert (props["title"], props["title_provenance"]) == (f"odoo-{round_}", OBSERVED), round_
            assert (props["sync_version_observed"], props["sync_version_enriched"]) == (round_, round_)
    finally:
        await graph_driver.execute_query("DROP CONSTRAINT two_writer_site_id IF EXISTS", parameters={}, database=DOMAIN)


# ── W6 ────────────────────────────────────────────────────────────────────────


async def _seed_w6(graph_driver: Any, site: str) -> None:
    """Observed A, B; enriched C, D; one legacy unlabelled keyed line L; one unkeyed link."""
    await sync(odoo(site, 1, [line("A", OBSERVED, direction="in"), line("B", OBSERVED, direction="in")]))
    await sync(eie(site, 1, [line("C", ENRICHED, direction="out"), line("D", ENRICHED, direction="out")]))
    await graph_driver.execute_write(
        cypher=(
            "MATCH (s:Site {site_id: $site}) MERGE (k:Kind {code: 'K2'}) "
            "CREATE (s)-[:HANDLES {line_id: 'L', direction: 'in', _tenant: $tenant}]->(k) "
            "CREATE (s)-[:HANDLES {_tenant: $tenant}]->(k)"
        ),
        parameters={"site": site, "tenant": DOMAIN},
        database=DOMAIN,
    )


@pytest.mark.asyncio
async def test_w6_an_empty_observed_list_removes_only_observed_and_legacy_lines(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await _seed_w6(graph_driver, "w6o")
    result = await sync(odoo("w6o", 2, []))
    assert result["lines"] == {
        "upserted": 0, "removed_stale": 3, "retained_foreign": 2, "retained_legacy": 0, "unkeyed_skipped": 1,
    }  # fmt: skip
    assert set(await keyed(graph_driver, "w6o")) == {"C", "D"}
    assert [row["line_id"] for row in await lines_of(graph_driver, "w6o")].count(None) == 1


@pytest.mark.asyncio
async def test_w6_an_empty_enriched_list_removes_only_enriched_lines(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await _seed_w6(graph_driver, "w6e")
    result = await sync(eie("w6e", 2, []))
    assert result["lines"] == {
        "upserted": 0, "removed_stale": 2, "retained_foreign": 2, "retained_legacy": 1, "unkeyed_skipped": 1,
    }  # fmt: skip
    assert set(await keyed(graph_driver, "w6e")) == {"A", "B", "L"}
    assert [row["line_id"] for row in await lines_of(graph_driver, "w6e")].count(None) == 1


@pytest.mark.asyncio
async def test_an_omitted_list_touches_no_line(two_writer_deps: None, graph_driver: Any, two_writer_on: None) -> None:
    await _seed_w6(graph_driver, "w6n")
    before = await lines_of(graph_driver, "w6n")
    for row in (odoo("w6n", 3), eie("w6n", 3), {**odoo("w6n", 4), "lines": None}):
        result = await sync(row)
        assert result["lines"]["removed_stale"] == 0
    assert await lines_of(graph_driver, "w6n") == before


@pytest.mark.asyncio
async def test_an_enriched_line_on_a_legacy_line_never_overwrites_it(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await _seed_w6(graph_driver, "w6l")
    await sync(eie("w6l", 2, [line("L", ENRICHED, code="K2", direction="out", form="BALE")]))
    rows = {row["line_id"]: row for row in await lines_of(graph_driver, "w6l")}
    # Legacy counts as observed (D10): its value stays, its null form is filled, it stays unlabelled.
    assert (rows["L"]["direction"], rows["L"]["form"], rows["L"]["provenance"]) == ("in", "BALE", None)


# ── refusals ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ({"site_id": "r", "sync_version": 1, "lines": [line("1", OBSERVED)]}, "line_provenance_absent"),
        ({**odoo("r", 1), "line_provenance": "consumer"}, "line_provenance_invalid"),
        (odoo("r", 1, [line("1", ENRICHED)]), "line_provenance_mismatch"),
        (odoo("r", 1, [{"code": "K1", "line_id": "1"}]), "item_provenance_absent"),
        (odoo("r", 1, [{"code": "K1", "provenance": OBSERVED}]), "line_id_absent"),
        ({**odoo("r", 1), "title": "T", "title_provenance": ENRICHED}, "node_provenance_not_observed"),
    ],
)
async def test_a_refused_row_writes_nothing_and_the_others_proceed(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None, row: dict[str, Any], reason: str
) -> None:
    result = await sync(row, odoo("ok", 1, [line("1", OBSERVED, direction="in")]))
    assert result["ack_schema"] == "l9.ceg.sync-ack/v1"
    assert result["synced_count"] == 1
    assert result["rows"] == [
        {
            "id": "r",
            "outcome": "refused",
            "reason": reason,
            "stored_version": None,
            "incoming_version": 1,
        }
    ]
    assert result["rows_truncated"] is False
    assert await site_count(graph_driver, "r") == 0
    assert await keyed(graph_driver, "ok") == {"1": ("in", None, OBSERVED)}


@pytest.mark.asyncio
async def test_an_all_refused_batch_writes_nothing(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    result = await sync({"site_id": "r", "sync_version": 1})
    assert (result["synced_count"], result["stale_count"]) == (0, 0)
    assert [entry["reason"] for entry in result["rows"]] == ["line_provenance_absent"]
    assert await site_count(graph_driver, "r") == 0


@pytest.mark.asyncio
async def test_a_stale_row_is_refused_by_its_own_writers_version_only(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("st", 5, [line("1", OBSERVED, direction="in")], title="Odoo 5"))
    await sync(eie("st", 2, [line("2", ENRICHED, direction="out")]))
    result = await sync(odoo("st", 3, [], title="Odoo 3"), odoo("st-2", 1, [line("9", OBSERVED, direction="in")]))
    assert (result["synced_count"], result["stale_count"]) == (1, 1)
    assert result["rows"] == [
        {"id": "st", "outcome": "stale", "reason": "stale_sync_version", "stored_version": 5, "incoming_version": 3}
    ]
    # The enriched writer's lower sequence is compared with its own version only.
    result = await sync(eie("st", 3, [line("2", ENRICHED, direction="in")]))
    assert (result["synced_count"], result["stale_count"], result["rows"]) == (1, 0, [])
    assert await keyed(graph_driver, "st") == {"1": ("in", None, OBSERVED), "2": ("in", None, ENRICHED)}
    assert (await site_props(graph_driver, "st"))["title"] == "Odoo 5"


# ── batch position, sibling labels, admission order ──────────────────────────


@pytest.mark.asyncio
async def test_two_rows_for_one_site_apply_in_batch_position(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    result = await sync(
        odoo("dup", 1, [line("A", OBSERVED, direction="in")], title="first"),
        odoo("dup", 2, [line("B", OBSERVED, direction="in")], title="second"),
    )
    assert (result["synced_count"], result["stale_count"]) == (2, 0)
    assert set(await keyed(graph_driver, "dup")) == {"B"}
    props = await site_props(graph_driver, "dup")
    assert (props["title"], props["sync_version_observed"]) == ("second", 2)
    # Reversed: the later, lower version is judged against what the earlier stored.
    result = await sync(
        odoo("dup-r", 2, [line("B", OBSERVED, direction="in")], title="second"),
        odoo("dup-r", 1, [line("A", OBSERVED, direction="in")], title="first"),
    )
    assert (result["synced_count"], result["stale_count"]) == (1, 1)
    assert result["rows"] == [
        {"id": "dup-r", "outcome": "stale", "reason": "stale_sync_version", "stored_version": 2, "incoming_version": 1}
    ]
    assert set(await keyed(graph_driver, "dup-r")) == {"B"}
    assert (await site_props(graph_driver, "dup-r"))["title"] == "second"


@pytest.mark.asyncio
async def test_a_sibling_label_on_the_line_edge_is_never_a_stale_line(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("sib", 1, [line("1", OBSERVED, direction="in")]))
    await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site}) "
        "CREATE (s)-[:HANDLES {line_id: 'X', provenance: 'observed'}]->(:Other {code: 'Z'})",
        parameters={"site": "sib"},
        database=DOMAIN,
    )
    result = await sync(odoo("sib", 2, []))
    assert result["lines"]["removed_stale"] == 1
    rows = await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r:HANDLES]->(o:Other) RETURN r.line_id AS line_id",
        parameters={"site": "sib"},
        database=DOMAIN,
    )
    assert [row["line_id"] for row in rows] == ["X"]


@pytest.mark.asyncio
async def test_the_namespace_check_sees_only_admitted_rows(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine import handlers

    seen: list[list[Any]] = []
    original = handlers.ref_namespace_defects

    def spy(domain_spec: Any, endpoint_spec: Any, batch: list[Any]) -> list[str]:
        seen.append(list(batch))
        return original(domain_spec, endpoint_spec, batch)

    monkeypatch.setattr(handlers, "ref_namespace_defects", spy)
    refused = odoo("ns-bad", 1)
    del refused["line_provenance"]
    result = await sync(odoo("ns-ok", 1, title="ok"), refused)
    assert result["synced_count"] == 1
    assert [[row["site_id"] for row in batch] for batch in seen] == [["ns-ok"]]


# ── flag off ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_flag_off_refuses_the_enriched_row_and_keeps_todays_ack(
    two_writer_deps: None, graph_driver: Any, monkeypatch
) -> None:
    """Contract flags off: the enriched writer is refused; the observed writer keeps today's statement.

    With precedence and the writer-scoped delete off the two-writer contract is
    not live, so ``sync_unlive_contract_refusal_enabled`` (default on, operator
    decision M16) refuses EIE's row whole, before any write: its line C never
    replaces A. Both Odoo rows are accepted with today's ack (no ``ack_schema``).
    """
    from engine.handlers import TwoWriterContractNotLiveError

    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    result = await sync(odoo("off", 1, [line("A", OBSERVED, direction="in")]))
    assert "ack_schema" not in result
    assert set(await keyed(graph_driver, "off")) == {"A"}
    _s5778_arg1 = line("C", ENRICHED, direction="out")
    _s5778_arg2 = eie("off", 2, [_s5778_arg1])
    with pytest.raises(TwoWriterContractNotLiveError, match="two_writer_contract_not_live: row 0"):
        await sync(_s5778_arg2)
    assert set(await keyed(graph_driver, "off")) == {"A"}
    result = await sync(odoo("off", 3, [line("A", OBSERVED, direction="in")]))
    assert "ack_schema" not in result
    assert set(await keyed(graph_driver, "off")) == {"A"}


@pytest.mark.asyncio
async def test_flag_off_keeps_todays_delete_and_ack(two_writer_deps: None, graph_driver: Any, monkeypatch) -> None:
    """Flag-off witness, today's statement: a keyed list replaces every keyed line, whoever wrote it.

    Precedence stays off, and so does ``sync_unlive_contract_refusal_enabled``:
    EIE's C replaces A, Odoo v3 brings A back.
    """
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", False)
    await sync(odoo("off", 1, [line("A", OBSERVED, direction="in")]))
    await sync(eie("off", 2, [line("C", ENRICHED, direction="out")]))
    result = await sync(odoo("off", 3, [line("A", OBSERVED, direction="in")]))
    assert "ack_schema" not in result
    assert set(await keyed(graph_driver, "off")) == {"A"}


# ── A1 writer attestation ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a1_an_eie_node_declaring_observed_is_refused_and_writes_nothing(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    result = await sync(odoo("a1", 1, [line("1", OBSERVED, direction="in")], title="forged"), node=EIE_NODE)
    assert (result["synced_count"], result["stale_count"]) == (0, 0)
    assert [(entry["id"], entry["outcome"], entry["reason"]) for entry in result["rows"]] == [
        ("a1", "refused", "line_provenance_not_permitted_for_node")
    ]
    assert await site_count(graph_driver, "a1") == 0


@pytest.mark.asyncio
async def test_a1_an_odoo_node_declaring_enriched_is_refused(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    result = await sync(eie("a1e", 1, [line("1", ENRICHED, direction="out")]), node=ODOO_NODE)
    assert [entry["reason"] for entry in result["rows"]] == ["line_provenance_not_permitted_for_node"]
    assert await site_count(graph_driver, "a1e") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("node", ["some-other-node", None])
async def test_a1_an_unmapped_or_absent_node_refuses_every_row(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None, node: str | None
) -> None:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    batch = [odoo("u1", 1, [line("1", OBSERVED)]), eie("u2", 1, [line("2", ENRICHED)])]
    with writer_node(node):
        result = await handle_sync(DOMAIN, {"entity_type": "sites", "batch": batch})
    assert (result["status"], result["synced_count"]) == ("success", 0)
    assert [(entry["id"], entry["reason"]) for entry in result["rows"]] == [
        ("u1", "writer_node_unmapped"),
        ("u2", "writer_node_unmapped"),
    ]
    assert await site_count(graph_driver, "u1") + await site_count(graph_driver, "u2") == 0


@pytest.mark.asyncio
async def test_a1_each_mapped_node_writes_its_own_provenance(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    observed = await sync(odoo("a1ok", 1, [line("1", OBSERVED, direction="in")]), node=ODOO_NODE)
    enriched = await sync(eie("a1ok", 1, [line("2", ENRICHED, direction="out")]), node=EIE_NODE)
    assert (observed["synced_count"], observed["rows"]) == (1, [])
    assert (enriched["synced_count"], enriched["rows"]) == (1, [])
    assert await keyed(graph_driver, "a1ok") == {"1": ("in", None, OBSERVED), "2": ("out", None, ENRICHED)}


# ── activation ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_activation_seeds_the_observed_watermark_from_the_legacy_version(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    """The previous single writer was the system of record: its legacy version guards the first observed row."""
    await graph_driver.execute_write(
        cypher=(
            "CREATE (s:Site {site_id: 'act', sync_version: 100, _tenant: $tenant}) "
            "MERGE (k:Kind {code: 'K1'}) CREATE (s)-[:HANDLES {line_id: 'L', direction: 'in', _tenant: $tenant}]->(k)"
        ),
        parameters={"tenant": DOMAIN},
        database=DOMAIN,
    )
    # A delayed pre-activation observed snapshot is stale against the seeded watermark: nothing deleted.
    stale = await sync(odoo("act", 90, []))
    assert (stale["synced_count"], stale["stale_count"]) == (0, 1)
    assert stale["rows"][0]["stored_version"] == 100
    assert set(await keyed(graph_driver, "act")) == {"L"}
    # The enriched writer starts absent (never stale) and seeds the observed watermark it does not own.
    enriched = await sync(eie("act", 1, [line("E", ENRICHED, direction="out")]))
    assert (enriched["synced_count"], enriched["stale_count"]) == (1, 0)
    props = await site_props(graph_driver, "act")
    assert (props["sync_version_observed"], props["sync_version_enriched"], props["sync_version"]) == (100, 1, 100)
    observed = await sync(odoo("act", 101, [line("L", OBSERVED, direction="in")]))
    assert (observed["synced_count"], observed["stale_count"]) == (1, 0)
    assert (await site_props(graph_driver, "act"))["sync_version_observed"] == 101


@pytest.mark.asyncio
async def test_an_enriched_row_asserting_an_observed_value_is_refused(
    two_writer_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    await sync(odoo("eo", 1, title="Odoo"))
    forged = {**eie("eo", 1), "title": "EIE", "title_provenance": OBSERVED}
    result = await sync(forged)
    assert [entry["reason"] for entry in result["rows"]] == ["line_provenance_mismatch"]
    props = await site_props(graph_driver, "eo")
    assert (props["title"], props["title_provenance"]) == ("Odoo", OBSERVED)
