<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, architecture]
tags: [evolution, revops, action-intelligence, outcome-evidence]
owner: engine-team
status: active
/L9_META -->

# M4 — Complete RevOps enablement for declared workflows

[Evolution index](README.md) · [M2 adaptive graph intelligence](M2-ADAPTIVE-GRAPH-INTELLIGENCE.md)

## Purpose and form

CEG supplies the graph intelligence required by a complete revenue workflow: qualified context, eligible contextual actions, reproducible evaluation, uncertainty, evidence and outcome-informed improvement. EIE maintains the evidence lifecycle; RevOps owns commercial decisions and effects.

“Complete” means the declared supported revenue lifecycle has no unaccounted handoff from evidence to evaluation, policy, authorized effect, observed outcome and subsequent review. It does not make CEG a CRM, workflow executor, accounting system or universal owner of every future domain.

**Milestone status: target form; end-to-end completion not demonstrated.** Metadata `status: active` describes this document. M4 requires M3 plus the M2 proofs actually used by its workflows and real consumer/source owners. It does not require every speculative learning or research feature.

## Baseline and status

Source baseline: CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`, inspected 2 December 2026. The immediate AG-01–04 campaign proves contextual action evaluation through existing native machinery. It is not itself an observed RevOps deployment.

CEG's [match/sync/outcome handlers](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/handlers.py) and [conditional feedback convergence](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/feedback/convergence.py) provide foundations. Recalculated weights are distinct from applied weights. The existing [offline outcome replay ADR](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/docs/adr/ADR-111-ceg-outcome-replay.md) is narrower than complete commercial-decision replay.

The [IdeaOS action contract](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/architecture/ACTION_GRAPH_CONTRACT.yaml) and [enterprise replay design](https://github.com/Quantum-L9/IdeaOS/blob/2198aef38d1bf6620f9ac63b0f2ae19ec24fe105/Ideas/ideas%20BEST/ideaos_revops_expanded_v1/governance/ENTERPRISE_DECISION_REPLAY_CONTRACT.yaml) describe intended behavior. They are design donors, not evidence of admitted native implementation or deployed product completion.

## CEG responsibilities

- Evaluate Action × Entity × Context using native graph constraints, features and ranking, including a declared abstain/no-action comparison.
- Preserve hard graph eligibility, identity, unknowns and deterministic ranking semantics.
- Supply honest evaluation evidence and reproducible inputs/results through actual supported contracts; missing evidence cannot be represented as a completed explanation.
- Evaluate attributed outcomes and propose justified ranking improvements under versioned controls.
- Remain domain-neutral: economic definitions, operational rules and authoritative amounts stay with their domain/source owners.

## EIE/cross-owner dependencies

EIE provides qualified evidence, supported inference and reviewed compatible projection through the active [packet router](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/packet_router.py) and [graph-sync intents](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_sync_intents.md). `graph_sync_client.py` remains staged. Required M2 withdrawal/recovery behavior follows the actual workflow's evidence dependencies.

RevOps owns candidate/catalog meaning, objective, suppression, policy admission, approval, frozen decision, idempotent effect coordination and outcome linkage. Source applications perform their authorized business effects and retain operational truth. Gate carries inter-node traffic. A favorable CEG score does not authorize an action.

## Downstream consumer-contract obligations carried from M3

Recorded by lane M2-L0 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE) so that two obligations left open by the closed M3 campaign are not lost. Both are owned outside CEG's campaign lanes, and neither is implemented here.

| Obligation | Required change | Owner | Source |
|---|---|---|---|
| **GAP-4 — request correlation and evaluation coordinates** | The match response echoes the admitted request `query_id` (today a new `q_<12 hex>` is minted per call), and `scoring_meta` carries the served DomainSpec version and digest and the effective weights (today `weights_used` echoes request overrides only). The durable decision id stays in the consumer's decision record. | Response-contract owner, with the RevOps consumer | [AG-04/GAPS.md, GAP-4](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md) |
| **DomainSpec schema 1.4.0 → 1.5.0 re-pin** | A consumer that pins `docs/contracts/data/models/domain-spec.schema.json` at 1.4.0 (sha256 `9205595c56ef6787f30bd55fca56f6cfe077a6f300a3b166fe372823745f7b96`) re-pins to 1.5.0 (sha256 `c02b82ac446f9ba4e3694fdc94020cd558f34d08634ce5f476ed03ffdce590d6`). The change is minor: one new optional field, `FeatureCatalogEntry.evidence_ref_property`. The semantic compiler, the consumer named in `engine/config/domain_spec_schema_version.py`, is one such consumer. EIE holds no DomainSpec schema-version pin. Its only CEG pin is `CEG_REVISION` (`tests/contracts/ceg_revision.py`) plus byte pins regenerated by `scripts/check_domain_compatibility.py`, so EIE's re-pin means bumping `CEG_REVISION` and regenerating those byte pins. The EIE CTO owns that re-pin, and it is triggered only when an M2 lane needs CEG ≥ `e2f4513b`. (Per the EIE CTO, reading EIE `main` `0ebdeae`; relayed by the campaign CTO, not independently read in this lane.) | Each pinning consumer; for EIE, the EIE CTO | [AG-04R/EVIDENCE.md, "DomainSpec schema contract"](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04R/EVIDENCE.md) |

M4-P03 and M4-P06 depend on GAP-4. Without an echoed request id and served evaluation coordinates, a consumer can reproduce an evaluation only from its own caller-side record (M3 A19 shows that such a record is sufficient).

## Entry conditions

Name the consumer owner, tenant, supported-workflow inventory, real data sources and observation window. Account for the required revenue-lifecycle segments; a narrow demonstration cannot silently redefine “full RevOps.” Bind the baseline, action identity, authority policy, native artifact versions and required M2 obligations. Establish M3's combined acceptance and actual operational prerequisites. Begin effect-free evaluation where execution has not been authorized.

## Exit evidence

Every claimed supported workflow needs its applicable evidence; one successful example does not close uncovered workflows.

| ID | Required observation |
|---|---|
| M4-P01 | Real source evidence reaches the declared graph with identity, provenance, ownership and financial/unit parity where relevant; unknowns stay explicit. |
| M4-P02 | Competing contextual actions and abstention are evaluated correctly; a graph change causes the expected evaluation change; hard eligibility dominates score. |
| M4-P03 | The consumer receives the actual action/entity/context identity and sufficient evidence, uncertainty and reasons to assess the recommendation. |
| M4-P04 | Consumer policy, suppression and approval govern effects independently of graph ranking; denied or observe-only decisions cause no business effect. |
| M4-P05 | Authorized effects and retries have observed idempotent outcomes, with actual source/application acknowledgment distinguished from planned intent. |
| M4-P06 | Original evaluation and decision reproduce from frozen evidence, graph/spec/model/policy versions and time context, without fresh inference or effects. Missing history refuses replay. |
| M4-P07 | Observed outcomes bind to the original decision/action and observation window; missing outcomes, attribution limits and unobserved counterfactuals remain explicit. |
| M4-P08 | Actual ranking/decision quality meets owner-approved criteria against a named baseline. Probability calibration, causal uplift or economic benefit is claimed only when its specific evidence supports it. |
| M4-P09 | Operational acceptance covers tenant isolation, intended recovery, observability, latency/cost limits and all declared workflows on the combined deployed revision. |

## Failure witnesses

Test a high-scoring action denied by policy; two actions for one entity confused by identity; missing evidence rendered as zero; a changed graph producing an unexplained rank; a retry causing duplicate effects; and replay silently using current policy or fresh inference.

Test unsupported inferred evidence persisting after withdrawal, an outcome linked to the wrong action/window, and apparent improvement caused by selection bias or incompatible populations. A rank correlation or successful synthetic fixture does not establish commercial uplift. EIE's [confidence score](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/consensus_engine.py#L209-L232) is uncalibrated, while CEG's [calibration report](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/scoring/calibration.py#L421-L455) does not compute actual scores.

## Boundaries and unresolved decisions

Supported workflows, consumer implementation, dataset, baseline, thresholds, action policy, outcome windows and permitted effects require named owners and evidence. No new public action, schema, ranker or orchestration service is prescribed here. Multi-domain composition and fleet-wide collaboration mature in M5/M6; tenant isolation remains mandatory now. Advanced models and automatic weight application are optional until a concrete obligation justifies them.

## Next useful proof

Complete one real, declared RevOps workflow from source evidence through an effect-free action decision and reproducible audit record. Then demonstrate its required authorized-effect and outcome stages under the consumer's actual controls. Keep the broader workflow-coverage ledger explicit until every supported lifecycle obligation is satisfied.
