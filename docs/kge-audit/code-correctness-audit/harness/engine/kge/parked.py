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
"""
from __future__ import annotations

from typing import Any, Final

PARKED_DECISION: Final = "CEG-KGE-PARK"
PARKED_DECIDED: Final = "2026-11-14"
PARKED_DOC: Final = "docs/PARKED_SUBSYSTEMS.md"
PARKED_FLAG: Final = "PARKED_SUBSYSTEMS_ENABLED"
HOPRAG: Final = "HopRAG"
COMPOUND_E3D: Final = "CompoundE3D"
PARKED_SUBSYSTEMS: Final = frozenset({HOPRAG, COMPOUND_E3D, "KGE beam search", "KGE Pareto ensemble", "KGE cross-dimensional ensemble"})
PARKED_KGE_MODELS: Final = frozenset({COMPOUND_E3D})

class ParkedSubsystemError(RuntimeError):
    def __init__(self, subsystem: str) -> None:
        self.subsystem = subsystem
        self.decision = PARKED_DECISION
        self.decided = PARKED_DECIDED
        self.doc = PARKED_DOC
        self.flag = PARKED_FLAG
        super().__init__(f"{subsystem} is parked by operator decision {PARKED_DECISION} ({PARKED_DECIDED}); it cannot be constructed, trained or run. See {PARKED_DOC}.")
    def to_context(self) -> dict[str, Any]:
        return {"subsystem": self.subsystem, "parked": True, "decision": self.decision, "decided": self.decided, "doc": self.doc, "flag": self.flag}

def parked_subsystems_enabled() -> bool:
    from engine.config import settings as settings_module
    return getattr(settings_module.settings, "parked_subsystems_enabled", False) is True

def is_parked_model(model: str) -> bool:
    return model in PARKED_KGE_MODELS and not parked_subsystems_enabled()

def require_unparked(subsystem: str) -> None:
    if subsystem not in PARKED_SUBSYSTEMS:
        raise ValueError(f"{subsystem!r} is not a parked subsystem")
    if not parked_subsystems_enabled():
        raise ParkedSubsystemError(subsystem)

def construct_compound_e3d(spec):
    require_unparked(COMPOUND_E3D)
    from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
    return CompoundE3D(CompoundE3DConfig.from_kge_spec(spec))
