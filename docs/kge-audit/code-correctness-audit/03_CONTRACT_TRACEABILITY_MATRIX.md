<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# Contract-to-implementation traceability
Repository: Quantum-L9/Cognitive.Engine.Graphs | Baseline: main @ `c2093da0a343548392223c1b9c50a06bada85c41` (2026-12-17T06:51:03Z, #777) | Audit date: 2026-12-17 | Mode: read-only, nothing implemented or activated

Sources read in full: `contracts/contract_20.yaml`, `docs/contracts/KGE_EMBEDDINGS.md`, `docs/PARKED_SUBSYSTEMS.md`, module and class docstrings in `engine/kge`. Not read: `docs/FEATURE_GATES.md` section 1a, `.claude/rules/*`, `docs/contracts/SHARED_MODELS.md`, `HANDLER_PAYLOADS.md`, `invariants.yaml` (see limitations).

| Obligation | Implementation | Status | Findings / notes |
|---|---|---|---|
| CONTRACT-20 postcondition: CompoundE3D 256-dim | engine settings 256; schema default 256 (per settings comment and tests) | Partly met | chassis/auth/settings.py says 300 (KGE-027); 256 not divisible by the 3-block size (KGE-009) |
| CONTRACT-20 postcondition: domain-specific, never cross-tenant | No tenant identity in engine/kge; admin domain binding exists in the handler | Not enforced | KGE-038 |
| CONTRACT-20 verification.scanner_rules | empty list | Missing enforcement | KGE-038 |
| KGE_EMBEDDINGS: KGE is a scoring dimension in the single WITH clause | `_compile_kge` compiles a stored-property read inside the scoring clause | Met by the consumer | Producer missing (KGE-026) |
| KGE_EMBEDDINGS: same weight ceiling as other dimensions | KGE dimension goes through the common weight path (read, assembler) | Met | none |
| KGE_EMBEDDINGS: triple scoring d = ||H_r(h)+r-T_r(t)||, TransE fallback | `_distance` | Met (verified) | Remainder caveat KGE-009 |
| KGE_EMBEDDINGS: link prediction by beam search, width 10, depth 3 | Defaults match; search does not do link prediction | Violated | KGE-002 |
| KGE_EMBEDDINGS: confidence threshold 0.3 | `EnsembleController.predict` filter | Partly met | KGE-019 |
| KGE_EMBEDDINGS: training relations derived from spec.ontology.edges | `from_kge_spec` copies `trainingrelations`; `train` ignores them | Violated | KGE-029 |
| KGE_EMBEDDINGS: vector index Neo4j, cosine | Name check in `trigger_kge` only; nothing creates or fills it | Not implemented | KGE-012, 031 |
| KGE_EMBEDDINGS: strategies weightedaverage/rankaggregation/mixtureofexperts; others rejected | `_resolve_strategy` | Met at controller level | Inner rank methods relabel (KGE-017); schema does not validate (KGE-028) |
| PARKED_SUBSYSTEMS: no runtime path may construct, train or run | Constructors + gateway guarded | Met for construct; partial for train/run | KGE-033 |
| PARKED_SUBSYSTEMS: explicit typed refusal, never fake success | `ParkedSubsystemError`; handler maps to FeatureNotEnabled(detail=parked) | Met for parked calls | Disabled-flag paths differ (KGE-018) |
| PARKED_SUBSYSTEMS: importing engine.kge loads no parked module | Lazy `__getattr__` | Met (read; repo test exists) | none |
| PARKED_SUBSYSTEMS: kge_activated only after SHOW INDEXES returns the index | Implemented | Met as written | The wording itself overstates what ran (KGE-012) |
| transformations.py invariants (invertible, validated, deterministic, from_dict) | see census | Partly met | KGE-011 |
| CompoundE3D docstring: score in [0,1], 1 = best | sigmoid(margin - d) | Violated | KGE-007 |
| CompoundE3D docstring lifecycle step 6 write_to_graph | absent | Violated | KGE-031 |
| ensemble.py invariants: weights sum to 1, scores normalised, graceful fallback | WDS normalises; no validation of supplied weights | Partly met | KGE-021 |
| EnsembleController: log decisions for audit | one of four paths | Violated | KGE-020 |
| Model revision / snapshot binding, provenance, invalidation | no clause exists | Contract gap | KGE-024 |
| Stored score grain (which head/relation) | no clause exists | Contract gap | KGE-025 |
| Behaviour when KGE is disabled or all scores fail the threshold | no clause exists | Contract gap | KGE-018, 019 |
