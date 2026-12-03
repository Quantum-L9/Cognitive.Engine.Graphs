<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, evidence, ag-04]
owner: engine-team
status: active
/L9_META -->

# AG-04 — evidence

## Run coordinates (every material witness)

| Coordinate | Value |
|---|---|
| Base / source | `origin/main` @ `48ca09b7`; this lane edits no `engine/**`, `chassis/**` or contract path |
| Spec | `tests/fixtures/action_graph/action-proof/spec.yaml` sha256 `f81e7b35cb6eb313cb35946e21cbf423243035a1d5549b3484156ad9f8cb31dd`, domain `action-proof` version `0.2.0-proposed` (unchanged from AG-SLICE-1; pinned by `tests/unit/action_graph/test_action_proof_admission.py`) |
| Neo4j | `Neo4j Kernel 5.18.1 enterprise` (testcontainers `neo4j:5.18-enterprise`), disposable |
| Driver / interpreter | `neo4j` Python driver 5.28.8, Python 3.12.13, pytest 9.1.1 |
| Tenants / databases | `action-proof`, `action-proof-b` (one database each, wiped before and after every test; `claim_database` refuses a database holding foreign data) |
| Flags | defaults of `engine/config/settings.py`, recorded per run in the A19 record (`match_request_contract_admission`, `match_consumer_contract_enabled`, `match_collapse_traversal_rows`, `absent_sources_compiler_resolution_enabled`, `null_score_ineligible_enabled`, `confidence_check_enabled`, `spec_declared_candidate_id` true; `score_normalize` false) |
| Weights | declared `w_utility` default 1.0, compiled as `(1.0 * expected_utility)`; no request overrides |
| Per-witness record | `evidence/witnesses/<test>.json`: `environment` (server, driver, interpreter, committed fixture digest `fixture_spec_sha256`, tenants) and per match `served_spec_sha256` (the bytes actually served at that match, so a mutated variant has its own digest), the request, database, executed Cypher, bound parameters and observed rows. Written by `tests/integration/action_graph/conftest.py` with `AG_EVIDENCE_DIR` set |
| Expected results | from the producer (`tests/fixtures/action_graph/producer.py`: ids, `utility`, `expected_score`) or stated literally in the test before the engine runs |

Test file abbreviations: **T** = `tests/integration/action_graph/test_consumer_contract_real_graph.py`,
**U** = `tests/unit/action_graph/test_ag04_identity_contract.py`.

## Dispositions

### A17 — **demonstrated** (namespaced action refs; target and context as emitted bare ids)

- **Resolution.** T `test_a17_each_row_resolves_to_its_exact_action_target_and_context`
  syncs five actions across two accounts and two contexts.
  - Expected order (oracle): `strong 0.555, weak 0.51, abstain 0.5`.
  - For every returned row, the emitted `candidate.action_id` / `account_id` /
    `context_id` equals the producer's row.
  - That id resolves to exactly one `Action` node whose `TARGETS` and
    `FOR_CONTEXT` edges lead to exactly `acc-1` and `ctx-1`.
  - Evidence: `witnesses/test_a17_each_row_resolves_to_its_exact_action_target_and_context.json`.
- **Namespaced refs**, where the contract requires them: `MatchCandidate.entity_ref`
  (`engine/models/payloads.py:309`).
  - T `test_a17_namespaced_action_ids_are_emitted_as_the_contract_entity_ref`:
    with `refnamespace: action` on the Action endpoint, `entity_ref` equals the
    producer's `action:offer|acc-1|ctx-1|<digest>` in returned order and
    matches `ENTITY_REF_PATTERN`.
  - T `test_a17_namespaced_endpoint_refuses_an_id_outside_its_namespace`: a bare
    id is refused with nothing written.
  - U covers the producer's namespace grammar.
- **Target and context.** U `test_target_and_context_cannot_carry_a_ref_namespace_in_this_pack`
  shows that a namespace on Account or CommercialContext is refused at load,
  because both are written through `taxonomyedges`. The contract has no
  target or context ref field, so their identity is the emitted bare id. This
  is recorded, not raised as a gap.
- **Fixture default.** The committed fixture declares no namespace, so
  `entity_ref` is absent from its rows. The default producer id is unchanged.

### Target-gate discrimination witness — **demonstrated**

- **Witness.** T `test_target_gates_exclude_an_action_bound_to_another_account`:
  - The `acc-2` action in `ctx-1` (score 0.95) is excluded for `acc-1`.
  - Counter-witness: the same graph served without both target gates returns
    `[theirs, mine]`.
- **Each gate alone.** T `test_each_target_gate_alone_rejects_the_decoy_the_other_admits`
  is direct seeding (focused evaluation):
  - a property decoy (property `acc-2`, extra edge to `acc-1`) is admitted only
    when `target_property` is dropped;
  - an edge decoy (property `acc-1`, edge moved to `acc-2`) is admitted only
    when `correct_target` is dropped.
- **Mutation runs** on the committed fixture file, restored byte-for-byte
  afterwards (`f81e7b35…31dd`):

  | Fixture gates removed | `test_target_gates_exclude…` | `test_each_target_gate_alone…` |
  |---|---|---|
  | none (committed) | pass | pass |
  | `correct_target` + `target_property` | **fail**: `assert ['offer\|acc-2…'] == ['offer\|acc-1…']` | (n/a) |
  | `correct_target` only | **fail** | **fail** |
  | `target_property` only | **fail** | **fail** |

### A18 — **partly demonstrated; blocked** for evidence refs and rejection reasons, and **blocked** for faithful missing-evidence and weighted contribution (GAP-1, GAP-2, GAP-3, GAP-5)

**Status (AG-04R):** GAP-1, GAP-2, GAP-3 and GAP-5 repaired behind default-off flags; A18 restated with flag-on evidence in `lanes/AG-04R/EVIDENCE.md`.

- **Demonstrated.** T `test_a18_score_scale_and_contribution_reflect_the_declared_utility`
  checks a single offer against the oracle, `(1000 + (0.25·400 − 30 − 20)) / 2000 = 0.525`:
  - `score` and `dimension_scores.expected_utility` both equal the oracle value;
  - `dimension_known` is `true` and `score_scale` is `0_to_1`;
  - the only contribution is `expected_utility` at that value, and the
    compiled weight is `1.0`.
- **GAP-1.** T `test_gap_1_unknown_utility_is_reported_as_present_evidence`: an
  unknown utility is emitted with `dimension_known: false` but
  `missing_evidence: []` and a `0.0` contribution. Under the committed fixture
  it never reaches the caller (T `test_gap_1_shipped_fixture_keeps_unknown_utility_out_of_the_response`).
- **GAP-2.** T `test_gap_2_…`: `evidence_refs` is the literal `[]` although the
  catalog requires evidence.
- **GAP-3.** T `test_gap_3_…`: no rejection reason exists for unavailable,
  unconfirmed-terms or other-target actions.
- **GAP-5** (auditor): with a request weight of `0.5`, `contribution` stays the unweighted
  dimension (`0.525`) while `score` is `0.2625`
  (`test_audit_ag04_contribution.py::test_audit_contribution_is_the_unweighted_dimension_value`).
  The witness above holds only at the declared weight `1.0`.
- No empty list is asserted as proof of an item. Every `[]` assertion is a
  pinned counterexample. Owner and smallest change: `GAPS.md`.

### A19 — **demonstrated** with a caller-side record (CEG emits no coordinates: GAP-4)

- **Record.** T `test_a19_reproduction_record_replays_the_same_ids_and_order_without_inference`
  builds and JSON-round-trips a record holding:
  - the spec sha256 and version;
  - the frozen graph digest (a content hash of every node and relationship);
  - the executed Cypher, its parameters and the database;
  - the eight flags and the weights;
  - `evaluated_at`;
  - sha256 of the five engine sources that decide a match;
  - the observed ids.
- **Replay.** The record's Cypher and parameters are run directly against the
  driver, with no handler and no re-compilation. The result has the same
  distinct ids in the same order, including a score tie broken by `action_id ASC`
  and a `top_n=3` cut. Scores are equal too.
- **Frozen fixture binding.** After one more action is synced, the graph digest
  no longer matches the record.
- **Evidence:** `witnesses/test_a19_reproduction_record_replays_the_same_ids_and_order_without_inference.json`
  (the last entry holds the record).

### A20 — **demonstrated** (handler-only); Gate leg **not exercised**

- **Lowering.** T `test_a20_contract_request_lowers_to_facts_direction_and_top_n_only`.
  A contract `MatchRequest` (`1.0.0-draft`) compiles to the same parameters and
  rows as the legacy payload. Only `query.facts`, `direction` and `top_n`
  survive.
- **Dropped fields.** Seven sentinel values are absent from the bound Cypher and
  parameters and from the response: `query_id`, `query_entity_ref`, the
  evidence ref, the governed filter, `projection_version`, `policy_ref` and
  `field_dictionary_version`.
- **Correlation vs identity.** The response `query_id` is a fresh `q_<12 hex>`:
  two identical requests return two ids for the same rows. That is
  call-local correlation, not durable decision identity.
- **Emitted shape.** The response carries no contract or spec version, and the
  draft `MatchResponse`/`MatchCandidate` refuse it (GAP-4).
- **Refusals.** T `test_a20_contract_admission_refuses_before_any_graph_read[*]`
  shows six refusals, each raised before any match Cypher runs: transport
  field, foreign domain, undeclared direction, contract version, extra field,
  and bare `query_entity_ref`.
- **Not exercised.** Gate, SDK, transport signing, and EIE→Gate→CEG→RevOps.
  No real-Gate claim is made.

### A21 — **demonstrated** for the lane suites; **one environment defect** in the existing targeted suites

`evidence/a21-results.json` lists every test id and its outcome.

- **Lane suites: 53 passed, 0 failed** on real Neo4j, at the lane head's test
  sources.
  - AG-SLICE-1: `test_materialization_real_graph.py` (4),
    `test_evaluation_real_graph.py` (15), `test_harness_guard_real_graph.py` (1)
    and `test_action_proof_admission.py` (8).
  - AG-04: T (18) and U (7).
- **Existing targeted suites: 317 passed, 1 failed, 318 total.** They cover:

  | Area | Suites |
  |---|---|
  | Native schemas and admission | `tests/unit/test_detached_payload_contracts.py`, `test_full_match_admission_default_off.py`, `test_domain_pack_loader.py`, `test_declared_node_identity.py`, `test_payload_contract_compiler.py` |
  | Sync paths | `tests/integration/test_sync_handler.py`, `test_typed_sync_contract.py`, `test_tenant_mapping_identity.py`, `tests/unit/test_sync.py`, `test_sync_generator.py` |
  | Existing match directions | `tests/integration/test_match_handler.py`, `tests/unit/test_first_match_direction.py`, `test_second_match_direction.py`, `test_match_dimension_projection.py`, `test_match_ordering_constraints.py`, `tests/integration/test_match_arbitration_order.py`, `test_match_gate_row_scope.py`, `test_dimension_knownness_real_graph.py`, `test_null_semantics.py`, `test_score_contract.py` |
  | Tenant boundaries | `tests/integration/test_multi_tenant.py`, `tests/unit/test_capability_tenant_binding.py` |
  | Safety contracts | `tests/integration/test_unlive_contract_refusal.py` |

- **The failure:**
  `tests/integration/test_match_handler.py::test_plasticos_source_identity_is_selectable_only_for_a_partner`.
  - Message: `G01 consumer proof is NOT_RUN: the sibling Odoo mapper is absent`.
  - Classified as an **environment defect**: the test requires the Odoo
    consumer checkout (`L9_ODOO_CONSUMER`, or `../odoo`;
    `tests/fixtures/match_response_contract.py:35-41`). That checkout is outside
    this lane's repository set, absent here, and provisioned by
    `.github/workflows/deep-plan.yml`.
  - The lane diff against `48ca09b7` touches only `tests/fixtures/action_graph/`,
    `tests/integration/action_graph/`, `tests/unit/action_graph/` and this
    directory. The failing test, its fixture module and every `engine/**`
    file are byte-identical to base, so the result does not depend on this
    lane.
  - This leg is **NOT RUN** here. Its owner is the CI deep plan.
- The full catalog was **NOT RUN** (the gate refuses it in a chat turn; CI owns it).

### A22 — **evidence recorded for the CTO**; disposition is the CTO's

- For the combined-revision proof, this lane changes test, fixture-producer and
  doc paths only, with no engine, contract, flag or schema change. The A21
  results above are at the lane head.
- The AG-SLICE-1 witnesses still pass with the producer's namespace parameter
  at its default (unchanged ids) and the harness's whole-response
  `match_payload` (same recorded Cypher and rows).
- Open gaps the CTO needs at close-out: GAP-1 to GAP-5 (`GAPS.md`).

## Supersedes

This lane resolves AG-SLICE-1 `EVIDENCE.md` "AG-04 observations" as follows:

| Observation | Where it is resolved |
|---|---|
| Identity rows | A17 |
| `evidence_refs`/`failed_gates` | GAP-2, GAP-3 |
| `query_id` | A20, GAP-4 |
| Replay coordinates | A19 |
| Contract lowering | A20 |
| Retirement | `CONSUMER-MAP.md` |
