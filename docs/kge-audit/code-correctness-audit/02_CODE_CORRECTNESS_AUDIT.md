<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Code correctness audit
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Each row gives the dimension requested, the result, and the findings. "Verified" means executed on the harness; "read" means inspection only.

| Dimension | Result | Findings |
|---|---|---|
| Algorithmic / mathematical implementation | Rodrigues rotation, reflection, shear inverse, cascade composition and inverse order verified. Margin-loss gradients verified against finite differences at dims 6, 8, 256. Borda and plurality match their docstrings (read). Beam objective, MoE fusion, cross-dimensional pass 2 and diversity pruning are wrong | KGE-001, 002, 013, 016 |
| Tensor shapes, indexing, broadcasting | Operators assume 1-D vectors; a 2-D batch would be mis-indexed by `len(embedding)` (read, no caller passes one). Remainder coordinates handled inconsistently | KGE-009 |
| Transformation composition and gradients | Verified correct: `ops[0]` first; backward uses `R^-1` for the orthogonal step and the scale factor; aliased entities receive summed deltas (read) | none |
| Numerical stability and convergence | Residual norm floored at 1e-12; scale floored at 1e-3; `np.exp` of large distances can emit overflow warnings in `score_triple` (result still 0.0). No convergence check, no early stop, optimiser success unchecked in Platt fit | KGE-022, 023 |
| Randomness and reproducibility | Unseeded training; set-ordered initialisation; beam fallback is a constant, not random | KGE-003, 004 |
| Input validation and boundaries | Missing across transformations, WDS, cross-dimensional fusion, calibration | KGE-010, 011, 014, 021, 023 |
| Empty / sparse / malformed input | `epochs=0`, empty triples, empty candidate list, untrained model | KGE-003, 005, 006, 008 |
| State initialisation and lifecycle | `_icp_centroid` created lazily; `_trained` set on empty input; retraining keeps operators (as documented); no revision id | KGE-006, 024, 037 |
| Error propagation and recovery | Broad excepts are ledgered (#642) but turn parameter errors into `fallback_mean`; validators swallowed in scoring but not in pruning | KGE-021 |
| Serialisation, persistence, restoration | `to_dict` only; no `from_dict`; no model save/load/writeback | KGE-011, 031 |
| Resource use and complexity | Beam search: 52 successors per parent, Python loop per 3-block per entity | KGE-035 |
| Concurrency and shared state | ICP scoring mutates the shared table; `audit_log` and `pruned_candidates` grow without bound on a reused instance | KGE-020, 037 |
| Silent failures / misleading success | `train([])` completed; `search()` empty; `kge_activated`; disabled 0.0 result; Condorcet labelled result | KGE-003, 006, 012, 017, 018 |

## Independently verified mathematics (controls, all pass)
- `inverse().apply(apply(x)) == x` for Rotation, Scale, Translation, Flip, Hyperplane, Shear and a six-op cascade at dims 3, 6, 8, 256.
- Rotation preserves each 3-block norm.
- `_cascade_backward` equals central finite differences for `dL/dx`, `dL/d(angle)` and `dL/d(factor)`.
- Seeded 200-epoch training on 20 disjoint triples: true tail beats corrupted tail in >= 90% of pairs.

## Observations that are not findings
- `Hyperplane.d` is measured along the normalised normal; this is self-consistent but undocumented.
- `_dominates`-based loop in `pareto_ensemble` skips already-dominated rows; valid by transitivity.
- `predict_tail` does not exclude the head or known tails; no contract requires filtered ranking.
