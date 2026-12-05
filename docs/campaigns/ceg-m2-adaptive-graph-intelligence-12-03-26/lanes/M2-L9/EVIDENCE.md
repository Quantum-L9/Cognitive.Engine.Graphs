<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, evidence, m2-l9, relationship-withdrawal]
owner: engine-team
status: active
/L9_META -->

# M2-L9 — evidence (relationship-evidence withdrawal v1, CEG side)

Spec: [SPEC.md](SPEC.md). Inputs: `CLOSE.md` open item M2-L9 (DQ-3, G3-5); EIE pack OD-16, IC-1, IC-5.

Two claims, kept apart:
- **Verified:** the CEG implementation of contract v1 (v0 plus EIE's three amendments),
  with the tests and audit recorded below. The CEG CTO accepted v1 for the CEG side.
- **Not yet admitted:** joint CEG/EIE admission of contract v1. It needs a recorded
  cross-owner decision by the EIE owner; none is recorded, and nothing here claims one.
- **Admission (2026-12-05, appended):** the EIE owner recorded ACCEPT-WITH-CHANGES on contract
  v1 against #666 head `bb053e1c` (EIE `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N21_CONTRACT_V1_ACCEPTANCE.md` at `079566f7` as merged by EIE #558 (EIE main merge `eae69ce6bb1b5cdbb13c29fff8f54d112e6f8ce4`; revisions as cited by the #666 audit, finding M1)). D-1 and D-5
  accepted as implemented; D-2, D-3 and D-4 are EIE-side changes; the §4.2 activation order is
  acknowledged. No CEG code changes. Details: `CONTRACT-V1-RECONCILIATION.md` §8.

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `90a4ba5` (unchanged at publication) |
| Flag | `relationship_withdrawal_enabled` (`RELATIONSHIP_WITHDRAWAL_ENABLED`), default `False` |
| Pack | synthetic `tests/fixtures/domains/cheese-aging` copied as `it-m2-l9-withdrawal`, with the `TENDED_BY` relationship endpoint added (as `tests/integration/test_graph_evidence_score.py` does) |
| Neo4j / driver | `neo4j:5.18-enterprise` (disposable container, `NEO4J_TEST_URI`, `CEG_REQUIRE_INTEGRATION=1`); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_relationship_withdrawal/test_withdrawal_real_graph.py` (14, of which 3 are the auditor's); **U** = `tests/unit/test_m2_relationship_withdrawal_contract.py` (56) |
| Tests first | **I** was written first and run against the unchanged engine at `90a4ba5`. L9-1 failed there: `relationship row 0: unsupported keys ['evidence_version']; labels, types and tenancy are spec-owned`. That is today's refusal of the new key, so nothing was withdrawn and scoring still counted the edge. |

## Acceptance

| Id | Result | Witness |
|---|---|---|
| L9-1 | pass | **I** `test_l9_1_withdrawing_one_evidence_ref_leaves_the_other_and_scoring_stops_counting_it`. Two evidence_refs link the same cave and affineur. After the withdrawal the kept edge's properties are equal to before, the score drops from 90 to 50, and `qualifying_evidence_refs == [kept]`. Fails on main (above). |
| L9-2 | pass | **I** `test_l9_2_equal_version_is_withdrawal_not_newer_and_changes_nothing`, `..._lower_version_is_stale_evidence_version` (stored 5, incoming 3), `..._absent_edge_is_withdrawal_evidence_not_found` (a ref never asserted, and a recorded ref named on other endpoints), `..._other_writer_is_withdrawal_not_owner` (another node, and no node), `..._duplicate_withdrawal_is_idempotent`, `..._malformed_row_is_refused_alone`. Each asserts that the graph is unchanged where nothing should change. **U** `test_outcome_rules` (19 cases), `test_malformed_row_is_refused_alone` (12 cases). |
| L9-3 | pass | **I** `test_l9_3_strictly_greater_reassertion_reinstates_and_scoring_counts_it_again`. An equal-version re-assertion is `assertion_not_newer` and the edge stays withdrawn. Version 3 gives `reinstated`, the four `_withdrawn*` fields are gone, `evidence_version == 3`, and the score is 90 again. |
| L9-4 | pass | **I** `test_l9_4_nothing_is_deleted_and_history_fields_are_present`. Node count and edge set are unchanged. `_withdrawn`, `_withdrawn_version`, `_withdrawn_reason`, `_withdrawn_at` and `evidence_version` are present, and the asserted `source_ref` and `confidence` are still on the edge. **U** `test_apply_statement_never_deletes_and_is_version_guarded`. |
| L9-5 | pass | **I** `test_l9_5_flag_off_keeps_todays_relationship_sync_ack_and_score`. The ack equals today's five keys, nothing is stamped, both new keys are refused as `unsupported keys`, and the score is unchanged. **U** `test_flag_defaults_off`, `test_assertion_without_new_keys_matches_todays_normalisation`, `test_versioned_merge_only_adds_the_writer_stamp`, `test_reader_marks_withdrawn_only_when_honouring_withdrawal`. The existing suites below pass unchanged, with no edit to any of them. |
| L9-6 | **pending** | M2-L8 (#665) is open, not merged, at publication. Per step 4 the GDS exclusion will be a follow-up commit to this PR once M2-L8 lands (merge `origin/main`, no rebase). Until then, the GDS projection is unaware of `_withdrawn`. |
| L9-7 | this file | Contract v1 and both rulings are cited above; what is not claimed and the hand-off are below. |
| L9-8 | see PR | `make validate` and `make check` are run by `make pr` at publication; their results are in the PR checks. Nothing is skipped, xfailed or weakened. |

L9-5 suites, run unchanged on this branch (all pass, counts by file):
- `tests/unit/test_relationship_sync.py` (59)
- `tests/unit/test_graph_evidence_binding.py` (33)
- `tests/unit/test_evidence_priority.py` (61)
- `tests/unit/test_handle_score.py` (44)
- `tests/unit/test_observed_association_provenance.py` (31)
- `tests/unit/test_cypher_lint.py` (52)
- `tests/integration/test_graph_evidence_score.py` (18)
- `tests/integration/test_graph_evidence_reader.py` (5)
- `tests/integration/test_score_malformed_evidence.py` (2)
- `tests/integration/test_score_outage_and_revision.py` (2)
- `tests/integration/test_tenant_mapping_identity.py` (5)

#662 (the Odoo-shape tests) is not merged at publication. If it merges, `origin/main` is merged into this branch and its tests are run here.

## Review findings on #666 (fixed at the second head)

- **Codex P2, acks for duplicate rows.** An identical repeated row was written once but acknowledged only at its first index. Admission now keeps every input index (`indexes`), and the ack has one `relationship_rows` entry per input row. Witnesses: **U** `test_identical_duplicate_rows_keep_every_input_index`, **I** `test_review_identical_duplicate_rows_are_each_acknowledged`.
- **Codex P2, non-string enums.** An array or object for `op` or `reason` raised `TypeError` and aborted the request. It is now refused alone as `withdrawal_row_invalid`. Witness: **U** `test_unhashable_new_keys_are_refused_alone_not_raised` (5 cases).
- **Code quality.** The integration test imported `engine.handlers` both as a module and with `from`; it now uses `from` only.

## Auditor findings (independent audit of #666 @ `054b37f`; tests committed at `56aad1f`)

The auditor's three tests are kept as committed. None of them was edited, moved or deleted.

- **A-1, ordering under concurrency.** The apply statement's strictly-newer guard was a plain read. Under Neo4j's read-committed isolation, a concurrent request that had read the edge before a newer change committed could still write. A stale v2 overwrote an acknowledged v3, and a concurrent duplicate withdrawal was acked `withdrawn` twice.
  - **Fix:** the transaction now takes each changed edge's write lock in its own statement before re-reading it (`relationship_change_lock_query`). This is the temporary-property pattern from the Neo4j 5 operations manual, "Concurrent data access": the lock is held until the transaction ends, and the property is removed in the same statement.
  - The apply statement then evaluates the guard under that lock and returns a verdict for every change (`applied`, `prior_version`, `was_withdrawn`). `locked_change_outcome` turns that verdict into the final outcome. A change that a concurrent newer one overtook settles as `stale_evidence_version`, `withdrawal_not_newer`, `assertion_not_newer` or `replayed`, never as a second write.
  - **Why this is sufficient:** stored versions only grow, so a precheck can be overtaken only toward "not applied", never toward applying.
  - **Deadlocks:** a deadlock is a transient error (`Neo.TransientError.Transaction.DeadlockDetected`), which the driver's managed write transaction retries.
  - **Witnesses:** **I** `test_audit_a1_a_stale_withdrawal_racing_a_newer_one_never_regresses_the_version`, `test_audit_a1_a_concurrent_duplicate_withdrawal_is_idempotent`, each passing in 5 of 5 repeated runs. **U** `test_locked_change_outcome` (8 cases), `test_lock_statement_leaves_the_edge_unchanged_and_apply_reads_after_it`.
- **A-2, ack counts.** Under the flag, `created_count` and `replayed_count` counted input rows. They now count unique evidence edges, as today's path does. Witness: **I** `test_audit_a2_flag_on_ack_counts_edges_like_todays_path`.

## What changed (all behind the flag)

- `engine/sync/generator.py`, relationship section only:
  - `_normalize_relationship_row` is extracted unchanged from `normalize_relationship_rows`, with the same messages and order.
  - New: `admit_versioned_relationship_rows`, `classify_versioned_row`, `relationship_versioned_merge_query` (today's merge plus `r._asserted_by = $writer` on create) and `relationship_withdrawal_apply_query`.
  - Five `_` properties are added to `RELATIONSHIP_INTERNAL_PROPERTIES`; they exist only on edges written under the flag.
  - No node-sync path is touched.
- `engine/handlers.py`, relationship sync only:
  - `_sync_relationships` branches to `_sync_relationships_versioned` when the flag is on.
  - The endpoint check (`_relationship_endpoint_defect`) and the identity constraint (`_ensure_relationship_identity`) are extracted unchanged.
- `engine/scoring/graph_evidence.py`: with the flag on, the reader maps `_withdrawn` to `EvidenceObservation.withdrawn`.
- `engine/scoring/evidence_priority.py`: the new `withdrawn: bool = False` field, and `_contribution` never qualifies a withdrawn observation.
- `engine/config/settings.py` and `docs/FEATURE_GATES.md`: separate appended hunks.

## Lane decisions (open to the CTO)

1. **Owner.** The owner is the verified writer node. The chassis binds it from `packet.provenance.original_source_node` (`chassis/handler_registration.py`, `writer_node`), and it is read through `engine.sync.writer_context.current_writer_node()`.
   - Relationship sync did not record a writer before this lane. Under the flag, an edge's creator is stamped as `_asserted_by`.
   - Withdraw, reinstate and version-advance on an edge with a recorded owner require that same writer. A request with no verified writer is `withdrawal_not_owner`.
   - An edge without `_asserted_by` (created before the flag, or by a request with no verified writer) has no owner check.
2. **Unversioned edges.** An edge recorded without `evidence_version` orders before every version, so its first versioned withdrawal or assertion applies. A version-less assertion against a versioned edge is a conflict and refuses the batch, as any changed evidence does today.
3. **Withdrawal advances the stored version.** A withdrawal sets `evidence_version` together with `_withdrawn_version`, so one counter orders every change. A re-assertion must be strictly greater than the withdrawal to reinstate.
4. **Outcomes beyond the spec list.** The spec lists six outcomes. Assertion rows also need theirs: `created`, `replayed`, `version_advanced` (a strictly newer assertion of identical evidence on a live edge) and `assertion_not_newer` (an equal-version assertion on a withdrawn edge, a no-op). `withdrawal_row_invalid` carries a `detail`.
5. **Changed evidence still refuses the batch.** An assertion whose evidence differs from the stored edge beyond its version is still refused whole, with today's message. Stored provenance is never overwritten. A strictly newer version re-asserts only identical evidence.
6. **Withdraw rows and endpoints.** A withdraw row whose `from_id`/`to_id` do not match the recorded edge is `withdrawal_evidence_not_found`. Today's endpoint-count checks apply to assertion rows only.

## Match-path readers of relationship evidence

Readers updated by this lane:
- `engine/scoring/graph_evidence.py` `GraphEvidenceBinding.read` → `_observation`
- `engine/scoring/evidence_priority.py` `_contribution`

These are the only readers that select relationship evidence by `_evidence_schema`.

**Not covered.** These match-path or request-path readers traverse edges by spec-declared type and never read the evidence schema. If a pack declared one edge type both as a relationship sync `targetedge` and in one of these, they would still count a withdrawn edge:
- the exclusion and traversal gates (`engine/gates/compiler.py` `_compile_exclusion`, `_compile_traversal`, `_edge_predicate_filter`);
- `TraversalAssembler.assemble_traversal` (`engine/traversal/assembler.py`);
- `preference_attention` (`engine/scoring/assembler.py` `_compile_preference_attention`);
- the gate-exclusion report (`engine/handlers.py` `_gate_exclusion_rows`);
- `CausalSubgraphSerializer.serialize_neighborhood` (`engine/causal/serializer.py`);
- `AttributionCalculator` (`engine/causal/attribution.py`);
- the resolve degree count (`engine/resolution/resolver.py`).

No pack in the repository does this today. The only `targetedge` declaration outside the tests is the archived `docs/archive/plasticos/plasticos_domain_spec.yaml` `EXCLUDED_FROM`, which no gate uses. These paths are outside this lane's write paths and were raised to the CTO as a question.

## Not claimed

- The EIE translation side (Odoo association → withdrawal row) and its tests.
- The Odoo W1 publisher that assigns `evidence_version`.
- The rail (Gate transport of the rows and acks), and production enablement of the flag.
- GDS exclusion (L9-6, pending above).

## Hand-off to EIE (row contract)

Endpoint: the relationship sync endpoint of the edge type (`targetedge`). Everything below assumes `relationship_withdrawal_enabled = true`.

- **Assertion row:** today's row, plus optional `evidence_version` (int ≥ 0, never a bool), optional `op: "assert"` and optional `relationship_type`, which must equal the endpoint's type and is not stored. `evidence_version` is stored on the edge.
- **Withdrawal row:** exactly `{relationship_type, evidence_ref, from_id, to_id, evidence_version, op: "withdraw", reason}`.
  - `reason` is one of `facility_deactivated`, `partner_merged`, `partner_archived`, `facility_flag_changed`, `source_invalidated`.
  - `from_id`/`to_id` must name the endpoints the evidence was recorded on.
- **Ack:** today's `status`, `entity_type`, `synced_count`, `created_count` and `replayed_count`, plus:
  - `relationship_ack_schema: "ceg.relationship_withdrawal_ack.v1"`;
  - `relationship_rows`: one entry per row in batch order, `{index, evidence_ref, op, outcome, stored_version, incoming_version}`, with `detail` added for `withdrawal_row_invalid`.
- **Outcomes:**

| Outcome | Changes graph | Meaning |
|---|---|---|
| `created` | yes | new evidence edge, stamped with the writer and the version |
| `replayed` | no | identical assertion |
| `version_advanced` | yes | identical evidence, strictly newer version, edge live |
| `reinstated` | yes | strictly newer assertion of a withdrawn edge; `_withdrawn*` cleared |
| `assertion_not_newer` | no | equal-version assertion of a withdrawn edge |
| `withdrawn` | yes | strictly newer withdrawal |
| `withdrawal_not_newer` | no | equal version, including a duplicate withdrawal |
| `stale_evidence_version` | no | incoming version lower than stored |
| `withdrawal_evidence_not_found` | no | no edge with that evidence_ref on those endpoints |
| `withdrawal_not_owner` | no | the edge's recorded writer is another node |
| `withdrawal_row_invalid` | no | the row's new keys are malformed; refused alone |

- **Whole-batch refusals (unchanged):**
  - a changed assertion (`evidence_ref is already recorded with different endpoints or evidence`);
  - unknown endpoints;
  - today's field defects (confidence, status, polarity, lengths);
  - one `evidence_ref` repeated with different content in one batch.
