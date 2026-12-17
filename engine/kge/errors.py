"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, errors]
owner: engine-team
status: active
--- /L9_META ---

Typed KGE refusals.

``engine/kge`` may not import ``chassis`` (CONTRACT-02), so the subsystem
raises these engine-local types and ``engine/handlers.py`` maps them to the
chassis errors at the action boundary, as it already does for
``engine.kge.parked.ParkedSubsystemError``.
"""

from __future__ import annotations


class KGEConfigurationError(ValueError):
    """A KGE parameter, operator or input violates its declared contract.

    Subclasses ``ValueError`` so callers that already refuse invalid values keep
    catching it.
    """
