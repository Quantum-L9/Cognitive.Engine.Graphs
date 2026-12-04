<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, roadmap, revops, multi-tenant]
owner: engine-team
status: active
/L9_META -->

# CEG evolution roadmap

**Destination:** CEG fully enables supported RevOps workflows and useful intelligence across business domains for multiple isolated tenants, working collaboratively with EIE and the consuming workflow owners.

**Document baseline:** 2 December 2026. CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`. Both main branches were rechecked for this roadmap. This is a proposed repository-local capability roadmap; its publication does not admit new runtime contracts, launch campaigns, activate flags, or certify a completed milestone. The Action Graph campaign (M3) closed on 3 December 2026; its outcome is recorded in [M3](M3-CONTEXTUAL-ACTION-INTELLIGENCE.md#outcome-ceg-action-graph-realization-closed-2026-12-03). The current campaign is [CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/).

## Why this folder exists

The operator requested that CEG's milestone forms be documented in the repository, ending in full RevOps enablement plus cross-domain intelligence for multiple tenants and domains in collaboration with EIE. Agents should be able to recover the destination, current evidence, responsibility split and exact completion conditions without reconstructing chat history.

This folder owns that capability-evolution narrative. Existing product contracts own executable meaning, native specifications own declared domain behavior, and actual evidence owns readiness claims. Campaign scheduling, task state and strategic-plan admission remain with their existing owners. The folder is not a second task tracker or a replacement global plan.

The root [ROADMAP.md](../../ROADMAP.md) routes here and retains its earlier MVP roadmap as historical context. Older intelligence briefs and research roadmaps describe ambitions and previous implementations; use the [source index](SOURCE-INDEX.md) to distinguish them from current source and the explicit parking/retirement decisions.

## Milestone forms

Each form defines what the system can do, who owns the work, and what evidence would demonstrate completion. Numbers describe a capability progression, not six mandatory sequential projects or software release versions.

| Form | System capability | Current evidence-based status | Completion means |
|---|---|---|---|
| [M1 — Native graph foundation](M1-GRAPH-FOUNDATION.md) | Admit a tenant's native specification, materialize its graph, and evaluate entities through declared paths, gates and scores. | Substantial implementation exists. Required live deployment and consumer evidence are not certified by this source inspection. | Reproducible, source-backed graph evaluation with correct identity, unknown handling, supported writes and tenant isolation. |
| [M2 — Adaptive evidence and graph reasoning](M2-ADAPTIVE-GRAPH-INTELLIGENCE.md) | EIE revises evidence; CEG revises graph consequences; material gaps guide bounded acquisition. | Partially integrated. Core EIE convergence and CEG evaluation exist; selected bridges are opt-in; withdrawal, recovery and complete consumption require proof. | New, contrary and withdrawn evidence produces the expected downstream evaluation, without echo or unsupported conclusions surviving. |
| [M3 — Contextual action intelligence](M3-CONTEXTUAL-ACTION-INTELLIGENCE.md) | Evaluate Action × Entity × Context, including hard constraints, uncertainty and an explicit abstention alternative. | **Campaign CEG-ACTION-GRAPH-REALIZATION closed 2026-12-03** (PRs #649–#653; combined-revision receipt verdict pass on `main` `e2f4513b`). A18 holds only with four default-off flags; A20 is handler-only; GAP-4 is a downstream obligation; no production activation. [Outcome](M3-CONTEXTUAL-ACTION-INTELLIGENCE.md#outcome-ceg-action-graph-realization-closed-2026-12-03). | The existing CEG mechanism produces a usable, explainable and reproducible action evaluation. |
| [M4 — RevOps enablement](M4-REVOPS-ENABLEMENT.md) | A real consuming workflow connects evidence, action evaluation, policy, decision history, permitted effects and observed outcomes. | Target form. Relevant engine components exist; full RevOps integration and measured value are not established here. | Supported workflows operate through their actual owners, replay correctly, and demonstrate defined value against a named baseline. |
| [M5 — Cross-domain intelligence](M5-CROSS-DOMAIN-INTELLIGENCE.md) | Evidence from different business domains contributes to one useful, traceable evaluation within an authorized boundary. | Target form. A composite tenant ontology is a plausible configuration-first route, not a demonstrated completed capability. | A decision depends correctly on at least two business domains, including changed/withdrawn premises and explicit semantic compatibility. |
| [M6 — Collaborative RevOps platform](M6-COLLABORATIVE-REVOPS-PLATFORM.md) | Repeatable EIE–CEG–RevOps operation across supported tenants and business domains, with independent lifecycle, isolation and observable outcomes. | Final target form. Current tenant mechanisms are a foundation; fleet readiness and final integration are not proven. | M4 and M5 are demonstrated across declared supported tenant/domain profiles, with independent upgrades, recovery, replay and workload-level service evidence. |

The original three-generation explanation is preserved: Generation 1 corresponds to M1; Generation 2 to M2; Generation 3 begins with M3 and becomes operationally complete through M4–M6. The later forms make the newly stated multi-domain/multi-tenant destination explicit. They do not retroactively widen AG-01–04.

## Dependency logic

```mermaid
flowchart TD
    M1["M1: Native graph foundation"] --> M2["M2: Adaptive evidence"]
    M1 --> M3["M3: Contextual actions"]
    M1 --> M5["M5: Cross-domain reasoning"]
    M2 -->|"Required adaptive proofs"| M4["M4: RevOps enablement"]
    M3 --> M4
    M4 --> M6["M6: Collaborative platform"]
    M5 --> M6
```

- M3 can begin with admitted, fixed synthetic graph facts. Completion of all M2 research or feedback capabilities is not a prerequisite for the deterministic Action Graph witness.
- M4 requires the M2 behavior its actual supported workflow relies on. A workflow that claims continuous adaptation must prove withdrawal and recovery; a bounded observe-only proof must not claim that wider readiness.
- M5 semantic design and proof definition can proceed independently. Runtime acceptance still needs M1's identity/projection boundary and every adaptive behavior the selected case uses. Shared schemas and handlers remain coordinated write surfaces.
- M6 combines product, cross-domain and fleet-operating proof. Two small tenants can expose isolation defects; that is not evidence of arbitrary scale.
- Tenant isolation, source ownership and Gate transport apply from M1 onward. They are not postponed until M6.

## Stable responsibility split

| Owner | Owns | Does not gain ownership merely from this roadmap |
|---|---|---|
| Source systems and domain owners | Operational truth, authoritative outcomes, business definitions, units and economic policy. | CEG or EIE becoming the accounting/ERP system of record. Freight, weight thresholds and plastic-specific economics remain with Odoo/domain owners. |
| EIE | Onboarding/proposals, evidence acquisition, attribute-inference lifecycle, evidence qualification, acquisition budget and per-run stopping. | CEG ranking policy, commercial action permission, or a duplicated graph evaluator. |
| CEG | Native graph projection, relationship-dependent computation, graph eligibility, declared features, scoring/ranking and evaluation evidence. | A second enrichment dispatcher, general workflow executor, CRM writer or universal semantic authority. |
| RevOps / consuming workflow | Action catalog/materialization meaning, business objective, action policy/approval, frozen decision, effects through owning applications, and decision-bound outcomes. | A second ranking engine or authority to replace source facts with predictions. |
| Gate / Gate SDK | Registered inter-node transport and packet lineage. | Direct peer bypass or business policy ownership. |

“Inference” covers different operations: EIE manages evidence and attribute derivations; CEG computes graph-dependent implications and can produce bounded graph findings. Existing CEG scalar helpers are implementation observations, not a mandate to duplicate EIE logic. The current CEG enrichment-acquisition controller is retired; preserve that retirement. [Sources S04–S08](SOURCE-INDEX.md#s04)

## Resolve what multi-domain and multi-tenant mean

**Current native identity is strict:** packet tenant = CEG `domain.id` = native pack directory = Neo4j database name. EIE's native `name` equals the same tenant. EIE and CEG have independent native artifacts and versions, connected through their actual compatibility contract. No runtime tenant/domain alias is currently admitted. [S02](SOURCE-INDEX.md#s02)

| Meaning | Roadmap treatment |
|---|---|
| Many customers using the engines independently | Required. Preserve independent native pairs, identities, stores, evidence, budgets, models/weights where applicable, and operational lifecycle. |
| One customer reasoning across sales, finance, supply, operations or other business subject areas | Required target. First test multiple typed entities/relationships in that tenant's existing native ontology. A business subject area need not become another runtime `domain.id`. |
| One customer independently selects several native packs/databases at runtime | Open architecture question. Require a concrete limitation of the current single native-pair representation before selecting composition or changing identity/routing. Do not add a hidden `domain_id` mapping. |
| Customers share private evidence, embeddings or learned state with each other | Not implied by this request. Optional future collaboration needs an explicit purpose and separate owning decision. The current ban on cross-tenant KGE embedding sharing remains. |

In this roadmap, “collaborative” primarily means EIE, CEG and consumer/domain owners working together. Cross-domain intelligence is required; unrestricted cross-tenant intelligence sharing is not. This is an explicit interpretation of the operator's wording, not a newly granted sharing permission.

## Definition of the final form

M6 is complete only for a declared supported envelope: named tenant/domain profiles, capabilities, actions, workloads and service expectations. Within that envelope:

1. EIE supplies qualified, revision-bound evidence through compatible reviewed native artifacts.
2. CEG derives useful graph consequences across the relevant business domains, preserves uncertainty, and evaluates contextual alternatives with honest explanations.
3. The consumer controls action permission and records reproducible decisions, effects and outcomes.
4. Changed and withdrawn evidence reaches the final evaluation; historical decisions remain reproducible against their original evidence and versions.
5. Multiple tenants operate with isolated identities, data and lifecycle. A change or failure in one tenant does not silently change another tenant's semantic state.
6. Actual outcomes demonstrate the declared benefit and operational reliability. Claims of calibrated probability, causal uplift or financial ROI require their own appropriate evidence.

This is full RevOps enablement by the graph engine and its collaborators. It does not require CEG to absorb every collaborator, turn on every dormant subsystem, or solve arbitrary intelligence for all possible domains.

## What remains fixed

- Preserve the scoring-first Quantum Match POC. Its evidence-priority score is a separate contract from contextual action evaluation; no PlasticOS coupling is introduced.
- AG-01–04 and A01–A22 stay preserved in M3 as the closed campaign's acceptance record. Existing release-remediation work and later product work retain separate scopes.
- Prefer configuration and current machinery. A new engine mechanism needs a failing witness and the actual owner's decision.
- Parked HopRAG/KGE research remains parked. A flag, a roadmap bullet or a copied donor schema does not authorize activation.
- Scope-changing runtime contracts, tenant identity, domain-specific logic, production operations and externally owned effects require their existing owners. This documentation does not grant execution authority.

## How milestone status is maintained

For each claim, retain the exact code and native-spec revisions, input/evidence identity, environment and feature configuration, expected result, actual result and consumer boundary. Source presence, a test definition, an executed isolated test, a real integrated run, deployed behavior and measured value are separate levels of evidence.

Update a milestone's baseline when new source evidence changes it. Mark it achieved only when its required exit evidence is satisfied for the declared envelope. A blocked mandatory proof stays blocked; recording the blocker closes reporting, not the capability. Attach or link accepted evidence at the real owning campaign/PR/receipt rather than copying untraceable green summaries into the table.

No timelines, staffing estimates, performance thresholds or completion percentages are invented here. The owner of each consuming workflow must define its dataset, baseline, measurement window and thresholds before acceptance execution.

**Immediate next move (updated 2026-12-03):** the M3 native Action Graph proof is done (see the M3 Outcome). The current campaign is [CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/): its [census](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md) and its first changed-then-withdrawn evidence proof ([FIRST-PROOF.md](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/FIRST-PROOF.md)). An M5 cross-business-domain case is still to be defined.

*Superseded wording, kept for history:* execute the already scoped M3 native Action Graph proof. In parallel, define one M2 changed-and-withdrawn evidence witness and one M5 cross-business-domain case; neither silently becomes a prerequisite for the bounded M3 experiment.

## Successor framing (proposed 2026-12-04, additive)

A proposed domain-neutral successor to this roadmap is in
[SUCCESSOR-DOMAIN-NEUTRAL.md](SUCCESSOR-DOMAIN-NEUTRAL.md). It reframes M4–M6 around generic
decision loops, with RevOps and L9 as parallel reference applications, and points to campaign
[CEG-DOMAIN-NEUTRAL-DOGFOOD](../campaigns/ceg-domain-neutral-dogfood-12-04-26/START_HERE.md).
CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE closed on 2026-12-04
([CLOSE.md](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md)); the
"current campaign" references above predate that close. This section adds and corrects by
pointer only. Until the successor is admitted, the text above remains the recorded roadmap.
