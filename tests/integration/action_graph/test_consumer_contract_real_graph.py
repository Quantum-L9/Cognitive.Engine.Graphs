"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, consumer-contract, ag-04]
owner: engine-team
status: active
--- /L9_META ---

AG-04 consumer-contract witnesses (A17-A20 and the target-gate witness) on a real Neo4j.

A bounded caller reads only what ``handle_match`` emits. Two reachable entry paths
are exercised: the legacy handler payload and the contract-versioned
``MatchRequest`` admitted and lowered by ``_match_request_as_legacy``. Both are
**handler-only** proof: no Gate, SDK or transport leg runs here.

Expected results come from the producer (identity, oracle) before the engine runs.
Tests named ``test_gap_*`` pin the exact counterexample of a ``GAPS.md`` entry in
``docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/``: they assert
the current, insufficient emission so that a repair flips them, and they are never
evidence that the consumer item is satisfied.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.action_graph.producer import DOMAIN_ID, SPEC_PATH, abstain, expected_score, offer, utility

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

REPO_ROOT = Path(__file__).resolve().parents[3]
# Engine sources whose bytes decide a match result; their digests are the record's source references.
SOURCE_REFERENCES = (
    "engine/handlers.py",
    "engine/gates/compiler.py",
    "engine/scoring/assembler.py",
    "engine/traversal/assembler.py",
    "engine/models/payloads.py",
)
# Settings that change what a match returns for this pack (engine/config/settings.py).
RECORDED_FLAGS = (
    "match_request_contract_admission",
    "match_consumer_contract_enabled",
    "match_collapse_traversal_rows",
    "absent_sources_compiler_resolution_enabled",
    "score_normalize",
    "null_score_ineligible_enabled",
    "confidence_check_enabled",
    "spec_declared_candidate_id",
)
RESPONSE_QUERY_ID = re.compile(r"^q_[0-9a-f]{12}$")


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["candidate"]["action_id"] for row in rows]


async def _base(world: Any, contexts: dict[str, float], tenant: str = DOMAIN_ID) -> None:
    await world.sync("accounts", [{"account_id": "acc-1"}, {"account_id": "acc-2"}], tenant=tenant)
    await world.sync(
        "commercial-contexts",
        [{"context_id": ctx, "value_at_stake": value} for ctx, value in contexts.items()],
        tenant=tenant,
    )


def _drop_gates(*names: str) -> Any:
    def mutate(raw: dict[str, Any]) -> None:
        raw["gates"] = [g for g in raw["gates"] if g["name"] not in names]

    return mutate


def _namespaced_actions(raw: dict[str, Any]) -> None:
    """Variant: the Action endpoint declares the graph-ref namespace ``action`` (D-13)."""
    for endpoint in raw["sync"]["endpoints"]:
        if endpoint["targetnode"] == "Action":
            endpoint["refnamespace"] = "action"


def _unknown_utility_reaches_the_response(raw: dict[str, Any]) -> None:
    """Variant (A09's): optional context step, no EXISTS gate, no arbitration."""
    raw["traversal"]["steps"][0]["required"] = False
    raw["gates"] = [g for g in raw["gates"] if g["name"] != "correct_context"]
    raw["decision_arbitration"] = {"enabled": False}


def _contract_request(context_id: str, account_id: str, *, query_id: str, top_n: int = 20) -> dict[str, Any]:
    return {
        "domain": DOMAIN_ID,
        "contract_version": "1.0.0-draft",
        "query_id": query_id,
        "direction": "prioritize_action",
        "query_entity_ref": f"context:{context_id}",
        "query": {
            "facts": {"context_id": context_id, "account_id": account_id},
            "evidence_summary": [
                {"feature_id": "expected_utility", "value_state": "observed", "evidence_ref": "evidence:ev-7f3a"}
            ],
            "governed_filters": {"region": "emea-sentinel"},
        },
        "top_n": top_n,
        "projection_version": "proj-sentinel-3",
        "policy_ref": {"id": "policy-sentinel", "version": "9.9.9"},
        "field_dictionary_version": "fd-sentinel-2",
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _graph_digest(world: Any, tenant: str = DOMAIN_ID) -> str:
    """Content digest of every node and relationship in the tenant database (frozen fixture identity)."""
    nodes = await world.read("MATCH (n) RETURN labels(n) AS labels, properties(n) AS props", tenant=tenant)
    rels = await world.read(
        "MATCH (a)-[r]->(b) RETURN type(r) AS type, properties(a) AS a, properties(b) AS b, properties(r) AS props",
        tenant=tenant,
    )
    canonical = {
        "nodes": sorted(json.dumps({"l": sorted(r["labels"]), "p": r["props"]}, sort_keys=True) for r in nodes),
        "rels": sorted(
            json.dumps({"t": r["type"], "a": r["a"], "b": r["b"], "p": r["props"]}, sort_keys=True) for r in rels
        ),
    }
    return _sha256(json.dumps(canonical, sort_keys=True).encode("utf-8"))


# ── A17: identity resolution from emitted data ────────────────────────────────


async def test_a17_each_row_resolves_to_its_exact_action_target_and_context(world: Any) -> None:
    await _base(world, {"ctx-1": 200.0, "ctx-2": 900.0})
    strong = offer("acc-1", "ctx-1", dp=0.6, cost=10.0)
    weak = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)
    baseline = abstain("acc-1", "ctx-1")
    other_target = offer("acc-2", "ctx-1", dp=0.9, cost=0.0)
    other_context = offer("acc-1", "ctx-2", dp=0.9, cost=0.0)
    produced = {row["action_id"]: row for row in (strong, weak, baseline, other_target, other_context)}
    await world.sync("actions", list(produced.values()))

    rows = await world.match("ctx-1", "acc-1", label="A17 resolution")
    # Independent expected order: oracle scores (strong 0.555, weak 0.51, baseline 0.5).
    assert _ids(rows) == [strong["action_id"], weak["action_id"], baseline["action_id"]]
    for row in rows:
        node = row["candidate"]
        source = produced[node["action_id"]]
        # Action, target and context identity are read from the emitted row only.
        assert (node["action_kind"], node["account_id"], node["context_id"]) == (
            source["action_kind"],
            "acc-1",
            "ctx-1",
        )
        assert "entity_ref" not in row  # a bare id is never given a namespace (handlers.py _namespaced_entity_ref)
        # The emitted identity resolves to exactly one action node bound to that target and context.
        bound = await world.read(
            "MATCH (a:Action {action_id: $id}) OPTIONAL MATCH (a)-[:TARGETS]->(t:Account)"
            " OPTIONAL MATCH (a)-[:FOR_CONTEXT]->(c:CommercialContext)"
            " RETURN count(DISTINCT a) AS n, collect(DISTINCT t.account_id) AS targets,"
            " collect(DISTINCT c.context_id) AS contexts",
            {"id": node["action_id"]},
        )
        assert bound[0]["n"] == 1
        assert bound[0]["targets"] == ["acc-1"]
        assert bound[0]["contexts"] == ["ctx-1"]
    assert len(set(_ids(rows))) == len(rows)


async def test_a17_namespaced_action_ids_are_emitted_as_the_contract_entity_ref(world: Any) -> None:
    world.serve(mutate_a=_namespaced_actions)
    await _base(world, {"ctx-1": 200.0})
    first = offer("acc-1", "ctx-1", dp=0.6, cost=10.0, namespace="action")
    second = offer("acc-1", "ctx-1", dp=0.1, cost=0.0, namespace="action")
    assert first["action_id"].startswith("action:offer|acc-1|ctx-1|")
    await world.sync("actions", [second, first])

    rows = await world.match("ctx-1", "acc-1", label="A17 namespaced entity_ref")
    assert _ids(rows) == [first["action_id"], second["action_id"]]
    assert [row["entity_ref"] for row in rows] == [first["action_id"], second["action_id"]]
    for row in rows:
        assert re.fullmatch(r"^[a-z0-9_.-]+:[^\s]+$", row["entity_ref"])  # contract ENTITY_REF_PATTERN
        assert (row["candidate"]["account_id"], row["candidate"]["context_id"]) == ("acc-1", "ctx-1")


async def test_a17_namespaced_endpoint_refuses_an_id_outside_its_namespace(world: Any) -> None:
    from engine.handlers import ValidationError, handle_sync

    world.serve(mutate_a=_namespaced_actions)
    await _base(world, {"ctx-1": 200.0})
    bare = offer("acc-1", "ctx-1", dp=0.6, cost=10.0)
    with pytest.raises(ValidationError, match="Sync refused, nothing written: row 0: action_id .* graph ref action:"):
        await handle_sync(DOMAIN_ID, {"entity_type": "actions", "batch": [bare]})
    written = await world.read("MATCH (a:Action) RETURN count(a) AS n")
    assert written[0]["n"] == 0


# ── Target-gate discrimination witness (AG-SLICE-1 audit finding) ──────────────


async def test_target_gates_exclude_an_action_bound_to_another_account(world: Any) -> None:
    await _base(world, {"ctx-1": 1000.0})
    mine = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)  # score 0.55
    theirs = offer("acc-2", "ctx-1", dp=0.9, cost=0.0)  # score 0.95: would rank first if admitted
    await world.sync("actions", [mine, theirs])

    rows = await world.match("ctx-1", "acc-1", label="target-gate witness, fixture gates")
    assert _ids(rows) == [mine["action_id"]]
    assert rows[0]["score"] == pytest.approx(expected_score(utility(0.1, 1000.0, 0.0, 0.0)))
    cypher = world.last_match["cypher"]
    assert "EXISTS { MATCH (candidate)-[:TARGETS]->(t:Account) WHERE t.account_id = $account_id }" in cypher
    assert "(candidate.account_id = $account_id)" in cypher

    # Counter-witness: the same graph and request with both target gates removed admits the other account's action.
    world.serve(mutate_a=_drop_gates("correct_target", "target_property"))
    rows = await world.match("ctx-1", "acc-1", label="target-gate counter-witness, both target gates removed")
    assert _ids(rows) == [theirs["action_id"], mine["action_id"]]
    assert "$account_id" not in world.last_match["cypher"]


async def test_each_target_gate_alone_rejects_the_decoy_the_other_admits(world: Any) -> None:
    """DIRECT SEEDING (focused evaluation): an edge and a property that disagree, which sync never writes."""
    await _base(world, {"ctx-1": 1000.0})
    mine = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)
    property_decoy = offer("acc-2", "ctx-1", dp=0.8, cost=0.0)  # property acc-2, extra edge to acc-1
    edge_decoy = offer("acc-1", "ctx-1", dp=0.9, cost=0.0)  # property acc-1, edge moved to acc-2
    await world.sync("actions", [mine, property_decoy, edge_decoy])
    await world.seed(
        "MATCH (p:Action {action_id: $p}), (a1:Account {account_id: 'acc-1'}) CREATE (p)-[:TARGETS]->(a1)"
        " WITH 1 AS _ MATCH (e:Action {action_id: $e})-[r:TARGETS]->(:Account {account_id: 'acc-1'}) DELETE r"
        " WITH 1 AS _ MATCH (e:Action {action_id: $e}), (a2:Account {account_id: 'acc-2'}) CREATE (e)-[:TARGETS]->(a2)",
        {"p": property_decoy["action_id"], "e": edge_decoy["action_id"]},
    )

    rows = await world.match("ctx-1", "acc-1", label="both target gates")
    assert _ids(rows) == [mine["action_id"]]

    world.serve(mutate_a=_drop_gates("target_property"))
    rows = await world.match("ctx-1", "acc-1", label="traversal gate only")
    assert _ids(rows) == [property_decoy["action_id"], mine["action_id"]]

    world.serve(mutate_a=_drop_gates("correct_target"))
    rows = await world.match("ctx-1", "acc-1", label="property gate only")
    assert _ids(rows) == [edge_decoy["action_id"], mine["action_id"]]


# ── A18: score, knownness, missing evidence, evidence refs, rejection reasons ──


async def test_a18_score_scale_and_contribution_reflect_the_declared_utility(world: Any) -> None:
    await _base(world, {"ctx-1": 400.0})
    action = offer("acc-1", "ctx-1", dp=0.25, cost=30.0, downside=20.0)
    await world.sync("actions", [action])
    expected = expected_score(utility(0.25, 400.0, 30.0, 20.0))  # (1000 + 50) / 2000 = 0.525

    rows = await world.match("ctx-1", "acc-1", label="A18 score source")
    (row,) = rows
    assert row["score"] == pytest.approx(expected)
    assert row["dimension_scores"] == {"expected_utility": pytest.approx(expected)}
    assert row["dimension_known"] == {"expected_utility": True}
    assert row["absent_sources"] == []
    assert row["score_scale"] == "0_to_1"
    assert (row["eligible"], row["rank"]) == (True, 1)
    assert [(c["feature_id"], c["contribution"]) for c in row["feature_contributions"]] == [
        ("expected_utility", pytest.approx(expected))
    ]
    assert world.last_response["scoring_meta"]["normalization_applied"] is False
    assert "(1.0 * expected_utility)" in world.last_match["cypher"]  # declared default weight, compiled in


async def test_gap_1_unknown_utility_is_reported_as_present_evidence(world: Any) -> None:
    """GAPS.md GAP-1: a clamped unknown dimension is reported as a known contribution."""
    world.serve(mutate_a=_unknown_utility_reaches_the_response)
    await _base(world, {"ctx-1": 100.0})
    known = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    cost_missing = offer("acc-1", "ctx-1", dp=0.5, cost=None)
    await world.sync("actions", [known, cost_missing])

    rows = await world.match("ctx-1", "acc-1", label="GAP-1 unknown utility")
    by_id = {row["candidate"]["action_id"]: row for row in rows}
    unknown = by_id[cost_missing["action_id"]]
    assert "cost" not in unknown["candidate"]
    assert unknown["dimension_known"] == {"expected_utility": False}  # the engine knows it is unknown
    # Counterexample: the consumer fields contradict that knowledge.
    assert unknown["absent_sources"] == []
    assert unknown["missing_evidence"] == []
    assert [(c["feature_id"], c["contribution"]) for c in unknown["feature_contributions"]] == [
        ("expected_utility", 0.0)
    ]
    assert (unknown["score"], unknown["eligible"], unknown["rank"]) == (0.0, True, 2)


async def test_gap_1_shipped_fixture_keeps_unknown_utility_out_of_the_response(world: Any) -> None:
    """With the fixture's hard knownness arbitration, GAP-1's row never reaches the caller."""
    await _base(world, {"ctx-1": 100.0})
    known = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    cost_missing = offer("acc-1", "ctx-1", dp=0.5, cost=None)
    await world.sync("actions", [known, cost_missing])
    rows = await world.match("ctx-1", "acc-1", label="GAP-1 fixture arbitration")
    assert _ids(rows) == [known["action_id"]]


async def test_gap_2_evidence_refs_are_never_emitted_although_the_catalog_requires_evidence(world: Any) -> None:
    """GAPS.md GAP-2: ``evidence_refs`` is a literal empty list (engine/handlers.py:913)."""
    from engine.config.loader import DomainPackLoader

    catalog = DomainPackLoader(config_path=str(world.root)).load_domain(DOMAIN_ID).feature_catalog
    assert [(f.feature_id, f.evidence_required) for f in catalog] == [("expected_utility", True)]
    await _base(world, {"ctx-1": 100.0})
    action = offer("acc-1", "ctx-1", dp=0.5, cost=0.0)
    await world.sync("actions", [action])
    (row,) = await world.match("ctx-1", "acc-1", label="GAP-2 evidence refs")
    assert row["feature_contributions"][0]["evidence_refs"] == []


async def test_gap_3_excluded_candidates_carry_no_rejection_reason(world: Any) -> None:
    """GAPS.md GAP-3: gate failures are filtered in Cypher; no row or field names them."""
    await _base(world, {"ctx-1": 1000.0})
    eligible = offer("acc-1", "ctx-1", dp=0.1, cost=0.0)
    unavailable = offer("acc-1", "ctx-1", dp=0.9, cost=0.0, available=False)
    unconfirmed = offer("acc-1", "ctx-1", dp=0.8, cost=0.0, requires_terms=True, terms_confirmed=False)
    other_target = offer("acc-2", "ctx-1", dp=0.7, cost=0.0)
    await world.sync("actions", [eligible, unavailable, unconfirmed, other_target])

    response_rows = await world.match("ctx-1", "acc-1", label="GAP-3 rejection reasons")
    assert _ids(response_rows) == [eligible["action_id"]]
    assert response_rows[0]["failed_gates"] == []
    emitted = json.dumps(world.last_response, default=str)
    for excluded in (unavailable, unconfirmed, other_target):
        assert excluded["action_id"] not in emitted
    assert world.last_response["total_candidates"] == 1
    assert "failed_gates" not in world.last_match["cypher"]


# ── A19: reproduction record ──────────────────────────────────────────────────


async def test_a19_reproduction_record_replays_the_same_ids_and_order_without_inference(world: Any) -> None:
    from engine.config.settings import settings

    await _base(world, {"ctx-1": 600.0})
    actions = [
        offer("acc-1", "ctx-1", dp=0.4, cost=40.0),
        offer("acc-1", "ctx-1", dp=0.4, cost=40.0, kind="call"),  # equal score: the action_id tie-break decides
        offer("acc-1", "ctx-1", dp=0.2, cost=0.0, downside=5.0),
        abstain("acc-1", "ctx-1"),
        offer("acc-2", "ctx-1", dp=0.9, cost=0.0),
    ]
    await world.sync("actions", actions)
    rows = await world.match("ctx-1", "acc-1", top_n=3, label="A19 recorded evaluation")
    observed = _ids(rows)
    tie = sorted(a["action_id"] for a in actions[:2])
    assert observed == [*tie, actions[2]["action_id"]]  # 0.6, 0.6 (id ASC), 0.5575; abstain 0.5 cut by top_n

    record = json.loads(
        json.dumps(
            {
                "spec": {
                    "sha256": _sha256(SPEC_PATH.read_bytes()),
                    "domain": DOMAIN_ID,
                    "version": "0.2.0-proposed",
                },
                "fixture": {"graph_sha256": await _graph_digest(world)},
                "query": world.last_match["cypher"],
                "parameters": world.last_match["parameters"],
                "database": world.last_match["database"],
                "flags": {name: getattr(settings, name) for name in RECORDED_FLAGS},
                "weights": {
                    "declared": {"w_utility": 1.0},
                    "request": world.last_response["scoring_meta"]["weights_used"],
                },
                "evaluated_at": dt.datetime.now(dt.UTC).isoformat(),
                "source_references": {path: _sha256((REPO_ROOT / path).read_bytes()) for path in SOURCE_REFERENCES},
                "result": {"action_ids": observed},
            },
            default=str,
        )
    )
    world.evidence.append({"label": "A19 reproduction record", "record": record})

    # Replay from the serialized record alone: same frozen graph, the recorded Cypher and parameters, no handler.
    assert await _graph_digest(world) == record["fixture"]["graph_sha256"]
    assert _sha256(SPEC_PATH.read_bytes()) == record["spec"]["sha256"]
    replayed = await world.read(record["query"], record["parameters"], tenant=record["database"])
    assert [r["candidate"]["action_id"] for r in replayed] == record["result"]["action_ids"]
    assert [r["score"] for r in replayed] == [pytest.approx(r["score"]) for r in rows]

    # A different graph is detected by the record's fixture identity before any replay is trusted.
    await world.sync("actions", [offer("acc-1", "ctx-1", dp=1.0, cost=0.0)])
    assert await _graph_digest(world) != record["fixture"]["graph_sha256"]


# ── A20: contract admission, lowering and emission ────────────────────────────


async def test_a20_contract_request_lowers_to_facts_direction_and_top_n_only(world: Any) -> None:
    """Lower a contract-form MatchRequest to legacy keys; pin the #707 CONTRACT-ENVELOPE.

    The response contract is implemented by ``MatchResponse``/``MatchCandidate`` validation in
    ``engine/models/payloads.py`` (admitted here through ``admit_payload``): a candidate row's
    ``entity_ref`` is optional — present only when a namespaced ref is stored, never derived or
    invented — a present value is still pattern-validated, and ``contract_version`` is still the
    literal ``"1.0.0-draft"``.
    """
    from pydantic import ValidationError as ContractRefused

    from engine.config.loader import DomainPackLoader
    from engine.models.payloads import DomainContract, MatchResponse, admit_payload

    await _base(world, {"ctx-1": 300.0})
    actions = [offer("acc-1", "ctx-1", dp=0.5, cost=0.0), offer("acc-1", "ctx-1", dp=0.2, cost=0.0)]
    await world.sync("actions", actions)

    legacy_rows = await world.match("ctx-1", "acc-1", top_n=1, label="A20 legacy payload")
    legacy_params = world.last_match["parameters"]
    request = _contract_request("ctx-1", "acc-1", query_id="rq-sentinel-1", top_n=1)
    first = await world.match_payload(request, label="A20 contract MatchRequest")

    # Survives: facts -> query, direction -> match_direction, top_n. Same compiled parameters, same rows.
    assert world.last_match["parameters"] == legacy_params
    assert _ids(first["candidates"]) == _ids(legacy_rows) == [actions[0]["action_id"]]
    # Dropped at lowering: nothing of the request's identity, evidence, filters, policy or versions is bound.
    bound = json.dumps(world.last_match["parameters"]) + world.last_match["cypher"]
    for sentinel in (
        "rq-sentinel-1",
        "context:ctx-1",
        "evidence:ev-7f3a",
        "emea-sentinel",
        "proj-sentinel-3",
        "policy-sentinel",
        "fd-sentinel-2",
    ):
        assert sentinel not in bound
        assert sentinel not in json.dumps(first, default=str)

    # Correlation: the response id is fresh per call, never the request's; no durable decision identity.
    second = await world.match_payload(request, label="A20 identical contract MatchRequest")
    assert RESPONSE_QUERY_ID.fullmatch(first["query_id"])
    assert RESPONSE_QUERY_ID.fullmatch(second["query_id"])
    assert first["query_id"] != second["query_id"]
    assert _ids(first["candidates"]) == _ids(second["candidates"])
    for absent in ("contract_version", "domain_spec_version", "model_version", "projection_version", "domain"):
        assert absent not in first

    # CONTRACT-ENVELOPE (#707): admitted against the served pack's DomainContract, a candidate row
    # without an entity_ref is accepted (entity_ref is optional, present only when a namespaced ref
    # is stored, never derived or invented); a malformed entity_ref and a wrong contract_version are
    # each refused for their own reason. Each contract fact is a separate assertion below.
    contract = DomainContract.from_spec(DomainPackLoader(config_path=str(world.root)).load_domain(DOMAIN_ID))
    envelope = {
        "domain": DOMAIN_ID,
        "contract_version": "1.0.0-draft",
        "query_id": "q_0123456789ab",
        "direction": "prioritize_action",
        "candidates": [
            {
                "eligible": True,
                "score": 0.5,
                "score_scale": "0_to_1",
                "rank": 1,
                "failed_gates": [],
                "feature_contributions": [],
                "missing_evidence": [],
            }
        ],
        "execution_time_ms": 1.0,
        "domain_spec_version": "0.2.0-proposed",
        "model_version": "ceg-0.0.0",
    }
    # No entity_ref: accepted, and the admitted row reads it back as None.
    assert admit_payload(MatchResponse, envelope, contract).candidates[0].entity_ref is None
    # Malformed entity_ref: refused, naming the field.
    malformed = {**envelope, "candidates": [{**envelope["candidates"][0], "entity_ref": "not a ref"}]}
    with pytest.raises(ContractRefused, match="entity_ref"):
        admit_payload(MatchResponse, malformed, contract)
    # Wrong contract_version: refused, naming the field.
    wrong_version = {**envelope, "contract_version": "2.0.0"}
    with pytest.raises(ContractRefused, match="contract_version"):
        admit_payload(MatchResponse, wrong_version, contract)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r: r.update(trace_id="t-1"), "transport fields forbidden"),
        (lambda r: r.update(domain="action-proof-b"), "action-proof-b"),
        (lambda r: r.update(direction="prioritize_other"), "prioritize_other"),
        (lambda r: r.update(contract_version="2.0.0"), "contract_version"),
        (lambda r: r.update(unexpected="x"), "unexpected"),
        (lambda r: r.update(query_entity_ref="ctx-1"), "query_entity_ref"),
    ],
    ids=["transport-field", "foreign-domain", "undeclared-direction", "contract-version", "extra-field", "bare-ref"],
)
async def test_a20_contract_admission_refuses_before_any_graph_read(world: Any, change: Any, reason: str) -> None:
    from engine.handlers import ValidationError, handle_match

    await _base(world, {"ctx-1": 300.0})
    request = _contract_request("ctx-1", "acc-1", query_id="rq-refused")
    change(request)
    before = len(world.recorder.calls)
    with pytest.raises(ValidationError, match=reason):
        await handle_match(DOMAIN_ID, request)
    assert world.recorder.calls[before:] == []  # no graph read of any kind reached the driver
