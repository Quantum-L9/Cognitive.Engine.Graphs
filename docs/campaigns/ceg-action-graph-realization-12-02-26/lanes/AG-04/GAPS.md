<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, gaps, ag-04]
owner: engine-team
status: active
/L9_META -->

# AG-04 — gaps

Each entry was raised as a `CTO-QUESTION` when it was confirmed. Every entry is
pinned by a committed test that asserts the counterexample (named `test_gap_*` in
`tests/integration/action_graph/test_consumer_contract_real_graph.py`). A repair
is expected to make that test fail, and the test is then rewritten to assert the
satisfied consumer item. These tests are never evidence that an item is satisfied.

The lane makes no engine change. Every `engine/**` reference below is at the
lane base `48ca09b7`, which this lane leaves unchanged.

## GAP-1 — an unknown dimension is reported as present evidence (A18)

**Status (AG-04R):** repaired behind flag `match_consumer_knownness_missing_evidence_enabled` (default off): `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py::test_r2_flag_on_an_unknown_dimension_is_missing_evidence_not_a_contribution`.

- **Counterexample.** Test `test_gap_1_unknown_utility_is_reported_as_present_evidence`.
  The pack is served with the A09 variant: the context step is optional, there is
  no `correct_context` gate and arbitration is off. Two offers are sent. The one
  with `cost` absent is emitted as follows:
  - `dimension_known.expected_utility` is `false`.
  - `absent_sources` and `missing_evidence` are both `[]`.
  - `feature_contributions` is `[{"feature_id": "expected_utility", "contribution": 0.0, "evidence_refs": []}]`.
  - `score` is `0.0`, `eligible` is `true` and `rank` is `2`.

  The engine knows the value is unknown, yet the consumer fields report a known
  contribution of zero.
- **Cause.**
  - `engine/scoring/assembler.py:436-450` (`_absent_source_case_resolved`)
    reports only candidate-owned sources. The `customcypher` utility reads `ctx`,
    so `absent_sources` is `[]`.
  - The score clause clamps the null to `0.0`.
  - `engine/handlers.py:902-915` builds `missing_evidence` from `absent_sources`
    alone and never reads `dimension_known`.
- **Reach.** The shipped fixture's hard arbitration rejects an unknown utility,
  so this row never reaches a caller through the fixture as committed (test
  `test_gap_1_shipped_fixture_keeps_unknown_utility_out_of_the_response`).
  Any pack with soft or no arbitration over a non-candidate-owned dimension
  hits the gap.
- **Owner.** Engine (`engine/handlers.py` consumer fields).
- **Smallest justified change.** In `_attach_match_consumer_fields`, treat
  `dimension_known[name] is False` as missing: the dimension gets no
  contribution and is listed in `missing_evidence`.
- **Affected row.** A18.

## GAP-2 — evidence references are never emitted (A18)

**Status (AG-04R):** repaired behind flag `match_consumer_evidence_refs_enabled` (default off): `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py::test_r8_flag_on_valid_invalid_and_missing_references`.

- **Counterexample.** Test `test_gap_2_evidence_refs_are_never_emitted_although_the_catalog_requires_evidence`.
  The pack's `feature_catalog` declares `expected_utility` with
  `evidence_required: true`, yet the emitted `feature_contributions[0].evidence_refs`
  is `[]`.
- **Cause.** `engine/handlers.py:913` writes the literal `[]`. No spec field or
  graph property exists from which an evidence ref could be read.
- **Owner.** Engine and contract (a declared evidence-ref source per feature).
- **Smallest justified change.** A pack-declared evidence-ref property for each
  catalog feature, lifted into `evidence_refs` and validated against
  `ENTITY_REF_PATTERN` (`engine/models/payloads.py:72`).
- **Affected row.** A18. The row is blocked for evidence refs.

## GAP-3 — rejection reasons are never emitted (A18)

**Status (AG-04R):** repaired behind flag `match_gate_exclusion_diagnostics_enabled` (default off): `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py::test_r3_flag_on_reports_gate_excluded_decoys_after_unchanged_ranked_rows`.

- **Counterexample.** Test `test_gap_3_excluded_candidates_carry_no_rejection_reason`.
  Four actions are sent in `ctx-1`: one eligible, one unavailable, one with
  unconfirmed terms, and one for `acc-2`.
  - The response holds only the eligible row, and that row's `failed_gates` is `[]`.
  - No excluded action id appears anywhere in the response.
  - `total_candidates` is `1`.
- **Cause.** The gates compile into the match `WHERE`, so a failing candidate is
  never returned. `engine/handlers.py:899` defaults `failed_gates` to `[]`, and
  the RETURN (`engine/handlers.py:1296`) carries no gate outcome.
- **Owner.** Engine.
- **Smallest justified change.** An opt-in diagnostic projection that returns
  excluded candidates with the failed gate ids as `FailedGate` (`gate_id`,
  `reason`). It must be kept out of ranking and `top_n`.
- **Affected row.** A18. The row is blocked for rejection reasons.

## GAP-4 — no request correlation, durable decision identity or evaluation coordinates (A19, A20)

**Status (AG-04R):** not repaired; excluded from AG-04R (recommended disposition: a consumer follow-up at the response-contract owner).

- **Counterexample.** Test `test_a20_contract_request_lowers_to_facts_direction_and_top_n_only`.
  - The admitted `MatchRequest`'s `query_id`, `query_entity_ref`,
    `evidence_summary`, `governed_filters`, `projection_version`, `policy_ref` and
    `field_dictionary_version` appear neither in the bound Cypher and parameters
    nor in the response.
  - Two identical requests return different `query_id`s (`q_<12 hex>`).
  - The response has no `contract_version`, `domain_spec_version`,
    `model_version`, `projection_version` or `domain`.
  - The draft `MatchResponse` (`engine/models/payloads.py:353`) and
    `MatchCandidate` (`:309`) refuse the emitted envelope and row.

  In `test_a18_score_scale_and_contribution_reflect_the_declared_utility`,
  `scoring_meta.weights_used` is `{}` while the compiled query applies
  `(1.0 * expected_utility)`. That field echoes request overrides
  (`engine/handlers.py:1505`), not the effective weights.
- **Cause.**
  - Lowering keeps only facts, direction and `top_n`
    (`engine/handlers.py:1105`).
  - The response id is minted per call (`engine/handlers.py:1615`).
  - No spec hash, version, flag set or effective-weight map is emitted.
- **Consequence.** Response correlation exists only within one call. No durable
  decision identity is emitted. Reproduction depends on a caller-side record:
  A19 shows that one is sufficient (the record is built in the harness), but
  CEG does not emit it.
- **Owner.** Engine and contract. `MatchResponse` is a draft and is not emitted.
  Emitting it is a contract decision, not a lane edit.
- **Smallest justified change.**
  - Echo the admitted request `query_id`.
  - Emit `domain_spec_version` plus the served spec digest and the effective
    weights in `scoring_meta`.
  - Leave the durable decision id to the consumer's decision record.
- **Affected rows.** A19 (CEG emits none of these coordinates; a caller-side
  record works) and A20.

## GAP-5 — `contribution` is the unweighted dimension value (A18)

**Status (AG-04R):** repaired behind flag `match_consumer_weighted_contribution_enabled` (default off): `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py::test_r4_flag_on_contribution_is_weighted_and_sums_to_the_score`.

Found by the auditor. Recorded at the CTO's direction (`CTO REMEDIATE 651`).

- **Counterexample.** Test
  `tests/integration/action_graph/test_audit_ag04_contribution.py::test_audit_contribution_is_the_unweighted_dimension_value`
  sends a request with weight override `w_utility: 0.5` against one offer:
  - `dimension_scores.expected_utility` is `0.525`;
  - `score` is `0.2625`, the weight applied;
  - `feature_contributions[0].contribution` is `0.525`, the raw dimension, not
    `weight × dimension`.

  A consumer that reads `contribution` as the feature's share of `score`, as the
  draft `FeatureContribution` (`engine/models/payloads.py`) suggests, is misled
  whenever the effective weight is not 1.0. The lane's A18 witness ran only at
  the declared weight `1.0`, where the two readings coincide.
- **Cause.** `engine/handlers.py:913` copies the projected dimension value
  (`dimension_scores[name]`) into `contribution`. No effective weight is
  applied to it, and none is emitted beside it (GAP-4: `weights_used` echoes
  request overrides only).
- **Owner.** Engine (`engine/handlers.py` consumer fields) and contract (what
  `FeatureContribution.contribution` means).
- **Smallest justified change.** Either emit `contribution = effective weight ×
  dimension value` with the effective weight beside it, or rename or document
  the field as the unweighted dimension value. Whether to weight it in the
  engine is decided with the other gaps (AG-04R). This lane changes no
  behaviour.
- **Affected row.** A18.
