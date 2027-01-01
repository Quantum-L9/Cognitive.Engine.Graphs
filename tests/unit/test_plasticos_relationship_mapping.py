"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, relationship, observed-association, gds, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D (EIE gate G3, UP-9): the PlasticOS pack accepts the closed-load relationship mapping.

No database. The mapped pack is the shipped design pack plus the declaration in
``tests/fixtures/plasticos_relationship_mapping.py``. Each test pins one fact the
staging qualification rests on:

* the mapped pack loads (tenant mapping validation runs on every load) and resolves
  to one DIRECTED Facility -> Facility ``TRANSACTED_WITH`` declaration in the
  ``res.partner`` namespace;
* a row shaped as EIE sends it is admitted, with or without
  ``observed_association_required``; a row naming another association, a non-observed
  status with the key, or an id outside ``res.partner`` is refused;
* a facility node id outside the namespace is refused on the Facility endpoint;
* the pack's own ``louvain_community`` job reads exactly that edge, and with the
  LANE-D flag its projection keeps only positive, observed evidence;
* the mapping is declared exactly once, whether or not the shipped pack file
  already carries it (the follow-up stacked on #804 puts it in the file).
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.schema import DomainSpec, GDSJobSpec, SyncEndpointSpec
from engine.config.settings import settings
from engine.config.tenant_mapping import declared_ref_namespace
from engine.gds.scheduler import louvain_projection_cypher, qualified_evidence_predicates
from engine.sync.generator import (
    RelationshipDeclaration,
    observed_association_defects,
    ref_namespace_defects,
    resolve_relationship_declaration,
)
from tests.fixtures.plasticos_relationship_mapping import (
    EDGE,
    FACILITY,
    FACILITY_PATH,
    OBSERVED_KEY,
    REF_NAMESPACE,
    RELATIONSHIP_PATH,
    facility_ref,
    mapped_plasticos_spec,
    observed_row,
    shipped_plasticos_spec,
    with_relationship_mapping,
)

pytestmark = pytest.mark.unit


def _mapped() -> DomainSpec:
    return DomainSpec.model_validate(mapped_plasticos_spec())


def _endpoint(spec: DomainSpec, path: str) -> SyncEndpointSpec:
    assert spec.sync is not None
    return next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == path)


def _louvain(spec: DomainSpec) -> GDSJobSpec:
    return next(job for job in spec.gdsjobs or [] if job.name == "louvain_community")


def test_the_mapped_pack_loads_and_resolves_one_directed_facility_pair_relationship() -> None:
    spec = _mapped()
    link = _endpoint(spec, RELATIONSHIP_PATH)
    [source] = link.observedfrom or []
    assert source.key == ("odoo", "res_partner", "res_partner", "PLASTICOS_LOAD", 1)
    assert declared_ref_namespace(spec, FACILITY) == REF_NAMESPACE
    assert resolve_relationship_declaration(spec, link) == RelationshipDeclaration(
        edge_type=EDGE,
        from_label=FACILITY,
        from_id_property="facility_id",
        to_label=FACILITY,
        to_id_property="facility_id",
        from_ref_namespace=REF_NAMESPACE,
        to_ref_namespace=REF_NAMESPACE,
    )


def test_the_mapping_is_declared_exactly_once_whatever_the_shipped_pack_carries() -> None:
    once = mapped_plasticos_spec()
    assert with_relationship_mapping(once) == once  # applying it again adds nothing
    spec = DomainSpec.model_validate(once)
    assert spec.sync is not None
    assert [endpoint.path for endpoint in spec.sync.endpoints if endpoint.targetedge == EDGE] == [RELATIONSHIP_PATH]
    # The shipped pack is valid on its own, with or without the mapping in its file.
    DomainSpec.model_validate(shipped_plasticos_spec())


@pytest.mark.parametrize("require", [False, True])
def test_a_closed_load_pair_row_is_admitted(require: bool) -> None:
    spec = _mapped()
    link = _endpoint(spec, RELATIONSHIP_PATH)
    row = observed_row(101, 202)
    assert observed_association_defects(link, [row], require=require) == []
    assert ref_namespace_defects(spec, link, [row]) == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"observed_association": {**OBSERVED_KEY, "associationcategory": "PLASTICOS_TRANSACTION"}},
        {"observed_association": {**OBSERVED_KEY, "provider": "hubspot"}},
        {"assertion_status": "inferred"},
    ],
    ids=["another-category", "another-provider", "key-with-inferred-status"],
)
def test_a_row_outside_the_declared_association_is_refused(overrides: dict[str, Any]) -> None:
    link = _endpoint(_mapped(), RELATIONSHIP_PATH)
    assert observed_association_defects(link, [observed_row(101, 202, **overrides)], require=True)


def test_a_row_without_the_key_is_refused_only_when_the_key_is_required() -> None:
    link = _endpoint(_mapped(), RELATIONSHIP_PATH)
    row = observed_row(101, 202)
    del row["observed_association"]
    assert observed_association_defects(link, [row], require=True)
    assert observed_association_defects(link, [row], require=False) == []


def test_ids_outside_the_res_partner_namespace_are_refused() -> None:
    spec = _mapped()
    link = _endpoint(spec, RELATIONSHIP_PATH)
    assert ref_namespace_defects(spec, link, [observed_row(101, 202, to_id="facility:202")])
    facilities = _endpoint(spec, FACILITY_PATH)
    assert ref_namespace_defects(spec, facilities, [{"facility_id": facility_ref(101)}]) == []
    assert ref_namespace_defects(spec, facilities, [{"facility_id": "site-101"}])


def test_the_packs_louvain_job_reads_that_edge_and_only_qualified_evidence_with_the_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = _mapped()
    job = _louvain(spec)
    assert job.projection.nodelabels == [FACILITY]
    assert job.projection.edgetypes == [EDGE]
    assert job.writeproperty == "community_id"

    monkeypatch.setattr(settings, "gds_projection_qualified_evidence_enabled", True)
    cypher = louvain_projection_cypher(job, domain_id="plasticos", tenant_scoped=True, evidence_filter=True)
    for predicate in qualified_evidence_predicates("r"):
        assert predicate in cypher
    assert "source._tenant = $tenant" in cypher
    assert "datetime(r.expires_at) > datetime($as_of)" in cypher


def test_community_match_can_move_a_score_by_less_than_the_other_dimensions_combined() -> None:
    """The size of the relationship signal, read from the pack: a bound, not a policy."""
    spec = _mapped()
    direction = "supply_opportunity_to_buyer_facility"
    dimensions = [d for d in spec.scoring.dimensions if direction in (d.matchdirections or [direction])]
    community = next(d for d in dimensions if d.computation == "communitymatch")
    others = sum(d.defaultweight for d in dimensions if d is not community)
    # Same community scores `bias`, unknown (a cold-start facility, singleton flag on) scores 0.5.
    advantage = community.defaultweight * (float(community.bias or 0.0) - 0.5)
    assert community.defaultweight == pytest.approx(0.1)
    assert advantage == pytest.approx(0.042)
    assert advantage < others
