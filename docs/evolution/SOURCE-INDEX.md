<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, sources, evidence]
owner: engine-team
status: active
/L9_META -->

# Evolution roadmap source index

[Roadmap](README.md)

This index distinguishes current implementation, source-owned contracts, historical material and target-design donors. Sources were inspected at the immutable revisions below on 2 December 2026. A code path is not a runtime result; a donor's `LOCKED` or `current_authority` label is not proof of current product admission. Before implementation, inspect only the affected differences from these baselines.

### S01

**Baseline coordinates.** CEG [1e2df8830a0d557f3dcf914e1103acbfefdf1a52](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/commit/1e2df8830a0d557f3dcf914e1103acbfefdf1a52), EIE [9804a499dc0c9278a6979819d313a8974e965978](https://github.com/Quantum-L9/Enrichment.Inference.Engine/commit/9804a499dc0c9278a6979819d313a8974e965978). Both were main at inspection. No target tests, deployed configuration or production operation was executed for this roadmap.

### S02

**Native identity and semantic boundary — current contracts/code.** CEG [DOMAIN_SPEC_VERSIONING](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/contracts/DOMAIN_SPEC_VERSIONING.md#L81-L126) binds tenant, native domain, directory and database without aliases. EIE [native DomainSpec](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/EIE_NATIVE_DOMAIN_SPEC.md) binds name to tenant and owns a distinct schema/version/hash. [Compatibility implementation](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/domain_spec_compatibility.py#L133-L205) checks typed same-tenant projections and refuses aliases. It does not prove ontology equivalence, cross-domain meaning or globally comparable scores.

### S03

**Native CEG evaluation — current code.** [Schema](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/schema.py), [loader](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/loader.py), [handlers](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/handlers.py), [gate compiler](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/gates/compiler.py), [traversal assembler](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/traversal/assembler.py), [scoring assembler](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/assembler.py). Read for actual candidate selection, context aliases, gate-before-top-N behavior, numeric knownness, additive scores, identity and result fields. No complete Action Graph runtime proof was obtained in this documentation task.

### S04

**CEG diagnostics and acquisition ownership — current code.** [Health API](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/health/api.py#L91-L137) assesses supplied record data against the native spec. [Gap prioritizer](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/health/gap_prioritizer.py) uses gate/score/inference heuristics. [Retired trigger](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/health/enrichment_trigger.py#L12-L18) explicitly assigns acquisition dispatch to EIE. None establishes measured commercial value of information.

### S05

**EIE adaptive evidence — current code.** [Convergence controller](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/convergence_controller.py), [field evidence](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/convergence/field_evidence.py), [consensus confidence](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/consensus_engine.py#L209-L232), [enrichment sweep](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/enrichment_sweep.py). These establish adaptive core-loop implementation, explicit evidence states, uncalibrated confidence and bounded acquisition. They do not establish deployed activation or global withdrawal of every prior inference.

### S06

**EIE publication and return — current owner paths/contracts.** [Packet router](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/packet_router.py), [side-effect coordinator](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/side_effect_coordinator.py), [graph-sync intents](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_sync_intents.md), [graph-return channel](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/graph_return_channel.py), [return-intake contract](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_return_intake.md). Distinguish conditional durable storage, leased later consumption and result persistence. [Orchestration correction](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/orchestration_layer.py#L93-L100) explicitly marks GraphSyncClient staged/unwired. [Converge admission](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/handlers.py#L278-L308) omits nulls so ordinary unknown does not clear graph values.

### S07

**CEG inference bridge — current code, bounded scope.** [Graph inference trigger](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/feedback/graph_inference_trigger.py), [authorized registry](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/inference_rule_registry.py), [post-sync scheduling](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/handlers.py#L2178-L2220), [settings](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/config/settings.py). Graph-held scalar/entity rules, durable obligations, content identity and ordered delivery exist. Parent activation is default-off; intake acceptance is not consumption; empty findings do not themselves demonstrate withdrawal.

### S08

**Belief, learning and calibration — current bounded mechanisms.** [Belief utilities](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/belief_propagation.py), [DEFERRED-005](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/DEFERRED.md#L95-L124), [calibration](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/calibration.py), [feedback convergence](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/feedback/convergence.py). Symmetric Bayesian helper assumptions are not universal belief semantics. Real calibration utilities differ from the report echo. Recalculated and applied weights are different states; no automatic uplift claim follows.

### S09

**Onboarding and publication — current contracts and code.** CEG [native publication runbook](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/runbooks/domain-pack-publish.md), EIE [native contract](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/EIE_NATIVE_DOMAIN_SPEC.md), [owner-bound proposal materialization](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/domain_spec_workflow.py#L480-L513). Richer typed nodes and graph-only fields exist; reviewed proposals and compatible immutable artifacts must reach an actual consumer. General autonomous ontology/relation discovery is not established.

### S10

**Isolation and graph proof definitions — inspected test source, not executed here.** [Multi-tenant test](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_multi_tenant.py) uses shared labels/IDs in different tenant databases and tests routing rejection. [Namespace identity test](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_tenant_mapping_identity.py) concerns record/association namespaces, not a tenant-to-domain alias. [Knownness/optional traversal](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_match_arbitration_alias_known.py) is a real graph test precedent; inspect isolation before execution. [Inference resync test](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/tests/integration/test_inference_resync_identity.py) uses a recording Gate and does not prove real EIE consumption.

### S11

**Parked and historical material.** Current [AGENTS](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/AGENTS.md) prohibits cross-tenant KGE embedding sharing; [PARKED_SUBSYSTEMS](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/PARKED_SUBSYSTEMS.md) controls parked runtime entrypoints. Historical [ROADMAP](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/ROADMAP.md), [INTELLIGENCE_ARCHITECTURE](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/INTELLIGENCE_ARCHITECTURE.md) and [INFERENCE_ENGINE_KG_ROADMAP](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/INFERENCE_ENGINE_KG_ROADMAP.md) must not override current parking, actual callers or activation evidence. Research appeal does not create a milestone prerequisite.

### S12

**Quantum Match scope and actual score meaning.** CEG [evidence priority](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/evidence_priority.py) defines relative evidence priority, and [graph evidence](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/graph_evidence.py) reads qualified provenance-bearing relationships. This score is not conversion probability, uplift, or a contextual action ranking. The operator's scoring-first POC remains separate from M3–M6 realization.

### S13

**IdeaOS Action Graph destination — design donor.** At `2198aef38d1bf6620f9ac63b0f2ae19ec24fe105`, read [ACTION_GRAPH_CONTRACT](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/architecture/ACTION_GRAPH_CONTRACT.yaml), [extension candidate](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/ceg/REVOPS_ACTION_GRAPH_EXTENSION_CANDIDATE.yaml) and [unknowns](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/ideaos/expansion/unknowns.yaml). These explain Action × Entity × Context and leave native-DSL sufficiency unresolved; they are not deployable current CEG YAML.

### S14

**RevOps ownership, replay and first consumer — design donor.** IdeaOS [responsibility map](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/current_authority/REVOPS_NODE_RESPONSIBILITY.md), [convergence loop](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/intelligence/EIE_CEG_CONVERGENCE_LOOP.md), [enterprise decision replay](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/governance/ENTERPRISE_DECISION_REPLAY_CONTRACT.yaml) and [Phase 1](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/phase_1/PHASE_1_LOCK.md). Distinguish desired frozen decisions from CEG's narrower [outcome replay ADR](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/adr/ADR-111-ceg-outcome-replay.md). A shadow Odoo consumer is a proposed proof, not an audited deployment here.

### S15

**l9-wip strategy depth — staged design corpus.** Use `strategic-plan-v1.29.6@c692debdcbf57cac4903c44e16af1f999bd85616`, [exact directory](https://github.com/Quantum-L9/l9-wip/tree/c692debdcbf57cac4903c44e16af1f999bd85616/strategic-plan/Strategic_Plan_v1.29.6). The inspected default main was README-only. Start with [EIE/CEG convergence](https://github.com/Quantum-L9/l9-wip/blob/c692debdcbf57cac4903c44e16af1f999bd85616/strategic-plan/Strategic_Plan_v1.29.6/EIE_CEG_AUTONOMOUS_INTELLIGENCE_CONVERGENCE.md), [RevOps/Mack contract](https://github.com/Quantum-L9/l9-wip/blob/c692debdcbf57cac4903c44e16af1f999bd85616/strategic-plan/Strategic_Plan_v1.29.6/REVOPS_SALES_ACTION_AND_MACK_CONTRACT.md), [proof gates](https://github.com/Quantum-L9/l9-wip/blob/c692debdcbf57cac4903c44e16af1f999bd85616/strategic-plan/Strategic_Plan_v1.29.6/SALES_PROOF_GATES.json). Historical code observations and former enrichment-trigger diagrams are superseded by current owner code. This staged plan is not a runtime or admission receipt.

### S16

**Direct operator intent and prior handoff.** This roadmap responds to the operator's 2 December 2026 request for repository milestone forms ending in full RevOps enablement and multi-tenant/multi-domain intelligence with EIE. The prior `CEG_RevOps_CTO_Pack_v2_1_Generation2_Clarified.zip` is a source-bound handoff: SHA-256 `80d45d94a636e2d309b99f47a9c7a68325a5d37e3cdd44fc7ca5a70f05e84a3c`, 228,852 bytes. Its AG-01–04 meaning and original A01–A22 rows are carried into M3 so the roadmap does not depend on chat access. The fixture hash is recorded in M3; the original artifact is context, not evidence of passing execution. Complete original-chat coverage was not certified by that handoff and is not newly claimed here.

### S17

**Documentation/publication owners.** Current CEG [AGENTS](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/AGENTS.md) and actual [Repo.mk](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/Repo.mk) govern target-local development checks. Organization publication is owned by Cursor-Governance [AGENTS](https://github.com/Quantum-L9/Cursor-Governance/blob/73f9f15cfc5c08dba70ab981c9d8858da2ff48f8/AGENTS.md), [publication recipe](https://github.com/Quantum-L9/Cursor-Governance/blob/73f9f15cfc5c08dba70ab981c9d8858da2ff48f8/ops/make/publish.mk) and [route registry](https://github.com/Quantum-L9/Cursor-Governance/blob/73f9f15cfc5c08dba70ab981c9d8858da2ff48f8/ops/config/publish-authority.json), not a CEG-local invented PR command. The standing `make pr` rule remains. Documentation publication does not activate a milestone.

### S18

**Global authority scope.** At `.github@d58d0042ff1e4cc2960e3d603b613ad0813b4b47`, [repository registry](https://github.com/Quantum-L9/.github/blob/d58d0042ff1e4cc2960e3d603b613ad0813b4b47/semantics/repository_registry.yaml) owns identities/classification rather than product runtime semantics; [authority model](https://github.com/Quantum-L9/.github/blob/d58d0042ff1e4cc2960e3d603b613ad0813b4b47/semantics/authority_model.yaml) assigns product boundaries to their product owner. The roadmap is a proposed source-grounded evolution document. No produced/verified GAR observer projection or formal new product-boundary admission was established by this authoring task.

### S19

**M3 outcome and M2 campaign — merged campaign records (added 2026-12-03, lane M2-L0).** The closed M3 campaign's evidence is its merged lane documents under [`docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/`](../campaigns/ceg-action-graph-realization-12-02-26/lanes/) (PRs #649–#653; `main` `e2f4513b8c2479d49c75818660755ae9ad889bfc`); the M3 page summarizes them under "Outcome". The M2 campaign's census and first-proof map are in [`docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/`](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/), read against CEG `main` `6e593ce0`. The census cites CEG source and tests; EIE and Gate claims in it rest only on what CEG's own merged records state and are otherwise marked UNKNOWN. A census row is an inspection result, not a run receipt.
