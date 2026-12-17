<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, deep-audit]
owner: engine-team
status: active
/L9_META -->

# CEG KGE deep audit and qualification plan

The CEG Knowledge Graph Embedding subsystem at `Quantum-L9/Cognitive.Engine.Graphs` `main` is a substantial but dormant implementation. Its geometric primitives and several analytical gradient paths are numerically consistent in bounded witnesses, yet the production model is not qualified, not operational, and not economically demonstrated. Production activation is not recommended. The existing `CEG-KGE-PARK` decision remains valid for CompoundE3D, HopRAG, beam search, the Pareto ensemble, and the cross-dimensional ensemble.

## Audit authority and revision

The audit is read-only and targets commit `c2093da0a343548392223c1b9c50a06bada85c41`, branch `main`, dated 2026-12-17. Reference snapshots are `l9-meta-injector@ce8e36d484ef1d9b42d0073d4eb9166b0215b526`, `l9-constellation-topology@4a4eb257ec6e7fa0cc47c2897804b344332be9e1`, and `Enrichment.Inference.Engine@ebad370c45018d1baaaa3d16534a69d81a17573a`.

The audit inspected implementation, tests, contracts, feature gates, parking controls, cross-repository evidence, and open pull requests. The targeted pytest collection was blocked before tests started because offline `uv` could not obtain the lockfile-required NumPy wheel. System Python lacked pytest, SciPy, and PyYAML. This is an environment blocker, not a repository test failure. The dependency-free witnesses are therefore the only executed numerical experiments in this environment.

## Readiness verdict

| Capability state | Verdict | Evidence basis |
|---|---|---|
| Implemented | Yes for transformations, CompoundE3D skeleton, generic ensemble, calibration library, and score compiler paths | Source census and line-numbered reviews |
| Tested | Partly | KGE unit, contract, architecture, integration, property, and performance tests exist; execution was blocked here |
| Mathematically witnessed | Partly | Rotation, scale/translation ordering, flip, reflection, TransE gradient, aliased updates, cascade gradient, and Platt monotonicity witnesses pass |
| Qualified | No | No temporal link-prediction benchmark, convergence study, reproducibility study, calibration holdout, or resource envelope |
| Integrated | Partly | KGE is a scoring-dimension compiler path; model writeback and contextual identity are not established as an admitted end-to-end runtime |
| Operational | No | `kge_enabled=False`; parked entry points refuse construction |
| Economically demonstrated | No | No authorized historical Odoo experiment or incremental commercial outcome measurement |

## Implementation census and explicit dispositions

| Component | Current state | Disposition | Activation condition |
|---|---|---|---|
| `transformations.py` | Generic deterministic primitives: rotation, scale, translation, flip, hyperplane reflection, shear; serialization support | **Retain and qualify** | Add full property/round-trip coverage and document non-invertible or singular shear cases |
| `CompoundE3D` | NumPy model with entity/relation tables, ordered head `[Rotation, Scale]` cascade, identity tail cascade, margin loss, gradients, scoring, ICP helper, Platt hook | **Repair, then qualify; remain parked** | Deterministic seeded training, valid negative sampling, dependency declaration, validation checks, temporal evaluation, and provenance envelope |
| ICP centroid scoring | Arithmetic centroid of selected account vectors and temporary synthetic target | **Retain as experiment-only capability** | Segment weighting, outlier/sparse sensitivity, calibration independence, and commercial lift over existing CEG baselines |
| `EnsembleController` | Generic weighted distribution score, rank aggregation, and mixture-of-experts; disabled result when KGE is off | **Retain and qualify independently** | Exact component identity, confidence semantics, no broad exception masking, and calibration/ablation evidence |
| Pareto ensemble | Implemented but parked; no live consumer | **Defer** | Unpark only after objective-direction, numerical, and end-to-end consumer qualification |
| Cross-dimensional ensemble | Implemented but parked; no live consumer | **Defer** | Define ownership against CEG decision arbitration and prove it adds value without duplicating solver logic |
| Beam search | Implemented but parked; candidate quality is transformation-magnitude based, not validation link-prediction quality | **Defer and narrow claim** | Replace or qualify selection objective against validation MRR/filtered link prediction; verify latency and reproducibility |
| HopRAG | Config/indexer and helpers exist; no live caller or complete flag-gated path | **Defer** | A real caller, data contract, tenant isolation, and independent retrieval qualification |
| KGE scoring compiler | `_compile_kge` reads an alias or candidate property in the normal scoring `WITH` path | **Retain as integration boundary** | Bind score producer, context identity, revision/snapshot, provenance, invalidation, and tenant checks |
| Calibration library | Manual forward simulation, range checks, NDCG/Kendall, and simplified score-distribution drift | **Retain; repair operational honesty** | Run against actual scores, validate finite inputs and sample sufficiency, and use independent calibration/monitoring sets |

## Mathematical correctness audit

### Transformation algebra

The Rodrigues rotation implementation and inverse were witnessed with maximum round-trip error `4.44e-16`. Scale-then-translation ordering produced the expected first block `[3.0, 4.0, 6.0]`. Flip preserved norm, and hyperplane reflection was self-inverse with zero measured error in the witness. These results support the primitive operations for the tested inputs. They do not establish all-dimensional behavior, serialization compatibility, or stability under extreme values.

The implementation applies operations per three-coordinate block. The default dimension is 256, which is not divisible by three. The visible loop leaves the final coordinate outside the transformed blocks. This is a material semantic boundary that needs an explicit contract: either require dimensions divisible by three, define a remainder rule, or test and document the intended trailing-coordinate behavior. The audit does not infer which choice is correct.

The trained relation cascade is `[Rotation, Scale]`, applied in that order. The visible implementation is therefore a restricted head-side CompoundE3D variant with an empty tail cascade, despite broader documentation mentioning five primitives. The other primitives are reusable but are not shown to be part of the trained production path.

### Loss and gradients

The margin objective is `max(0, margin + d_positive - d_negative)` with Euclidean residual norms. The TransE directional gradient witness had absolute error `6.52e-12`. The cascade scale-gradient witness had absolute error `1.29e-11`. The aliased-entity witness confirmed that positive and negative contributions are accumulated before update. The norm floor avoids division by zero.

These witnesses establish local derivative consistency for selected cases. They do not establish global convergence, optimization quality, gradient behavior at the hinge boundary, operator-gradient correctness for every supported primitive, or resistance to embedding collapse.

The configured `negative_sample_size=64` is not honored by the visible training loop. The loop samples one random tail per positive triple per epoch. It also does not show filtered or type-compatible sampling, false-negative suppression, self-loop policy, or relation-domain constraints. This is a qualification blocker and a defect in the configuration-to-runtime contract.

### Reproducibility and numerical stability

Initialization uses an unseeded `np.random.default_rng()`, and entity iteration is based on sets. The result is not reproducible across independent processes from the visible API. The witness script is deterministic because it tests primitives and formulas directly; it does not prove deterministic model training.

Scores use `1/(1+exp(distance-margin))`, which is bounded mathematically. The implementation lacks a documented finite-input policy for distances, embeddings, and learned operators. No executed convergence or resource measurements are available.

### Calibration

The Platt mapping is monotone decreasing and bounded in the witness. `calibrate_platt` lazily imports `scipy.optimize.minimize`, but SciPy is not declared in the inspected target dependency lines and was unavailable in the audit environment. The function does not visibly validate labels, finiteness, optimizer success, parameter sign, or calibration-set independence before storing parameters. The resulting probability is therefore mathematically plausible but operationally unqualified.

The separate calibration admin action is a specification echo. It does not compute scores or run the library checks. Empty-pair behavior and drift thresholds are documented in the scoring framework, but they do not substitute for a model-specific held-out calibration study.

### ICP centroid

The arithmetic centroid is a valid Euclidean prototype for a homogeneous selected set. It is not automatically a valid ideal-customer representation for heterogeneous accounts, sparse accounts, outliers, or multiple segments. The current helper has no weighting, robust aggregation, segment separation, or uncertainty estimate. Its synthetic entity is temporary during scoring, which avoids polluting the candidate pool, but the score still lacks an explicit model/context identity.

## Integration and semantic integrity

The contract correctly states that KGE is a scoring dimension, not a second ranking system. `_compile_kge` reads a configured alias/property and feeds the same scoring expression as other dimensions. Weight ceiling checks and dimension-knownness projection belong to the general scoring compiler.

The score producer interface is incomplete for production use. `compute_kge_scores` returns a mapping from candidate ID to scalar score. The visible contract does not establish that each score carries head identity, relation identity, query identity, model revision, graph snapshot, training cutoff, tenant, calibration revision, or invalidation state. Writing a bare `kge_score` property is insufficient for replay, drift attribution, or safe temporal evaluation.

A KGE prediction must remain a prediction. It must not be written as an observed relationship, enriched fact, or authoritative graph edge without a separate proposal/evidence contract. The EIE evidence boundary assigns enrichment fields, inference rules, provenance, and resolution hints to EIE, while EIE documentation explicitly excludes CEG match gates and ranking proposals. No admitted feedback loop from KGE predictions into EIE verification or authoritative CEG facts was established.

CEG already owns gate-then-score compilation and decision arbitration. KGE should supply a bounded opportunity score or proposal signal. It should not duplicate Pareto arbitration or solver ownership. Any future solver interaction should pass through existing decision-evaluation interfaces after evidence and constraints are applied.

## Parking reassessment

The original SI-01 condition remains valid for HopRAG because no production caller and complete flag-gated path were found. SI-02 remains valid because the visible CompoundE3D training loop is simplified, uses one negative per positive despite a size-64 configuration, and lacks reproducibility and temporal qualification. SI-03 remains valid because beam search depends on CompoundE3D and its candidate score is not a qualified model-selection objective. SI-04 has been corrected: `trigger_kge` now refuses when disabled or parked and reports activation only after the vector index check. SI-21 remains valid for the Pareto and cross-dimensional ensemble pieces because no live consumer was established.

The generic `EnsembleController`, transformations, KGE scoring dimension, and `KGE_ENABLED` contract are not covered by the parking decision. Keeping them separate is correct. Do not enable `PARKED_SUBSYSTEMS_ENABLED` as an audit shortcut.

## Defect inventory and minimal corrections

| ID | Defect or gap | Root cause | Minimal correction | Regression test |
|---|---|---|---|---|
| D1 | Training is not reproducible | Unseeded RNG and set iteration | Add explicit seed and sorted entity/relation order; include seed in model metadata | Same triples, seed, and environment produce identical parameters and metrics across processes |
| D2 | `negative_sample_size` is ignored | One negative sampled in loop | Either implement bounded multi-negative sampling or change the contract to one negative; prefer the smallest qualified implementation | Count sampled negatives and verify configured behavior |
| D3 | Negative sampling can create false negatives | Uniform entity tail sampling | Add filtered/type-compatible candidate policy using train-time known positives and declared relation domains | Known positive tails are excluded from negatives; unknown is not labeled confirmed negative |
| D4 | Dimension 256 leaves one coordinate outside 3-block transforms | Per-block loop with non-divisible dimension | Make divisibility/remainder semantics explicit at schema/config owner | Test dimensions 3, 4, 255, 256 and serialization round trips |
| D5 | Calibration can accept invalid data or failed optimization | Minimal input check and unchecked SciPy result | Validate labels in `{0,1}`, finite arrays, optimizer success, finite parameters, and calibration-set identity | Invalid labels, NaN/inf, constant labels, and optimizer failure are refused |
| D6 | SciPy runtime dependency is unresolved | Lazy import without visible declared dependency | Resolve at the authoritative packaging owner; keep calibration optional only if a deterministic fallback is approved | Clean install executes calibration or returns an explicit capability refusal |
| D7 | Score context is not preserved | Scalar `candidate_id → score` writeback | Store or bind tenant, query/head, relation, model revision, graph cutoff/snapshot, calibration revision, and provenance | Same candidate under two contexts cannot reuse the wrong score |
| D8 | Calibration admin action does not calibrate | Handler intentionally echoes declared spec | Rename/document as spec inspection, or wire an explicit offline execution action after data contracts exist | Handler response cannot claim computed calibration without actual score inputs |
| D9 | Beam search objective is not link-prediction qualification | Uses inverse transformation magnitude | Select candidates by validation objective and record metric/seed; keep as parked until then | Candidate ordering matches declared objective on a fixed fixture |
| D10 | Ensemble fallback masks component failures | Broad exception returns arithmetic mean | Catch typed expected failures and emit a refusal/diagnostic for unexpected errors | Unexpected component error fails closed and is observable |
| D11 | ICP centroid has no heterogeneity or uncertainty contract | Unweighted arithmetic mean | Keep baseline, add segment/weight/robust alternatives only in experiment harness | Leave-one-out, outlier, and multi-segment comparisons are reported |
| D12 | Production qualification evidence is unavailable | Environment lacks dependencies and no temporal benchmark is wired | Run the qualification suite in CI or a controlled environment with locked dependencies and authorized data | Receipt records environment, dataset hash, seed, metrics, and resource envelope |

## Numerical reuse assessment

NumPy is sufficient for the first qualification stage. Reuse should focus on batched triple scoring, sorted deterministic indexing, vectorized block transforms, batched residuals, and diagnostics for norms, NaNs, scale ranges, and embedding concentration. Avoid adding a new tensor framework until a measured bottleneck requires it.

SciPy is justified for calibration optimization, KS/statistical helpers, clustering, spatial indexing, or constrained optimization only after each use has a measured need and a declared dependency boundary. The current calibration import is the only direct runtime SciPy use established in this audit. The open numerical PRs improve Pareto and calibration helpers, but their branch-local claims do not change baseline `main` evidence.

No authoritative solver implementation for KGE opportunity prediction was established in CEG. Treat solver integration as a later consumer contract. KGE may propose candidates and scores; existing decision arbitration and constraint evaluation remain the owners of selection.

## Open PRs and active campaigns

PR #773 addresses bounded `discover_weights` sampling and minimize-objective handling. Its body states that a regression test was added, but failing-without-the-fix was not measured, and SonarCloud failed. PR #774 contains vectorized Pareto dominance, batched NDCG, a KS helper, exactness tests, and branch-local benchmarks. PR #776 is a Sonar coverage import campaign. Other open PRs are dependency or workflow maintenance. None is a direct CompoundE3D activation or qualification campaign.

These PRs should be reconciled with the qualification plan rather than treated as KGE readiness evidence. Their measurements describe their branches, not canonical `main`.

## Commercial intelligence opportunities

| Opportunity | KGE hypothesis | Required evidence | Baseline comparison | Current status |
|---|---|---|---|---|
| Quantum Match relationship discovery | Predict later successful customer-supplier-product-material links | Authorized chronological Odoo snapshots, later outcomes, leakage controls | Popularity, CEG score, graph heuristics, TransE, CompoundE3D, CEG+CompoundE3D | Hypothesis; data availability Unknown |
| Buyer/supplier discovery | Rank compatible unobserved counterparties | Typed relation history and outcome labels | Existing gates and relationship heuristics | Hypothesis |
| Material substitution/compatibility | Predict accepted substitutes without confusing unknown with negative | Material, process, outcome, and rejection evidence | Co-occurrence and ontology rules | Hypothesis |
| Customer expansion and prospecting | Find lookalikes or next-best relationships | Account outcomes, segments, revenue/margin attribution | ICP centroid plus current CEG | Hypothesis |
| Enrichment hypotheses | Prioritize missing attributes for verification | EIE-owned provenance and verification outcomes | Uncertainty and deterministic gap ranking | Possible consumer; no admitted loop |

No incremental gross-margin estimate is made because authorized outcome data, costs, and attribution are Unknown. Accuracy metrics must be separated from realized commercial outcomes.

## Engineering intelligence opportunities

Meta and Topology outputs can provide repository, workflow, revision, relationship, and topology evidence for investigation candidates. The audit found no verified causal claim that a predicted graph relationship changes CI success, defect risk, agent assignment quality, campaign timing, or qualification validity. A future experiment can predict later confirmed engineering relationships or failures from historical snapshots, but it must keep predictions separate from authoritative dependency records and use chronological labels.

Useful outputs are ranked investigation candidates with evidence references, uncertainty, snapshot identity, and a later verification outcome. They should not create dependencies or governance decisions automatically.

## Qualification experiment 1: mathematical witness and runtime qualification

**Objective:** establish a reproducible baseline before any unpark decision.

1. Run the existing dependency-free witnesses and extend them to all supported primitives, dimensions divisible and non-divisible by three, serialization round trips, inverse laws, finite/extreme values, and alias patterns.
2. Add seeded independent-process training replay. Record seed, sorted input hash, model configuration, parameter hash, loss curve, final loss, and wall-clock/memory measurements.
3. Evaluate chronological filtered link prediction with relation/type-compatible candidate sets. Report MRR, Hits@10, Recall@10/50, calibration, and per-relation results. Unknown relationships are not confirmed negatives.
4. Compare one-negative, configured multi-negative, filtered, and type-compatible policies. Measure false-negative rates where labels permit.
5. Test head, tail, and complete scoring consistency on explicit fixtures.
6. Fit Platt parameters on a calibration split only. Evaluate reliability, Brier score, log loss, monotonicity, finite parameters, optimizer status, and performance on a separate test split.
7. Measure embedding norms, pairwise cosine distribution, operator scales, gradient norms, NaN/inf counts, and collapse indicators over training.
8. Run the same fixture in independent processes and record exact or tolerance-based reproducibility.

**Exit:** all tests pass; dependencies are declared and installable; results are reproducible; no unresolved contract mismatch remains; model beats or ties the simplest qualified baseline under predeclared thresholds. Thresholds are Unknown until dataset size and business labeling quality are confirmed.

## Qualification experiment 2: historical Quantum Match discovery

Use authorized historical Odoo data only. Build time-ordered train, validation, and test graph snapshots. Include customers, suppliers, products, materials, transactions, industries, locations, and commercial outcomes only where authorization and stable identity exist. Separate cold-start, sparse, and established entities. Exclude future attributes, future edges, post-outcome enrichment, and repeated transactions that merely restate the target.

Compare historical popularity, existing CEG scoring, graph heuristics, TransE or equivalent, CompoundE3D, and CEG combined with CompoundE3D. Report filtered link prediction, Recall@10/50, Precision@10 with label limitations, MRR, calibration, sparse/cold-start slices, uncertainty intervals, training/inference cost, newly discovered successful relationships, and estimated opportunity separately from realized gross margin.

The decision rule is to prefer the simplest model with meaningful incremental value. A simpler baseline beating CompoundE3D is a valid outcome.

## Qualification experiment 3: engineering relationship discovery

Construct historical L9 graph snapshots from Meta and Topology outputs. Select relationship types with later verifiable outcomes. Compare deterministic graph composition and heuristics against embedding models. Prevent temporal and semantic leakage. Measure discovery yield, false-positive investigation cost, latency, calibration, and usefulness to CTO prioritization. Do not write predictions into authoritative dependency or governance artifacts during the experiment.

## CTO plan in dependency order

| Phase | Type | Work | Exit evidence |
|---|---|---|---|
| 0 | Preserve parking | Keep all parked entry refusals and flags unchanged | Architecture guard and refusal tests |
| 1 | Repair | Resolve D1–D8 at authoritative owners; especially seed/reproducibility, negative sampling contract, 256-dim remainder semantics, SciPy packaging, calibration validation, and score context | Focused unit/contract tests and clean install receipt |
| 2 | Qualification | Execute mathematical/runtime experiment on synthetic and authorized benchmark data | Reproducible metrics, calibration, stability, cost, and filtered evaluation |
| 3 | Integration | Bind score producer to one scoring dimension with tenant/context/revision/snapshot/provenance identity; keep prediction separate from observed evidence | End-to-end contract tests and rollback-tested shadow mode |
| 4 | Value qualification | Run Quantum Match and engineering relationship experiments against simple baselines | Predeclared incremental-value and investigation-utility results |
| 5 | Limited activation decision | Only after exits, record a new operator decision that supersedes `CEG-KGE-PARK` for named components; enable only the smallest scoped path | Operator decision, shadow evidence, monitoring, rollback |
| 6 | Defer | Do not add CompGCN, NBFNet, AGEA, PathCompound, or new solver architecture yet | Revisit only if existing qualified capability fails a measured requirement |

## Production activation prerequisites

Production activation requires all of the following: a superseding operator decision; closed SI-02 and the remaining named parking findings; deterministic seeded training; a declared and installable SciPy policy; filtered and type-compatible evaluation; separate calibration and test data; score context identity; tenant isolation; model and graph snapshot versioning; provenance and invalidation behavior; no prediction-to-fact promotion; observed latency and resource limits; monitoring for drift, missingness, divergence, and NaNs; a rollback path; end-to-end tests against the actual scoring compiler; and a measured incremental outcome or investigation benefit over simple baselines.

Until these conditions are met, the correct state is dormant/parked. The plan is intentionally corrective and qualification-oriented. It does not implement production changes.

## Evidence index

The ZIP contains the preserved evidence receipts and source reviews, including `core_logic_review.txt`, `semantic_contracts_targeted.txt`, `cross_repo_trace.txt`, `parking_contract_roadmap.txt`, `mathematical_witnesses.json`, `targeted_pytest.txt`, repository metadata, and open PR details. The reproducible witness entry point is `experiments/run_witnesses.py`.

## References

[1]: https://github.com/Quantum-L9/Cognitive.Engine.Graphs/commit/c2093da0a343548392223c1b9c50a06bada85c41 "CEG canonical main revision"
[2]: https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/c2093da0a343548392223c1b9c50a06bada85c41/docs/PARKED_SUBSYSTEMS.md "CEG parked subsystem decision"
[3]: https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/c2093da0a343548392223c1b9c50a06bada85c41/docs/contracts/KGE_EMBEDDINGS.md "CEG KGE embeddings contract"
[4]: https://github.com/Quantum-L9/Cognitive.Engine.Graphs/pulls "CEG open pull requests"
[5]: https://github.com/Quantum-L9/Enrichment.Inference.Engine "Enrichment Inference Engine repository"
[6]: https://github.com/Quantum-L9/l9-meta-injector "L9 Meta Injector repository"
[7]: https://github.com/Quantum-L9/l9-constellation-topology "L9 Constellation Topology repository"
