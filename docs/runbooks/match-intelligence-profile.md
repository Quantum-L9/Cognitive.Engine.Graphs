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
- that outcome attaches to the matched candidate, so #11 raises no signal;
- a contract-form request's response carries the envelope's identity fields (#13), and a legacy-form
  request's response does not;
- a withdrawn relationship-evidence edge is marked, never deleted, and stops admitting its candidate
  (#12, enabled with `RELATIONSHIP_WITHDRAWAL_ENABLED`);
- with no stored conflict marker, each ranked row carries `conflicting_evidence: []` and each
  feature contribution `contested: false` (#14), and the gate-excluded diagnostic row is not annotated.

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
| 12 | `WITHDRAWN_EDGES_EXCLUDED_ENABLED` | `False` | `RELATIONSHIP_WITHDRAWAL_ENABLED` (the settings refuse #12 without it) | edges written by **relationship** sync, which can be withdrawn |
| 13 | `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED` | `False` | `MATCH_REQUEST_CONTRACT_ADMISSION` (ships `True`): applies only to contract-form requests | none |
| 14 | `MATCH_CONSUMER_CONFLICTING_EVIDENCE_ENABLED` | `False` | `MATCH_CONSUMER_CONTRACT_ENABLED` (ships `True`) | stored conflict markers (`F_state` / `F_conflict`) written by `SYNC_CONFLICT_MARKER_ENABLED`; with no stored marker the row is `conflicting_evidence: []` and each contribution is `contested: false` |

Also out of the profile, because it is a separate read action rather than a `match` field:

| Flag | Default | Needs | Pack declaration it reads |
|---|---|---|---|
| `SUBGRAPH_READ_ENABLED` (+ `SUBGRAPH_MAX_HOPS`, `SUBGRAPH_RESULT_CAP`) | `False` | an explicit `subgraph:read` grant outside dev/local/test; unreachable through a deployed SDK until `L9_ALLOWED_ACTIONS` and Gate advertisement are approved | `ontology.edges`, `sync.endpoints[].idproperty`, `capabilities` |

Out of the profile: `SYNC_TAXONOMY_MISSING_TARGET_REFUSED_ENABLED` (default `False`). It changes what a sync
writes: it refuses a batch whose taxonomy target is missing. Turn it on separately, as a write policy,
once every caller syncs targets first (FEATURE_GATES §39d).

Out of the profile: `MATCH_EVIDENCE_GAP_FIELDS_ENABLED` (default `False`). It adds `evidence_gaps` to each
match row: the stored candidate fields whose value is missing behind the row's `missing_evidence` dimensions
and its gates. It adds `query_evidence_gaps` to the response: the request fields that resolved to null, once
for the match. Each entry's `priority_score` uses the weights the match applied. It needs
`MATCH_CONSUMER_CONTRACT_ENABLED` (ships `True`), adds no query, and is not part of this profile's real-Neo4j
witness (FEATURE_GATES "Match evidence gap fields").

Out of the profile, and not a `match` flag: `HEALTH_COMPILER_FIELD_ALIGNMENT_ENABLED` (default `False`). It
makes `health-assess` credit a scoring dimension's weight to the candidate properties the scoring compiler
reads, the same fields `evidence_gaps` names. It changes per-field weights, target priorities and the
readiness score; it changes no `match` response (FEATURE_GATES "Health compiler field alignment").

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
| 12 | no new field | A withdrawn edge stops counting in gates, traversal steps, #4's and #5's evidence refs, #7's blocking nodes, `preference_attention` and the causal serializer; outside `match`, in causal attribution, resolve degree and structural similarity, and the GDS projections and jobs. A reinstated one counts again. Rows can change eligibility, rank and score, and the next GDS run can change communities. | "Withdrawn edges excluded" |
| 13 | `match` response to a contract-form request | `contract_version`, `domain`, `domain_spec_version`, `model_version` (the draft envelope's identity fields; a legacy-form request is unchanged) | "Match response contract envelope" |
| 14 | each ranked row | `conflicting_evidence` (one `{field, state: "conflicting", candidates, evidence_ref}` per stored conflicting field, in field-name order), `missing_evidence` gains `{field, reason: "unknown_by_source"}` per stored unknown field, and every `feature_contributions[]` entry gains `contested` (`true` when the dimension's compiled score reads a conflicting candidate property, `null` when it cannot be resolved, `false` otherwise). With no stored marker: `conflicting_evidence: []` and `contested: false`. Candidates, scores and order are unchanged; gate-excluded diagnostic rows are not annotated. | "Conflict carrier v1" |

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
8. **Withdrawn edges:** #12, with `RELATIONSHIP_WITHDRAWAL_ENABLED` on and once the writers send
   withdrawals. Like step 5 it can change ranking: a candidate admitted or bound only by a withdrawn
   edge changes. Before it, compare a match with and without #12 on a tenant that has withdrawals.

#9 already ships on. Leave it on.

## Activation plan (2026-12-05)

This plan applies the enable order above to a real deployment. It changes no default and no code: every
flag below still ships as listed in "The profile". **Measured** costs come from DIAG-BENCH
([`docs/benchmarks/match-intelligence-2026-12-05.md`](../benchmarks/match-intelligence-2026-12-05.md): one
shared 4-CPU container, `top_n` 10, 1k / 10k / 50k candidates). Read its ratios, not its milliseconds.
**Estimated** costs come from the query shape and were not benchmarked.

Every step is a restart with one more variable set. In the verification column, `R` is the JSON response of one
known `match` for the pack (the same request each time), and `O` is the response of one known `outcomes` call.
Roll back a step by unsetting its variable (or setting it to its default) and restarting.

### Set 1: ready now

Each item only adds fields, never changes which rows rank or their order, and costs nothing that grows with
the tenant. Turn them on in this order.

| Step | Env var | Cost | Verification | Rollback |
|---|---|---|---|---|
| 1 | `MATCH_EVALUATION_COORDINATES_ENABLED=true` | No Cypher. One served-revision digest at spec load (estimated: negligible). | `R.evaluation.evaluation_id` matches `^e_[0-9a-f]{64}$`; the same request twice gives the same `evaluation_id`; `R.scoring_meta.weights_used` lists the active dimensions. | Unset; `evaluation` disappears and `weights_used` is the request's weights again. |
| 2 | `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED=true` | No Cypher; four keys, only on contract-form requests (estimated: negligible). | A request with `contract_version` returns `contract_version`, `domain`, `domain_spec_version`, `model_version` (`ceg-<engine version>`); a legacy request returns none of them. | Unset; contract-form responses lose the four keys. |
| 3 | `MATCH_KNOWNNESS_COVERAGE_ENABLED=true` | One inline expression per row in the match Cypher, no subquery (estimated: negligible). | Every row has `known_weight_fraction` in [0, 1]. Record the distribution per pack: step 2 of Set 2 needs it. | Unset; the key disappears. |
| 4 | `MATCH_EXPLANATION_CATALOG_ENABLED=true` | Python only, over the returned rows (estimated: negligible). | On a pack with `explanations`, every row has `recommended_actions`; on a pack without, the response is unchanged. | Unset; the key disappears and `feature_contributions` return to their previous order. |
| 5 | `MATCH_EDGE_EVIDENCE_REFS_ENABLED=true` | One `COLLECT` subquery per returned row, after `LIMIT`, so bounded by `top_n` (estimated: of the order of the measured one-hop dimension-edge cost, +6–26 ms). | Ranked rows carry `evidence_refs` (`[]` for a taxonomy-only traversal) and `evidence_refs_dropped`; a non-zero `evidence_refs_dropped` names stored refs that are not namespaced. | Unset; both keys disappear and the query is unchanged. |
| 6 | `OUTCOME_EVALUATION_BINDING_ENABLED=true` | `match`: one key. `outcomes`: two node properties and one comparison (estimated: negligible). After step 1. | `R.match_id == R.query_id`. An `outcomes` call sending `R.evaluation.evaluation_id` and `R.evaluation.spec_digest` succeeds; then in Cypher: `MATCH (o:<outcome_node_label>) WHERE o.evaluation_id IS NOT NULL RETURN count(o)` > 0. | Unset; outcomes already written keep the two properties, which nothing reads with the flag off. |
| 7 | `OUTCOME_UNATTACHED_SIGNAL_ENABLED=true` | `outcomes` only: a count it already has, plus two properties on a keyed write (estimated: negligible). | An `outcomes` call whose `candidate_id` matches no candidate returns `O.outcome_not_attached == true`; one that matches returns no such key. | Unset; keyed outcomes keep `resulted_in_permitted` and `resulted_in_candidate_edges`, which nothing reads with it off. |

### Set 2: conditional

| Step | Env var | Cost | Condition before turning it on | Verification | Rollback |
|---|---|---|---|---|---|
| 1 | `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED=true` | **Measured.** One-hop path: p95 1.25× / 1.76× / 1.37× at 1k / 10k / 50k (+6–26 ms). Three-hop path at constant fan-out (about 50 per hop): 4.15× / 3.86× / 1.75× (+37–45 ms p50 at every size). Bounded by the returned rows, not the tenant. | Only on packs that declare `evidence_edges`. **Hub fan-out:** the cost grows with fan-out per hop, which the bench held fixed. For each node type a declared path passes through, check the largest degree on the declared edge type: `MATCH (n:<Label>)-[r:<TYPE>]-() WITH n, count(r) AS d RETURN max(d)`. A hub far above ~50 on a multi-hop path needs its own measurement first. | `feature_contributions[].evidence_refs` is non-empty for a known dimension that walks an edge; p95 compared against the pre-change baseline. | Unset; contributions return to their previous refs. |
| 2 | `MATCH_KNOWNNESS_ABSTAIN_ENABLED=true` with `MATCH_KNOWNNESS_MAX_UNKNOWN_WEIGHT=<per pack>` | One inline expression per row; changes `ORDER BY` (estimated: negligible). | **Changes ranking.** Choose the bound per pack from Set 1 step 3's `known_weight_fraction` distribution. Get each consumer's acknowledgement that rows can come back `eligible: false`, `rank: null`, `abstained: "insufficient_evidence"`, and that `total_candidates` counts ranked rows only. | The rows over the bound come after every ranked row, with `abstained` set; ranked rows are numbered from 1. | Unset; ranking returns to the previous order. |
| 3 | `RELATIONSHIP_WITHDRAWAL_ENABLED=true` **and** `WITHDRAWN_EDGES_EXCLUDED_ENABLED=true` (#12), together | Sync: one version comparison per relationship row. Readers: one `coalesce(r._withdrawn, false) = false` per traversed relationship, or `all(...)` over a bound path. With either flag on alone, the Louvain and nodeSimilarity jobs still use their native projections. With both on they first ask whether an edge they project is withdrawn, twice per run (measured: about 0.5 s per million edges), and switch to the Cypher aggregation projection only then (estimated: a slower projection, measured by no bench). | **Changes ranking and GDS results.** Released by WITHDRAWN-READERS (#712, #713): every CEG reader of a declared edge skips a withdrawn one. **Order (contract v1 §4.2, in every environment):** set both CEG variables in one restart, then EIE's `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`. Until CEG's flags are on, an EIE withdrawal row is an unknown key and refuses its batch. Never turn on `WITHDRAWN_EDGES_EXCLUDED_ENABLED` alone: the settings refuse it. | Sync one known withdrawal row; then check the four points below. | Turn EIE's flag off first, then unset both CEG variables and restart. Withdrawn edges keep their `_withdrawn*` history fields, and every reader traverses them again, as before. A withdrawal sent while CEG is off is refused (unknown key). |
| 4 | `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED=true`, then `MATCH_GATE_BLOCKING_NODES_ENABLED=true` | **Measured after DIAG-BOUND (#715)** ([benchmark, "DIAG-BOUND" section](../benchmarks/match-intelligence-2026-12-05.md#2026-12-05-later--diag-bound-diagnostics-bounded-by-the-returned-rows)). Typical tenant (most candidates fail the gates): p95 1.26× / 1.32× / 1.02× of baseline at 1k / 10k / 50k (56.6 ms at 50k, down from 6.18×); `blocking_nodes` adds 0.17–0.45× on top (1.19× at 50k). The diagnostic query walks candidates in id order and stops at the first `MATCH_GATE_EXCLUSION_DIAGNOSTICS_LIMIT` (default 20) excluded ones; at 50k it read 30 candidates (1,034 db hits). Worst case (most candidates pass, fewer excluded than the limit): it reads every candidate, as before, with about 27 % more db hits (1.76 M against 1.39 M at 50k), although wall time was the same or lower (1,408 ms against 1,590 ms). | Run the pass-ratio check below on the target tenant. **Enable** when the pass ratio is at most **0.9** and the tenant has at least `MATCH_GATE_EXCLUSION_DIAGNOSTICS_LIMIT` (20) excluded candidates, and the candidate id property has existence and uniqueness constraints (without them the planner sorts every candidate id first). **Hold for that tenant** otherwise: the walk then reads the whole tenant on every match. Diagnostics first; `blocking_nodes` needs them. | Appended rows with `eligible: false`, `rank: null` and `failed_gates[]`; with `blocking_nodes`, `failed_gates[].blocking_nodes` on exclusion gates. p95 compared against the pre-change baseline. | Unset the variable (both, `blocking_nodes` first) and restart; the response loses the appended rows. Nothing is written. |

Verification for step 3. Run it on a tenant where one relationship-evidence edge `<TYPE>` with
`evidence_ref` `<ref>` has just been withdrawn:

1. The sync response's `relationship_rows` has `{evidence_ref: <ref>, outcome: "withdrawn"}`, and the
   edge is still in the graph, marked:
   `MATCH ()-[r:<TYPE> {evidence_ref: $ref}]->() RETURN r._withdrawn, r._withdrawn_version`
   returns `true` and the row's version.
2. **Match:** a candidate admitted only through that edge (a `type: traversal` gate on `<TYPE>`) is
   no longer in `R`'s ranked rows, and `<ref>` is in no `evidence_refs`.
3. **GDS:** after the next Louvain run, the edge's two endpoints no longer share a community because
   of that edge alone. To check the projection directly, run the job's Cypher projection
   (`louvain_projection_cypher`) and confirm `relationshipCount` is one lower than before.
4. **Attribution:** an outcome whose only causal path ran through that edge attributes nothing to the
   upstream touchpoint (`AttributionCalculator.compute_attribution`, or `O.attribution` when the
   pack enables attribution).

Re-assert the same `<ref>` with a strictly newer `evidence_version`. The ack is `reinstated`, and
points 2–4 count the edge again. Witness: `tests/integration/test_withdrawal_activation_real_graph.py`.

Pass-ratio check for step 4. Run it on the target tenant, with one representative query entity, before
turning on the diagnostics. `<gate predicate>` is the pack's gates for the match direction, written
over `c` with the query's values in place of the parameters. For example, the `match-profile` fixture's
`serves_goal` and `approvals_granted` gates become
`EXISTS { (c)-[:SERVES]->(:Goal {goal_id: 'G1'}) } AND NOT EXISTS { MATCH (c)-[:NEEDS_APPROVAL]->(a) WHERE a.granted = false }`.

```cypher
MATCH (c:<CandidateLabel>)
WITH count(c) AS total, sum(CASE WHEN <gate predicate> THEN 1 ELSE 0 END) AS passing
RETURN total, passing, total - passing AS excluded,
       CASE WHEN total = 0 THEN null ELSE toFloat(passing) / total END AS pass_ratio
```

Why 0.9: the walk reads about `limit / (1 − pass_ratio)` candidates before it has `limit` excluded
ones. At 0.9 that is about ten times the limit, 200 candidates at the default 20, which keeps the
cost bounded by the returned rows and not by the tenant. The benchmark's typical graph read 30
candidates. If `excluded` is below the limit, the walk reads the whole tenant whatever the ratio,
which is the benchmark's "most pass" row. Check the constraints with `SHOW CONSTRAINTS` on the
candidate label's id property.

**With withdrawn edges excluded (2026-12-05).** When `WITHDRAWN_EDGES_EXCLUDED_ENABLED` is on (Set 2
step 3), the gates skip an edge marked `_withdrawn`, so the check must skip it too. Otherwise it counts
a candidate admitted, or excluded, only through a withdrawn edge, and mis-estimates the ratio.

- Bind every relationship the `<gate predicate>` traverses.
- Add `coalesce(<rel>._withdrawn, false) = false` to its `WHERE`.

For the same example:

```cypher
EXISTS { MATCH (c)-[r:SERVES]->(:Goal {goal_id: 'G1'}) WHERE coalesce(r._withdrawn, false) = false }
AND NOT EXISTS { MATCH (c)-[r:NEEDS_APPROVAL]->(a) WHERE a.granted = false AND coalesce(r._withdrawn, false) = false }
```

For a multi-hop pattern, bind the path, `p = (c)-[...]->(...)`, and require
`all(x IN relationships(p) WHERE coalesce(x._withdrawn, false) = false)`. With the flag off, use the
predicate above unchanged.

### Hold

| Item | Env var | Why held | Release condition | Then |
|---|---|---|---|---|
| `subgraph` read | `SUBGRAPH_READ_ENABLED` | A separate action, not deployed: unreachable through a deployed SDK. | `L9_ALLOWED_ACTIONS` includes it and Gate advertisement is approved; an explicit `subgraph:read` grant per tenant outside dev/local/test. | Verify a bounded read on one declared node; rollback unsets the flag (the action is refused before any spec load). |

## Verification

After each step, run one known match and confirm the step's fields from the table above. To verify the
whole profile, run the witness:

```bash
.venv/bin/python -m pytest tests/integration/test_match_intelligence_profile.py
```

The witness boots the engine with every flag in the profile table on at once, then asserts the fields
each flag adds, including the four this runbook combines:

- **#13, envelope** (`MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED`):
  `test_a_contract_form_response_carries_the_envelope` sends the known match in contract form and
  asserts `contract_version`, `domain`, `domain_spec_version` and `model_version`, and that a
  legacy-form request's response is unchanged.
- **#12 with `RELATIONSHIP_WITHDRAWAL_ENABLED`**: `test_a_withdrawn_edge_stops_admitting_its_candidate`
  withdraws one `SERVES` edge by sync (ack `withdrawn`, the edge marked `_withdrawn`, nothing deleted)
  and asserts the candidate that edge admitted no longer appears.
- **#14, conflict carrier** (`MATCH_CONSUMER_CONFLICTING_EVIDENCE_ENABLED`): the whole-profile test
  asserts `conflicting_evidence: []` and `contested: false` on the ranked rows, and that the
  gate-excluded diagnostic row is not annotated. The fixture stores no conflict marker; the
  stored-marker behaviours are witnessed in `tests/integration/m2_conflict/test_conflict_real_graph.py`.

## Rollback

Set each flag back to its default from the profile table: `False` for #1–#8 and #10–#14, `True` for #9, and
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
#12 only reads: with it off every reader traverses withdrawn edges again, exactly as before, and the
withdrawal marks relationship sync wrote stay on the edges. `RELATIONSHIP_WITHDRAWAL_ENABLED` is the
other half of the pair (#12 refuses to start without it); with both off, a withdrawal row is an
unknown key that refuses its batch. The pair's dedicated witnesses are
`tests/integration/test_withdrawn_edges_excluded_real_graph.py` and
`tests/integration/test_withdrawal_activation_real_graph.py`; the profile witness covers it too
(`test_a_withdrawn_edge_stops_admitting_its_candidate`). #13 only reads: with it off a contract-form
response loses the four envelope keys (a legacy-form response never had them). #14 only reads: with it
off the rows lose `conflicting_evidence` and `contested`; any stored markers stay on the nodes, written
by `SYNC_CONFLICT_MARKER_ENABLED` (not part of this profile).
