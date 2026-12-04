<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, census, m2-l0, evidence]
owner: engine-team
status: active
/L9_META -->

# M2 census — CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE (lane M2-L0)

**What this is.** For each exit-evidence row M2-P01 … M2-P08 in
[`docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md`](../../evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md),
where CEG `main` stands today, with the evidence, the gap and the smallest CEG-only lane
that would close the CEG part. Lane spec: [lanes/M2-L0/SPEC.md](lanes/M2-L0/SPEC.md).

**Lane base.** CEG `main` `6e593ce0` (#648). Every `file:line` below is at that revision.
This lane changes no `engine/**` file, so the lines also hold at the lane head.

**Evidence levels.** Each row keeps three levels apart: source inspection (`file:line`),
an existing test that witnesses the behaviour (test id, not re-run in this lane unless
stated), and merged lane evidence or a receipt. A census row is an inspection result,
not a run receipt (L9-EVIDENCE-001, L9-ASSURANCE-001).

**EIE and Gate.** This lane could not read EIE or Gate source: REST access to both
returned 403 in this session. EIE facts below marked **(EIE CTO)** come from the EIE
CTO's answer, read on EIE `main` `0ebdeae` and relayed by the campaign CTO as a
directive. Their EIE `path:line` citations were **not independently read in this lane**;
O = observed in EIE code or contract, I = inferred, as the EIE CTO labelled them.
Anything else about EIE or Gate is UNKNOWN.

**Abbreviations.** H = `engine/handlers.py`, T = `engine/feedback/graph_inference_trigger.py`,
S = `engine/config/settings.py`, G = `engine/sync/generator.py`,
RC = `engine/sync/row_contract.py`, GE = `engine/gate_egress.py`,
FG = `docs/FEATURE_GATES.md`.

## Summary

| Row | Status | One-line reason |
|---|---|---|
| M2-P01 | partially realized | CEG applies new facts, and a fresh match reranks (A11). The graph-read trigger re-evaluates only inference rules on the synced node, is off by default, and has never run on the real rail. The response carries no evaluation coordinates (GAP-4). |
| M2-P02 | partially realized; scalar withdrawal **blocked** on a cross-owner contract | Contradiction is realizable today: observed beats enriched under precedence, a higher `sync_version` supersedes, and an ungoverned value can be overwritten or nulled. Withdrawing a governed enriched value has no wire form. An accepted inference finding is never retracted. |
| M2-P03 | partially realized | CEG's own emissions are idempotent and echo-suppressed by value. CEG's ingress cannot see EIE's sync key. EIE's derived-from-graph values arrive labelled `enriched`. |
| M2-P04 | partially realized | Known-zero vs unknown is distinguishable via `dimension_known` / `absent_sources`, but only with the knownness flag on (default off) is it faithful in `missing_evidence`. The match path has no conflict or negative-evidence state. |
| M2-P05 | partially realized | Graph application and obligation states are observable. Intake acknowledgement is the only downstream state: no consumption, no result persistence, no metrics. |
| M2-P06 | partially realized (a); absent (b), (c) | An evaluation lost before recording is recovered by any later sync of the same entity (an identical replay is enough), never without one. A recorded but undelivered obligation needs a *changed* sync or an admin retry. CEG has no notion of consumption or result persistence. Nothing resumes pending obligations after a restart. |
| M2-P07 | blocked (EIE-owned) | Acquisition budget and stopping are EIE's. CEG retired its controller and dispatches nothing. The CEG-side duty is not to report a stop as convergence, and today CEG emits no convergence claim. |
| M2-P08 | partially realized | Tenant-negative refusal is witnessed across match, sync, trigger, health, score and admin. Reproducibility works only through a caller-side record (A19); CEG emits no spec digest, flags or effective weights (GAP-4). No calibrated or learned improvement is claimed. |

No row is marked satisfied. A row is satisfied only on executable evidence of the whole
observation, and none has that today.

**Campaign closed (M2-CLOSE, operator decision D6 = C, 2026-12-04).** Each row below opens with its
final status line. What merged, what is claimed and what stays open, each item with its owner and next step:
[CLOSE.md](CLOSE.md).

## Flags that bound every row

| Flag | Default | Where |
|---|---|---|
| `graph_inference_feedback_enabled` | False | S:615 (FG:83) |
| `graph_inference_trigger_enabled` | False | S:1298 (FG:84) |
| `graph_inference_evidence_excludes_sync_version_enabled` | True | S:1305 |
| `graph_inference_content_key_enabled` | True | S:1315 |
| `graph_inference_delivery_ordering_enabled` | True | S:1325 |
| `sync_provenance_precedence_enabled` | False | S:519 |
| `sync_unlive_contract_refusal_enabled` (M16) | True | S:529 |
| `sync_writer_scoped_line_delete_enabled` | False | S:540 |
| `match_consumer_knownness_missing_evidence_enabled` | False | S:572 |
| `match_consumer_evidence_refs_enabled` | False | S:582 |
| `match_gate_exclusion_diagnostics_enabled` | False | S:588 |
| `dimension_knownness_projection_enabled` | True | S:292 |
| `remote_score_enabled` | False | S:666 |

The trigger has a third, non-flag activation condition: the domain must declare
`plugins.inference_rules`. `trigger_active` requires both inference flags and at least
one authorized rule (T:92-98).

---

## M2-P01 — new evidence is admitted, transported, graph-applied and reevaluated

**Final status (M2-CLOSE):** partially realized; the CEG-local leg is merged. M2-L1 #655 (`1ebf9467`): `tests/integration/m2_first_proof/test_first_proof_real_graph.py::test_p01_enriched_fact_with_higher_sync_version_reranks_eligible_candidates`. M2-L3 #660 (`baf8c426`) adds the CEG side of retraction contract v1 behind default-off flags (P02 below). Transport through Gate and EIE beyond EIE rail N16 M2-FP-1..5a is not claimed. See [CLOSE.md](CLOSE.md).
**Status: partially realized.**
**Status (M2-L1):** the CEG-local leg is demonstrated on a real Neo4j. An enriched,
versioned score input reranks two fixed-scalar candidates in the oracle's direction
([lanes/M2-L1/EVIDENCE.md](lanes/M2-L1/EVIDENCE.md), L1-1). Transport through Gate and
EIE remains rail-only.

**CEG evidence.**
- *Graph application.* `handle_sync` (H:2005) commits the write, then calls
  `_schedule_graph_inference` (H:2268) before returning. Applied and stale rows are counted
  in the sync result (H:2233-2265).
- *Reevaluation of ranking.* No CEG mechanism pushes a rerank. A consumer's next `match`
  reads the changed graph. Witness:
  `tests/integration/action_graph/test_evaluation_real_graph.py::test_a11_one_related_fact_reverses_ranking_with_scalars_fixed`
  (`:206-222`) re-syncs `CommercialContext.value_at_stake` 100 → 1000 and the order flips
  while the candidates' own properties stay byte-identical (merged evidence:
  `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-SLICE-1/EVIDENCE.md`).
- *Graph-read trigger.* This is the A3 obligation model.
  - `_schedule_graph_inference` (H:2421-2459) returns early unless the trigger is active
    and the endpoint is a node endpoint (H:2440-2443).
  - `evaluate_and_record` (T:770-827):
    - reads the tenant-scoped node (T:364-378);
    - runs the authorized rules (T:185-224) and `decide` (T:335-351);
    - records the obligation with compare-and-set (T:399-449).
  - Batches are capped at 500 ids (T:58, T:755); ids beyond the cap are not evaluated.
  - Relationship and outcome syncs do not trigger (FG:1000-1001). The sync response gets
    no new keys (FG:1002).
  - Delivery runs in a background task (T:990-1009): `deliver` (T:830-930) calls
    `emit_graph_inference_result` (GE:126). `accepted` means EIE took every output in at
    intake; it does not mean consumption (GE:215-241).
- Tests:
  - `tests/unit/test_graph_inference_handlers.py::test_changed_graph_fact_sends_one_cited_finding`
  - `::test_graph_read_not_caller_payload_is_the_evidence`
  - `::test_sync_answers_before_delivery_runs`
  - `::test_trigger_flag_off_by_default_evaluates_nothing`
  - `tests/unit/test_graph_inference_trigger.py::test_changed_fact_sends_one_cited_finding_then_unchanged_sends_nothing`
  - `tests/integration/test_inference_resync_identity.py` uses a recording Gate, not real EIE consumption (S10 in the source index).

**EIE / Gate dependency.**
- EIE publishes through its packet router and graph-sync intents. Superseding values carry
  `sync_version` = intent sequence (EIE CTO, O: `docs/contracts/data/graph_sync_intents.md`
  ~:96-148; `app/engines/packet_router.py:1357-1368`).
- The rail precedent is EIE `tests/e2e/gate_loop/rail.py:2438-2470` (`c_graph_trigger`)
  (EIE CTO, O).
- Gate carries the traffic. Gate behaviour: UNKNOWN in this lane.

**Gap.**
- (1) No real EIE→Gate→CEG→reevaluation trace has run with the trigger on. CEG-side
  witnesses use a recording Gate.
- (2) The trigger re-evaluates inference rules on the synced node only. No ranking or
  match re-run is triggered, and none is required by the roadmap (CEG's responsibility is
  to recompute on read). The coupling "an inferred value changes ranking" exists only if
  the inferred field is a gate or score input. No shipped TEST_ONLY pack has that
  coupling: synthneutral scores only `max_load` (`tests/fixtures/test_only_packs/synthneutral/spec.yaml:113-121`),
  and its rule writes `region`.
- (3) "Traceable inputs" in the response is GAP-4: no spec digest, effective weights or
  echoed request id (H:1309, H:1858).

**Proposed lane.** **M2-L1 — CEG-local changed-evidence witness** (tests plus a TEST_ONLY
pack change only). It runs on a real Neo4j through `handle_sync` / `handle_match` with
precedence on. First discriminating test:
`test_p01_enriched_fact_with_higher_sync_version_reranks_eligible_candidates`. An enriched
row at `sync_version` n+1 changes a declared related fact, and the next match reverses
order in the independently computed direction; the candidates' own scalars stay fixed.
It needs a pack in which a provenance-governed, versioned field is a score input (see
[FIRST-PROOF.md](FIRST-PROOF.md) §Fixture).

---

## M2-P02 — contrary, expired or withdrawn support stops influencing evaluation; observed truth and history stay intact

**Final status (M2-CLOSE):** partially realized. Contradiction: M2-L1 #655 (`1ebf9467`), `tests/integration/m2_first_proof/test_first_proof_real_graph.py::test_p02_observed_contradiction_wins_precedence_and_ranking_follows` and `::test_p02_higher_version_enriched_contradiction_and_lower_version_is_refused`. Retraction and withdrawal (D3 = JOINT, contract v1 CEG side, default off): M2-L3 #660 (`baf8c426`), `tests/integration/m2_retraction/test_retraction_real_graph.py::test_p02_accepted_finding_losing_support_emits_one_retraction_under_the_flag` and `::test_p02_enriched_withdrawal_removes_only_the_enriched_value_and_ranking_follows`; the flag-off characterization from M2-L1, `tests/integration/m2_first_proof/test_first_proof_real_graph.py::test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback`, still passes. Open: EIE's emitter half, and relationship-evidence withdrawal (M2-L9). See [CLOSE.md](CLOSE.md).
**Status: partially realized.** Contradiction is realizable on existing mechanisms.
Withdrawal of a scalar enriched value was **blocked** on a cross-owner contract decision, since recorded: D3 = JOINT (retraction contract v1).
Retraction of CEG's own inference findings is **absent**.
**Status (M2-L1):** contradiction is demonstrated CEG-locally. Observed beats enriched;
a higher enriched version supersedes; a lower one is refused as `stale_sync_version`.
Observed truth and outcome history stay intact (L1-2, L1-4). The dependent-inference gap
(F8/F9) is pinned by a characterization test; operator decision D3 = JOINT was recorded and M2-L3 (#660) flips it under its flags (L1-3).
Evidence: [lanes/M2-L1/EVIDENCE.md](lanes/M2-L1/EVIDENCE.md).

**What CEG does today.**

| Case | Current behaviour | Evidence |
|---|---|---|
| Observed contradicts enriched (precedence on) | Observed replaces enriched. Enriched never overwrites stored observed; an absent companion counts as enriched. | G:70-85 (`_provenance_keep`); `tests/integration/test_sync_provenance_precedence.py::test_observed_replaces_enriched`, `::test_enriched_never_overwrites_observed`, `::test_a_value_with_no_companion_counts_as_enriched` |
| Enriched superseded by newer enriched | Applies when `sync_version` is not lower. Lower is refused per row as `stale_sync_version`; an equal version replays idempotently. The guard is active only with precedence on and an int `sync_version` declared. | G:167-194 (`_versioned_write`); RC:1364-1368, RC:1553-1556; H:2244-2258; `tests/integration/test_sync_version_guard.py::test_higher_applies_equal_replays_lower_is_refused_whole`; `tests/unit/test_sync_version_guard.py::test_the_guard_is_off_with_precedence_off` |
| Governed value sent as null (no-clear) | Kept, whatever its provenance. Its confidence companion is kept too. | G:73, G:83; RC:1686; `tests/integration/test_sync_provenance_precedence.py::test_a_null_never_clears`; `tests/integration/test_a2_confidence_stale.py::test_declared_3_a_value_kept_by_precedence_keeps_its_confidence` |
| Ungoverned value sent as explicit null | Removed (`SET n += row.node`). | RC:1614-1617 (docstring: "an explicit null still removes one") |
| Enriched batch while the two-writer contract is not live (default) | Whole batch refused (`TwoWriterContractNotLiveError`), nothing written. | H:126-145, H:1964-2002, called at H:2117; `tests/integration/test_unlive_contract_refusal.py::test_an_enriched_batch_is_refused_and_changes_nothing` |
| Line lists (`list<map>`) | The only removal path. Under writer-scoped delete, a writer's omitted lines are deleted and foreign lines retained; `[]` means "this writer has no lines". An omitted or null list touches nothing. | G:579-681, G:755-809; RC:1618-1619; `tests/integration/test_two_writer_lines.py::test_w2_the_observed_writer_removes_only_its_own_dropped_line`, `::test_w6_an_empty_enriched_list_removes_only_enriched_lines`, `::test_an_omitted_list_touches_no_line` |
| Inference rule stops firing ("no-findings path retains accepted metadata") | `decide` returns `no_findings` (T:343-344). `record_evaluations` sets status `no_findings` and nulls the pending key and outputs; `accepted_*` stays (T:404-406, T:425-431). Nothing is sent to EIE, and no retraction exists. EIE's enriched writeback of the earlier finding stays in the graph. | `tests/integration/test_obligation_key_content.py::test_the_last_sent_digest_survives_a_no_findings_write` (real Neo4j: decision `no_findings`, pending key retired, `last_sent_*` kept after a sent but unconfirmed emission); `tests/unit/test_graph_inference_handlers.py::test_eie_echo_of_the_finding_sends_nothing` (decision `no_findings` when the finding is already in the graph). That `accepted_*` is kept after an *accepted* emission is source-only (T:404-406, T:425-431): no test asserts it. |
| Expiry | Only relationship evidence carries `expires_at` (G:1008, G:1082-1095). Stale, negative, conflicted or unadmitted evidence is dropped, and only in the `score` path (`engine/scoring/evidence_priority.py:229-244`, `engine/scoring/graph_evidence.py:163-170`), gated by `remote_score_enabled` (default False). Node properties have no expiry. Match, gates and traversal read no evidence staleness. | `tests/unit/test_evidence_priority.py::test_unqualified_evidence_abstains_never_zero` |
| Relationship evidence edges | Created once (`ON CREATE SET`, G:1316-1333). A different payload under the same `evidence_ref` is refused (H:5350-5359). No retract or delete path. | `tests/integration/test_graph_evidence_score.py::test_replay_is_idempotent_and_a_conflicting_revision_is_refused` |
| History | Outcomes are append-only `CREATE` with the match fingerprint (H:3965-3986). `DimensionWeightChange` is append-only (`engine/feedback/signal_weights.py:35-38`). Packets are immutable (`engine/packet/packet_store.py:16`, `:293`), and audit is append-only (`engine/compliance/audit.py:124`). Node property values are overwritten in place: there is no valid-time or previous-value history (a grep for `previous_value`, `valid_from`, `value_history` in `engine/` finds nothing). | — |

**EIE / Gate dependency (EIE CTO).**
- (O) No retraction exists on the wire. EIE `app/engines/handlers.py:287-307`
  `admitted_fields` drops every None, because a null would delete under `SET n += row.node`
  (consistent with RC:1614-1617 for ungoverned fields).
- (O) `graph_sync_intents.md` G5 says "no clears" (~:204), and confidence has no clear marker
  (~:347-350). Withheld shared fields are absent, never null (`packet_router.py:1017`).
- (O) The removal paths that exist are superseding by full current value (intent state
  `superseded`, higher `sync_version`) and writer-scoped line lists (~:225-271).
- (I) A value EIE retracts locally (`convergence_controller.py:640-657`, `:880-891`)
  stays in CEG's graph until a later non-null replacement.

**Gap, split three ways.**
1. *Achievable on existing mechanisms (contradiction).* A contradicting observed value,
   or a superseding enriched value at a higher `sync_version`, replaces the earlier
   support. A next match no longer uses it. This needs precedence on (and therefore
   `sync_version` on versioned rows). It has never been witnessed end to end on a
   ranking-sensitive pack. Line withdrawal also works under the scoped-delete flag.
2. *Blocked on a cross-owner contract decision (withdrawal).* Withdrawing a governed
   scalar enriched value, so that it stops influencing evaluation with no replacement
   value, has no representation. EIE never sends null (by contract G5), and CEG's
   governed null never clears (G:73). An explicit retraction marker (shape, provenance
   rule, interaction with no-clear) is a contract change owned jointly by EIE and the CEG
   sync contract. It is a decision for the CTOs, not a lane edit.
3. *CEG-owned and absent (inference retraction).* When an accepted CEG finding loses all
   support, CEG neither emits a retraction nor marks the obligation withdrawn (T:404-431).
   EIE's enriched writeback of that finding remains. This must be proven either way: when
   a superseded input makes a rule stop firing, today CEG emits **nothing**, and a test
   should pin that before any behaviour change.

Observed truth survives every current path: enriched never overwrites observed under
precedence. The roadmap's own witness, "an inference losing all support without deleting
an independent source observation", is satisfiable today for the observation half only.

**Proposed lanes.**
- **M2-L2 — withdrawal characterization (tests only).** First discriminating test:
  `test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback`. On a
  real Neo4j with the trigger on and a recording Gate, an accepted `region` finding's
  input `postal_code` is superseded by an observed value that makes the rule not fire.
  Assert obligation status `no_findings`, `accepted_*` retained, no emission, the
  enriched `region` still stored, and the observed `postal_code` intact. A companion test
  pins contradiction: `test_p02_observed_contradiction_replaces_enriched_and_reverses_rank`.
- **M2-L3 — inference-finding retraction (engine, default-off flag; after a contract
  decision).** First test: the same scenario expecting a retraction emission under a
  new flag. It needs the cross-owner retraction-marker decision first: `CTO-QUESTION`
  for the EIE CTO.

---

## M2-P03 — duplicate or echoed evidence creates no duplicate effect or false corroboration

**Final status (M2-CLOSE):** partially realized; today's behaviour is pinned, with no engine change. M2-L4 #656 (`bf08e067`): `tests/integration/m2_echo/test_echo_real_graph.py::test_p03_exact_duplicate_from_either_writer_keeps_one_obligation_and_one_emission`, `::test_p03_value_echo_of_a_ceg_finding_sends_nothing_more`, `::test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support`, `::test_p03_unversioned_replay_is_refused_while_the_stale_write_guard_is_on`, `::test_p03_unversioned_replay_of_an_older_row_is_applied_while_the_guard_is_off`. See [CLOSE.md](CLOSE.md).
**Status: partially realized.**
**Status (M2-L4, #656 merged):** today's behaviour is pinned on a real Neo4j: exact
duplicates, value echo, derived echo (gap 2, a characterization: it re-triggers evaluation and
moves ranking) and unversioned replay (gap 3).
Evidence: [lanes/M2-L4/EVIDENCE.md](lanes/M2-L4/EVIDENCE.md). Proposed follow-up: a provenance
origin label (cross-owner contract).

**CEG evidence.**
- *One obligation per entity.* Unique (tenant, entity_type, entity_id) (T:84-89), created
  in `_init_schema` (H:3807-3825).
- *Change detection.* `evidence_revision` digests first-party properties, excluding
  `sync_version*` while that flag is on (T:63-69, T:106-130). `rule_revision` covers rule
  names, parameters and spec version (T:133-144). An unchanged pair gives `unchanged`:
  nothing written, nothing sent (T:337-342, T:813-814).
- *Echo suppression (CEG's own findings).* A finding whose value the graph already holds
  is skipped as `already_in_graph` (T:220-222). A finding set equal to the last accepted
  one gives `same_findings` (T:345-350).
- *Idempotent emission.* A chained content key
  `sha256(canonical payload || previous sent key)` (T:248-268, T:298-318) is sent as
  `idempotency_key` (GE:149, GE:178). A retry reuses its key (T:1035-1043). `partial` is
  never resent (GE:237-238). A 30 s claim lease orders delivery (T:505-562).
- *Ingress duplicates.* An equal `sync_version` replays idempotently, and a lower one is
  refused (G:167-194). CEG's chassis does not read a packet idempotency key: a grep for
  `idempotency` over `chassis/*.py` finds none.
- *Relationship evidence.* Identical rows deduplicate, and a differing reuse of an
  `evidence_ref` is refused (`tests/unit/test_relationship_sync.py::test_identical_rows_deduplicate_and_differing_reuse_is_refused`).
- Tests:
  - `tests/unit/test_graph_inference_handlers.py::test_eie_echo_of_the_finding_sends_nothing`
  - `::test_unchanged_replay_sends_nothing_and_survives_restart`
  - `::test_partial_intake_is_not_delivery_and_is_not_blindly_resent`
  - `tests/integration/test_inference_resync_identity.py::test_concurrent_identical_resyncs_keep_one_obligation_and_one_send`
  - `tests/integration/test_obligation_key_content.py::test_concurrent_resyncs_send_one_key_per_content`
  - `tests/integration/test_obligation_delivery_order_multiprocess.py::test_two_workers_deliver_one_obligation`
  - `tests/integration/test_two_writer_lines.py::test_w4_an_identical_resync_from_either_writer_changes_nothing`

**EIE / Gate dependency (EIE CTO).**
- (O) EIE's sync idempotency key is `eie:sync:{tenant}:{entity}:{sha16(operation_key+row)}`
  (`packet_router.py:1629-1644`), passed to the SDK `execute(idempotency_key=…)`. Gate
  answers duplicates from its keyed cache; CEG does not see that dedup. Cross-wire dedup
  for CEG's emissions relies on Gate's TTL and EIE intake uniqueness (FG:1094-1096). This
  is not verified in CEG.
- (O) Values seeded from CEG's graph-inference result carry source `graph_inference` in
  EIE (`convergence_controller.py:124-126`), are marked graph-origin, and are excluded
  from sync rows (`handlers.py:336-351`, `:415`, `:426`). G4 suppresses resending an
  acknowledged same value and provenance.
- (I) One echo leak: a value EIE infers *from* a graph-seeded input counts as a run
  value (`handlers.py:348-350`) and is sent as `enriched`; no "graph" label reaches CEG.

**Gap.**
- (1) CEG's echo suppression is value equality on the same field (T:220). A derived echo
  on another field, or in another representation, is not recognised.
- (2) *The CEG-side consequence of the EIE echo leak.* A field EIE derives from CEG's own
  finding arrives as ordinary `enriched` data. CEG can treat it as fresh first-party
  evidence: it changes `evidence_revision` and re-triggers rule evaluation, and if a
  declared rule or score reads that field, CEG's own conclusion feeds back as if
  independent. CEG has no counting-based corroboration in the match path. The only
  corroboration logic is `evidence_priority` on relationship evidence, keyed by
  `evidence_ref` (`engine/scoring/evidence_priority.py:282-290`), which a node property
  cannot reach. So today the risk is a self-reinforcing re-trigger or rerank, not an
  inflated confidence number. No test covers it.
- (3) CEG cannot tell an EIE replay from a new row when neither carries `sync_version`
  (a node or row without a version is never stale, G:167-194).

**Proposed lane.** **M2-L4 — echo witness (tests only; any fix needs a contract decision
on a provenance origin label).** First discriminating test:
`test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support`.
CEG emits finding F. An enriched row then returns F, plus a field derived from F, at a
higher `sync_version`. Assert one obligation and one emission, and characterize whether
the derived field changes `evidence_revision` and re-fires a rule. Expected today: it
does, which is the gap.

---

## M2-P04 — unknown, conflicting, known-zero and negative evidence stay distinguishable

**Final status (M2-CLOSE):** partial. M2-L5A #658 (`e1504b9c`), default off: `tests/integration/m2_knownness/test_knownness_real_graph.py::test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row`, `::test_p04_a_null_passed_gate_is_named_in_the_row_with_the_marker_on`, `::test_p04_the_marker_changes_no_candidate_score_or_order`, and `tests/unit/test_m2_p04_knownness.py`. Open: the conflict carrier (M2-L5B; D5 = JOINT, pending EIE D16). See [CLOSE.md](CLOSE.md).
**Status: partially realized.**
**Status (M2-L5A):**
- Known zero vs absent is distinguishable on a real Neo4j with the knownness flag on (gap 1).
- A null-passed gate is named in `null_passed_gates` behind `match_null_pass_gate_marker_enabled`,
  default off (gap 3).
- Conflict (gap 2) and health known zero (gap 4) are pinned as characterizations. The conflict
  carrier stays an open cross-owner contract.

Evidence: [lanes/M2-L5A/EVIDENCE.md](lanes/M2-L5A/EVIDENCE.md).

**CEG evidence.**
- *Known zero vs unknown.*
  - `<dim>__known` projection: numeric known = not null and not NaN
    (`engine/scoring/assembler.py:290-311`, `:344-388`, `:357-360`), on by default (S:292).
  - `absent_sources` lists dimensions whose stored source is null
    (`engine/scoring/assembler.py:395-434`; docstring `:398-399`: "That zero is not
    observed evidence").
  - An unknown value is still scored as `defaultwhennull: 0.0` (`engine/config/schema.py:796`;
    `NullStrategy` ZERO default, `:136-145`).
  - Witness: `tests/integration/action_graph/test_evaluation_real_graph.py::test_a12_observed_zero_is_known_missing_operand_is_unknown`.
- *Consumer fields.*
  - `missing_evidence` = absent sources, plus unknown dimensions only with
    `match_consumer_knownness_missing_evidence_enabled` (H:1087-1092, default off, S:572).
  - With the flag off, an unknown dimension the candidate does not hold is reported as a
    present 0 contribution (GAP-1:
    `tests/integration/action_graph/test_consumer_contract_real_graph.py::test_gap_1_unknown_utility_is_reported_as_present_evidence`).
  - With the flag on:
    `tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py::test_r2_flag_on_an_unknown_dimension_is_missing_evidence_not_a_contribution`.
  - `evidence_refs` are validated (H:1109-1115) under a default-off flag (S:582); witness
    `::test_r8_flag_on_valid_invalid_and_missing_references`.
- *Null in gates.* `_wrap_null_semantics` (`engine/gates/compiler.py:938-961`); defaults by
  gate type (`engine/gates/null_semantics.py:28-37`, PASS for threshold/range and others).
  A candidate that passes a gate on null carries no marker in the response.
- *Conflict / negative.*
  - The match path has none. `FieldValueState` has `UNKNOWN` and `CONFLICTING`
    (`engine/models/payloads.py:188-196`), but contract lowering discards
    `evidence_summary` (H:1309).
  - Only `graph_evidence_priority_v1` (the `score` path, off by default) has polarity,
    stale, conflicted and abstain-not-zero (`engine/scoring/evidence_priority.py:34-36`,
    `:96-114`, `:229-244`, `:282-290`).
  - Witness: `tests/unit/test_evidence_priority.py::test_disagreeing_copies_of_one_evidence_ref_are_a_conflict`.
- *Health.* `is_populated = value is not None` (`engine/health/field_analyzer.py:49`): a
  known zero is "populated" like any value. There is no conflict state. Confidence is None
  or a float (`engine/health/field_health.py:27-28`).

**EIE / Gate dependency.** EIE field evidence distinguishes observation, claim, inference,
conflict and unknown (roadmap, EIE `app/engines/convergence/field_evidence.py`; not read
in this lane). Whether a conflict state reaches CEG on the wire: UNKNOWN. The CEG sync
contract has no conflict marker.

**Gap.**
- (1) The shipped defaults misreport unknown as a present zero contribution (knownness
  flag off).
- (2) No conflict or negative-evidence state survives into the match result.
- (3) A null-pass gate is silent.
- (4) Health conflates a known zero with any populated value.
- Knownness is presence or validity only. Reliability and calibration are not addressed
  anywhere in the M3 lane documents (a grep of the AG-04, AG-04R and AG-SLICE-1 lane
  docs for "reliability" or "calibration" finds nothing).

**Proposed lane.** **M2-L5 — conflict and negative evidence through the match path
(contract decision first).** First discriminating test:
`test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row`. One
candidate has an observed 0, one has the field absent, and one has the field marked
conflicting through the admitted sync contract; assert three distinct consumer
representations. Today it fails on the third, because there is no conflict carrier in
sync or match. Whether the knownness flag should be on for M2 workflows is an activation
decision for the CTO, not a lane edit.

---

## M2-P05 — intake, retention, consumption, result persistence, graph application and reevaluation are distinguishable

**Final status (M2-CLOSE):** partially realized; CEG-local stages are counted, default off. M2-L6 #657 (`13eb75c6`): `tests/unit/test_m2_p05_stage_counters.py` and `tests/integration/m2_stage_observation/test_stage_counters_real_graph.py::test_p05_each_obligation_transition_is_counted_by_stage`. L3-x in M2-L3 #660 (`baf8c426`) adds graph-application `synced` / `stale` / `withdrawn` / `withdrawal_not_applicable_observed`: `tests/integration/m2_retraction/test_retraction_real_graph.py::test_p02_graph_application_is_counted_per_tenant_under_the_stage_counter_flag`. Consumption and result persistence are not observed by CEG. See [CLOSE.md](CLOSE.md).
**Status: partially realized.**
**Status (M2-L6, #657 merged):** with `graph_inference_stage_counters_enabled` (default off),
obligation decisions and delivery dispositions are counted per tenant and reported by `health`.
Consumption, retention and result persistence are reported as `not_observed_by_ceg`.
Graph-application counts (`synced` / `stale`) are not implemented; that is an open CTO question.
Evidence: [lanes/M2-L6/EVIDENCE.md](lanes/M2-L6/EVIDENCE.md).

**CEG evidence.**
- *Graph application.* Sync `synced_count` and `stale_count` (H:2233-2265); ack line
  stats `SYNC_ACK_LINE_STATS` (RC:1706).
- *Obligation states.* `pending`, `accepted`, `no_findings` (T:427-428), plus `partial`,
  `unconfirmed`, `blocked` and `skipped` from intake classification (GE:215-241).
  Decisions are `unchanged`, `no_findings`, `same_findings`, `emit`,
  `entity_not_found_for_tenant`, `superseded_by_concurrent_evaluation` and
  `obligation_constraint_missing` (T:75-81).
- *Obligation fields.* `evaluated_at`, `attempts`, `wire_key`, `delivered_at`,
  `emit_seq` and `settled_seq` (T:425-443, T:596-605).
- *Logs.* H:2457, H:2459; T:790, T:929, T:939, T:971, T:1001.
- The admin `emit_inference_feedback` response includes the trigger report (H:3509).

**EIE / Gate dependency.** EIE's return-intake contract separates conditional durable
storage, leased later consumption and result persistence (roadmap S06; not read in this
lane). CEG receives only the intake ack.

**Gap.**
- No consumption or result-persistence state reaches CEG: `accepted` is intake only
  (GE:216-218).
- Retention: UNKNOWN in CEG.
- No metrics: there are no Prometheus counters for inference or obligations.
- The sync response carries no trigger receipt (FG:1002).
- Reevaluation is visible only as `evaluated_at` and `decision` on the obligation node.

**Proposed lane.** **M2-L6 — CEG-local stage observation (no shared event schema,
per the roadmap).** Add counters per obligation decision and status transition. First
discriminating test:
`test_p05_each_obligation_transition_is_counted_by_stage`, which drives
emit→accepted, emit→partial and no_findings and asserts distinct counter increments.
Consumption and persistence stay EIE-observed; CEG's lane records that boundary
explicitly rather than inferring it.

---

## M2-P06 — recovery at the named points, including an idle restart

**Final status (M2-CLOSE):** (a) and (c) realized behind a default-off flag (D4 = A); (b) is EIE-owned. M2-L7 #659 (`8d9a6b56`): `tests/integration/m2_recovery/test_recovery_real_graph.py::test_p06_pending_obligation_is_delivered_after_restart_without_a_resync`, `::test_p06_evaluation_lost_between_commit_and_record_is_recovered_without_any_resync`, `::test_p06_two_concurrent_sweeps_deliver_one_emission_once`, and `tests/unit/test_m2_p06_recovery.py`. The sweep's missing index (an M2-L7 known limitation) is resolved by L3-8 in #660 (`baf8c426`): `tests/integration/m2_retraction/test_obligation_sweep_index.py`. See [CLOSE.md](CLOSE.md).
**Status: (a) partially realized; (b) absent in CEG; (c) absent.**

**CEG evidence.**
- *(a) Source commit before the obligation is recorded.*
  - The obligation write is a separate statement after commit. The docstring says "an
    unrecorded evaluation is recovered by the next sync of the same entity" (H:2429-2435).
  - It holds for **any** later sync of that entity, an identical replay included:
    `_schedule_graph_inference` runs after every committed node sync (H:2268), and `decide`
    returns `unchanged` only when the stored `evidence_revision` and `rule_revision`
    equal the current ones (T:335-342). After a failed recording, the stored revisions
    are absent or stale, so the evaluation runs again. Failures are logged and swallowed
    (H:2458-2459).
  - Without any later sync there is no recovery: no outbox, and no startup or timed
    scan. An entity never synced again is never re-evaluated.
  - No failure-injection test exists.
- *Recorded `pending` but never delivered* (crash; the in-flight bound at T:1000-1002;
  the deferred watcher giving up after about 62 polls, T:495-497, T:971).
  - An identical resync gives `unchanged` and schedules nothing (T:813-814). Recovery
    needs a changed sync, the admin `retry: true` (H:3479-3489), or the in-process
    deferred watcher (T:955-970). Those two are the engine's callers of `retry_pending`
    (H:3480, T:966). The watcher runs only for a deferred delivery, within one process,
    and stops after its poll budget.
  - Lease takeover is witnessed by
    `tests/integration/test_obligation_delivery_order.py::test_a_deferred_delivery_behind_a_holder_that_never_settles_is_sent_after_the_lease`.
- *(b) Target consumption before result persistence.* CEG has no notion of either. A sent
  attempt with no recorded disposition stays pending, and a same-key retry is expected
  to dedupe downstream (T:927-929). Witness:
  `tests/unit/test_graph_inference_handlers.py::test_gate_failure_stays_pending_and_retry_reuses_the_key`.
- *(c) Idle restart.*
  - Obligation state and keys are durable in Neo4j (FG:1107).
  - In-flight delivery tasks are an in-memory set (`engine/state.py:63`, `:101-102`).
  - `drain_inflight` (T:1012-1018) has no production caller. Shutdown clears only the
    constraint cache (`engine/state.py:201`).
  - Nothing resumes `pending`, `blocked` or `unconfirmed` obligations at boot.
  - Witnesses:
    - `tests/integration/test_obligation_key_content.py::test_identical_pending_content_keeps_its_key_across_a_restart` (the key survives; delivery does not resume)
    - `tests/unit/test_graph_inference_trigger.py::test_shutdown_forgets_constraint_confirmations`

**EIE / Gate dependency.** The roadmap failure witness says EIE's return-intake contract
does not re-offer consumed targets after a later result-persistence failure (roadmap,
EIE `docs/contracts/data/graph_return_intake.md`; not read in this lane). So (b) is an
EIE-side guarantee that CEG cannot supply. The CEG part of (b) is to keep its own
obligation pending and its key stable, which it does.

**Gap.**
- No boot-time or periodic reconciler for undelivered obligations.
- An unrecorded evaluation is recovered only by a later sync of the entity (an identical
  one is enough), never without one. A recorded-but-undelivered obligation is not
  recovered by an identical resync (`unchanged`, T:813-814). It needs a changed sync, an
  admin retry, or the in-process watcher.
- No graceful drain at shutdown.
- No failure-injection test at any of the three points.
- The required idle-recovery guarantee was an open owner decision (roadmap
  "Boundaries"), since recorded: D4 = A (boot hook + periodic reconciler, flag default off).

**Proposed lane.** **M2-L7 — obligation recovery (engine, default-off flag).** First
discriminating test, which fails today:
`test_p06_pending_obligation_is_delivered_after_restart_without_a_resync`. Record a
pending obligation, drop the process state (new `EngineState`), start the engine, and
assert one delivery under the stored key with no further sync. Second, a
characterization that passes today and pins the existing path:
`test_p06_evaluation_lost_between_commit_and_record_is_recovered_by_an_identical_resync`
(inject a failure after commit, replay the identical row, assert one obligation and one
emission). Third, the gap:
`test_p06_evaluation_lost_between_commit_and_record_is_recovered_without_any_resync`,
which fails today. The recovery promise itself (bounded delay, at-least-once
with a stable key) was a CTO decision before the engine change, since recorded (D4 = A).

---

## M2-P07 — acquisition obeys budget, deadline and stopping; unresolved stays explicit; a stop is not reported as convergence

**Final status (M2-CLOSE):** blocked (EIE-owned). There was no CEG lane, and none is claimed. See [CLOSE.md](CLOSE.md).
**Status: blocked (EIE-owned).** CEG holds no part of acquisition by design.

**CEG evidence.**
- The enrichment controller is retired. `engine/health/enrichment_trigger.py:14-18` says
  the trigger lives in EIE (operator decision 2026-11-15) and CEG sends no enrichment
  request.
- Health returns null `enrichment_priority` and `enrichment_dispatch`
  (`engine/health/api.py:91-97`; `engine/health/health_schemas.py:211-224`).
- Witnesses:
  - `tests/unit/test_health_api.py::TestCegDispatchesNoEnrichment::test_assess_with_gaps_returns_null_priority_and_dispatch`
  - `tests/architecture/test_seam_gate_only.py::test_ceg_sends_no_enrichment_request`
  - `tests/unit/test_health_api_activation.py::test_ceg_has_no_enrichment_dispatch_flag`
- `engine/feedback/convergence.py` relearns weights from outcomes; it is not
  acquisition convergence. `graph_inference_feedback_enabled` is off because emitting
  "spends EIE budget" (S:611-615).

**EIE / Gate dependency.** EIE's convergence controller owns budgets and stopping
(roadmap S05; not read in this lane).

**Gap (CEG side).**
- CEG must not convert an acquisition stop into a conclusion. Today it emits no
  convergence or completeness claim at all, so there is nothing to falsify.
- The only CEG-side risk is P04: unresolved inputs presented as zero (knownness flag off).

**Proposed lane.** None CEG-only. Re-examine if an M2 workflow needs CEG to surface an EIE
stop reason. That would be a consumer-contract decision.

---

## M2-P08 — exact inputs reproduce the result; tenant-negative cases refuse contamination; no unproven calibrated or learned claim

**Final status (M2-CLOSE):** partially realized. Tenant-negative step: M2-L1 #655 (`1ebf9467`), `tests/integration/m2_first_proof/test_first_proof_real_graph.py::test_p08_an_enriched_row_for_another_tenant_changes_nothing_here`. GAP-4 (reproduction coordinates) stays downstream (M4), and no calibrated or learned improvement is claimed. See [CLOSE.md](CLOSE.md).
**Status: partially realized.**
**Status (M2-L1):** the M2-path tenant-negative step is demonstrated CEG-locally. An
enriched row for another tenant changes nothing in this tenant's graph, obligations or
ranking (L1-5, [lanes/M2-L1/EVIDENCE.md](lanes/M2-L1/EVIDENCE.md)). GAP-4 is unchanged.

**CEG evidence.**
- *Reproducibility.*
  - Deterministic order `ORDER BY score DESC, candidate.<id> ASC` (H:1462-1468;
    `match_candidate_tiebreak_enabled` True, S:234-237).
  - Witnessed by `tests/integration/action_graph/test_evaluation_real_graph.py::test_a16_frozen_inputs_give_identical_distinct_order_regardless_of_insertion`.
  - Reproduction from a caller-side record (spec sha256 and version, graph digest,
    Cypher, params, flags, weights, engine-source digests) is witnessed by
    `tests/integration/action_graph/test_consumer_contract_real_graph.py::test_a19_reproduction_record_replays_the_same_ids_and_order_without_inference`
    (merged evidence: AG-04/EVIDENCE.md).
  - CEG emits none of those coordinates. `query_id` is minted per call (H:1858), request
    ids and versions are dropped at lowering (H:1309), and `weights_used` echoes request
    overrides (H:1708-1711). This is GAP-4, now a downstream obligation in
    [M4](../../evolution/M4-REVOPS-ENABLEMENT.md#downstream-consumer-contract-obligations-carried-from-m3).
- *Tenant-negative refusal (reused by reference; not re-run).*
  - Match: `tests/integration/action_graph/test_evaluation_real_graph.py::test_a05_another_tenants_context_and_actions_cannot_satisfy_the_request`
  - Multi-tenant: `tests/integration/test_multi_tenant.py::test_a_sync_into_one_tenant_never_reaches_the_other`, `::test_a_contract_request_naming_the_other_domain_is_refused`
  - Trigger: `tests/unit/test_graph_inference_handlers.py::test_node_of_another_tenant_is_not_evidence`, `tests/unit/test_graph_inference_trigger.py::test_other_tenants_node_and_missing_constraint_write_nothing`
  - Health: `tests/unit/test_health_api.py::TestDomainMustEqualTenant::test_assess_rejects_foreign_domain`
  - Score: `tests/integration/test_graph_evidence_score.py::test_tenant_cannot_link_or_read_another_tenants_graph`
  - Admin: `tests/unit/test_admin_tenant_binding.py::test_cross_tenant_domain_is_rejected_before_any_access`
  - Enforcement: `_validate_tenant_access` → `load_domain(tenant)` → `_enforce_capability`
    (H:1312-1344); queries run in `database=domain.id`.
- *Calibration or learning claims.* None is made by CEG's M2 surface. The roadmap notes
  that EIE confidence is uncalibrated and that CEG's calibration report does not compute
  actual scores.

**Gap.**
- (1) The served-coordinate half of reproducibility is GAP-4, owned downstream.
- (2) There is no tenant-negative witness for the *M2 path itself*: an EIE enriched row,
  or an inference emission, for tenant A against tenant B's graph across the rail.
  CEG-local trigger and sync tenant tests exist; a rail-level one is UNKNOWN.

**Proposed lane.** Fold a tenant-negative step into M2-L1, the first proof's CEG-local
leg. First test: `test_p08_an_enriched_row_for_another_tenant_changes_nothing_here`,
which runs the same evidence row into tenant B and asserts tenant A's graph, obligation
and ranking are unchanged. GAP-4 stays with its consumer-contract owner unless the CTO
admits a CEG lane for it.

---

## Proposed sequencing (for the CTO)

| Lane | Kind | Rows | Needs first |
|---|---|---|---|
| M2-L1 | tests + TEST_ONLY pack change | P01, P02 (contradiction), P08 tenant step | — |
| M2-L2 | tests only | P02 (inference loses support: characterize "emits nothing") | — |
| M2-L4 | tests only | P03 echo characterization | — |
| M2-L6 | engine (counters), default behaviour unchanged | P05 | — |
| M2-L7 | engine, default-off flag | P06 | CTO decision on the recovery promise (recorded: D4 = A) |
| M2-L3 | engine, default-off flag | P02 inference retraction | cross-owner retraction-marker decision (EIE CTO) (recorded: D3 = JOINT) |
| M2-L5 | contract + engine | P04 conflict state | contract decision on a conflict carrier (recorded: D5 = JOINT, pending EIE D16) |
| rail lane | EIE-run | P01–P03, P05, P06 end to end | the hand-off package in [FIRST-PROOF.md](FIRST-PROOF.md) |

P07 has no CEG-only lane. GAP-4 stays downstream (M4).
