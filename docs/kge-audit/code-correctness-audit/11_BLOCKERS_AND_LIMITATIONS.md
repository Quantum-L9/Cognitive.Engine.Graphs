<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Unresolved blockers and evidence limitations
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

## Evidence limitations (read these before acting on any finding)
1. **No checkout.** The execution sandbox has no network access. The repository's test suite, linters and type checker were not run. "Execute existing relevant tests" is **not satisfied**.
2. **Executed evidence is from a transcription.** `harness/engine/kge/*.py` reproduces the statements of the eight baseline modules by hand, without docstrings or comments. `engine.config.settings`, `engine.config.schema` and `engine.scoring.pareto` are stubs. A transcription error would invalidate the affected witness; Stage 0 of the qualification plan closes this.
3. **`_dominates` is a stub** written from the description in PR #774. Only KGE-018's witness depends on it, and that result (three identical results, none dominated) does not depend on tie rules.
4. **Files not read in full** (connector truncates large files or they were out of budget): `engine/handlers.py` (only the `trigger_kge`/`kge_status` hunk from commit `7bba1c6` plus search fragments at baseline), `engine/scoring/assembler.py` beyond the dispatch table (`_compile_kge` seen only as fragments and through its tests), `engine/config/schema.py`, `engine/config/settings.py`, `chassis/auth/settings.py`, `engine/scoring/pareto.py`, `engine/scoring/confidence.py`.
5. **Tests not read:** `test_kge_transformations.py`, `test_kge_ensemble.py`, `test_pareto_ensemble.py`, `test_cross_dimensional_ensemble.py`, `test_kge_parked.py`, `test_parked_subsystems_guard.py`, `TestContract20KGEEmbeddings`. Statements about them come from search fragments or commit messages and are marked as such.
6. **Documents not read:** `docs/FEATURE_GATES.md`, `docs/FEATURE_FLAGS.md`, `.claude/rules/*`, `GUARDRAILS.md`, `ARCHITECTURE.md`, `invariants.yaml`, `docs/contracts/SHARED_MODELS.md`, `HANDLER_PAYLOADS.md`, `docs/INFERENCE_ENGINE_KG_ROADMAP.md`, the canonical spec YAML, and domain packs. Additional obligations may exist there; the traceability matrix is complete only for the sources listed in it.
7. **"No caller" and "no writer" claims rest on GitHub code search**, which is index-based and can miss matches. They should be confirmed with a tree-wide grep.
8. **No line numbers.** Locations are file, blob id and symbol.
9. **Open PRs:** only #774's file list and patch were read. #773 and #768 were assessed by title.
10. **Performance figures** are from the sandbox and depth 2-3 costs are extrapolated, not measured.
11. **Transitive surfaces not inspected:** HopRAG (`engine/hoprag`), GDS scheduler, `tools/verify_contracts.py`, `tools/contract_scanner.py`, deployment files.

## Blockers that need an owner decision (not resolvable by code alone)
| Blocker | Decision needed | Findings |
|---|---|---|
| Score mapping | Documented range vs calibrated probability | KGE-007 |
| Dimension vs block size | Keep 256 with a pass-through remainder, or change the contract value | KGE-009 |
| Disabled / below-threshold semantics | Refuse, return None, or keep and document | KGE-018, 019 |
| Stored score grain | Node property vs edge/alias property, and which head/relation | KGE-025 |
| Revision, snapshot, provenance, invalidation | New clauses in KGE_EMBEDDINGS.md | KGE-024 |
| Beam search target | Per-relation or global cascade; validation split source | KGE-002 |
| `query_context` | Define or remove | KGE-015 |
| Schema change | Ask-First approval for `KGEEnsembleSpec.strategy` | KGE-028 |

## Completeness self-check
- Every `engine/kge` symbol has a disposition in `01`.
- Every finding has an owner, a remediation tied to an existing obligation or an explicit routing as a gap, and either an executed witness or a stated reason none was run locally.
- Findings without a local witness: KGE-012, 015, 019, 024, 025, 026, 027, 028, 032, 034, 035 (measured, not asserted), 036, 038, 039. Reason: they concern code that was not transcribed (handler, assembler, schema, settings), absent behaviour with no defined expectation (gaps), or structure. Their tests are specified in `08` and `10`.
- Not claimed: that the list of defects is exhaustive for files in items 4-6 and 11.
