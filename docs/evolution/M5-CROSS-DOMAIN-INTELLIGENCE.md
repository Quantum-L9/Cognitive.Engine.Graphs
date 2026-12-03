<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, milestone, cross-domain]
owner: engine-team
status: active
/L9_META -->

# M5 — Intelligence across business domains

**Milestone: proposed; not declared achieved.** Metadata describes the document only. Read the [roadmap](README.md). Evidence baseline: CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`.

## Purpose and form

A decision can use relevant relationships across business subject areas inside an authorized boundary. For example, an account evaluation may depend on sales intent, operational capacity and a finance-owned restriction. CEG combines their graph consequences while each source/domain owner retains the meaning and authority of its facts. EIE acquires and qualifies missing evidence across those sources.

The result must be measurably different from evaluating each subject area alone. More labels or a larger graph do not establish cross-domain intelligence. This milestone contributes to the [final collaborative platform](M6-COLLABORATIVE-REVOPS-PLATFORM.md) while preserving [M1 isolation](M1-GRAPH-FOUNDATION.md).

## Baseline and status

The native schema can declare multiple node/edge types, evaluation directions, gates and scoring dimensions in one specification. That makes one tenant-owned ontology a plausible first realization for several business subject areas. It does not prove a concrete cross-domain use case or automatic composition of independently versioned ontology modules. [Ontology](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/schema.py#L321-L366) · [DomainSpec](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/schema.py#L1827-L1854)

Current native identity explicitly binds one customer to one spec and database. A business subject area is therefore not automatically another native `domain.id`. Runtime tenant-to-domain/database aliases are prohibited by the present contract. [Identity contract](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/contracts/DOMAIN_SPEC_VERSIONING.md#L81-L126)

**Status:** configuration primitives exist; a source-backed cross-business-domain evaluation and its consumer benefit remain unproven here.

## CEG responsibilities

- Represent the necessary entities and relationships faithfully within the admitted native contract.
- Evaluate declared relational paths and constraints across the relevant subject areas.
- Preserve identity, temporal validity, units and evidence origin through the evaluation.
- Prevent an irrelevant or unauthorized context from supplying a favorable score or satisfying a constraint.
- Explain which cross-domain inputs changed eligibility or relative rank, to the extent supported by the actual consumer contract.

## EIE/cross-owner dependencies

EIE handles source acquisition, evidence qualification, inference and controlled publication. The actual graph-return contract distinguishes findings accepted by EIE from findings consumed or producing an improved result; a cross-domain loop must preserve that distinction. [EIE return contract](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_return_intake.md#L114-L140)

Domain owners define relation meaning, identity reconciliation, units, precedence and business constraints. RevOps chooses the commercial objective and allowable action; Gate carries inter-node communication. Finance, freight or other domain economics must come from their owners rather than being invented inside generic graph scoring.

## Entry conditions

A concrete consumer question requires evidence from at least two named business subject areas under one authorized tenant boundary. Their source identities and meanings are available. Necessary M1 behavior and the relevant evidence-revision behavior are demonstrated or explicitly identified as dependencies. A baseline using the narrower evidence set is defined.

Begin with one reviewed native ontology. If that cannot faithfully represent the required case, document the exact lost meaning before proposing independently versioned packs or a new composition mechanism.

## Exit evidence

| ID | Required observable result |
|---|---|
| M5-P01 | An explicit mapping identifies every necessary source fact, entity identity, relation, unit, owner and admission route across the chosen subject areas. |
| M5-P02 | One real evaluation combines at least two subject areas and changes a decision-relevant result compared with the named narrower baseline. |
| M5-P03 | Changing a related fact changes eligibility or relative rank for the expected reason while the candidate's unrelated scalar inputs remain fixed. |
| M5-P04 | Conflicting names, units, dates and identifiers remain distinguished or are reconciled by the declared owner; no silent identity merge or incompatible score comparison occurs. |
| M5-P05 | Contrary, expired or withdrawn support stops influencing the current result; original historical evaluation remains reproducible from its original evidence. |
| M5-P06 | Same-label/ID decoys from another tenant or unauthorized context cannot influence the query, diagnostics, cache, explanation or learning result. |
| M5-P07 | Acquisition and evaluation costs, latency and outcome quality are compared with the baseline using declared measures and owner-set thresholds. No benefit is inferred solely from graph size. |

## Failure witnesses

A finance restriction is overwritten by enrichment; two unrelated entities merge because they share a name; a score from one domain is treated as a probability in another; another context's favorable fact is borrowed; a withdrawn relation continues to justify rank; or the same answer appears with and without the allegedly necessary second domain. These failures expose semantic or realization gaps at their actual owner.

## Boundaries and unresolved decisions

The roadmap does not choose a universal ontology, domain-neutral economic formula, federation service or dynamic schema generator. Independent native packs for one tenant require a future owner decision because current identity semantics do not provide that facility. Same-tenant collaboration does not imply cross-tenant data sharing. Metrics, source precedence and permitted relationship mappings remain explicit domain decisions rather than engine defaults.

## Next useful proof

Choose one account/action evaluation whose outcome should change because of a finance- or operations-owned fact. Realize the minimum relation in one tenant's native ontology, then test correct revision, withdrawal and a wrong-context decoy before considering broader composition machinery.
