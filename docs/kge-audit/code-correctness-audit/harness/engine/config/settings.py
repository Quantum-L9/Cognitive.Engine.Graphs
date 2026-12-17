"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
--- /L9_META ---

HARNESS STUB - not repository code. Only the KGE fields read by engine/kge."""
class Settings:
    kge_enabled = False
    kge_embedding_dim = 256
    kge_confidence_threshold = 0.3
    parked_subsystems_enabled = False
settings = Settings()
