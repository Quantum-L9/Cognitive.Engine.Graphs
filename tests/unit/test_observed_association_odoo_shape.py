"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, relationship, evidence, provenance, identity, odoo-shape, synthetic]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_observed_association_odoo_shape.py
W4-S (campaign eie-capability-realization-iii-iv, ACCEPTANCE C01-C06) without
Neo4j: CEG's EXISTING relationship sync accepts the Odoo-shaped observed
association EIE will emit, with no engine change. The key shape is the golden
fixture's (provider ``odoo``, object types ``res_partner``); the graph ref
namespace stays ``res.partner`` (CONTRACTS §2, §4).

The tenant is synthetic and built at test time from the neutral
``tests/fixtures/domains/cheese-aging`` root (ADR-112): a ``Facility`` node with
``refnamespace: res.partner`` and one DIRECTED, sync-managed Facility→Facility
edge with the neutral name ``TEST_OBSERVED_LINK``. It declares machinery only,
no product meaning, and is not the plasticos mapping (UP-9 is not admitted).

Seams exercised (unchanged engine code):
- ``engine/sync/generator.py`` ``normalize_relationship_rows`` stores
  ``source_ref`` (and every row property) on the edge, never the key;
- ``engine/handlers.py`` ``_relationship_row_defect``: replaying an identical row
  is a no-op, a changed row for a stored ``evidence_ref`` is refused;
- ``observed_association_defects`` (D-9) and ``ref_namespace_defects`` (D-13).
The real-graph proof is tests/integration/test_observed_association_odoo_shape.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from engine.config.schema import DomainSpec, SyncEndpointSpec
from engine.config.settings import settings
from engine.config.tenant_mapping import declared_ref_namespace
from engine.handlers import ObservedAssociationRejectedError, ValidationError, handle_sync, init_dependencies
from engine.state import get_state
from engine.sync.generator import (
    RelationshipDeclaration,
    normalize_relationship_rows,
    observed_association_defects,
    ref_namespace_defects,
    relationship_merge_query,
    relationship_precheck_query,
    resolve_relationship_declaration,
)
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.unit

TENANT = "cheese-aging"
EDGE = "TEST_OBSERVED_LINK"
ENTITY_TYPE = "test-observed-link"
LINK_PATH = f"/v1/sync/{ENTITY_TYPE}"
FACILITY_PATH = "/v1/sync/facilities"
NAMESPACE = "res.partner"
FROM_REF = f"{NAMESPACE}:101"
TO_REF = f"{NAMESPACE}:202"

# The golden fixture's association key (proposed values, UP-9; synthetic here).
ODOO_KEY: dict[str, Any] = {
    "provider": "odoo",
    "fromobjecttype": "res_partner",
    "toobjecttype": "res_partner",
    "associationcategory": "PLASTICOS_LOAD",
    "associationtypeid": 1,
}
# The evidence_ref shape EIE emits (CONTRACTS §4); the digest is a fixed synthetic value.
EVIDENCE_REF = "evidence:odoo:association:0123456789abcdef01234567"
SOURCE_REF = "odoo:plasticos.load/42#pickup_partner_id->delivery_partner_id"


def synthetic_odoo_shape_spec(*, domain_id: str = TENANT, version: str = "1.1.0-reviewed") -> dict[str, Any]:
    """The neutral cheese-aging spec plus a namespaced Facility and one observed Facility→Facility edge."""
    raw: dict[str, Any] = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "cheese-aging" / "spec.yaml").read_text())
    raw["domain"].update({"id": domain_id, "version": version})
    raw["ontology"]["nodes"].append(
        {
            "label": "Facility",
            "managedby": "sync",
            "properties": [{"name": "facility_id", "type": "string", "required": True}],
        }
    )
    raw["ontology"]["edges"].append(
        {
            "type": EDGE,
            "from": "Facility",
            "to": "Facility",
            "direction": "DIRECTED",
            "category": "context",
            "managedby": "sync",
        }
    )
    raw["sync"]["endpoints"] += [
        {
            "path": FACILITY_PATH,
            "method": "POST",
            "targetnode": "Facility",
            "idproperty": "facility_id",
            "batchstrategy": "UNWINDMERGE",
            "refnamespace": NAMESPACE,
        },
        {
            "path": LINK_PATH,
            "method": "POST",
            "targetedge": EDGE,
            "fromnode": "Facility",
            "tonode": "Facility",
            "batchstrategy": "UNWINDMERGE",
            "observedfrom": [dict(ODOO_KEY)],
        },
    ]
    return raw


def odoo_row(**overrides: Any) -> dict[str, Any]:
    """One onward row as EIE builds it for an Odoo association (CONTRACTS §4)."""
    row: dict[str, Any] = {
        "from_id": FROM_REF,
        "to_id": TO_REF,
        "evidence_ref": EVIDENCE_REF,
        "source_ref": SOURCE_REF,
        "confidence": 1.0,
        "assertion_status": "observed",
        "polarity": "positive",
        "observed_association": dict(ODOO_KEY),
    }
    row.update(overrides)
    return row


def _spec() -> DomainSpec:
    return DomainSpec.model_validate(synthetic_odoo_shape_spec())


def _endpoint(spec: DomainSpec, path: str) -> SyncEndpointSpec:
    assert spec.sync is not None
    return next(e for e in spec.sync.endpoints if e.path == path)


# ── The synthetic tenant expresses the Odoo key shape with no spec-file edit ───


def test_the_odoo_key_shape_loads_on_a_namespaced_facility_to_facility_edge() -> None:
    spec = _spec()
    [source] = _endpoint(spec, LINK_PATH).observedfrom or []
    assert source.key == ("odoo", "res_partner", "res_partner", "PLASTICOS_LOAD", 1)
    assert declared_ref_namespace(spec, "Facility") == NAMESPACE
    assert resolve_relationship_declaration(spec, _endpoint(spec, LINK_PATH)) == RelationshipDeclaration(
        edge_type=EDGE,
        from_label="Facility",
        from_id_property="facility_id",
        to_label="Facility",
        to_id_property="facility_id",
        from_ref_namespace=NAMESPACE,
        to_ref_namespace=NAMESPACE,
    )


@pytest.mark.parametrize("require", [False, True])
def test_the_odoo_association_is_declared(require: bool) -> None:
    endpoint = _endpoint(_spec(), LINK_PATH)
    assert observed_association_defects(endpoint, [odoo_row()], require=require) == []
    assert ref_namespace_defects(_spec(), endpoint, [odoo_row()]) == []


# ── The sync row: stored properties, never the key ─────────────────────────────


def test_the_odoo_row_normalises_to_the_stored_evidence_shape() -> None:
    [normalized] = normalize_relationship_rows([odoo_row()])
    assert normalized == {
        "from_id": FROM_REF,
        "to_id": TO_REF,
        "evidence_ref": EVIDENCE_REF,
        "props": {
            "evidence_ref": EVIDENCE_REF,
            "source_ref": SOURCE_REF,
            "confidence": 1.0,
            "assertion_status": "observed",
            "polarity": "positive",
        },
    }


def test_queries_take_the_declared_structure_and_the_odoo_values_only_as_parameters() -> None:
    spec = _spec()
    declaration = resolve_relationship_declaration(spec, _endpoint(spec, LINK_PATH))
    for cypher in (relationship_precheck_query(declaration), relationship_merge_query(declaration)):
        assert ":Facility" in cypher
        assert f":{EDGE}" in cypher
        assert "$batch" in cypher
        for value in (FROM_REF, TO_REF, EVIDENCE_REF, SOURCE_REF, "odoo", "res_partner"):
            assert value not in cypher


# ── The handle_sync seam with a transaction double ─────────────────────────────


class _Tx:
    """A managed transaction double: each ``run`` answers the next queued result."""

    def __init__(self, *results: list[dict[str, Any]]) -> None:
        self.statements: list[str] = []
        self._results = list(results)

    async def run(self, cypher: str, _params: dict[str, Any]) -> MagicMock:
        self.statements.append(cypher)
        result = MagicMock()
        result.data = AsyncMock(return_value=self._results.pop(0))
        return result


def _check(
    *,
    from_count: int = 1,
    to_count: int = 1,
    from_any: int | None = None,
    to_any: int | None = None,
    existing: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A precheck row: ``*_count`` matches in this tenant, ``*_any`` matches in any tenant of the database."""
    return {
        "evidence_ref": EVIDENCE_REF,
        "from_count": from_count,
        "from_any": from_count if from_any is None else from_any,
        "to_count": to_count,
        "to_any": to_count if to_any is None else to_any,
        "existing": existing or [],
    }


def _props() -> dict[str, Any]:
    props: dict[str, Any] = normalize_relationship_rows([odoo_row()])[0]["props"]
    return props


def _stored_edge(**prop_overrides: Any) -> dict[str, Any]:
    """An edge already holding EVIDENCE_REF, as the precheck reports it."""
    props = {**_props(), "_tenant": TENANT, "_evidence_schema": "ceg.relationship_evidence.v1", **prop_overrides}
    return {"from_id": FROM_REF, "to_id": TO_REF, "props": props}


def _written() -> list[dict[str, Any]]:
    return [{"evidence_ref": EVIDENCE_REF, "stored": {**_props(), "_tenant": TENANT}}]


@pytest.fixture
def install() -> Iterator[Any]:
    get_state().reset()

    def _install(*attempts: _Tx) -> MagicMock:
        queue = list(attempts)

        async def execute_write(write: Any, *, database: str) -> Any:
            assert database == TENANT
            return await write(queue.pop(0))

        driver = MagicMock()
        driver.execute_query = AsyncMock(return_value=[])
        driver.execute_write = AsyncMock(side_effect=execute_write)
        loader = MagicMock()
        loader.load_domain.return_value = _spec()
        init_dependencies(driver, loader)
        return driver

    yield _install
    get_state().reset()


@pytest.fixture(params=[False, True], ids=["key-optional", "key-required"])
def _sync_flags(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "relationship_sync_enabled", True)
    monkeypatch.setattr(settings, "observed_association_required", request.param)


async def _sync(row: dict[str, Any]) -> dict[str, Any]:
    return await handle_sync(TENANT, {"entity_type": ENTITY_TYPE, "batch": [row]})


@pytest.mark.usefixtures("_sync_flags")
async def test_c01_a_new_odoo_row_is_created(install: Any) -> None:
    tx = _Tx([_check()], _written())
    install(tx)
    result = await _sync(odoo_row())
    assert (result["created_count"], result["replayed_count"]) == (1, 0)
    assert len(tx.statements) == 2
    assert "MERGE" in tx.statements[1]


@pytest.mark.usefixtures("_sync_flags")
async def test_c02_an_identical_replay_is_replayed_not_created(install: Any) -> None:
    tx = _Tx([_check(existing=[_stored_edge()])], _written())
    install(tx)
    result = await _sync(odoo_row())
    assert (result["created_count"], result["replayed_count"]) == (0, 1)


@pytest.mark.usefixtures("_sync_flags")
@pytest.mark.parametrize(
    ("edge", "row"),
    [
        (_stored_edge(source_ref="odoo:plasticos.load/43#pickup_partner_id->delivery_partner_id"), odoo_row()),
        (_stored_edge(confidence=0.5), odoo_row()),
        (_stored_edge(), odoo_row(to_id=f"{NAMESPACE}:303")),
    ],
    ids=["changed-source-ref", "changed-confidence", "changed-endpoint"],
)
async def test_a_changed_row_for_a_stored_evidence_ref_is_refused(
    install: Any, edge: dict[str, Any], row: dict[str, Any]
) -> None:
    tx = _Tx([_check(existing=[edge])])
    install(tx)
    with pytest.raises(ValidationError, match="provenance is not overwritten"):
        await _sync(row)
    assert len(tx.statements) == 1  # the precheck only; no MERGE


@pytest.mark.usefixtures("_sync_flags")
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider", "othercrm"),
        ("fromobjecttype", "crm_lead"),
        ("toobjecttype", "crm_lead"),
        ("associationcategory", "OTHER_LOAD"),
        ("associationtypeid", 2),
    ],
)
async def test_c03_a_key_differing_in_any_one_field_is_rejected_before_any_graph_io(
    install: Any, field: str, value: Any
) -> None:
    driver = install()
    _s5778_arg4 = odoo_row(observed_association={**ODOO_KEY, field: value})
    with pytest.raises(ObservedAssociationRejectedError, match="is not declared by this endpoint's observedfrom"):
        await _sync(_s5778_arg4)
    driver.execute_query.assert_not_awaited()
    driver.execute_write.assert_not_awaited()


@pytest.mark.usefixtures("_sync_flags")
@pytest.mark.parametrize(
    ("check", "counts"),
    [(_check(to_count=0), r"\(from: 1, to: 0\)"), (_check(from_count=0), r"\(from: 0, to: 1\)")],
    ids=["missing-to", "missing-from"],
)
async def test_c04_a_missing_endpoint_node_is_refused_and_nothing_is_merged(
    install: Any, check: dict[str, Any], counts: str
) -> None:
    tx = _Tx([check])
    install(tx)
    _s5778_arg3 = odoo_row()
    with pytest.raises(ValidationError, match=rf"endpoints must each resolve to exactly one existing node {counts}"):
        await _sync(_s5778_arg3)
    assert len(tx.statements) == 1


@pytest.mark.usefixtures("_sync_flags")
async def test_an_endpoint_held_by_another_tenant_in_the_same_database_is_refused(install: Any) -> None:
    tx = _Tx([_check(from_any=2)])
    install(tx)
    _s5778_arg2 = odoo_row()
    with pytest.raises(ValidationError, match="resolves to a node outside this tenant"):
        await _sync(_s5778_arg2)
    assert len(tx.statements) == 1


@pytest.mark.usefixtures("_sync_flags")
@pytest.mark.parametrize("field", ["from_id", "to_id"])
@pytest.mark.parametrize("record_id", ["101", "crm.lead:101", f"{NAMESPACE}:"])
async def test_c05_an_id_outside_the_namespace_is_refused_before_any_graph_io(
    install: Any, field: str, record_id: str
) -> None:
    driver = install()
    _s5778_arg1 = odoo_row(**{field: record_id})
    with pytest.raises(ValidationError, match=f"{field} .* is not a graph ref res.partner:<id>"):
        await _sync(_s5778_arg1)
    driver.execute_query.assert_not_awaited()
    driver.execute_write.assert_not_awaited()
