<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, evidence, ag-04r]
owner: engine-team
status: active
/L9_META -->

# AG-04R — evidence

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `84bd422d45d01b86fc92034ccacf92307a766346` (AG-SLICE-1 #649, AG-04 #651, SYNTH-LP #652) |
| Spec | `tests/fixtures/action_graph/action-proof/spec.yaml` unchanged, sha256 `f81e7b35cb6eb313cb35946e21cbf423243035a1d5549b3484156ad9f8cb31dd`. GAP-2 is shown on an in-memory variant (`_evidence_property_declared`) |
| Neo4j / driver | `Neo4j Kernel 5.18.1 enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tenants | `action-proof`, `action-proof-b` |
| Test files | **T** = `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py`; **U** = `tests/unit/test_ag04r_consumer_fields.py` |

## Flags (all `bool`, default `False`, documented in `docs/FEATURE_GATES.md`)

| Gap | Flag | Behaviour on |
|---|---|---|
| GAP-1 | `match_consumer_knownness_missing_evidence_enabled` | A dimension with `dimension_known: false` gets no contribution and is listed in `missing_evidence` |
| GAP-2 | `match_consumer_evidence_refs_enabled` | `evidence_refs` come from the candidate property named by `FeatureCatalogEntry.evidence_ref_property` and must match `ENTITY_REF_PATTERN`. A missing or invalid reference is never emitted; if the feature has `evidence_required`, it goes to `missing_evidence` |
| GAP-3 | `match_gate_exclusion_diagnostics_enabled` (+ `match_gate_exclusion_diagnostics_limit`, default 20, range 1–1000) | Gate-excluded candidates are appended after the ranked rows with `eligible: false`, `rank: null`, `score: null` and `FailedGate` entries |
| GAP-5 | `match_consumer_weighted_contribution_enabled` | `contribution` = effective weight × dimension value, scaled by one factor when the score was changed as a whole (clamp, soft penalty, normalization), so contributions sum to `score` |

## Acceptance

- **R1 — demonstrated.**
  - T `test_r1_flags_off_rows_are_byte_identical_to_the_base_revision`: with every flag off, three requests on the AG-SLICE-1 fixture (default, `w_utility: 0.5`, `top_n: 2`) produce canonical rows equal to `tests/integration/action_graph/golden/ag04r_flags_off_rows.json`. That file was recorded by running the same scenario against the base engine (`84bd422d`).
  - The AG-04 A21 targeted suites plus the lane suites: 464 of 465 pass. The one failure is the known environment defect `tests/integration/test_match_handler.py::test_plasticos_source_identity_is_selectable_only_for_a_partner` (the Odoo sibling checkout is absent; `L9_ODOO_CONSUMER` is unset). It does not depend on this lane.
- **R2 (GAP-1) — demonstrated.**
  - Flag on: T `test_r2_flag_on_an_unknown_dimension_is_missing_evidence_not_a_contribution`. The unknown-utility row has no contribution entry and `missing_evidence: ["expected_utility"]`; the known row is unchanged and ranking is untouched.
  - Flag off: T `test_r2_flag_off_keeps_the_gap_1_characterization` and AG-04 `test_gap_1_*` still hold.
- **R3 (GAP-3) — demonstrated.**
  - T `test_r3_flag_on_reports_gate_excluded_decoys_after_unchanged_ranked_rows` uses decoys scoring above every kept action:
    - unavailable (score 1.0): fails `available`;
    - other account: fails `correct_target` and `target_property`;
    - unconfirmed terms: fails `terms_eligibility`.

    Each is reported after the ranked rows with exactly its failed gates and reasons. The ranked rows are JSON-identical to the flag-off response, and `total_candidates` is unchanged. A candidate removed only by the knownness arbitration is not reported as a gate failure.
  - T `test_r3_top_n_and_the_diagnostic_limit_bound_each_list_separately`: `top_n: 1` keeps one ranked row, and the limit of 2 caps the excluded rows, which are ordered by id.
  - T `test_r3_every_emitted_row_validates_as_match_candidate`: with namespaced ids and every flag on, the contract fields of every row (ranked and excluded) validate as `MatchCandidate`, `eligible_rank_rule` included.
  - T `test_r3_excluded_rows_carry_identity_only_and_never_repeat_a_ranked_candidate` (review): an excluded row carries only the candidate's id, so no account, context, parameter or status of a filtered-out record reaches the caller. A ranked candidate that a racing diagnostic also reports appears once, as its ranked row. The diagnostic query is recorded in the witness evidence for replay.
  - T `test_r3_the_diagnostic_limit_never_overwrites_a_request_parameter` (review): a request value named `gate_exclusion_limit` is bound unchanged, and the LIMIT uses `gate_exclusion_limit_1`.
  - Flag off: AG-04 `test_gap_3_excluded_candidates_carry_no_rejection_reason` still holds.
- **R4 (GAP-5) — demonstrated.**
  - T `test_r4_flag_on_contribution_is_weighted_and_sums_to_the_score`: at weights 0.5, 0.8 and 1.0, contributions sum to `score`. The auditor's 0.5 case gives 0.2625, while `dimension_scores` keeps 0.525.
  - T `test_r4_flag_on_contributions_follow_a_soft_arbitration_penalty`: a soft penalty scales the contribution with the score (review finding).
  - T `test_r4_flags_on_together_known_contributions_still_sum_to_the_score`: GAP-1 and GAP-5 hold together.
  - U `test_gap_5_contributions_reconcile_to_the_returned_score[*]` (incl. a lone zero score promoted by normalization) and `test_gap_5_an_unknown_dimension_share_is_never_moved_onto_known_features` (review): adjustment is measured against the weighted sum over every projected dimension, so an unknown dimension's substituted value is never attributed to known features.
  - Flag off: `test_audit_ag04_contribution.py` behaviour is unchanged.
- **R5 — demonstrated.** U `test_r5_flag_is_a_bool_that_defaults_off[*]`, `test_r5_flag_is_documented_in_feature_gates[*]`, `test_r3_the_exclusion_diagnostic_is_bounded_by_a_small_default`; `tests/contracts/test_contracts.py::TestContract21FeatureFlagDiscipline`.
- **R6 — demonstrated.** The AG-04 `GAPS.md`, `CONSUMER-MAP.md` and `EVIDENCE.md` carry `Status (AG-04R)` lines mapping each repaired gap to its flag and test id. GAP-4 is marked excluded.
- **R7 —** `make validate` and `make check` pass at the lane head. Targeted tests are named above and in the PR body; nothing is skipped, xfailed or weakened.
- **R8 (GAP-2) — demonstrated on the in-memory variant.**
  - T `test_r8_flag_on_valid_invalid_and_missing_references`:
    - `evidence:uplift-model-7` is emitted;
    - `uplift model 7` (invalid) is not emitted;
    - a missing reference is not emitted.

    Both unsupported rows list `expected_utility` in `missing_evidence`, and ranking is untouched.
  - T `test_r8_flag_off_or_property_absent_keeps_empty_references`.
  - U `test_r8_existing_packs_admit_unchanged[*]`: every committed pack under `tests/fixtures/**` admits with `evidence_ref_property` `None`.
  - U `test_gap_2_*`: the validation rules.

## A18 restated (flags on)

A18 needs score, knownness and missing evidence to reflect their actual source, and evidence refs and rejection reasons to come from emitted data. **With the four AG-04R flags on**, each part is demonstrated on a real graph:
- knownness drives `missing_evidence` (R2);
- contributions are weighted and reconcile to `score` (R4);
- evidence refs come from a declared, validated candidate property (R8);
- gate rejections are emitted as `FailedGate` on ineligible rows (R3).

No empty list is asserted as proof: every `[]` assertion is either a pinned flag-off characterization or the required absence of an invalid reference.

**With the flags off (shipped defaults)** the AG-04 dispositions stand unchanged (R1). The final A18 disposition across the combined revision is the CTO's.

## DomainSpec schema contract (GAP-2)

| | Before | After |
|---|---|---|
| `DOMAIN_SPEC_SCHEMA_VERSION` | `1.4.0` | `1.5.0` (minor: one new optional field, every valid spec still validates) |
| `docs/contracts/data/models/domain-spec.schema.json` sha256 | `9205595c56ef6787f30bd55fca56f6cfe077a6f300a3b166fe372823745f7b96` | `c02b82ac446f9ba4e3694fdc94020cd558f34d08634ce5f476ed03ffdce590d6` |

The artifact is generated by `tools/export_domain_spec_schema.py` and its only change is
`FeatureCatalogEntry.evidence_ref_property` plus the version in `$id`.
`tests/contracts/test_domain_spec_schema_export.py` passes, and the whole contract
suite (`tests/contracts`, 388 tests) has 0 failures.

**Downstream re-pin (hand-off for the CTO, not done here):** a consumer that pins the
DomainSpec schema to `1.4.0` by version and sha256 must re-pin to `1.5.0` /
`c02b82ac…90d6`. That includes the semantic compiler, the consumer named in
`engine/config/domain_spec_schema_version.py`. No other repository is edited by this
lane.

The committed action-proof fixture stays byte-identical (`f81e7b35…31dd`), per the CTO's
option (b).

## Not in scope

GAP-4 (request correlation, durable decision identity, evaluation coordinates) is excluded. The recommended disposition is a consumer follow-up at the response-contract owner.
