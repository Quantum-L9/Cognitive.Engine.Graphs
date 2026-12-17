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

Scratch-process-only un-park: mutates the in-memory settings object, never repo config."""
import sys

sys.path.insert(0, "/home/user/Cognitive.Engine.Graphs")
from engine.config import settings as _sm


def unpark(kge_enabled: bool = True) -> None:
    object.__setattr__(_sm.settings, "parked_subsystems_enabled", True)
    object.__setattr__(_sm.settings, "kge_enabled", kge_enabled)
