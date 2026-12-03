<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, evidence, ag-slice-1]
owner: engine-team
status: active
/L9_META -->

# AG-SLICE-1 — acceptance evidence (A01–A16)

**Outcome:** every row A01–A16 is **demonstrated** by configuration and tests alone.
No `engine/**` or `chassis/**` change was needed; `GAPS.md` records none.
These are lane witnesses on a disposable graph, not canonical conformance, production
admission or the combined-revision proof (A22), which the CTO owns.

## Run coordinates

| Item | Value |
|---|---|
| Base | `origin/main` @ `1e2df8830a0d557f3dcf914e1103acbfefdf1a52` (no engine/chassis delta on this branch) |
| Fixture | [`tests/fixtures/action_graph/action-proof/spec.yaml`](../../../../../tests/fixtures/action_graph/action-proof/spec.yaml), SHA-256 `f81e7b35cb6eb313cb35946e21cbf423243035a1d5549b3484156ad9f8cb31dd`, version `0.2.0-proposed` (pinned by `test_a01_exact_bytes_pass_complete_native_admission_with_guards_on`) |
| Original | CTO pack v2 `ceg-action-proof-spec.yaml`, SHA-256 `2d28b032442873672e6ea54fa3a5372f783b37ca8de5b9c53c92b21a6479b3ec`, 4,787 bytes (pack zip `abd5303e…fcfc50b`, `MANIFEST.sha256` verified) |
| Diff | [`evidence/fixture.diff`](evidence/fixture.diff) |
| Graph | testcontainers `neo4j:5.18-enterprise` (image `sha256:745cfda6713a…5f37`), disposable; per-tenant databases `action-proof`, `action-proof-b`, wiped before and after every test |
| Runtime | Python 3.12.13, `neo4j` driver 5.28.8, pytest 9.1.1 (Core pin), `uv.lock` environment |
| Flags | repository defaults; no flag set or changed. Read by the witnessed path: `relationship_sync_enabled` not used (node sync only), `sync_declared_projection_enabled=True`, `match_arbitration_in_cypher_enabled=True`, `arbitration_unknown_fails_constraint_enabled=True`, `dimension_knownness_projection_enabled=True`, `match_collapse_traversal_rows` and `match_candidate_tiebreak_enabled` at default (observed effect: one row per candidate, `candidate.action_id ASC` tie-break) |
| Effective weights | `w_utility = 1.0` (declared default, no request weights) |
| Result | `28 passed` — `tests/unit/action_graph` (8) and `tests/integration/action_graph` (20: 19 acceptance witnesses + the harness's database-ownership guard), targeted run |
| Compiled Cypher | every `handle_match` call's executed Cypher, bound parameters, database and returned rows: [`evidence/`](evidence/) (one JSON per test, written by the harness with `AG_EVIDENCE_DIR`) |

Reproduce: `AG_EVIDENCE_DIR=<dir> PYTHONPATH=. python -m pytest tests/unit/action_graph tests/integration/action_graph -p no:cacheprovider` (Docker available; never set `NEO4J_TEST_URI` at a business database), then `biome format --write <dir>` (Biome owns JSON formatting; content unchanged).

## Fixture revision (CTO-PACK §8 limits closed)

| Limit in the original | Revision |
|---|---|
| No producer for `FOR_CONTEXT` (two node endpoints only) | The Action endpoint declares `taxonomyedges` `context_id → FOR_CONTEXT → CommercialContext` and `account_id → TARGETS → Account`: the supported node sync path writes both relationships from the node row (`engine/sync/generator.py` `_taxonomy_clauses`). |
| No explicit target-entity binding | `Account` node, `Action.account_id`, `TARGETS` edge, query field `account_id`, gates `correct_target` (traversal) and `target_property` (boolean). |
| No action-parameter identity | `action_id` stays the single sync `idproperty` (so `_declared_candidate_identity` resolves it); the producer [`producer.py`](../../../../../tests/fixtures/action_graph/producer.py) derives it as `<kind>\|<account>\|<context>\|<sha256(material params)[:16]>`. Material = `delta_probability, cost, expected_downside, requires_terms`, integral floats canonicalised to the exact int before hashing (`50` ≡ `50.0`; ints beyond 2^53 stay distinct); status (`available`, `terms_confirmed`) is not identity. |
| One-context cardinality only asserted in a comment | Not schema-enforceable natively. Instead the denormalised `Action.context_id` must equal the request (`context_property` gate) and the traversed node (`candidate.context_id = ctx.context_id` in the scoring guard), so any extra or stale `FOR_CONTEXT` edge is inert (A04, A08, A10). |
| Score map added the +1000 offset before subtracting cost (large cancelling operands rounded it away; review finding) | `(U + 1000) / 2000` with U computed first; witnessed in A13. |
| Abstain needed `value_at_stake`-independent baseline | Kept: `action_kind = 'abstain'` → 0.5 inside the context guard. |

Kept unchanged: utility expression and range checks, the `(1000+U)/2000` mapping (now evaluated as `(U+1000)/2000`), hard knownness arbitration at threshold 0.0, terms composite, sync identities of the existing labels, capabilities, feature catalog.

## Acceptance dispositions

Test ids are relative to `tests/`. "Expected" is computed before the run from the producer's oracle (`utility`, `expected_score`) or stated semantics, never read back from the engine.

| Row | Disposition | Witness | Independently expected | Observed |
|---|---|---|---|---|
| A01 | demonstrated | `unit/action_graph/test_action_proof_admission.py::test_a01_exact_bytes_pass_complete_native_admission_with_guards_on`, `::test_a01_runtime_loader_serves_the_same_pack`, `::test_a01_publication_stage_is_refused_for_the_proposed_pack` | `validate_native_bytes(exact bytes, complete=True)` admits with all nine required guards on and `admission_defects(complete=True) == []`; `require_reviewed` refuses the `-proposed` stage | as expected; the integration harness serves the same exact bytes for tenant `action-proof` |
| A02 | demonstrated | `integration/action_graph/test_materialization_real_graph.py::test_a02_a03_a04_sync_materializes_identified_bound_actions` | acc-1/ctx-1: `offer` (U=250 → 0.625) then `call` (U=90 → 0.545); acc-2/ctx-3: the other `offer` only (U=10 → 0.505) | identical ids, order and scores |
| A03 | demonstrated | same test; `::test_a03_material_change_is_a_new_instance_status_change_is_not`; unit `::test_a03_identity_covers_target_context_and_material_parameters`, `::test_a03_candidate_identity_is_the_single_sync_idproperty`, `::test_a03_sync_producer_writes_both_relationships_from_the_node_row` | each Action has exactly one FOR_CONTEXT and one TARGETS to its own declared endpoints; a cost change creates a second node and leaves the first at cost 50; `available=False` keeps the id and updates in place | as expected (2 nodes, 4 edges after the status update; only the cheaper, available offer ranks) |
| A04 | demonstrated | `::test_a02_a03_a04_sync_materializes_identified_bound_actions` (replay); `::test_a04_a09_missing_endpoint_links_nothing_until_resynced`; `::test_a04_a08_identity_violating_update_leaves_stale_edge_that_cannot_lend_context` | replay: 3 actions / 6 edges / 2+3 endpoint nodes unchanged. Native contract (`_taxonomy_clauses`): `OPTIONAL MATCH` the endpoint, `MERGE` the link only if it exists, never unlink. So a missing endpoint links nothing and a later endpoint sync does not back-fill; re-syncing the action does. A re-pointed id keeps its old edge | as expected, including the retained stale edge (`ctx-1`, `ctx-2` both linked) |
| A05 | demonstrated | `integration/action_graph/test_evaluation_real_graph.py::test_a05_another_tenants_context_and_actions_cannot_satisfy_the_request`; unit `::test_a05_pack_identity_must_equal_the_tenant_lookup_key` | request on `action-proof` runs in database `action-proof`, returns only A's action scored from A's ctx-1 (100 → 0.515), not B's (1000); B likewise (0.95); every A node stamped `_tenant=action-proof`; A's bytes under lookup key `action-proof-b` are refused | as expected |
| A06 | demonstrated | `::test_a06_terms_gate_excludes_unconfirmed_or_missing_terms` | eligible: `requires_terms ∧ terms_confirmed`, `¬requires_terms`; excluded: unconfirmed, confirmation missing, requirement missing (both null → `nullbehavior: fail`) | exactly the two eligible, in score order |
| A07 | demonstrated | `::test_a07_hard_failing_candidate_cannot_regain_rank_through_score_or_top_n` | `available=false` (U=1000, would score 1.0) and `available` missing never returned at `top_n` 1, 2, 1000; gate predicate precedes `LIMIT` | as expected |
| A08 | demonstrated | `::test_a08_high_value_decoy_context_cannot_raise_a_requested_context_candidate` (**direct seeding, focused**); `::test_a04_a08_identity_violating_update_leaves_stale_edge_that_cannot_lend_context` (sync only) | bound action scored from ctx-1 (10 → 0.5025) not decoy ctx-9 (1000); a ctx-9 action with an extra edge to ctx-1 (EXISTS true) is excluded | as expected. **Counter-witness:** with the original fixture's binding (EXISTS + `ctx.context_id = $context_id` only) the foreign action is returned — the original fixture did not satisfy A08; the revision does |
| A09 | demonstrated | `::test_a04_a09_missing_endpoint_links_nothing_until_resynced` (required missing); `::test_a09_optional_relationship_keeps_unknowns_and_cannot_bypass_material_gates` (variant packs: `required: false`; then `correct_context` removed; then arbitration off — in-memory test variants, not fixture changes) | required step + missing edge → no row. Optional step: the unlinked action is excluded by `correct_context`; without that gate the hard knownness constraint still excludes it; with neither, it appears with `dimension_known.expected_utility = false` | as expected |
| A10 | demonstrated | `::test_a10_duplicate_paths_give_one_row_from_the_requested_context` (**direct seeding, focused**: parallel duplicate edges sync's MERGE never writes) | 4 FOR_CONTEXT paths (2 duplicate to ctx-1, 1 sync, 1 decoy) → one row, score from ctx-1 (200 → 0.55) | as expected |
| A11 | demonstrated | `::test_a11_one_related_fact_reverses_ranking_with_scalars_fixed` | ctx-1 `value_at_stake` 100: safe (U=10) > bold (U=−50); after a context sync to 1000: bold (U=400, 0.7) > safe (U=100, 0.55); Action properties byte-identical before/after | as expected |
| A12 | demonstrated | `::test_a12_observed_zero_is_known_missing_operand_is_unknown` | `value_at_stake = 0`: U=0 → 0.5 and U=−10 → 0.495, both `known=true`; missing `value_at_stake` → no row under the hard constraint; arbitration off → row with `known=false`, score 0.0 (the default the knownness column distinguishes) | as expected |
| A13 | demonstrated | `::test_a13_invalid_numeric_inputs_never_acquire_a_valid_score`; `::test_a13_non_finite_inputs_are_refused_at_sync[nan\|inf\|-inf]` | `dp=1.5`, `cost<0`, `dp` null, `value_at_stake<0`, U=2500 (>1000) → no row (null utility, never clamped to 1.0); U=1000 exactly → 1.0; operands 1e20 that cancel to U=0 → 0.5 (offset added after U). NaN/±inf: refused at sync ingress, nothing written | as expected; refusal is `SyncRowRejectedError` "delta_probability: expected float, got float (non-finite)" |
| A14 | demonstrated | `::test_a14_abstention_beats_negative_utility_and_zero_ties_follow_identity` | abstain (0.5) > call (U=−5) > offer (U=−40). Zero-utility ties at 0.5 break on `candidate.action_id ASC`: `aaa-nudge\|…` < `abstain\|…` < `offer\|…` | as expected. **Recorded:** the tie rule is lexical identity order, not benefit — an action whose id sorts before `abstain\|` outranks abstention at U=0. A "prefer abstain" rule is RevOps/domain policy, not added here |
| A15 | demonstrated | `::test_a15_score_order_equals_utility_order_across_the_declared_range` | U ∈ {1000, 500, 1, 0, −1, −500, −1000} → scores (1000+U)/2000 to 1e−12, same order; `dimension_scores.expected_utility == score` (weight 1.0) | as expected (U=−1000 → 0.0 is known and passes the `≥ 0.0` hard threshold) |
| A16 | demonstrated | `::test_a16_frozen_inputs_give_identical_distinct_order_regardless_of_insertion` | three replays, each from an empty database with a different shuffled one-row-per-batch insertion order, `top_n=3`: `[U=200, tie U=100 by id ASC]`; the ineligible U=1000 action never consumes a slot; gates → hard arbitration `WHERE NOT (…)` → `ORDER BY` → `LIMIT` in the executed Cypher | identical lists across replays |

## Notes on the witnessed semantics

- **Best-path selection (A10):** with `match_collapse_traversal_rows` the match projects one
  row per path, orders a candidate's paths `score DESC, dimension_scores.expected_utility DESC`,
  and keeps `head(collect(…))`. Paths from a non-requested context have null utility and are
  removed by the hard constraint before the collapse. This is best-path selection, not evidence
  aggregation; no aggregation is required by this fixture.
- **Stale edges (A04):** taxonomy sync is additive. The fixture's identity contract (context in
  `action_id`) means a context change is a new instance, so a conforming producer never creates
  a stale edge; the property gate makes a non-conforming one harmless for ranking. Removal of
  obsolete candidates/edges is not exercised (no native unlink on this path); see AG-04 observations.
- **Direct seeding** appears only in A08, A09 (one property set) and A10 and is labelled in the
  test docstrings; it never counts toward A04.

## AG-04 observations (not claimed; A17–A22 belong to a later lane)

- Rows carry `candidate` (all Action properties, so `action_id`, `account_id`, `context_id` are
  resolvable), `score`, `dimension_scores`, `dimension_known`, `rank`, `score_scale`,
  `failed_gates`, `feature_contributions`, `missing_evidence` (`engine/handlers.py:853-921`).
- `feature_contributions[*].evidence_refs` is emitted as `[]` (`engine/handlers.py` ~L913) and
  `failed_gates` defaults to `[]`; excluded candidates are absent, not explained. A18 cannot be
  closed from this output as-is.
- The response `query_id` is a fresh `q_<uuid>` per call (`engine/handlers.py:1615`): response
  correlation, not durable decision identity. A19 replay coordinates (spec digest, query,
  parameters, effective flags) are what this lane's `evidence/*.json` records by hand.
- The witnessed request is the legacy `{query, match_direction, top_n}` payload through
  `handle_match`; no Gate leg and no contract-envelope lowering were exercised (A20).
- Obsolete-candidate retirement (an action that should stop being proposed) has no native
  unlink on the taxonomy path; the producer would set `available=false`. Whether that suffices
  for the consumer is an AG-04/producer decision.
