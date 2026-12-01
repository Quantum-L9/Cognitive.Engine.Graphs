"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, provenance, two-writer, plasticos]
owner: engine-team
status: active
--- /L9_META ---

The PlasticOS design pack is two-writer (lane l-l5-pack, frozen two-writer
contract v1 + A1, D9/D14): Facility declares the row property
``line_provenance: enum[observed|enriched]``, so with the two-writer flags on
the /v1/sync/facilities row contract names each row's writer and every
processed_polymers line carries its item provenance. Without the declaration
(main a39b1b65) the target stays single-writer and these tests fail.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec, SyncEndpointSpec
from engine.config.settings import settings
from engine.sync.row_contract import (
    REFUSAL_ITEM_PROVENANCE_ABSENT,
    REFUSAL_LINE_PROVENANCE_ABSENT,
    REFUSAL_LINE_PROVENANCE_MISMATCH,
    SyncRowContract,
    endpoint_shape_defects,
    writer_admission,
)
from engine.sync.writer_context import writer_node
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"
FACILITIES = "/v1/sync/facilities"


@pytest.fixture(autouse=True)
def _no_deployment_writer_map(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNC_WRITER_NODE_PROVENANCE", raising=False)


@pytest.fixture
def spec() -> DomainSpec:
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("plasticos")


@pytest.fixture
def endpoint(spec: DomainSpec) -> SyncEndpointSpec:
    return next(e for e in spec.sync.endpoints if e.path == FACILITIES)


@pytest.fixture
def two_writer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    # The PlasticOS writer map (docs/campaigns/last-mile-11-30-26/interop-default-on-2026-12-01.md).
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: "observed", EIE_NODE: "enriched"})


def _line(provenance: str | None = "observed") -> dict[str, Any]:
    item: dict[str, Any] = {"code": "HDPE", "line_id": "101", "direction": "in", "form": "regrind"}
    if provenance is not None:
        item["provenance"] = provenance
    return item


def _row(writer: str | None = "observed", **fields: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"facility_id": "f-1", "sync_version": 1, **fields}
    if writer is not None:
        row["line_provenance"] = writer
    return row


def _refusals(spec: DomainSpec, endpoint: SyncEndpointSpec, row: dict[str, Any], node: str) -> list[str]:
    with writer_node(node):
        admission = writer_admission(spec, endpoint, [row])
    assert admission.applies is True
    return [refusal.reason for refusal in admission.refusals]


def test_facility_declares_line_provenance_as_the_enum_row_marker(spec: DomainSpec) -> None:
    facility = next(node for node in spec.ontology.nodes if node.label == "Facility")
    declared = {prop.name: prop for prop in facility.properties}
    marker = declared["line_provenance"]
    assert marker.type.value == "enum"
    assert marker.values == ["observed", "enriched"]


def test_facilities_is_two_writer_under_the_flags(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    assert endpoint_shape_defects(spec, endpoint) == []
    contract = SyncRowContract.from_spec(spec, endpoint)
    assert (contract.declares_line_provenance, contract.writer_scoped) == (True, True)
    assert "line" not in contract.governed  # the marker is no provenance companion


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (_row(writer=None, processed_polymers=[_line()]), REFUSAL_LINE_PROVENANCE_ABSENT),
        (_row(processed_polymers=[_line(provenance=None)]), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(processed_polymers=[_line(provenance="enriched")]), REFUSAL_LINE_PROVENANCE_MISMATCH),
    ],
)
def test_each_row_names_its_writer_and_each_line_its_provenance(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, row: dict[str, Any], reason: str
) -> None:
    assert _refusals(spec, endpoint, row, ODOO_NODE) == [reason]


@pytest.mark.parametrize(
    ("row", "node"),
    [
        (_row(name="Acme Recycling", name_provenance="observed", processed_polymers=[_line()]), ODOO_NODE),
        (_row(writer="enriched", processed_polymers=[_line(provenance="enriched")]), EIE_NODE),
        (_row(), ODOO_NODE),  # lines omitted: no line is touched
    ],
)
def test_well_formed_rows_from_either_writer_are_admitted(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, row: dict[str, Any], node: str
) -> None:
    assert _refusals(spec, endpoint, row, node) == []


def test_precedence_without_the_two_writer_flag_refuses_the_marked_pack(
    spec: DomainSpec, endpoint: SyncEndpointSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flag pairing (CTO answer, l-l5-pack): precedence on with the two-writer flag off is refused
    # for a pack declaring the marker; the endpoint is never served single-writer.
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    defects = endpoint_shape_defects(spec, endpoint)
    assert any("'line_provenance': provenance companion of no storable property" in d for d in defects), defects
    with pytest.raises(ValueError, match="line_provenance"):
        SyncRowContract.from_spec(spec, endpoint)
