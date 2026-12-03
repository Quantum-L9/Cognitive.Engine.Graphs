<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, milestone, graph-foundation]
owner: engine-team
status: active
/L9_META -->

# M1 — Reliable native graph foundation

**Milestone: proposed; not declared achieved.** The metadata marks this document active, not the milestone complete. Read the [roadmap](README.md) for scope and dependencies. Evidence baseline: CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`.

## Purpose and form

CEG is a dependable graph evaluation service for a declared tenant and native specification. Supported source records become identifiable graph nodes and relationships; declared queries produce bounded, explainable eligibility and ranking results. The graph contains enough provenance and revision identity to establish which inputs supported the evaluation. Failure remains visible instead of becoming an empty successful answer.

This foundation supports both [adaptive reasoning](M2-ADAPTIVE-GRAPH-INTELLIGENCE.md) and contextual action evaluation in M3. The initial Action Graph witness need not wait for the full adaptive loop when its inputs are explicitly supplied, admitted facts.

## Baseline and status

Current native machinery declares ontology, sync endpoints, evaluation directions, gates and scoring. The loader performs native validation and binds the requested identity. That is implementation evidence, not proof that a particular tenant, graph, route or production release is ready. [Schema](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/schema.py#L1827-L1854) · [Loader](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/loader.py#L249-L315)

The existing isolation contract binds packet tenant, native `domain.id`, spec lookup and database identity. Integration-test source exercises two tenants with identical labels and record IDs in different databases. Those tests were inspected, not run for this roadmap. [Identity contract](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/contracts/DOMAIN_SPEC_VERSIONING.md#L81-L126) · [Isolation tests](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_multi_tenant.py)

**Status:** substantial implementation exists; completion requires evidence for the supported release and tenant configuration.

## CEG responsibilities

- Admit the native graph contract through its existing owner; bind the exact served revision.
- Materialize supported nodes and relationships with stable identity and declared provenance.
- Evaluate graph constraints before ranking, preserve computational unknowns, and return distinct candidates deterministically where the contract requires it.
- Keep database and capability access bound to the authorized tenant.
- Expose actual evaluation identity, supported explanations and explicit limitations without overstating source reliability or causal meaning.

## EIE/cross-owner dependencies

EIE supplies admitted enrichment and inference through its supported publication path. Its active outbound owner is `packet_router.py`, coordinated with durable graph-sync intents; the old `graph_sync_client.py` is staged. Gate and SDK own transport; source/domain owners define business facts and meaning. [EIE route](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/packet_router.py) · [Staged-client clarification](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/orchestration_layer.py#L93-L100)

Quantum Match's evidence-priority scoring and CEG's native matching have distinct contracts. A working result on one path does not establish completion of the other. Consumer-specific approval, effects and financial policy remain outside this milestone. [Evidence-priority scoring](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/evidence_priority.py)

## Entry conditions

A named use case, exact native spec, stable source identifiers and authorized isolated verification environment are available. Required CEG/EIE and transport revisions are bound. The selected consumer contract and expected answers are independently specified before executing the witness. Production operations require their existing deployment authority; this document grants none.

## Exit evidence

| ID | Required observable result |
|---|---|
| M1-P01 | Native admission and served-revision evidence agree on tenant, spec bytes/version and database identity; an inconsistent identity is refused. |
| M1-P02 | Supported ingress creates the required nodes and relationships; graph readback binds endpoints and source identity. Duplicate delivery does not multiply the intended effect. |
| M1-P03 | Actual evaluation demonstrates hard-gate dominance, known zero versus unknown, relevant relational inputs, deterministic ties and distinct top-N candidates. |
| M1-P04 | Two tenants with overlapping labels/IDs cannot read, alter or influence each other's results through payload routing, sync or evaluation. |
| M1-P05 | The real consumer reaches the declared Gate route and receives the expected response; mocked transport is labeled as such and cannot close this row. |
| M1-P06 | A pinned evaluation can be reproduced with its actual inputs and configuration; unsupported explanation/evidence fields are explicit gaps rather than fabricated proof. |
| M1-P07 | Required operating limits, failure visibility, recovery and rollback are demonstrated for the declared workload using owner-set thresholds. |

## Failure witnesses

A foreign-domain payload redirects a query; a missing input becomes a known zero; an absent relationship producer is hidden by manually seeded test data; a retry duplicates an edge; a gate-failing candidate ranks; or a transport outage appears as successful zero matches. Each invalidates its affected proof, even if unrelated tests pass.

## Boundaries and unresolved decisions

Tenant isolation is permanent across every milestone. This form does not admit cross-tenant sharing, new schema fields, arbitrary domain code, parked subsystems or universal readiness for every industry. Exact workload/SLO thresholds and deployment evidence remain to be supplied by their owners. New native schema or identity semantics require their actual approval process.

## Next useful proof

Use the existing Action Graph campaign's smallest admitted node/edge fixture to demonstrate supported ingress, graph-sensitive evaluation and tenant isolation on one combined revision. Reuse that evidence for M1 and the specific M3 obligations it actually proves.
