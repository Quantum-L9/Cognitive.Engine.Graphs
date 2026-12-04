<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [roadmap, distributed-intelligence, client-knowledge]
owner: engine-team
status: active
/L9_META -->

# Client Knowledge as the Intelligence Layer
## A distributed intelligence architecture for EIE, CEG and autonomous RevOps

**Concept record v1.1 | 3 December 2026**
**Status:** Operator vision captured; proposed architectural expression for downstream design. Not an implementation specification, development pack, admitted contract, or authorization to alter repositories.

**Primary systems:** [Enrichment.Inference.Engine (EIE)](https://github.com/Quantum-L9/Enrichment.Inference.Engine) and [Cognitive.Engine.Graphs (CEG)](https://github.com/Quantum-L9/Cognitive.Engine.Graphs).
**First proving ground:** [PlasticOS / IB-Odoo_19](https://github.com/cryptoxdog/IB-Odoo_19).
**Destination:** Autonomous RevOps, powered by continuously developing, client-specific intelligence rather than domain-specific engine code.

---

## 1. Executive concept

A client's knowledge base is an intelligence asset, not merely context for an LLM prompt or reference material for an enrichment provider. It contains the accumulated expertise needed to understand the client's industry, interpret operational evidence, evaluate commercial compatibility, and conduct informed business decisions.

EIE and CEG are complementary components of one distributed intelligence system. They should consume the same authoritative domain knowledge, apply different generic reasoning mechanisms, exchange attributed results, and collectively expand what the system knows and what it can do with that knowledge.

A client's CRM and ERP establish the actual business context: companies, facilities, products, offers, specifications, interactions, commercial relationships, transactions and outcomes. The KB supplies the industry meaning that connects and interprets those records. Together, these sources enable agents to act with expertise that would otherwise have to be reconstructed from an LLM's training or purchased repeatedly from external information providers.

The product vision is not a better plastic matcher, an enrichment service with more fields, or a collection of autonomous sales bots. It is a reusable intelligence foundation that can understand a client's business through its knowledge and operational graph, improve its understanding over time, and support autonomous commercial workflows.

**One client knowledge source. Two complementary intelligence engines. One collective intelligence outcome.**

The commercial agent, called MACK by the operator, is equally domain-independent. MACK is a name for a reusable mode of agency, not a PlasticOS-specific bot, a fixed persona, or a technical CTO role. It receives business objectives, selects and combines specialist intelligence capabilities as needed, and pursues authorized commercial results through the client's operational systems. The client supplies the knowledge, graph meaning, specifications, business policies and operational context; the generic agent and engines supply the mechanisms. The concrete sourcing scenario and the clarified agent model are preserved in sections 16–19.

**Revision note (v1.1):** Extends v1.0 with the operator's subsequent hypothetical sourcing scenario and explicit domain-neutral MACK model. All original knowledge architecture, source evidence, candidate roadmap distinctions and non-goals are retained. This is a concept revision, not a change to a live plan or implementation contract.

## 2. Operator intent and the decisions preserved

The following records the material intent expressed in the discussion. The quoted excerpts preserve the operator's wording, with repository names abbreviated in square brackets where necessary. The architectural details in later sections are a proposed expression of that intent, not all independently approved implementation decisions.

| ID | Operator intent | Architectural implication |
|---|---|---|
| V01 | "That is what should enable no domain knowledge in [CEG] itself." | Keep client-specific concepts, technical relationships, rules and policies outside generic engine implementation. |
| V02 | "A client provides KB’s that get turned into useful kg’s" | Client knowledge must become structured, connected, computationally usable knowledge, not just documents retrieved into prompts. |
| V03 | "when combined with CRM data" | Join domain understanding with real business entities and attributed operational evidence. |
| V04 | "can use it to run cheap inference too" | Exploit admitted KB facts and rules in EIE before paying for avoidable AI or external research. |
| V05 | "discover the remaining missing graphs (not just fields/values/nodes/edges)" | Discover missing coherent knowledge structures and reasoning patterns, not just populate an existing schema. |
| V06 | "one source of data 2 ways of using it that get combined to one end - REVOPS" | Both engines consume compatible views of the same knowledge; neither maintains a competing authoritative KB. |
| V07 | "for deal negotiation especially in my industry this knowledge is critical" | Support direct, contextual knowledge retrieval for commercial agents independently of the matching pipeline. |
| V08 | "a short query away" and "facts it can cite from a kb" | Expose bounded, low-latency retrieval of source-backed facts, conditions, exceptions and revisions. |
| V09 | "no hallucination no inference" and "no drift!" | Known-fact retrieval must not silently become speculative inference; provenance, applicability, revision binding and faithful citation reduce hallucination and drift. This is a design objective, not a promise of perfect truth or zero model error. |
| V10 | "without hitl approvals - that's the vision that's the goal that's the roadmap." | The mature system should execute routine commercial workflows autonomously under explicitly delegated authority rather than require case-by-case human approval. |
| V11 | "every client should have a deep KB" and "mine is the first use case" | PlasticOS is a reference domain and proof of generality, not a permanent product dependency. |
| V12 | "no dev pack - just organize and formalize the idea and concept" | Preserve the vision without changing the active development campaigns, freezing new contracts, or granting execution authority. |
| V13 | "mack can be a sales rep for any company"; "keeping Mack generic is the key to scaling Mack beyond Scrap Management." | MACK is reusable commercial agency; client-specific behavior comes from admitted client context rather than hardcoded industry branches. |
| V14 | ""mack" is just my way of referring to the agent that operates this way - as opposed to L CTO - could be Jane could be Q - to me it's Mack" | MACK identifies the operator's preferred name for a commercial agent pattern, not a required persona, technical governance role, or unique product implementation. |
| V15 | "The domain logic lives in the domain specs, the crm, the kbs and kg's" | Keep meaning, business policy and operational truth with their existing client-owned surfaces; keep mechanisms and commercial cognition generic. |
| V16 | "are intelligence specialists that reducs research and matching from hours to seconds using graphs!" | Seconds-level graph-backed research and evaluation are a product aspiration; measure actual latency, cost, completeness and reliability rather than infer them from graph availability. |
| V17 | "it can be a loop of several back and forth steps using different capabilities until mack gets the right data the right contacts the right details to act strategically" | Objective-directed, iterative specialist collaboration; not a fixed EIE-first, CEG-first or two-call pipeline. |
| V18 | "it'll drive not only intelligence but behavior itself" | CEG should evaluate and rank contextual actions using graph intelligence, in addition to evaluating entities and matches. The agent chooses and executes authorized actions. |
| V19 | "is the brain"; "is the muscle!!!" | EIE expands and interprets knowledge; CEG turns graph context into useful evaluations that inform commercial behavior. These are metaphors for complementary specialization, not exclusive ownership of all reasoning or permission to perform business effects. |
| V20 | "find me 10 loads a month we can add to our book of business right NOW.  Focus on suppliers east of the mississipi - each new customer should generate 1 load a month or more." | The input is an outcome-oriented business objective with a geographic constraint, recurrence and a per-new-customer minimum. The sourcing sequence is a hypothetical strategy, not a fixed workflow. |
| V21 | "calls should take seconds" | Fast specialist calls are a user-stated requirement in the target concept; concrete service-level budgets and cold-research latency remain unmeasured. |

The original emphasis on CEG remains important: the KB is a first-class knowledge layer for matching and agentic decision support. The later explicit verdict expands that original intent rather than reversing it: EIE should also exploit the same knowledge to maximize inference, synthesis and discovery capabilities.

## 3. The intelligence model

### 3.1 Three sources of knowledge

| Source | What it contributes | Authority boundary |
|---|---|---|
| Client domain KB | Concepts, classifications, technical facts, process windows, transformation pathways, business expertise, exceptions and guidance | The client/domain owner controls the source and what is admitted as established knowledge. |
| CRM/ERP and other operational systems | Actual identities, requirements, facilities, materials, negotiations, orders, prices, purchasing history and outcomes | The business record owner remains authoritative for its records. CEG is not a replacement CRM or ERP. |
| EIE and other attributed evidence producers | New evidence, extracted observations, inferred properties, hypotheses, discovered relationships and candidate knowledge structures | Preserve sources, confidence, evidence state and dependencies. A discovered claim is not automatically established domain truth. |

The knowledge source is logically unified, not necessarily one file or one physical store. Client KB ownership, operational truth, inference results and effective graph projections remain distinct. A copy, projection or cached result does not create an independent source of authority.

### 3.2 Four complementary activities

| Activity | Meaning | Principal system responsibility |
|---|---|---|
| **Knowing** | Retrieve what has already been established, without inventing a new fact. | CEG graph-backed retrieval; EIE can reuse the same admitted reference knowledge. |
| **Reasoning** | Apply known facts and rules to a particular entity, relationship, opportunity or decision. | EIE evidence inference and CEG relational evaluation, each within its ownership. |
| **Learning** | Acquire, revise, synthesize or discover knowledge that is missing, including new semantic structures. | EIE acquisition and interpretation; CEG identifies graph consequences and decision-relevant gaps. |
| **Acting** | Select and execute authorized actions toward a business objective; observe outcomes. | RevOps and the actual business effect owners, informed by both engines. |

Direct retrieval is not an inferior version of inference. When an answer is already in the KB, retrieval is the correct operation. A generic graph query, deterministic comparison or rule evaluation may use no LLM at all. Newly inferred conclusions must remain distinguishable from the premises that supported them.

### 3.3 Logical composition

```mermaid
flowchart TD
    KB[Client-owned knowledge base]
    OP[CRM, ERP and operational evidence]
    P[Reviewed knowledge representation and compatible projections]
    EIE[EIE: evidence, inference, synthesis and discovery]
    CEG[CEG: graph materialization, retrieval, reasoning and evaluation]
    REV[RevOps: objectives, policy, decisions and authorized effects]
    OUT[Observed commercial outcomes]
    KB --> P
    P --> EIE
    P --> CEG
    OP --> CEG
    OP --> EIE
    EIE -->|Attributed evidence and hypotheses| CEG
    CEG -->|Context and consequential knowledge gaps| EIE
    CEG -->|Facts, paths, matches, scores and explanations| REV
    EIE -->|Qualified evidence and unresolved uncertainty| REV
    REV --> OUT
    OUT --> OP
    OUT --> EIE
    OUT --> CEG
```

This is a logical architecture, not a deployment topology or a new transport contract. Inter-node exchange follows the existing governed Gate/SDK boundaries. It does not authorize direct database sharing, a new service, or a second graph store. The graph is CEG's computational representation; the original source remains available for exact citations and review.

## 4. Shared client knowledge: from KB to useful KG

The KB must retain its semantic richness during transformation. A polymer name or a list of grade descriptions is insufficient when the actual knowledge is about combinations of grade, process, application, condition, additives, contaminants, tests and exceptions.

### 4.1 What to preserve

- **Vocabulary and identity:** concepts, aliases, classifications, stable references, units and measurement methods.
- **Domain assertions:** physical or technical properties, product/process associations, qualified relationships and negative evidence.
- **Conditional expertise:** jointly necessary premises, ranges, exceptions, exclusions, applicability, directionality and limitations.
- **Evidence lineage:** source document and exact section, assertion identity, source revision, review status, validity interval, supporting observations and supersession.
- **Operational bindings:** the identities linking domain concepts with real facilities, products, material lots, opportunities, demands, interactions and transactions.

A KB record may be authoritative guidance for a domain without being evidence that an actual facility possesses a specific capability. A buyer archetype is not a real buyer demand. A typical property range is not a measured material property. An example price is not a current market quote. A technical threshold with unverified applicability is not an admitted legal or safety requirement.

### 4.2 Separate structure, knowledge and execution

The proposed common knowledge realization should preserve the distinction between three outputs:

| Output | Purpose |
|---|---|
| CEG native DomainSpec | Defines admitted graph ontology, typed entities and relationships, sync declarations, traversal, gates and scoring mechanisms. |
| Versioned knowledge data | Actual concepts, reference assertions, qualifications, relationships and source references materialized in the tenant graph. |
| EIE native domain specification and reference view | Defines evidence needs, enrichment hints and executable inference declarations appropriate to EIE's reasoning mechanisms. |

The source can be processed once into compatible consumer-specific views. The two specifications remain independently versioned and validated against their own native contracts. They do not need to be merged into one engine-specific schema. Shared meaning, identity, units, applicability and source revision must agree wherever the consumers rely on the same knowledge.

A generic source-normalization and knowledge-compilation capability is a candidate for investigation. Its location and exact interface are undecided. It should reuse existing authoring, domain admission, typed synchronization and validation capabilities rather than introduce a parallel semantic authority or imply a new dependency on the L9 Semantic Compiler.

### 4.3 Qualified and n-ary facts

A relationship such as "material X is suitable for process Y" often cannot be evaluated correctly without application, grade, contaminant level, equipment and certification context. Flattening a conjunction into independent binary edges can make unsupported combinations appear valid.

One candidate representation is a qualified assertion with role-linked participants and typed conditions in the existing property graph. Ordinary nodes and relationships can express such a structure without assuming a specialized hypergraph database. Use ordinary binary relationships for genuinely binary facts; represent a compound assertion only where flattening would lose meaning. Preserve conditions, exceptions, provenance and evidence dependencies as one coherent assertion.

Neither graph existence nor structural conformance proves that the claim is correct. Source review, currentness and applicable evidence remain separate.

## 5. CEG: the accessible computational intelligence layer

CEG should make a client's domain knowledge available through the same graph in which commercial entities and attributed evidence can be evaluated. It should exploit the graph in at least three ways.

### 5.1 Direct knowledge retrieval

An authorized CRM, sourcing or negotiation agent should be able to retrieve applicable domain knowledge in a short, bounded query. The answer should distinguish:

- the actual reference assertion and its source;
- the conditions and exceptions under which it applies;
- the effective knowledge revision and evidence status;
- relevant business observations, if requested;
- unresolved or contradictory evidence;
- any derived interpretation, separately labeled.

A lookup for established knowledge need not run an inference model, matching procedure or expensive research step. Structured results and exact source references should be usable directly by agents. Natural-language rendering may be helpful, but must not manufacture source claims or present inferred facts as retrieved ones. An absent or unauthorized result remains unknown/refused, not an invitation to fill the gap from model memory.

Prefer a governed read capability with bounded traversal, tenant authorization, result limits and reproducible source coordinates. A new standalone action is a candidate, not a locked API name; existing safe query surfaces should be evaluated before adding one. Unrestricted Cypher, raw cross-tenant graph access and unreviewed dynamic query execution are not implied by this concept.

### 5.2 Knowledge-grounded matching, scoring and decisions

The graph should combine domain knowledge with observed offer properties, buyer capabilities, real demand, historical transactions and commercial constraints. It should evaluate the applicable knowledge, not merely count matching CRM fields.

A candidate can be supported, conditionally compatible, unknown pending evidence, compatible through a supported transformation, or demonstrably incompatible under the relevant requirement. These are conceptual distinctions, not a new mandatory response enum. Ranking should preserve the difference between unknown and negative evidence, and between qualified technical possibility and confirmed buyer acceptance.

Respect the existing PlasticOS operator decision that polymer alone is sufficient to initiate a match. Richer knowledge must not quietly reintroduce form or dozens of other data points as universal request requirements. Technical incompatibility and decision-critical uncertainty can still affect a particular evaluation or an authorized commitment under admitted rules. The specific interaction with existing buyer-line form constraints needs proof, not assumption.

CEG owns generic graph-dependent derivation, eligibility, ranking and decision evaluation. It does not own plastics-specific freight economics, load-weight policies, offer terms, pricing truth or customer-specific business rules in its Python implementation. Odoo retains the business-specific calculations and authoritative operational records; CEG may use declared generic distance, comparison and scoring mechanisms.

### 5.3 Decision-relevant graph discovery

CEG should identify the relationship paths, evidence dependencies and missing knowledge structures that could change a meaningful evaluation. This is more useful than measuring completeness solely by populated fields.

For example, a missing material-transformation model might hide an entire buyer segment that is reachable through preparation or processing. CEG can identify the consequences of that gap, describe the discriminating evidence needed, and request further investigation from EIE. It should not claim that a hypothesized path exists before its premises are supported.

## 6. EIE: cheap inference, synthesis and knowledge expansion

EIE should reuse the same client knowledge to understand new entities and observations, extract evidence, infer plausible properties and relationships, and guide acquisition of information that would resolve important uncertainty.

### 6.1 Efficient reasoning order

1. Reuse valid existing observations and graph knowledge.
2. Apply applicable reviewed reference facts and deterministic rules.
3. Request relevant graph context or relational evaluation from CEG when needed.
4. Apply targeted model inference to unresolved ambiguity, preserving its evidence state.
5. Acquire external evidence when justified by the expected improvement to a decision and the authorized cost/budget.

The objective is not zero AI usage. It is to avoid purchasing the same intelligence repeatedly and reserve expensive inference or research for problems that cannot be resolved with available, admitted knowledge. Reuse should be keyed to relevant source/rule/evidence revisions so that corrections invalidate stale deductions.

### 6.2 Forward and backward inference

**Thermoformer example:** An observed PP thermoforming capability can be combined with admitted process and material knowledge to derive plausible melt-flow or density ranges and identify likely requirements. These are inferred ranges or hypotheses, not measured values or confirmed purchasing specifications. If the KB and observations suffice, the derivation can be deterministic.

**Decking example:** A known finished product can suggest several possible production processes, feedstock families and source streams. Profile extrusion and fractional-melt HDPE bottle-derived feedstock may be plausible branches. Other formulations may be valid. The system should retain alternatives, identify discriminating evidence and avoid turning a product category into a confirmed material acceptance record.

This is the practical distinction between forward deduction from supported premises and backward/abductive hypothesis generation from an observed outcome. Abduction should never be treated as proof that its preferred explanation is true.

### 6.3 Semantic kernel and hierarchical synthesis

The proposed EIE semantic kernel should enable reasoning in terms of shared concepts, evidence dependencies and meaningful structures, rather than disconnected scalar fields. Its scope is semantic interpretation, inference and synthesis, not canonical L9 authority resolution or graph-ranking ownership.

Hierarchical synthesis should preserve domain meaning. A grade may belong to a material family; a process may impose a set of jointly relevant requirements; a material capability may summarize observations with source dependencies. Abstraction should retain the original evidence, distinguish inheritance from aggregation and preserve uncertainty. Grouping fields by the pass in which they were acquired is not by itself meaningful semantic synthesis.

N-ary reasoning, where justified, must bind the actual participants and all required conditions together. Contradictions, exceptions, units, temporal applicability and alternative hypotheses must survive inference. Missing a necessary premise cannot be converted into successful conjunction merely by averaging confidence.

These are capability objectives. They do not authorize a new rule language, automatic activation of staged code, or replacement of the existing active inference engine.

## 7. Discovering what the system does not yet know how to represent

The intended intelligence evolution goes beyond graph completion. Distinguish at least four kinds of gap:

| Gap | Example | Appropriate response |
|---|---|---|
| Missing value/evidence | A known material has no measured melt index. | Retrieve or acquire evidence; preserve unknown if unavailable. |
| Missing instance/relationship | A known facility may operate a known process. | Discover the particular entity or relationship with evidence. |
| Missing coherent subgraph | The facility's product-to-process-to-feedstock chain is absent. | Discover and populate a qualified structure using already admitted concepts where possible. |
| Missing semantic pattern | The ontology cannot faithfully represent material transformations or conditional process eligibility. | Propose a bounded semantic extension, justify why existing representation is insufficient, and use the applicable admission authority. |

A missing graph is not necessarily a missing graph database. It may be a reusable subgraph, a group of linked assertions, a previously unrepresented relationship pattern, or a missing domain model. The architecture should not commit to physical graph partitioning merely because the conceptual knowledge has multiple parts.

The ambition is for the engines to recognize recurring explanatory gaps and propose structures that would make new classes of decisions possible. A useful loop is:

- CEG detects a material limitation or opportunity in a real evaluation.
- EIE investigates whether existing knowledge resolves the gap, or whether a new structure or evidence source is needed.
- Candidate knowledge is reconciled against sources, identity, constraints and existing meaning.
- Supported, authorized changes are materialized with provenance; speculative alternatives remain distinguishable.
- CEG reevaluates the original decision and measures whether the added knowledge actually helped.

This is not permission to invent facts, silently rewrite an ontology or modify production rules. Instance acquisition inside an admitted schema may be automated under policy. Expansion of semantic meaning or changes to authorized decision policy require their applicable authority. The system should be able to do autonomous discovery without being allowed to self-authorize every proposed change.

The optimization target is decision improvement relative to effort, uncertainty and acquisition cost, not maximum graph size. A new subgraph that cannot demonstrably improve a useful decision may be deferred.

## 8. Why this matters for negotiation and autonomous agents

A broker operating in CRM should have technical domain expertise at its fingertips, not only a list of possible buyers. For example, a buyer raises a melt-index objection to an HDPE offer. The agent requests the relevant process-fit guidance, its qualifications, the specific buyer's observed acceptance criteria, and the actual material measurements.

The historical PlasticOS KB contains a useful example: `HDPE_BLOW_MOLD_2025` records a melt-index reference window of 0.03–0.5 g/10 min, density window of 0.945–0.962 g/cm³, ESCR Condition B minimum of 200 hours and additional process guidance. These are **recorded historical reference claims**, not independently verified technical requirements for all HDPE blow-molding applications. See [S2].

After applicable guidance is reviewed/admitted, the agent can retrieve it directly. It can compare observed material properties with actual customer requirements, explain a supported technical position, identify the decisive missing test, or find an alternative buyer/process route. It must not represent a reference range as a lab result, a generic buyer profile as a commitment, or a general standard as applicable without evidence.

The same KB assertions used in a negotiation should also inform CEG matching and EIE inference. The system should not maintain incompatible versions of polymer knowledge in three different prompts or codebases.

Other uses include supplier qualification, offer composition, material substitution discovery, technical objection handling, sourcing, buyer segmentation, MACK assistance, product recommendations and commercial next-best-action evaluation. Domain knowledge is valuable even before autonomous effects are activated.

## 9. System boundaries and the autonomous RevOps destination

| Owner | Responsibility | Does not own |
|---|---|---|
| Client/domain owner | Domain knowledge, technical meanings, business definitions, review of knowledge and applicable policies | Generic engine implementation. |
| CRM/ERP (Odoo first) | Operational truth, actual requirements, commercial terms, economics, transaction lifecycle and authorized business effects | A second inference or graph-ranking engine. |
| EIE | Evidence acquisition, interpretation, entity resolution support, rule inference, synthesis, revision, missing-knowledge proposals and acquisition economics | CEG ranking/gating, self-admission of new domain law, confirmed business truth invented from inference. |
| CEG | Tenant graph materialization, graph-backed knowledge retrieval, relational reasoning, compatibility, matching, scoring, evidence-backed evaluation and decision-relevant gap identification | CRM/ERP ownership, hardcoded industry expertise, independent business-action authorization. |
| Gate/SDK | Governed inter-node communication, identity and transport boundaries | Domain intelligence or commercial ranking. |
| RevOps/consuming agents (MACK pattern) | Interpret assigned objectives, develop and adapt commercial strategy, select specialist capabilities, choose contextual actions under client policy, negotiate, coordinate authorized effects and track outcomes. | Self-granted authority, independent copies of domain truth, domain-specific hardcoding, replacement scoring engine, or technical CTO/governance duties. |

The final form is an autonomous RevOps pipeline in which discovery, qualification, inference, matching, scoring, action ranking, negotiation, follow-up, execution and learning operate as one continuous process. Routine commercial activities should not require human approval at each step once they are explicitly delegated and proven within the applicable policy and risk boundary.

Humans establish objectives, permitted effects, budgets, commitments, exception policy and limits. The system may act without repeated HITL approval inside that grant. It must stop or abstain outside the grant, on unresolved material requirements, or when an applicable policy demands escalation. A high score is not permission to transact. The current L9 authority model distinguishes bounded autonomy from self-expansion of authority [S17].

Operational outcomes should feed the system: actual buyer responses, accepted and rejected offers, reasons, conversion, fulfilled transactions and economic results. Separate evidence revision from statistical learning and policy changes. Do not treat an inferred fact returned from CEG to EIE and back as new independent corroboration. Learning must preserve provenance, counterevidence, attribution and withdrawal.

## 10. PlasticOS: the first substantive proving ground

A historical Odoo snapshot contains 23 v8.0 KB YAML files totaling 679,637 bytes [S1]. Most of that corpus is absent from the inspected current Staging tree; the historical source remains available. The prior inspection found three PP-related YAMLs in the current enrichment KB directory, including a template [S3]. This is not proof that the historical snapshot contains every KB the company ever produced, nor that all surviving files are approved or active.

| Corpus family | Knowledge leverage |
|---|---|
| Commodity and engineering polymers (HDPE, LDPE, LLDPE, PP, PET, PVC, ABS, EVA, HIPS, PA, PBT, PC, PMMA, POM, PPO, PS, TPE, TPU) | Material grades, property windows, quality, contamination, applications, conversion and process fit. |
| HDPE process-fit atoms and blow-molding standards | Multi-variable process conditions and application-specific technical guidance. |
| PP supersacs and Gaylord boxes | Product/source mapping, condition, reuse, processing pathways, downstream applications and buyer archetypes. |
| KB template and source metadata | Authoring structure and source context, not established business facts by themselves. |

The corpus includes different schema dialects, prose rules, source examples, confidence labels, regulatory references and technical thresholds. It needs normalization and proportionate review, not wholesale import into a live eligibility gate. The existing broker-intelligence semantic harvest already contains useful distinctions between reviewed expertise, candidate technical guidance, examples and unsupported business truth [S5].

The Odoo semantic kernel already supplies relevant operational concepts, including material observations and facility material rules with attribution, effective dates, evidence states and conflict/supersession information [S4]. It is a useful source of real business assertions and shared identity. Its existence does not prove that all those meanings have been projected into CEG or consumed by EIE.

PlasticOS should prove the combined intelligence using real knowledge from this corpus and representative operational data. It should not be embedded into either generic engine as a permanent dependency. A later materially different client/domain should demonstrate reuse without introducing client-specific engine branches.

## 11. Where this fits in the existing repositories

The following is a revision-bound source observation, not a runtime or release-readiness certification. It identifies likely reuse surfaces and the conceptual gaps motivating this record.

### 11.1 Cognitive.Engine.Graphs

| Existing surface | Relevance to the concept | Gap or qualification |
|---|---|---|
| Native DomainSpec and typed ontology | Declare client-specific graph behavior outside generic code. | A shallow operational ontology does not by itself express the full KB. |
| Node sync, taxonomy/child sync, relationship-evidence sync [S6] | Existing mechanisms for materializing typed knowledge. | The relationship-evidence row has a fixed evidence shape. Arbitrary qualified assertion payloads and a full KB revision lifecycle are not demonstrated. Investigate typed assertion nodes before widening transport. |
| Traversal, gates, scoring and match handlers [S7] | Evaluate graph-dependent constraints and rank candidates. | The PlasticOS design pack has polymer/form/capability and property checks, not a realized rich technical KB graph [S8]. |
| Advertised Gate actions [S9] | Current governed inter-node API: `match`, `sync`, `outcomes`, `resolve`, `health-assess`, `score`. | No separately advertised general-purpose knowledge retrieval action in the inspected registration contract. Existing safe read capabilities and Gate ownership must be checked before selecting a mechanism. |
| Graph inference trigger and gap prioritizer [S10] | Foundations for evidence-driven reevaluation and requesting missing information. | The inspected gap prioritizer is field-oriented; autonomous discovery of missing semantic subgraphs is not demonstrated. |
| M2 and M3 roadmap/campaign work [S11] | Evidence responsiveness and contextual action evaluation. | Necessary foundations, not proof of KB utilization or complete RevOps. |

Prefer realization through these native capabilities. Do not unpark HopRAG, CompoundE3D or other explicitly parked research subsystems merely to satisfy a new vocabulary for knowledge discovery. A genuine unmet capability, soundness evidence and the applicable decision would be required [S12].

### 11.2 Enrichment.Inference.Engine

| Existing surface | Relevance to the concept | Gap or qualification |
|---|---|---|
| Native EIE DomainSpec and typed sync compatibility [S13] | Declarative domain rules, evidence needs and compatible data projection to CEG. | Maintain separate versioned native artifacts, not a second independent knowledge authority. |
| Rule loader, active inference bridge and convergence controller [S14] | Low-cost deterministic derivation and multi-pass evidence reconciliation. | Reuse active mechanisms; general graph-structured inference and knowledge-source consumption need demonstrated support. |
| KB resolver [S15] | Selects limited KB fragments for enrichment prompts. | Inspected resolver expects keys such as `materialgrades` and `polymertype`, whereas historical KBs use other dialects, including `material_grades` and `_metadata`. Retrieval is largely short grade descriptions. Copying the corpus into this directory would not preserve its reasoning structure. |
| N-ary engine [S16] | Candidate mechanism for qualified multi-participant facts. | Staged/unwired. Inspected antecedent matcher accepts independently matching patterns rather than proving a general joint conjunction. Needs semantic evaluation, not flag flipping. |
| Hierarchical synthesis [S16] | Candidate mechanism for meaningful abstraction. | On the unreachable baseline; currently groups fields by acquisition pass. That is not yet a domain hierarchy or general semantic synthesis. |
| Schema proposer [S14] | Existing owner-bound field discovery and proposal foundation. | Missing structures and reusable subgraph patterns exceed the inspected field-oriented mechanism. |

The existing EIE cartridge model makes an important distinction: executable inference rules belong to reviewed domain specifications, not arbitrary reference YAML. A common KB should therefore feed compatible admitted declarations and reference views, not create a parallel inference dialect or bypass the effective reader.

## 12. Fit in the evolution roadmap

CEG's published evolution narrative already describes M1–M6 and collaboration with EIE [S11]. The following refinement is a proposed capability progression, not an approved renumbering, release commitment or addition to the current M2 campaign.

| Existing / candidate milestone | Meaning |
|---|---|
| M1: Graph foundation | Admit tenant specifications, materialize data, reason over native graphs and establish operational correctness. |
| M2: Adaptive graph intelligence | New, conflicting, corrected and withdrawn evidence changes graph conclusions, with recovery and no circular confirmation. |
| M3: Contextual action intelligence | Evaluate Action × Entity × Context using the existing generic evaluation machinery. The current source records campaign closure, with scoped flags/proofs and downstream obligations. |
| **Candidate M3.1: Client knowledge realization** | Recover and normalize client knowledge; materialize useful graph knowledge; expose direct, citation-backed retrieval; prove better technical matching. |
| **Candidate M3.2: Semantic inference and synthesis** | Both engines exploit the same KB through their native mechanisms, including justified qualified/n-ary reasoning and meaningful hierarchical abstraction. |
| **Candidate M3.3: Autonomous knowledge-structure discovery** | Discover useful missing subgraphs and semantic structures; close the decision-driven acquisition and reevaluation loop. |
| M4: RevOps enablement | Real consuming workflows connect evidence, contextual evaluation, business policy, authorized decisions/effects, decision replay and outcomes. |
| M5: Cross-domain intelligence | Integrate knowledge across business domains within authorized, semantically compatible boundaries. |
| M6: Collaborative autonomous RevOps | Repeatable client onboarding and isolated tenant intelligence, progressively operating without case-by-case HITL in authorized workflows. |

Direct knowledge retrieval and bounded knowledge-grounded matching need not wait for all advanced inference or autonomous structure discovery. These can yield value early, even in a read-only or observe-only consumer. Full RevOps should build on the knowledge capabilities its supported workflows actually require. Preserve current M2 scope and M3 closure; avoid making all speculative research a prerequisite for a useful product. Existing response-correlation/evaluation-coordinate obligations (GAP-4) remain downstream consumer-contract concerns.

The direction of travel is from data → knowledge → contextual decisions → autonomous business effects → observed outcomes → improved knowledge. It is not a mandate to create one new repository per stage.

## 13. What would establish the concept's value

These are conceptual success witnesses, not a test suite, delivery contract or schedule.

| Capability | Discriminating demonstration |
|---|---|
| Faithful retrieval | An authorized agent retrieves a known KB assertion with the exact source and applicability, without using a model to invent its content. Missing or contradictory knowledge is not fabricated. |
| Improved matching | Compare the same representative offers and buyers using operational data alone and then using the admitted KB. Show defensible ranking/eligibility improvements from additional knowledge, not changed unrelated inputs or artificially hardcoded answers. |
| Cheap inference | Infer a plausible requirement from an observed process using only appropriate KB knowledge, with the inference label and supporting sources intact; demonstrate actual avoided acquisition/model calls. |
| Qualified reasoning | A conclusion depending on multiple conditions holds only when the relevant conditions and participant bindings are supported. An exception or missing premise changes the result appropriately. |
| Structure discovery | Identify an absent coherent knowledge structure, show why existing fields/edges alone were insufficient, realize a supported representation through the appropriate authority, and demonstrate a decision improvement. |
| Adaptation | Correct or withdraw a knowledge assertion and show that unsupported conclusions cease influencing the result, independent observations remain intact, and historical decisions remain replayable. |
| Agent utility | An agent uses the same knowledge for negotiation and matching, citing the applicable source and distinguishing general guidance from confirmed customer requirements. |
| Domain neutrality | Repeat the core capability in a materially different industry or tenant without client-specific branches in the generic reasoning engines or the commercial agent's core cognition. Change the client knowledge, specifications, policy and operational adapters; prove isolation and independent knowledge lifecycle. |
| Objective-directed agency | Supply an outcome rather than a prescribed workflow. Observe the commercial agent selecting and repeating the relevant CEG and EIE capabilities as evidence changes, while preserving the original constraints. |
| Contextual behavior | Change a material observation or outcome while holding the objective fixed; show that the graph-backed evaluation appropriately changes the preferred action, without treating ranking as effect authorization. |
| Interactive specialist latency | Demonstrate seconds-level graph retrieval, ranking and evidence reuse on declared representative workloads. Report cold-provider latency, partial answers, timeouts, completeness and freshness separately from warm-path results. |
| Recurring commercial outcomes | In the sourcing scenario in section 17, measure qualified new recurring supply and realized incremental loads against the baseline, not lead lists, contact counts, or outreach alone. |
| Autonomous commercial value | Demonstrate a supported workflow operating within delegated authority, with attributable outcomes and measured improvements in decision quality, conversion, cost or latency relative to a named baseline. |

The intended benefit is compounding reuse of accumulated knowledge, richer decisions, reduced avoidable AI spend and more capable agents. The magnitude of improvement is a hypothesis to measure, not a guaranteed exponential gain. Track source fidelity, relevant knowledge retrieval, inference accuracy, coverage of decision-relevant paths, false positives/false exclusions, cost per useful decision and observed commercial outcomes.

## 14. Invariants, non-goals and unresolved decisions

### Principles to preserve

- Domain expertise belongs to the client, while the engines and the commercial agent own generic mechanisms. Reuse native configuration, synchronization, graph evaluation and inference before adding mechanisms.
- MACK is a reusable commercial agency pattern. Names, industry vocabulary, action catalogs, business policies, CRM and ERP bindings, and client context must not become fixed dependencies of its core cognition.
- Commercial objectives guide capability selection and repeated evaluation. A particular successful EIE–CEG call order must not become a mandatory pipeline.
- Seconds-level specialist responses are a product requirement to establish with evidence, not a reason to return unsupported claims or hide incomplete external acquisition.
- One logical knowledge authority; compatible consumer views; no independent diverging copies of source truth.
- Retain exact provenance, qualifications, evidence dependencies, validity, corrections and withdrawal. Never equate a confidence number with independently verified truth.
- Separate established reference knowledge, actual operational observations, derived evidence, hypotheses, policy and authorized effects.
- Preserve unknown, known-zero, negative, conflicting, stale and withdrawn evidence where applicable. Never clear observed truth merely because inference disappears. Prevent derived echo and confidence inflation.
- Prefer direct retrieval and deterministic reasoning when sufficient; use paid research or model inference only as justified.
- Do not cross tenant or source-owner boundaries, treat a graph as permission, or make a ranking result an authorization to act.
- Preserve historical decision evidence and revision-bound reproducibility. Do not claim currentness for a historical KB simply because it remains in Git.

### Deliberately not decided here

- The exact owner/location and schema of common knowledge compilation, source storage and source admission.
- The minimum representation for qualified assertions, rule dependencies and semantic hierarchies; whether existing native contracts suffice for each case.
- The precise safe knowledge-query API and whether an existing governed read surface can be reused.
- The mechanism for graph-pattern and ontology discovery, proposal evaluation and bounded automated admission; the review and authority policy for new kinds of knowledge.
- The exact inter-engine physical topology, caching strategy, version-binding and cross-domain composition mechanism.
- Activation or retirement of staged/parked subsystems, deployment settings, release sequence and commercial effect permissions.
- Actual technical validation of all historical KB claims, quality and licensing review where relevant, measured ROI and production readiness.
- The exact generic commercial-agent realization, objective persistence, action-selection policy, supported operational bindings, delegation limits and orchestration interfaces; no new MACK product topology or deployment is frozen here.
- Latency service levels, cache/freshness policy, external-provider limits and completeness tradeoffs; the scenario establishes the aspiration, not a production benchmark.

No development pack, source-code changes, new canonical L9 artifacts, implementation permissions, feature activation, publication, merge or deployment are included in this record. The current campaigns retain their existing scope. The concept is suitable as input to later architecture review, strategic planning and separately authorized realization.

## 15. Evidence and source coordinates

The original discussion included direct inspection of the recovered KBs, Odoo sources, CEG and EIE. The following pinned coordinates preserve the basis for the implementation observations. Repository revisions were rechecked on 3 December 2026. Source-level findings do not establish running configuration or complete implementation.

| Ref | Pinned source | Supports |
|---|---|---|
| S1 | [Historical PlasticOS v8.0 KB directory](https://github.com/cryptoxdog/IB-Odoo_19/tree/6a968134f2c1867a2135348efc99a2a78bde3abb/plasticos_inference_engine/knowledge_base_v8.0), prior [retirement PR #139](https://github.com/cryptoxdog/IB-Odoo_19/pull/139) | 23-file corpus inventory; historical recovery, not a complete source-of-truth assertion. |
| S2 | [HDPE process-fit atoms](https://github.com/cryptoxdog/IB-Odoo_19/blob/6a968134f2c1867a2135348efc99a2a78bde3abb/plasticos_inference_engine/knowledge_base_v8.0/plasticos_kb_process_fit_atoms_v8.0.yaml#L28-L51); [PP supersacs](https://github.com/cryptoxdog/IB-Odoo_19/blob/6a968134f2c1867a2135348efc99a2a78bde3abb/plasticos_inference_engine/knowledge_base_v8.0/plasticos_kb_pp_supersacs_v8.0.yaml) | Examples of qualified reference guidance and bidirectional reasoning. |
| S3 | [Current Odoo enrichment KB](https://github.com/cryptoxdog/IB-Odoo_19/tree/88c3b3006008001a7ada8cf17da3c2476fdbd3da/plasticos_enrichment/knowledge_base) | Remaining inspected reference files. |
| S4 | [Odoo semantic kernel](https://github.com/cryptoxdog/IB-Odoo_19/tree/88c3b3006008001a7ada8cf17da3c2476fdbd3da/plasticos_semantic_kernel), [polymer-only match decision](https://github.com/cryptoxdog/IB-Odoo_19/blob/88c3b3006008001a7ada8cf17da3c2476fdbd3da/docs/campaigns/11-30-26%20(last-mile)/odoo-pack/spec-match-material-polymer-only.md) | Operational semantics and existing match-input constraint. |
| S5 | [PlasticOS broker intelligence harvest](https://github.com/cryptoxdog/IB-Odoo_19/tree/88c3b3006008001a7ada8cf17da3c2476fdbd3da/docs/campaigns/future-add-ons/PlasticOS_Broker_Intelligence_Harvest_Integrated_v2) | Candidate expertise versus approved evidence distinction. Not proof of installation. |
| S6 | [CEG DomainSpec schema](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/config/schema.py), [sync generator](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/sync/generator.py#L978-L1190), [tenant/versioning](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/docs/contracts/DOMAIN_SPEC_VERSIONING.md) | Typed graph declarations, node and relationship data ingestion, identity/version boundaries. |
| S7 | [CEG handlers](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/handlers.py), [gate compiler](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/gates/compiler.py) | Existing evaluation surfaces. |
| S8 | [PlasticOS CEG design-pack specimen](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/tests/fixtures/design_packs/plasticos/spec.yaml) | Existing operational ontology and gates; specimen, not production-admission proof. |
| S9 | [CEG node registration](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/spec.yaml) | Advertised actions and query-surface observation. |
| S10 | [CEG gap prioritizer](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/health/gap_prioritizer.py), [graph inference trigger](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/engine/feedback/graph_inference_trigger.py) | Field-oriented gaps and evidence-triggered graph inference. |
| S11 | [CEG evolution roadmap](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/tree/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/docs/evolution) | M1–M6 destination and existing campaign scope. |
| S12 | [CEG parked subsystems](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/docs/PARKED_SUBSYSTEMS.md) | Existing exclusion boundary. |
| S13 | [EIE native DomainSpec](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/docs/contracts/EIE_NATIVE_DOMAIN_SPEC.md), [graph sync intents](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/docs/contracts/data/graph_sync_intents.md) | Distinct native contracts, evidence and transport compatibility. |
| S14 | [EIE inference bridge](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/engines/inference_bridge_adapter.py), [convergence](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/engines/convergence_controller.py), [schema proposer](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/engines/convergence/schema_proposer.py) | Existing rule execution, evidence revision and field-discovery foundations. |
| S15 | [EIE KB resolver](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/services/kb_resolver.py#L71-L214), [KB ownership README](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/kb/README.md) | Limited reference retrieval and rule ownership. |
| S16 | [N-ary engine](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/engines/inference/nary_inference_engine.py#L326-L358), [hierarchical synthesis](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/app/engines/convergence/hierarchical_synthesis.py), [reachability register](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/db2cf4bba9cb6f661f467c3ccf76b4fbb57b5f75/tests/compliance/test_module_reachability.py#L49-L115) | Staged/unreachable capability limitations. |
| S17 | [L9 canonical source registry](https://github.com/Quantum-L9/.github/blob/95015fcb19fa5125073d38b1f706088676853598/semantics/canonical_sources.yaml), [authority model](https://github.com/Quantum-L9/.github/blob/95015fcb19fa5125073d38b1f706088676853598/semantics/authority_model.yaml) | Existing authority separation and bounded autonomy; no new canonical meaning admitted here. |
| S18 | [Odoo buyer-demand model](https://github.com/cryptoxdog/IB-Odoo_19/blob/88c3b3006008001a7ada8cf17da3c2476fdbd3da/plasticos_semantic_kernel/models/buyer_demand.py), [supply-opportunity model](https://github.com/cryptoxdog/IB-Odoo_19/blob/88c3b3006008001a7ada8cf17da3c2476fdbd3da/plasticos_semantic_kernel/models/supply_opportunity.py), [CEG PlasticOS design-pack specimen](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/8d9a6b5625442e8f251cb7f263ee221a5fce22b2/tests/fixtures/design_packs/plasticos/spec.yaml) | Existing operational concepts and declared active-supply matching; does not establish a general prospect-discovery capability. |
| S19 | [Current authority registry](https://github.com/Quantum-L9/.github/blob/7ed3ac561c24443b4d687511beab8be940ef527f/semantics/canonical_sources.yaml), [current authority model](https://github.com/Quantum-L9/.github/blob/7ed3ac561c24443b4d687511beab8be940ef527f/semantics/authority_model.yaml) | v1.1 authority recheck at the then-current main commit; the retrieved registry and authority-model Git blob identities are unchanged from the prior observation (`0567d2848aac6263c2d3a33832ea55cc482224fe`, `b0337e8912470d76ae64a7cbd0bd95752384f7b2`). Not a producer-validated authority or projection receipt. |
| D1 | Operator's follow-up beginning "here's how i envision mack the scrap management ai broker operating - an example... a hypothetical." | Reference scenario, outcome, regional and recurrence constraints, illustrative materials, specialist calls, facility/contact discovery and seconds-level aspiration (V20–V21; section 17). |
| D2 | Operator's follow-up beginning "i love that nothing on this diagram is domain specific" and the accompanying diagram screenshot (`file_000000002f2c81f5a733032aa5f52d53`, `Screenshot 2026-12-03 at 8.04.35 PM.png`; displayed image depicts Business objective → MACK → CEG/EIE/Odoo above client knowledge and business evidence). | Explicit domain-neutral agent intent, specialist roles, variable collaboration loop and action-driven behavior (V13–V19; sections 16, 18–19). |

### Record limitations

This is a standalone conceptual record of the KB-focused exchange and the subsequent MACK scenario and clarification, informed by the preceding evolution discussion. The original v1.0 Markdown was reopened directly and used as the revision base; its SHA-256 is `ac26fd3c6ccaf787752d3289ac250eadb8ed9520b02361bd10ddc077d13774a5`. D1–D2 are the visible follow-up messages and the attached diagram, not an independently enumerated/exported full conversation. The source boundary is partial, so full donor coverage and independent reconstruction are not certified. Direct operator statements are separated from proposed realization mechanisms and source observations. The document does not certify the completeness of an independently exported conversation, each KB assertion, a producer-validated authority/projection receipt, semantic compilation, independent reconstruction, technical/regulatory accuracy, or runtime conformance. No target mutation or test execution was performed. The name, candidate M3 subdivisions, logical architecture and proof witnesses are author-proposed organization, not additional operator-approved frozen contracts.

---

## 16. MACK: reusable commercial agency, not a domain-specific bot

**Operator decision captured (V13–V19):** Keep MACK generic, just as EIE and CEG must remain generic. MACK is the operator's name for an agent that operates with commercial cognition and execution. Another client could name the agent Jane or Q. This is not the L CTO role, and the name does not establish a required implementation, product kind, persona or architecture primitive.

The scalable product is a reusable agent capable of accepting business objectives, working out a strategy, delegating intelligence requests, using the results in context and pursuing the outcome through the client's CRM or ERP. It is not a collection of industry-specific agents with different matching code or one scripted sales playbook per client.

### 16.1 The responsibility split

| Participant | Generic responsibility | Client-specific inputs |
|---|---|---|
| Commercial agent (MACK) | Interpret objectives, develop strategy, select capabilities, decide what to investigate or do next, communicate, negotiate, coordinate execution and monitor progress. | Objectives, client policy, approved action catalog, knowledge, commercial context, authority and operational bindings. |
| EIE | Acquire and qualify evidence, resolve uncertainty, infer using admitted knowledge, synthesize concepts and discover missing knowledge structures. | Domain inference rules, evidence needs, vocabulary, KB reference view, acquisition policy. |
| CEG | Retrieve applicable knowledge, traverse relationships, evaluate compatibility, match and score entities, evaluate and rank contextual actions, identify decision-relevant gaps. | Domain ontology, graph data, native evaluation declarations, attributed operational evidence. |
| CRM / ERP | Maintain business truth and perform permitted operational effects; supply client-specific financial, logistical and transaction calculations. | The actual client's records, workflows, products, customers, contracts and source-specific policies. |
| Gate / SDK | Provide the governed inter-node identity, authorization and transport boundary. | Admitted caller/tenant/capability bindings; no client-specific commercial ranking or workflow strategy. |

EIE as the **brain** and CEG as the **muscle** captures the operator's shorthand: EIE expands and interprets knowledge; CEG turns connected knowledge into actionable evaluation. Both perform reasoning. Neither metaphor makes EIE the owner of MACK's commercial strategy, nor CEG the executor of CRM effects. The agent is responsible for applying their combined intelligence to the assigned objective.

### 16.2 Domain-neutral by construction

```mermaid
flowchart TD
    OBJ[Business objective and constraints] --> A[Commercial agent: MACK / client-selected name]
    A <-->|Knowledge and decision evaluation| C[CEG: graph intelligence]
    A <-->|Evidence and knowledge acquisition| E[EIE: inference and research intelligence]
    A <-->|Business context and authorized effects| R[Client CRM / ERP]
    C <-->|Evidence and consequential gaps| E
    K[Client domain specs, KBs and KGs] --> C
    K --> E
    K --> A
    R -->|Attributed operational evidence| C
    R -->|Attributed operational evidence| E
    R --> O[Observed commercial outcomes]
    O -->|Progress and feedback| A
```

This is a logical, domain-neutral capability diagram. Every inter-node interaction is subject to the actual governed transport and access contract; the arrows do not prescribe direct network access, shared storage, unrestricted graph reads, or write permission. The original operator-endorsed diagram used Odoo as the first operational system. In the general case the CRM/ERP is a client binding, not an architectural constant.

The domain-neutrality test applies to **all three** intelligence participants: the same commercial agent, EIE and CEG should be reusable across different businesses, with domain behavior supplied through domain specifications, KBs, KGs, CRM/ERP context and declared business policies. Operational adapters may differ where the actual systems differ; their existence must not introduce plastics semantics into the generic agent or engines.

## 17. Reference scenario: acquire 10 new recurring loads per month

**Source:** D1, the operator's hypothetical. All quantities, relative profitability, candidate counts, company information and material decisions below are illustrative, not observed Scrap Management operating results. No outreach, CRM change, provider acquisition or transaction was authorized or performed by this concept record.

### 17.1 Objective, not procedure

The operator tells MACK:

> Mack, find me 10 loads a month we can add to our book of business right NOW.  Focus on suppliers east of the mississipi - each new customer should generate 1 load a month or more.

MACK acknowledges the objective and works out the means. The target is **10 incremental recurring loads per month** from new supplier customers east of the Mississippi, with at least one recurring load per month per new customer. The northeast is an illustrative subregion chosen during strategy development, not a replacement for the original geographic constraint. The number of new customers is not necessarily ten: fewer customers could meet the objective if each generates more than one recurring load. "Right NOW" conveys urgency in finding near-term opportunities; it is not evidence that actual supplier qualification or shipments can occur instantaneously.

### 17.2 The illustrative commercial strategy

| Step | Intelligence or action | Owner | Illustrative result / qualification |
|---|---|---|---|
| Understand the book of business | Query top buyers, purchased materials, delivery locations, transaction volumes and profitability. | MACK requests governed CEG/CRM context; operational economics originate from Odoo. | Film/MRP and PP supersacs are the highest-volume streams in the example. PC and acrylic (PMMA) loads in the northeast made five times what the others did in the hypothetical. The precise profitability metric and comparable baseline were not specified. |
| Identify a promising direction | Use existing buyer relationships, realistic additional demand, economic context and geography to select a sourcing strategy. | MACK | Investigate northeastern PC/PMMA suppliers while retaining the original business objective. Past purchases and margins do not prove spare buyer demand or future profit. |
| Discover suppliers | Request graph-grounded matching against the desired material/supply specifications and geographic region, using the client's available semantic knowledge. | CEG through Gate | Hypothetical return: ten best-matching potential PC suppliers in the northeast. A ranked prospect is not an active or committed supply opportunity. |
| Qualify facilities and contacts | Request the relevant contact roles at the relevant locations, actual products, processes, facility size and other necessary details for PC and PMMA manufacturing. | EIE, reusing knowledge and acquiring evidence only where needed | Hypothetical return: eighteen locations with requested details and contact information. A company can have multiple locations; plant-level capability must not be copied from its headquarters or another plant without evidence. |
| Reevaluate | Combine new evidence with existing demand, graph fit, source possibilities and Odoo-provided economic context; decide what is still missing. | MACK with CEG and EIE | Re-rank, narrow, broaden or repeat research as justified. Reassessment is a proposed consequence of the later iterative-loop clarification, not a claim that this extra call appeared in the original example. |
| Execute | Resolve and deduplicate records in Odoo; initiate authorized sourcing outreach, qualify real supply, negotiate and pursue the transaction. | MACK and Odoo | The operator's example ends with adding records and initiating outreach. Continued follow-up and negotiation are the intended commercial destination under delegated policy. |
| Track the outcome | Compare qualified recurring supply and fulfilled incremental loads with the objective. Update or revise the strategy as actual results arrive. | MACK, CRM/ERP, EIE and CEG | The campaign is not successful simply because ten companies were matched or eighteen contacts were found. Confirmed supply, commercial feasibility and actual business outcomes remain separate. |

The KB is the leverage behind the discovery. It can relate material families to products, processes, plausible scrap streams, processing routes and applications, allowing CEG to evaluate a potential supplier even if the CRM does not already label that supplier as selling PC or PMMA. EIE can use those same relationships and reviewed rules to infer likely capabilities cheaply, then verify decision-critical details such as the actual manufacturing site, whether commercially available scrap is generated, recurring quantity, material specifications and purchasing/sales contacts.

The result should remain attributable: generic process knowledge, observed company information, inferred scrap potential, confirmed supplier availability and completed business are different evidence states. Manufacturing a PC product does not prove that a plant generates sellable PC scrap, much less a recurring truckload. Likewise, a historical buyer transaction is not current buyer demand. Uncertain or unsupported premises should be visible in the result, not silently turned into favorable scores.

The example is an objective-driven composition of generic specialist capabilities; it is not a mandatory sequence, a real commercial forecast, or an executable operating instruction.

### 17.3 Relation to existing repository capabilities

- **CEG:** The inspected registration contract advertises match, sync, outcomes, resolve, health-assess and score [S9]. The PlasticOS specimen includes supply-opportunity-to-buyer-facility and buyer-demand-to-active-supply-opportunity directions [S8, S18]. That is useful groundwork, but a query for unknown or previously unqualified supplier prospects is not the same as finding an existing active supply opportunity. General contextual business queries, KB-backed candidate discovery and compatible evaluation semantics must be established through native capabilities; no new action name or duplicate ranking engine is selected here.
- **EIE:** The active convergence and native inference contracts [S13–S16] are relevant to evidence reuse, qualified inference, deadlines and budgets. Complete multi-company and multi-facility research, with current contacts and all requested details within seconds, has not been demonstrated by the inspected sources. Missing facility/contact evidence may require real external acquisition.
- **Odoo / other CRM-ERP:** Existing buyer demand and supply opportunity models [S18] provide useful operational identities. Odoo remains the owner of actual transactions, authoritative economics, freight/load-weight rules, and observed commitments. The client operational system and actual effects must not be duplicated in CEG or EIE.

## 18. Iterative specialist collaboration and action intelligence

The operator's clarification (D2, V17–V19) is a material extension: MACK chooses whichever capability advances its objective. It may call CEG, then EIE, then CEG again; use several EIE research steps before another evaluation; retrieve a KB assertion directly during negotiation; or use existing operational evidence without a research call. There is no required alternation and no requirement to call both engines for every decision.

A useful logical loop is **objective → contextual evaluation → identify uncertainty → acquire or infer evidence → reevaluate → select authorized action → observe outcome**. The loop is conditional. A known fact can be retrieved directly; a supported decision can proceed without unnecessary additional research; an unresolved important question can trigger further investigation. Each call should add relevant knowledge or improve the decision, rather than perpetually reprocess the same facts. Both engines may exchange evidence and consequential gaps under their existing ownership and transport boundaries; MACK retains the commercial objective and strategy.

As CEG advances from knowledge retrieval, entity matching and scoring into contextual action evaluation, it can influence not only what the agent knows but what the agent chooses to do. For the same opportunity, the best next action might be another targeted evidence request, a call, an email, an offer, negotiation of a term, follow-up, waiting or abstaining. The client defines available actions and commercial policy. CEG supplies their context-sensitive graph-backed evaluation; MACK selects and coordinates authorized behavior. A CEG ranking does not grant authority to send a message, commit funds, accept a contract, or bypass the client's business controls.

The semantic kernel should enrich this loop with meaningful concepts, dependencies, qualified relationships and synthesis, not require a new expensive initialization every time the agent makes a request. In the target architecture, admitted knowledge is already available to the relevant mechanisms; the agent activates or uses the appropriate capability for the task. The exact invocation, semantic-kernel owner boundaries, runtime admission and deployment state remain unresolved rather than implied by the hypothetical wording.

## 19. Performance and portability: the product-level success criteria

The user explicitly expects specialist calls to take **seconds rather than hours**. This applies to their practical value within an interactive commercial workflow, not to the time required to realize a deal. Graph materialization, reusable domain rules, accumulated evidence, bounded retrieval, selective refresh and parallel acquisition where supported can reduce avoidable work. The objective is to reuse and compute from knowledge rather than reconstruct it from an LLM or provider every time.

The following are author-proposed illustrative latency budgets from the follow-up discussion, not adopted service-level objectives or measured benchmarks:

| Capability | Illustrative target |
|---|---|
| Known KB fact retrieval | Under 500 ms |
| Business graph query | Under 2 seconds |
| CEG bounded candidate evaluation | 1–3 seconds |
| EIE reusable knowledge retrieval | Under 2 seconds |
| EIE deterministic inference | Under 2 seconds |
| EIE parallel fresh enrichment | First useful results in 5–15 seconds where providers and evidence permit; full verified completion may take longer. |

Measure representative request sizes, cohort size, relevant knowledge revisions, warm and cold cases, latency percentiles, acquisition cost, evidence freshness, accuracy and completeness. A partial answer, an unverified contact or a stale cached fact is not a completed qualified result merely because it was returned quickly. Do not promise all cold external research in a fixed number of seconds without evidence. Reuse valid knowledge, bound external work, and distinguish available evidence from remaining acquisition.

### 19.1 Portability witnesses

| Client | Objective | Client-provided expertise | Generic specialist application |
|---|---|---|---|
| Scrap Management | Add recurring, commercially feasible supply | Polymers, process fit, material specifications, buyer/supplier graph and logistics constraints | Discover manufacturing sources, qualify capabilities, evaluate materials and commercial actions. |
| Industrial equipment distributor | Acquire suitable equipment customers | Machine specifications, applications, tolerances, facility constraints and customer requirements | Discover plants and needs, evaluate equipment compatibility and pursue qualified sales actions. |
| B2B software company | Acquire enterprise customers | Product capabilities, integrations, deployment constraints, qualification policies and account history | Discover relevant accounts and decision-makers, evaluate fit and rank actions. |

These additional industries are proposed examples, not existing clients or validated deployments. The essential witness is the same MACK cognition and generic EIE/CEG mechanisms operating on different domain knowledge and operational bindings. No plastics-specific branches are needed in the generic components. The agent name can change without changing this architecture.

### 19.2 Downstream placement and scope preservation

The scenario supplies a reference product outcome for the existing evolution roadmap (section 12). Knowledge realization provides the source-backed expertise for negotiation and matching; semantic inference and discovery extend it; M2 evidence adaptation and M3 contextual action evaluation provide complementary foundations; M4 combines these capabilities with real commercial workflows; M5/M6 extend reuse across domains and clients. No milestone, ordering, scope, release, or implementation obligation is changed by this document. Proposed M3.1–M3.3 remain candidates. The precise capability dependencies, latency requirements, authority model and implementation surfaces are matters for later bounded architecture/planning work.

**Revision integrity:** The material additions are grounded in D1–D2 and identified follow-up interpretations, with V13–V21 recording the operator's statements. Existing concepts and evidence are retained from v1.0. This is an edited conceptual Markdown record rather than a new canonical semantic artifact or execution pack. No full independent transcript, independent reconstruction, validated authority/projection receipt or runtime proof was available; no such certification is claimed.

---

## 20. Architectural north star

**The client supplies the expertise. The engines supply generic mechanisms for knowing, reasoning and learning. The graph connects this intelligence to real business context. Agents use that intelligence to achieve authorized commercial objectives.**

EIE and CEG should jointly make client knowledge increasingly useful, reusable, accessible and complete. The system should discover more than missing data: it should discover missing structures of knowledge that enable better decisions. The same reference facts must be available for negotiation, inference, matching and contextual action evaluation, without independent reinterpretations of source truth.

PlasticOS is the first real proving ground for this architecture. Autonomous, evidence-grounded RevOps across isolated clients and business domains is its destination, not an already-demonstrated capability.

**Build the commercial agent once. Teach it many businesses through client-owned knowledge, domain specifications and operational context. Give it EIE and CEG as complementary, generic intelligence specialists. Give it objectives rather than procedural instructions. Let it call those capabilities repeatedly as needed and use their results to choose authorized behavior. Measure success by actual commercial results.**

The operator's metaphor is a useful shorthand: EIE is the brain that expands knowledge; CEG is the muscle that converts connected knowledge into decision and action evaluations. MACK directs the combined intelligence toward the objective. The client supplies the expertise and the authority to act. PlasticOS is customer zero, not the definition of the platform.
