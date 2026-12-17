<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# KGE beam search + ensembles: regression witnesses (CEG main c2093da0)

The CEG tree was only read: `git status --short` is empty before and after. The park was lifted only inside the scratch process, by setting `settings.parked_subsystems_enabled` and `kge_enabled` in memory. No repo config was changed.

- Witness script: `/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/ensemble/witness.py`
- Run it with: `cd /home/user/Cognitive.Engine.Graphs && .venv/bin/python -W ignore /tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/ensemble/witness.py`
- Outputs: `witness_stdout.txt` and `witness_output.json`, both in the same directory. The run exits with rc 0.

Each witness key below (for example `A1_*`) is a key in `witness_output.json`.

Repo pytest was **NOT RUN**: `.venv` has no `pytest` module.

Synthetic graph used in part A:
- 40 heads in 6 dimensions.
- tail = `Rotation(90°, z)`(head), so the true relation op gives MRR 1.0.

## A. Beam search (`engine/kge/beam_search.py`)

| id | claim | file:line | observed vs expected | class | sev | conf |
|---|---|---|---|---|---|---|
| ENS-01 | The objective is `mean 1/(1+‖T(e)−e‖)` over up to 100 entity embeddings, times a penalty factor for failed validators. It ignores relations, triples, `score_triple` and the model's operators. It measures how small the transformation is, not how well it fits. | 264-287 | **A1**: the identity cascade scores **1.0**, `flip∘flip` (a no-op) scores **1.0**, and the true relation op scores **0.3075**. Expected: the true op scores highest. | defect (KGE-002 confirmed) | high | high |
| ENS-02 | The candidate the objective picks does not improve link prediction. | 264-287, 590-597 | **A2**: there are 52 depth-1 candidates. The objective's best is `translation(0.1,0,0)` with MRR **0.2245**. The identity baseline has MRR 0.2382, and `rotation(90,z)` has MRR **1.0** but scores 0.3075. Spearman correlation between objective and MRR is 0.34. **A3**: the final depth-3 beam is three small translations, MRR **0.213**, which is worse than the identity baseline. | defect | high | high |
| ENS-03 | The objective prefers cancelling or no-op cascades. Any cascade that composes to identity (flip∘flip, hyperplane∘hyperplane with the same plane) gets the maximum score, 1.0. | 270-273 | **A1**: `flip∘flip` = 1.0. In this run the beam happened to hold only translations, so no no-op was selected (A3 `final_top_is_noop=False`). The ranking still guarantees a no-op wins whenever a self-inverse op enters the beam. | defect | med | high |
| ENS-04 | The "random" bootstrap fallback is a constant. It uses `default_rng(0)` on every call, so every candidate gets 0.1911. That is below `score_threshold` 0.3, so every candidate is pruned. `search()` then returns `variants=[]` with no `status`, only a RuntimeWarning per candidate. | 247-262, 460-467 | **A4_no_embeddings**: 0 variants, 52 pruned, one distinct score (0.191089), 52 warnings. Expected: a typed refusal or a status. | defect (silent empty) | med | high |
| ENS-05 | Bad beam width or depth is not validated. Neither `KGEBeamSearchSpec` (schema.py:1275-1279) nor `BeamSearchConfig` checks the values. | 175-191, 590-597 | **A4**: `beam_width=0` gives 0 variants and no status. `beam_width=-1` gives **39** variants (the `[: -1]` slice drops the last one). `max_depth` of 0 or -2 returns the identity root as the only "variant". All runs terminate. | defect | med | high |
| ENS-06 | Validator exceptions are handled inconsistently. Scoring swallows them (×0.7, at 283-285), but `_prune_by_constraint` lets them propagate. | 494 vs 280-285 | **A5**: `RuntimeError` propagates out of `search()` under COMBINED pruning. A typed failure is acceptable, but the scoring-side swallow is dead in practice. | contract-gap | low | high |
| ENS-07 | `_stopping_criterion` (the adaptive stop) and `CascadeVariant` are never called by `search()`. A repo-wide grep finds them only in CHANGELOG and tests. | 289-319, 68-90 | **A6**: the function works when called directly (returns True), but search stops only at `max_depth`. | disconnected | low | high |
| ENS-08 | The selected variants are discarded. `search()` returns a dict and writes nothing to the model or to Neo4j. `CompoundE3D._head_ops` stays fixed at `[Rotation, Scale]` (compound_e3d.py:208-233). No caller outside tests consumes `search()`. `assembler._compile_variantdiscovery` (assembler.py:947-963) says the score "is written to Neo4j by BeamSearchEngine.search()". No engine code writes `variant_discovery_score`. | 550-621 | **A7**: `head_ops` unchanged after search. A grep for `variant_discovery_score` finds only the assembler reader. | disconnected + doc defect | med | high |
| ENS-09 | Positive control: with `kge_enabled=False` the search returns a typed `{"status":"skipped"}`. The constructor refuses with `require_unparked` (213). | 213, 567-569 | **A8**: as expected | correct / parked-intentional | — | high |
| ENS-10 | Positive control: successors are scored as the composed parent cascade (CEG-COR-108). Diversity similarity compares whole chains. | 340-360, 515-532 | **A3**: the depth-2 and depth-3 chains carry their parents' ops | correct | — | high |

## B. Ensemble and mixture of experts (`engine/kge/ensemble.py`)

This module is **not parked**: it has no `require_unparked`, and `__init__` says "generic and stay unparked". It is reachable only from tests.

| id | claim | file:line | observed vs expected | class | sev | conf |
|---|---|---|---|---|---|---|
| ENS-11 | The MoE output is `dot(gate, score·confidence)`, so confidence lowers the fused score itself. | 345-349 | **B1**: two experts both with score 1.0 and confidence 0.5 give final **0.5**. Expected: 1.0, with confidence reported separately. | defect | med | high |
| ENS-12 | MoE gating is not learned and is nearly uniform: a softmax over values in [0,1] caps the weight ratio at e. `num_experts` and `learnable_gates` are ignored. | 307-313, 346-347 | **B2**: experts with score 1.0 and 0.0 get gate weights 0.73 and 0.27. `num_experts=99` has no effect. | contract-gap | low | high |
| ENS-13 | MoE does not exclude a disabled (confidence 0) expert from the gate. | 345-351 | **B3**: the confidence-0 expert gets gate weight 0.289. Its contribution is zero only because competency is zero. | contract-gap | low | high |
| ENS-14 | WDS reports weights it did not use. A confidence-0 expert is reported at weight 0.5 but contributes nothing. If every confidence is 0, WDS silently returns the plain mean. | 172-185 | **B4**: final 0.9, reported weights {0.5, 0.5}. **B5**: final 0.5 (mean). | contract-gap | low | high |
| ENS-15 | WDS does not validate weights. | 166-170 | **B6**: all-zero weights raise `ZeroDivisionError` (untyped). **B7**: a negative weight gives final **−0.5**, outside the documented [0,1]. **B8**: a partial weights dict mixes user scale with the 1/n default. **B9**: duplicate `variant_id`s are reported as weights summing to 1, but the duplicates were counted twice. | defect | med | high |
| ENS-16 | The controller converts any fusion exception into `fallback_mean` (broad except, 491-504). It writes no audit-log entry and returns a normal `EnsembleResult`. | 491-504 | **B10**: `temperature=0` gives `ZeroDivisionError`, then final 0.5 with strategy `fallback_mean` and `audit_len=0`. This is a silent default, logged only. | defect (silent default) | med | high |
| ENS-17 | Rank aggregation is a Borda-weighted mean of a single score list, not an aggregation of several rankings. CONDORCET and KEMENY silently use Borda. `_rrf_score` (RRF) is never called (grep: CHANGELOG only). | 227-230, 256-282 | **B12**: Borda, Condorcet and Kemeny all give 0.5667; plurality gives 0.9. The Borda result is above the plain mean (0.433), since it is biased toward the top. **B13**: RRF is correct when called directly. | contract-gap / disconnected | low | high |
| ENS-18 | Borda ties: the fused score does not depend on tie order (positive), but the reported per-variant weights do, which contradicts the "no tie-breaking artifacts" invariant at line 29. | 225, 247-249 | **B11**: final equal (0.4333) for both orders. Weights for a and b swap with input order. | contract-gap | low | high |
| ENS-19 | When every variant is below the confidence threshold, the controller uses all of them anyway (warns only). When filtering leaves one variant, it returns `identity`. | 469-487 | **B14**: final 0.55 via weightedaverage. **B15**: identity 0.9. | contract-gap | low | high |
| ENS-20 | Positive control: unknown and unimplemented strategies (median, max, nope) raise a typed `ValueError` (RU-124). | 403-422 | **B16**: as expected | correct | — | high |
| ENS-21 | With `kge_enabled=False`, `predict` returns final_score **0.0** with strategy `disabled` rather than refusing. | 453-461 | **A8**: as observed | contract-gap (silent default) | low | high |
| ENS-22 | `KGEEnsembleSpec.cypherweight` and `kgeweight` are declared but consumed nowhere (grep). Nothing in the engine writes `ensemble_confidence`; the assembler reads it (assembler.py:965-985). | schema.py:1282-1287 | grep | disconnected | low | high |

## C. Cross-dimensional fusion (`engine/kge/cross_dimensional_ensemble.py`)

| id | claim | file:line | observed vs expected | class | sev | conf |
|---|---|---|---|---|---|---|
| ENS-23 | Configured weights are applied only in pass 1. Pass 2 and later replace them with `softmax(−|s−fused|)`, so a weight-0 (disabled) dimension still affects the final score. | 159-165, 216-245 | **C1**: dimensions good (0.9, w=1) and disabled (0.0, w=0) give pass 1 = 0.9 but final **0.640**. **C3**: swapping the weights changes the final only through pass 1. | defect | med | high |
| ENS-24 | `query_context` is accepted but never read, so the "query-context attention" does not depend on the query. | 128-161, 192-232 | **C2**: identical final with and without a context | contract-gap | low | high |
| ENS-25 | Dimensions are not validated. Duplicate `dimension_name`s collapse in the attention and contribution dicts while their scores are still summed. Scores outside [0,1] and negative weights are accepted. `pass_1_score` and `pass_2_score` are returned unclamped. | 48-62, 185-190, 243-245 | **C4**: duplicate names give pass2_raw **1.165** (clamped final 1.0). **C5**: scores 5 and −3 give final 1.0 with confidence 0. **C6**: weights 1 and −0.999 give pass1 **800.1**. | defect | med | high |
| ENS-26 | An empty input returns an all-zero result (`iteration_count=0`), a silent default. `propagation_depth` is range-checked with a typed `ValueError` (positive control). Depth 1 gives pass2 = pass1. | 141-149, 120-122 | **C7, C8, C9**: as expected | correct / contract-gap | low | high |
| ENS-27 | `engine/scoring/confidence.py:147-175` only reads a precomputed `cross_dimensional_confidence`. Nothing writes it at runtime: the ensemble is constructed only in tests. | — | grep | disconnected (parked) | low | high |

## D. Pareto ensemble (`engine/kge/pareto_ensemble.py`) and calibration

| id | claim | file:line | observed vs expected | class | sev | conf |
|---|---|---|---|---|---|---|
| ENS-28 | Dominance direction is maximize on all three objectives (final_score, min_confidence, weight_entropy). It uses the shared kernel's `_dominates` (`engine/scoring/pareto.py:94`), which is a private import. The O(n²) loop is duplicated rather than calling `compute_pareto_front`. Both give the same front. | 322, 448-462 | **D1/D2**: front = {weightedaverage, borda}; the shared `compute_pareto_front` gives the same set (True) | correct (duplication = contract-gap, low) | low | high |
| ENS-29 | Degenerate predictions enter the front as real strategies: three identical `disabled` results (kge off), three `identity` results (one variant), and a `fallback_mean` result produced by a strategy that failed. Exceptions are skipped by a broad except (423-432), and nothing is reported. | 421-435 | **D3**: 3/3 `disabled` on the front, accuracy pick 0.0. **D4**: `fallback_mean` 0.65 listed among the results. **D5**: 3× `identity`. | defect (silent) | low | high |
| ENS-30 | `pareto_ensemble.py` has no calibration and no optimizer. The only scipy use is `CompoundE3D.calibrate_platt` (compound_e3d.py:501-518). It never checks `result.success`: on optimizer failure it would silently store `result.x`. scipy is **not declared** in `pyproject.toml` or `uv.lock` and is not installed. Nothing outside the module calls `calibrate_platt` (no tests either). | compound_e3d.py:501, 514-518 | **D6/D7**: `ModuleNotFoundError: No module named 'scipy'` even on valid separable data. The optimizer-failure path could not be executed and is UNKNOWN beyond code reading. | defect (undeclared dep, unreachable) + contract-gap | med | high (dep) / med (success unchecked) |

## E. Failure-behavior summary

| Behavior | Where |
|---|---|
| Typed raise | `require_unparked` (all parked constructors), strategy resolution (ENS-20), `propagation_depth` check, `VariantScore` range check |
| Untyped raise | `ZeroDivisionError` from WDS weights (ENS-15); validator `RuntimeError` from pruning (ENS-06); `ModuleNotFoundError` from Platt (ENS-30) |
| Silent default or false success | constant bootstrap score leading to an empty beam (ENS-04); bad beam width or depth (ENS-05); `fallback_mean` (ENS-16); all-below-threshold uses all (ENS-19); `disabled` 0.0 (ENS-21); empty cross-dimensional input gives zeros (ENS-26); degenerate Pareto front (ENS-29); Platt `success` unchecked (ENS-30) |

Parked state: beam search, CompoundE3D, the cross-dimensional ensemble and the Pareto ensemble refuse by design (parked-intentional). The defects above are latent, behind the park. `EnsembleController` (unparked) is reachable only from tests.
