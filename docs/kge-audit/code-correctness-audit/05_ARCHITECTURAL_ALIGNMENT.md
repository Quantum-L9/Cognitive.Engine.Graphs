<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Architectural alignment
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

## Against established CEG patterns
| CEG pattern | KGE today | Assessment |
|---|---|---|
| Gate-then-score in one Cypher clause (CONTRACT-13) | Consumer side complies | Aligned |
| A served dimension must have a producer (SCR-11 treatment of importance/helpfulness) | `kge` dimension has none | Misaligned (KGE-026) |
| Typed refusals for unavailable features (`FeatureNotEnabled`) | Handler complies; library layer returns skipped dicts and 0.0 results | Inconsistent (KGE-018) |
| Flags read from `engine.config.settings` | Complies; one stale duplicate in `chassis/auth/settings.py` | KGE-027 |
| Tenant-bound execution (`_bind_admin_domain`, per-tenant database) | Model layer has no tenant | Gap (KGE-038) |
| Shared Pareto kernel in `engine/scoring/pareto.py` | Local loop plus private import | Duplicate (KGE-034) |
| Bit-exact, seeded numerics with golden replay (#772-#774) | Unseeded, no golden | Misaligned (KGE-004) |

## Ownership and placement
- `_CascadeTransformation` belongs with the unparked primitives, not in the parked beam module (KGE-032).
- `CrossDimensionalEnsemble` fuses scoring dimensions, which is the assembler's responsibility; it lives under `engine/kge` and is tagged `[kge, scoring]`. It has no consumer, so no change is proposed beyond correcting it in place.
- `EnsembleController` is unparked yet gated by `kge_enabled`; the two controls are independent by design and that is documented.

## What existing primitives already cover
| Gap | Existing capability to reuse |
|---|---|
| Triple extraction | `GraphDriver.execute_query` with `database=domain_id`; spec-declared id resolution |
| Writeback | Same driver; property-on-alias read path already supported by `_compile_kge` |
| Tenant binding | `_bind_admin_domain` |
| Dominance | `engine.scoring.pareto` (shared mask after #774) |
| Refusal type | `FeatureNotEnabled` |
| Reproducibility proof | Golden-replay fixtures pattern from #772 |

No new layer or primitive is required by any proposed correction.

## Minimality check
Every remediation in `09` is a change inside an existing function or one field/method on an existing class, except KGE-031 (one writeback method) and KGE-012 (handler sequence), which complete documented obligations.
