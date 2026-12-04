"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, relationship, evidence, provenance, identity, odoo-shape, synthetic]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_observed_association_odoo_shape.py
W4-S (campaign eie-capability-realization-iii-iv, ACCEPTANCE C01-C06) against a
real Neo4j Enterprise: CEG's existing relationship sync writes, replays and
refuses the Odoo-shaped observed association with no engine change.

Two synthetic tenants (the neutral cheese-aging root plus a namespaced
``Facility`` and the neutral ``TEST_OBSERVED_LINK`` edge, built by
tests/unit/test_observed_association_odoo_shape.py) are written to a temporary
pack root. Nothing here is the plasticos mapping (UP-9 is not admitted). The
per-type ``(_tenant, evidence_ref)`` uniqueness constraint replay depends on
needs the Enterprise image the session fixture starts.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from engine.handlers import ObservedAssociationRejectedError, ValidationError, handle_sync, init_dependencies
from engine.state import get_state
from tests.unit.test_observed_association_odoo_shape import (
    EDGE,
    ENTITY_TYPE,
    FROM_REF,
    NAMESPACE,
    ODOO_KEY,
    SOURCE_REF,
    TO_REF,
    odoo_row,
    synthetic_odoo_shape_spec,
)

pytestmark = pytest.mark.integration

TENANT_A = "it-odoo-shape-a"
TENANT_B = "it-odoo-shape-b"
TENANTS = (TENANT_A, TENANT_B)
EDGE_COUNT = f"MATCH ()-[r:{EDGE}]->() RETURN count(r) AS n"
EDGE_PROPS = (
    f"MATCH (a:Facility)-[r:{EDGE}]->(b:Facility) RETURN a.facility_id AS a, b.facility_id AS b, "
    "r.evidence_ref AS evidence_ref, r.source_ref AS source_ref, r.confidence AS confidence, "
    "r._tenant AS tenant, r.observed_association AS key"
)


@pytest.fixture(scope="module")
def domains_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("odoo-shape-domains")
    for tenant in TENANTS:
        (root / tenant).mkdir()
        spec = synthetic_odoo_shape_spec(domain_id=tenant)
        (root / tenant / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    return root


async def _wipe(driver: GraphDriver) -> None:
    for tenant in TENANTS:
        await driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=tenant)


async def _count(driver: GraphDriver, tenant: str, cypher: str = EDGE_COUNT) -> int:
    [row] = await driver.execute_query(cypher, database=tenant)
    return int(row["n"])


async def _edges(driver: GraphDriver, tenant: str) -> list[dict[str, Any]]:
    return list(await driver.execute_query(EDGE_PROPS, database=tenant))


async def _facilities(tenant: str, refs: list[str]) -> None:
    await handle_sync(tenant, {"entity_type": "facilities", "batch": [{"facility_id": ref} for ref in refs]})


async def _link(tenant: str, row: dict[str, Any]) -> dict[str, Any]:
    return await handle_sync(tenant, {"entity_type": ENTITY_TYPE, "batch": [row]})


@pytest_asyncio.fixture
async def graph(
    graph_driver: GraphDriver, domains_root: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[GraphDriver, None]:
    monkeypatch.setattr(settings, "relationship_sync_enabled", True)
    monkeypatch.setattr(settings, "observed_association_required", True)
    for tenant in TENANTS:
        await graph_driver.execute_query(f"CREATE DATABASE `{tenant}` IF NOT EXISTS WAIT", database="system")
    await _wipe(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(domains_root)))
    yield graph_driver
    await _wipe(graph_driver)
    get_state().reset()


async def test_the_odoo_shaped_association_is_written_replayed_refused_and_tenant_scoped(graph: GraphDriver) -> None:
    driver = graph
    await _facilities(TENANT_A, [FROM_REF, TO_REF])
    expected = {
        "a": FROM_REF,
        "b": TO_REF,
        "evidence_ref": odoo_row()["evidence_ref"],
        "source_ref": SOURCE_REF,
        "confidence": 1.0,
        "tenant": TENANT_A,
        "key": None,  # provenance is checked, never stored
    }

    # C01: one row creates one edge between the two res.partner facilities.
    created = await _link(TENANT_A, odoo_row())
    assert (created["created_count"], created["replayed_count"]) == (1, 0)
    assert await _edges(driver, TENANT_A) == [expected]

    # C02: the identical row replays; still one edge.
    replayed = await _link(TENANT_A, odoo_row())
    assert (replayed["created_count"], replayed["replayed_count"]) == (0, 1)
    assert await _count(driver, TENANT_A) == 1

    # A changed row for the stored evidence_ref is refused; the stored edge is unchanged.
    with pytest.raises(ValidationError, match="provenance is not overwritten"):
        await _link(TENANT_A, odoo_row(source_ref="odoo:plasticos.load/43#pickup_partner_id->delivery_partner_id"))
    assert await _edges(driver, TENANT_A) == [expected]

    # C03: a key differing in any one field is rejected; the edge count is unchanged.
    for field, value in (
        ("provider", "othercrm"),
        ("fromobjecttype", "crm_lead"),
        ("toobjecttype", "crm_lead"),
        ("associationcategory", "OTHER_LOAD"),
        ("associationtypeid", 2),
    ):
        with pytest.raises(ObservedAssociationRejectedError, match="is not declared"):
            await _link(
                TENANT_A,
                odoo_row(evidence_ref=f"evidence:c03:{field}", observed_association={**ODOO_KEY, field: value}),
            )
    assert await _count(driver, TENANT_A) == 1

    # C04: a missing `to` or `from` facility is refused with nothing written.
    for endpoint, counts in (("to_id", r"\(from: 1, to: 0\)"), ("from_id", r"\(from: 0, to: 1\)")):
        with pytest.raises(
            ValidationError, match=rf"endpoints must each resolve to exactly one existing node {counts}"
        ):
            await _link(TENANT_A, odoo_row(evidence_ref=f"evidence:c04:{endpoint}", **{endpoint: f"{NAMESPACE}:404"}))
    assert await _count(driver, TENANT_A) == 1

    # C05: a bare id or an id outside res.partner is refused before the graph.
    for record_id in ("101", "crm.lead:101"):
        with pytest.raises(ValidationError, match="is not a graph ref res.partner:<id>"):
            await _link(TENANT_A, odoo_row(evidence_ref="evidence:c05", from_id=record_id))
    assert await _count(driver, TENANT_A) == 1
    assert await _count(driver, TENANT_A, "MATCH (n:Facility) RETURN count(n) AS n") == 2

    # C06: tenant B's identical row creates B's own edge and leaves A untouched.
    await _facilities(TENANT_B, [FROM_REF, TO_REF])
    created_b = await _link(TENANT_B, odoo_row())
    assert (created_b["created_count"], created_b["replayed_count"]) == (1, 0)
    assert await _edges(driver, TENANT_B) == [{**expected, "tenant": TENANT_B}]
    assert await _edges(driver, TENANT_A) == [expected]
