<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# End-to-end technical qualification plan
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Scope is technical correctness only. Predictive value, commercial qualification and the separate mathematical-intelligence audit are excluded.

## Stage 0 — Re-base the evidence (before any fix)
1. In a checkout of `c2093da`, copy `witnesses/` into `tests/unit/` and run it with the repository fixtures. Expected: the 28 witnesses fail, the 16 controls pass. Any difference from `evidence/pytest_output.txt` means the harness transcription diverged and that finding must be re-examined.
2. Run the existing suites: `tests/unit/test_kge_*.py`, `test_pareto_ensemble.py`, `test_cross_dimensional_ensemble.py`, `tests/architecture/test_parked_subsystems_guard.py`, `tests/contracts/test_contracts.py -k Contract20`. Record the result as the baseline.

## Stage 1 — Unit qualification (per phase A-C fix)
- Witness for the finding passes; controls still pass; existing suite unchanged except tests whose change is tied to an owner decision.
- Property tests (Hypothesis is already a dependency): inverse identity for random parameters and dims; `to_dict`/`from_dict` round trip; fused score within [min, max] of inputs for every strategy; Pareto front equals the brute-force definition.
- Determinism: two processes with different `PYTHONHASHSEED` produce byte-identical embeddings for a fixed seed; store a golden digest in the style of #772.

## Stage 2 — Integration qualification (phase D, fake driver)
| Test | Assertion |
|---|---|
| Triple extraction | Cypher is tenant-scoped (`database=domain_id`), uses the spec-declared id property, and only `trainingrelations` |
| Writeback | Captured Cypher writes the agreed grain, with model revision and snapshot fields, to the bound tenant only; a second tenant raises |
| `trigger_kge` | No `kge_activated` unless extraction, training and writeback were each invoked; index check covers type and dimension |
| `kge_status` | Reports model revision and trained/untrained state |
| Disabled / parked | Every entry point and method refuses with the typed error; no 0.0 result object escapes |
| Assembler | A `kge` dimension with no producer is reported; with a producer, the compiled clause reads the written property and its `__known` projection is true |

## Stage 3 — End-to-end on Neo4j (testcontainer, CI only)
1. Seed a small two-tenant graph with a relation that requires a rotation to model.
2. Un-park in the test environment only; `trigger_kge` for tenant A.
3. Match for tenant A: the KGE dimension is non-constant across candidates, lies in the documented range, and its contribution respects the weight ceiling.
4. Match for tenant B: no KGE value is readable; `absent_sources` lists the dimension.
5. Mutate the graph; the stored scores are reported stale under the invalidation rule from KGE-024.
6. Re-park; all KGE entry points refuse; match output for a pack without a `kge` dimension is byte-identical to a run on `main`.

## Stage 4 — Non-interference
- Golden replay from #772 stays bit-exact.
- `import engine.kge` loads no parked module (existing subprocess probe).
- Match latency suite unchanged for packs without a `kge` dimension.

## Exit criteria
All S1 and S2 findings closed with passing witnesses; contract clauses for KGE-024/025/018/019 merged; stages 0-4 green in CI; parking flag still False in every deployed environment.
