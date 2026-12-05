"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, taxonomy-edges, ordering]
owner: engine-team
status: active
--- /L9_META ---

F-S4-6: a node sync whose taxonomy edge names a target node that does not exist yet.

Finding (docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4-RESULT.md:189):
interventions synced before their objective write no ``ADVANCES`` edge (the taxonomy
OPTIONAL MATCH finds no target), ``match`` then returns no row, and every sync batch still
reported plain success. The S3/S4 shape is reproduced with the ``l9-org`` design pack on a
disposable real Neo4j.

The sync result now names the edges it could not write (``taxonomy_unlinked``); with
``sync_taxonomy_missing_target_refused_enabled`` on, such a batch is refused and nothing is
written. With the flag off, the write itself is unchanged.
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.integration

TENANT = "l9-org"
OBJECTIVE = {"objective_id": "obj-1", "source_class": "curated"}
INTERVENTIONS = [
    {"intervention_id": "C0", "objective_id": "obj-1", "intervention_kind": "no_intervention", "estimated_effort": 0.0},
    {"intervention_id": "C1", "objective_id": "obj-1", "intervention_kind": "change", "estimated_effort": 40.0},
]


@pytest_asyncio.fixture
async def l9_org(graph_driver: Any, tmp_path: Path) -> AsyncGenerator[Any, None]:
    """The l9-org pack served from a temporary root, on its own disposable database."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    await graph_driver.execute_query(
        cypher=f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    (tmp_path / TENANT).mkdir()
    shutil.copy(DESIGN_PACKS_ROOT / TENANT / "spec.yaml", tmp_path / TENANT / "spec.yaml")
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    yield graph_driver
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


async def _sync(entity_type: str, batch: list[dict[str, Any]]) -> dict[str, Any]:
    from engine.handlers import handle_sync

    return await handle_sync(TENANT, {"entity_type": entity_type, "batch": batch})


async def _advances(driver: Any) -> int:
    rows = await driver.execute_query(
        cypher="MATCH (:Intervention)-[r:ADVANCES]->(:Objective) RETURN count(r) AS edges",
        parameters={},
        database=TENANT,
    )
    return int(rows[0]["edges"])


async def _matched(driver: Any) -> list[str]:
    from engine.handlers import handle_match

    result = await handle_match(
        TENANT, {"query": {"objective_id": "obj-1"}, "match_direction": "strategic_unblock", "top_n": 10}
    )
    return sorted(row["candidate"]["intervention_id"] for row in result["candidates"])


@pytest.mark.asyncio
async def test_interventions_before_their_objective_report_the_edges_not_written(l9_org: Any) -> None:
    result = await _sync("interventions", INTERVENTIONS)

    # The batch is not silently successful: both ADVANCES edges were not written.
    assert result["status"] == "success"
    assert result["taxonomy_unlinked"] == {"ADVANCES": 2}
    assert await _advances(l9_org) == 0
    # The order dependence the finding describes: the objective arriving later links nothing.
    objective = await _sync("objectives", [OBJECTIVE])
    assert "taxonomy_unlinked" not in objective
    assert await _advances(l9_org) == 0
    assert await _matched(l9_org) == []


@pytest.mark.asyncio
async def test_objective_first_links_every_intervention_and_reports_nothing(l9_org: Any) -> None:
    await _sync("objectives", [OBJECTIVE])
    result = await _sync("interventions", INTERVENTIONS)

    assert result["status"] == "success"
    assert "taxonomy_unlinked" not in result
    assert await _advances(l9_org) == 2
    assert await _matched(l9_org) == ["C0", "C1"]


@pytest.mark.asyncio
async def test_a_row_naming_no_target_is_not_counted(l9_org: Any) -> None:
    """Only a named target that is absent counts; a row naming none links nothing by design."""
    from engine.handlers import _require_deps, _taxonomy_unlinked_counts
    from engine.sync.generator import SyncGenerator

    spec = _require_deps()[1].load_domain(TENANT)
    endpoint = next(e for e in spec.sync.endpoints if e.targetnode == "Intervention")
    generator = SyncGenerator(spec)
    # objective_id is required on an Intervention row, so the probe is exercised directly.
    batch, _ = generator.project_batch(
        endpoint, [{"intervention_id": "C9", "objective_id": None}, {"intervention_id": "C8", "objective_id": "absent"}]
    )
    assert await _taxonomy_unlinked_counts(l9_org, generator, endpoint, batch, TENANT) == {"ADVANCES": 1}


@pytest.mark.asyncio
async def test_flag_on_refuses_the_batch_and_writes_nothing(l9_org: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings
    from engine.handlers import ValidationError

    monkeypatch.setattr(settings, "sync_taxonomy_missing_target_refused_enabled", True)
    with pytest.raises(ValidationError, match="ADVANCES"):
        await _sync("interventions", INTERVENTIONS)
    rows = await l9_org.execute_query(
        cypher="MATCH (n:Intervention) RETURN count(n) AS nodes", parameters={}, database=TENANT
    )
    assert rows[0]["nodes"] == 0

    # In the right order the same batch is accepted under the flag.
    await _sync("objectives", [OBJECTIVE])
    result = await _sync("interventions", INTERVENTIONS)
    assert "taxonomy_unlinked" not in result
    assert await _advances(l9_org) == 2


@pytest.mark.asyncio
async def test_report_flag_off_runs_no_check_and_restores_the_previous_path(
    l9_org: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.sync.generator import SyncGenerator

    def _no_probe(*_args: Any, **_kwargs: Any) -> list[tuple[str, str]]:
        msg = "taxonomy probe ran with sync_taxonomy_unlinked_report_enabled off"
        raise AssertionError(msg)

    monkeypatch.setattr(settings, "sync_taxonomy_unlinked_report_enabled", False)
    monkeypatch.setattr(SyncGenerator, "taxonomy_target_probes", _no_probe)
    result = await _sync("interventions", INTERVENTIONS)
    assert result["status"] == "success"
    assert "taxonomy_unlinked" not in result
    assert await _advances(l9_org) == 0


@pytest.mark.asyncio
async def test_a_failed_check_reports_unavailable_and_still_writes(
    l9_org: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report only: a failed check is surfaced as unknown, never as zero, and never blocks the write."""
    from engine.config.settings import settings
    from engine.handlers import ExecutionError
    from engine.sync.generator import SyncGenerator

    def _broken_probe(*_args: Any, **_kwargs: Any) -> list[tuple[str, str]]:
        return [("ADVANCES", "RETURN this_is_not_cypher(")]

    monkeypatch.setattr(SyncGenerator, "taxonomy_target_probes", _broken_probe)
    result = await _sync("interventions", INTERVENTIONS)
    assert result["status"] == "success"
    assert result["taxonomy_unlinked_unavailable"] is True
    assert "taxonomy_unlinked" not in result
    rows = await l9_org.execute_query(
        cypher="MATCH (n:Intervention) RETURN count(n) AS nodes", parameters={}, database=TENANT
    )
    assert rows[0]["nodes"] == 2

    # Refusal depends on the check, so with refusal on a failed check fails closed.
    monkeypatch.setattr(settings, "sync_taxonomy_missing_target_refused_enabled", True)
    with pytest.raises(ExecutionError, match="taxonomy target check failed"):
        await _sync("interventions", [{**INTERVENTIONS[0], "intervention_id": "C7"}])
    rows = await l9_org.execute_query(
        cypher="MATCH (n:Intervention {intervention_id: 'C7'}) RETURN count(n) AS nodes", parameters={}, database=TENANT
    )
    assert rows[0]["nodes"] == 0


def test_flag_defaults() -> None:
    from engine.config.settings import Settings

    assert Settings.model_fields["sync_taxonomy_unlinked_report_enabled"].default is True
    assert Settings.model_fields["sync_taxonomy_missing_target_refused_enabled"].default is False
