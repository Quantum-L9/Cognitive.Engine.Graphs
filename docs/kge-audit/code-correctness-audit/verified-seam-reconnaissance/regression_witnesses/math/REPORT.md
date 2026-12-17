<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# KGE math regression witnesses — CEG main c2093da0a343548392223c1b9c50a06bada85c41

Scope: `engine/kge/transformations.py`, `engine/kge/compound_e3d.py`, `engine/kge/parked.py`, and the scoped KGE tests.
Mode: read-only against the repo. Every claim below was produced by an executed witness. Nothing was inferred from reading alone.

## Setup

- Interpreter: `/home/user/Cognitive.Engine.Graphs/.venv/bin/python` (3.12.13, numpy 2.5.5).
- The repo venv has **no `pytest` and no `scipy`**. Core-owned tools are excluded from `uv.lock` (AGENTS.md 2026-11-11 correction).
  - pytest 9.2.0 and scipy 1.18.1 were installed into the scratch directory `/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/math/_deps`. Nothing was installed into `.venv`.
  - pytest ran with `PYTHONPATH=_deps`, so it ran **without `-I`**.
  - The witness scripts ran with `-I`.
- Un-parking happens only inside the scratch process: `scripts/_unpark.py` sets `parked_subsystems_enabled=True` and `kge_enabled=True` on the in-memory `settings` object. No repo config was touched.

Witnesses, all under `/tmp/claude-0/s/446461956240/scratchpad/pack/regression_witnesses/math/`:

| Script | Output |
|---|---|
| `scripts/w1_transforms.py` | `out_w1.txt` |
| `scripts/w2_gradients.py` | `out_w2.txt` |
| `scripts/w3_train_score.py` | `out_w3.txt` |
| scoped pytest run | `pytest_scoped_full.txt` |

Command form: `cd <math dir> && PYTHONDONTWRITEBYTECODE=1 /home/user/Cognitive.Engine.Graphs/.venv/bin/python -I scripts/<w>.py`

## Existing tests (item 5)

```
cd /home/user/Cognitive.Engine.Graphs && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<math>/_deps \
  .venv/bin/python -m pytest -p no:cacheprovider tests -k "kge or compound or transform or ensemble or beam or pareto" -x -W ignore
```

Result, verbatim: **`357 passed, 8515 deselected in 53.94s`** (rc=0).

- Without `-W ignore`, the run emits a `RuntimeWarning` from `engine/kge/beam_search.py:252-256`: "no model embeddings available. Returning random score".
  - That fallback is deterministic, because it uses `default_rng(0)` at `beam_search.py:247`.
  - Each such candidate scores `uniform(0, 0.3)` with seed 0, so it is a constant, not a meaningful score.
- `git status --short` was empty before and after the run.
- Side effect: pytest/hypothesis updated the **gitignored** `.hypothesis/` directory (`.hypothesis/constants/...`, mtime 2026-12-17 18:22). No tracked file changed and no `.pytest_cache` was written.

## Positive controls (mathematically correct, with evidence)

| id | Claim | Evidence |
|---|---|---|
| OK-1 | Every primitive inverts: `max\|T^-1(T(x))-x\|` ≤ 1.8e-15. Covers Rotation, Scale, Translation, Flip, Hyperplane (d=0 and d≠0), Shear (via `LinearMap3D`, `transformations.py:227-234`), and a 9-op `_CascadeTransformation` (`beam_search.py:145-158`). | `out_w1.txt` ROUNDTRIP, dims 3, 9, 10 and 256 |
| OK-2 | Composition order is correct: `cascade([a,b])(x) == b(a(x))`, ops[0] is applied first, and the cascade is non-commutative as expected. | `out_w1.txt` COMPOSE |
| OK-3 | The Rotation block matrix is orthonormal with det = +1.000000000000. Tested angles 0, 37, 90, 180, 359.9 and 1e6 deg; `\|\|MᵀM−I\|\|` ≤ 2.2e-16. The axis is normalised (`transformations.py:70-74`). | `out_w1.txt` ROT |
| OK-4 | Flip has det = −1 on axes 0, 1 and 2. A d=0 Hyperplane is an orthogonal reflection with det = −1. Flip and Hyperplane are self-inverse. | `out_w1.txt` |
| OK-5 | Scale rejects 0 and negative factors with `ValueError` (`transformations.py:101-103`). | `out_w1.txt` SCALE |
| OK-6 | Numerical stability: rotation round-trip relative error is ≤ 5e-16 for magnitudes 1e-300 to 1e150. Norm preservation is 1.000000000000000 at 1e-12 to 1e150. The NaN ratio at 1e-300 comes from the witness's own `np.linalg.norm` underflow, not from repo code. | `out_w1.txt` STABILITY |
| OK-7 | The hand-written gradients match central finite differences to ≤ 6.7e-10 (eps 1e-6). This covers every parameter: h, r, t, t′, the rotation angle (radians) and the scale factor. It holds for the compound cascade (`compound_e3d.py:242-343`), for dim 10 with a trailing coordinate, for the TransE fallback (`compound_e3d.py:345-373`), and for the aliased case neg == head. | `out_w2.txt` |
| OK-8 | Training learns (required positive control). Synthetic graph: 3 clusters × 8 entities, relation r maps cluster c to cluster c+1, 152 train triples and 40 held out, dim 12, lr 0.05, 100 epochs. Measured with filtered ranking; the random baseline MRR is about 0.20. Seeds 1, 2 and 3 give untrained (lr=0, same init) held-out MRR 0.156 / 0.149 / 0.133, and trained held-out MRR **1.0 / 0.9525 / 0.9875**, Hits@1 1.0 / 0.925 / 0.975. Train MRR is 1.0 in all three. | `out_w3.txt` LEARN |
| OK-9 | Score direction is higher = better, and the scale is monotone: a true triple scored 0.0994 against 0.0131 for a wrong-cluster tail. Unknown entity or relation gives distance `inf` and score 0.0. An untrained model scores 0.0 and `predict_tail` returns `[]`. | `out_w3.txt` SCORE |
| OK-10 | The parking guard works: `CompoundE3D(...)` raises `ParkedSubsystemError` before un-park (`compound_e3d.py:112`, `parked.py:392-398`). With `kge_enabled=False`, `train()` returns `{"status":"skipped"}` (`compound_e3d.py:145-147`). Both behaviours are intentional (parked-intentional). | `out_w2.txt` PARK, `out_w3.txt` KGE_DISABLED |
| OK-11 | Training is reproducible once the RNG is seeded: with `default_rng` patched to a fixed seed, two runs give bit-identical embeddings and scores. | `out_w3.txt` DETERMINISM |

## Findings

Classification and severity are a guess at impact if the subsystem is un-parked. In production today, all of `CompoundE3D` is unreachable (parked-intentional).

### MATH-01 — `train()` cannot be seeded

- **Claim:** `train()` always uses `np.random.default_rng()` with no seed (`compound_e3d.py:164`), and `CompoundE3DConfig` has no seed field (`:56-71`). Two unseeded runs give different embeddings. Initialisation, shuffle order and negatives are therefore not reproducible from config.
- **Witness:** `w3` DETERMINISM — unseeded runs are identical: `False`; seeded runs (patched) are identical: `True`.
- **Classification:** contract-gap. The module docstring promises "Deterministic: same params → same output (no RNG)" for transformations, but nothing equivalent exists for training.
- **Severity / confidence:** Medium / High.

### MATH-02 — four config parameters are dead

- **Claim:** `regularization`, `batch_size`, `negative_sample_size` and `training_relations` are declared (`compound_e3d.py:67-71`) but never read by `train()`.
  - Changing any of them gives bit-identical results.
  - `learning_rate` and `margin` are used.
  - Training is per-triple SGD with exactly one negative and no regularisation (`:183-197`).
- **Witness:** `w3` CONFIG — `identical -> True` for each of the four; `False` for lr and margin.
- **Classification:** defect (silent no-op config).
- **Severity / confidence:** Medium / High.

### MATH-03 — `trainingrelations` is not enforced

- **Claim:** `from_kge_spec` copies only `embeddingdim` and `trainingrelations` (`compound_e3d.py:74-79`). With `trainingrelations=["x"]`, a triple on relation `not_x` is still trained and embedded.
- **Witness:** `w3` CONFIG from_kge_spec / training_relations.
- **Classification:** defect.
- **Severity / confidence:** Low-Medium / High.

### MATH-04 — `epochs=0` silently runs `max_epochs`

- **Claim:** `epochs = epochs or self.config.max_epochs` (`compound_e3d.py:149`) turns `epochs=0` into `max_epochs`.
- **Witness:** `w3` EPOCHS — requested 0, ran 7 (`max_epochs=7`).
- **Classification:** defect.
- **Severity / confidence:** Low / High.

### MATH-05 — success is reported when nothing was learned

- **Claim:** `train()` reports `"status": "completed"` and sets `_trained=True` even when no learning happened (`compound_e3d.py:183-206`):
  - with `epochs=-3`: zero iterations, `final_loss` 0.0;
  - with `triples=[]`: `num_entities` 0.
- **Witness:** `w3` EPOCHS -3, EMPTY.
- **Classification:** defect (fake success; rule 42/60 class).
- **Severity / confidence:** Medium / High.

### MATH-06 — negative sampling is tail-only and unfiltered

- **Claim:** Negatives are drawn tail-only and unfiltered (`compound_e3d.py:188-190`).
  - The head is never corrupted.
  - True triples are drawn as negatives: 240 of 760 (31.6%) on the synthetic graph.
  - A negative can equal the positive tail.
- **Witness:** `w3` NEGSAMPLE.
- **Classification:** contract-gap / quality. Learning still converged (OK-8).
- **Severity / confidence:** Low / High.

### MATH-07 — `score_triple` range does not match its docstring

- **Claim:** The docstring promises a score "normalized … in [0, 1] where 1 = best" (`compound_e3d.py:379-388`). The actual score is `sigmoid(margin − d)`:
  - its supremum at d = 0 is `1/(1+e^-margin)`, which is 0.7311 at margin 1;
  - at margin 50 it saturates to 1.000000 for both d=0 and d=5, losing all resolution.
- **Witness:** `w3` SCORE at distance 0 / margin=50.
- **Classification:** contract-gap.
- **Severity / confidence:** Low-Medium / High.

### MATH-08 — `score_against_icp` uses uncalibrated Platt defaults

- **Claim:** `score_against_icp` uses Platt `alpha=1, beta=0` defaults (`compound_e3d.py:129-130, 591-593`) unless `calibrate_platt` ran. The result is `sigmoid(-d)`, which is ≤ 0.5 for every candidate (observed 0.0390). The score scale also differs from `score_triple`'s.
- **Witness:** `w3` ICP.
- **Classification:** contract-gap.
- **Severity / confidence:** Low / High.

### MATH-09 — `scoring_mode` is not a config field, and the tail cascade is always empty

- **Claim:** `scoring_mode` is read via `getattr(..., "complete")` (`compound_e3d.py:237`) but is not a `CompoundE3DConfig` field. The tail cascade is always built empty (`:233`), so the documented 'head', 'tail' and 'complete' modes (`:450-454`) all behave as CompoundE3D-Head unless a caller sets the attribute ad hoc.
- **Witness:** `w3` CONFIG has scoring_mode field: `False`; any non-empty tail cascade: `False`.
- **Classification:** contract-gap.
- **Severity / confidence:** Low / High.

### MATH-10 — embedding dimension is not validated

- **Claim:** The embedding dimension is never validated.
  - dim 0 raises a bare `ZeroDivisionError` (`compound_e3d.py:167`).
  - dim −3 raises an unrelated `OverflowError` from `rng.uniform`.
  - dims 2, 4 and 10 (not divisible by 3) train without complaint. Rotation, Hyperplane and Shear leave trailing coordinates untouched (`transformations.py:79,179,223`), while Scale, Translation and Flip do transform them (dim-10 witness).
  - `KGESpec.embeddingdim` has no constraint (`engine/config/schema.py:1302`).
- **Witness:** `w3` DIM; `w1` DIM10 / DIM2. Rotation on dim 2 is the identity.
- **Classification:** contract-gap. The math is internally consistent: inverses still hold (OK-1) and gradients still match (OK-7).
- **Severity / confidence:** Low-Medium / High.

### MATH-11 — `Flip.axis` is not validated

- **Claim:** `Flip.axis` is unvalidated (`transformations.py:146-151`).
  - `Flip(3)` flips indices [3, 6].
  - `Flip(5)` flips [5, 8].
  - `Flip(-1)` flips only [8].
  - None of these is a coordinate-axis reflection, and no error is raised.
- **Witness:** `w1` FLIP axis=3/-1/5.
- **Classification:** defect (input validation). Beam search only generates axes 0–2 (`beam_search.py:396-397`).
- **Severity / confidence:** Low / High.

### MATH-12 — Hyperplane reflects through a different plane than documented

- **Claim:** The docstring says the plane is `ax+by+cz=d` (`transformations.py:162-167`). The code normalises the normal but not d (`:173-182`), so the reflection plane is actually `n̂·x = d`.
  - For normal (0,0,2), d=2, the point (5,−3,1) lies on the documented plane but is moved to (5,−3,3). The plane actually fixed is z = 2.
  - Beam search generates the non-unit normal (1,1,1) with d ∈ {±1, ±0.5} (`beam_search.py:401-402`), so it reflects through a different plane than the one it records.
  - The docstring's "Projection onto" is also not implemented; the code only reflects.
- **Witness:** `w1` HYPERPLANE normal=(0,0,2).
- **Classification:** defect (doc/semantics mismatch).
- **Severity / confidence:** Low-Medium / High.

### MATH-13 — Scale accepts NaN and inf, and some inverses break

- **Claim:** Scale accepts NaN and inf (`transformations.py:101-103`, `nan <= 0` is False).
  - `Scale(nan)` round-trips to NaN.
  - `Scale(inf).inverse()` raises `ValueError` (factor 0.0).
  - `Scale(1e-320).inverse()` has factor inf, so the round-trip gives inf.
  - The "all transformations are invertible" invariant (`:20-21`) therefore fails for these accepted inputs.
- **Witness:** `w1` SCALE.
- **Classification:** defect (validation).
- **Severity / confidence:** Low / High.

### MATH-14 — singular Shear inverse raises an unwrapped LinAlgError

- **Claim:** `Shear(shxy=1, shyx=1)` is singular (det 0) and `inverse()` raises `numpy.linalg.LinAlgError` (`transformations.py:234`). The docstring acknowledges this ("exists if det != 0"), but construction does not validate it and the error is not wrapped.
- **Witness:** `w1` SHEAR.
- **Classification:** contract-gap (it contradicts the module-level "All transformations are invertible").
- **Severity / confidence:** Low / High.

### MATH-15 — `predict_tail(candidates=[])` ranks the whole table

- **Claim:** `predict_tail(candidates=[])` falls back to every entity (`compound_e3d.py:407`, `candidates or ...`) instead of returning nothing.
- **Witness:** `w3` PREDICT — 25 results.
- **Classification:** defect (minor).
- **Severity / confidence:** Low / High.

## UNKNOWN / not executed

- Ensemble, Pareto and cross-dimensional ensemble math: only the existing tests exercised them (passed). No independent witness was written.
- Larger-scale or real-graph learning quality: UNKNOWN. Only the synthetic control was run.
- Full test suite: NOT RUN (out of scope by instruction).

## Repo state

`git rev-parse HEAD` = `c2093da0a343548392223c1b9c50a06bada85c41`, and `git status --short` is empty. The only write inside the repo directory is the gitignored `.hypothesis/` cache, updated by the pytest run.
