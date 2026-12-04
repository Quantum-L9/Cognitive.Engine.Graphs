<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l3, retraction]
owner: engine-team
status: active
/L9_META -->

# M2-L3 — evidence (joint retraction contract v1, CEG side; M2-P02 F8/F9)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P02](../../CENSUS.md). Contract: retraction wire form
v1, admitted by both owners:
- the CEG CTO accepted v1;
- the EIE operator ruled EIE D15 "Option A (accept the amended contract)" on 2026-12-03 at 18:51 EST;
- operator decisions D1 (GO) and D3 = JOINT.

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `e1504b9` |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` as committed, unchanged (M2-L1's harness, imported) |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_retraction/test_retraction_real_graph.py` (4); **U** = `tests/unit/test_m2_p02_retraction.py` (14) |
| Tests first | L3-1 and L3-2, with the spec, were committed at `be79841`, before any engine change. Run there, L3-1 failed (one send, no retraction) and so did L3-2 (`KeyError: 'withdrawals'`, nothing withdrawn). The two no-retraction guards passed on `main` and still pass. |

## F8 / F9 → tests

| Gap | Test | Result |
|---|---|---|
| F9: an accepted finding losing support emits nothing | I `test_p02_accepted_finding_losing_support_emits_one_retraction_under_the_flag` (L3-1) | See the list after this table. |
| F9 guards | I `test_p02_a_never_accepted_finding_is_never_retracted`; I `test_p02_no_retraction_when_the_field_is_now_held_by_an_observed_value`; U `test_a_supported_echoed_observed_or_never_accepted_finding_is_not_retracted` | A finding never accepted, one still supported (found again or echoed), and one whose field the system of record now holds are never retracted. |
| F9 reasons | U `test_a_finding_whose_rule_finds_nothing_is_retracted_as_premise_superseded`; U `test_a_rule_no_longer_run_or_changed_retracts_as_rule_revision_changed` | `premise_superseded` and `rule_revision_changed`. |
| F8: the written-back inferred value stays | I `test_p02_enriched_withdrawal_removes_only_the_enriched_value_and_ranking_follows` (L3-2) | See the list after this table. |
| F8 admission | U `test_the_admission_refuses_a_withdrawal_it_cannot_apply[...]` (4); U `test_the_ack_carries_withdrawals_only_when_the_write_returns_them` | A non-governed or malformed list refuses the row `withdrawal_field_not_governed`. A withdrawal on an observed row refuses it `withdrawal_requires_enriched_row`. A stale row reports no withdrawal. |
| L3-3 | `tests/integration/m2_first_proof/test_first_proof_real_graph.py::test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback` | Passes unchanged at the lane head, with both flags off. |

**L3-1 (Half A, F9).** Retraction flag on, real Neo4j, M2-L1's recording Gate double.
- An accepted `region` West loses its premise: the observed postal code becomes non-US.
- CEG sends exactly one element: `{entity_id, field: region, rule: infer_geography_from_postal_code,
  op: retract, value: null, retracts_key: <the accepted emission's wire key>, reason: premise_superseded,
  confidence: 1.0, provenance: inference}`. It goes under a new chained key.
- The obligation decides `retract`. EIE's intake accepts it, and only then are `accepted_key` and
  `accepted_findings_digest` cleared.
- `retry_pending`, an identical resync and a resync at a higher version send nothing more.

**L3-2 (Half B, F8).** Withdrawal flag on.
- An enriched `region` West is withdrawn: it is removed, the ack lists it under `withdrawals.withdrawn`,
  and the ranking reverts to the independently computed order (light loses its 0.25 gain).
- An observed `region` listed for withdrawal is untouched. It is reported
  `withdrawal_not_applicable_observed`.
- A lower `sync_version` is refused `stale_sync_version`, with the graph byte for byte as before.
- `withdrawn_fields: ["station_id"]` refuses the row `withdrawal_field_not_governed`.
- The observed `max_load` and `title` never change.

## Flags off (L3-4)

- **Byte identity, pinned to `main`.** U `test_with_both_flags_off_every_touched_statement_is_mains`
  compares sha256 digests with the ones `main` (`e1504b9`) produces from its own tree's code
  (extracted with `git archive`) for the same inputs. The inputs:
  - `record_evaluations`, with ordering off and on;
  - `record_delivery` and its ordered form;
  - the writer-scoped sync statement of synthneutral's `stations` endpoint;
  - a withdrawal row's projection (the key is dropped as undeclared, as on `main`);
  - an assert element through `build_inference_outputs`.

  All seven are equal.
- **Not a tautology.** U `test_each_flag_changes_what_it_governs` shows each flag moves exactly
  its own statements.
- **Start-up.** U `test_withdrawal_without_the_two_writer_contract_refuses_start_up`: `Settings`
  refuses `sync_enriched_withdrawal_enabled` without `sync_provenance_precedence_enabled`, and
  without `sync_writer_scoped_line_delete_enabled` (lane decision: the withdrawal is judged by the
  two-writer provenance and written by its statement).
- **Existing suites** pass unchanged: 463 unit and 131 integration tests, including I and U.
  - unit:
    - sync: `tests/unit/test_sync.py`, `test_sync_generator.py`, `test_sync_projection.py`,
      `test_sync_provenance.py`, `test_sync_version_guard.py`, `test_sync_writer_scoped_delete.py`,
      `test_typed_sync_contract.py`
    - lines, packs and provenance: `test_buyer_line_identity.py`,
      `test_line_provenance_cross_writer_delete.py`, `test_observed_association_provenance.py`,
      `test_plasticos_two_writer_pack.py`
    - egress: `test_egress_value_normalisation.py`, `test_graph_inference_egress.py`
    - inference and obligation: `test_graph_inference_trigger.py`, `test_graph_inference_handlers.py`,
      `test_obligation_delivery_order.py`, `test_obligation_key_content.py`,
      `test_m2_p05_stage_counters.py`
    - contracts and handlers: `tests/contracts/test_contracts.py`, `tests/test_handlers.py`
  - integration:
    - sync, versions and lines: `test_a2_confidence_stale.py`, `test_extension_capture.py`,
      `test_line_provenance_cross_writer_delete.py`, `test_line_takeover_witness.py`,
      `test_sync_handler.py`, `test_sync_provenance_precedence.py`, `test_sync_version_guard.py`,
      `test_two_writer_lines.py`, `test_typed_sync_contract.py`
    - inference and obligation: `test_inference_resync_identity.py`,
      `test_obligation_delivery_order.py`, `test_obligation_key_content.py`
    - M2 lanes: `m2_first_proof/`, `m2_echo/`
  - The one exception is below.

## Open: stage counters (L3-5 / L3-x) — CTO-QUESTION pending

- **The conflict.** Half A adds a `retract` decision to the trigger. `INFERENCE_STAGE_KEYS["decisions"]`
  gains `retract`, as `tests/unit/test_m2_p05_stage_counters.py::test_the_decision_keys_are_exactly_the_trigger_decisions`
  requires. Two M2-L6 tests, outside this lane's paths, pin the old seven-key snapshot:
  - `tests/integration/m2_stage_observation/test_stage_counters_real_graph.py::test_p05_each_obligation_transition_is_counted_by_stage`
    now fails on the extra `retract: 0`;
  - the unit file's exact-snapshot assertions would fail the same way once L3-x adds a group.
- **Not done here.** L3-x itself (graph-application `synced` / `stale` / `withdrawn` /
  `withdrawal_not_applicable_observed`) changes the same snapshot, so it waits for the same answer.
- **Proposed.** Widen the write paths to those two M2-L6 test files, so their pinned keys follow
  `INFERENCE_STAGE_KEYS`.

## L3-8: obligation sweep index (follow-up from the M2-L7 audit on #659)

- **The index.** `init_schema` (`engine/handlers.py` `_init_schema`) creates
  `ceg_inference_obligation_sweep`: a RANGE index on `CegInferenceObligation (tenant, status,
  evaluated_at)`, the M2-L7 sweep's predicates.
- **When.** Beside the obligation constraint, so while the graph-read trigger is on. It is
  idempotent (`IF NOT EXISTS`).
- **Accounting.** It is not one of the constraints `init_schema` counts, so the reported count
  and the existing tests that pin it are unchanged. A failure is logged and never fatal, at boot
  included.
- **Inert.** An index changes no statement, response, key or emission, whatever M2-L7's flag says.
- **Witness.** I `tests/integration/m2_retraction/test_obligation_sweep_index.py::test_init_schema_creates_the_obligation_sweep_index_idempotently[trigger-on,trigger-off]`:
  the index exists once after two runs with the trigger on, and is absent with it off.
- **Existing suites.** `tests/unit/test_boot_init_schema.py` and
  `tests/integration/test_boot_init_schema.py` pass unchanged.

## L3-9: TEST_ONLY.json r10

- **The change.** `tests/fixtures/test_only_packs/TEST_ONLY.json` gets synthneutral
  `eie_cartridge.sha256 = 784c509bc07abe6596eac38ffed1cca5dae44d9fc4bc7bbfc3f115aaf3c06e3d`.
- **The note.** The CTO's text, verbatim and newest first: "r10: EIE counterpart of r9 published
  (EIE #536, merge 6911eabc22ad7dcc2bd94983df32886324f5bfa5; mirrors queryschema.region); EIE
  rail N16 M2-FP-1..5a PASS through Gate (runs 20261203T233627Z, 20261203T235734Z)".
- **Not verified here.** CEG does not read EIE, so the digest is the CTO's, not computed in this
  lane.
- **Open (CTO-QUESTION).** `tests/unit/test_m2_synthneutral_r9.py::test_test_only_manifest_records_the_r9_bytes`
  (M2-L1, outside this lane's paths) asserts that `revision_note` starts with `r9:`, so a
  newest-first r10 fails it. Proposed: widen the paths to that one assertion, which would require
  `r10:`.

## Not claimed

- **EIE's half.** EIE emitting `withdrawn_fields`, EIE auto-withdrawing values derived purely from a
  retracted finding, and the rail (Gate transport of either half) are EIE's and the rail's.
- **The rail hand-off for EIE's lane.**
  - EIE accepts an `inference_outputs` element with `op: retract`. It treats `retracts_key` as the
    accepted emission's wire key and withdraws only values derived purely from it.
  - EIE then sends CEG a node sync row with `line_provenance: enriched`, a `sync_version` above its
    last one, and `withdrawn_fields: [<field>]`.
  - The ack's `withdrawals` reports each field `withdrawn` or `not_applicable_observed`.
- **Earlier acceptances.** A finding accepted before the retraction flag was on carries no stored
  outputs, so it is not retracted.
- **Withdrawal scope.** It applies only on targets under the two-writer line contract (a node that
  declares `line_provenance`).
