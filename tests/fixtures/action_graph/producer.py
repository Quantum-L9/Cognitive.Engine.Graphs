"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, action-graph, synthetic, producer]
owner: engine-team
status: active
--- /L9_META ---

Synthetic candidate producer for the ``action-proof`` pack (AG-SLICE-1).

CTO-PACK §5: the producer owns how catalog entries become target-bound candidate
instances; CEG owns accepting their graph representation and evaluating it.
This module is that producer for the proof only. It is not engine code and not
a RevOps materializer.

Identity contract (declared through the sync owner's single ``idproperty``,
``action_id``): an instance id is a pure function of the action kind, the target
account, the context and the *material* parameters. Status fields
(``available``, ``terms_confirmed``) are not material: a status change updates
the same instance. Any material change yields a new id, so it can never
overwrite another instance's row through the endpoint's MERGE.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PACK_ROOT = Path(__file__).resolve().parent
DOMAIN_ID = "action-proof"
SPEC_PATH = PACK_ROOT / DOMAIN_ID / "spec.yaml"
DIRECTION = "prioritize_action"

# Parameters whose change makes a different proposal (CTO-PACK §5 "materially changed offer").
MATERIAL_PARAMETERS: tuple[str, ...] = ("delta_probability", "cost", "expected_downside", "requires_terms")
STATUS_FIELDS: tuple[str, ...] = ("available", "terms_confirmed")


def _canonical_number(value: Any) -> Any:
    """One spelling per number: ``50`` and ``50.0`` are the same proposal.

    Only an integral float is rewritten (to the exact int); ints are left exact, so
    integers beyond 2**53 stay distinct. ``-0.0`` and ``0.0`` both become ``0``: the
    same proposal. Booleans are ints in Python and are never rewritten.
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def material_digest(params: dict[str, Any]) -> str:
    """Canonical digest of the material parameters (missing keys are part of the identity)."""
    material = {name: _canonical_number(params.get(name)) for name in MATERIAL_PARAMETERS}
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"), allow_nan=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def action_id(kind: str, account_id: str, context_id: str, params: dict[str, Any]) -> str:
    """``<kind>|<account>|<context>|<material digest>``; readable prefix, collision-free suffix."""
    for part in (kind, account_id, context_id):
        if not part or "|" in part:
            msg = f"identity component {part!r} must be non-empty and must not contain '|'"
            raise ValueError(msg)
    return f"{kind}|{account_id}|{context_id}|{material_digest(params)}"


def action_row(kind: str, account_id: str, context_id: str, **fields: Any) -> dict[str, Any]:
    """One Action sync row. ``fields`` holds material parameters and status; ``None`` values are omitted."""
    unknown = set(fields) - set(MATERIAL_PARAMETERS) - set(STATUS_FIELDS)
    if unknown:
        msg = f"undeclared action fields: {sorted(unknown)}"
        raise ValueError(msg)
    row: dict[str, Any] = {
        "action_id": action_id(kind, account_id, context_id, fields),
        "action_kind": kind,
        "account_id": account_id,
        "context_id": context_id,
    }
    row.update({key: value for key, value in fields.items() if value is not None})
    return row


def offer(
    account_id: str,
    context_id: str,
    *,
    dp: float | None,
    cost: float | None,
    downside: float | None = 0.0,
    kind: str = "offer",
    available: bool | None = True,
    requires_terms: bool | None = False,
    terms_confirmed: bool | None = None,
) -> dict[str, Any]:
    """A candidate action; ``None`` omits the property (a missing operand or status)."""
    return action_row(
        kind,
        account_id,
        context_id,
        delta_probability=dp,
        cost=cost,
        expected_downside=downside,
        available=available,
        requires_terms=requires_terms,
        terms_confirmed=terms_confirmed,
    )


def abstain(account_id: str, context_id: str) -> dict[str, Any]:
    """The explicit, context-bound zero-incremental-value baseline (CTO-PACK §5)."""
    return action_row(
        "abstain",
        account_id,
        context_id,
        available=True,
        requires_terms=False,
        delta_probability=0.0,
        cost=0.0,
        expected_downside=0.0,
    )


def utility(dp: float, value: float, cost: float, downside: float) -> float:
    """Independent oracle for the illustrative U = dp * value - cost - downside."""
    return dp * value - cost - downside


def expected_score(u: float) -> float:
    """Independent oracle for the declared monotone map (1000 + U) / 2000."""
    return (1000.0 + u) / 2000.0
