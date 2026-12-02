<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, milestone, revops, multi-tenant, multi-domain]
owner: engine-team
status: active
/L9_META -->

# M6 — Collaborative RevOps intelligence across tenants and domains

**Milestone: proposed; not declared achieved.** Metadata describes the document only. This is the target final form for the declared supported scope, not a claim of universal intelligence. Read the [roadmap](README.md). Baseline: CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`.

## Purpose and form

CEG and EIE collaboratively enable complete RevOps workflows for multiple tenants and business domains. EIE acquires and revises qualified knowledge; CEG computes graph-dependent implications and evaluates contextual actions; RevOps controls objectives, policy, decisions and authorized effects. Observed outcomes can support validated improvements, while revisions, withdrawals and historical replay remain reliable.

The platform repeats that behavior across an explicitly supported tenant/domain population using the same generic engines and tenant-owned contracts. Each tenant remains isolated. Collaboration means the engines and authorized business domains work together; raw information or learned representations do not automatically move between tenants.

## Baseline and status

Current CEG has native multi-database routing and tenant-isolation test definitions. Its runtime identity binds one tenant to one native spec/database. These are foundations, not proof of fleet-wide operational readiness or the full RevOps product loop. [Identity contract](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/contracts/DOMAIN_SPEC_VERSIONING.md#L81-L126) · [Isolation test](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_multi_tenant.py)

EIE's active convergence and durable-intent mechanisms provide important integration components. Its graph-return contract still distinguishes intake from consumption and documents persistence limits. Final-form durability cannot be inferred from individual components. [Graph-return contract](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_return_intake.md) · [Graph-sync intents](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_sync_intents.md)

**Status:** destination proposed; end-to-end completion and operating scale are not established by this roadmap.

## CEG responsibilities

- Deliver the graph and action-evaluation guarantees proven by predecessor milestones consistently across supported tenants.
- Keep graph identity, provenance, native versions, evidence validity and reproducible evaluation bound together.
- Isolate reads, writes, diagnostics, caches and permitted learning by the declared authority boundary.
- Support controlled tenant-native contract upgrades and rollback without silently changing another tenant's results.
- Provide observable evaluation quality, resource usage and failure behavior for the declared operating envelope.

## EIE/cross-owner dependencies

This form depends on the [complete RevOps loop](M4-REVOPS-ENABLEMENT.md), [cross-business-domain intelligence](M5-CROSS-DOMAIN-INTELLIGENCE.md), necessary adaptive-reasoning proofs and fleet operating evidence. EIE owns acquisition and evidence revision; source systems own operational facts; RevOps owns action policy, effects and outcome binding; transport/deployment owners supply their verified interfaces and operating guarantees.

Cross-tenant KGE embedding sharing is currently prohibited by root AGENTS. This milestone does not repeal that rule or require pooled training, a shared customer graph, or reactivation of parked research systems. [Repository boundary](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/AGENTS.md#L110-L125) · [Parked systems](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/PARKED_SUBSYSTEMS.md)

## Entry conditions

M4 and M5 have evidence for their declared use cases. The supported tenant/domain matrix, rollout boundary, operator-set service objectives and outcome measures are explicit. The current identity model can represent the chosen scope, or a separately approved replacement has been realized and verified. Required source, EIE, CEG, transport and consumer versions are bound as a compatible release.

## Exit evidence

| ID | Required observable result |
|---|---|
| M6-P01 | The supported-scope matrix identifies tenants, business domains, native revisions, consumers, permitted actions, source owners and material limitations. “Any domain” is not an acceptance statement. |
| M6-P02 | Complete evidence-to-decision-to-observed-outcome behavior is demonstrated on multiple isolated tenants and materially different business-domain cases, with a named baseline for each. |
| M6-P03 | A later tenant/domain is realized through supported configuration and owner-provided adapters; any necessary generic-engine extension has a bounded justification and independent regression evidence. |
| M6-P04 | Same-ID, same-label, concurrent and cached operations cannot expose or influence another tenant's evidence, score, explanation or learned result. |
| M6-P05 | Evidence correction, withdrawal and declared failure/restart cases recover to the required evaluation state without duplicate effects or unsupported conclusions. |
| M6-P06 | Historical decision replay retains original evidence, configuration, policy and model identities despite current graph changes; missing required history produces an explicit refusal. |
| M6-P07 | Tenant-scoped upgrade, rollback, onboarding, retirement, resource limits and failure containment meet declared operational criteria. No fleet-scale claim exceeds the measured workload. |
| M6-P08 | Outcome-linked improvements are evaluated against the named baselines with sufficient observations and versioned changes; probabilistic or economic claims match the evidence actually obtained. |

## Failure witnesses

One tenant's correction changes another's rank; copied evidence increases confidence; a failed consumer step is recorded as a completed action; a contract rollout mixes old and new interpretations; a noisy tenant defeats the promised service envelope; or a ranking improvement is claimed from a benchmark unrelated to the supported business outcome. Each blocks the affected final-form claim.

## Boundaries and unresolved decisions

Full enablement is scoped to declared supported domains, tenants and workflows. It does not promise autonomous invention of every domain, perfect causal inference or unlimited scale. Cross-tenant collaboration is an optional, separately scoped future decision; if chosen, its permitted information, purpose, authority, revocation and isolation evidence must be defined by the actual owners. It is not required for M6 completion. Exact operating thresholds, rollout size and outcome sufficiency remain owner-set decisions.

## Next useful proof

After the first M4/M5 case, realize a second isolated tenant with a materially different domain using the same engines. Run the same evidence-revision, action/outcome, replay and isolation expectations on the combined release. That establishes repeatability before expanding the supported fleet.
