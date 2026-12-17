<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Producer-consumer integration matrix
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

| Producer | Consumer | Schema / units | Boundary status | Findings |
|---|---|---|---|---|
| Domain pack `kge:` block (KGESpec) | `construct_compound_e3d` -> `CompoundE3DConfig.from_kge_spec` | embeddingdim:int, trainingrelations:list[str] | Only two fields cross; model name checked in handler | OK / KGE-029 |
| KGEBeamSearchSpec | `BeamSearchConfig.from_spec` | beamwidth, maxdepth | Defaults aligned (CEG-COR-110) | OK |
| KGEEnsembleSpec | `EnsembleController` | strategy:str, cypherweight, kgeweight | Weights unread; strategy validated late | KGE-028 |
| Neo4j graph (triples) | `CompoundE3D.train` | list[(head_id, relation, tail_id)] of str | **No producer**: nothing extracts triples | KGE-012 |
| `CompoundE3D._entity_embeddings` | `BeamSearchEngine._score_candidate` | dict[str, ndarray(dim)] | Private attribute access; first 100 keys in insertion order | KGE-002 |
| `BeamSearchEngine.search` | (designed) CompoundE3D operator cascades | dict with variants (type, params, score, chain) | **No consumer** | KGE-002 |
| `CompoundE3D.score_triple / compute_kge_scores` | (designed) EnsembleController via VariantScore | float in [0, 0.731] | **No adapter**; nothing builds VariantScore from model output | KGE-007, 039 |
| `EnsembleController.predict` | (designed) kge_score writeback | EnsembleResult.final_score | **No consumer**; identity/fallback/disabled results look like scores | KGE-016, 018 |
| `ParetoEnsembleController.predict_pareto` | none | ParetoEnsembleResult | **No consumer** | KGE-034 |
| `CrossDimensionalEnsemble.fuse` | none | CrossDimensionalResult | **No consumer**; not connected to the assembler it claims to mirror | KGE-013 |
| (designed) writeback | `ScoringAssembler._compile_kge` | node/alias property, default `kge_score`, read with coalesce and defaultwhennull | **No producer**; grain and provenance undefined | KGE-024, 025, 026, 031 |
| `_compile_kge` output | match score clause, dimension_scores projection, Pareto arbitration, confidence checks | Cypher expression clamped to [0,1] by the common clamp | Works as a generic stored-property dimension | OK |
| `engine.scoring.pareto._dominates` | `pareto_ensemble` | (dict, dict, dims) -> bool | Private import; survives #774 (its tests still import it) | KGE-034 |
| `handlers.trigger_kge` | operator | status dict | Reports activation without work | KGE-012 |
| `handlers.kge_status` | operator | flags + parked block + domain config | Reports settings and `model_parked`; reports no model state because none exists | OK |
| `engine/scoring/confidence.py` ensemble divergence | match annotation | gds vs kge contribution | Described in its own docstring as a Wave 6 stub; inert without a KGE producer | note |

## Identity preservation
- Entity identity is a bare string key. Nothing ties it to the spec-declared node id property that the rest of the engine resolves (RU-002). When a triple extractor is written it must use that resolution.
- Relation identity is the relation type string; consistent between `train`, `_head_ops` and `_distance`.
- Candidate identity through `compute_kge_scores` is preserved (dict keyed by candidate id).
- The synthetic `__ICP_CENTROID__` key shares the entity namespace (KGE-037).

## Repository integration surfaces inspected
| Surface | Inspected | Result |
|---|---|---|
| Graph representation / storage / ingestion | By search only | No KGE reader or writer of graph data |
| Entity and relationship models | By search only | KGE uses none of them |
| Candidate generation | Read (`predict_tail`) | Not connected to match candidate generation; KGE-008 |
| Scoring and ranking / assembler | Assembler read to the dispatch table; `_compile_kge` via fragments and tests | Consumer exists, producer absent |
| Ensemble / Pareto evaluation | Read | Parallel dominance loop (KGE-034) |
| NumPy infrastructure | Read | Plain NumPy; no shared numerics helper used |
| SciPy | Read | One use: `scipy.optimize.minimize` (L-BFGS-B) in `calibrate_platt`, imported lazily |
| Solver / constraint interfaces | Read | Beam `constraint_validators` are local callables; no link to gates or arbitration constraints |
| Configuration and gates | Settings via fragments; parked.py read | See 06 |
| Persistence / model lifecycle | Read | Absent (KGE-031) |
| API / SDK exposure | Handler hunk read | Admin `trigger_kge`, `kge_status` only |
| Observability | Read | `logging` only; in-memory audit lists |
| Tests | Two files read in full, others by fragment | See 07 |
