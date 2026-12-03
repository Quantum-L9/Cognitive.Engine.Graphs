"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, action-graph, loader, admission]
owner: engine-team
status: active
--- /L9_META ---

AG-01 loader/compile witnesses for the ``action-proof`` pack (A01, A03, A05 identity).

A01 is the complete native loader on the exact fixture bytes with the required
safety guards on; YAML parsing alone is not admission. These tests do not touch
Neo4j; graph behaviour is witnessed under ``tests/integration/action_graph``.
"""

from __future__ import annotations

import hashlib

import pytest

from engine.config.loader import (
    DomainPackLoader,
    DomainSpecError,
    admission_defects,
    validate_native_bytes,
)
from engine.config.settings import settings
from tests.fixtures.action_graph.producer import (
    DIRECTION,
    DOMAIN_ID,
    MATERIAL_PARAMETERS,
    PACK_ROOT,
    SPEC_PATH,
    action_id,
    offer,
)

pytestmark = pytest.mark.unit

# Recorded in docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-SLICE-1/EVIDENCE.md.
FIXTURE_SHA256 = "f81e7b35cb6eb313cb35946e21cbf423243035a1d5549b3484156ad9f8cb31dd"

REQUIRED_GUARDS = (
    "domain_strict_validation",
    "domain_version_semver_enforced",
    "gate_spec_forbid_unknown_keys",
    "gate_name_uniqueness",
    "domain_undeclared_param_rejected",
    "weight_ceiling_includes_unscoped",
    "traversal_open_range_rejected",
    "prohibited_factor_full_coverage",
    "gate_role_exemption",
)


def test_a01_exact_bytes_pass_complete_native_admission_with_guards_on() -> None:
    assert all(getattr(settings, guard) for guard in REQUIRED_GUARDS)
    data = SPEC_PATH.read_bytes()
    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    spec = validate_native_bytes(data, DOMAIN_ID, complete=True)
    assert admission_defects(spec, complete=True) == []
    assert spec.domain.version == "0.2.0-proposed"  # never relabelled reviewed/production


def test_a01_runtime_loader_serves_the_same_pack() -> None:
    spec = DomainPackLoader(config_path=str(PACK_ROOT)).load_domain(DOMAIN_ID)
    assert spec.domain.id == DOMAIN_ID
    assert [c.label for c in spec.matchentities.candidate if c.matchdirection == DIRECTION] == ["Action"]


def test_a01_publication_stage_is_refused_for_the_proposed_pack() -> None:
    with pytest.raises(DomainSpecError, match="reviewed or production"):
        validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True, require_reviewed=True)


def test_a05_pack_identity_must_equal_the_tenant_lookup_key() -> None:
    with pytest.raises(DomainSpecError, match="directory name is the lookup key"):
        validate_native_bytes(SPEC_PATH.read_bytes(), "action-proof-b", complete=True)


def test_a03_candidate_identity_is_the_single_sync_idproperty() -> None:
    from engine.handlers import _declared_candidate_identity

    spec = validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True)
    assert _declared_candidate_identity(spec, "Action") == "action_id"
    endpoint = next(e for e in spec.sync.endpoints if e.targetnode == "Action")
    assert [(t.field, t.edgetype, t.targetlabel) for t in endpoint.taxonomyedges] == [
        ("context_id", "FOR_CONTEXT", "CommercialContext"),
        ("account_id", "TARGETS", "Account"),
    ]


def test_a03_sync_producer_writes_both_relationships_from_the_node_row() -> None:
    from engine.sync.generator import SyncGenerator

    spec = validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True)
    endpoint = next(e for e in spec.sync.endpoints if e.targetnode == "Action")
    cypher = SyncGenerator(spec).generate_sync_query(endpoint, [])
    assert "MERGE (n:Action {action_id: row.node.action_id})" in cypher
    assert "MERGE (n)-[:FOR_CONTEXT]->(tax)" in cypher
    assert "MERGE (n)-[:TARGETS]->(tax)" in cypher


def test_a03_identity_covers_target_context_and_material_parameters() -> None:
    base = {"delta_probability": 0.3, "cost": 50.0, "expected_downside": 0.0, "requires_terms": False}
    reference = action_id("offer", "acc-1", "ctx-1", base)
    assert action_id("offer", "acc-2", "ctx-1", base) != reference
    assert action_id("offer", "acc-1", "ctx-2", base) != reference
    assert action_id("call", "acc-1", "ctx-1", base) != reference
    for name in MATERIAL_PARAMETERS:
        changed = {**base, name: 0.99 if name != "requires_terms" else True}
        assert action_id("offer", "acc-1", "ctx-1", changed) != reference, name
    # Status is not identity: availability and confirmation update the same instance.
    status_only = offer("acc-1", "ctx-1", dp=0.3, cost=50.0, available=False, terms_confirmed=True)
    assert status_only["action_id"] == reference
    # One number, one spelling: 50 and 50.0 are the same proposal; requires_terms stays a boolean.
    assert action_id("offer", "acc-1", "ctx-1", {**base, "cost": 50}) == reference
    assert offer("acc-1", "ctx-1", dp=0.3, cost=50)["action_id"] == reference
    assert action_id("offer", "acc-1", "ctx-1", {**base, "requires_terms": 0}) != reference
    big = 2**53
    assert action_id("offer", "acc-1", "ctx-1", {**base, "cost": big}) != action_id(
        "offer", "acc-1", "ctx-1", {**base, "cost": big + 1}
    )
    assert action_id("offer", "acc-1", "ctx-1", {**base, "cost": -0.0}) == action_id(
        "offer", "acc-1", "ctx-1", {**base, "cost": 0}
    )
    with pytest.raises(ValueError, match="must not contain"):
        action_id("offer", "acc|1", "ctx-1", base)


def test_a08_compiled_gates_bind_the_requested_context_twice() -> None:
    from engine.gates.compiler import GateCompiler

    spec = validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True)
    where = GateCompiler(spec).compile_all_gates(DIRECTION)
    assert (
        "EXISTS { MATCH (candidate)-[:FOR_CONTEXT]->(t:CommercialContext) WHERE t.context_id = $context_id }" in where
    )
    assert "(candidate.context_id = $context_id)" in where
    assert "EXISTS { MATCH (candidate)-[:TARGETS]->(t:Account) WHERE t.account_id = $account_id }" in where
    assert "(candidate.account_id = $account_id)" in where
