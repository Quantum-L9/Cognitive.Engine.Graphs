<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Feature-gate and parking integrity
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

## Result
**Parking holds in the default configuration.** Verified on the harness (`witnesses/test_kge_controls.py`):
- `CompoundE3D(...)`, `BeamSearchEngine(...)`, `ParetoEnsembleController()`, `CrossDimensionalEnsemble()` and `construct_compound_e3d(...)` raise `ParkedSubsystemError` when the flag is False.
- The values `1`, `"true"`, `"True"`, `None`, `0` do not un-park; only the literal `True` does.
- Read: the handler maps the refusal to `FeatureNotEnabled(detail="parked")` before any graph query; `kge_enabled=False` refuses earlier still.

## Weaknesses
| Item | Detail | Finding |
|---|---|---|
| Construction-only guard | A live instance keeps working after re-parking; `object.__new__`/unpickle bypass `__init__` | KGE-033 |
| One flag for five subsystems | `PARKED_SUBSYSTEMS_ENABLED` un-parks HopRAG and all KGE pieces together (documented) | none |
| Unparked code depends on parked module | `CompoundE3D` (parked) imports from `beam_search` (parked) — fine; but nothing unparked imports parked code (read: `ensemble.py`, `transformations.py`) | none |
| `kge_enabled` semantics differ per entry point | exception / skipped dict / 0.0 result | KGE-018 |

## Effects on non-KGE paths
- `import engine.kge` loads only `parked.py` (lazy exports).
- The assembler's `kge` dimension is active independently of both flags; for a pack that declares it, the value is the default constant. No shipped pack was inspected for such a dimension (limitation).
- No prediction can reach the graph today because no writer exists; contamination risk is therefore zero now and unbounded once writeback is added without KGE-024.

## Not verified
- `tests/architecture/test_parked_subsystems_guard.py` and `tests/unit/test_kge_parked.py` were not read or run.
- Environment files (`.env.template`, `docker-compose.prod.yml`) were not checked for `PARKED_SUBSYSTEMS_ENABLED` or `KGE_ENABLED` values.
