"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, two-writer, extensions]
owner: engine-team
status: active
--- /L9_META ---

L10 enriched extension capture (FROZEN two-writer addendum A2, D18-D22) on Neo4j.

The two writers of the FROZEN two-writer contract (``tests/integration/test_two_writer_lines.py``)
sync the synthetic ``twowriter`` domain (``tests/fixtures/two_writer_packs``) through
``handle_sync`` against testcontainers Neo4j 5.18 Enterprise, with
``sync_enriched_extension_capture_enabled`` on. Witnesses, each reading the stored graph back:

* X1 an enriched row's undeclared keys are stored as ``xenr_<name>`` with the
  enriched label and confidence; an observed row's never are;
* X2 a row out of the D21 bounds, or with an invalid confidence, is refused whole;
  the batch's other rows are written;
* X3 omitted = no change; an explicit null never clears a captured value;
* X4 a declared value's confidence moves with it: kept with a kept value,
  removed when an observed value replaces it;
* X5 a keyed line item captures on the line edge, beside the item's confidences;
* X6 promotion (D22) copies a captured value into the newly declared property
  only where that is null, then removes the ``xenr_`` copy;
* X7 both writers in parallel, 24 rounds, capture and confidences included;
* X8 admin ``extensions_report`` names the captured keys and returns no value;
* X9 flag off: the undeclared keys are dropped, as on main.
"""

from __future__ import annotations

import asyncio
import random
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from engine.config.settings import settings

pytestmark = pytest.mark.integration

DOMAIN = "twowriter"
PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"
OBSERVED = "observed"
ENRICHED = "enriched"
ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"


def _init(graph_driver: Any, packs: Path) -> None:
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(packs)))


@pytest_asyncio.fixture
async def capture_deps(graph_driver: Any) -> AsyncGenerator[None, None]:
    """handle_sync over the twowriter pack; wipes its database after the test."""
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, DOMAIN)
    _init(graph_driver, PACKS)
    yield
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=DOMAIN)


@pytest.fixture
def two_writer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})


@pytest.fixture
def capture_on(two_writer_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)


def line(line_id: str, provenance: str, *, code: str = "K1", **values: Any) -> dict[str, Any]:
    return {"code": code, "line_id": line_id, "provenance": provenance, **values}


def odoo(site: str, version: int, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    """An observed row: declared governed values beside their observed companion, extras as given."""
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": OBSERVED}
    for name, value in values.items():
        row[name] = value
        if name in {"title", "capacity"}:
            row[f"{name}_provenance"] = OBSERVED
    if lines is not None:
        row["lines"] = lines
    return row


def eie(site: str, version: int, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": ENRICHED}
    for name, value in values.items():
        row[name] = value
        if name in {"title", "capacity"}:
            row[f"{name}_provenance"] = ENRICHED
    if lines is not None:
        row["lines"] = lines
    return row


async def sync(*rows: Any, node: str | None = None) -> dict[str, Any]:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    if node is None:
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        node = EIE_NODE if first.get("line_provenance") == ENRICHED else ODOO_NODE
    with writer_node(node):
        result = await handle_sync(DOMAIN, {"entity_type": "sites", "batch": list(rows)})
    assert result["status"] == "success", result
    return result


async def site_props(graph_driver: Any, site: str) -> dict[str, Any]:
    rows = await graph_driver.execute_query(
        "MATCH (s:Site {site_id: $site}) RETURN properties(s) AS props", parameters={"site": site}, database=DOMAIN
    )
    assert len(rows) == 1, rows
    return dict(rows[0]["props"])


async def line_props(graph_driver: Any, site: str) -> dict[str, dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r:HANDLES]->(:Kind) WHERE r.line_id IS NOT NULL "
        "RETURN r.line_id AS line_id, properties(r) AS props",
        parameters={"site": site},
        database=DOMAIN,
    )
    return {row["line_id"]: dict(row["props"]) for row in rows}


def captured(props: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in props.items() if key.startswith("xenr_")}


# ── X1-X5 ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_x1_enriched_undeclared_keys_are_captured_never_observed_ones(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    result = await sync(
        eie("x1", 1, grade="A", grade_confidence=0.8, tags=["food", "bulk"], employees=40, audited=True)
    )
    assert result["ack_schema"] == "l9.ceg.sync-ack/v1"
    assert result["ack_extensions"] == "l9.ceg.sync-ack/v1.1"
    assert result["extensions"] == {
        "captured": {"audited": 1, "employees": 1, "grade": 1, "tags": 1},
        "rejected_rows": 0,
    }
    observed = await sync(odoo("x1", 1, grade="B", region="north", title="Odoo"))
    assert observed["extensions"] == {"captured": {}, "rejected_rows": 0}
    assert observed["undeclared_properties"] == {"grade": 1, "region": 1}
    props = await site_props(graph_driver, "x1")
    assert captured(props) == {
        "xenr_grade": "A",
        "xenr_grade_provenance": ENRICHED,
        "xenr_grade_confidence": 0.8,
        "xenr_tags": ["food", "bulk"],
        "xenr_tags_provenance": ENRICHED,
        "xenr_employees": 40,
        "xenr_employees_provenance": ENRICHED,
        "xenr_audited": True,
        "xenr_audited_provenance": ENRICHED,
    }
    assert "grade" not in props
    assert "region" not in props


@pytest.mark.asyncio
async def test_x2_an_out_of_bounds_row_is_refused_whole(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    bad_value = {**eie("x2-bad", 1, title="T"), "nested": {"a": 1}}
    bad_confidence = eie("x2-conf", 1, title="T", title_confidence=1.5)
    too_many = eie("x2-many", 1, **{f"k{index}": index for index in range(33)})
    result = await sync(eie("x2-ok", 1, grade="A"), bad_value, bad_confidence, too_many)
    assert result["synced_count"] == 1
    assert [(row["id"], row["outcome"], row["reason"]) for row in result["rows"]] == [
        ("x2-bad", "refused", "extension_property_rejected"),
        ("x2-conf", "refused", "confidence_invalid"),
        ("x2-many", "refused", "extension_property_rejected"),
    ]
    assert result["extensions"] == {"captured": {"grade": 1}, "rejected_rows": 3}
    rows = await graph_driver.execute_query(
        "MATCH (s:Site) RETURN s.site_id AS site ORDER BY site", parameters={}, database=DOMAIN
    )
    assert [row["site"] for row in rows] == ["x2-ok"]


@pytest.mark.asyncio
async def test_x3_omitted_is_no_change_and_null_never_clears(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    await sync(eie("x3", 1, grade="A", grade_confidence=0.6, size=3))
    await sync(eie("x3", 2, title="graph-only run"))  # no extension keys at all
    await sync(eie("x3", 3, grade=None, size=None, grade_confidence=None))
    props = await site_props(graph_driver, "x3")
    assert (props["xenr_grade"], props["xenr_grade_confidence"], props["xenr_size"]) == ("A", 0.6, 3)
    await sync(eie("x3", 4, grade="B"))  # a new value without confidence: the old one goes
    props = await site_props(graph_driver, "x3")
    assert props["xenr_grade"] == "B"
    assert "xenr_grade_confidence" not in props


@pytest.mark.asyncio
async def test_x4_a_declared_confidence_moves_with_its_value(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    await sync(eie("x4", 1, title="EIE", title_confidence=0.9, capacity=5.0, capacity_confidence=0.3))
    props = await site_props(graph_driver, "x4")
    assert (props["title"], props["title_confidence"], props["capacity_confidence"]) == ("EIE", 0.9, 0.3)
    # Observed replaces title: its confidence goes; capacity is not sent: untouched.
    await sync(odoo("x4", 1, title="Odoo", title_confidence=0.1))
    props = await site_props(graph_driver, "x4")
    assert (props["title"], props["title_provenance"]) == ("Odoo", OBSERVED)
    assert "title_confidence" not in props
    assert props["capacity_confidence"] == 0.3
    # Enriched over observed keeps the value: its confidence is not written.
    await sync(eie("x4", 2, title="EIE again", title_confidence=0.95))
    props = await site_props(graph_driver, "x4")
    assert props["title"] == "Odoo"
    assert "title_confidence" not in props


@pytest.mark.asyncio
async def test_x5_a_line_item_captures_on_its_line_edge(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    await sync(odoo("x5", 1, [line("1", OBSERVED, direction="in", form=None)]))
    result = await sync(
        eie(
            "x5",
            1,
            [
                line("1", ENRICHED, direction="out", form="PELLET", form_confidence=0.7, colour="red"),
                line("2", ENRICHED, direction="out", direction_confidence=0.5, colour="blue", colour_confidence=0.2),
            ],
        )
    )
    assert result["extensions"]["captured"] == {"lines[].colour": 2}
    lines = await line_props(graph_driver, "x5")
    one, two = lines["1"], lines["2"]
    # Line 1 stays observed: direction kept (no confidence written), the null form filled with its confidence.
    assert (one["direction"], one["form"], one["provenance"]) == ("in", "PELLET", OBSERVED)
    assert "direction_confidence" not in one
    assert one["form_confidence"] == 0.7
    assert captured(one) == {"xenr_colour": "red", "xenr_colour_provenance": ENRICHED}
    assert (two["direction"], two["direction_confidence"]) == ("out", 0.5)
    assert captured(two) == {
        "xenr_colour": "blue",
        "xenr_colour_provenance": ENRICHED,
        "xenr_colour_confidence": 0.2,
    }
    kinds = await graph_driver.execute_query(
        "MATCH (k:Kind) RETURN properties(k) AS props", parameters={}, database=DOMAIN
    )
    assert all(not key.startswith(("xenr_", "_l9_ext")) for row in kinds for key in row["props"])


# ── X6 promotion ──────────────────────────────────────────────────────────────


def _pack_declaring(tmp_path: Path, *names: str) -> Path:
    """A copy of the twowriter pack whose Site declares ``names`` (each with a provenance companion)."""
    root = tmp_path / "packs"
    shutil.copytree(PACKS, root)
    path = root / DOMAIN / "spec.yaml"
    data = yaml.safe_load(path.read_text())
    site = next(node for node in data["ontology"]["nodes"] if node["label"] == "Site")
    for name in names:
        site["properties"].append({"name": name, "type": "string"})
        site["properties"].append({"name": f"{name}_provenance", "type": "enum", "values": [OBSERVED, ENRICHED]})
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return root


@pytest.mark.asyncio
async def test_x6_promotion_copies_into_a_null_declared_property_only(
    capture_deps: None, graph_driver: Any, capture_on: None, tmp_path: Path
) -> None:
    await sync(eie("x6-null", 1, grade="A", grade_confidence=0.4))
    await sync(eie("x6-set", 1, grade="A", grade_confidence=0.4))
    # A reviewed pack declares grade; x6-set receives an observed grade first.
    _init(graph_driver, _pack_declaring(tmp_path, "grade"))
    await sync(odoo("x6-set", 2, grade="OBS", grade_provenance=OBSERVED))
    await sync(odoo("x6-null", 2))
    promoted = await site_props(graph_driver, "x6-null")
    assert (promoted["grade"], promoted["grade_provenance"], promoted["grade_confidence"]) == ("A", ENRICHED, 0.4)
    assert captured(promoted) == {}
    kept = await site_props(graph_driver, "x6-set")
    assert (kept["grade"], kept["grade_provenance"]) == ("OBS", OBSERVED)
    assert "grade_confidence" not in kept
    assert captured(kept) == {}


@pytest.mark.asyncio
async def test_x6_promotion_off_leaves_the_capture(
    capture_deps: None, graph_driver: Any, capture_on: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sync(eie("x6-off", 1, grade="A"))
    monkeypatch.setattr(settings, "sync_extension_promotion_enabled", False)
    _init(graph_driver, _pack_declaring(tmp_path, "grade"))
    await sync(odoo("x6-off", 2))
    props = await site_props(graph_driver, "x6-off")
    assert "grade" not in props
    assert props["xenr_grade"] == "A"


# ── X7 concurrency ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_x7_concurrent_writers_keep_every_capture_invariant(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    """Both writers sync one site in parallel, 24 rounds, random order and jitter."""
    await graph_driver.execute_query(
        "CREATE CONSTRAINT extension_site_id IF NOT EXISTS FOR (s:Site) REQUIRE s.site_id IS UNIQUE",
        parameters={},
        database=DOMAIN,
    )
    rng = random.Random(20261201)
    try:
        for round_ in range(1, 25):
            observed = odoo(
                "x7",
                round_,
                [line("A", OBSERVED, direction="in", form=None)],
                title=f"odoo-{round_}",
                grade="observed-never-captured",
            )
            enriched = eie(
                "x7",
                round_,
                [line("A", ENRICHED, direction="out", form="PELLET", colour=f"c{round_}")],
                title=f"eie-{round_}",
                title_confidence=0.5,
                grade=f"g{round_}",
                grade_confidence=round_ / 100,
            )
            writers = [observed, enriched]
            rng.shuffle(writers)

            async def run(row: dict[str, Any]) -> dict[str, Any]:
                await asyncio.sleep(rng.random() / 100)
                return await sync(row)

            results = await asyncio.gather(*(run(row) for row in writers))
            for result in results:
                assert (result["synced_count"], result["stale_count"], result["rows"]) == (1, 0, []), round_
            props = await site_props(graph_driver, "x7")
            assert (props["title"], props["title_provenance"]) == (f"odoo-{round_}", OBSERVED), round_
            assert "title_confidence" not in props, round_  # observed holds title: no enriched confidence beside it
            assert (props["xenr_grade"], props["xenr_grade_confidence"]) == (f"g{round_}", round_ / 100), round_
            assert props["xenr_grade_provenance"] == ENRICHED
            lines = await line_props(graph_driver, "x7")
            assert (lines["A"]["direction"], lines["A"]["provenance"]) == ("in", OBSERVED), round_
            assert lines["A"]["xenr_colour"] == f"c{round_}", round_
    finally:
        await graph_driver.execute_query("DROP CONSTRAINT extension_site_id IF EXISTS", parameters={}, database=DOMAIN)


# ── X8 report, X9 flag off ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_x8_extensions_report_names_keys_never_values(
    capture_deps: None, graph_driver: Any, capture_on: None
) -> None:
    from engine.handlers import handle_admin

    await sync(eie("r1", 1, [line("1", ENRICHED, colour="secret-red")], grade="secret-A", employees=4))
    await sync(eie("r2", 1, grade="secret-B"))
    report = await handle_admin(DOMAIN, {"subaction": "extensions_report"})
    assert (report["status"], report["subaction"], report["domain_id"]) == (
        "extensions_report",
        "extensions_report",
        DOMAIN,
    )
    assert report["captures"] == [
        {"kind": "node", "label": "Site", "key": "employees", "stored_as": "xenr_employees", "count": 1, "types": ["int"], "declared": False},
        {"kind": "node", "label": "Site", "key": "grade", "stored_as": "xenr_grade", "count": 2, "types": ["string"], "declared": False},
        {
            "kind": "line", "label": "Site", "edge": "HANDLES", "field": "lines", "key": "colour",
            "stored_as": "xenr_colour", "count": 1, "types": ["string"], "declared": False,
        },
    ]  # fmt: skip
    assert "secret" not in repr(report)


@pytest.mark.asyncio
async def test_x8_extensions_report_is_disabled_with_capture_off(
    capture_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    from engine.handlers import handle_admin

    report = await handle_admin(DOMAIN, {"subaction": "extensions_report"})
    assert (report["status"], report["subaction"]) == ("disabled", "extensions_report")


@pytest.mark.asyncio
async def test_x9_flag_off_drops_undeclared_keys_as_on_main(
    capture_deps: None, graph_driver: Any, two_writer_on: None
) -> None:
    result = await sync(eie("x9", 1, [line("1", ENRICHED, colour="red")], grade="A", title="T", title_confidence=0.9))
    assert "ack_extensions" not in result
    assert result["undeclared_properties"] == {"grade": 1, "lines[].colour": 1, "title_confidence": 1}
    props = await site_props(graph_driver, "x9")
    assert captured(props) == {}
    assert "title_confidence" not in props
    assert captured((await line_props(graph_driver, "x9"))["1"]) == {}
