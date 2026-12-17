<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

# GitHub code-search observations at c2093da (index-based)

- `kge_score`: engine/scoring/assembler.py (reader: `coalesce({alias}.{prop}, {default})` with `prop = dim.candidateprop or "kge_score"`; source-property resolver returns `dim.candidateprop or ("kge_score" if dim.alias else None)`), engine/scoring/confidence.py (divergence check described as a Wave 6 stub), docstrings in engine/kge/ensemble.py and compound_e3d.py, and tests. No write site.
- `kge_enabled` (Python): chassis/auth/settings.py, engine/config/settings.py, engine/handlers.py, engine/kge/{ensemble,beam_search,compound_e3d}.py, tests. Not referenced in engine/scoring/.
- chassis/auth/settings.py KGE block: `kge_enabled: bool = False`, `kge_embedding_dim: int = 300`, `kge_confidence_threshold: float = 0.3`.
- engine/config/settings.py KGE block: `kge_enabled: bool = False`, `kge_embedding_dim: int = 256  # Must match KGESpec.embeddingdim default`, `kge_confidence_threshold: float = 0.3`, `parked_subsystems_enabled: bool = False`.
- `cypherweight`: engine/config/schema.py (`strategy: str`, `cypherweight: float = 0.6`, `kgeweight: float = 0.4`), the generated JSON schema, tests/unit/test_config_schema.py, tests/fixtures/design_packs/_template.yaml, and the ensemble.py docstring. No runtime reader.
- `kge_activated`: engine/handlers.py and tests/unit/test_wave6_dormant_features.py.
- Files matching `kge` under tests/: test_kge_parked, test_kge_ensemble, test_kge_compound_e3d, test_kge_beam_search, test_kge_transformations, test_pareto_ensemble, test_cross_dimensional_ensemble, test_parked_subsystems_guard, test_contracts, test_scoring, test_scoring_extended, test_settings, test_config_schema, test_wave6_dormant_features, test_admin_tenant_binding, test_api_error_handling, plus unrelated mentions.
