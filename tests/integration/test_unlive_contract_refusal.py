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

Lane l-unlive-contract-refusal (operator decision M16 = BOTH) on Neo4j 5.18
Enterprise (testcontainers).

With ``sync_provenance_precedence_enabled`` off, a batch carrying any enriched
marker is refused whole by ``TwoWriterContractNotLiveError`` and the graph is
left exactly as it was; observed and unmarked rows are written as today. Runs
the synthetic ``twowriter`` pack (``tests/fixtures/two_writer_packs``) and the
TEST_ONLY ``synthneutral`` pack (``tests/fixtures/test_only_packs``).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, cast

import pytest
import pytest_asyncio

from engine.config.settings import settings

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TWOWRITER = "twowriter"
SYNTHNEUTRAL = "synthneutral"
REASON = "two_writer_contract_not_live"
ROUNDS = 24


async def _fresh(graph_driver: Any, database: str) -> None:
    from tests.conftest import _create_database

    await _create_database(graph_driver, database)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)


@pytest_asyncio.fixture
async def unlive(graph_driver: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[list[str], None]:
    """Flags as deployed today (precedence off) plus the refusal; records every compliance lookup."""
    from engine import handlers
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", True)
    compliance: list[str] = []
    original = handlers._get_compliance_engine

    def recording(domain_spec: Any) -> Any:
        compliance.append(domain_spec.domain.id)
        return original(domain_spec)

    monkeypatch.setattr(handlers, "_get_compliance_engine", recording)
    for database in (TWOWRITER, SYNTHNEUTRAL):
        await _fresh(graph_driver, database)
    get_state().reset()

    class _Packs:
        """The twowriter pack and the TEST_ONLY packs side by side (``load_domain`` is all sync reads)."""

        def __init__(self) -> None:
            self._two = DomainPackLoader(config_path=str(FIXTURES / "two_writer_packs"))
            self._test_only = DomainPackLoader(config_path=str(FIXTURES / "test_only_packs"))

        def load_domain(self, domain_id: str) -> Any:
            loader = self._two if domain_id == TWOWRITER else self._test_only
            return loader.load_domain(domain_id)

    init_dependencies(graph_driver, cast("DomainPackLoader", _Packs()))
    yield compliance
    get_state().reset()
    for database in (TWOWRITER, SYNTHNEUTRAL):
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=database)


def line(line_id: str | None, code: str, provenance: str = "observed", **values: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "provenance": provenance, **values}
    if line_id is not None:
        item["line_id"] = line_id
    return item


def odoo(site: str, version: int, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": "observed"}
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = "observed"
    if lines is not None:
        row["lines"] = lines
    return row


def enriched(kind: str, site: str, version: int) -> tuple[dict[str, Any], str]:
    """An EIE row for ``site`` carrying the enriched marker ``kind``, and the marker path."""
    if kind == "line_provenance":
        row = odoo(site, version, [line("C", "K9", direction="out")], title="eie")
        row["line_provenance"] = "enriched"
        return row, "line_provenance"
    if kind == "field":
        row = odoo(site, version, title="eie title")
        row["title_provenance"] = "enriched"
        return row, "title_provenance"
    if kind == "keyed_line":
        return odoo(site, version, [line("A", "K1", direction="in"), line("C", "K9", "enriched")]), (
            "lines[1].provenance"
        )
    assert kind == "unkeyed_line"
    return odoo(site, version, [line(None, "K9", "enriched", direction="out")]), "lines[0].provenance"


async def sync(domain: str, entity_type: str, *rows: Any) -> dict[str, Any]:
    from engine.handlers import handle_sync

    return await handle_sync(domain, {"entity_type": entity_type, "batch": list(rows)})


async def snapshot(graph_driver: Any, site: str) -> dict[str, Any]:
    """Every fact a refused batch could touch: the node, every line edge, the counts, obligations."""
    nodes = await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site}) RETURN properties(s) AS props, elementId(s) AS id",
        parameters={"site": site},
        database=TWOWRITER,
    )
    lines = await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site})-[r:HANDLES]->(k:Kind) "
        "RETURN elementId(r) AS id, properties(r) AS props, k.code AS code ORDER BY id",
        parameters={"site": site},
        database=TWOWRITER,
    )
    counts = await graph_driver.execute_query(
        "MATCH (n) WITH labels(n) AS labels, count(n) AS n RETURN labels, n ORDER BY labels",
        parameters={},
        database=TWOWRITER,
    )
    obligations = await graph_driver.execute_query(
        "MATCH (o:CegInferenceObligation) RETURN count(o) AS n", parameters={}, database=TWOWRITER
    )
    return {
        "nodes": [(row["id"], dict(row["props"])) for row in nodes],
        "lines": [(row["id"], row["code"], dict(row["props"])) for row in lines],
        "counts": [(tuple(row["labels"]), row["n"]) for row in counts],
        "obligations": obligations[0]["n"],
    }


# ── Item 9: observed and unmarked rows are written exactly as today ────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["odoo-observed", "legacy-unmarked"])
async def test_observed_and_unmarked_rows_are_written_as_today(
    unlive: list[str], graph_driver: Any, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    def row(site: str) -> dict[str, Any]:
        if variant == "odoo-observed":
            return odoo(
                site, 1, [line("A", "K1", direction="in"), line(None, "K2", form="pellet")], title="t", capacity=4.0
            )
        return {"site_id": site, "sync_version": 1, "title": "legacy", "lines": [{"code": "K1", "line_id": "A"}]}

    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", False)
    today = await sync(TWOWRITER, "sites", row("today"))
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", True)
    now = await sync(TWOWRITER, "sites", row("now"))
    assert now == today
    assert now["status"] == "success"
    assert now["synced_count"] == 1
    before, after = await snapshot(graph_driver, "today"), await snapshot(graph_driver, "now")

    def stored(snap: dict[str, Any]) -> tuple[Any, ...]:
        [(_, props)] = snap["nodes"]
        props = {k: v for k, v in props.items() if k != "site_id"}
        lines = sorted((code, sorted(p.items())) for _, code, p in snap["lines"])
        return props, lines

    assert stored(after) == stored(before)
    assert stored(after)[1], "the lines were written"


# ── Item 12: a refused batch leaves the graph exactly as it was ────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["line_provenance", "field", "keyed_line", "unkeyed_line"])
async def test_an_enriched_batch_is_refused_and_changes_nothing(
    unlive: list[str], graph_driver: Any, kind: str
) -> None:
    from engine.handlers import TwoWriterContractNotLiveError

    site = f"keep-{kind}"
    await sync(
        TWOWRITER,
        "sites",
        odoo(site, 1, [line("A", "K1", direction="in"), line("B", "K2", direction="out")], title="odoo", capacity=8.0),
    )
    before = await snapshot(graph_driver, site)
    assert {props["line_id"] for _, _, props in before["lines"]} == {"A", "B"}
    unlive.clear()
    row, where = enriched(kind, site, 2)
    _s5778_arg1 = odoo(f"{site}-other", 1, title="other")
    with pytest.raises(TwoWriterContractNotLiveError) as refused:
        await sync(TWOWRITER, "sites", _s5778_arg1, row)
    assert str(refused.value) == (
        f"Sync refused, nothing written: {REASON}: row 1 carries enriched provenance ({where})"
    )
    assert await snapshot(graph_driver, site) == before
    assert await snapshot(graph_driver, f"{site}-other") == {**before, "nodes": [], "lines": []}
    assert before["obligations"] == 0
    assert unlive == [], "no compliance or audit record for a refused batch"


# ── Item 15: the TEST_ONLY synthneutral pack ───────────────────────────────────


@pytest.mark.asyncio
async def test_synthneutral_accepts_observed_and_refuses_enriched(unlive: list[str], graph_driver: Any) -> None:
    from engine.handlers import TwoWriterContractNotLiveError

    observed = {
        "station_id": "st-1",
        "sync_version": 1,
        "line_provenance": "observed",
        "title": "observed title",
        "title_provenance": "observed",
        "handled_kinds": [{"code": "K1", "slot_id": "S1", "direction": "in", "provenance": "observed"}],
    }
    result = await sync(SYNTHNEUTRAL, "stations", observed)
    assert result["status"] == "success"
    query = (
        "MATCH (s:Station {station_id: 'st-1'}) OPTIONAL MATCH (s)-[r:HANDLES]->(k:Kind) "
        "RETURN properties(s) AS props, collect(properties(r)) AS lines"
    )
    before = await graph_driver.execute_query(query, parameters={}, database=SYNTHNEUTRAL)
    assert before[0]["props"]["title"] == "observed title"
    assert before[0]["props"]["line_provenance"] == "observed"
    assert [line["slot_id"] for line in before[0]["lines"]] == ["S1"]
    for marker, row in (
        ("line_provenance", {**observed, "sync_version": 2, "title": "eie", "line_provenance": "enriched"}),
        ("title_provenance", {**observed, "sync_version": 2, "title": "eie", "title_provenance": "enriched"}),
        (
            "handled_kinds[0].provenance",
            {
                **observed,
                "sync_version": 2,
                "handled_kinds": [{"code": "K2", "slot_id": "S2", "provenance": "enriched"}],
            },
        ),
    ):
        with pytest.raises(
            TwoWriterContractNotLiveError, match=re.escape(f"row 0 carries enriched provenance ({marker})")
        ):
            await sync(SYNTHNEUTRAL, "stations", row)
        assert await graph_driver.execute_query(query, parameters={}, database=SYNTHNEUTRAL) == before


# ── Item 15b: with the two-writer flags on, synthneutral rows reach writer admission ──


@pytest.mark.asyncio
async def test_synthneutral_rows_reach_writer_admission_with_the_two_writer_flags_on(
    unlive: list[str], graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SYNTH-LP S3: ``Station`` declares ``line_provenance``, so the two-writer contract applies to it."""
    from engine.handlers import handle_sync
    from engine.sync.row_contract import SyncRowContract
    from engine.sync.writer_context import writer_node

    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(
        settings, "sync_writer_node_provenance", {"odoo-plasticos-sync": "observed", "enrichment-engine": "enriched"}
    )
    from engine.handlers import _require_deps

    _, loader = _require_deps()
    spec = loader.load_domain(SYNTHNEUTRAL)
    endpoint = next(e for e in spec.sync.endpoints if e.path == "/v1/sync/stations")
    assert SyncRowContract.from_spec(spec, endpoint).writer_scoped

    observed = {
        "station_id": "st-2",
        "sync_version": 1,
        "line_provenance": "observed",
        "title": "observed title",
        "title_provenance": "observed",
        "handled_kinds": [{"code": "K1", "slot_id": "S1", "direction": "in", "provenance": "observed"}],
    }
    with writer_node("odoo-plasticos-sync"):
        result = await handle_sync(SYNTHNEUTRAL, {"entity_type": "stations", "batch": [observed]})
    assert result["status"] == "success", result
    query = (
        "MATCH (s:Station {station_id: 'st-2'}) OPTIONAL MATCH (s)-[r:HANDLES]->(k:Kind) "
        "RETURN properties(s) AS props, collect(properties(r)) AS lines"
    )
    before = await graph_driver.execute_query(query, parameters={}, database=SYNTHNEUTRAL)
    props = before[0]["props"]
    # Writer-scoped: the marker selects the writer and is not stored; the version is the writer's own.
    assert "line_provenance" not in props
    assert props["sync_version_observed"] == 1
    assert (props["title"], props["title_provenance"]) == ("observed title", "observed")
    assert [(line["slot_id"], line["provenance"]) for line in before[0]["lines"]] == [("S1", "observed")]

    # The observed writer cannot claim the enriched marker: writer admission refuses the row whole.
    claim = {**observed, "sync_version": 2, "title": "eie", "line_provenance": "enriched"}
    with writer_node("odoo-plasticos-sync"):
        refused = await handle_sync(SYNTHNEUTRAL, {"entity_type": "stations", "batch": [claim]})
    assert refused["synced_count"] == 0, refused
    assert [row["id"] for row in refused["rows"]] == ["st-2"], refused
    assert await graph_driver.execute_query(query, parameters={}, database=SYNTHNEUTRAL) == before


# ── Item 16: an enriched batch racing an observed one ──────────────────────────


@pytest.mark.asyncio
async def test_an_enriched_batch_racing_an_observed_one_never_lands(unlive: list[str], graph_driver: Any) -> None:
    from engine.handlers import TwoWriterContractNotLiveError

    site = "race"
    for n in range(1, ROUNDS + 1):
        observed = odoo(site, 2 * n, [line("A", "K1", direction="in"), line(f"O{n}", "K2")], title=f"odoo {n}")
        eie, _ = enriched(("line_provenance", "field", "keyed_line", "unkeyed_line")[n % 4], site, 2 * n + 1)
        pair = [sync(TWOWRITER, "sites", observed), sync(TWOWRITER, "sites", eie)]
        if n % 2:
            pair.reverse()
        results = await asyncio.gather(*pair, return_exceptions=True)
        refused = [r for r in results if isinstance(r, BaseException)]
        written = [r for r in results if not isinstance(r, BaseException)]
        assert [type(r) for r in refused] == [TwoWriterContractNotLiveError]
        assert [r["status"] for r in written] == ["success"]
        snap = await snapshot(graph_driver, site)
        [(_, props)] = snap["nodes"]
        assert props["title"] == f"odoo {n}"
        assert "enriched" not in props.values()
        assert {p["line_id"] for _, _, p in snap["lines"] if "line_id" in p} == {"A", f"O{n}"}
        assert all(p.get("provenance") != "enriched" for _, _, p in snap["lines"])
        assert {code for _, code, _ in snap["lines"]} == {"K1", "K2"}
