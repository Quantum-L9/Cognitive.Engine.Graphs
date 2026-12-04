<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, first-proof, evaluation-protocol, flywheel]
owner: engine-team
status: active
/L9_META -->

# First proof — CEG evaluates improvements to CEG (evaluation protocol)

**What this is.** The pre-registered protocol for the first recursive dogfooding proof. It
covers lanes S1–S5 of [SUCCESSOR-CAMPAIGN.md](SUCCESSOR-CAMPAIGN.md). It is a design: no test,
pack or flag changes in Phase 0.

**What this is not.**

- A favorable graph evaluation is not authorization to execute anything.
- Graph correlation is not proof of causation.
- A green integration test is not a demonstrated strategic improvement.
- More graph functionality is not demonstrated leverage.

## 1. Subject and question

- **Subject:** a frozen, validated snapshot of Cognitive.Engine.Graphs and its immediate
  dependencies, materialized in its own L9 tenant through native CEG mechanisms (S1, S2).
  The dependencies are the repositories CEG consumes or is consumed by through declared
  contracts: Gate, EIE, Topology, Meta-Injector, the CI core. The exact list is fixed in S2
  from compiled evidence, not from this document.
- **Question:** given the objective "unlock the most downstream CEG and L9 capability", the
  snapshot's world state, the declared constraints and the available evidence, what does the
  graph support among the candidates below?

## 2. Candidates

| Id | Candidate | Source |
|---|---|---|
| C0 | **No intervention.** This is the abstention alternative, evaluated like any candidate (the A14 pattern). | required |
| C1 | Resolve relationship-evidence withdrawal (M2-L9 / DQ-3) | [CENSUS.md](CENSUS.md) §A |
| C2 | Resolve GAP-4 evaluation coordinates | CENSUS.md §A |
| C3 | Establish durable Topology→CEG synchronization (Track C) | [DECISION-WORLD-MODEL-OWNERSHIP.md](DECISION-WORLD-MODEL-OWNERSHIP.md) |

Adding a candidate is allowed, for example GR-1 subject-anchored impact. The addition must
happen before pre-registration (§4) and be recorded by the verifier. Nothing may be added after
results are seen.

## 3. Two kinds of result, kept apart

| | Graph-derived evaluation | Formal Strategic Value assessment |
|---|---|---|
| Produced by | CEG `match` over the snapshot | The Strategic Value owner, through the admitted `l9.projection/strategic-value@1` (architect-mode composition `sha256:d7134b03…`) |
| Contains | Eligibility, gate exclusions with failed gates, per-dimension values with knownness, weighted contributions, evidence refs, missing evidence, order **or** tie **or** abstention | Qualitative strategic value under the admitted semantics |
| Status | Evidence | A judgement that may cite the graph-derived evaluation as one input |

S3 produces only the left column. No document in this campaign may present a graph-derived
order as a strategic value rating.

## 4. Pre-registration (committed before S3 runs)

Recorded in S1's lane evidence and signed by the **independent verifier**: an agent or person
who did not author the S1 pack or S2 snapshot and who is not the campaign CTO.

1. **Independent baseline.** The verifier's own evaluation of C0–C3 from direct investigation
   of the repositories, without CEG.
   - Form: a partial order. Ties, abstention ("C0 is best") and "insufficient evidence" per
     candidate are all allowed.
   - Record the cost: tool calls, tokens, wall time.
2. **Expected graph consequences** for each sensitivity witness in §5, stated as consequences,
   not as a ranking.
3. **The question set Q** for the flywheel measurement (§7), its answer key written from
   source by the verifier, and the cost-reduction threshold the §7 claim rule uses.
4. **The intervention outcome metric** that S5 will measure for whichever candidate is later
   authorized. One metric per candidate, fixed now.

**No predetermined winner is required.** A valid S3 outcome is any of: a strict order, ties,
C0 ranked first, or some candidates reported with insufficient evidence. The proof fails only on
an *unjustified* outcome, meaning one that contradicts the snapshot's evidence or the
pre-registered consequences.

## 5. Sensitivity and invariant witnesses (real Neo4j, flags on in tests only)

| Witness | Change | Required consequence | Ranking change required? |
|---|---|---|---|
| W1 relevant evidence | One related fact changes. Example: the DQ-3 cross-owner decision node moves from `undecided` to `decided`. | The pre-registered justified consequence follows. Example: C1 passes the `executable_now` gate, and its readiness dimension becomes known. | **No.** Only the stated consequence. |
| W2 irrelevant evidence | A fact outside every candidate's traversal changes | Every candidate's score, knownness, exclusions and order stay identical | No |
| W3 controlled ranking | A fixture variant, marked controlled, adds dependency edges so that one candidate's warranted reach exceeds another's. Every candidate's own scalars stay fixed. | Order reverses exactly as the added evidence warrants (the A11 pattern) | **Yes, in this controlled witness only** |
| W4 known-zero vs unknown | One candidate has a declared zero cost; another has unknown cost | The zero is a known contribution. The unknown is `missing_evidence`, not zero. | No |
| W5 tenant isolation | The L9 tenant and a commercial fixture tenant coexist | Neither tenant's facts, communities or scores affect the other | No |
| W6 determinism | Same frozen snapshot, same request, different insertion order | Identical rows and order | No |
| W7 abstention | All candidates have negative or unknown net utility | C0 is returned first, or the evaluation abstains | No |

Flags used, in tests only:

- `match_consumer_knownness_missing_evidence_enabled`
- `match_consumer_evidence_refs_enabled`
- `match_gate_exclusion_diagnostics_enabled`
- `match_consumer_weighted_contribution_enabled`

All four default off (`engine/config/settings.py:572-590`). No production default changes.

## 6. Limitations that every S3–S5 result must state

| Limitation | Effect on this proof |
|---|---|
| **GAP-4** (evaluation coordinates). `engine/handlers.py:1984` mints a fresh `query_id`; `scoring_meta.weights_used` echoes only request overrides. | Reproduction relies on a caller-side record: request, flags, effective weights, `get_domain` `served_revision`. A spec swap between the two calls cannot be detected. Results are reproducible by the campaign, not provable from the response alone. |
| **M2-L9** (no relationship-evidence withdrawal). `engine/sync/generator.py:1409-1426` is MERGE with `ON CREATE SET`. | Relationship evidence cannot be retracted within a snapshot. A revision requires a new snapshot in a fresh database. W1 changes node facts, not relationship withdrawal. |
| **Snapshot, not world model** | No claim of currentness, completeness or retirement. The snapshot has no scope coverage, because the Topology Packet carries none (DECISION-WORLD-MODEL-OWNERSHIP.md §3). |
| Curated facts | Candidates, findings and decision nodes come from campaign records, not from Topology. Every such fact carries an `evidence_ref` to its record and is marked `curated`, separately from `compiled` facts. |

## 7. Flywheel measurement (S4): does consuming CEG beat direct investigation?

Four arms. Each uses the same model, budget, question set Q and repository read access.

| Arm | Tools |
|---|---|
| i. Direct investigation | Repository reads and search only |
| ii. Direct + Meta/Topology | i, plus `l9-topology impact` / `claims` on the same compiled packet |
| iii. Direct + CEG | i, plus the S3 `match` views over the snapshot |
| iv. Direct + Meta/Topology + CEG | ii, plus the S3 `match` views over the snapshot |

Two distinct questions are answered, and reported separately (operator direction 2026-12-04):

| Comparison | Arms | Question |
|---|---|---|
| **Replacement** | iii vs ii | Does CEG, used instead of the existing Meta/Topology investigation tooling, do better? |
| **Incremental** | iv vs ii | Does CEG, added to the existing Meta/Topology tooling, add value beyond it? |

Both are measured whenever S4 runs. Neither result implies the other: CEG can fail to replace
Meta/Topology and still add incremental value, or the reverse.

**Metrics**, scored against the verifier's answer key:

- correctness: precision and recall of named dependencies, blockers and evidence gaps;
- unsupported claims;
- agreement with the independent baseline's partial order;
- cost: tool calls, tokens, wall time.

The one-off snapshot build cost (S1 + S2) is reported separately and amortized over the stated
number of later uses. It is never hidden.

**Claim rule.** "Arm X beats arm Y" means X is either:

- more correct than Y at no greater cost; or
- equally correct, with a cost reduction at or above the threshold the verifier
  pre-registers in §4. This document sets no default threshold.

| Claim | Holds only if |
|---|---|
| **Replacement leverage** | iii beats both i and ii |
| **Incremental leverage** | iv beats ii |

Each claim is recorded on its own as demonstrated or not demonstrated. **Demonstrated leverage**
for the purposes of Track C, Track E and [DEPENDENCY-ORDER.md](DEPENDENCY-ORDER.md) means at
least one of the two claims holds; the record names which. If neither holds, the result is
**no demonstrated leverage**. That is a valid result, and it stops Track C and Track E for the L9 domain until a new hypothesis is admitted.

## 8. Intervention and verification (S5)

1. The CTO coordinates one intervention, separately authorized by the operator. The graph
   evaluation does not authorize it.
2. The intervention is chosen from a recorded `match` (`match_id` kept), so its outcome can be
   written through the existing `outcomes` action (`engine/handlers.py:4668`). This is
   configuration-only. `RESULTED_IN` is hard-coded (CENSUS.md GR-6), and that is accepted
   for now.
3. The independent verifier measures the pre-registered outcome metric against the
   no-intervention baseline (C0's predicted state). The verifier reports the actual
   contribution, including zero or negative.
