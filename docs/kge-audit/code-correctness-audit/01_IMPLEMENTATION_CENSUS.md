<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Revision-bound implementation census
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Blob SHAs are the git blob ids at the baseline. Line numbers are not given: files were read through the GitHub connector, which returns content without line indices; locations are symbol-qualified.

## Components and dispositions
| Component | Blob | Role | Finding from audit | Disposition |
|---|---|---|---|---|
| `engine/kge/__init__.py` | `26efaf8` | lazy PEP 562 exports; eager ParkedSubsystemError | Correct. `LinearMap3D`, `PruneStrategy`, `BeamCandidate`, `FusionStrategy`, `EnsembleResult` are not exported (minor) | Keep |
| `engine/kge/parked.py` | `1c5469b` | ParkedSubsystemError, parked_subsystems_enabled, is_parked_model, require_unparked, construct_compound_e3d | Correct; construction-only (KGE-033) | Keep; extend guard |
| `transformations.Transformation3D` | `2975485` | ABC: apply, inverse, to_dict, __call__ | Correct; no from_dict (KGE-011) | Keep |
| `transformations.Rotation` | `2975485` | Rodrigues per 3-block | Math correct; remainder skipped (KGE-009); int truncation (KGE-010); axis not normalised/validated (KGE-011) | Correct |
| `transformations.Scale` | `2975485` | uniform scale | Correct; accepts NaN/inf (KGE-011) | Correct |
| `transformations.Translation` | `2975485` | cyclic offset over all coords | Correct in isolation; remainder rule differs (KGE-009) | Correct |
| `transformations.Flip` | `2975485` | sign flip on axis::3 | Correct for axis 0-2; axis unvalidated (KGE-011); remainder rule differs (KGE-009) | Correct |
| `transformations.Hyperplane` | `2975485` | reflection through plane | Self-inverse verified; d is relative to the normalised normal (undocumented); remainder skipped | Correct |
| `transformations.Shear / LinearMap3D` | `2975485` | 3x3 map per block; inverse via np.linalg.inv | Verified; singular shear fails only at inverse() | Keep |
| `compound_e3d.CompoundE3DConfig` | `646a8ee` | from_kge_spec, from_settings | 4 of 8 fields ignored (KGE-029); scoring_mode missing (KGE-030); from_settings has no caller | Correct |
| `compound_e3d.CompoundE3D.train` | `646a8ee` | margin SGD | Gradient path correct; KGE-004/005/006/029/036 | Correct |
| `compound_e3d._build_relation_operators/_effective_ops/_rotation_derivative/_cascade_backward/_stepped_ops/_compound_sgd_step/_margin_sgd_step` | `646a8ee` | operator cascade training | Verified against finite differences; depends on beam_search private class (KGE-032) | Keep |
| `compound_e3d.score_triple/compute_kge_scores/predict_tail` | `646a8ee` | inference | KGE-007, KGE-008; no writer for results (KGE-026/031) | Correct + connect |
| `compound_e3d.embed/similarity` | `646a8ee` | lookup, cosine | Correct; no caller outside tests | Keep (unwired) |
| `compound_e3d.calibrate_platt/build_icp_centroid/score_against_icp` | `646a8ee` | SciPy L-BFGS-B Platt; ICP centroid | KGE-022/023/037; no caller outside tests | Correct |
| `beam_search.CascadeVariant` | `7d2a879` | variant record | Validated, never instantiated by search (KGE-002/039) | Connect |
| `beam_search.PruneStrategy/BeamCandidate/BeamSearchConfig` | `7d2a879` | data + config | Correct; defaults agree with KGEBeamSearchSpec (CEG-COR-110) | Keep |
| `beam_search._CascadeTransformation` | `7d2a879` | ordered composition | Correct; misplaced (KGE-032) | Move |
| `beam_search.BeamSearchEngine._score_candidate` | `7d2a879` | candidate objective | Wrong objective (KGE-002); constant fallback (KGE-003); cost (KGE-035) | Correct |
| `beam_search._stopping_criterion` | `7d2a879` | MRR/param stop | No caller (KGE-039) | Connect |
| `beam_search._generate_successors/_make_*_variants/_build_transformation/_compose/_composed_transformation` | `7d2a879` | successor grid (52 per parent) | Correct | Keep |
| `beam_search._prune_by_threshold/_prune_by_constraint` | `7d2a879` | pruning | Correct; a raising validator propagates here but is swallowed in scoring (inconsistent) | Keep |
| `beam_search._prune_by_diversity` | `7d2a879` | pruning | KGE-001 | Correct |
| `beam_search._candidate_similarity/_param_similarity` | `7d2a879` | chain similarity | Correct | Keep |
| `beam_search.search` | `7d2a879` | main loop | KGE-003; returns only the last level; _next_id not reset per run | Correct |
| `ensemble.FusionStrategy/RankAggregationMethod` | `3525fdd` | enums | MEDIAN/MAX/CONDORCET/KEMENY unimplemented (KGE-017/039) | Correct |
| `ensemble.VariantScore/EnsembleResult` | `3525fdd` | records | Range validated at construction only | Keep |
| `ensemble.WeightedDistributionScore` | `3525fdd` | WDS | Formula correct; KGE-021 | Correct |
| `ensemble.RankAggregationEnsemble` | `3525fdd` | Borda/Plurality; _rrf_score | Borda/Plurality as documented; KGE-017; _rrf_score dead | Correct |
| `ensemble.MixtureOfExpertsEnsemble` | `3525fdd` | softmax gate | KGE-016; unused ctor args; compute_entropy_confidence dead | Correct |
| `ensemble.EnsembleController` | `3525fdd` | router | Strategy resolution correct (RU-124); KGE-018/019/020 | Correct |
| `pareto_ensemble (helpers, ParetoEnsembleResult, ParetoEnsembleController)` | `2f1d86e` | front across strategies | Dominance loop logically correct; KGE-034 | Correct |
| `cross_dimensional_ensemble (DimensionalScore, CrossDimensionalResult, CrossDimensionalEnsemble)` | `173b0a7` | 2-pass fusion | KGE-013/014/015; no consumer | Correct |

## Import and call graph (inside the package)
- `parked` imports nothing from the package at load time (settings read lazily).
- `transformations` imports only NumPy.
- `compound_e3d` -> `config.schema`, `config.settings`, `parked`, `transformations`; function-level import of `beam_search._CascadeTransformation` in `_compound_sgd_step` and `_distance`.
- `beam_search` -> `compound_e3d` (module level), `parked`, `transformations`, `config.schema`, `config.settings`.
- `ensemble` -> `config.schema`, `config.settings`, NumPy. Not parked.
- `pareto_ensemble` -> `ensemble`, `parked`, `engine.scoring.pareto._dominates` (private name).
- `cross_dimensional_ensemble` -> `parked` only.

## Callers outside the package (GitHub code search at baseline)
| Symbol | External caller |
|---|---|
| `parked.*` | `engine/handlers.py` (`trigger_kge`, `kge_status`), `engine/hoprag` |
| `construct_compound_e3d` | `engine/handlers.py` `trigger_kge` only |
| `CompoundE3D.train`, `score_triple`, `compute_kge_scores`, `predict_tail` | tests only |
| `BeamSearchEngine`, `ParetoEnsembleController`, `CrossDimensionalEnsemble`, `EnsembleController` | tests only |
| `kge_score` property | read by `engine/scoring/assembler.py` `_compile_kge`; mentioned in `engine/scoring/confidence.py`; **no writer** |

## Execution trace as it exists
1. Admin `trigger_kge`: `kge_enabled` check -> domain bind -> model-name check -> `construct_compound_e3d` -> refuses (parked). Un-parked: model built and dropped, `SHOW INDEXES` name check, `kge_activated`.
2. Nothing calls `train`, nothing extracts triples, nothing writes.
3. Match path: a pack dimension with `computation: kge` compiles to `coalesce(<alias|candidate>.<prop|kge_score>, default)` regardless of `kge_enabled`; with no writer it yields the default.

## Feature-gate behaviour (exact)
| Gate | Default | Read by | Effect |
|---|---|---|---|
| `parked_subsystems_enabled` | False | `parked.parked_subsystems_enabled()` | Only literal `True` lets the four parked constructors and the gateway proceed |
| `kge_enabled` | False | `handlers.trigger_kge` (raises FeatureNotEnabled); `CompoundE3D.train` (returns status skipped); `BeamSearchEngine.search` (returns skipped); `EnsembleController.predict` (returns a 0.0 'disabled' result) | Four different disabled behaviours; not read by the assembler |
| `kge_embedding_dim` | 256 (engine) / 300 (chassis/auth/settings.py) | `CompoundE3DConfig.from_settings` (no caller), `kge_status` | Reporting only |
| `kge_confidence_threshold` | 0.3 | `EnsembleController.predict` | Filter, bypassed when all fail (KGE-019) |
