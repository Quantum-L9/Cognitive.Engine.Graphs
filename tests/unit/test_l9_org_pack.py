"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-org, domain-neutrality, admission, ceg-domain-neutral-dogfood]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD lane S1: the L9 organization reference pack.

Spec: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/SUCCESSOR-CAMPAIGN.md (S1).
Evidence: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/EVIDENCE.md.

Two claims, kept apart:

* **Admission.** The exact pack bytes pass complete native admission and the
  authoring CLI's ``--complete`` path, and the runtime loader serves the pack
  from the design-pack root (``tests/fixtures/design_packs/l9-org``). The pack is
  never production-published: its ``-proposed`` stage refuses publication.
* **Materially different reasoning.** Through the existing ``match``
  compilation (``handle_match`` with a capturing driver), the L9 pack reasons in
  ways the commercial ``action-proof`` fixture does not: candidate-anchored
  multi-hop dependency reach, and a gate on an organizational decision state
  that one direction carries and the other does not. Label difference alone is
  not the acceptance; the vocabulary check at the end is supporting only.

No Neo4j here. The same mechanisms on a real graph are replayed by
``lanes/S1/replay_real_neo4j.py`` (lane evidence, not a test).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import yaml

from engine.config.loader import (
    DomainPackLoader,
    DomainSpecError,
    admission_defects,
    validate_native_bytes,
)
from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.gates.compiler import GateCompiler
from tests.fixtures.action_graph.producer import DIRECTION as ACTION_PROOF_DIRECTION
from tests.fixtures.action_graph.producer import DOMAIN_ID as ACTION_PROOF_ID
from tests.fixtures.action_graph.producer import SPEC_PATH as ACTION_PROOF_SPEC
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

PACK_ROOT = DESIGN_PACKS_ROOT
DOMAIN_ID = "l9-org"
SPEC_PATH = PACK_ROOT / DOMAIN_ID / "spec.yaml"
EXECUTABLE_NOW = "executable_now"
STRATEGIC_UNBLOCK = "strategic_unblock"

# Recorded in docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/EVIDENCE.md.
FIXTURE_SHA256 = "3903bb74514d2efc17e5b5cdd6835ce700aef4ba574287e15bfe79f6d67ef3dd"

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

DECISION_GATE = (
    "NOT EXISTS { MATCH (candidate)-[:REQUIRES_DECISION]->(excluded) "
    "WHERE excluded.decided = $gate_required_decisions_decided_value }"
)
# Reach is anchored at the matched candidate and bounded: two fixed hops into the
# dependency structure, then at most three DEPENDS_ON hops against the edge direction.
REACH_VIA_FINDING = (
    "(candidate)-[:RESOLVES]->(blocker:Finding)-[:BLOCKS]->(:Capability)<-[:DEPENDS_ON*0..3]-(down:Capability)"
)
# Only a live blocker unblocks anything: a closed finding contributes no reach (AUDIT A1).
OPEN_BLOCKER_ONLY = "WHERE blocker.finding_state = 'open' | down.capability_id"
REACH_VIA_DELIVERY = "(candidate)-[:DELIVERS]->(:Capability)<-[:DEPENDS_ON*0..3]-(down:Capability)"
VARIABLE_LENGTH = re.compile(r"\[[^\]]*\*\d*\.\.\d+\]")


def _spec() -> DomainSpec:
    return validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True)


class _CypherCapture:
    """Records every query ``handle_match`` sends; returns no rows."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[Any]:
        self.calls.append({"cypher": cypher, "parameters": parameters, "database": database})
        return []


async def _compiled_match(spec: DomainSpec, direction: str, query: dict[str, Any]) -> dict[str, Any]:
    """The match Cypher and parameters the existing ``handle_match`` compilation sends for ``spec``."""
    from engine.handlers import handle_match, init_dependencies

    driver = _CypherCapture()
    loader = MagicMock()
    loader.load_domain.return_value = spec
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    await handle_match(spec.domain.id, {"query": query, "match_direction": direction})
    matches = [c for c in driver.calls if c["cypher"].startswith("MATCH (candidate:")]
    assert len(matches) == 1, [c["cypher"][:120] for c in driver.calls]
    return matches[0]


def _where(cypher: str) -> str:
    """The gate predicate of a compiled match: the WHERE line after the gate row boundary."""
    lines = [line for line in cypher.splitlines() if line.startswith("WHERE ")]
    assert lines, cypher
    return lines[0]


# ── Admission ────────────────────────────────────────────────────────────────


def test_exact_bytes_pass_complete_native_admission_with_guards_on() -> None:
    assert all(getattr(settings, guard) for guard in REQUIRED_GUARDS)
    data = SPEC_PATH.read_bytes()
    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    spec = validate_native_bytes(data, DOMAIN_ID, complete=True)
    assert admission_defects(spec, complete=True) == []
    assert spec.domain.version == "0.1.0-proposed"  # never relabelled reviewed/production


def test_validate_domain_complete_cli_path_admits_the_pack() -> None:
    from tools.validate_domain import validate_spec

    results, code = validate_spec(SPEC_PATH, complete=True)
    assert code == 0, results
    assert results == [
        {"check": "native-admission", "status": "PASS", "message": "Domain 'l9-org' admitted (0.1.0-proposed)"}
    ]


def test_runtime_loader_serves_the_pack_from_the_design_pack_root() -> None:
    loader = DomainPackLoader(config_path=str(PACK_ROOT))
    assert DOMAIN_ID in loader.list_domains()
    spec = loader.load_domain(DOMAIN_ID)
    assert spec.domain.id == DOMAIN_ID
    assert {(c.label, c.matchdirection) for c in spec.matchentities.candidate} == {
        ("Intervention", EXECUTABLE_NOW),
        ("Intervention", STRATEGIC_UNBLOCK),
    }


def test_publication_stage_is_refused_for_the_proposed_pack() -> None:
    data = SPEC_PATH.read_bytes()
    with pytest.raises(DomainSpecError, match="reviewed or production"):
        validate_native_bytes(data, DOMAIN_ID, complete=True, require_reviewed=True)


def test_pack_identity_must_equal_the_tenant_lookup_key() -> None:
    data = SPEC_PATH.read_bytes()
    with pytest.raises(DomainSpecError, match="directory name is the lookup key"):
        validate_native_bytes(data, "l9-org-b", complete=True)


def test_every_relationship_endpoint_resolves_to_one_declared_directed_sync_edge() -> None:
    from engine.sync.generator import resolve_relationship_declaration

    spec = _spec()
    edge_endpoints = [e for e in spec.sync.endpoints if e.targetedge]
    resolved = [resolve_relationship_declaration(spec, endpoint) for endpoint in edge_endpoints]
    declared = {(r.from_label, r.edge_type, r.to_label) for r in resolved}
    # Every ontology edge except ADVANCES (written from Intervention.objective_id) has a relationship endpoint.
    expected = {(e.from_, e.type, e.to) for e in spec.ontology.edges if e.type != "ADVANCES"}
    assert declared == expected


def test_c0_no_intervention_is_a_modelled_candidate_with_a_known_zero_effort() -> None:
    from engine.sync.generator import SyncGenerator

    spec = _spec()
    node = next(n for n in spec.ontology.nodes if n.label == "Intervention")
    kind = next(p for p in node.properties if p.name == "intervention_kind")
    assert "no_intervention" in (kind.values or [])
    endpoint = next(e for e in spec.sync.endpoints if e.targetnode == "Intervention")
    cypher = SyncGenerator(spec).generate_sync_query(endpoint, [])
    assert "MERGE (n:Intervention {intervention_id: row.node.intervention_id})" in cypher
    assert "MERGE (n)-[:ADVANCES]->(tax)" in cypher
    effort = next(d for d in spec.scoring.dimensions if d.name == "effort_efficiency").expression or ""
    # A declared 0 is in range and scores 1.0 (known); only null or out of range is unknown.
    assert "candidate.estimated_effort IS NULL" in effort
    assert "ELSE 1.0 - candidate.estimated_effort / 100.0" in effort


# ── Organizational reasoning through the existing match compilation ─────────


def test_every_gate_is_an_outbound_one_hop_edge_from_the_candidate() -> None:
    spec = _spec()
    for direction in (EXECUTABLE_NOW, STRATEGIC_UNBLOCK):
        where = GateCompiler(spec).compile_all_gates(direction)
        for hop in re.findall(r"MATCH (\(candidate\)\S*)", where):
            assert re.fullmatch(r"\(candidate\)-\[:[A-Z_]+\]->\((t|excluded)(:[A-Za-z]+)?\)", hop), hop


@pytest.mark.asyncio
async def test_decision_state_gate_binds_executable_now_only() -> None:
    spec = _spec()
    executable = await _compiled_match(spec, EXECUTABLE_NOW, {"objective_id": "obj-1"})
    strategic = await _compiled_match(spec, STRATEGIC_UNBLOCK, {"objective_id": "obj-1"})
    assert DECISION_GATE in _where(executable["cypher"])
    # The literal is a bound boolean: an undecided (false) required decision excludes.
    assert executable["parameters"]["gate_required_decisions_decided_value"] is False
    assert "REQUIRES_DECISION" not in _where(strategic["cypher"])
    assert "gate_required_decisions_decided_value" not in strategic["parameters"]
    # Both directions still bind the requested objective and score the same dimensions.
    for compiled in (executable, strategic):
        assert "EXISTS { MATCH (candidate)-[:ADVANCES]->(t:Objective) WHERE t.objective_id = $objective_id }" in (
            _where(compiled["cypher"])
        )
        assert compiled["database"] == DOMAIN_ID


@pytest.mark.asyncio
async def test_readiness_is_unknown_behind_an_undecided_required_decision() -> None:
    compiled = await _compiled_match(_spec(), STRATEGIC_UNBLOCK, {"objective_id": "obj-1"})
    assert (
        "WHEN any(pending IN [(candidate)-[:REQUIRES_DECISION]->(req:Decision) | req.decided] "
        "WHERE pending = false) THEN null"
    ) in compiled["cypher"]


@pytest.mark.asyncio
async def test_reach_is_candidate_anchored_bounded_multi_hop_dependency_traversal() -> None:
    compiled = await _compiled_match(_spec(), STRATEGIC_UNBLOCK, {"objective_id": "obj-1"})
    cypher = compiled["cypher"]
    assert REACH_VIA_FINDING in cypher
    assert REACH_VIA_DELIVERY in cypher
    # Distinct capabilities, not paths: two routes to one capability count once.
    assert "CASE WHEN cid IN seen THEN seen ELSE seen + cid END" in cypher
    for pattern in (REACH_VIA_FINDING, REACH_VIA_DELIVERY):
        fixed = pattern.count("]->") + pattern.count("]-(") - 1
        deepest = fixed + 3
        assert deepest <= settings.max_hop_hard_cap
        assert all(not hop.endswith("..]") for hop in VARIABLE_LENGTH.findall(pattern))


@pytest.mark.asyncio
async def test_reach_counts_only_capabilities_behind_open_findings() -> None:
    spec = _spec()
    compiled = await _compiled_match(spec, STRATEGIC_UNBLOCK, {"objective_id": "obj-1"})
    cypher = compiled["cypher"]
    # The filter belongs to the finding route's own comprehension: nothing sits between them.
    start = cypher.index(REACH_VIA_FINDING) + len(REACH_VIA_FINDING)
    assert cypher[start : cypher.index(OPEN_BLOCKER_ONLY, start)].strip() == ""
    # The state is never unknown, so the filter neither counts a closed blocker nor drops an unrecorded one.
    finding = next(n for n in spec.ontology.nodes if n.label == "Finding")
    state = next(p for p in finding.properties if p.name == "finding_state")
    assert state.required
    assert state.nullable is False
    assert set(state.values or []) == {"open", "closed"}


@pytest.mark.asyncio
async def test_commercial_fixture_compiles_no_multi_hop_reach_and_no_decision_state_gate() -> None:
    """The contrast: the same compilation over action-proof yields one-hop context reasoning only."""
    action_proof = validate_native_bytes(ACTION_PROOF_SPEC.read_bytes(), ACTION_PROOF_ID, complete=True)
    commercial = await _compiled_match(
        action_proof, ACTION_PROOF_DIRECTION, {"context_id": "ctx-1", "account_id": "acc-1"}
    )
    organizational = await _compiled_match(_spec(), EXECUTABLE_NOW, {"objective_id": "obj-1"})
    assert VARIABLE_LENGTH.search(commercial["cypher"]) is None
    assert "NOT EXISTS" not in commercial["cypher"]
    assert VARIABLE_LENGTH.search(organizational["cypher"]) is not None
    assert "NOT EXISTS" in _where(organizational["cypher"])
    # action-proof has one direction; the L9 pack evaluates one candidate set under two policies.
    assert set(action_proof.queryschema.matchdirections) == {ACTION_PROOF_DIRECTION}
    assert set(_spec().queryschema.matchdirections) == {EXECUTABLE_NOW, STRATEGIC_UNBLOCK}


def test_vocabulary_is_disjoint_from_the_commercial_fixture_supporting_only() -> None:
    """Supporting check: no shared label, edge type or scored property. Not the acceptance."""

    def vocabulary(path: Path) -> tuple[set[str], set[str], set[str]]:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        labels = {n["label"] for n in raw["ontology"]["nodes"]}
        edges = {e["type"] for e in raw["ontology"]["edges"]}
        scored: set[str] = set()
        for dim in raw["scoring"]["dimensions"]:
            scored |= set(re.findall(r"candidate\.([a-z_]+)", dim.get("expression") or ""))
            if dim.get("candidateprop"):
                scored.add(dim["candidateprop"])
        return labels, edges, scored

    for ours, theirs in zip(vocabulary(SPEC_PATH), vocabulary(ACTION_PROOF_SPEC), strict=True):
        assert ours
        assert theirs
        assert ours.isdisjoint(theirs), ours & theirs
