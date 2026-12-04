<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, architecture]
tags: [evolution, adaptive-intelligence, evidence, eie-collaboration]
owner: engine-team
status: active
/L9_META -->

# M2 — Adaptive evidence and graph intelligence

[Evolution index](README.md) · [M4 RevOps enablement](M4-REVOPS-ENABLEMENT.md)

**Campaign:** [CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/) (launched 2026-12-03). Its [census](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md) states where each M2-P0x stands against current `main`, and its [first proof](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/FIRST-PROOF.md) maps the changed-then-withdrawn evidence trace under "Next useful proof" onto current mechanisms. The campaign does not change the exit-evidence definitions on this page.

## Purpose and form

CEG and EIE form a bounded evidence-to-evaluation loop: acquire qualified knowledge, derive consequences, expose consequential gaps, and revise conclusions when evidence changes. EIE owns acquisition and attribute-evidence revision; CEG owns graph computation and evaluation. The consumer defines its objective and acceptable uncertainty.

This is the intended M2 form. **Milestone status: partially implemented; completion not demonstrated.** Metadata `status: active` describes this roadmap document. M2 depends on M1. Its complete realization is not a prerequisite for M3's deterministic Action Graph proof.

## Baseline and status

Baseline: CEG `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`; EIE `9804a499dc0c9278a6979819d313a8974e965978`, inspected 2 December 2026. Source inspection establishes implementations and connections, not deployed activation.

EIE's active [convergence controller](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/convergence_controller.py) consumes graph seeds before planning, prioritizes acquisition under budgets, reruns rules, and retracts its own invalidated derivations. [Field evidence](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/convergence/field_evidence.py) distinguishes observations, external claims, inference, conflict and unknown. [Consensus confidence](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/services/consensus_engine.py#L209-L232) is explicitly uncalibrated.

CEG's [health assessment](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/health/api.py#L91-L137) evaluates supplied record data against its native specification. Its [inference bridge](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/feedback/graph_inference_trigger.py) evaluates authorized rules over committed node properties and records delivery obligations. Neither establishes general multi-hop inference or measured decision-specific value of information. Trigger/feedback activation is conditional.

## CEG responsibilities

- Preserve native graph identity, provenance and supported input semantics.
- Recompute affected relationships, constraints, features and rank; expose computational unknowns without silently treating them as evidence against a hypothesis.
- Explain material input dependencies using the actual supported consumer contract. Missing explanation or provenance remains an explicit gap.
- Distinguish computational knownness from reliability and calibrated probability.
- Maintain owned inference-obligation ordering, idempotency and recovery; preserve EIE ownership of acquisition dispatch.

## EIE/cross-owner dependencies

Use EIE's active [packet router](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/packet_router.py) and side-effect coordination. `graph_sync_client.py` is staged, as [the current owner correction](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/orchestration_layer.py#L93-L100) explains. EIE and CEG native artifacts retain independent versions and compatible typed projections.

Gate carries inter-node traffic. Source owners retain observed truth. EIE controls acquisition-run budgets/stopping; the consuming workflow controls action sufficiency. Graph-return intake deliberately waits for a later authorized convergence run; it does not itself authorize spending.

## Entry conditions

Identify one tenant, admitted native pair, source field/relation, consumer evaluation, evidence versions and expected changes. Establish M1's relevant projection/isolation proof, actual transport capabilities and persistence configuration. Bind the intended recovery promise. Do not activate unrelated algorithms, revive CEG's retired acquisition controller, or require model training merely to revise evidence.

## Exit evidence

These are proposed acceptance obligations, not completed test results.

| ID | Required observation |
|---|---|
| M2-P01 | Supported new evidence is admitted, transported, graph-applied and reevaluated; the expected conclusion changes with traceable inputs. |
| M2-P02 | Contrary, expired or withdrawn support stops influencing current evaluation; independent observed truth and historical decision evidence remain intact. |
| M2-P03 | Duplicate/echoed evidence creates neither duplicate effects nor increased confidence from false independent corroboration. |
| M2-P04 | Unknown, conflicting, known-zero and negative evidence remain distinguishable through the consuming evaluation. |
| M2-P05 | Evidence distinguishes intake, retention, consumption, result persistence, graph application and reevaluation. This is an observation requirement, not a new shared event schema. |
| M2-P06 | Recovery satisfies the declared promise after source commit before inference-obligation recording, and after target consumption before result persistence, including an idle restart. |
| M2-P07 | Acquisition obeys budget/deadline/stopping conditions; unresolved evidence remains explicit. A stop is not falsely reported as successful convergence. |
| M2-P08 | Exact inputs and versions reproduce the result; tenant-negative cases refuse contamination; any claimed calibrated or learned improvement has appropriate baseline/outcome evidence. |

## Failure witnesses

EIE local retraction does not itself prove durable graph withdrawal: [admitted_fields](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/app/engines/handlers.py#L278-L308) intentionally omits nulls, preserving existing graph values. CEG's no-findings path retains accepted metadata. Test a previously influential inference losing all support without deleting an independent source observation.

[CEG scheduling](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/1e2df8830a0d557f3dcf914e1103acbfefdf1a52/engine/handlers.py#L2178-L2220) follows committed sync; its unrecorded-evaluation recovery mentions another sync. EIE's [return-intake contract](https://github.com/Quantum-L9/Enrichment.Inference.Engine/blob/9804a499dc0c9278a6979819d313a8974e965978/docs/contracts/data/graph_return_intake.md) states consumed targets are not reoffered after later result-persistence failure. These are specific completion boundaries, not evidence of an observed production incident.

## Boundaries and unresolved decisions

Withdrawal semantics, the required idle-recovery guarantee, actual consumer diagnostics and decision-specific acquisition value need explicit proof or owner decisions. Preserve existing no-clear protections until the owning contract resolves intentional invalidation. Calibration, ontology evolution and model changes retain their own review and validation boundaries. “Partially integrated” is not permission to turn on parked or unwired components.

## Next useful proof

Trace one changed—and then withdrawn—piece of evidence through the actual EIE–Gate–CEG path. Hold unrelated inputs fixed, verify both expected evaluation changes, and distinguish every processing stage. This bounded proof informs M2 completion and whichever M4 workflows actually depend on it.

## Outcome

Campaign CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE closed on 2026-12-04 by operator decision D6 = C. Seven PRs merged, #654 (`a56d5428`) through #660 (`baf8c426`). Every new capability sits behind a default-off flag, and nothing is activated in production. No exit-evidence row above is claimed satisfied. The conflict carrier (M2-L5B), Louvain tenant isolation and the `communitymatch` delta (M2-L8), and relationship-evidence withdrawal (M2-L9) remain open, each with an owner and a next step. The close-out record, with what merged, what is claimed, what is not, and every open item: [CLOSE.md](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md).
