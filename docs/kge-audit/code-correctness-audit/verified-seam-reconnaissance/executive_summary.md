<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# CEG KGE: verified seam reconnaissance

**Status: partial.** The supplied audit ZIP was not available in this session (LIM-01). Five named findings are dispositioned against source. The other 34 are `blocked_by_missing_evidence` and none has been dropped. Everything else in the contract is complete at CEG `c2093da0` and Foundation `.github@56e0bb25` (v3.60.0).

## What is true
- **The mathematical kernel is sound.** Every transformation inverts to within 1.8e-15. Rotations have det +1 and flips det −1. The analytic gradients match finite differences to within 6.7e-10. Training lifts held-out MRR from 0.13–0.16 to 0.95–1.0. (`regression_witnesses/math/REPORT.md`)
- **No production path runs from the graph to KGE scoring.** Nothing extracts triples, persists a model or writes `kge_score`. `write_to_graph` is documented but does not exist. (`actual_execution_trace.yaml`)
- **One surface is reachable in production (TRC-01).** The `kge` scoring dimension (`engine/scoring/assembler.py:935-945`) is not gated by `KGE_ENABLED`. This contradicts `docs/FEATURE_GATES.md:653`. It reads any `kge_score` property a pack points at.
- **KGE-002 is confirmed.** The beam objective rewards identity. The identity transformation scores 1.0 and the true relation operator scores 0.31. Its best pick has MRR 0.22, worse than the identity baseline at 0.24. I re-ran this independently.
- **KGE-012 is partially confirmed.** While parked, the code refuses correctly. Once un-parked, `trigger_kge` returns `kge_activated` after doing no training, persistence or writeback.
- **KGE-031 and KGE-025 are confirmed.** KGE-025 is a contract gap. KGE-024 needs a semantic decision: no contract defines model identity.
- **About 50 further latent defects were found** (MATH-01..15, ENS-01..30, TRC-02..12, DEP-01). All of them are unreachable while parked.

## What must be decided (`unresolved_semantic_decisions.yaml`)
- USD-01: un-park or keep parked
- USD-02: what beam search should optimize
- USD-03: model identity binding
- USD-04: KGE score grain
- USD-05: behavior of the consumer while KGE is disabled
- USD-06: SciPy dependency

## What moves
- Merge order for anything touching `engine/scoring/pareto.py`: #776, then #773, then #774, then KGE work.
- #773 edits text next to the KGE settings and touches `handlers.py`.
- Adding SciPy collides with #768 and must be coordinated with MATH-BUILD.

## Work units (`candidate_remediation_work_units.yaml`, not authorized)
- WU-1 (consumer gate and doc truth) is the only production-relevant unit.
- WU-2, WU-3 and WU-4 are independent local fixes.
- WU-5 (beam), WU-6 (ensemble) and WU-9 (persistence and writeback) wait on the decisions.

## Unknown
- Whether any external writer populates `kge_score` in production graphs.
- The audited revision and the 34 remaining original findings.

## Validation
- Scoped native tests: 357 passed, 8515 deselected.
- Full suite: NOT RUN.
- Canonical receipt validation: NOT RUN.
- Repository source and production parking are unchanged.
