"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [config, domain-spec, parameter-groups, tiers]
owner: engine-team
status: active
--- /L9_META ---

Tier tables of a parameter group (ADR-115): validation and interpolation.

A tier maps a key (for example a weight) to a limit and to a plateau, the part of the limit that
still scores full. Member names, bounds and default tiers are the pack's; this module holds no
product value. ``engine.config.schema`` checks a pack's own table with the functions a request's
table goes through.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from itertools import pairwise
from typing import TYPE_CHECKING, Any, TypeGuard

if TYPE_CHECKING:
    from engine.config.schema import ParameterGroupSpec

Tier = dict[str, int | float]


class TierTableError(ValueError):
    """A tier table is refused; the message is one published reason code (ADR-115)."""


def is_number(value: object) -> TypeGuard[int | float]:
    """A finite int or float; a bool is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def check_request(group: ParameterGroupSpec, request: object) -> tuple[list[Tier], list[dict[str, Any]]]:
    """The tiers of a request's ``{schema, tiers}``, clamped to the pack's bounds, and each change made."""
    if not isinstance(request, Mapping) or set(request) != {"schema", "tiers"} or request["schema"] != group.schemaid:
        raise TierTableError("schema_mismatch")
    return check_tiers(group, request["tiers"])


def check_tiers(group: ParameterGroupSpec, tiers: object) -> tuple[list[Tier], list[dict[str, Any]]]:
    """Check in the published order: count, members, types, clamp, then the three order rules."""
    if not isinstance(tiers, list) or not 1 <= len(tiers) <= group.maxtiers:
        raise TierTableError("tier_count")
    key, limit, plateau = group.members()
    for tier in tiers:
        if not isinstance(tier, Mapping) or not {key, limit} <= set(tier):
            raise TierTableError("member_missing")
        if not set(tier) <= {key, limit, plateau}:
            raise TierTableError("schema_mismatch")
        if not all(is_number(value) for value in tier.values()):
            raise TierTableError("member_invalid_type")
    applied: list[Tier] = []
    adjustments: list[dict[str, Any]] = []
    for index, tier in enumerate(tiers):
        clamped = {
            name: _clamp(group, name, tier[name], index, adjustments) for name in group.members() if name in tier
        }
        applied.append({key: clamped[key], limit: clamped[limit], plateau: clamped.get(plateau, clamped[limit])})
    pairs = list(pairwise(applied))
    if any(upper[key] <= lower[key] for lower, upper in pairs):
        raise TierTableError("load_not_increasing")
    if any(tier[plateau] > tier[limit] for tier in applied):
        raise TierTableError("full_score_exceeds_max")
    if any(upper[limit] < lower[limit] for lower, upper in pairs):
        raise TierTableError("max_miles_decreasing")
    return applied, adjustments


def _clamp(
    group: ParameterGroupSpec, name: str, value: int | float, index: int, adjustments: list[dict[str, Any]]
) -> int | float:
    bound = group.bounds[name]
    side = "min" if value < bound.min else "max" if value > bound.max else None
    if side is None:
        return value
    applied = bound.min if side == "min" else bound.max
    adjustments.append({"tier": index, "field": name, "requested": value, "applied": applied, "bound": side})
    return applied


def interpolate(group: ParameterGroupSpec, tiers: list[Tier], key_value: int | float) -> tuple[float, float]:
    """The limit and the plateau at ``key_value``: linear between two tiers, the end tier beyond either end."""
    key, limit, plateau = group.members()
    if key_value <= tiers[0][key]:
        return tiers[0][limit], tiers[0][plateau]
    for lower, upper in pairwise(tiers):
        if key_value < upper[key]:
            share = (key_value - lower[key]) / (upper[key] - lower[key])
            return (
                lower[limit] + share * (upper[limit] - lower[limit]),
                lower[plateau] + share * (upper[plateau] - lower[plateau]),
            )
        if key_value == upper[key]:
            return upper[limit], upper[plateau]
    return tiers[-1][limit], tiers[-1][plateau]
