"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, two-writer, extensions, witness]
owner: engine-team
status: active
--- /L9_META ---

l-line-takeover-witness: an observed write taking over an enriched keyed line, on Neo4j.

Spec: docs/campaigns/last-mile-11-30-26/lanes/l-line-takeover-witness.md. Tests only;
the expected behaviour is a reading of ``engine/sync/generator.py`` (keyed MERGE,
item provenance, ``X_confidence`` removal, retained-foreign counting). A witness
that fails is a PRODUCT finding to report, never a test to adjust.

The two writers of the FROZEN two-writer contract sync the synthetic ``twowriter``
domain (``tests/fixtures/two_writer_packs``) through ``handle_sync``, as
``tests/integration/test_two_writer_lines.py`` and
``tests/integration/test_extension_capture.py`` do: two-writer flags on, writer map
``odoo-plasticos-sync`` -> observed and ``enrichment-engine`` -> enriched, writer
node bound per call. Extension capture is on too: it is what stores an enriched
line value's ``X_confidence`` and an undeclared item key as ``xenr_<name>``.

The line L is keyed ``line_id`` "k" on child ``Kind`` "K1"; the governed edge
value X is ``direction``.

* (a) Odoo sends k, K1, direction "in" over EIE's enriched L: same edge, X replaced,
  provenance observed, ``direction_confidence`` removed, ``xenr_*`` untouched; a
  later empty EIE list keeps L, a later Odoo list without k removes it.
* (b) Odoo sends k, K1 with direction null or omitted: X and its confidence kept.
* (c) Odoo sends k on a different child K2: a second edge; the enriched one stays,
  counted ``retained_foreign``.
"""

from __future__ import annotations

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
ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"
LINE = "k"


@pytest_asyncio.fixture
async def takeover_deps(graph_driver: Any) -> AsyncGenerator[None, None]:
    """handle_sync over the twowriter pack; wipes its database before and after the test."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state
    from tests.conftest import _create_database

    await _create_database(graph_driver, DOMAIN)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=DOMAIN)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(PACKS)))
    yield
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=DOMAIN)


@pytest.fixture
def two_writer_capture_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)


def line(line_id: str, provenance: str, *, code: str = "K1", **values: Any) -> dict[str, Any]:
    return {"code": code, "line_id": line_id, "provenance": provenance, **values}


def odoo(site: str, version: int, lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {"site_id": site, "sync_version": version, "line_provenance": OBSERVED, "lines": lines}


def eie(site: str, version: int, lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {"site_id": site, "sync_version": version, "line_provenance": ENRICHED, "lines": lines}


async def sync(row: dict[str, Any]) -> dict[str, Any]:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    node = EIE_NODE if row["line_provenance"] == ENRICHED else ODOO_NODE
    with writer_node(node):
        result = await handle_sync(DOMAIN, {"entity_type": "sites", "batch": [row]})
    assert result["status"] == "success", result
    assert result["rows"] == [], result  # no row refused
    return result


async def edges(graph_driver: Any, site: str) -> list[dict[str, Any]]:
    """Every HANDLES edge of ``site``: its element id, child code and properties."""
    rows = await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r:HANDLES]->(k:Kind) "
        "RETURN elementId(r) AS id, k.code AS code, properties(r) AS props "
        "ORDER BY k.code, coalesce(r.line_id, '')",
        parameters={"site": site},
        database=DOMAIN,
    )
    return [{"id": row["id"], "code": row["code"], "props": dict(row["props"])} for row in rows]


def captured(props: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in props.items() if key.startswith("xenr_")}


async def _enriched_line(graph_driver: Any, site: str) -> dict[str, Any]:
    """EIE writes L: line k on K1, governed direction "out" with confidence 0.8, one captured key."""
    await sync(eie(site, 1, [line(LINE, ENRICHED, direction="out", direction_confidence=0.8, colour="red")]))
    (edge,) = await edges(graph_driver, site)
    props = edge["props"]
    assert (edge["code"], props["line_id"], props["direction"], props["provenance"]) == ("K1", LINE, "out", ENRICHED)
    assert props["direction_confidence"] == 0.8
    assert captured(props) == {"xenr_colour": "red", "xenr_colour_provenance": ENRICHED}
    return edge


# ── (a) ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_an_observed_value_takes_over_the_enriched_line(
    takeover_deps: None, graph_driver: Any, two_writer_capture_on: None
) -> None:
    before = await _enriched_line(graph_driver, "a")

    await sync(odoo("a", 1, [line(LINE, OBSERVED, direction="in")]))
    (after,) = await edges(graph_driver, "a")
    # The keyed MERGE matched the same edge (generator.py:799): no second edge, same identity.
    assert after["id"] == before["id"]
    assert (after["code"], after["props"]["line_id"]) == ("K1", LINE)
    # X replaced and the item provenance flipped to observed (generator.py:110-164).
    assert after["props"]["direction"] == "in"
    assert after["props"]["provenance"] == OBSERVED
    # The enriched confidence went with the replaced value (generator.py:218-238, 733-737).
    assert "direction_confidence" not in after["props"]
    # The captured extension is untouched.
    assert captured(after["props"]) == captured(before["props"])

    # A later empty EIE list does not delete L: it is now observed, not EIE's line.
    await sync(eie("a", 2, []))
    (kept,) = await edges(graph_driver, "a")
    assert kept["id"] == before["id"]
    assert (kept["props"]["direction"], kept["props"]["provenance"]) == ("in", OBSERVED)

    # A later Odoo list without k deletes it.
    await sync(odoo("a", 2, [line("other", OBSERVED, direction="in")]))
    remaining = await edges(graph_driver, "a")
    assert [edge["props"]["line_id"] for edge in remaining] == ["other"]
    assert before["id"] not in {edge["id"] for edge in remaining}


# ── (b) ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("send", ["null", "omitted"])
async def test_b_a_null_or_omitted_observed_value_keeps_x_and_its_confidence(
    takeover_deps: None, graph_driver: Any, two_writer_capture_on: None, send: str
) -> None:
    site = f"b-{send}"
    before = await _enriched_line(graph_driver, site)

    item = line(LINE, OBSERVED, direction=None) if send == "null" else line(LINE, OBSERVED)
    await sync(odoo(site, 1, [item]))
    (after,) = await edges(graph_driver, site)
    assert after["id"] == before["id"]
    assert after["props"]["direction"] == "out"
    assert after["props"]["direction_confidence"] == 0.8
    assert captured(after["props"]) == captured(before["props"])


# ── (c) ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_c_the_same_line_id_on_another_child_is_a_second_edge(
    takeover_deps: None, graph_driver: Any, two_writer_capture_on: None
) -> None:
    before = await _enriched_line(graph_driver, "c")

    result = await sync(odoo("c", 1, [line(LINE, OBSERVED, code="K2", direction="in")]))
    found = await edges(graph_driver, "c")
    assert [(edge["code"], edge["props"]["line_id"]) for edge in found] == [("K1", LINE), ("K2", LINE)]
    enriched, observed = found
    # The enriched edge stays, as it was.
    assert enriched["id"] == before["id"]
    assert enriched["props"] == before["props"]
    assert (observed["props"]["direction"], observed["props"]["provenance"]) == ("in", OBSERVED)
    # Counted as retained foreign (generator.py:778-779).
    assert result["lines"]["retained_foreign"] == 1
    assert result["lines"]["removed_stale"] == 0
