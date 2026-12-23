"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [traversal]
tags: [traversal, resolver, parameter-groups]
owner: engine-team
status: active
--- /L9_META ---

Resolves a pack's parameter groups for one match (ADR-115).

Each group turns one value of the request into a distance limit and a plateau, both bound as query
parameters in metres, and reports what it did. A limit that cannot be applied binds null, which the
georadius gate and the geodecay score read as "no limit", and the report never says ``applied``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from engine.config.schema import DomainSpec, GateType, NullBehavior, ParameterGroupSpec
from engine.config.tier_table import TierTableError, check_request, interpolate, is_number

METERS_PER_UNIT = {"meter": 1.0, "kilometer": 1000.0, "mile": 1609.344}

_NO_LIMIT = {
    "load_weight_absent": "no distance limit applied: the request carries no load weight",
    "origin_absent": "no distance limit applied: the request carries no usable coordinates for the load",
}


def resolve_parameter_groups(
    spec: DomainSpec, query: dict[str, Any], match_direction: str
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """``query`` with every group's parameters bound, and one report per group of this direction."""
    resolved = dict(query)
    reports: dict[str, dict[str, Any]] = {}
    for group in spec.parametergroups:
        limit = plateau = None
        if match_direction in group.matchdirections:
            _bind_origin(group, resolved)
            reports[group.name] = report = _report(group, resolved)
            if report["evaluated"][group.limitmember] is not None:
                scale = METERS_PER_UNIT[group.limitunit]
                limit = report["evaluated"][group.limitmember] * scale
                plateau = report["evaluated"][group.plateaumember] * scale
        resolved[group.limit_param()] = limit
        resolved[group.plateau_param()] = plateau
    return resolved, reports


def _bind_origin(group: ParameterGroupSpec, resolved: dict[str, Any]) -> None:
    """Take the origin from the group's fallback object when the request's own fields give no position."""
    fallback = resolved.get(group.originfallback) if group.originfallback else None
    if not isinstance(fallback, Mapping):
        return
    names = (group.originlat, group.originlon)
    values = [fallback.get(name) for name in names]
    if _is_position(*(resolved.get(name) for name in names)) or not _is_position(*values):
        return
    resolved.update(zip(names, values, strict=True))


def _is_position(lat: Any, lon: Any) -> bool:
    return is_number(lat) and is_number(lon) and abs(lat) <= 90 and abs(lon) <= 180


def _report(group: ParameterGroupSpec, query: Mapping[str, Any]) -> dict[str, Any]:
    """The published report (FEATURE_GATES "Parameter groups"), before the match has run."""
    key, limit, plateau = group.members()
    weight = query.get(group.keyparam)
    known = weight if is_number(weight) and weight > 0 else None
    located = _is_position(query.get(group.originlat), query.get(group.originlon))
    report: dict[str, Any] = {
        "schema": group.schemaid,
        "outcome": "refused",
        "applied_tiers": [],
        "evaluated": {key: known, limit: None, plateau: None},
        "load_weight_absent": known is None,
        "adjustments": [],
        "reason": None,
    }
    if known is None or not located:
        reason = "load_weight_absent" if known is None else "origin_absent"
        return {**report, "adjustments": [_NO_LIMIT[reason]], "reason": reason}

    tiers = [{**tier, plateau: tier.get(plateau, tier[limit])} for tier in group.tiers]
    if query.get(group.name) is None:
        report["outcome"] = "defaulted"
    else:
        try:
            tiers, report["adjustments"] = check_request(group, query[group.name])
            report["outcome"] = "clamped" if report["adjustments"] else "applied"
        except TierTableError as exc:
            report["reason"] = str(exc)
    max_distance, full_score = interpolate(group, tiers, known)
    report["applied_tiers"] = tiers
    report["evaluated"] = {key: known, limit: max_distance, plateau: full_score}
    return report


def note_unmeasured_candidates(
    spec: DomainSpec, reports: dict[str, dict[str, Any]], candidates: list[Any], match_direction: str
) -> None:
    """Say how many returned candidates have no coordinates, when a limit was applied to the others."""
    for gate in spec.gates:
        report = reports.get(gate.parametergroup or "")
        group = next((g for g in spec.parametergroups if g.name == gate.parametergroup), None)
        if gate.type != GateType.GEORADIUS or report is None or group is None:
            continue
        if report["evaluated"][group.limitmember] is None or gate.nullbehavior != NullBehavior.PASS:
            continue
        if gate.matchdirections and match_direction not in gate.matchdirections:
            continue
        nodes = [row["candidate"] for row in candidates if isinstance(row.get("candidate"), dict)]
        unmeasured = sum(
            node.get(gate.candidateprop) is None or node.get(gate.candidateprop_lon) is None for node in nodes
        )
        if unmeasured:
            verb = "has no coordinates and was" if unmeasured == 1 else "have no coordinates and were"
            report["adjustments"].append(
                f"{unmeasured} of {len(nodes)} returned candidates {verb} kept without a distance check"
            )
