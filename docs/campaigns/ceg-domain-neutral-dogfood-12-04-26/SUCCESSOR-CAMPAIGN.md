<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, successor, lanes, gmp-phase-0]
owner: engine-team
status: active
/L9_META -->

# Smallest executable successor — CEG-DOMAIN-NEUTRAL-DOGFOOD

**Status:** Proposed. No lane may start before the operator admits this successor (S0).
Each lane below is a GMP Phase 0 specification. Each lane's own Phase 0 TODO plan is locked
when the lane launches.

**Scope rule.** Track A is the whole executable successor. Tracks B–E are routed obligations,
pulled only by evidence from Track A. See [DEPENDENCY-ORDER.md](DEPENDENCY-ORDER.md).

## S0 — Admission (operator)

- Admit this successor and its evaluation protocol ([FIRST-PROOF.md](FIRST-PROOF.md)).
- Name the independent verifier.
- Decide how to record the never-formalized "CEG-M2B-EVIDENCE-INTEGRITY" lanes (#664, #665):
  close them, or fold them in here. See [CENSUS.md](CENSUS.md) §A.

## S1 — L9 reference domain pack (first executable lane)

| | |
|---|---|
| **Objective** | A domain-neutral pack that models repositories, capabilities, contracts, findings, cross-owner decisions, candidate interventions and their relationships. It must pass CEG native admission. |
| **Location** | `tests/fixtures/design_packs/l9-org/` (`domain.id: l9-org`; the directory name is the tenant lookup key and must be a legal tenant id, so not `l9_org`; CTO answer 2026-12-04) (`DESIGN_PACKS_ROOT`, `tests/fixtures/domain_contracts.py`). Never under `tests/fixtures/domains/`, which takes no product pack (AGENTS.md 2026-11-13). Never production-published in this campaign. |
| **Reuse first** | Read `tests/fixtures/design_packs/repo-as-agent/spec.yaml` (legacy, `activation: dormant`) and the AG fixture `tests/fixtures/action_graph/action-proof/spec.yaml`. Copy structure, not commercial or legacy semantics. |
| **Modelling constraints** | Use edge direction so required gates are outbound one-hop traversal gates (CENSUS.md GR-4). Express reach as candidate-anchored bounded traversal (`*1..N`, N ≤ `max_hop_hard_cap`). Add two match directions: `executable_now` (gate: every required decision node is `decided`) and `strategic_unblock` (no decision gate). C0 is a modelled candidate. |
| **Materially different reasoning** | A committed unit test asserts, through the existing `match` compilation, reasoning the commercial `action-proof` fixture does not perform: candidate-anchored multi-hop dependency reach, and a gate on an organizational decision state that `executable_now` carries and `strategic_unblock` does not. Label or vocabulary difference alone is not the acceptance (operator direction 2026-12-04); a vocabulary-disjointness check may accompany it as supporting evidence only. Legitimate domain semantics are not distorted to manufacture a difference. |
| **Tests** | `tools/validate_domain.py --complete` on the pack. Admission unit test with the pack active in a test root. Domain-neutrality acceptance (`tests/unit/test_domain_neutrality_acceptance.py` pattern). |
| **Exit** | Pack admitted. FIRST-PROOF §4 pre-registration is committed and signed by the verifier. **Zero `engine/` diff.** |
| **If the engine diff cannot be zero** | Stop the lane. File the deficiency as `generic-repair`, with: the failing admission or compile evidence, why configuration cannot express it, the smallest domain-neutral change, the flag name, and the Ask First trigger if `engine/config/schema.py` or a handler signature is touched. The operator routes it as a separate Track B lane. A workaround in pack or fixture data that misrepresents the domain is not allowed. Zero engine diff is a test of domain neutrality, not a reason to hide a real engine deficiency. |

## S2 — Frozen validated snapshot

| | |
|---|---|
| **Objective** | Compile source-backed facts for CEG and its immediate dependencies. Materialize them in the L9 test tenant through native `sync` only. |
| **Compile (read-only, outside all repositories)** | For each subject repository: `l9-meta-injector` `npm run repository-model -- <repo> --name <name> --revision git:<sha> --out <scratch>`, then `l9-topology compile-packet --input-bundle <rmp> ...`. Record every input SHA, the packet `semantic_hash` and the `SHA256SUMS`. The on-disk packet `l9-meta-injector/docs/evidence/11-20-26/l9-topology-packet/` does not cover CEG, so CEG must be compiled. No commit lands in Meta or Topology. |
| **Lower** | A deterministic mapping from Topology `repository-records` and `edge-records` to `sync` batches. Rows must have `{entity_type, batch}`, edge rows need `evidence_ref`, `source_ref`, `assertion_status`, `polarity`, and batches are ≤ 500 (`engine/sync/generator.py:1088-1100`). Curated facts (findings, decisions, interventions from campaign records) carry `evidence_ref` to the record and are marked `curated`. The mapping and its output batches are committed as test fixtures under the S1 pack. No engine code. |
| **Materialize** | `init_schema`, node `sync`, then relationship `sync` on testcontainers Neo4j Enterprise ≥ 5.7 (needed for the per-type `(_tenant, evidence_ref)` constraint, `engine/handlers.py:5638-5645`). |
| **Snapshot identity** | Off-engine. A manifest of batch digests, source packet hashes, a per-node property digest and a per-edge type/endpoints/`evidence_ref`/property digest, and a read-back count by label and type, all in lane evidence. This takes the place of the missing generic snapshot id (CENSUS.md §C). |
| **Exit** | Read-back matches the manifest exactly **by content, not only by count** (operator direction 2026-12-04): for every node, its label, id and a digest of its stored properties; for every edge, its type, both endpoint ids, `evidence_ref` and a digest of its stored properties, each equal to the manifest entry. Counts by label and type are necessary but not sufficient. A replay is idempotent for edges. Zero `engine/` diff. Option A semantics: no currentness, completeness or retirement claim. |

## S3 — Evaluation on the snapshot

| | |
|---|---|
| **Objective** | Produce the graph-derived evaluation of C0–C3 and witnesses W1–W7 (FIRST-PROOF.md §5) on real Neo4j. |
| **Mechanisms** | `match` only, with the four AG-04R flags on in tests. Exclusion diagnostics, knownness, evidence refs and weighted contributions per row. |
| **Exit** | Every witness meets its pre-registered consequence. The evaluation result (order, ties, abstention or insufficient evidence) is recorded with a caller-side reproduction record. The GAP-4 and M2-L9 limitations are stated. |

## S4 — Agent consumption and flywheel measurement

- Run FIRST-PROOF.md §7, arms i–iii, and arm iv as pre-registered in [lanes/VERIFY/QUESTIONS.md](lanes/VERIFY/QUESTIONS.md) §1. Measure and report the replacement comparison (iii vs ii) and the incremental comparison (iv vs ii) separately, as that file defines them (operator direction 2026-12-04). They are reported alongside the §7 claim-rule verdict and do not change it.
- **Exit:** the claim-rule verdict is recorded: leverage demonstrated, or not demonstrated.
- Planner and GAR receive the S3 result only as qualified alternatives (graph-derived evaluation). Strategic Value assessment remains theirs.

## S5 — One authorized intervention, independently verified

- Runs only after S4. Requires a separate operator authorization naming the intervention.
- The CTO coordinates; the owning lane implements, under its own GMP run.
- The verifier measures the pre-registered outcome metric (FIRST-PROOF.md §8).
- If the intervention is C1 or C3, it is cross-owner, and the owner decisions in [DEPENDENCY-ORDER.md](DEPENDENCY-ORDER.md) come first.

## Launch order

S0 → S1 → S2 → S3 → S4 → S5.

S1 and S2's compile step can overlap once S0 has admitted the successor. The lowering step needs the S1 ontology.

**Recommended first executable lane: S1.**

## Non-goals (whole campaign)

- No new repository, ranking engine, orchestrator or ingestion service.
- No production flag activation.
- No change to frozen interfaces.
- No change to another repository.
- IdeaOS hydration is not activated (ADR-112 R05).
- Completed campaigns are not reopened.
- Quantum Match stays scoring-first.
- EIE keeps acquisition and research budgets. Planner, GAR, CTO, source-system, execution and assurance boundaries are unchanged.
