<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Complete defect inventory
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Severity: S1 blocks KGE from functioning as designed; S2 wrong result or misleading success; S3 robustness, validation or resource defect; S4 hygiene or placement.
Class: *defect* (code is wrong against its own stated behaviour), *contract violation* (a written contract or docstring obligation is not met), *contract gap* (no contract defines the behaviour; routed to the owner), *architecture*.
Owner: every audited file carries `owner: engine-team` in its L9_META header; contract gaps go to the same team in its role as owner of `docs/contracts/KGE_EMBEDDINGS.md` and CONTRACT-20. `engine/config/schema.py` changes are Ask-First per repository history.

| ID | Sev | Class | Title | Evidence |
|---|---|---|---|---|
| KGE-001 | S2 | defect | Diversity pruning keeps near-duplicates | executed |
| KGE-002 | S1 | defect | Beam search objective is distance-from-identity, not model quality; results are never applied | executed |
| KGE-003 | S2 | defect | Search on a model without embeddings returns an unqualified empty result | executed |
| KGE-004 | S2 | defect | Training is not reproducible | executed |
| KGE-005 | S3 | defect | epochs=0 trains max_epochs | executed |
| KGE-006 | S2 | defect | Training on zero triples reports 'completed' and marks the model trained | executed |
| KGE-007 | S2 | contract violation | score_triple never reaches 1.0; calibration is not applied to the documented kge_score producer | executed |
| KGE-008 | S3 | defect | predict_tail(candidates=[]) ranks the whole entity table | executed |
| KGE-009 | S2 | defect | Per-block operators skip the trailing coordinate at the contract dimension 256 | executed |
| KGE-010 | S3 | defect | Integer input vectors are silently truncated | executed |
| KGE-011 | S3 | contract violation | Transformation invariants stated in the module docstring are not implemented | executed |
| KGE-012 | S1 | defect | trigger_kge reports kge_activated without training or writing anything | read-only |
| KGE-013 | S2 | defect | Cross-dimensional pass 2 discards configured weights | executed |
| KGE-014 | S3 | defect | Duplicate dimension names produce out-of-range intermediate scores | executed |
| KGE-015 | S3 | contract gap | query_context is accepted and never read | read-only |
| KGE-016 | S2 | defect | Mixture-of-experts final_score has different semantics from the other strategies | executed |
| KGE-017 | S2 | defect | Condorcet and Kemeny silently run Borda and report their own name | executed |
| KGE-018 | S2 | contract gap | Disabled KGE yields score-bearing results instead of a refusal | executed |
| KGE-019 | S3 | contract gap | Confidence threshold is bypassed when every score is below it | read-only |
| KGE-020 | S3 | defect | Audit log omits single-variant, fallback and disabled decisions | executed |
| KGE-021 | S3 | defect | Degenerate WDS parameters surface as ZeroDivisionError and are masked as fallback_mean | executed |
| KGE-022 | S2 | defect | Unknown candidate can score 1.0 against the ICP | executed |
| KGE-023 | S3 | defect | Calibration accepts non-finite distances and non-binary labels | executed |
| KGE-024 | S1 | contract gap | No model-revision or graph-snapshot binding, provenance or invalidation for KGE scores | read-only |
| KGE-025 | S1 | contract gap | A triple score is consumed as a context-free node property | read-only |
| KGE-026 | S2 | defect | KGE scoring dimension reads a property that no engine code writes | read-only |
| KGE-027 | S3 | defect | Second settings definition carries kge_embedding_dim = 300 | read-only |
| KGE-028 | S3 | defect | KGEEnsembleSpec.cypherweight/kgeweight have no reader; strategy is unvalidated at admission | read-only |
| KGE-029 | S2 | defect | CompoundE3DConfig fields are accepted and ignored | executed |
| KGE-030 | S3 | defect | scoring_mode is read but cannot be set | executed |
| KGE-031 | S1 | defect | No persistence, restoration or graph writeback for the model | executed |
| KGE-032 | S4 | architecture | _CascadeTransformation is owned by the parked beam-search module and imported privately by CompoundE3D | read-only |
| KGE-033 | S3 | defect | Parking is enforced only at construction | executed |
| KGE-034 | S3 | defect | Pareto ensemble objectives are degenerate and the dominance loop is a second copy | read-only |
| KGE-035 | S3 | defect | Beam search cost is prohibitive at contract defaults | read-only |
| KGE-036 | S3 | defect | Negative sampling is unfiltered | read-only |
| KGE-037 | S2 | defect | ICP scoring mutates the shared entity table during the call | executed |
| KGE-038 | S2 | contract violation | CONTRACT-20 has no enforcement: no scanner rule and no tenant identity in the model | read-only |
| KGE-039 | S4 | architecture | Unreachable code and declared-but-unimplemented members | read-only |

### KGE-001 — Diversity pruning keeps near-duplicates
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/beam_search.py@7d2a879 BeamSearchEngine._prune_by_diversity
- **Obligation:** Docstring/test intent: 'filters similar candidates'; CEG-COR-109 duplicate pruning
- **Expected:** A candidate is dropped when it is >= diversity_threshold similar to ANY kept candidate
- **Observed:** Uses min() over kept, so it is dropped only when similar to EVERY kept candidate; kept=['a','b','dup']
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_001_*
- **Root cause:** min_sim should be max_sim
- **Owner:** engine-team
- **Affected consumers:** Beam contents, depth_levels, final variants
- **Minimal remediation:** Replace min(...) with max(...) in the one expression
- **Regression test:** Witness 001 (3 candidates, 2 types)
- **Acceptance:** Witness passes; existing TestDiversity*/TestPruningSeesCompleteCascade stay green
- **Sequencing:** Phase A, independent
- **Confidence:** High

### KGE-002 — Beam search objective is distance-from-identity, not model quality; results are never applied
- **Severity / class:** S1 / defect
- **Revision / location:** `c2093da` — engine/kge/beam_search.py@7d2a879 _score_candidate, search, CascadeVariant, _stopping_criterion
- **Obligation:** Module docstring: 'Score candidates using CompoundE3D model'; KGE_EMBEDDINGS.md 'Link prediction: Beam search'; CascadeVariant.val_mrr
- **Expected:** Candidate cascades are scored through CompoundE3D triple scoring (validation MRR) and the winner feeds the model's operator cascades
- **Observed:** Score = mean 1/(1+||T(e)-e||); never calls model scoring; top-3 at dim 256 are the three 15-degree rotations (smallest perturbation offered). CascadeVariant and _stopping_criterion have no caller; search() output has no consumer and never reaches CompoundE3D._head_ops/_tail_ops
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_002_*; evidence/beam_perf_and_fallback.txt
- **Root cause:** Placeholder objective left after the random stub was replaced; MRR path never wired
- **Owner:** engine-team
- **Affected consumers:** Anything consuming 'variants' (none today)
- **Minimal remediation:** Score a cascade by installing it as the candidate head/tail ops and evaluating existing CompoundE3D._distance over validation triples; feed CascadeVariant/_stopping_criterion already present; add a setter on CompoundE3D for the selected cascade. No new layer
- **Regression test:** Witness 002 plus an MRR-ordering test on a synthetic relation that needs a rotation
- **Acceptance:** Beam ranks a known-correct cascade above identity-like ones; selected cascade changes _distance
- **Sequencing:** Phase D; after KGE-032, KGE-004
- **Confidence:** High — Whether beam search should select per-relation cascades or one global cascade is not stated in any contract read (gap)

### KGE-003 — Search on a model without embeddings returns an unqualified empty result
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/beam_search.py@7d2a879 _score_candidate fallback, search
- **Obligation:** Docstring: 'random scoring ONLY if no embeddings (bootstrap)'; PARKED_SUBSYSTEMS.md 'never a silent no-op'
- **Expected:** Explicit refusal or status when the model has no embeddings
- **Observed:** default_rng(0) is re-created per call so every candidate gets the same constant (about 0.19) below the default threshold 0.3; all 52 are pruned; result has variants=[] and no status key. An emptied beam also discards all earlier depth levels' winners
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_003_*; evidence/beam_perf_and_fallback.txt
- **Root cause:** Fallback is neither random nor refusing; no empty-beam handling
- **Owner:** engine-team
- **Affected consumers:** Callers of search()
- **Minimal remediation:** Raise ValueError (or return status='no_embeddings') before the loop when model has no embeddings; stop and return the last non-empty beam when a level empties
- **Regression test:** Witness 003
- **Acceptance:** Witness passes; audit_trail records the early stop
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-004 — Training is not reproducible
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee CompoundE3D.train
- **Obligation:** transformations.py invariant 'Deterministic'; repo test _seeded_rng comment 'train() draws from an unseeded default_rng()'; model-revision binding needs reproducible fits
- **Expected:** Same triples + config + seed give identical embeddings
- **Observed:** np.random.default_rng() unseeded; no seed in CompoundE3DConfig; two runs differ. Entity iteration over a set also makes init order hash-dependent across processes
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_004_*
- **Root cause:** No seed plumbed; set iteration
- **Owner:** engine-team
- **Affected consumers:** Any stored kge_score, any model revision id
- **Minimal remediation:** Add seed to CompoundE3DConfig, default_rng(seed), iterate sorted(entities)
- **Regression test:** Witness 004 (pass seed in config once the field exists)
- **Acceptance:** Bit-identical embeddings across two runs and across PYTHONHASHSEED values
- **Sequencing:** Phase C; prerequisite for KGE-024
- **Confidence:** High

### KGE-005 — epochs=0 trains max_epochs
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee train: 'epochs = epochs or self.config.max_epochs'
- **Obligation:** Explicit argument honoured
- **Expected:** 0 epochs, or ValueError
- **Observed:** Runs config.max_epochs (7 in witness)
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_005_*
- **Root cause:** Truthiness instead of 'is None'
- **Owner:** engine-team
- **Affected consumers:** Training callers
- **Minimal remediation:** 'epochs if epochs is not None else ...' plus reject negatives
- **Regression test:** Witness 005
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-006 — Training on zero triples reports 'completed' and marks the model trained
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee train
- **Obligation:** No misleading success
- **Expected:** Refusal or status other than completed; _trained stays False
- **Observed:** status='completed', _trained=True, 0 entities; later score_triple returns 0.0 for everything and predict_tail returns [] as if legitimately trained
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_006_*
- **Root cause:** No empty-input guard
- **Owner:** engine-team
- **Affected consumers:** trigger path, predict_tail, score consumers
- **Minimal remediation:** Raise ValueError on empty triples (or status='no_triples' without setting _trained)
- **Regression test:** Witness 006
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-007 — score_triple never reaches 1.0; calibration is not applied to the documented kge_score producer
- **Severity / class:** S2 / contract violation
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee score_triple, compute_kge_scores, calibrate_platt
- **Obligation:** Docstring: 'normalized score in [0, 1] where 1 = best'; compute_kge_scores 'score [0,1]' feeding assembler
- **Expected:** Zero-distance triple scores 1.0 (or the documented range states the real ceiling); calibrated probability used where calibration exists
- **Observed:** score = sigmoid(margin - d): ceiling 0.7311 at margin 1.0. Platt parameters are used only by score_against_icp, never by score_triple/compute_kge_scores
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_007_*
- **Root cause:** Margin-shifted sigmoid documented as a unit-range score
- **Owner:** engine-team
- **Affected consumers:** assembler KGE dimension (weight x value), EnsembleController inputs, confidence divergence check
- **Minimal remediation:** Decide one mapping (owner decision): either document range [0, sigmoid(margin)] or apply the existing Platt parameters in score_triple. Do not rescale silently
- **Regression test:** Witness 007 adapted to the chosen mapping
- **Acceptance:** Documented range equals observed range on a property test
- **Sequencing:** Phase B (needs owner decision)
- **Confidence:** High — Which mapping is intended is a semantic decision; routed to contract owner

### KGE-008 — predict_tail(candidates=[]) ranks the whole entity table
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee predict_tail: 'candidates or list(...)'
- **Obligation:** 'Rank candidate tails' for the given candidates
- **Expected:** []
- **Observed:** Returns top_k from all entities
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_008_*
- **Root cause:** Truthiness instead of 'is None'
- **Owner:** engine-team
- **Affected consumers:** Candidate generation: an empty gate result would be replaced by global predictions
- **Minimal remediation:** 'if candidates is None'
- **Regression test:** Witness 008
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-009 — Per-block operators skip the trailing coordinate at the contract dimension 256
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/transformations.py@2975485 Rotation/Hyperplane/Shear/LinearMap3D.apply (range(0, len-2, 3)) vs Scale/Translation/Flip
- **Obligation:** CONTRACT-20 'CompoundE3D 256-dim'; operators act on the embedding
- **Expected:** All operators cover the same coordinates, or the dimension is constrained to a multiple of 3
- **Observed:** 256 = 85*3 + 1. Rotation, Hyperplane, Shear leave index 255 untouched; Flip(axis=0), Translation and Scale modify it. Hyperplane((1,0,0),0) and Flip(0) are the same reflection yet differ at index 255
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_009_*
- **Root cause:** Block loop with silent remainder; contract dimension not divisible by 3
- **Owner:** engine-team
- **Affected consumers:** Every distance and score
- **Minimal remediation:** Make the remainder rule uniform: Flip and Translation leave coordinates beyond the last complete 3-block untouched, as Rotation/Hyperplane/Shear already do, and state the rule in the module docstring. Whether the contract dimension should instead become a multiple of 3 is a contract-owner decision (CONTRACT-20 fixes 256)
- **Regression test:** Witness 009
- **Acceptance:** Flip and Hyperplane agree for dims 6, 8, 256
- **Sequencing:** Phase B (touches a contract value)
- **Confidence:** High — Gradients are consistent with the forward pass (control test passes at dim 8 and 256); this is a consistency defect, not a gradient defect

### KGE-010 — Integer input vectors are silently truncated
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/transformations.py@2975485 Rotation/Hyperplane/Shear.apply (np.copy keeps dtype)
- **Obligation:** Type annotation float64; no silent data loss
- **Expected:** Float result or TypeError
- **Observed:** Rotation(45, z).apply(array([1,0,0])) returns [0,0,0]
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_010_*
- **Root cause:** out = np.copy(embedding) inherits int dtype
- **Owner:** engine-team
- **Affected consumers:** Any caller passing lists/ints
- **Minimal remediation:** np.asarray(embedding, dtype=np.float64) at entry of apply
- **Regression test:** Witness 010
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-011 — Transformation invariants stated in the module docstring are not implemented
- **Severity / class:** S3 / contract violation
- **Revision / location:** `c2093da` — engine/kge/transformations.py@2975485 module docstring; Flip, Scale, Rotation
- **Obligation:** Docstring: 'to_dict()/from_dict()', 'Parameter ranges validated on construction', Rotation axis 'Normalized on construction', 'All transformations are invertible'
- **Expected:** As documented
- **Observed:** No from_dict anywhere; only Scale validates and it accepts NaN/inf; Flip(axis=5) accepted; Rotation stores and serialises the unnormalised axis; zero-axis Rotation/zero-normal Hyperplane return the input object itself (alias) and are not validated; Shear with singular matrix raises LinAlgError only at inverse()
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_011_* (3 tests)
- **Root cause:** Docstring ahead of code
- **Owner:** engine-team
- **Affected consumers:** Serialisation of BeamCandidate chains, audit trail, any restore path
- **Minimal remediation:** Add __post_init__ validation (Flip axis in {0,1,2}; finite Scale; non-zero axis/normal) and one from_dict dispatcher keyed on the existing 'type' field
- **Regression test:** Witnesses 011 + round-trip property test for all 7 types
- **Acceptance:** to_dict -> from_dict -> apply equals original for all types
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-012 — trigger_kge reports kge_activated without training or writing anything
- **Severity / class:** S1 / defect
- **Revision / location:** `c2093da` — engine/handlers.py handle_admin subaction trigger_kge (hunk from 7bba1c6; return block confirmed at baseline by code search)
- **Obligation:** SI-04 'reports kge_activated only after ... index'; lifecycle in CompoundE3D docstring (train -> write_to_graph)
- **Expected:** Activation implies a trained model whose scores are available to the KGE dimension
- **Observed:** When un-parked: builds CompoundE3D, discards it, checks only that an index with the expected NAME exists (not that it is a vector index, nor its dimension), returns status kge_activated. No triple extraction, no train(), no writeback
- **Evidence:** Read-only evidence (not executed). evidence/handlers_trigger_kge_hunk.md
- **Root cause:** Activation was reduced to a smoke check; the pipeline behind it was never built
- **Owner:** engine-team
- **Affected consumers:** Operators, kge_status, any pack with a kge dimension
- **Minimal remediation:** After KGE-031: extract triples for spec.kge.trainingrelations through the existing GraphDriver, train, write, then report. Until then return a status that says what was verified ('kge_index_verified'), not 'activated'
- **Regression test:** Handler test with a fake driver asserting no 'kge_activated' unless train+write were called; SHOW INDEXES check includes type and dimension
- **Acceptance:** Status wording matches what ran
- **Sequencing:** Phase D; after KGE-031
- **Confidence:** Medium — handlers.py at baseline was not read in full (file exceeds connector limit); parked path is unaffected

### KGE-013 — Cross-dimensional pass 2 discards configured weights
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/cross_dimensional_ensemble.py@173b0a7 _compute_context_attention, _attention_fusion
- **Obligation:** Docstring: weights 'from domain spec'; CONTRACT weight ceiling semantics (a 0-weight dimension does not rank)
- **Expected:** A zero-weight dimension cannot move the fused score
- **Observed:** Pass 2 weights are softmax(-|score - fused|) only; dims (a:1.0,w=1) and (b:0.0,w=0) give final 0.7311 instead of 1.0
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_013_*
- **Root cause:** Attention replaces instead of modulating the configured weight
- **Owner:** engine-team
- **Affected consumers:** Any consumer of CrossDimensionalResult (none live)
- **Minimal remediation:** Multiply attention by ds.weight before normalising
- **Regression test:** Witness 013
- **Acceptance:** Witness passes; equal-weight behaviour unchanged
- **Sequencing:** Phase B
- **Confidence:** High

### KGE-014 — Duplicate dimension names produce out-of-range intermediate scores
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/cross_dimensional_ensemble.py@173b0a7 fuse
- **Obligation:** Scores in [0,1]
- **Expected:** Rejection or in-range result
- **Observed:** Attention dict collapses duplicates while the sum iterates all rows: pass_2_score = 2.0 (final clipped to 1.0, contributions overwritten)
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_014_*
- **Root cause:** Dict keyed by name, list iterated by row; no input validation (range, NaN, negative weight also unchecked)
- **Owner:** engine-team
- **Affected consumers:** Same
- **Minimal remediation:** Validate at fuse entry: unique names, finite score in [0,1], weight >= 0
- **Regression test:** Witness 014
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-015 — query_context is accepted and never read
- **Severity / class:** S3 / contract gap
- **Revision / location:** `c2093da` — engine/kge/cross_dimensional_ensemble.py@173b0a7 _compute_context_attention
- **Obligation:** Docstring 'query-context attention'
- **Expected:** Either used or removed
- **Observed:** Parameter is unused; attention depends only on scores
- **Evidence:** Read-only; no behavioural obligation exists to test against
- **Root cause:** Design not completed
- **Owner:** engine-team (contract owner for docs/contracts/KGE_EMBEDDINGS.md)
- **Affected consumers:** None live
- **Minimal remediation:** Route to owner: define what context means or drop the parameter
- **Regression test:** n/a until defined
- **Acceptance:** Decision recorded
- **Sequencing:** Phase B
- **Confidence:** High — Genuine gap: no contract defines the expected effect

### KGE-016 — Mixture-of-experts final_score has different semantics from the other strategies
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd MixtureOfExpertsEnsemble.fuse vs WeightedDistributionScore.fuse and the single-variant path
- **Obligation:** EnsembleResult.final_score is one quantity ('fused value written as kge_score')
- **Expected:** Same inputs duplicated give the same score
- **Observed:** MoE returns sum(g_i * s_i * c_i): confidence discounts the score. One variant (0.9, conf 0.5) gives 0.9; two identical give 0.45. WDS gives 0.9 in both
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_016_*
- **Root cause:** Gate applied to competency (score x confidence) instead of score
- **Owner:** engine-team
- **Affected consumers:** ParetoEnsemble 'accuracy' objective (MoE systematically lower), kge_score
- **Minimal remediation:** final = dot(gate_weights, scores); keep competency only for the gate
- **Regression test:** Witness 016
- **Acceptance:** Witness passes; MoE in [min score, max score]
- **Sequencing:** Phase B
- **Confidence:** High

### KGE-017 — Condorcet and Kemeny silently run Borda and report their own name
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd RankAggregationEnsemble.fuse
- **Obligation:** RU-124/CEG-COR-111: an unimplemented strategy is rejected, 'never silently replaced'
- **Expected:** ValueError
- **Observed:** Borda result with fusion_strategy='condorcet'/'kemeny'. Also fusion_strategy is the method name ('borda') while the controller audit records 'rankaggregation'
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_017_* (2 params)
- **Root cause:** Else-branch fallback
- **Owner:** engine-team
- **Affected consumers:** Audit/provenance of fused scores
- **Minimal remediation:** Raise ValueError for methods without their own rule; report one consistent strategy label
- **Regression test:** Witness 017
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-018 — Disabled KGE yields score-bearing results instead of a refusal
- **Severity / class:** S2 / contract gap
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd EnsembleController.predict; engine/kge/pareto_ensemble.py@2f1d86e predict_pareto
- **Obligation:** PARKED_SUBSYSTEMS.md 'never a fake success' (parked calls); consumer must distinguish 'no score' from 0.0
- **Expected:** No result object carrying final_score=0.0 enters a front
- **Observed:** predict returns EnsembleResult(final_score=0.0, fusion_strategy='disabled'); predict_pareto places three such results on the front and select_by_priority returns one. Existing test test_predict_skips_when_disabled expects a 'disabled result' object (its assertions were not read)
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_018_*
- **Root cause:** Skip encoded as a value
- **Owner:** engine-team (contract owner)
- **Affected consumers:** kge_score writeback, confidence divergence
- **Minimal remediation:** Owner decision: raise FeatureNotEnabled-style error or return None; at minimum predict_pareto must drop 'disabled' results
- **Regression test:** Witness 018
- **Acceptance:** Witness passes
- **Sequencing:** Phase B
- **Confidence:** Medium — EnsembleController itself is not parked; whether its disabled path must refuse is not stated - gap

### KGE-019 — Confidence threshold is bypassed when every score is below it
- **Severity / class:** S3 / contract gap
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd predict
- **Obligation:** kge_confidence_threshold = 0.3 (KGE_EMBEDDINGS.md)
- **Expected:** Defined behaviour for all-below-threshold
- **Observed:** Logs a warning and fuses all scores anyway
- **Evidence:** Read-only
- **Root cause:** Fallback chosen without a contract
- **Owner:** engine-team (contract owner)
- **Affected consumers:** kge_score
- **Minimal remediation:** Owner decision: refuse or keep; document
- **Regression test:** After decision
- **Acceptance:** Documented and tested
- **Sequencing:** Phase B
- **Confidence:** High — Gap

### KGE-020 — Audit log omits single-variant, fallback and disabled decisions
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd predict
- **Obligation:** Class docstring: 'Log ensemble decisions for audit'
- **Expected:** Every decision logged
- **Observed:** Only the multi-variant success path appends
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_020_*
- **Root cause:** Early returns before the append
- **Owner:** engine-team
- **Affected consumers:** Audit consumers
- **Minimal remediation:** Append on every return path with the path label
- **Regression test:** Witness 020 (+ fallback path)
- **Acceptance:** All four paths logged
- **Sequencing:** Phase A
- **Confidence:** High — audit_log is also unbounded and returned by reference

### KGE-021 — Degenerate WDS parameters surface as ZeroDivisionError and are masked as fallback_mean
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/ensemble.py@3525fdd WeightedDistributionScore
- **Obligation:** Module invariant 'weights sum to 1.0'; input validation
- **Expected:** ValueError at construction
- **Observed:** weights summing to 0 or temperature 0 raise ZeroDivisionError in fuse; the controller's broad except turns it into a 'fallback_mean' result. Negative weights are accepted
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_021_*
- **Root cause:** No parameter validation
- **Owner:** engine-team
- **Affected consumers:** Fused score provenance
- **Minimal remediation:** Validate weights (finite, >= 0, sum > 0) and temperature > 0 in __init__
- **Regression test:** Witness 021
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-022 — Unknown candidate can score 1.0 against the ICP
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee score_against_icp, calibrate_platt
- **Obligation:** Unknown entity must not look like a match
- **Expected:** 0.0 or an error
- **Observed:** Unknown entity distance is inf; with a negative fitted alpha (fit on distances [1,2,3,4], labels [0,0,1,1] gives alpha = -24.8) the logit is +inf and the score is 1.0. alpha is unconstrained and optimiser success is not checked
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_022_*; evidence/beam_perf_and_fallback.txt
- **Root cause:** inf distance passed through an unconstrained calibration
- **Owner:** engine-team
- **Affected consumers:** ICP scoring consumers
- **Minimal remediation:** Return 0.0 / raise when distance is non-finite; bound alpha >= 0 in L-BFGS-B (bounds already supported by the SciPy call in use); check result.success
- **Regression test:** Witness 022
- **Acceptance:** Witness passes
- **Sequencing:** Phase B
- **Confidence:** High

### KGE-023 — Calibration accepts non-finite distances and non-binary labels
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee calibrate_platt
- **Obligation:** Input validation
- **Expected:** ValueError
- **Observed:** inf distance accepted; parameters fitted (alpha 16.0, beta 19.6) with no error; labels are not checked to be 0/1; single-class input is accepted
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_023_*
- **Root cause:** Only length is validated
- **Owner:** engine-team
- **Affected consumers:** Calibration
- **Minimal remediation:** Validate finite distances, labels in {0,1}, both classes present
- **Regression test:** Witness 023
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-024 — No model-revision or graph-snapshot binding, provenance or invalidation for KGE scores
- **Severity / class:** S1 / contract gap
- **Revision / location:** `c2093da` — No field exists in engine/kge/compound_e3d.py@646a8ee, EnsembleResult, or the assembler KGE dimension
- **Obligation:** Audit scope: revision/snapshot binding, provenance, uncertainty, invalidation
- **Expected:** A stored score identifies the model revision and graph snapshot that produced it and can be invalidated
- **Observed:** CompoundE3D has no revision id, no training-set fingerprint, no save/load; a kge_score property would be an anonymous float on a graph node, indistinguishable from authoritative evidence and never invalidated when the graph changes
- **Evidence:** Read-only: absence verified across engine/kge and by code search for kge_score
- **Root cause:** Contract never specified it (KGE_EMBEDDINGS.md has no such clause)
- **Owner:** engine-team (owner of docs/contracts/KGE_EMBEDDINGS.md / CONTRACT-20)
- **Affected consumers:** Assembler, absent_sources/dimension_known projections, any audit of a match
- **Minimal remediation:** Route to contract owner: add clauses to KGE_EMBEDDINGS.md; implementation can reuse existing property-write and DimensionWeight-style keyed nodes rather than a new layer
- **Regression test:** Specified after the contract exists
- **Acceptance:** Contract clause + test
- **Sequencing:** Phase D gate: must precede any writeback (KGE-031)
- **Confidence:** High — Genuine upstream gap

### KGE-025 — A triple score is consumed as a context-free node property
- **Severity / class:** S1 / contract gap
- **Revision / location:** `c2093da` — engine/scoring/assembler.py _compile_kge: coalesce(<alias|candidate>.<candidateprop|kge_score>, default)
- **Obligation:** Audit scope: 'no loss of relational context during score consumption'; CONTRACT-13 gate-then-score in Cypher
- **Expected:** The score consumed for a (query, candidate) pair is the score of that pair's triple
- **Observed:** compute_kge_scores(head, relation, candidates) is relative to a head and relation; the consumer reads one property per node, so head and relation are lost unless the property sits on a traversal alias. No contract says which head/relation a stored kge_score refers to
- **Evidence:** Read-only evidence (not executed). code-search fragments of _compile_kge and its unit tests
- **Root cause:** Producer is per-triple, consumer is per-node
- **Owner:** engine-team (contract owner)
- **Affected consumers:** Match ranking
- **Minimal remediation:** Route to contract owner: define the stored grain (edge property between query-side and candidate nodes read through the existing traversal alias path, which _compile_kge already supports)
- **Regression test:** After definition
- **Acceptance:** Contract clause + compile test
- **Sequencing:** Phase D gate
- **Confidence:** Medium — _compile_kge body seen only as search fragments and tests, not the full function

### KGE-026 — KGE scoring dimension reads a property that no engine code writes
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/scoring/assembler.py _compile_kge; whole repo (code search 'kge_score')
- **Obligation:** EnsembleResult docstring: final_score 'written to Neo4j as kge_score'; CompoundE3D docstring 'written to Neo4j as node properties'
- **Expected:** A producer exists for every property a served dimension reads (same rule the repo applied to importance/helpfulness, SCR-11)
- **Observed:** Only reader: assembler. No writer in engine/, chassis/ or tools/. A pack declaring computation: kge therefore scores defaultwhennull for every candidate, and the assembler does not consult kge_enabled
- **Evidence:** Read-only evidence (not executed). evidence/code_search_notes.md
- **Root cause:** Writeback never implemented
- **Owner:** engine-team
- **Affected consumers:** Any pack with a kge dimension; weight budget spent on a constant
- **Minimal remediation:** No change while parked beyond documenting 'no producer' the way SCR-11 did; real fix is KGE-031 after KGE-024/025
- **Regression test:** Admission-style test: a kge dimension with no producer is reported
- **Acceptance:** Documented status matches code
- **Sequencing:** Phase D
- **Confidence:** Medium — Based on GitHub code search (index), not a full-tree grep

### KGE-027 — Second settings definition carries kge_embedding_dim = 300
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — chassis/auth/settings.py (KGE block) vs engine/config/settings.py (256)
- **Obligation:** CONTRACT-20 '256-dim'; T5-01 'Unify KGE embedding dim to 256'
- **Expected:** One authority, 256
- **Observed:** chassis/auth/settings.py declares kge_embedding_dim: int = 300
- **Evidence:** Read-only evidence (not executed). evidence/code_search_notes.md
- **Root cause:** Stale duplicate missed by T5-01
- **Owner:** engine-team
- **Affected consumers:** Anything importing the chassis settings class
- **Minimal remediation:** Set to 256 or delete the KGE block if that class is not the runtime authority
- **Regression test:** Extend test_default_kge_config to the chassis class
- **Acceptance:** Both equal 256 or one removed
- **Sequencing:** Phase A
- **Confidence:** Medium — Whether chassis/auth/settings.py is loaded at runtime was not established

### KGE-028 — KGEEnsembleSpec.cypherweight/kgeweight have no reader; strategy is unvalidated at admission
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/config/schema.py KGEEnsembleSpec; engine/kge/ensemble.py@3525fdd
- **Obligation:** ensemble.py 'Consumes: KGEEnsembleSpec (strategy, cypherweight, kgeweight)'
- **Expected:** Declared fields are consumed or removed; invalid strategy rejected at pack validation
- **Observed:** Code search finds the two weights only in schema, JSON schema, a fixture and tests. strategy is a bare str; an invalid value fails only when default_strategy is first read
- **Evidence:** Read-only evidence (not executed). evidence/code_search_notes.md
- **Root cause:** Spec ahead of implementation
- **Owner:** engine-team
- **Affected consumers:** Pack authors
- **Minimal remediation:** Owner decision; smallest: constrain strategy with the existing FusionStrategy values in the schema (schema.py is Ask-First) and mark the weights unconsumed in the contract
- **Regression test:** Schema test
- **Acceptance:** Invalid strategy fails validation
- **Sequencing:** Phase D
- **Confidence:** Medium — schema.py not read in full

### KGE-029 — CompoundE3DConfig fields are accepted and ignored
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee CompoundE3DConfig, train
- **Obligation:** KGE_EMBEDDINGS.md 'Training relations: derived from spec.ontology.edges'; config semantics
- **Expected:** training_relations restricts training; negative_sample_size, batch_size, regularization take effect
- **Observed:** train() trains every relation in the input (relation 'B' trained with training_relations=['A']); one negative per positive regardless of negative_sample_size=64; no batching; no regularisation term
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_029_*
- **Root cause:** 'Simplified training loop' (SI-02)
- **Owner:** engine-team
- **Affected consumers:** Training soundness (the un-park condition)
- **Minimal remediation:** Filter triples by training_relations when non-empty; loop negative_sample_size negatives; apply L2 with the existing regularization value; drop batch_size or use it
- **Regression test:** Witness 029 + negative-count spy
- **Acceptance:** Each field changes behaviour or is removed
- **Sequencing:** Phase C
- **Confidence:** High — SI-02 is the recorded parking reason; listed here only as code-correctness evidence

### KGE-030 — scoring_mode is read but cannot be set
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee _effective_ops (getattr(self.config,'scoring_mode','complete')), _distance docstring
- **Obligation:** Docstring: three modes 'controlled by self.config.scoring_mode'
- **Expected:** Field exists
- **Observed:** CompoundE3DConfig(scoring_mode='head') raises TypeError; modes 'head'/'tail' are unreachable
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_030_*
- **Root cause:** Field never added
- **Owner:** engine-team
- **Affected consumers:** None
- **Minimal remediation:** Add the field with validation of the three literals
- **Regression test:** Witness 030
- **Acceptance:** Witness passes
- **Sequencing:** Phase A
- **Confidence:** High

### KGE-031 — No persistence, restoration or graph writeback for the model
- **Severity / class:** S1 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee class docstring lifecycle step 6
- **Obligation:** Docstring 'write_to_graph() - persist kge_score properties'; KGE_EMBEDDINGS.md 'Vector index: Neo4j'
- **Expected:** Method exists; embeddings can be saved, restored and written
- **Observed:** No write_to_graph, save, load, to_dict or from_dict on CompoundE3D; nothing creates or populates the vector index that trigger_kge checks
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_031_*
- **Root cause:** Lifecycle never completed
- **Owner:** engine-team
- **Affected consumers:** trigger_kge, assembler KGE dimension, vector index
- **Minimal remediation:** Implement writeback through the existing GraphDriver.execute_query with tenant database routing, after KGE-024/025 define grain and provenance
- **Regression test:** Witness 031 + fake-driver test capturing the write Cypher and tenant database
- **Acceptance:** Round trip train -> write -> read
- **Sequencing:** Phase D; after KGE-024, KGE-025, KGE-004
- **Confidence:** High

### KGE-032 — _CascadeTransformation is owned by the parked beam-search module and imported privately by CompoundE3D
- **Severity / class:** S4 / architecture
- **Revision / location:** `c2093da` — engine/kge/beam_search.py@7d2a879 _CascadeTransformation; engine/kge/compound_e3d.py@646a8ee function-level imports
- **Obligation:** Ownership: transformations.py is the unparked primitive owner
- **Expected:** Composition primitive lives with the primitives
- **Observed:** compound_e3d imports a private name from beam_search inside two hot functions (per-triple import lookup); beam_search imports compound_e3d at module level (cycle avoided only by the lazy import)
- **Evidence:** Read-only
- **Root cause:** Class added where first needed
- **Owner:** engine-team
- **Affected consumers:** CompoundE3D, beam search, repo test test_score_unchanged
- **Minimal remediation:** Move the class to transformations.py; re-export the old name from beam_search
- **Regression test:** Import test: compound_e3d does not import beam_search
- **Acceptance:** No behaviour change
- **Sequencing:** Phase A (first)
- **Confidence:** High

### KGE-033 — Parking is enforced only at construction
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/parked.py@1c5469b; entry points in compound_e3d, beam_search, pareto_ensemble, cross_dimensional_ensemble
- **Obligation:** PARKED_SUBSYSTEMS.md: 'no runtime path may construct, train or run them'
- **Expected:** train/search/predict_pareto/fuse refuse while parked
- **Observed:** An instance built while un-parked keeps training after the flag returns to False; object.__new__ or unpickling also bypasses __init__
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_033_*
- **Root cause:** Guard only in __init__
- **Owner:** engine-team
- **Affected consumers:** Parking guarantee after a flag flip in a long-lived process
- **Minimal remediation:** Call require_unparked() at the top of train, search, predict_pareto and CrossDimensionalEnsemble.fuse
- **Regression test:** Witness 033 for each of the four methods
- **Acceptance:** All four refuse
- **Sequencing:** Phase A
- **Confidence:** High — Default production state (flag False, nothing constructed) is unaffected - see 06

### KGE-034 — Pareto ensemble objectives are degenerate and the dominance loop is a second copy
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/pareto_ensemble.py@2f1d86e predict_pareto
- **Obligation:** '3-objective vector'; reuse of authoritative owners
- **Expected:** Three discriminating objectives; one dominance implementation
- **Observed:** min_confidence is identical for all strategies on the same input unless the threshold filter differs, so the front is effectively 2-D; 'accuracy' is biased by KGE-016; identity/fallback_mean/disabled results enter the front. The O(n^2) loop duplicates engine.scoring.pareto and imports the private _dominates
- **Evidence:** Read-only evidence (not executed). plus KGE-016/018 witnesses
- **Root cause:** Objectives chosen without checking variance across strategies
- **Owner:** engine-team
- **Affected consumers:** select_by_priority
- **Minimal remediation:** Fix KGE-016/018 first; exclude non-fused results; after #774 merges, call the shared front helper instead of the local loop
- **Regression test:** Front-membership test on a hand-computed case
- **Acceptance:** Hand-computed front matches
- **Sequencing:** Phase B; after #774 lands
- **Confidence:** Medium — engine/scoring/pareto.py at baseline not read; _dominates behaviour taken from PR #774 text

### KGE-035 — Beam search cost is prohibitive at contract defaults
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/beam_search.py@7d2a879 _score_candidate; engine/kge/transformations.py@2975485 per-block Python loops
- **Obligation:** Resource management
- **Expected:** Seconds at width 10, depth 3, dim 256
- **Observed:** Measured 3.58 s for depth 1 (52 candidates x 100 entities, dim 256) on the harness. Depth 2 and 3 score 520 cascades each with 2 and 3 ops: extrapolated to minutes (not measured)
- **Evidence:** evidence/beam_perf_and_fallback.txt
- **Root cause:** np.cross per 3-block in Python
- **Owner:** engine-team
- **Affected consumers:** Beam search
- **Minimal remediation:** Vectorise the block operators with reshape(-1,3) and a single matrix product (reuses NumPy already in use; also makes KGE-009 explicit)
- **Regression test:** Performance test with a bound, like tests/performance/test_pareto_numerics.py
- **Acceptance:** Depth-3 default search under an agreed bound; results bit-equal to the loop on dims divisible by 3
- **Sequencing:** Phase C
- **Confidence:** Medium — Timing is from the sandbox, not CI hardware

### KGE-036 — Negative sampling is unfiltered
- **Severity / class:** S3 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee train
- **Obligation:** Margin loss against corrupted triples
- **Expected:** Negative is not the true tail nor another known positive
- **Observed:** neg_t is drawn uniformly from all entities, including t itself (loss = margin with zero net gradient) and other true tails of (h, r)
- **Evidence:** Read-only
- **Root cause:** No filter
- **Owner:** engine-team
- **Affected consumers:** Training quality, reported final_loss
- **Minimal remediation:** Resample when (h, r, neg_t) is in the positive set (bounded retries)
- **Regression test:** Spy test: no sampled negative is a known positive
- **Acceptance:** Holds over 1000 draws
- **Sequencing:** Phase C
- **Confidence:** High — Effect size not quantified (outside scope: predictive value)

### KGE-037 — ICP scoring mutates the shared entity table during the call
- **Severity / class:** S2 / defect
- **Revision / location:** `c2093da` — engine/kge/compound_e3d.py@646a8ee score_against_icp
- **Obligation:** Shared-state safety; CEG-COR-112 intent (centroid not in candidate pool)
- **Expected:** No other reader can observe the synthetic entity
- **Observed:** '__ICP_CENTROID__' is inserted into _entity_embeddings for the duration of _distance; a concurrent predict_tail/similarity sees it as a real entity; two concurrent ICP calls can delete each other's key (KeyError in finally)
- **Evidence:** Executed on harness: FAILS as predicted. witnesses/test_kge_regression_witnesses.py::test_kge_037_*
- **Root cause:** Reuses the id-keyed _distance instead of a vector-level distance
- **Owner:** engine-team
- **Affected consumers:** Concurrent readers
- **Minimal remediation:** Factor the vector part of _distance into a helper taking embeddings and call it with the centroid; no table mutation
- **Regression test:** Witness 037
- **Acceptance:** Witness passes; CEG-COR-112 tests stay green
- **Sequencing:** Phase A
- **Confidence:** High — _icp_centroid is also not initialised in __init__ (hasattr check)

### KGE-038 — CONTRACT-20 has no enforcement: no scanner rule and no tenant identity in the model
- **Severity / class:** S2 / contract violation
- **Revision / location:** `c2093da` — contracts/contract_20.yaml (scanner_rules: []); engine/kge/compound_e3d.py@646a8ee
- **Obligation:** CONTRACT-20 postcondition 'Domain-specific, never cross-tenant'
- **Expected:** A model, its embeddings and its scores are bound to one tenant and mixing is refused
- **Observed:** CompoundE3D holds one untagged id->vector dict; nothing records or checks a tenant/domain; triples from two tenants can be trained into one instance; verification rests on one test class
- **Evidence:** Read-only evidence (not executed). contract_20.yaml and compound_e3d.py
- **Root cause:** Isolation delegated to callers that do not exist yet
- **Owner:** engine-team
- **Affected consumers:** Tenant isolation once writeback exists
- **Minimal remediation:** Carry domain_id on CompoundE3DConfig (from the bound admin domain, as _bind_admin_domain already provides) and refuse writes to another database
- **Regression test:** Test: writeback to a database other than config.domain_id raises
- **Acceptance:** Refusal proven
- **Sequencing:** Phase D with KGE-031
- **Confidence:** Medium — tests/contracts/test_contracts.py::TestContract20KGEEmbeddings was not read

### KGE-039 — Unreachable code and declared-but-unimplemented members
- **Severity / class:** S4 / architecture
- **Revision / location:** `c2093da` — beam_search: CascadeVariant, _stopping_criterion, unreachable 'model is None' guard; ensemble: _rrf_score, compute_entropy_confidence, FusionStrategy.MEDIAN/MAX, MixtureOfExpertsEnsemble(num_experts, learnable_gates), RankAggregationMethod.CONDORCET/KEMENY; compound_e3d: from_settings, similarity, embed, build_icp_centroid, score_against_icp, calibrate_platt (no caller outside tests)
- **Obligation:** Census: explicit disposition
- **Expected:** Connected or removed
- **Observed:** No production or intra-package caller found
- **Evidence:** Read-only + code search
- **Root cause:** Features sketched ahead of wiring
- **Owner:** engine-team
- **Affected consumers:** None
- **Minimal remediation:** Connect under KGE-002 (CascadeVariant, _stopping_criterion); leave the rest, documented as unwired, until a consumer exists
- **Regression test:** n/a
- **Acceptance:** Census kept current
- **Sequencing:** Phase D
- **Confidence:** Medium — Caller search is index-based
