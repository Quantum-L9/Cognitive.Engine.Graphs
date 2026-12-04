<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [roadmap, distributed-intelligence, mack, revops]
owner: engine-team
status: active
/L9_META -->

# Quantum distributed intelligence | Concept and evolution roadmap

**Consolidated edition 1.2** | 3 December 2026
**Status:** Operator vision and proposed strategic direction. Not an admitted strategic plan, frozen implementation architecture, development pack, or execution authorization.

**Read this first.** This roadmap synthesizes the two intact documents accompanying it: the concept v1.1 and the subsequent Blue Sky strategic audit. Neither source has been rewritten. Their pinned evidence describes the inspected revisions, not a claim about today's runtime or current campaign state.

## 1. Destination

Build a generic, objective-driven commercial agent (MACK) backed by two reusable intelligence specialists. A client supplies its expertise, domain specifications, knowledge base and graph, operational data, policy and permitted effects. EIE expands and interprets evidence and knowledge. CEG makes that knowledge accessible, relationally useful and actionable through matching, scoring, ranking and contextual action evaluation. MACK chooses and combines capabilities as needed, pursuing authorized business outcomes rather than following a fixed sequence of calls. PlasticOS is the first substantive reference domain, not a permanent dependency.

**One source of client knowledge; two complementary engine views; one evolving intelligence outcome.**

The three distinct intelligence concerns are knowing (retrieve established expertise), reasoning (apply knowledge to context), and learning (discover or correct knowledge). Autonomous commercial agency consumes all three. Direct fact lookup must not depend on generating a new answer from a model; inferred knowledge remains distinct from established knowledge and observed operational truth.

```mermaid
flowchart TD
    O[Business objective] --> M[MACK: objective-directed commercial agency]
    M <-->|Governed capabilities| E[EIE: discover, infer, synthesize]
    M <-->|Governed capabilities| C[CEG: retrieve, match, score, evaluate]
    E <-->|Attributed evidence and decision-relevant gaps via Gate| C
    K[Client-owned KB, domain specs and knowledge graph] --> E
    K --> C
    R[Client CRM / ERP: records, economics, policy and outcomes] --> E
    R --> C
    M <-->|Authorized operational actions and outcomes| R
```

Logical responsibility diagram only. No new physical shared database, direct cross-node transport, runtime service, or binding is implied. See concept sections 3, 9 and 16-20 and audit sections 3-5.

## 2. Strategic choice from the Blue Sky audit

Use P2, shared knowledge realization through compatible native engine views, as the recommended trajectory. P1 (bounded CEG knowledge retrieval) is the smallest valuable slice and fallback within P2. P3 (qualified inference, meaningful hierarchy, and discovery of consequential missing knowledge structures) follows demonstrated need. P4 (objective-driven commercial agency) can begin in read-only or observe-only form where actual prerequisites support it; broader execution follows evidence and delegated authority. P0 (finish only the existing roadmap) remains useful for protecting active scope, but does not satisfy the larger vision. Reject P5 (premature unified intelligence runtime, duplicate engines or universal knowledge platform).

The comparison, ordinal scoring, assumptions, cost and complexity penalties are retained verbatim in audit sections 8-9. Those scores are analyst judgments, not quantified Strategic Value, commercial measurement, or a proof of product readiness. The audit's strategic recommendation stabilized, but its formal convergence status is **partial**.

## 3. Capability roadmap and evidence boundaries

The existing M1-M6 evolution narrative remains the reference. The M3.1-M3.3 placements are proposed refinements, not an approved renumbering, schedule, or expansion of current campaigns. Each row below describes a capability boundary and the evidence needed before claiming it. A later proof depends only on the earlier capabilities it actually consumes; this is not a mandatory serial queue.

| Form | Intended capability | Evidence required / progression condition |
|---|---|---|
| M1: Native graph foundation | Tenant-specific native graph realization and evaluation | Correct admission, identity, graph materialization, isolation, supported queries and reproducibility. Preserve existing contracts. |
| M2: Adaptive graph intelligence | Evidence changes cause justified changes in conclusions | Relevant withdrawal, conflict, no derived echo, recovery and integrated reevaluation proof. Finish current authorized obligations without absorbing new KB scope. |
| M3: Contextual action intelligence | Evaluate Action x Entity x Context using native machinery | Preserve the recorded closed campaign and its actual limits, including default-off flags and downstream consumer/replay obligations. No assumption of deployment. |
| Proposed M3.1: Shared client knowledge realization | Recover reviewed knowledge, provide citation-backed lookup, improve CEG matching and enable cheap EIE inference from the same meaning | A single source-bound assertion supports all three uses; compare against the operational-data-only baseline and preserve applicability, units, identity and provenance. No domain code added. |
| Proposed M3.2: Semantic inference and synthesis | Realize meaningful qualified/n-ary inference and knowledge hierarchies | A real relation requiring jointly necessary premises is not faithfully expressible by a simpler mechanism. Prove correct role binding, qualifier separation, missing-premise refusal and evidence lineage before activating staged mechanisms. |
| Proposed M3.3: Decision-driven knowledge discovery | Discover consequential missing subgraphs and genuinely absent semantic patterns | Show a material decision gap, rule out existing sufficient representations, support the discovered structure, resolve admission, and demonstrate improvement. No self-admission or graph-growth KPI. |
| M4: Supported RevOps workflows | MACK combines intelligence, strategy and authorized commercial effects | Actual consumer interfaces, replay coordinates (including GAP-4 where applicable), correct effect owner, no duplicate effects, attributable progress/outcomes, and relevant M2/knowledge evidence. |
| M5: Cross-domain intelligence | Combine meaningful knowledge across compatible business domains | Demonstrate a materially different domain and a decision that depends on multiple compatible domain contexts; preserve source and tenant boundaries and generic mechanisms. |
| M6: Collaborative autonomous RevOps | Repeatable onboarding and authorized autonomous workflows across clients | Independent tenant lifecycle and isolation; real operational binding, observed outcomes, workload-level latency/cost/quality evidence and delegated authority for routine commercial effects. |

**Inspection baseline, not live status:** the audit records CEG main `8d9a6b5625442e8f251cb7f263ee221a5fce22b2` (M2-L7 recovery #659 merged), CEG #660 (joint retraction CEG half open at `bc4732641786aa3cd2805444213e0f927fc79ebb`), EIE main `db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75`, and global authority root `7ed3ac561c24443b4d687511beab8be940ef527f`. M3 closure is bounded, not proof of full M2, production activation or end-to-end commercial readiness. Refresh affected evidence before any later execution decision. See audit sections 2, 4, 10, 15 and 18.

### Dependency logic

```mermaid
flowchart LR
    M1[Native graph foundation] --> M2[Adaptive evidence]
    M1 --> M3[Contextual action evaluation]
    M1 --> K1[Shared knowledge realization: M3.1 candidate]
    K1 --> K2[Qualified semantic reasoning: M3.2 candidate]
    K1 --> K3[Decision-driven structure discovery: M3.3 candidate]
    K2 -. when needed .-> K3
    M2 -. relevant lifecycle proofs .-> K1
    K1 --> M4[Supported RevOps]
    M3 --> M4
    M2 --> M4
    K2 -. when used .-> M4
    K3 -. when used .-> M4
    K1 --> M5[Cross-domain intelligence]
    M4 --> M6[Collaborative autonomous RevOps]
    M5 --> M6
```

Direct read-only knowledge retrieval need not wait for full M2, a universal semantic kernel, or structure discovery. Mutable derived knowledge and changing evaluations require the relevant adaptive lifecycle proof. Preserve current M2 scope and M3 closure. A bounded read-only MACK pilot may run alongside later research only when its actual contracts and authority suffice. These are proposed dependencies, not an admitted plan graph.

## 4. The first high-leverage proof

Select a client-reviewed source assertion from the historical PlasticOS KB (for example, an HDPE blow-molding process-fit atom or a reviewed PC/PMMA manufacturing pathway). Establish the source revision, conditions, units, provenance, actual applicability, and a discriminating counterexample. The historic corpus is a donor, not automatically true or approved operational knowledge.

- **Knowing:** An authorized agent obtains the exact stored technical guidance and source, with applicable conditions and exceptions, without a model reconstructing the fact.
- **CEG reasoning:** Two candidates with the same basic material but different relevant process constraints receive appropriately different evaluations, using the same admitted assertion. Preserve the decision that polymer alone is sufficient to begin matching. An unknown optional property is not automatically a rejection.
- **EIE inference:** The same KB supports a plausible property/capability conclusion or evidence need with explicit derived provenance, avoiding unnecessary research/model calls. An inferred range is not a lab measurement or a customer's confirmed requirement.
- **Adaptation:** When a decisive source or premise changes or is withdrawn, the dependent evaluation is corrected without erasing independent observed truth or historical decision evidence. Demonstrate the relevant M2 lifecycle before claiming ongoing adaptation.
- **Semantic frontier:** If an existing representation loses jointly necessary conditions or collapses qualifier-distinct facts, show the exact counterexample. Add a new mechanism only when existing native structures fail that witness. If the existing representation suffices, do not expand the architecture.
- **Value:** Compare decision quality, source fidelity, false exclusions/positives, model/provider calls, cost, and latency against the simpler baseline. Later repeat in a substantially different domain with no new domain-specific engine or MACK code.

This is a conceptual witness, not a test plan or instruction to implement. It combines concept sections 4-8 and 13 with audit sections 6, 9-10 and 17. Resolve audit U1-U3 before freezing the first implementation architecture, U4 for dependent adaptive behavior, and U8 for formal L9 alignment/admission. See the full audit unknown register for remaining proof requests.

## 5. Reference commercial outcome: MACK

The original hypothetical is preserved in concept section 17. The objective is ten additional recurring loads per month from new suppliers east of the Mississippi, with at least one load per new customer per month. MACK evaluates buying history, deliveries, available demand and economics; identifies attractive material segments; uses CEG to discover and rank plausible suppliers; uses EIE to identify actual sites, relevant contacts, manufacturing processes and missing evidence; and reuses both engines iteratively until there is sufficient support to act. It performs authorized CRM/outreach and subsequent negotiation through the operational owner, measures actual recurring loads and adjusts to the remaining shortfall.

PC/PMMA, the fivefold historical profit example, ten candidate companies and eighteen sites are illustrative, not actual business evidence. The number of companies need not equal the number of loads. Potential sources are not confirmed suppliers. CEG ranks within represented candidate coverage; EIE may need to discover previously absent sites. Launching outreach is not achieving the commercial objective. Odoo owns authoritative freight, load economics and operational records; the generic engines consume the relevant attributed facts and declarations.

MACK's name is optional. The reusable agency model, objective-driven selection and ability to exploit client-provided expertise are not. No fixed alternating call order, new agent hierarchy or PlasticOS-specific agent implementation is implied.

## 6. How to measure success without confusing it with activity

| Concern | Evidence to observe |
|---|---|
| Fact access | Correct, applicable citation-backed retrieval, missing/contradictory assertions handled explicitly |
| Intelligence | Useful ranking changes attributable to added knowledge, correct qualified inference, evidence dependencies preserved |
| Acquisition efficiency | Avoidable AI/provider calls, cost per accepted useful fact and cost per useful decision compared with a named baseline |
| Performance | Seconds-level target on declared graph and deterministic workloads; measure latency percentiles, freshness, completeness, warm/cold paths and time to verified result separately |
| Adaptation | Correct updates/retractions, no derived echo, replayable decisions and correct recovery |
| Portability | Same generic code path under materially different client knowledge, specifications, policy and operational binding, isolated tenants |
| Agency | Objective-directed iteration, authorized action, no duplicate effect, attributable outcomes and progress toward actual business goal |

The numeric service budgets in concept section 19 are proposals, not measured SLAs. No claims of exponential improvement, commercial adoption, guaranteed correctness or demonstrated cost savings are implied.

## 7. Non-negotiable boundaries and next decision

Preserve client-owned domain meaning and business truth, independent engine contracts, Gate-mediated inter-node communication where applicable, source identity and revision, explicit uncertainty and support, owner-controlled admission and scoped authorization. CEG evaluation does not itself authorize business action. Routine HITL is not the destination; delegated autonomy is. Do not treat speculation or feedback as independently verified knowledge.

Do not build a third intelligence engine, universal knowledge runtime/compiler, duplicate matching or action-ranking platform, fixed EIE-CEG orchestrator, cross-tenant knowledge pool, unrestricted graph-query endpoint or domain-specific MACK simply to realize this vision. Keep parked subsystems parked absent a separate owner decision. No new canonical semantic owner is selected. See concept section 14 and audit sections 7, 12-16 for the full rationale, conflicts and unknowns.

**Next highest-leverage decision:** agree on the smallest client-approved knowledge slice, its authoritative source, the three required uses (retrieval, CEG evaluation, EIE inference), and the native seams that can preserve its meaning. Resolve genuine missing representations and ownership only when the reference proof exposes them. Then route a bounded architecture review; do not start implementation from this document alone.

## 8. Source documents and integrity

| Document | Use it for |
|---|---|
| [Concept v1.1](Client_Knowledge_and_Distributed_Intelligence_Concept_v1.1.md) | Operator intentions V01-V21, client KB inventory, architecture, MACK, reference scenario, source coordinates, scope and unresolved questions |
| [Full Blue Sky audit](blue_sky_strategy__client_knowledge_eie_ceg__2026-12-03.md) | Evidence-bound repository diagnosis, six path alternatives, scorecard, recommendation, conflicts U/X registers, adversarial counterexamples, proof requests and partial convergence |

This index is a derived roadmap view of the supplied documents, not a new strategic or semantic authority. It preserves the audit's conditional proposals and historical coordinates. No fresh repo audit, independent reconstruction, canonical projection validation, mechanical semantic compilation, deployment proof, or change to an active plan is claimed by this editorial consolidation. The source identity recorded by the audit was checked against the supplied concept.

The source bodies are unchanged, but the committed files are not byte-identical to the supplied artifacts. Admission made two transformations (commit `c1edc3c`): it added the required C-18 `L9_META` header to each file, and it stripped seven trailing-space Markdown hard breaks that the repository's whitespace hook rejects. Removing the header alone therefore does not reproduce the original hash.

| Document | Original supplied artifact (identity only) | Committed repository file (verify against this) |
|---|---|---|
| `Client_Knowledge_and_Distributed_Intelligence_Concept_v1.1.md` | 77,024 bytes; SHA-256 `b0c81510d09b5a2c2fdcdf810b1eac8069dec9a9956c868d15868f2b57a7da59` | 77,204 bytes; SHA-256 `5466df58e25a8066d7722df5aea992596d3539cd97b01cd18e4efe07196525d4` |
| `blue_sky_strategy__client_knowledge_eie_ceg__2026-12-03.md` | 60,113 bytes; SHA-256 `0b23560c9fc8e68884c535b0114be40a15915a9da014b8a7bb0c83de123a2734` | 60,285 bytes; SHA-256 `ebec73f1e2b771c74d7b66f6ad6081336c20427d86e42120932e52c697666a91` |
