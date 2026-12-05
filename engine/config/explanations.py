"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [explanations, harvest, deterministic]
owner: engine-team
status: active
--- /L9_META ---

Deterministic explanation helpers for harvested DomainSpec catalogs (TASK-018).
No tensor / einsum path.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from engine.config.schema import ExplanationCatalogSpec


def _as_score(value: Any) -> float:
    """Convert contribution values without numeric coercion helpers."""

    if isinstance(value, bool) or value is None:
        return 0.0
    if isinstance(value, int):
        return value + 0.0
    if isinstance(value, float):
        return value
    return 0.0


def order_feature_contributions(
    contributions: list[dict[str, Any]],
    catalog: ExplanationCatalogSpec,
) -> list[dict[str, Any]]:
    """Return contributions in a deterministic order."""

    if catalog.contribution_ordering == "score_desc":

        def key(item: dict[str, Any]) -> tuple[float, str]:
            return (-_as_score(item.get("contribution")), str(item.get("feature_id", "")))

        return sorted(contributions, key=key)
    return sorted(contributions, key=lambda item: str(item.get("feature_id", "")))


def recommended_actions(catalog: ExplanationCatalogSpec, row: Mapping[str, Any]) -> list[dict[str, str]]:
    """The catalog's recommended actions that fire for one match row: the single semantics (GR-3).

    Catalog order, each ``action_id`` once. A trigger fires on ``missing_evidence`` (non-empty
    ``missing_evidence``), ``failed_gate`` (non-empty ``failed_gates``) or ``ineligible`` (``eligible``
    false). ``low_score`` has no threshold anywhere, so it never fires.
    """
    fired = {
        "missing_evidence": bool(row.get("missing_evidence")),
        "failed_gate": bool(row.get("failed_gates")),
        "ineligible": row.get("eligible") is False,
    }
    seen: set[str] = set()
    actions: list[dict[str, str]] = []
    for action in catalog.recommended_actions:
        if fired.get(action.when) and action.action_id not in seen:
            seen.add(action.action_id)
            actions.append({"action_id": action.action_id, "when": action.when, "message": action.message})
    return actions


def assert_no_tensor_runtime() -> None:
    """Fail closed if a parallel tensor runtime package is present."""

    import importlib.util

    if importlib.util.find_spec("engine.tensor") is not None:
        raise RuntimeError("engine.tensor must not exist; tensor cartridge runtime is rejected")
