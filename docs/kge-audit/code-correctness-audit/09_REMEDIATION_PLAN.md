<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Dependency-ordered remediation plan
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Nothing here is implemented. All work stays under parking; un-parking is a separate operator decision recorded in `docs/PARKED_SUBSYSTEMS.md` and is not proposed.

## Phase A — local corrections inside parked or generic code (no semantic decision)
KGE-032 first (it removes the compound_e3d -> beam_search private import that later steps touch). The rest are independent of each other.

| Order | ID | Sev | Change | Done when |
|---|---|---|---|---|
| 1 | KGE-032 | S4 | Move the class to transformations.py; re-export the old name from beam_search | No behaviour change |
| 2 | KGE-001 | S2 | Replace min(...) with max(...) in the one expression | Witness passes; existing TestDiversity*/TestPruningSeesCompleteCascade stay green |
| 3 | KGE-003 | S2 | Raise ValueError (or return status='no_embeddings') before the loop when model has no embeddings; stop and return the last non-empty beam when a level empties | Witness passes; audit_trail records the early stop |
| 4 | KGE-005 | S3 | 'epochs if epochs is not None else ...' plus reject negatives | Witness passes |
| 5 | KGE-006 | S2 | Raise ValueError on empty triples (or status='no_triples' without setting _trained) | Witness passes |
| 6 | KGE-008 | S3 | 'if candidates is None' | Witness passes |
| 7 | KGE-010 | S3 | np.asarray(embedding, dtype=np.float64) at entry of apply | Witness passes |
| 8 | KGE-011 | S3 | Add __post_init__ validation (Flip axis in {0,1,2}; finite Scale; non-zero axis/normal) and one from_dict dispatcher keyed on the existing 'type' field | to_dict -> from_dict -> apply equals original for all types |
| 9 | KGE-014 | S3 | Validate at fuse entry: unique names, finite score in [0,1], weight >= 0 | Witness passes |
| 10 | KGE-017 | S2 | Raise ValueError for methods without their own rule; report one consistent strategy label | Witness passes |
| 11 | KGE-020 | S3 | Append on every return path with the path label | All four paths logged |
| 12 | KGE-021 | S3 | Validate weights (finite, >= 0, sum > 0) and temperature > 0 in __init__ | Witness passes |
| 13 | KGE-023 | S3 | Validate finite distances, labels in {0,1}, both classes present | Witness passes |
| 14 | KGE-030 | S3 | Add the field with validation of the three literals | Witness passes |
| 15 | KGE-033 | S3 | Call require_unparked() at the top of train, search, predict_pareto and CrossDimensionalEnsemble.fuse | All four refuse |
| 16 | KGE-037 | S2 | Factor the vector part of _distance into a helper taking embeddings and call it with the centroid; no table mutation | Witness passes; CEG-COR-112 tests stay green |
| 17 | KGE-027 | S3 | Set to 256 or delete the KGE block if that class is not the runtime authority | Both equal 256 or one removed |

## Phase B — corrections that need a recorded owner decision on semantics
KGE-016 and KGE-018 before KGE-034. KGE-034's dominance reuse waits for PR #774 to merge. KGE-009 touches a CONTRACT-20 value.

| Order | ID | Sev | Change | Done when |
|---|---|---|---|---|
| 1 | KGE-007 | S2 | Decide one mapping (owner decision): either document range [0, sigmoid(margin)] or apply the existing Platt parameters in score_triple. Do not rescale silently | Documented range equals observed range on a property test |
| 2 | KGE-009 | S2 | Make the remainder rule uniform: Flip and Translation leave coordinates beyond the last complete 3-block untouched, as Rotation/Hyperplane/Shear already do, and state the rule in the module docstring. Whether the contract dimension should instead become a multiple of 3 is a contract-owner decision (CONTRACT-20 fixes 256) | Flip and Hyperplane agree for dims 6, 8, 256 |
| 3 | KGE-013 | S2 | Multiply attention by ds.weight before normalising | Witness passes; equal-weight behaviour unchanged |
| 4 | KGE-015 | S3 | Route to owner: define what context means or drop the parameter | Decision recorded |
| 5 | KGE-016 | S2 | final = dot(gate_weights, scores); keep competency only for the gate | Witness passes; MoE in [min score, max score] |
| 6 | KGE-018 | S2 | Owner decision: raise FeatureNotEnabled-style error or return None; at minimum predict_pareto must drop 'disabled' results | Witness passes |
| 7 | KGE-019 | S3 | Owner decision: refuse or keep; document | Documented and tested |
| 8 | KGE-022 | S2 | Return 0.0 / raise when distance is non-finite; bound alpha >= 0 in L-BFGS-B (bounds already supported by the SciPy call in use); check result.success | Witness passes |
| 9 | KGE-034 | S3 | Fix KGE-016/018 first; exclude non-fused results; after #774 merges, call the shared front helper instead of the local loop | Hand-computed front matches |

## Phase C — training soundness and determinism
KGE-004 first: every later equivalence or golden test needs a seed. KGE-035 after KGE-009 so vectorisation encodes the agreed remainder rule.

| Order | ID | Sev | Change | Done when |
|---|---|---|---|---|
| 1 | KGE-004 | S2 | Add seed to CompoundE3DConfig, default_rng(seed), iterate sorted(entities) | Bit-identical embeddings across two runs and across PYTHONHASHSEED values |
| 2 | KGE-029 | S2 | Filter triples by training_relations when non-empty; loop negative_sample_size negatives; apply L2 with the existing regularization value; drop batch_size or use it | Each field changes behaviour or is removed |
| 3 | KGE-036 | S3 | Resample when (h, r, neg_t) is in the positive set (bounded retries) | Holds over 1000 draws |
| 4 | KGE-035 | S3 | Vectorise the block operators with reshape(-1,3) and a single matrix product (reuses NumPy already in use; also makes KGE-009 explicit) | Depth-3 default search under an agreed bound; results bit-equal to the loop on dims divisible by 3 |

## Phase D — integration, behind contract work
KGE-024 and KGE-025 are contract clauses and gate KGE-031. KGE-038 lands with KGE-031. KGE-012 after KGE-031. KGE-026 closes when KGE-031 lands. KGE-002 needs KGE-004 and KGE-032. KGE-028 needs Ask-First approval for schema.py.

| Order | ID | Sev | Change | Done when |
|---|---|---|---|---|
| 1 | KGE-024 | S1 | Route to contract owner: add clauses to KGE_EMBEDDINGS.md; implementation can reuse existing property-write and DimensionWeight-style keyed nodes rather than a new layer | Contract clause + test |
| 2 | KGE-025 | S1 | Route to contract owner: define the stored grain (edge property between query-side and candidate nodes read through the existing traversal alias path, which _compile_kge already supports) | Contract clause + compile test |
| 3 | KGE-038 | S2 | Carry domain_id on CompoundE3DConfig (from the bound admin domain, as _bind_admin_domain already provides) and refuse writes to another database | Refusal proven |
| 4 | KGE-028 | S3 | Owner decision; smallest: constrain strategy with the existing FusionStrategy values in the schema (schema.py is Ask-First) and mark the weights unconsumed in the contract | Invalid strategy fails validation |
| 5 | KGE-002 | S1 | Score a cascade by installing it as the candidate head/tail ops and evaluating existing CompoundE3D._distance over validation triples; feed CascadeVariant/_stopping_criterion already present; add a setter on CompoundE3D for the selected cascade. No new layer | Beam ranks a known-correct cascade above identity-like ones; selected cascade changes _distance |
| 6 | KGE-031 | S1 | Implement writeback through the existing GraphDriver.execute_query with tenant database routing, after KGE-024/025 define grain and provenance | Round trip train -> write -> read |
| 7 | KGE-012 | S1 | After KGE-031: extract triples for spec.kge.trainingrelations through the existing GraphDriver, train, write, then report. Until then return a status that says what was verified ('kge_index_verified'), not 'activated' | Status wording matches what ran |
| 8 | KGE-026 | S2 | No change while parked beyond documenting 'no producer' the way SCR-11 did; real fix is KGE-031 after KGE-024/025 | Documented status matches code |
| 9 | KGE-039 | S4 | Connect under KGE-002 (CascadeVariant, _stopping_criterion); leave the rest, documented as unwired, until a consumer exists | Census kept current |

## Rules for every change
1. Land the witness first, failing, then the fix; do not edit a witness to make it pass.
2. No contract, validator or guard is loosened. Where an existing test pins defective behaviour (`test_predict_skips_when_disabled`, the `kge_activated` assertion, `len(kept) >= 1`), change the test only with the owner decision cited.
3. Keep each PR inside the repository's size and file-count limits; phase A splits naturally per module.
4. Do not touch `engine/scoring/pareto.py` while #773 and #774 are open.

## Reconciliation with open PRs (state at audit time)
| PR | Touches KGE? | Interaction |
|---|---|---|
| #774 perf(scoring) vectorised Pareto (3/3) | No (`engine/scoring/pareto.py`, `calibration.py`; file list read) | Keeps `_dominates` (its property tests import it), so `pareto_ensemble` still imports. Adds a shared rank-0 mask that KGE-034 should reuse after merge |
| #773 fix(scoring) discover_weights bounds / minimize (2/3) | Not inspected at file level | Same module as `_dominates`; re-check the signature before KGE-034 |
| #776 ci(sonar) coverage import | No (title) | None expected |
| #768 python-minor-patch group (7 updates) | Not inspected | If NumPy or SciPy move, re-run controls and witnesses |
| #767 actions group, #738 uvicorn range | No (titles) | None |
No open PR modifies `engine/kge/` (verified for #774; inferred from titles for the others).
