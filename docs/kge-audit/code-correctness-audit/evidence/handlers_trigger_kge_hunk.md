<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# trigger_kge / kge_status as introduced by commit 7bba1c69 (#489), engine/handlers.py @@ -1701

Source: GitHub commit patch. At baseline c2093da a code search confirms the same return block
(`"status": "kge_activated"`, `embedding_dim`, `training_relations`) and the `kge_enabled` pre-check. The full file at baseline was not read.

Sequence (un-parked path):
1. `if not settings.kge_enabled: raise FeatureNotEnabled("KGE", flag="KGE_ENABLED", ...)`
2. `_bind_admin_domain(tenant, payload, required=True)`; load domain spec
3. `if spec.kge.model != COMPOUND_E3D: raise ValidationError(... has no implementation ...)`
4. `model = construct_compound_e3d(spec.kge)`; `ParkedSubsystemError` -> `FeatureNotEnabled(COMPOUND_E3D, flag=PARKED_FLAG, detail="parked", context=exc.to_context())`
5. `config = model.config`  (model is not used again)
6. `SHOW INDEXES YIELD name WHERE name = $idx RETURN name` on `database=domain_id`; failure or no row -> `ExecutionError("KGE not activated: ...")`
7. return `{"status": "kge_activated", "domain_id", "embedding_dim", "training_relations", "model", "smoke_test": {"ok": True, ...}}`

Absent between 5 and 7: triple extraction, `model.train(...)`, any write of embeddings or scores, any check that the index is a vector index of the configured dimension.

kge_status returns `kge_enabled`, `kge_embedding_dim`, `kge_confidence_threshold`, a `parked` block (`decision`, `models`, `active`) and per-domain `model`, `model_parked`, `embeddingdim`, `training_relations`.
