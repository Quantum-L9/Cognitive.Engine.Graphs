<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, runbooks]
tags: [match, feature-gates, runbook, ops-profile]
owner: engine-team
status: active
/L9_META -->

# Match intelligence profile (operator runbook)

The CEG-DOMAIN-NEUTRAL-DOGFOOD campaign shipped a set of match and sync capabilities that are off by
default. This runbook turns them on together. It adds no flag and changes no behaviour: every
mechanism, field and default is the one already documented in [`docs/FEATURE_GATES.md`](../FEATURE_GATES.md).
Each section below links to its FEATURE_GATES section for the full semantics.

Witness: [`tests/integration/test_match_intelligence_profile.py`](../../tests/integration/test_match_intelligence_profile.py).
It runs on real Neo4j against a neutral synthetic pack,
[`tests/fixtures/match_profile/match-profile/spec.yaml`](../../tests/fixtures/match_profile/match-profile/spec.yaml),
which declares one of everything this profile reads. It shows that:

- the engine boots with the whole profile on;
- one `handle_match` returns every field listed below;
- the dependencies listed below hold;
- rollback is byte-identical to a run that never enabled the profile;
- an `outcomes` call carrying the match's evaluation coordinates is bound to that evaluation (#10);
- that outcome attaches to the matched candidate, so #11 raises no signal.

## The profile

Every flag is an `engine/config/settings.py` field set through the environment variable of the same name in
upper case. The process builds its settings from the environment at start-up, so restart it to apply a change.

| # | Flag (env var) | Default | Needs | Pack declaration it reads |
|---|---|---|---|---|
| 1 | `MATCH_EVALUATION_COORDINATES_ENABLED` | `False` | none | none |
| 2 | `MATCH_KNOWNNESS_COVERAGE_ENABLED` | `False` | `MATCH_DIMENSION_PROJECTION`, `DIMENSION_KNOWNNESS_PROJECTION_ENABLED` (both ship `True`) | scoring dimensions with weights |
| 3 | `MATCH_KNOWNNESS_ABSTAIN_ENABLED` (+ `MATCH_KNOWNNESS_MAX_UNKNOWN_WEIGHT`, default `0.4`, 0–1) | `False` | the same two projections; independent of #2 | scoring dimensions with weights |
| 4 | `MATCH_EDGE_EVIDENCE_REFS_ENABLED` (+ `MATCH_EDGE_EVIDENCE_REFS_LIMIT`, default `10`, 1–100) | `False` | none | `traversal.steps` and/or `type: traversal` gates over edges written by **relationship** sync (with `evidence_ref`) |
| 5 | `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED` (+ `MATCH_DIMENSION_EVIDENCE_EDGES_LIMIT`, default `10`, 1–100) | `False` | `MATCH_CONSUMER_CONTRACT_ENABLED` (ships `True`) | `scoring.dimensions[].evidence_edges` (`paths` and/or `properties`) |
| 6 | `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED` (+ `MATCH_GATE_EXCLUSION_DIAGNOSTICS_LIMIT`, default `20`, 1–1000) | `False` | none | gates |
| 7 | `MATCH_GATE_BLOCKING_NODES_ENABLED` (+ `MATCH_GATE_BLOCKING_NODES_LIMIT`, default `10`, 1–100) | `False` | **#6** (computed inside its diagnostic query) | `type: exclusion` gates |
| 8 | `MATCH_EXPLANATION_CATALOG_ENABLED` | `False` | `MATCH_CONSUMER_CONTRACT_ENABLED` (its triggers read `missing_evidence`, `failed_gates`, `eligible`) | top-level `explanations` |
| 9 | `SYNC_TAXONOMY_UNLINKED_REPORT_ENABLED` | **`True`** | none | `sync.endpoints[].taxonomyedges` |
| 10 | `OUTCOME_EVALUATION_BINDING_ENABLED` | `False` | **#1** for the `evaluation_id` / `spec_digest` a caller passes to `outcomes` (`match_id` alone needs nothing) | `feedbackloop.outcome_node_label`, for `outcomes` to write at all |
| 11 | `OUTCOME_UNATTACHED_SIGNAL_ENABLED` | `False` | none | `feedbackloop.outcome_node_label`, and the candidate's declared id (`sync.endpoints[].idproperty`) |
| 12 | `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED` | `False` | `MATCH_REQUEST_CONTRACT_ADMISSION` (ships `True`): applies only to contract-form requests | none |

Also out of the profile, because it is a separate read action rather than a `match` field:

| Flag | Default | Needs | Pack declaration it reads |
|---|---|---|---|
| `SUBGRAPH_READ_ENABLED` (+ `SUBGRAPH_MAX_HOPS`, `SUBGRAPH_RESULT_CAP`) | `False` | an explicit `subgraph:read` grant outside dev/local/test; unreachable through a deployed SDK until `L9_ALLOWED_ACTIONS` and Gate advertisement are approved | `ontology.edges`, `sync.endpoints[].idproperty`, `capabilities` |

Out of the profile: `SYNC_TAXONOMY_MISSING_TARGET_REFUSED_ENABLED` (default `False`). It changes what a sync
writes: it refuses a batch whose taxonomy target is missing. Turn it on separately, as a write policy,
once every caller syncs targets first (FEATURE_GATES §39d).

A flag whose pack declaration is absent is inert for that pack, and its output for that pack is byte-identical
to the flag being off. For example, #8 on a pack without `explanations`, or #5 with no dimension declaring
`evidence_edges`.

## What each flag adds to the response

| # | Where | Field(s) | FEATURE_GATES |
|---|---|---|---|
| 1 | response | `evaluation` (`served_revision`, `spec_digest`, `evaluation_id`). `scoring_meta.weights_used` becomes the applied per-dimension weight. | "Match evaluation coordinates" |
| 2 | each row | `known_weight_fraction` (0–1) | "Knownness coverage and abstention" |
| 3 | rows over the bound | `eligible: false`, `rank: null`, `abstained: "insufficient_evidence"`, ordered after every ranked row. `total_candidates` counts ranked rows only. | same |
| 4 | each ranked row | `evidence_refs`, `evidence_refs_dropped` | "Edge evidence refs" |
| 5 | `feature_contributions[]` of a declaring dimension | `evidence_refs` (property refs, then path edge refs), `evidence_refs_dropped` | "Dimension evidence edges" |
| 6 | appended rows | gate-excluded candidates: `eligible: false`, `rank: null`, `score: null`, `failed_gates[]` | Quick Reference, "Match Gate Exclusion Diagnostics" |
| 7 | `failed_gates[]` of an exclusion gate | `blocking_nodes` (`node_id`, `label`, `edge_type`), `blocking_nodes_truncated` | "Gate blocking nodes" |
| 8 | every row | `recommended_actions` (`action_id`, `when`, `message`). `feature_contributions` follow `contribution_ordering`. | "Explanation catalog" |
| 9 | sync result | `taxonomy_unlinked: {<EDGE_TYPE>: <count>}` when non-zero; `taxonomy_unlinked_unavailable: true` if the check failed | §39d |
| 10 | `match` response; `outcomes` | `match` adds `match_id` (= `query_id`). `outcomes` accepts `evaluation_id` + `spec_digest` from #1's `evaluation` as a pair and stores both on the outcome node. A `spec_digest` that is not the served revision raises `OutcomeEvaluationMismatchError` (detail `outcome_evaluation_spec_mismatch`); a partial or malformed pair, or a keyed replay that changes or adds a pair, raises `ValidationError`. Nothing is written on a refusal. | "Outcome evaluation binding" |
| 11 | `outcomes` | `outcome_not_attached: true` when the causal gate allowed `RESULTED_IN` but the outcome has none (its `candidate_id` matched no candidate by the declared id). The outcome is still recorded. A causal rejection keeps `rejected_count` and gets no signal; a keyed replay reports the first write's state, from the candidate edge count and causal decision a keyed write stores (`resulted_in_candidate_edges`, `resulted_in_permitted`). | "Outcome unattached signal" |
| 12 | `match` response to a contract-form request | `contract_version`, `domain`, `domain_spec_version`, `model_version` (the draft envelope's identity fields; a legacy-form request is unchanged) | "Match response contract envelope" |

With the whole profile on, a response lists rows in this order: ranked rows, then abstained rows, then
gate-excluded diagnostic rows. The witness shows how the flags interact on those rows:

- A gate-excluded row is never scored, so every active dimension appears in its `missing_evidence`.
- Under #8 that same row fires the catalog's `missing_evidence`, `failed_gate` and `ineligible` actions,
  in catalog order.
- An abstained row is `eligible: false`, so under #8 it fires `ineligible`.
- `low_score` never fires: no threshold defines it.

## Enable order

Each step is independently safe and can be verified before the next. Steps 1–4 only add fields or
append unranked rows. Step 5 (#3) is the only one that changes ranking: it removes rows from the
ranked set, so watch consumers that read `rank` or `total_candidates`.

1. **Observability, no ranking effect:** #1, then #2.
2. **Evidence:** #4, then #5. First check that the pack's traversal edges are written by relationship sync. A
   taxonomy edge carries no `evidence_ref`, so #4 reports `[]` for it. Also check that dimensions declare
   `evidence_edges`.
3. **Diagnostics:** #6, then #7. #7 has nothing to annotate without #6.
4. **Explanation:** #8, on a pack that declares `explanations`.
5. **Ranking:** #3, with `MATCH_KNOWNNESS_MAX_UNKNOWN_WEIGHT` chosen for the pack. Review it with #2's
   `known_weight_fraction` values first.
6. **Outcome binding:** #10, after #1, on a pack that declares `feedbackloop.outcome_node_label`.
   `match` only gains a field. `outcomes` changes only for callers that send the pair: they now
   receive a refusal for a stale digest. Point callers at `match_id` and `evaluation` before
   they rely on the binding.
7. **Outcome attachment:** #11, on a pack that declares `feedbackloop.outcome_node_label`. It only
   adds a key, and only to an outcome that has no `RESULTED_IN` edge. Read the signal as a caller
   sending an id the graph does not hold under the candidate's declared id property.

#9 already ships on. Leave it on.

## Verification

After each step, run one known match and confirm the step's fields from the table above. To verify the
whole profile, run the witness:

```bash
.venv/bin/python -m pytest tests/integration/test_match_intelligence_profile.py
```

## Rollback

Set each flag back to its default from the profile table: `False` for #1–#8, #10 and #11, `True` for #9, and
restart the process. With every flag back at its default, a match response is byte-identical
to a process that never enabled the profile, except for the per-call `query_id` and `execution_time_ms`.
This is asserted by `test_rollback_is_byte_identical_to_a_run_that_never_enabled_it`. No data is written by
any match flag, so nothing in the graph needs undoing. #9 only reads. #10 does write: outcomes recorded
while it was on keep their `evaluation_id` and `spec_digest` properties. That is harmless, because no
reader depends on them with the flag off. With #10 off, `outcomes` ignores the two keys and writes
exactly as before, and `match` no longer returns `match_id`. #11 writes two properties: keyed
outcomes recorded while it was on keep `resulted_in_permitted` and `resulted_in_candidate_edges`,
which nothing reads with it off. Off,
`outcomes` returns no `outcome_not_attached` key and its Cypher is byte-identical.
