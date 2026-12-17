<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Open pull requests at audit time (2026-12-17)

| PR | Title | Head | Inspected |
|---|---|---|---|
| #776 | ci(sonar): import Analyze's make test coverage into the PR scan (CORE-COV) | c51ca64 | title |
| #774 | perf(scoring): vectorised Pareto dominance, batched NDCG and one KS helper, bit-exact (3/3) | 49050e1 | file list + patch |
| #773 | fix(scoring): bound discover_weights n_samples and honour minimize objectives (2/3) | 898141f | title |
| #768 | chore(deps): python-minor-patch group, 7 updates | fe6f139 | title |
| #767 | chore(deps): actions-minor-patch group, 7 updates | 3ab37a5 | title |
| #738 | chore(deps): uvicorn[standard] range | 4553480 | title |

#774 files: .claude/rules/learnings.md, docs/FEATURE_GATES.md, engine/scoring/calibration.py, engine/scoring/pareto.py, tests/performance/test_pareto_numerics.py, tests/property/test_pareto_equivalence_property.py, tools/l9_meta_injector.py, workflow_state.md.
#774 adds `_encode_objectives`, `_dominance_matrix`, `_dominated_mask`; its property tests still import `_dominates`. Active campaign: CEG numerical hardening N0-N3 (#772 merged as 59db96e, #773 and #774 open).
Recent KGE history: d91a894 (broad-except markers, 2026-12-05), 7bba1c6 (parking, #489, 2026-11-14).
