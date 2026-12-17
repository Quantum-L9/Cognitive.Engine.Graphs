<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Executive technical verdict
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

## Verdict
**KGE cannot function as designed at this revision, and that is independent of parking.** The numerical kernel (transformations, cascade gradients, margin training) is largely sound; the subsystem around it is not connected. There is no path from a trained model to a score the assembler can read, the beam search optimises the wrong objective, and several entry points report success for work that did not happen.

**Production parking is effective in the default configuration.** Every parked constructor and the `construct_compound_e3d` gateway refuse with `ParkedSubsystemError` unless `parked_subsystems_enabled is True` (controls executed on the harness). One weakness: the guard is construction-only (KGE-033).

## Counts
- Findings: 39 — S1: 5, S2: 15, S3: 17, S4: 2
- By class: {'defect': 29, 'contract violation': 3, 'contract gap': 5, 'architecture': 2}
- Reproduced by execution: 25 findings, 28 failing witness tests; 16 control tests pass
- Read-only evidence only: 14 findings

## What blocks KGE from working (S1)
| ID | Blocker |
|---|---|
| KGE-002 | Beam search scores cascades by how little they move embeddings; it never calls the model and its output goes nowhere |
| KGE-012 | `trigger_kge` returns `kge_activated` after an index-name check; it trains and writes nothing |
| KGE-031 | No writeback, save or load exists; `write_to_graph()` is documented but absent |
| KGE-024 | No model-revision / graph-snapshot binding or invalidation is specified anywhere (contract gap) |
| KGE-025 | A per-triple score is consumed as a context-free node property (contract gap) |

## What is correct (verified by execution on the harness)
- Parking refusal at all five entry points; only literal `True` un-parks.
- Every transformation's `inverse()` composes to identity, including cascades, at dims 3, 6, 8, 256.
- `_cascade_backward` matches finite differences at dims 6, 8 and 256.
- Seeded margin training separates true from corrupted tails (>= 90% pairwise wins on 20 disjoint triples).
- `train()` does not reorder the caller's list.

## How to read the evidence
The sandbox has no network access, so the repository could not be cloned. Executed evidence comes from a **logic-faithful transcription** of the eight `engine/kge` modules (docstrings and comments removed, statements unchanged) with stubs for `engine.config` and `engine.scoring.pareto`. The repository's own test suite was **not** run. Witness tests use the real import paths and should be re-run in a checkout before any remediation is accepted. See `11_BLOCKERS_AND_LIMITATIONS.md`.

## Supplementary verified seam reconnaissance

The [`verified-seam-reconnaissance/`](verified-seam-reconnaissance/) directory preserves the supplied seam-reconnaissance pack, including its authority manifest, seam and contract inventories, finding reconciliation, execution traces, remediation work units, and validation witnesses. It is supplementary evidence and does not supersede the direct-checkout audit authority or authorize production implementation/activation.
