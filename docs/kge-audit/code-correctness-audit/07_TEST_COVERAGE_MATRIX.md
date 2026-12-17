<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Test coverage and behavioural-obligation matrix
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

## Existing tests found (GitHub code search at baseline)
| File | Read | What it covers | Weaknesses found |
|---|---|---|---|
| `tests/unit/test_kge_beam_search.py` | Full | Candidate ordering, config defaults, pruning strategies, composed cascades (CEG-COR-108/109) | `test_prune_by_diversity` asserts `len(kept) >= 1`; no diversity test has three candidates of mixed type, so KGE-001 is invisible. `test_search_returns_variants`, `test_search_audit_trail_length`, `test_search_config_snapshot` run on a model with no embeddings (constant fallback path) and assert only keys/lengths. `test_pruned_candidates_logged` asserts `"pruned" in result`. `from_spec` test uses a MagicMock spec |
| `tests/unit/test_kge_compound_e3d.py` | Full | Config, training completes, inference ranges, margin descent (seeded by monkeypatching `default_rng`), ICP non-mutation after the call, operator cascades, finite-difference gradients | Range-only assertions (`0 <= score <= 1`) cannot detect KGE-007; `test_score_triple_unknown_entity` asserts `< 0.5`; no test for `epochs=0`, empty triples, empty candidates, config fields, calibration inputs; the seeding helper documents KGE-004 instead of testing reproducibility; settings are replaced with a Mock via `patch` |
| `tests/unit/test_kge_ensemble.py` | Fragment | Includes `test_predict_skips_when_disabled`, whose docstring expects a 'disabled result' object when `kge_enabled=False` (assertions not read) | Appears to encode KGE-018 as expected behaviour |
| `tests/unit/test_pareto_ensemble.py` | Fragment | Front across strategies under un-park | Not assessed |
| `tests/unit/test_cross_dimensional_ensemble.py` | No | — | Not assessed |
| `tests/unit/test_kge_transformations.py` | No | — | Not assessed |
| `tests/unit/test_kge_parked.py` | No | Default refusals, lazy import probes (per commit message) | Not assessed |
| `tests/architecture/test_parked_subsystems_guard.py` | No | Runtime modules may import parked code only via `engine.kge.parked` | Not assessed |
| `tests/contracts/test_contracts.py::TestContract20KGEEmbeddings` | No | Sole verifier of CONTRACT-20 | Not assessed |
| `tests/test_scoring_extended.py`, `tests/unit/test_scoring.py` | Fragment | `_compile_kge` string output (`coalesce(kge_rel.kge_score, 0.0)`) | Compile-string only; no producer test |
| `tests/unit/test_wave6_dormant_features.py` | Fragment | `trigger_kge` un-parked returns `kge_activated`, dim 256 | Pins the KGE-012 wording |
| `tests/unit/test_settings.py`, `test_config_schema.py`, `test_admin_tenant_binding.py`, `test_api_error_handling.py` | Fragment | Defaults, spec fields, tenant binding, 422 mapping | — |

## Obligation -> test map
| Obligation | Existing test | New witness |
|---|---|---|
| Parked by default at every entry point | test_kge_parked.py (not read) | controls: `test_parking_refuses_every_entry_point_by_default`, `test_only_literal_true_unparks` |
| Parked methods refuse after re-park | none | KGE-033 |
| Inverses are inverses | not assessed | control `test_inverses_compose_to_identity` |
| Gradients correct | `test_cascade_gradients_match_finite_differences` (dim 8) | control at 6, 8, 256 |
| Training reproducible | none | KGE-004 |
| Training edge cases | none | KGE-005, 006, 029 |
| Score range as documented | range-only | KGE-007 |
| Candidate list respected | subset assertion only | KGE-008 |
| Operator consistency at dim 256 | none | KGE-009 |
| Input validation | none | KGE-010, 011, 014, 021, 023 |
| Diversity pruning | two-candidate cases | KGE-001 |
| Beam objective uses the model | none | KGE-002 |
| No silent empty search | none | KGE-003 |
| Fusion semantics consistent | none | KGE-016, 017 |
| Disabled behaviour | pins current behaviour | KGE-018 |
| Audit completeness | none | KGE-020 |
| ICP safety | after-call state only | KGE-022, 037 |
| Config surface | none | KGE-030 |
| Writeback exists | none | KGE-031 |
| Activation truthfulness, producer for `kge_score`, tenant binding, revision binding | none | specified in 10 (not locally executable) |

## Execution record
- Repository suite: **not executed** (no checkout possible in the sandbox).
- Harness: `pytest witnesses` -> 28 failed (all intended witnesses), 16 passed (controls). Full output in `evidence/pytest_output.txt`.
- Mocking: both read test files replace `settings` wholesale with `unittest.mock.patch`, so any new settings attribute read by the code under test silently becomes a truthy Mock. Prefer `monkeypatch.setattr(settings, ...)` as the un-park fixture already does.
