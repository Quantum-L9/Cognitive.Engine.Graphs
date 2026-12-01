"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, provenance, two-writer, witness]
owner: engine-team
status: active
--- /L9_META ---

l-p22-provenance-marker FACT witness on Neo4j 5.18 Enterprise.

Configuration under test: ``sync_provenance_precedence_enabled`` on,
``sync_writer_scoped_line_delete_enabled`` off, a domain (the twowriter pack)
that declares ``line_provenance`` and two writers. Admission refuses that
configuration today (``engine/sync/row_contract.py`` ``provenance_defects``);
the witness bypasses only that refusal, by patching
``row_contract._writer_scoped_enabled`` (whose sole caller is the marker
exemption), so the Cypher written is exactly what the configuration generates.

Witnessed: the legacy stale-line delete removes keyed lines the other writer
wrote, in both directions. This is why precedence-only with a declared
``line_provenance`` is an invalid configuration, not a safe one.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from engine.config.settings import settings

pytestmark = [pytest.mark.integration, pytest.mark.finding("M-P22")]

DOMAIN = "twowriter"
PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"
OBSERVED = "observed"
ENRICHED = "enriched"


@pytest_asyncio.fixture
async def twowriter(graph_driver: Any) -> AsyncGenerator[None, None]:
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
def precedence_only_admitted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    # Bypass only the admission refusal of the marker; the generator still sees writer-scoped off.
    monkeypatch.setattr("engine.sync.row_contract._writer_scoped_enabled", lambda: True)


def _line(line_id: str, provenance: str, code: str = "K1") -> dict[str, Any]:
    return {"code": code, "line_id": line_id, "provenance": provenance}


def _row(site: str, version: int, writer: str, lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {"site_id": site, "sync_version": version, "line_provenance": writer, "lines": lines}


async def _sync(*rows: dict[str, Any]) -> None:
    from engine.handlers import handle_sync

    result = await handle_sync(DOMAIN, {"entity_type": "sites", "batch": list(rows)})
    assert result["status"] == "success", result


async def _keyed(graph_driver: Any, site: str) -> set[str]:
    """The keyed line ids of ``site``. Off the writer-scoped path the edge stores no item
    provenance, so which writer wrote a line is known only from the sync that wrote it."""
    rows = await graph_driver.execute_query(
        "MATCH (:Site {site_id: $site})-[r:HANDLES]->(:Kind) WHERE r.line_id IS NOT NULL RETURN r.line_id AS line_id",
        parameters={"site": site},
        database=DOMAIN,
    )
    return {row["line_id"] for row in rows}


@pytest.mark.asyncio
async def test_enriched_line_list_removes_observed_lines(
    graph_driver: Any, twowriter: None, precedence_only_admitted: None
) -> None:
    await _sync(_row("s-1", 1, OBSERVED, [_line("1", OBSERVED), _line("2", OBSERVED, code="K2")]))
    assert await _keyed(graph_driver, "s-1") == {"1", "2"}  # written by the observed writer

    await _sync(_row("s-1", 2, ENRICHED, [_line("3", ENRICHED)]))

    # The observed writer's lines 1 and 2 are gone: cross-writer removal.
    assert await _keyed(graph_driver, "s-1") == {"3"}


@pytest.mark.asyncio
async def test_observed_line_list_removes_enriched_lines(
    graph_driver: Any, twowriter: None, precedence_only_admitted: None
) -> None:
    await _sync(_row("s-2", 1, ENRICHED, [_line("7", ENRICHED)]))
    assert await _keyed(graph_driver, "s-2") == {"7"}  # written by the enriched writer

    await _sync(_row("s-2", 2, OBSERVED, [_line("8", OBSERVED)]))

    # The enriched writer's line 7 is gone: the reverse also happens.
    assert await _keyed(graph_driver, "s-2") == {"8"}
