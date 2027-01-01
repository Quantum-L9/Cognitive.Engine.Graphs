"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [config, settings, tenancy, domain-settings]
owner: engine-team
status: active
--- /L9_META ---

DOMAIN-SETTINGS: the value of a setting for one domain.

A short, closed list of settings (``DomainScopedSetting``) may differ between the domains one
process serves. ``DOMAIN_SETTING_OVERRIDES`` (deployment contract, JSON) maps a domain id to its
own values::

    {"<domain id>": {"RELATIONSHIP_WITHDRAWAL_ENABLED": true}}

A domain it does not name, and a setting it does not name for that domain, keep the process value.
``domain_setting`` is the only way the engine reads one of these settings
(``tests/architecture/test_withdrawn_reader_coverage.py``). It has no default domain: a caller that
does not know which domain it works for raises instead of using the process value.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal, get_args

if TYPE_CHECKING:
    from engine.config.settings import Settings

DomainScopedSetting = Literal[
    "RELATIONSHIP_WITHDRAWAL_ENABLED",
    "WITHDRAWN_EDGES_EXCLUDED_ENABLED",
    "SYNC_STALE_ROW_GUARD_ENABLED",
    "MATCH_FACT_STATUS_ENABLED",
    "SYNC_LINE_PROVENANCE_MARKER_ENABLED",
]
DOMAIN_SCOPED_SETTINGS: tuple[DomainScopedSetting, ...] = get_args(DomainScopedSetting)


def domain_setting(name: DomainScopedSetting, domain_id: str) -> bool:
    """The value of ``name`` for the domain ``domain_id``: its own value, else the process value."""
    from engine.config.settings import settings

    return value_for_domain(settings, name, domain_id)


def value_for_domain(source: Settings, name: DomainScopedSetting, domain_id: str) -> bool:
    """``domain_setting`` against a given settings object (the settings validator checks itself with it)."""
    if name not in DOMAIN_SCOPED_SETTINGS:
        msg = f"{name!r} is not a domain-scoped setting; one of {', '.join(DOMAIN_SCOPED_SETTINGS)}"
        raise ValueError(msg)
    if not isinstance(domain_id, str) or not domain_id:
        msg = f"{name} was asked without a domain id (got {domain_id!r})"
        raise TypeError(msg)
    own = source.domain_setting_overrides.get(domain_id, {})
    return own[name] if name in own else bool(getattr(source, name.lower()))


def domain_setting_dependency_defects(source: Settings) -> list[str]:
    """What no process-wide check sees: a domain whose values, taken together, are not allowed."""
    defects: list[str] = []
    for domain_id in sorted(source.domain_setting_overrides):
        if value_for_domain(source, "WITHDRAWN_EDGES_EXCLUDED_ENABLED", domain_id) and not value_for_domain(
            source, "RELATIONSHIP_WITHDRAWAL_ENABLED", domain_id
        ):
            defects.append(f"{domain_id}: WITHDRAWN_EDGES_EXCLUDED_ENABLED requires RELATIONSHIP_WITHDRAWAL_ENABLED")
        if (
            value_for_domain(source, "SYNC_STALE_ROW_GUARD_ENABLED", domain_id)
            and not source.sync_declared_projection_enabled
        ):
            defects.append(f"{domain_id}: SYNC_STALE_ROW_GUARD_ENABLED requires SYNC_DECLARED_PROJECTION_ENABLED")
    return defects


def unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """``object_pairs_hook`` that refuses a repeated name; plain ``json`` keeps the last one and says nothing."""
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            msg = f"Duplicate JSON key: {key}"
            raise ValueError(msg)
        found[key] = value
    return found


def _own_value_defects(own: Any) -> list[str]:
    """What one domain's entry holds that is not one of the closed list's names with a plain true or false."""
    if not isinstance(own, dict) or not own:
        return ["expected a non-empty object of settings"]
    defects: list[str] = []
    for name, setting in own.items():
        if name not in DOMAIN_SCOPED_SETTINGS:
            defects.append(f"{name!r} cannot be set per domain")
        elif not isinstance(setting, bool):
            defects.append(f"{name} must be true or false, got {setting!r}")
    return defects


def checked_domain_setting_overrides(value: Any) -> dict[str, dict[str, bool]]:
    """``value`` as the override map, or ``ValueError`` naming everything in it that is not allowed.

    Strict: only the closed list's names, spelled as the deployment contract spells them, and only JSON
    ``true`` / ``false`` (``"true"`` and ``1`` are refused). Text is the setting as the environment holds it:
    JSON in which no domain and no setting of a domain is named twice.
    """
    if isinstance(value, str):
        value = json.loads(value, object_pairs_hook=unique_json_object)
    if not isinstance(value, dict):
        msg = "domain_setting_overrides must be a JSON object of domain id to settings"
        raise ValueError(msg)
    defects: list[str] = []
    for domain_id, own in value.items():
        if not isinstance(domain_id, str) or not domain_id or domain_id != domain_id.strip():
            defects.append(f"domain id {domain_id!r} is blank or padded")
        defects.extend(f"{domain_id}: {defect}" for defect in _own_value_defects(own))
    if defects:
        msg = f"domain_setting_overrides: {'; '.join(defects)} (allowed: {', '.join(DOMAIN_SCOPED_SETTINGS)})"
        raise ValueError(msg)
    return {domain_id: dict(own) for domain_id, own in value.items()}
