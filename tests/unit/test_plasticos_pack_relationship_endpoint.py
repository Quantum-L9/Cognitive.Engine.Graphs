"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, relationship, observed-association, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D (EIE gate G3, UP-9): the PlasticOS pack files declare the closed-load relationship mapping.

Operator decision 2026-12-20, admitted for staging qualification. Both pack
files (the design pack and its TEST_ONLY composition) carry, since 1.7.0:

* ``refnamespace: res.partner`` on the Facility node endpoint;
* one relationship endpoint, ``/v1/sync/transacted-with``, on the pack's own
  DIRECTED, sync-managed ``TRANSACTED_WITH`` edge (Facility -> Facility), whose
  ``observedfrom`` names exactly the Odoo closed-load association.

The spec loads (tenant mapping validation runs on every load), a row shaped as
EIE sends it is admitted, and a Facility id outside the namespace is refused.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import DomainSpec, SyncEndpointSpec
from engine.config.tenant_mapping import declared_ref_namespace
from engine.sync.generator import (
    RelationshipDeclaration,
    observed_association_defects,
    ref_namespace_defects,
    resolve_relationship_declaration,
)

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PACKS = {
    "design": FIXTURES / "design_packs" / "plasticos" / "spec.yaml",
    "test-only": FIXTURES / "test_only_packs" / "plasticos" / "spec.yaml",
}
LINK_PATH = "/v1/sync/transacted-with"
FACILITY_PATH = "/v1/sync/facilities"
NAMESPACE = "res.partner"
OBSERVED_KEY: dict[str, Any] = {
    "provider": "odoo",
    "fromobjecttype": "res_partner",
    "toobjecttype": "res_partner",
    "associationcategory": "PLASTICOS_LOAD",
    "associationtypeid": 1,
}


def _spec(pack: str) -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(PACKS[pack].read_text(encoding="utf-8")))


def _endpoint(spec: DomainSpec, path: str) -> SyncEndpointSpec:
    assert spec.sync is not None
    return next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == path)


def _row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "from_id": f"{NAMESPACE}:101",
        "to_id": f"{NAMESPACE}:202",
        "evidence_ref": "evidence:odoo:association:0123456789abcdef01234567",
        "source_ref": "odoo:plasticos.load/42#pickup_partner_id->delivery_partner_id",
        "confidence": 1.0,
        "assertion_status": "observed",
        "polarity": "positive",
        "observed_association": dict(OBSERVED_KEY),
    }
    row.update(overrides)
    return row


@pytest.mark.parametrize("pack", sorted(PACKS))
def test_the_pack_declares_one_facility_pair_relationship_endpoint(pack: str) -> None:
    spec = _spec(pack)
    assert spec.domain.version == "1.11.1"
    assert spec.sync is not None
    assert [endpoint.path for endpoint in spec.sync.endpoints if endpoint.targetedge] == [LINK_PATH]
    link = _endpoint(spec, LINK_PATH)
    [source] = link.observedfrom or []
    assert source.key == ("odoo", "res_partner", "res_partner", "PLASTICOS_LOAD", 1)
    assert declared_ref_namespace(spec, "Facility") == NAMESPACE
    assert resolve_relationship_declaration(spec, link) == RelationshipDeclaration(
        edge_type="TRANSACTED_WITH",
        from_label="Facility",
        from_id_property="facility_id",
        to_label="Facility",
        to_id_property="facility_id",
        from_ref_namespace=NAMESPACE,
        to_ref_namespace=NAMESPACE,
    )


@pytest.mark.parametrize("pack", sorted(PACKS))
@pytest.mark.parametrize("require", [False, True])
def test_the_row_eie_sends_is_admitted(pack: str, require: bool) -> None:
    spec = _spec(pack)
    link = _endpoint(spec, LINK_PATH)
    assert observed_association_defects(link, [_row()], require=require) == []
    assert ref_namespace_defects(spec, link, [_row()]) == []


@pytest.mark.parametrize("pack", sorted(PACKS))
def test_another_association_or_namespace_is_refused(pack: str) -> None:
    spec = _spec(pack)
    link = _endpoint(spec, LINK_PATH)
    other = _row(observed_association={**OBSERVED_KEY, "associationcategory": "PLASTICOS_TRANSACTION"})
    assert observed_association_defects(link, [other], require=True)
    assert ref_namespace_defects(spec, link, [_row(to_id="facility:202")])
    facilities = _endpoint(spec, FACILITY_PATH)
    assert ref_namespace_defects(spec, facilities, [{"facility_id": f"{NAMESPACE}:101"}]) == []
    assert ref_namespace_defects(spec, facilities, [{"facility_id": "site-101"}])


def test_both_pack_files_declare_the_same_sync_endpoints() -> None:
    design, test_only = _spec("design"), _spec("test-only")
    assert design.sync is not None
    assert test_only.sync is not None
    assert [e.model_dump() for e in design.sync.endpoints] == [e.model_dump() for e in test_only.sync.endpoints]


@pytest.mark.parametrize("pack", sorted(PACKS))
def test_the_facility_similarity_job_is_runnable_as_declared(pack: str) -> None:
    """Before 1.7.0 the job named no ``writeproperty``, so its plan raised and it could never run."""
    from engine.gds.node_similarity import build_node_similarity_plan

    spec = _spec(pack)
    job = next(job for job in spec.gdsjobs if job.name == "facility_similarity")
    plan = build_node_similarity_plan(job, domain_id="plasticos")
    assert (plan.write_edge, plan.write_property) == ("SIMILAR_TO", "similarity")
    assert plan.node_labels == ["Facility", "PolymerFamily"]
    assert plan.edge_types == ["PROCESSES"]
    edge = next(edge for edge in spec.ontology.edges if edge.type == "SIMILAR_TO")
    assert (edge.from_, edge.to, edge.managedby.value, edge.category.value) == (
        "Facility",
        "Facility",
        "gds",
        "precomputed",
    )
    assert [prop.name for prop in edge.properties] == ["similarity"]
