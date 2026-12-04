<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, evidence, m2-l5b, conflict-carrier]
owner: engine-team
status: active
/L9_META -->

# M2-L5B — evidence (conflict carrier v1, CEG side, M2-P04 gap 2)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P04 gap 2](../../CENSUS.md). Input:
[M2-L5A EVIDENCE.md, "Conflict carrier"](../M2-L5A/EVIDENCE.md).

## Authority

- **Contract.** Conflict carrier **contract v1**: CEG v0 plus EIE's three amendments. The CEG side
  is accepted by the CEG CTO and the CEG implementation is verified by the evidence below. Joint
  CEG/EIE contract admission is **pending authoritative confirmation (operator D10 = B,
  2026-12-04)**. The contract text is quoted in [SPEC.md](SPEC.md) "Contract v1"; this lane
  implements it and does not restate or extend it.
- **Rulings.**
  - **EIE D16: never ruled** (operator D10 = B, 2026-12-04). The earlier entry here, "EIE D16 = A
    (2026-12-04): admits contract v1 on the EIE side", had no decision record and is withdrawn. See
    [DECISION-RECONCILIATION-D15-D19.md](../../DECISION-RECONCILIATION-D15-D19.md).
  - **Operator D5 = JOINT**: the carrier is a joint EIE/CEG contract. D1 = GO, and campaign
    CEG-M2B-EVIDENCE-INTEGRITY schedules this lane (operator 2026-12-04).
- **What this evidence attests.** Only the observations below, on the subject and coordinates named
  here (L9-EVIDENCE-001). It grants no admission and no activation.

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `90a4ba5c` (M2-CLOSE) |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` as committed (r9), unchanged |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_conflict/test_conflict_real_graph.py` (5); **U** = `tests/unit/test_m2_p04_conflict_marker.py` (58) |
| Tests first | I and U committed at `dcb3f35`, before any engine change. Every test failed there because neither flag nor `_attach_conflicting_evidence` existed. This covers L5B-1 and L5B-3 (I `test_l5b1_…`, `test_l5b3_…`). The main digests in U were computed from the `90a4ba5c` code before the change. |

## Change (flags default **False**)

| File | Change |
|---|---|
| `engine/config/settings.py` | `sync_conflict_marker_enabled`, `match_consumer_conflicting_evidence_enabled`; validator `_validate_conflict_marker` (store flag requires precedence and the writer-scoped line contract; projection flag requires `match_consumer_contract_enabled`) |
| `engine/sync/row_contract.py` | marker constants and validation (`marker_valid`, `marker_conflict_valid`, `stored_conflict`); `SyncRowContract.marked`, `_marker_refusal` (in `_row_refusal`, before withdrawal), `marker_projection` (`row.marker`); a marker key is neither an undeclared drop nor a captured `xenr_` extension |
| `engine/sync/generator.py` | `_marker_clause`: in the writer-scoped statement's guarded unit, each marked field's `F_state` / `F_conflict` is written from `row.marker` only for an enriched row strictly above the stored enriched version |
| `engine/handlers.py` | `_attach_conflicting_evidence` (new helper) and one call in `handle_match` after the consumer fields, under both flags. No existing signature changed. |
| `docs/FEATURE_GATES.md` | one section, "Conflict carrier v1" |

`engine/config/schema.py` is unchanged: no DomainSpec schema change. Scoring, gates, `chassis/**` and
packs are unchanged. The sync ack schema is unchanged: refusals use the existing `rows` entries, and
a lower version uses the existing `stale_sync_version`.

## Acceptance → tests

| Criterion | Test | Result |
|---|---|---|
| L5B-1 | I `test_l5b1_an_enriched_conflicting_marker_is_stored_projected_and_contested` | `st-enriched` stores `max_load` 800 (`enriched`) with `max_load_state: conflicting` and `max_load_conflict`, the candidates as sent. Its row lists `conflicting_evidence [{field: max_load, state, candidates, evidence_ref}]`, and `load_headroom` carries `contested: true`. The unmarked twin carries `[]` and `contested: false`. With the projection flag off, the candidates, scores and order are identical and equal to the independent oracle (`0.5·log 801/log 1001`, `0.5·log 301/log 1001`). Every other byte of every row is the flag-off row. |
| L5B-2 | I `test_l5b2_a_marker_on_an_observed_field_never_changes_its_value_or_provenance` | `st-conflict`: observed 300, contradicted by an enriched 800 marked conflicting. It stays 300 / `observed`, and the marker is stored as an annotation. A later observed write (310) changes the value, keeps it observed and leaves the marker. |
| P04-(2) flip | same test | Under the flags, `st-conflict`'s row differs from its uncontested twin `st-plain` (identity and rank aside): `conflicting_evidence` names `max_load`, and `load_headroom` is `contested`. The flag-off characterization `tests/integration/m2_knownness/test_knownness_real_graph.py::test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row` is unchanged and passes. |
| L5B-3 | I `test_l5b3_only_a_strictly_newer_enriched_row_resets_the_marker`; U `test_the_sync_statement_writes_the_marker_only_for_a_strictly_newer_enriched_row` | An equal enriched version without `F_state` leaves the marker (no-op, not stale). A lower one is acked `stale` / `stale_sync_version`, with nothing written. A strictly greater one without `F_state` removes `F_state` and `F_conflict` (known); the row then lists no conflict and `contested: false`. |
| L5B-4 | I `test_l5b4_unknown_is_missing_evidence_and_neither_clears_nor_is_cleared_by_observed_data` | `st-unknown`: observed 300 plus an enriched `unknown`. The 300 stays observed, and `missing_evidence` contains `{field: max_load, reason: unknown_by_source}`. A later observed write (320) leaves `unknown` stored and listed. |
| L5B-5 | U `test_a_marker_on_a_field_that_is_not_provenance_governed_is_refused[row0..4]`, U `test_a_malformed_marker_is_refused_invalid[row0..24]`, U `test_a_marker_on_an_observed_row_is_refused_invalid`, U `test_a_marker_on_a_declared_pii_field_is_refused[marker0,marker1]`; I `test_l5b5_a_refused_marker_row_writes_nothing_and_is_named_in_the_ack` | Each code is tested: `conflict_marker_field_not_governed`, `conflict_marker_invalid` (each clause of the contract) and `conflict_marker_pii_field`. On the real write path a refused row writes nothing, and the ack names it. U `test_a_well_formed_marker_on_a_governed_field_is_admitted[row0..9]` pins the boundaries that are admitted (2 and 8 candidates, 256 characters, confidence 0 and 1, explicit and null `known`). |
| L5B-6 | U `test_with_both_flags_off_every_touched_statement_projection_and_admission_is_mains`, U `test_the_store_flag_changes_exactly_what_it_governs`; the suites below | Flags off: the writer-scoped sync Cypher, the marker row's projection and its admission, each with extension capture off and on, hash to `main`'s digests. The store flag moves exactly those it governs; the projection flag moves no sync digest. Match rows gain keys only under the projection flag (I L5B-1). |
| L5B-7 | this file | |
| L5B-8 | `make validate`, `make check` | Both pass at the lane head (PR body). |

## Existing tests (L5B-6)

All pass unchanged: 781 passed, 0 failed, 0 skipped, together with I and U, on the real Neo4j above:
- M2-L5A:
  - `tests/integration/m2_knownness/test_knownness_real_graph.py` (3)
  - `tests/unit/test_m2_p04_knownness.py`
  - `tests/unit/test_audit_m2_l5a_knownness.py`
- M2-L3:
  - `tests/integration/m2_retraction/` (every file)
  - `tests/unit/test_m2_p02_retraction.py`
- M2-L1:
  - `tests/integration/m2_first_proof/`
  - `tests/unit/test_m2_synthneutral_r9.py`
- sync and provenance, unit:
  - `test_sync.py`, `test_sync_generator.py`, `test_sync_projection.py`
  - `test_sync_provenance.py`, `test_sync_version_guard.py`, `test_sync_writer_scoped_delete.py`
  - `test_typed_sync_contract.py`, `test_relationship_sync.py`, `test_extension_capture.py`
  - `test_line_provenance_boot_check.py`, `test_line_provenance_cross_writer_delete.py`
  - `test_observed_association_provenance.py`, `test_plasticos_two_writer_pack.py`
- sync and provenance, integration:
  - `test_two_writer_lines.py`, `test_extension_capture.py`, `test_line_provenance_cross_writer_delete.py`
  - `test_sync_handler.py`, `test_sync_provenance_precedence.py`, `test_sync_version_guard.py`
  - `test_typed_sync_contract.py`
- consumer contract and match:
  - `tests/unit/test_ag04r_consumer_fields.py`
  - `tests/integration/action_graph/` (every file)
  - `tests/integration/test_dimension_knownness_real_graph.py`
  - `tests/integration/test_null_semantics.py`
  - `tests/integration/test_temporal_sync_match.py`
- other:
  - `tests/contracts/test_contracts.py` (flag discipline included)
  - `tests/test_handlers.py`

Nothing is skipped, xfailed or weakened, and no default changed. Full suite NOT RUN locally (CI's).

## Lane decisions (recorded for review)

- **Stored form.** `F_conflict` is stored as canonical JSON (sorted keys, `{candidates, evidence_ref}`),
  because a Neo4j property cannot hold a map. `F_state` is a string, and `known` is stored as
  absence: the reset removes both properties.
- **Observed row with a marker.** It is refused `conflict_marker_invalid`. Contract v1 names the
  enriched writer only, and no new code was added for it.
- **Precedence of refusals.** PII is checked before governance, so a marker on a PII field is
  refused `conflict_marker_pii_field` whether or not the field is governed.
- **Key recognition.** Under the store flag, an undeclared `*_state` / `*_conflict` key that does not
  start with `xenr_` is a marker key. On a non-governed base it is refused rather than dropped.
  A field whose `F_state` or `F_conflict` name the pack declares carries no marker.
- **Field order in the match row.**
  - `conflicting_evidence` and the `unknown_by_source` entries follow field-name order.
  - The `unknown_by_source` entries are maps `{field, reason}` appended after the existing
    dimension names in `missing_evidence`, as the spec words it. A consumer reading
    `missing_evidence` must accept both entry shapes under the flag.
- **`contested`.** It is present on every contribution under the projection flag. It is `true`
  when the dimension's compiled score reads a conflicting candidate property; `null` when a conflict
  exists but the reads cannot be resolved (`customcypher`, an indirect read); `false` otherwise.
- **Projection flag.** It requires `match_consumer_contract_enabled`, and start-up refuses
  otherwise, because the rows it annotates exist only under that contract.

## Review of #664 (Codex, three P2 findings, all fixed at the second head)

| Finding | Fix | Test (U) |
|---|---|---|
| The match side read a pack-declared `F_state` (and a PII field's) as a marker | one rule for both sides, `row_contract.conflict_marker_fields`, used by `SyncRowContract.marked` and `_attach_conflicting_evidence` | `test_a_pack_declared_state_property_keeps_its_meaning_on_both_sides`, `test_a_pii_field_is_never_read_back_as_a_marker` |
| A governed field name of 56–64 characters raised `Invalid property key` in the sync statement under the store flag | `generator._marker_store_key`: `sanitize_label` bounds the base name, and the suffix is a literal, as for `_key` | `test_a_maximum_length_governed_field_compiles_its_marker_write` |
| `contested` checked only `candidateprop` / `candidateprop_lon`, so `community_bridge` metadata inputs and compiler defaults were missed | `handlers._dimension_candidate_reads`: the `candidate.<property>` references of each dimension's compiled score, from a fresh `ScoringAssembler` (scoring unchanged); unresolvable reads give `null`, never `false` | `test_contested_follows_the_properties_the_compiled_dimension_reads` |

## Not claimed

- **EIE emission.** EIE sending `F_state` / `F_conflict`, deciding when a field is conflicting or
  unknown, and choosing candidates are EIE's. Nothing here reads or runs EIE.
- **The rail.** Gate transport of these rows, and any rail run, are the rail's. No rail run was
  made in this lane.
- **Scoring.** No scoring change: a contested contribution is reported, not discounted (M2 scope).
- **Health.** No health or readiness change.
- **Diagnostics.** Rows appended by the gate-exclusion diagnostic carry no conflict annotation.
- **Scope of storage.** Markers are stored only on targets under the two-writer line contract (a node
  that declares `line_provenance`), and only for top-level node fields: no marker on childsync
  line items or edges.
- **Contradictions.** An enriched row sending both a value for `F` and `F_state: unknown` is not
  refused (contract v1 has no such clause); precedence decides the value as before.
- **Activation.** Both flags are off by default. Turning them on is the operator's decision.

## Rail hand-off (for EIE's lane)

1. **Flags** on the rail's `graph` service, besides the two-writer set M2-L1 lists
   (`sync_provenance_precedence_enabled`, `sync_declared_projection_enabled`,
   `sync_writer_scoped_line_delete_enabled`, `sync_writer_node_provenance`):
   - `sync_conflict_marker_enabled: true`;
   - `match_consumer_contract_enabled: true` and `match_consumer_conflicting_evidence_enabled: true`
     to see the projection.
2. **EIE sends** a node sync row as the enrichment writer:
   - `line_provenance: "enriched"`;
   - a `sync_version` above its last one;
   - for each contested governed field `F`, `F_state: "conflicting"` and
     `F_conflict: {candidates: [2..8 × {value, source, confidence}], evidence_ref}`;
   - for each undetermined field, `F_state: "unknown"`.
   A later row without `F_state` (strictly newer) clears the marker.
3. **CEG answers** in the existing `l9.ceg.sync-ack/v1`:
   - a refused row has `outcome: refused` and one of the three `conflict_marker_*` reasons;
   - a lower version has `outcome: stale` and `stale_sync_version`.
4. **Observable on a match:**
   - `conflicting_evidence` on the contested candidate;
   - `contested: true` on the contribution that reads `F`;
   - `{field: F, reason: unknown_by_source}` in `missing_evidence` for an unknown field;
   - candidates, scores and order unchanged.
