"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [auth]
tags: [auth, capability, sel4, wave3]
owner: engine-team
status: active
--- /L9_META ---

Capability-based access control for CEG (Wave 3, seL4-inspired).

Implements:
- W3-02: Domain-spec capability model with derivation trees
- W3-03: Action-level permission mapping
- W3-04: Capability delegation/revocation with audit trail

seL4 Analogue
--------------
Every action requires an explicit, unforgeable capability token. Capabilities
form a derivation tree where children cannot exceed parent rights (monotonicity
invariant). Revocation is recursive — revoking a parent invalidates all
descendants (CNode_Revoke).
"""

from __future__ import annotations

import hashlib
import logging
import math
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from engine.config.settings import settings

logger = logging.getLogger(__name__)

# Capability action strings (constants avoid duplicated literals).
PERM_MATCH_READ = "match:read"
PERM_SYNC_WRITE = "sync:write"
PERM_ADMIN_WRITE = "admin:write"
PERM_SCORE_READ = "score:read"
PERM_SUBGRAPH_READ = "subgraph:read"
# GR-1: read capabilities that need an explicit grant. They are never the public-read default that
# applies when a pack declares no capabilities, or no entry for the action.
EXPLICIT_GRANT_READS: frozenset[str] = frozenset({PERM_SUBGRAPH_READ})


def _is_read_capability(capability: str) -> bool:
    """Return whether an unconfigured capability is an approved public read."""
    return capability.endswith(":read") and capability not in EXPLICIT_GRANT_READS


# ── W3-03: Action-Level Permission Map ──────────────────────────
# Maps every engine action to a required capability string.
# Used by check_action_permission() to enforce at handler entry.

ACTION_PERMISSION_MAP: dict[str, str] = {
    "match": PERM_MATCH_READ,
    "sync": PERM_SYNC_WRITE,
    "enrich": PERM_SYNC_WRITE,
    "outcomes": PERM_SYNC_WRITE,
    "admin": PERM_ADMIN_WRITE,
    "kge_search": "admin:kge",
    "calibration_run": PERM_ADMIN_WRITE,
    "score_feedback": PERM_ADMIN_WRITE,
    "apply_weight_proposal": PERM_ADMIN_WRITE,
    "resolve": PERM_SYNC_WRITE,
    "health": PERM_MATCH_READ,
    "healthcheck": PERM_MATCH_READ,
    "score": PERM_SCORE_READ,
    "subgraph": PERM_SUBGRAPH_READ,
}

# All known capability action strings
ALL_CAPABILITY_ACTIONS: frozenset[str] = frozenset(ACTION_PERMISSION_MAP.values())


# ── Data Classes ────────────────────────────────────────────────


@dataclass
class Capability:
    """An unforgeable, typed authority token (seL4 CTE analogue).

    Attributes
    ----------
    tenant_id : str
        The tenant this capability belongs to.
    domain_id : str
        The domain scope (``"*"`` = all domains).
    allowed_actions : frozenset[str]
        Set of permitted capability action strings.
    capability_id : str
        Unique, randomly-generated identifier.
    granted_by : str
        ``capability_id`` of the parent (or ``"ROOT"``).
    granted_at : float
        Unix timestamp when created.
    expires_at : float
        Unix timestamp after which expired (0 = never).
    proof_hash : str
        Integrity hash over immutable fields.
    revoked : bool
        Whether explicitly revoked.
    """

    tenant_id: str
    domain_id: str
    allowed_actions: frozenset[str]
    capability_id: str = field(default_factory=lambda: secrets.token_hex(16))
    granted_by: str = "ROOT"
    granted_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    proof_hash: str = field(default="", init=False)
    revoked: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        # Defensive: callers may pass a mutable `set` at runtime despite the
        # `frozenset[str]` type hint (Python does not enforce annotations).
        if isinstance(self.allowed_actions, set):  # type: ignore[unreachable]
            object.__setattr__(self, "allowed_actions", frozenset(self.allowed_actions))  # type: ignore[unreachable]
        self.proof_hash = self._compute_proof_hash()

    def _compute_proof_hash(self) -> str:
        """Deterministic integrity hash over immutable fields.

        With ``capability_record_binding_enabled`` the input includes
        ``expires_at``, so an in-place expiry edit fails integrity (RU-090).
        """
        payload = (
            f"{self.capability_id}:{self.tenant_id}:{self.domain_id}:"
            f"{sorted(self.allowed_actions)}:{self.granted_by}:{self.granted_at}"
        )
        if settings.capability_record_binding_enabled:
            payload = f"{payload}:{self.expires_at}"
        return hashlib.sha256(payload.encode()).hexdigest()

    def is_valid_hash(self) -> bool:
        return self.proof_hash == self._compute_proof_hash()

    def is_expired(self) -> bool:
        if math.isclose(self.expires_at, 0.0, abs_tol=1e-9):
            return False
        return time.time() > self.expires_at

    def is_active(self) -> bool:
        return not self.revoked and not self.is_expired() and self.is_valid_hash()

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "tenant_id": self.tenant_id,
            "domain_id": self.domain_id,
            "allowed_actions": sorted(self.allowed_actions),
            "granted_by": self.granted_by,
            "granted_at": self.granted_at,
            "expires_at": self.expires_at,
            "proof_hash": self.proof_hash,
            "revoked": self.revoked,
            "is_active": self.is_active(),
        }


@dataclass
class CapabilityDerivation:
    """Records a parent → child derivation event (seL4 CDT node)."""

    parent_capability: Capability
    child_capability: Capability
    scope_restriction: dict[str, Any]
    derivation_time: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "parent_capability_id": self.parent_capability.capability_id,
            "child_capability_id": self.child_capability.capability_id,
            "scope_restriction": self.scope_restriction,
            "derivation_time": self.derivation_time,
        }


# ── CapabilityValidator ─────────────────────────────────────────


class CapabilityValidator:
    """Validates, derives, and revokes capabilities.

    Maintains an in-process registry of all issued capabilities and their
    derivation trees. Enforces the seL4 monotonicity invariant on derivation
    and recursive revocation on CNode_Revoke.
    """

    def __init__(self) -> None:
        self._registry: dict[str, Capability] = {}
        self._derivations: dict[str, CapabilityDerivation] = {}

    def register(self, capability: Capability) -> None:
        """Register a capability (e.g. root capabilities from config)."""
        self._registry[capability.capability_id] = capability

    def validate_action(self, capability: Capability, action: str, tenant: str) -> bool:
        """Return True if capability authorises ``action`` for ``tenant``.

        Checks: registered, integrity, active, tenant match, action allowed.

        With ``capability_record_binding_enabled`` the presented object must
        equal the registered record field for field (proof_hash included), and
        activity, tenant and actions are read from that registered record, so
        a forged object reusing a registered id, or an unexpired copy of an
        expired record, does not validate (RU-090).
        """
        # Defensive: fail closed if a caller passes the wrong runtime type
        # despite the `Capability` type hint (Python does not enforce it).
        if not isinstance(capability, Capability):
            return False  # type: ignore[unreachable]
        if settings.capability_record_binding_enabled:
            record = self._registry.get(capability.capability_id)
            if record is None or record != capability:
                return False
            if not record.is_active():
                return False
            if record.tenant_id not in (tenant, "*"):
                return False
            return action in record.allowed_actions
        if not capability.is_valid_hash():
            return False
        if not capability.is_active():
            return False
        if capability.tenant_id not in (tenant, "*"):
            return False
        if action not in capability.allowed_actions:
            return False
        registered = self._registry.get(capability.capability_id)
        return not (registered is None or registered.revoked)

    def derive_capability(
        self,
        parent: Capability,
        scope_restriction: dict[str, Any],
        expires_in_seconds: float = 0.0,
        target_tenant: str | None = None,
    ) -> Capability:
        """Derive a more-restricted child capability (seL4 CNode_Mint).

        Enforces monotonicity: child rights ⊆ parent rights. Callers that
        delegate to another tenant provide ``target_tenant`` before the child
        is registered, so its recorded identity and proof hash agree.
        """
        if not parent.is_active():
            msg = f"Cannot derive from inactive capability {parent.capability_id!r}"
            raise PermissionError(msg)

        # Monotonicity: domain
        child_domain = scope_restriction.get("domain_id", parent.domain_id)
        if parent.domain_id not in ("*", child_domain):
            msg = (
                f"Monotonicity violation: parent domain '{parent.domain_id}' "
                f"cannot derive child domain '{child_domain}'"
            )
            raise PermissionError(msg)

        # Monotonicity: actions
        child_actions_raw = scope_restriction.get("allowed_actions", parent.allowed_actions)
        child_actions = (
            frozenset(child_actions_raw) if not isinstance(child_actions_raw, frozenset) else child_actions_raw
        )
        excess = child_actions - parent.allowed_actions
        if excess:
            msg = f"Monotonicity violation: child requests actions {excess} not in parent {parent.capability_id!r}"
            raise PermissionError(msg)

        # Expiry: child cannot outlive parent
        child_expires = time.time() + expires_in_seconds if expires_in_seconds > 0 else 0.0
        if parent.expires_at > 0 and (child_expires == 0 or child_expires > parent.expires_at):
            child_expires = parent.expires_at

        child = Capability(
            tenant_id=target_tenant or parent.tenant_id,
            domain_id=child_domain,
            allowed_actions=child_actions,
            granted_by=parent.capability_id,
            expires_at=child_expires,
        )

        derivation = CapabilityDerivation(
            parent_capability=parent,
            child_capability=child,
            scope_restriction=scope_restriction,
        )

        self._registry[child.capability_id] = child
        self._derivations[child.capability_id] = derivation
        return child

    def revoke_capability(self, capability_id: str) -> bool:
        """Revoke a capability and all descendants (seL4 CNode_Revoke)."""
        cap = self._registry.get(capability_id)
        if cap is None:
            return False

        cap.revoked = True

        children = [
            d.child_capability for d in self._derivations.values() if d.parent_capability.capability_id == capability_id
        ]
        for child in children:
            self.revoke_capability(child.capability_id)

        return True

    def check_derivation_chain(self, capability: Capability) -> list[Capability]:
        """Return full derivation chain from root to the given capability."""
        chain: list[Capability] = [capability]
        current = capability
        visited: set[str] = {capability.capability_id}

        while current.granted_by != "ROOT":
            parent = self._registry.get(current.granted_by)
            if parent is None:
                break
            if parent.capability_id in visited:
                break
            visited.add(parent.capability_id)
            chain.append(parent)
            current = parent

        chain.reverse()
        return chain

    def is_owned_by(self, capability_id: str, tenant: str) -> bool:
        """Whether ``tenant`` owns the registered capability or delegated it.

        CAP-TENANT-01: ownership is the capability's own tenant or the tenant of
        any ancestor in its registered derivation chain, so a delegator keeps the
        right to revoke what it granted. It is read only from registered records:
        a chain broken by an unregistered parent confers nothing beyond the links
        that remain, an unknown id is owned by no one, and a ``"*"`` capability
        (tenant-less) is owned by no tenant.
        """
        capability = self._registry.get(capability_id)
        if capability is None or not tenant or tenant == "*":
            return False
        return any(link.tenant_id == tenant for link in self.check_derivation_chain(capability))

    def audit_summary(self, tenant: str | None = None) -> dict[str, Any]:
        """Summary of registered capabilities for audit.

        With ``tenant`` (CAP-TENANT-01) only capabilities that tenant owns are
        counted, and a derivation counts when its parent or child is owned.
        """
        if tenant is None:
            capabilities = list(self._registry.values())
            derivations = len(self._derivations)
        else:
            capabilities = [c for c in self._registry.values() if self.is_owned_by(c.capability_id, tenant)]
            derivations = sum(
                1
                for d in self._derivations.values()
                if self.is_owned_by(d.parent_capability.capability_id, tenant)
                or self.is_owned_by(d.child_capability.capability_id, tenant)
            )
        return {
            "total_registered": len(capabilities),
            "active": sum(1 for c in capabilities if c.is_active()),
            "revoked": sum(1 for c in capabilities if c.revoked),
            "expired": sum(1 for c in capabilities if not c.revoked and c.is_expired()),
            "derivations": derivations,
        }


# ── CapabilitySet (compiled from domain spec) ──────────────────


class CapabilitySet:
    """Compiled capability set from a domain spec's ``capabilities`` section.

    Built at domain-spec load time by the loader, consulted at handler entry.
    """

    def __init__(self, capabilities: list[dict[str, Any]] | None = None) -> None:
        # Internal mapping: action → set of allowed tenant IDs (or {"*"})
        self._action_subjects: dict[str, set[str]] = {}
        for cap in capabilities or []:
            for action in cap.get("actions", []):
                subjects = self._action_subjects.setdefault(action, set())
                for subj in cap.get("allowed_subjects", []):
                    subjects.add(subj)

    def has_capability(self, tenant: str, action: str) -> bool:
        """Check if ``tenant`` holds the required capability for ``action``.

        Returns True if:
        - The action is an approved public read and has no explicit policy
        - The tenant is in the allowed subjects for the action
        - Wildcard ``"*"`` is in the allowed subjects

        Unconfigured or absent write capabilities are denied. This keeps public
        read compatibility while preventing a partial or empty domain policy
        from implicitly granting graph mutation authority.
        """
        subjects = self._action_subjects.get(action)
        if subjects is None:
            return _is_read_capability(action)
        return tenant in subjects or "*" in subjects

    def grants_explicitly(self, tenant: str, action: str) -> bool:
        """Whether ``tenant`` is named for ``action`` (SCORING-GATE-01 §1.3).

        Unlike ``has_capability`` this never defaults open: no capabilities, no
        entry for ``action`` and the ``"*"`` wildcard all deny.
        """
        return tenant in self._action_subjects.get(action, set())

    def to_dict(self) -> dict[str, Any]:
        return {action: sorted(subjects) for action, subjects in self._action_subjects.items()}


# ── W3-03: Action Permission Check ─────────────────────────────


def check_action_permission(tenant: str, action: str, capability_set: CapabilitySet | None) -> bool:
    """Check whether ``tenant`` is authorized for ``action`` via the capability set.

    Maps the engine action to a required capability string via ACTION_PERMISSION_MAP,
    then checks the domain-spec CapabilitySet.

    An absent capability set retains public reads only. Writes always need an
    explicit grant in the set supplied by the domain policy.
    """
    required = ACTION_PERMISSION_MAP.get(action)
    if required is None:
        # Unknown action — deny by default in strict mode
        return False
    if capability_set is None:
        return _is_read_capability(required)
    return capability_set.has_capability(tenant, required)


# ── Module-level singleton validator ────────────────────────────

_capability_validator: CapabilityValidator | None = None
_capability_validator_lock = threading.Lock()


def get_capability_validator() -> CapabilityValidator:
    """Return the module-level CapabilityValidator singleton."""
    global _capability_validator
    if _capability_validator is None:
        with _capability_validator_lock:
            if _capability_validator is None:  # Double-check under the lock
                _capability_validator = CapabilityValidator()
    return _capability_validator


def reset_capability_validator() -> None:
    """Reset the singleton (for testing)."""
    global _capability_validator
    with _capability_validator_lock:
        _capability_validator = None
