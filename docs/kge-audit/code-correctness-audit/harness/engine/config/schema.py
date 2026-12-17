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

HARNESS STUB - not repository code. Field names/defaults as observed at c2093da."""
from dataclasses import dataclass, field


@dataclass
class KGEBeamSearchSpec:
    beamwidth: int = 10
    maxdepth: int = 3
@dataclass
class KGEEnsembleSpec:
    strategy: str = "weightedaverage"
    cypherweight: float = 0.6
    kgeweight: float = 0.4
@dataclass
class KGESpec:
    model: str = "CompoundE3D"
    embeddingdim: int = 256
    trainingrelations: list = field(default_factory=list)
