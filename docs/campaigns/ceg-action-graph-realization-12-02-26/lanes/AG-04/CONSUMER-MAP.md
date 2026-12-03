<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, consumer-map, ag-04]
owner: engine-team
status: active
/L9_META -->

# AG-04 — consumer map (`action-proof` match result)

What a RevOps caller of `handle_match` for the `action-proof` pack
(`tests/fixtures/action_graph/action-proof/spec.yaml`, sha256 `f81e7b35…31dd`)
can read, and where it comes from. All `engine/**` lines refer to `48ca09b7`, which
this lane leaves unchanged. Flags are at their defaults
(`match_consumer_contract_enabled`, `match_request_contract_admission`,
`match_collapse_traversal_rows`, `absent_sources_compiler_resolution_enabled` all
on; `score_normalize` off). "T" is
`tests/integration/action_graph/test_consumer_contract_real_graph.py`; "U" is
`tests/unit/action_graph/test_ag04_identity_contract.py`.

The response is the runtime match envelope, **not** the draft contract
`MatchResponse`/`MatchCandidate` (`engine/models/payloads.py:353`, `:309`), which
refuse it (T `test_a20_contract_request_lowers_to_facts_direction_and_top_n_only`).

| Consumer item | Emitted field | Producer (file:line) | Witness | Status |
|---|---|---|---|---|
| Action identity | `candidates[].candidate.action_id` (the whole node is returned) | match RETURN `candidate` — `engine/handlers.py:1296`; id written by sync `idproperty: action_id` | T `test_a17_each_row_resolves_to_its_exact_action_target_and_context` | emitted |
| Action identity as contract ref | `candidates[].entity_ref` = the namespaced id | `engine/handlers.py:878-883` (`_namespaced_entity_ref`, `ENTITY_REF_PATTERN` `engine/models/payloads.py:72`) | T `test_a17_namespaced_action_ids_are_emitted_as_the_contract_entity_ref`; refusal of a bare id under the namespace `engine/sync/generator.py:1211` — T `test_a17_namespaced_endpoint_refuses_an_id_outside_its_namespace` | emitted **only** when the Action endpoint declares `refnamespace`; the committed fixture does not, so `entity_ref` is absent (T `test_a17_each_row…`) |
| Action kind | `candidate.action_kind` | node property via RETURN `candidate` (`engine/handlers.py:1296`) | T `test_a17_each_row…` | emitted |
| Target identity | `candidate.account_id`; graph binding `TARGETS` enforced by gates `correct_target` + `target_property` | node property; gates compiled into the match `WHERE` (evidence: `witnesses/test_target_gates_exclude_an_action_bound_to_another_account.json`) | T `test_a17_each_row…`, `test_target_gates_exclude_an_action_bound_to_another_account`, `test_each_target_gate_alone_rejects_the_decoy_the_other_admits` | emitted as a bare id; **no namespaced target ref**: Account is written through the Action endpoint's `taxonomyedges`, and a namespace there is refused at load (`engine/config/tenant_mapping.py:105-115`; U `test_target_and_context_cannot_carry_a_ref_namespace_in_this_pack`). The draft contract has no target-ref field. |
| Context identity | `candidate.context_id`; binding `FOR_CONTEXT` enforced by `correct_context` + `context_property` | as above | T `test_a17_each_row…`; AG-SLICE-1 A08 | emitted as a bare id; same namespace limit as target |
| Score | `candidates[].score` (finite or `null`) | `engine/handlers.py:889` | T `test_a18_score_scale_and_contribution_reflect_the_declared_utility` (oracle `(1000+U)/2000`) | emitted |
| Score scale / meaning | `candidates[].score_scale` (`0_to_1`); `scoring_meta.normalization_applied` | `engine/handlers.py:897`, `:1506` | T `test_a18_score…` | emitted. The meaning (monotone map of U) is the pack's, not emitted |
| Eligibility and rank | `candidates[].eligible`, `candidates[].rank` | `engine/handlers.py:891`, `:893` | T `test_a18_score…`, `test_gap_1_…` | emitted. Ordering is `score DESC, action_id ASC` (RETURN `ORDER BY`, recorded in every witness Cypher) |
| Per-dimension value | `candidates[].dimension_scores.expected_utility` | match RETURN `best.dimension_scores` (`engine/handlers.py:1296`) | T `test_a18_score…` | emitted; an unknown value is clamped to `0.0` (GAP-1) |
| Per-dimension knownness | `candidates[].dimension_known.expected_utility` | match RETURN `best.dimension_known` (`engine/handlers.py:1296-1299`) | T `test_a18_score…` (`true`), `test_gap_1_…` (`false`) | emitted |
| Contribution | `candidates[].feature_contributions[]` (`feature_id`, `contribution`) | `engine/handlers.py:913-914` | T `test_a18_score…`; `tests/integration/action_graph/test_audit_ag04_contribution.py` | emitted as the **unweighted** dimension value, not `weight × dimension` (GAP-5); reports a clamped unknown as present (GAP-1); **AG-04R:** GAP-5 repaired behind `match_consumer_weighted_contribution_enabled` (see `lanes/AG-04R/EVIDENCE.md`) |
| Missing evidence | `candidates[].missing_evidence`, `candidates[].absent_sources` | `engine/handlers.py:915`; `absent_sources_expr` `engine/handlers.py:1246`, `engine/scoring/assembler.py:436-450` | T `test_gap_1_…` | emitted but **not faithful** for `expected_utility`: `[]` while `dimension_known` is `false` (GAP-1); **AG-04R:** GAP-1 repaired behind `match_consumer_knownness_missing_evidence_enabled` (see `lanes/AG-04R/EVIDENCE.md`) |
| Evidence references | `feature_contributions[].evidence_refs` | `engine/handlers.py:913` (literal `[]`) | T `test_gap_2_…` | **not emitted** (GAP-2); **AG-04R:** GAP-2 repaired behind `match_consumer_evidence_refs_enabled` (see `lanes/AG-04R/EVIDENCE.md`) |
| Exclusion / rejection diagnostics | `candidates[].failed_gates` | `engine/handlers.py:899` (default `[]`); gate failures removed in `WHERE` | T `test_gap_3_…` | **not emitted** (GAP-3); **AG-04R:** GAP-3 repaired behind `match_gate_exclusion_diagnostics_enabled` (see `lanes/AG-04R/EVIDENCE.md`) |
| Confidence diagnostics | `candidates[].confidence_flag`, `confidence_detail` | `engine/scoring/confidence.py:254-261` | observed in `witnesses/*.json` (`["monoculture"]` with one dimension) | emitted; not a consumer contract item of this lane |
| Response correlation | `query_id` = fresh `q_<12 hex>` per call | `engine/handlers.py:1615` | T `test_a20_contract_request…` | emitted, call-local only; the request `query_id` is dropped at lowering (`engine/handlers.py:1105`) (GAP-4) |
| Durable decision identity | — | — | T `test_a20_contract_request…` (two identical requests, two ids) | **not emitted** (GAP-4); belongs to the consumer's decision record |
| Evaluation coordinates (spec hash/version, flags, effective weights, evaluation time) | `scoring_meta.weights_used` echoes request overrides only (`{}` with none, while `1.0 * expected_utility` is applied) | `engine/handlers.py:1505` | T `test_a18_score…`, `test_a19_reproduction_record_replays_the_same_ids_and_order_without_inference` | **not emitted** (GAP-4); a caller-side record reproduces the result (A19) |
| Direction | `match_direction`, `direction` | `engine/handlers.py:1616`, `:1619` | T `test_a20_contract_request…` | emitted |
| Totals / timing | `total_candidates`, `execution_time_ms` | `engine/handlers.py:1620`, `:1621` | T `test_gap_3_…` | emitted; `total_candidates` counts returned rows, not evaluated ones |
| Arbitration trace | `pareto.arbitration.unknown_rejected` (`null` when arbitration runs in Cypher) | `engine/handlers.py:1494-1495` | `witnesses/*.json` | emitted; carries no per-candidate reason |

## Entry paths

| Path | Reach | Witness |
|---|---|---|
| Legacy handler payload `{query, match_direction, top_n}` → `handle_match` | handler-only | every T witness via `ActionWorld.match` |
| Contract `MatchRequest` (`contract_version: 1.0.0-draft`) → `_match_request_as_legacy` (`engine/handlers.py:1076-1105`) → `handle_match` | handler-only | T `test_a20_contract_request…`; refusals (transport field, foreign domain, undeclared direction, contract version, extra field, bare `query_entity_ref`) before any graph read: T `test_a20_contract_admission_refuses_before_any_graph_read[*]` |
| Gate / SDK / transport | **not exercised** | — |

## Retirement of an obsolete action

The producer retires an action by syncing `available: false` (a status field, same
id). The `available` gate then excludes it (AG-SLICE-1 `test_a07_…`; T `test_gap_3_…`).
A material change produces a new id (U `test_namespace_prefixes_the_unchanged_local_id`,
AG-SLICE-1 identity tests), so a changed proposal never overwrites the old row. No
native unlink is needed for a correct ranking. The old node stays in the graph,
unavailable. This supersedes the open question in AG-SLICE-1 `EVIDENCE.md`
"AG-04 observations".
