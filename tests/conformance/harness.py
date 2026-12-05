"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, conformance, harness]
owner: engine-team
status: active
--- /L9_META ---

Harness controls and observations declared in contracts/CEG_HARNESS_SURFACE.yaml.

Neither is a Gate action, and neither grants one. The observation reads the declared registration,
and the control flips one declared settings flag. Neither carries business logic or copies
engine code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]

# The only flag a subject action's declared outcome depends on: `score` refuses while it is off
# (SCE-W1 D-4, D-5; engine/config/settings.py `remote_score_enabled`).
SETTABLE_FLAGS = frozenset({"remote_score_enabled"})


def gate_registration() -> dict[str, Any]:
    """The Gate-advertised actions (engine/spec.yaml) and every registered action (ACTION_HANDLERS)."""
    from engine.handlers import ACTION_HANDLERS

    spec = yaml.safe_load((ROOT / "engine/spec.yaml").read_text(encoding="utf-8"))
    return {"advertised": list(spec["node"]["actions"]), "registered": sorted(ACTION_HANDLERS)}


def set_feature_flag(request: dict[str, Any]) -> dict[str, Any]:
    """Set one declared boolean flag on the engine settings; returns the previous and new value."""
    from engine.config.settings import settings

    flag, value = request["flag"], request["value"]
    if flag not in SETTABLE_FLAGS or not isinstance(value, bool):
        msg = f"undeclared flag or non-boolean value: {flag!r}={value!r}"
        raise ValueError(msg)
    previous = getattr(settings, flag)
    setattr(settings, flag, value)
    return {"flag": flag, "previous": previous, "value": value}
