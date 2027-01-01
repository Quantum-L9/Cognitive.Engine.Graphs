"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [chassis-bridge, handlers]
owner: engine-team
status: active
--- /L9_META ---

Action handlers for L9 chassis integration.
Handlers receive (tenant: str, payload: dict) and return dict.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import math
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, NamedTuple, cast

from neo4j.exceptions import ClientError, ConstraintError, DatabaseError

# T5-03: handlers.py is the sanctioned chassis bridge. Re-export chassis
# error types here so other engine modules can use them without importing
# chassis directly.
from chassis.errors import AuthorizationError, FeatureNotEnabled

# T5-03: handlers.py is the sanctioned chassis bridge. Re-export chassis
# error types here so other engine modules can use them without importing
# chassis directly.
from engine.auth.capabilities import (
    ACTION_PERMISSION_MAP,
    PERM_SCORE_READ,
    CapabilitySet,
    check_action_permission,
    get_capability_validator,
)
from engine.compliance.engine import ComplianceEngine
from engine.config.domain_settings import domain_setting
from engine.config.loader import DomainPackLoader, ServedRevision
from engine.config.schema import DomainSpec, SyncEndpointSpec, SyncStrategy
from engine.feedback.match_scoring_context import EVALUATION_ID_PATTERN, SPEC_DIGEST_PATTERN
from engine.gates.compiler import GateCompiler
from engine.gds.scheduler import GDSScheduler
from engine.graph.driver import ExpectedWriteOutcome, GraphDriver
from engine.health.evidence_gaps import (
    EvidenceGapPlan,
    build_evidence_gap_plan,
    query_evidence_gaps,
    row_evidence_gaps,
)
from engine.scoring.assembler import ScoringAssembler
from engine.scoring.evidence_priority import (
    EvidenceBinding,
    EvidenceUnavailableError,
    ScoreRequestError,
    blocked_result,
    parse_score_request,
    score_cohort,
)
from engine.scoring.graph_evidence import (
    GraphEvidenceBinding,
    approved_relevance_from_spec,
    declared_evidence_types,
)
from engine.state import get_state
from engine.sync.generator import (
    RELATIONSHIP_EVIDENCE_SCHEMA,
    RELATIONSHIP_WITHDRAWAL_ACK_SCHEMA,
    SyncGenerator,
    admit_versioned_relationship_rows,
    classify_versioned_row,
    locked_change_outcome,
    normalize_relationship_rows,
    observed_association_defects,
    ref_namespace_defects,
    relationship_change_lock_query,
    relationship_merge_query,
    relationship_precheck_query,
    relationship_uniqueness_constraint_query,
    relationship_versioned_merge_query,
    relationship_withdrawal_apply_query,
    resolve_relationship_declaration,
    stored_evidence,
)
from engine.traversal.assembler import TraversalAssembler
from engine.traversal.parameter_groups import note_unmeasured_candidates, resolve_parameter_groups
from engine.traversal.resolver import ParameterResolutionError, ParameterResolver
from engine.utils import fact_status as facts
from engine.utils.security import sanitize_label, tenant_id_defect
from engine.utils.withdrawn_edges import WITHDRAWN_REL, live_edge, live_path, withdrawn_edges_excluded

__all_chassis_reexports__ = ["FeatureNotEnabled"]

logger = logging.getLogger(__name__)

_CAPABILITY_AUTH_BYPASS_ENVS = frozenset({"dev", "local", "test"})


class EngineError(Exception):
    """Base engine error with structured context."""

    def __init__(self, message: str, *, action: str, tenant: str, detail: str | None = None) -> None:
        self.action = action
        self.tenant = tenant
        self.detail = detail
        super().__init__(message)


class ValidationError(EngineError):
    """Payload validation failure."""


class ObservedAssociationRejectedError(ValidationError):
    """D-9: an observed row claims a provider association CEG's own tenant spec does not declare.

    Its own class because a failure packet carries the error class name, not the
    message: the producer reads the name as "my spec mirror has drifted from CEG".
    """


class SyncRowRejectedError(ValidationError):
    """A node sync batch does not conform to the types the tenant spec declares.

    Raised before compliance logging or any Cypher, so nothing is written. The
    message lists every defect as ``row <i> <field>: expected <declared>, got
    <actual>``; ``defects`` carries the same list. Its own class so a producer
    can tell "my rows disagree with CEG's copy of the spec" from other
    validation failures by name.

    FROZEN NAME: the SDK failure packet carries this class name as
    ``payload["error"]``, and a consumer tells this refusal from any other
    failure by comparing that name for equality (the same rows are refused
    again until the rows, the spec or the sync flags change). Renaming it,
    aliasing it, subclassing it, or giving it a ``problem`` attribute (which
    would replace the class name in the failure packet) is a wire-contract
    change.
    """

    def __init__(self, defects: list[str], *, action: str, tenant: str) -> None:
        self.defects = list(defects)
        message = f"Sync refused, nothing written: {len(self.defects)} defect(s): {'; '.join(self.defects)}"
        super().__init__(message, action=action, tenant=tenant)


class TwoWriterContractNotLiveError(ValidationError):
    """A node sync batch carries enriched provenance while the two-writer contract is not live.

    Raised by ``handle_sync`` when ``sync_provenance_precedence_enabled`` is off
    and ``sync_unlive_contract_refusal_enabled`` is on (operator decision M16):
    without precedence an enriched value would overwrite an observed one, so the
    whole batch is refused before anything is recorded or written. The message is
    ``Sync refused, nothing written: two_writer_contract_not_live: row <i>
    carries enriched provenance (<where>)`` and names only the row index and the
    marker path, never a value.

    FROZEN NAME: the SDK failure packet carries this class name as
    ``payload["error"]``, and EIE's retry carve-out matches it by name (a
    refused intent is otherwise retried 8 times). Renaming it, aliasing it,
    subclassing it, or giving it a ``problem`` attribute (which would replace the
    class name in the failure packet) is a contract change with EIE.
    """

    reason = "two_writer_contract_not_live"

    def __init__(self, row: int, where: str, *, action: str, tenant: str) -> None:
        self.row = row
        self.where = where
        message = f"Sync refused, nothing written: {self.reason}: row {row} carries enriched provenance ({where})"
        super().__init__(message, action=action, tenant=tenant)


class _AccessRefusedError(ValidationError):
    """A refusal the same request meets again until the operator changes this node or the pack.

    ``problem`` is what the SDK copies into the failure packet: the class name as
    ``payload["error"]`` and a caller-safe sentence as ``payload["message"]``. The
    sentence names the action and what is missing, never a tenant or the allowlist;
    the exception text names the tenant and stays in this node.

    FROZEN NAMES: a consumer compares ``payload["error"]`` with the names of the two
    subclasses for equality and does not send the request again. Renaming, aliasing
    or subclassing them is a wire-contract change.
    """

    def __init__(self, message: str, *, reason: str, action: str, tenant: str) -> None:
        self.problem = {"code": type(self).__name__, "message": f"Action '{action}' refused: {reason}"}
        super().__init__(message, action=action, tenant=tenant)


class TenantNotAllowedError(_AccessRefusedError):
    """This node does not serve the requesting tenant (TENANT_ALLOWLIST)."""


class CapabilityNotGrantedError(_AccessRefusedError):
    """The requesting tenant holds no grant for the capability the action needs."""


class ExecutionError(EngineError):
    """Neo4j or runtime execution failure."""


class OutcomeEvaluationMismatchError(ValidationError):
    """OUTCOME-BIND: an outcome names a ``spec_digest`` that is not the tenant's served revision.

    Its own class so a failure packet names the cause: the evaluation the outcome cites
    was made under another spec revision. Nothing is written.
    """


class OutcomeVocabularyUndeclaredError(ValidationError):
    """An outcome write or read on a domain that declares no ``feedbackloop.outcome_node_label``.

    Its own class so a failure packet names the cause: the pack must declare its
    outcome node label (Stage 2 follow-up, ``outcome_vocabulary_required_enabled``).
    Not a ``ValueError``, so no outcome path swallows it as a malformed item.
    """


def _outcome_label(domain_spec: DomainSpec, tenant: str, action: str, operation: str) -> str:
    """The domain's sanitized outcome node label, or OutcomeVocabularyUndeclaredError."""
    from engine.config.outcome_vocabulary import OutcomeNodeLabelUndeclaredError, outcome_node_label

    try:
        return sanitize_label(outcome_node_label(domain_spec, operation))
    except OutcomeNodeLabelUndeclaredError as exc:
        raise OutcomeVocabularyUndeclaredError(str(exc), action=action, tenant=tenant) from exc


def init_dependencies(
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
    db_pool: Any | None = None,
) -> None:
    """Called by chassis/boot at startup to inject dependencies into EngineState.

    W4-01: Populates the EngineState singleton rather than module-level globals.
    W4-04: db_pool is an optional asyncpg pool used by ComplianceEngine for
    audit-flush persistence. None = compliance audit flush no-ops (soft dependency).
    """
    state = get_state()
    state._graph_driver = graph_driver
    state._domain_loader = domain_loader
    state._db_pool = db_pool
    import os

    allowlist_raw = os.getenv("TENANT_ALLOWLIST", "")
    if allowlist_raw.strip():
        state._tenant_allowlist = {t.strip() for t in allowlist_raw.split(",") if t.strip()}
        logger.info("Tenant allowlist configured: %s", state._tenant_allowlist)
    else:
        state._tenant_allowlist = None
        if _allowlist_fails_closed():
            # CEG-AUTH-01: in production an absent allowlist denies every tenant
            # (see _validate_tenant_access) rather than admitting every tenant.
            logger.error(
                "No TENANT_ALLOWLIST configured and L9_ENV=prod — every tenant request will be rejected "
                "until TENANT_ALLOWLIST is set"
            )
        else:
            logger.warning("No TENANT_ALLOWLIST configured — all tenants accessible")
    state._initialized = True


def _is_production() -> bool:
    """True when the engine runs with ``L9_ENV=prod``.

    Compares ``l9_env`` directly rather than reading ``settings.is_production``
    so a test that patches ``settings`` with a MagicMock does not read a truthy
    attribute as "production".
    """
    from engine.config.settings import settings as _env_settings

    return _env_settings.l9_env == "prod"


def _allowlist_fails_closed() -> bool:
    """True when an unset TENANT_ALLOWLIST must deny every tenant (CEG-AUTH-01).

    Production only, and only while ``tenant_allowlist_required_in_prod`` is on.
    The flag is compared with ``is False`` so a MagicMock-patched ``settings``
    keeps the fail-closed default.
    """
    from engine.config.settings import settings as _env_settings

    return _is_production() and _env_settings.tenant_allowlist_required_in_prod is not False


def _validate_tenant_access(tenant: str, action: str) -> None:
    """Reject requests for unauthorized tenants.

    The enforced control is ``TENANT_ALLOWLIST`` (resolved into EngineState at
    ``init_dependencies``). An unset allowlist admits every tenant outside
    production and denies every tenant in production (CEG-AUTH-01): an
    operator who forgot the allowlist on a prod deployment gets refusals and a
    log line naming the fix, not an open multi-tenant engine.

    CEG-AUTH-01 also removed a JWT ``allowed_tenants`` branch from here. The
    chassis auth middleware (``chassis/auth/auth.py``) decodes that claim onto
    ``request.state`` and defers the check "to the handler layer", but no
    caller ever forwarded the claim into the engine — the branch was
    unreachable, and keeping it documented an enforcement that did not exist.
    """
    state = get_state()
    allowlist = state.tenant_allowlist
    if allowlist is None:
        if _allowlist_fails_closed():
            raise TenantNotAllowedError(
                f"Tenant '{tenant}' rejected: TENANT_ALLOWLIST is not configured and L9_ENV=prod "
                "fails closed (CEG-AUTH-01)",
                reason="this node has no tenant allowlist configured",
                action=action,
                tenant=tenant,
            )
        return
    if tenant not in allowlist:
        raise TenantNotAllowedError(
            f"Tenant '{tenant}' not in authorized allowlist",
            reason="the requesting tenant is not on this node's tenant allowlist",
            action=action,
            tenant=tenant,
        )


def _require_deps() -> tuple[GraphDriver, DomainPackLoader]:
    state = get_state()
    if not state.is_initialized:
        msg = "Dependencies not initialized. Call init_dependencies() first."
        raise RuntimeError(msg)
    return state.graph_driver, state.domain_loader


def _get_compliance_engine(domain_spec: DomainSpec) -> ComplianceEngine:
    """W4-04: Get-or-create ComplianceEngine from the singleton pool.

    Stores one ComplianceEngine per domain_id in EngineState.compliance_engines.
    Avoids per-request instantiation overhead.
    """
    state = get_state()
    domain_id = domain_spec.domain.id
    if domain_id not in state.compliance_engines:
        state.compliance_engines[domain_id] = ComplianceEngine(domain_spec, db_pool=state.db_pool)
    return state.compliance_engines[domain_id]


def _build_capability_set(domain_spec: DomainSpec) -> CapabilitySet | None:
    """Build a CapabilitySet from domain spec capabilities (W3-02).

    Returns None if no capabilities are defined in the spec.
    """
    if not domain_spec.capabilities:
        return None
    caps = [{"actions": c.actions, "allowed_subjects": c.allowed_subjects} for c in domain_spec.capabilities]
    return CapabilitySet(caps)


def _enforce_capability(tenant: str, action: str, domain_spec: DomainSpec) -> None:
    """W3-02/W3-03: Check capability-based access control.

    Production and other deployed environments require explicit grants for
    writes. Development, local, and test environments retain the established
    compatibility bypass; production and staging never fall back.
    """
    from engine.config.settings import settings as _cap_settings

    if not _cap_settings.capability_auth_enabled:
        if _cap_settings.l9_env not in _CAPABILITY_AUTH_BYPASS_ENVS:
            raise CapabilityNotGrantedError(
                "CAPABILITY_AUTH_ENABLED=False is permitted only in dev, local, or test environments",
                reason="capability checks are switched off on this node, so nothing is granted",
                action=action,
                tenant=tenant,
            )
        return

    if _cap_settings.l9_env in _CAPABILITY_AUTH_BYPASS_ENVS:
        return

    cap_set = _build_capability_set(domain_spec)
    required = ACTION_PERMISSION_MAP.get(action)
    if not check_action_permission(tenant, action, cap_set):
        required = required or action
        raise CapabilityNotGrantedError(
            f"Tenant '{tenant}' lacks capability '{required}' for action '{action}'",
            reason=f"the tenant's domain pack does not grant it '{required}'",
            action=action,
            tenant=tenant,
        )


def _discover_weights_n_samples(payload: dict[str, Any], tenant: str, cfg: Any) -> int:
    """NUM-N0: the admin ``discover_weights`` sample count, bounded under the flag.

    Off (``pareto_n_samples_bounds_enabled`` false) restores the legacy
    ``int(payload.get("n_samples", 50))``. On, the default is
    ``pareto_n_samples`` and the value must be an integer (not a bool) in
    ``[1, pareto_n_samples_max]``.
    """
    if not cfg.pareto_n_samples_bounds_enabled:
        return int(payload.get("n_samples", 50))
    raw = payload.get("n_samples", cfg.pareto_n_samples)
    ceiling = int(cfg.pareto_n_samples_max)
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= ceiling:
        msg = f"n_samples must be an integer in [1, {ceiling}]"
        raise ValidationError(msg, action="admin", tenant=tenant)
    return raw


def _require_key(payload: dict[str, Any], key: str, action: str, tenant: str) -> Any:
    """Extract required key with structured error."""
    if key not in payload:
        raise ValidationError(
            f"Missing required field '{key}' in {action} payload",
            action=action,
            tenant=tenant,
        )
    return payload[key]


_FEEDBACK_DISABLED_MESSAGE = (
    "Feedback loop is disabled. It runs only with FEEDBACK_ENABLED=True and "
    "feedbackloop.enabled: true in the domain pack."
)


def _feedback_effective(domain_spec: DomainSpec) -> bool:
    """FEEDBACK-01: the one feedback predicate.

    The outcome feedback loop runs only when the operator enables it globally
    (``FEEDBACK_ENABLED``) AND the domain pack opts in (``feedbackloop.enabled``).
    Every feedback site reads this predicate — learned-weight loading on match,
    the outcome sync type, the admin ``score_feedback`` / ``apply_weight_proposal``
    subactions and outcome propagation — so one policy has one gate. Before this
    the sites split between the two flags, and a domain with ``feedbackloop``
    off still propagated outcomes while a domain with it on could not sync them.
    """
    # Imported at call time: tests patch ``engine.config.settings.settings``.
    from engine.config.settings import settings as _feedback_settings

    return bool(_feedback_settings.feedback_enabled) and bool(domain_spec.feedbackloop.enabled)


# Allowed Cypher function patterns for enrich action (whitelist approach)
_SAFE_CYPHER_FUNCTIONS = frozenset(
    [
        "coalesce(",
        "toInteger(",
        "toFloat(",
        "toString(",
        "size(",
        "length(",
        "trim(",
        "toLower(",
        "toUpper(",
        "abs(",
        "round(",
        "ceil(",
        "floor(",
        "sqrt(",
        "log(",
        "exp(",
        "datetime(",
        "date(",
        "time(",
        "duration(",
        "point(",
        "distance(",
    ]
)

# Dangerous Cypher keywords that must be blocked
_DANGEROUS_PATTERNS = (
    "detach",  # must be before "delete" — DETACH DELETE reports detach
    "call",
    "create",
    "merge",
    "delete",
    "remove",
    "set",
    "match",
    "return",
    "with",
    "unwind",
    "foreach",
    "load",
    "using",
    "optional",
    "union",
    "apoc",
    "gds",
    "dbms",
    "db.",
    "//",
    "/*",
    "$$",
    "${",
)

# Valid property name pattern (alphanumeric + underscore, must start with letter/underscore)
_PROPERTY_NAME_RE = re.compile(r"^[a-zA-Z_]\w*$")

# Direct property access: n.<identifier> preceded by start-of-string or an operator/whitespace.
# Intentionally does NOT match n.<identifier> preceded by '(' to block substring(n.prop,...) bypass.
# Also matches Cypher parameter references ($param_name).
_DIRECT_PROPERTY_RE = re.compile(r"(?:^|[\s+\-*/])n\.[a-zA-Z_]\w*|\$[a-zA-Z_]\w*")


def _check_dangerous_patterns(expr_stripped: str, expr_lower: str) -> None:
    """Raise ValidationError if expression contains any dangerous pattern."""
    for pattern in _DANGEROUS_PATTERNS:
        if pattern in ("//", "/*", "$$", "${", "db."):
            if pattern in expr_lower:
                raise ValidationError(
                    f"Forbidden pattern '{pattern}' in expression",
                    action="enrich",
                    tenant="unknown",
                )
        else:
            keyword_re = re.compile(rf"\b{re.escape(pattern)}\b", re.IGNORECASE)
            if keyword_re.search(expr_stripped):
                raise ValidationError(
                    f"Forbidden keyword '{pattern}' in expression",
                    action="enrich",
                    tenant="unknown",
                )


def _try_safe_literal(expr_stripped: str, expr_lower: str) -> str | None:
    """
    Return expr_stripped if it is a safe literal (bool, null, number, quoted string).
    Return None if it is not a simple literal.
    Raise ValidationError if it looks like a quoted string but contains injections.
    """
    if expr_lower in ("true", "false", "null"):
        return expr_stripped
    try:
        float(expr_stripped)
    except ValueError:
        pass
    else:
        return expr_stripped
    # Single or double quoted string literal
    for quote in ("'", '"'):
        if expr_stripped.startswith(quote) and expr_stripped.endswith(quote) and expr_stripped.count(quote) == 2:
            inner = expr_stripped[1:-1]
            if "'" in inner or '"' in inner or "\\" in inner:
                raise ValidationError(
                    "String literals cannot contain quotes or escapes",
                    action="enrich",
                    tenant="unknown",
                )
            return expr_stripped
    return None


def _validate_property_refs_and_chars(expr_stripped: str) -> None:
    """Validate property names and allowed characters in the expression."""
    property_refs = re.findall(r"n\.([a-zA-Z_]\w*)", expr_stripped)
    for prop in property_refs:
        if not _PROPERTY_NAME_RE.match(prop):
            raise ValidationError(
                f"Invalid property name '{prop}' in expression",
                action="enrich",
                tenant="unknown",
            )
    allowed_operators = {"+", "-", "*", "/", "%", "(", ")", ",", ".", " ", "$"}
    allowed_chars = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    allowed_chars.update(allowed_operators)
    for char in expr_stripped:
        if char not in allowed_chars:
            raise ValidationError(
                f"Disallowed character '{char}' in expression",
                action="enrich",
                tenant="unknown",
            )


def _sanitize_expression(expr: str) -> str:
    """
    Sanitize Cypher expression for enrich action.
    Uses strict whitelist approach: only allow known-safe patterns.
    Raises ValidationError if expression contains potentially dangerous patterns.
    """
    expr_stripped = expr.strip()
    expr_lower = expr_stripped.lower()

    # Fast-path: safe literals bypass the dangerous-pattern check entirely.
    safe_literal = _try_safe_literal(expr_stripped, expr_lower)
    if safe_literal is not None:
        return safe_literal

    _check_dangerous_patterns(expr_stripped, expr_lower)

    has_safe_function = any(
        expr_lower.startswith(f.lower()) or f" {f.lower()}" in expr_lower or f"({f.lower()}" in expr_lower
        for f in _SAFE_CYPHER_FUNCTIONS
    )
    # Only allow direct property references (n.<identifier>), not function calls that wrap
    # property access (e.g. substring(n.name, 0, 3) is rejected here).
    has_property_access = bool(_DIRECT_PROPERTY_RE.search(expr_stripped))

    if not has_safe_function and not has_property_access:
        raise ValidationError(
            f"Expression '{expr_stripped}' does not match allowed patterns",
            action="enrich",
            tenant="unknown",
        )

    _validate_property_refs_and_chars(expr_stripped)
    return expr_stripped


_WEIGHT_FLOOR = 0.0
_WEIGHT_CEILING = 1.0
_WEIGHT_SUM_TOLERANCE = 1e-9


def _strict_request_weight(key: str, val: Any, tenant: str) -> float:
    """SC-003: a request weight is a finite real number in [0, 1], nothing coerced.

    ``float()`` used to accept ``"0.5"`` and ``True``; ``nan`` compared false
    against both bounds and passed. Under ``match_request_weight_strict_enabled``
    a ``str``, ``bool``, ``None``, container, non-finite or out-of-range value is
    refused here.
    """
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        msg = f"Weight '{key}' is not a valid number (got {type(val).__name__})"
        raise ValidationError(msg, action="match", tenant=tenant)
    try:
        number = float(val)
    except OverflowError as exc:  # an int too large for a float is not a weight in [0, 1]
        msg = f"Weight '{key}' is not a finite number"
        raise ValidationError(msg, action="match", tenant=tenant) from exc
    if not math.isfinite(number):
        msg = f"Weight '{key}' is not a finite number"
        raise ValidationError(msg, action="match", tenant=tenant)
    if number < _WEIGHT_FLOOR or number > _WEIGHT_CEILING:
        msg = f"Weight '{key}' = {number} is outside allowed range [{_WEIGHT_FLOOR}, {_WEIGHT_CEILING}]"
        raise ValidationError(msg, action="match", tenant=tenant)
    return number


def _request_weights_mapping(raw: Any, tenant: str) -> dict[str, Any]:
    """SC-003: the request's ``weights`` as a mapping; absent / ``None`` is ``{}``."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        msg = f"weights must be a mapping of weight key to number, got {type(raw).__name__}"
        raise ValidationError(msg, action="match", tenant=tenant)
    return raw


def _parsed_request_weight(key: str, val: Any, tenant: str, *, strict: bool) -> float:
    """Parse one request weight; strict mode refuses coercion."""
    if strict:
        return _strict_request_weight(key, val, tenant)
    try:
        return float(val)
    except (TypeError, ValueError) as exc:
        msg = f"Weight '{key}' is not a valid number"
        raise ValidationError(msg, action="match", tenant=tenant) from exc


def _bounded_request_weight(key: str, val: Any, tenant: str, *, strict: bool) -> float:
    """Parse one request weight and refuse a value outside [floor, ceiling]."""
    weight = _parsed_request_weight(key, val, tenant, strict=strict)
    if weight < _WEIGHT_FLOOR or weight > _WEIGHT_CEILING:
        msg = f"Weight '{key}' = {weight} is outside allowed range [{_WEIGHT_FLOOR}, {_WEIGHT_CEILING}]"
        raise ValidationError(msg, action="match", tenant=tenant)
    return weight


def _summed_request_weights(source: dict[str, Any], tenant: str, *, strict: bool) -> float:
    """Sum the weights scoring will apply; non-finite values are refused."""
    weight_sum = 0.0
    for key, val in source.items():
        if strict:
            weight_sum += _strict_request_weight(key, val, tenant)
            continue
        number = _parsed_request_weight(key, val, tenant, strict=False)
        if not math.isfinite(number):
            msg = f"Weight '{key}' is not a finite number"
            raise ValidationError(msg, action="match", tenant=tenant)
        weight_sum += number
    return weight_sum


def _validate_match_weights(
    weights: dict[str, float],
    tenant: str,
    effective_weights: dict[str, Any] | None = None,
    known_weightkeys: set[str] | None = None,
) -> None:
    """W1-02: Validate user-supplied scoring weights.

    Each weight must be in [0, 1] and the total sum must be <= 1.0.

    RU-009 / CEG-COR-018: when ``effective_weights`` is given (the per-dimension
    weights the assembler will apply for the match direction: request override,
    else spec default) the ceiling is checked against their sum, not against the
    supplied keys alone; a key no active dimension declares
    (``known_weightkeys``) is rejected (R1a-DEC-06).
    """
    from engine.config.settings import settings as _weight_settings

    strict = bool(_weight_settings.match_request_weight_strict_enabled)
    for key, val in weights.items():
        _bounded_request_weight(key, val, tenant, strict=strict)

    if known_weightkeys is not None:
        unknown = sorted(set(weights) - known_weightkeys)
        if unknown:
            msg = f"Unknown weight key(s) {unknown}: no active scoring dimension declares them"
            raise ValidationError(msg, action="match", tenant=tenant)

    source = weights if effective_weights is None else effective_weights
    weight_sum = _summed_request_weights(source, tenant, strict=strict)
    if weight_sum > _WEIGHT_CEILING + _WEIGHT_SUM_TOLERANCE:
        msg = f"Weights sum to {weight_sum:.4f}, exceeding {_WEIGHT_CEILING}"
        raise ValidationError(msg, action="match", tenant=tenant)


_FALLBACK_CANDIDATE_ID_PROPERTY = "entity_id"


def _candidate_id_property(domain_spec: DomainSpec, label: str) -> str:
    """The property that identifies a candidate node, as the domain declares it.

    Stage 2 (P4): `handle_match` read a hardcoded `entity_id` off every
    candidate for Pareto ids and causal explanations — a PlasticOS convention
    no other pack is obliged to share. Resolution order: the sync endpoint's
    `idproperty` for this label (the key the engine itself MERGEs on), else the
    node's first `required` property, else `entity_id`.
    """
    from engine.config.settings import settings as _id_settings

    if not _id_settings.spec_declared_candidate_id:
        return _FALLBACK_CANDIDATE_ID_PROPERTY
    declared = _sync_idproperty_for_label(domain_spec, label)
    if declared is not None:
        return declared
    required = _first_required_property_for_label(domain_spec, label)
    if required is not None:
        return required
    return _FALLBACK_CANDIDATE_ID_PROPERTY


def _sync_idproperty_for_label(domain_spec: DomainSpec, label: str) -> str | None:
    """The sync endpoint ``idproperty`` for ``label``, or None."""
    if not domain_spec.sync:
        return None
    for endpoint in domain_spec.sync.endpoints:
        if endpoint.targetnode == label and endpoint.idproperty:
            return endpoint.idproperty
    return None


def _first_required_property_for_label(domain_spec: DomainSpec, label: str) -> str | None:
    """The first required ontology property of ``label``, or None."""
    for node in domain_spec.ontology.nodes:
        if node.label != label:
            continue
        for prop in node.properties:
            if prop.required:
                return prop.name
    return None


def _declared_candidate_identity(domain_spec: DomainSpec, label: str) -> str | None:
    """ND-TIE: the candidate identity the pack declares for ``label``, or None.

    The identity is the ``idproperty`` of the sync endpoint(s) whose
    ``targetnode`` is ``label`` (the key the engine MERGEs on). Exactly one
    distinct ``idproperty`` is the identity. None declared, or endpoints that
    disagree, resolve to None: the tie-break is then omitted, never guessed
    (no ``required``-property or ``entity_id`` fallback), and the pack is not
    refused. The existing resolvers (``engine.resolution.similarity`` /
    ``engine.causal.identity``) fall back silently and cannot report either case.
    """
    declared: list[str] = []
    if domain_spec.sync:
        for endpoint in domain_spec.sync.endpoints:
            if endpoint.targetnode == label and endpoint.idproperty and endpoint.idproperty not in declared:
                declared.append(endpoint.idproperty)
    return declared[0] if len(declared) == 1 else None


@functools.lru_cache(maxsize=256)
def _warn_unordered_ties(
    domain_id: str, domain_version: str, direction: str, label: str, declared: tuple[str, ...]
) -> None:
    """One warning per pack revision and direction: score ties are left unordered."""
    reason = "conflicting sync idproperty values " + ", ".join(declared) if declared else "no sync idproperty"
    logger.warning(
        "match %s@%s direction %s: candidate label %s has %s; score ties are unordered (ND-TIE)",
        domain_id,
        domain_version,
        direction,
        label,
        reason,
    )


def _unbound_param_name(base: str, taken: set[str]) -> str:
    """``base``, else ``base_1``, ``base_2`` ..., the first no other parameter already uses."""
    name = sanitize_label(base)
    suffix = 0
    while name in taken:
        suffix += 1
        name = sanitize_label(f"{base}_{suffix}")
    taken.add(name)
    return name


def _arbitration_constraint_cypher(
    domain_spec: DomainSpec,
    active_dimensions: list[str],
    reserved_params: set[str] | None = None,
    known_aliases: dict[str, str] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """ND-ARB (D4): ``decision_arbitration.constraints`` as Cypher, before the cut.

    Returns ``(hard_predicate, soft_factor, params)``:

    * ``hard_predicate`` — per hard constraint, ANDed; the caller attaches it
      as the scoring ``WITH``'s ``WHERE``. Under
      ``arbitration_unknown_fails_constraint_enabled`` (SCR-03, rule Q2) it is
      ``NOT (<dim> IS NULL OR isNaN(<dim>) OR <dim> < $t OR <raw unknown>)``:
      an unknown value fails. A null comparison is null and ``NaN < t`` is false
      in Cypher, so both are tested explicitly. ``<raw unknown>`` (CEG-A07,
      CEG-01/02, CEG-13) is ``NOT coalesce(<dim>__known, false)``: the
      knownness column the scoring compiler projects (``known_aliases``,
      ``ScoringAssembler.last_dimension_known_aliases``) while every operand,
      traversal aliases included, is still in scope. Arbitration reconstructs
      no operand predicate. The scoring WITH has already defaulted a missing
      source and the clamp maps null / NaN to 0.0, so only that column says
      whether the value is known. Without projected columns
      (``dimension_knownness_projection_enabled`` off) the alias alone decides.
      Off: ``NOT coalesce(<dim> < $t, false)``, where an unknown passes.
    * ``soft_factor`` — ``(CASE WHEN <fails> THEN $p ELSE 1.0 END)`` per soft
      constraint, multiplied, with ``<fails>`` the same test; the caller
      rescales ``score``.
    * ``params`` — thresholds and penalties, bound as parameters (C-9). A name
      in ``reserved_params`` (query, derived, gate and scoring parameters) is
      never reused, so an arbitration value cannot overwrite a request value.

    A constraint on a dimension that is not active for this direction has no
    alias in scope and no value, so it is not compiled (Python skipped it).
    Empty strings when arbitration is disabled or nothing applies.
    """
    arbitration = domain_spec.decision_arbitration
    if not arbitration.enabled or not arbitration.constraints:
        return "", "", {}
    active = set(active_dimensions)
    taken = set(reserved_params or ())
    from engine.config.settings import settings as _arb_settings

    unknown_fails = bool(_arb_settings.arbitration_unknown_fails_constraint_enabled)

    def fails(alias: str, threshold: str, dimension: str) -> str:
        if not unknown_fails:
            return f"coalesce({alias} < ${sanitize_label(threshold)}, false)"
        test = f"{alias} IS NULL OR isNaN({alias}) OR {alias} < ${sanitize_label(threshold)}"
        known = (known_aliases or {}).get(dimension)
        if known:
            test += f" OR NOT coalesce({sanitize_label(known)}, false)"
        return test

    hard: list[str] = []
    soft: list[str] = []
    params: dict[str, Any] = {}
    for constraint in arbitration.constraints:
        if constraint.dimension not in active:
            continue
        alias = sanitize_label(constraint.dimension)
        if constraint.hard:
            name = _unbound_param_name(f"arb_hard_threshold_{len(hard)}", taken)
            params[name] = float(constraint.threshold)
            test = fails(alias, name, constraint.dimension)
            hard.append(f"NOT ({test})" if unknown_fails else f"NOT {test}")
        else:
            index = len(soft)
            threshold = _unbound_param_name(f"arb_soft_threshold_{index}", taken)
            penalty = _unbound_param_name(f"arb_soft_penalty_{index}", taken)
            params[threshold] = float(constraint.threshold)
            params[penalty] = float(constraint.penalty)
            test = fails(alias, threshold, constraint.dimension)
            soft.append(f"(CASE WHEN {test} THEN ${sanitize_label(penalty)} ELSE 1.0 END)")
    return " AND ".join(hard), " * ".join(soft), params


def _namespaced_entity_ref(value: Any) -> str | None:
    """A stored ``namespace:id`` identity, or None.

    The pattern is the contract ``ENTITY_REF_PATTERN``. A bare id is not given
    a namespace, and a namespaced id is returned unchanged.
    """
    from engine.models.payloads import ENTITY_REF_PATTERN

    if not isinstance(value, str):
        return None
    text = value.strip()
    if re.fullmatch(ENTITY_REF_PATTERN, text) is None:
        return None
    return text


_SCORE_IDENTITY_ABS_TOL = 1e-12


def _finite_match_score(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _same_score(left: float, right: float) -> bool:
    """True when two scores are identical at the normalization tolerance."""
    return math.isclose(left, right, rel_tol=0.0, abs_tol=_SCORE_IDENTITY_ABS_TOL)


def _match_score_scale(score: float | None, *, normalized: bool) -> str:
    if score is not None and (normalized or 0.0 <= score <= 1.0):
        return "0_to_1"
    return "unnormalized_declared"


def _label_declares(domain_spec: DomainSpec, label: str, prop: str) -> bool:
    for node in domain_spec.ontology.nodes:
        if node.label == label and any(item.name == prop for item in node.properties):
            return True
    return False


def _capacity_evidence(
    domain_spec: DomainSpec,
    label: str,
    node: dict[str, Any],
    query: dict[str, Any],
) -> dict[str, float | None] | None:
    """Actual capacity, requested volume, and the shortfall when both are known.

    Unknown capacity stays unknown. A shortfall is the positive gap; it is not
    rewritten into a claim that the capacity covers the request.
    """
    if not _label_declares(domain_spec, label, "capacity_tons_month"):
        return None
    if not any(field.name == "volume_tons" for field in domain_spec.queryschema.fields):
        return None
    capacity = _finite_match_score(node.get("capacity_tons_month"))
    volume = _finite_match_score(query.get("volume_tons"))
    shortfall: float | None = None
    if capacity is not None and volume is not None:
        shortfall = volume - capacity if volume > capacity else 0.0
    return {"capacity_tons_month": capacity, "volume_tons": volume, "shortfall_tons": shortfall}


def _feature_evidence_sources(domain_spec: DomainSpec) -> dict[str, tuple[str, bool]]:
    """AG-04R GAP-2: ``{scoring dimension: (evidence property, evidence_required)}`` from the catalog."""
    sources: dict[str, tuple[str, bool]] = {}
    for entry in getattr(domain_spec, "feature_catalog", None) or []:
        prop = getattr(entry, "evidence_ref_property", None)
        dimension = getattr(entry, "scoring_dimension", None) or getattr(entry, "feature_id", None)
        if prop and dimension:
            sources[str(dimension)] = (str(prop), bool(getattr(entry, "evidence_required", True)))
    return sources


def _feature_evidence_required(domain_spec: DomainSpec) -> dict[str, bool]:
    """GR-EVREF B: ``{scoring dimension: evidence_required}`` for every catalog entry, with or without a property."""
    required: dict[str, bool] = {}
    for entry in getattr(domain_spec, "feature_catalog", None) or []:
        dimension = getattr(entry, "scoring_dimension", None) or getattr(entry, "feature_id", None)
        if dimension:
            required[str(dimension)] = bool(getattr(entry, "evidence_required", True))
    return required


def _evidence_path_branch(path: list[Any], prefix: str, params: dict[str, Any], *, domain_id: str) -> str:
    """GR-EVREF B: one declared evidence path as a ``MATCH`` from the candidate; binds its ``where`` values."""
    pattern = "(candidate)"
    conditions: list[str] = []
    for step_index, step in enumerate(path):
        hops = "" if (step.min_hops, step.max_hops) == (1, 1) else f"*{int(step.min_hops)}..{int(step.max_hops)}"
        target = f"(n{step_index}:{sanitize_label(step.to_label)})" if step.to_label else f"(n{step_index})"
        if step.direction == "out":
            pattern += f"-[:{sanitize_label(step.type)}{hops}]->{target}"
        else:
            pattern += f"<-[:{sanitize_label(step.type)}{hops}]-{target}"
        for key_index, (prop, value) in enumerate(sorted((step.where or {}).items())):
            param = f"{prefix}_s{step_index}_{key_index}"
            params[param] = value
            conditions.append(f"n{step_index}.{sanitize_label(prop)} = ${sanitize_label(param)}")
    if withdrawn_edges_excluded(domain_id):
        conditions.append(live_path("p"))  # WITHDRAWN-READERS: no ref from a path over a withdrawn edge
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    return f"WITH candidate MATCH p = {pattern}{where} UNWIND relationships(p) AS rel RETURN rel.evidence_ref AS ref"


def _dimension_evidence_query(
    domain_spec: DomainSpec,
    candidate_label: str,
    id_property: str,
    dimension_names: list[str],
) -> tuple[str, dict[str, Any]] | None:
    """GR-EVREF B: one Cypher reading, per returned candidate, each declaring dimension's edge evidence.

    For every active dimension that declares ``evidence_edges``, the ``evidence_ref`` of each edge on
    a declared path: one ``MATCH`` per path from the candidate, its steps in order, each step a
    declared edge type in its declared direction (``out`` leaves the node reached so far, ``in``
    arrives at it), repeated ``min_hops..max_hops`` times, ending on ``to_label`` with the step's
    ``where`` equalities, so a declaration mirrors the dimension's own paths and filters. The refs
    are deduplicated, ordered, kept only when they match ``$ev_pattern`` (bound by the caller to
    ``ENTITY_REF_PATTERN``), never rewritten, and capped at ``$ev_cap``; ``dropped`` counts the
    values that do not match. Edge types, labels and properties pass ``sanitize_label``; hop
    bounds are validated integers; every value is a parameter. None when no active dimension
    declares evidence edges. The caller binds ``$ev_ids``, ``$ev_pattern`` and ``$ev_cap``.
    """
    dims = {d.name: d for d in domain_spec.scoring.dimensions}
    entries: list[str] = []
    params: dict[str, Any] = {}
    valid = "coalesce(ref =~ $ev_pattern, false)"
    for name in dimension_names:
        dim = dims.get(name)
        declared = getattr(dim, "evidence_edges", None)
        if declared is None:
            continue
        index = len(entries)
        # R3 part 3: a declared candidate property cites the record its value came from, as stored.
        branches: list[str] = [
            f"WITH candidate RETURN candidate.{sanitize_label(prop)} AS ref" for prop in declared.properties
        ]
        branches.extend(
            _evidence_path_branch(path, f"ev_d{index}_p{path_index}", params, domain_id=domain_spec.domain.id)
            for path_index, path in enumerate(declared.paths)
        )
        entries.append(
            f"{sanitize_label(name)}: head([raw IN [COLLECT {{ CALL {{ "
            + " UNION ".join(branches)
            + " } WITH DISTINCT ref WHERE ref IS NOT NULL RETURN ref ORDER BY ref }] | "
            + f"{{refs: [ref IN raw WHERE {valid}][..$ev_cap], dropped: size([ref IN raw WHERE NOT {valid}])}}])"
        )
    if not entries:
        return None
    cypher = (
        "UNWIND $ev_ids AS cid\n"
        f"MATCH (candidate:{sanitize_label(candidate_label)} {{{sanitize_label(id_property)}: cid}})\n"
        "RETURN cid AS candidate_id, {" + ", ".join(entries) + "} AS evidence"
    )
    return cypher, params


async def _dimension_evidence(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    candidate_label: str,
    dimension_names: list[str],
    rows: list[Any],
    *,
    tenant: str,
) -> dict[str, dict[str, Any]]:
    """GR-EVREF B: ``{candidate id: {dimension: {refs, dropped}}}`` for the returned rows (one query)."""
    from engine.config.settings import settings as _ev_settings
    from engine.models.payloads import ENTITY_REF_PATTERN

    id_property = _candidate_id_property(domain_spec, candidate_label)
    built = _dimension_evidence_query(domain_spec, candidate_label, id_property, dimension_names)
    # The stored id values (an integer id stays an integer, so the MATCH finds it), first seen first.
    seen: dict[str, Any] = {}
    for row in rows:
        node = row.get("candidate") if isinstance(row, dict) else None
        value = node.get(id_property) if isinstance(node, dict) else None
        if value is not None and str(value) not in seen:
            seen[str(value)] = value
    ids = list(seen.values())
    if built is None or not ids:
        return {}
    cypher, params = built
    params.update(
        ev_ids=ids,
        ev_pattern=ENTITY_REF_PATTERN,
        ev_cap=int(_ev_settings.match_dimension_evidence_edges_limit),
    )
    try:
        records = await graph_driver.execute_query(cypher=cypher, parameters=params, database=domain_spec.domain.id)
    # broad-except retained (#642): any driver error becomes the handler's ExecutionError failure contract
    except Exception as exc:
        raise ExecutionError(
            "Match dimension evidence query failed", action="match", tenant=tenant, detail=str(exc)
        ) from exc
    return {
        str(record["candidate_id"]): dict(record["evidence"] or {})
        for record in records
        if isinstance(record.get("evidence"), dict)
    }


def _valid_evidence_refs(value: Any) -> list[str]:
    """The namespaced references in ``value`` (one ref or a list); anything else is not evidence."""
    from engine.models.payloads import ENTITY_REF_PATTERN

    items = value if isinstance(value, list) else [value]
    if not items or not all(isinstance(item, str) and re.fullmatch(ENTITY_REF_PATTERN, item) for item in items):
        return []  # missing, or any invalid entry: the reference is not trustworthy evidence
    return list(dict.fromkeys(items))


def _excluded_gate_list(domain_spec: DomainSpec, match_direction: str) -> list[Any]:
    """AG-04R GAP-3: the top-level gates the match WHERE applies, in compile order.

    Mirrors ``GateCompiler.compile_all_gates`` for a match (no role exemption):
    the direction filter, and a subgate counts only through its composite (RU-043).
    """
    from engine.config.schema import GateType, gates_in_force
    from engine.config.settings import settings as _gate_settings

    gates = gates_in_force(domain_spec)
    applicable = [g for g in gates if not g.matchdirections or match_direction in g.matchdirections]
    composed: set[str] = set()
    if _gate_settings.composite_subgate_scoping:
        for gate in applicable:
            if gate.type == GateType.COMPOSITE and gate.subgates:
                composed.update(gate.subgates)
    return [g for g in applicable if g.name not in composed]


def _gate_evidence_refs(domain_spec: DomainSpec, gate_name: str, node: dict[str, Any]) -> list[str]:
    """GAP-2 on a GAP-3 row: the candidate's reference for a catalog feature named like the gate."""
    from engine.config.settings import settings as _evidence_settings

    if not _evidence_settings.match_consumer_evidence_refs_enabled:
        return []
    for entry in getattr(domain_spec, "feature_catalog", None) or []:
        prop = getattr(entry, "evidence_ref_property", None)
        if prop and getattr(entry, "feature_id", None) == gate_name:
            return _valid_evidence_refs(node.get(prop))
    return []


def _blocking_node_expressions(
    domain_spec: DomainSpec, gates: list[Any], compiler: GateCompiler, candidate_label: str
) -> dict[int, tuple[str, str, list[list[str]]]]:
    """GR-GATEDIAG: per exclusion gate index, the Cypher listing the nodes that block it, and its edge type.

    Each expression mirrors the gate's own compiled predicate (``_compile_exclusion``): the same
    candidate-anchored edge, the same target property and the same operand, so a node is named
    exactly when it is one the gate's ``NOT EXISTS`` found. It is evaluated only for a failed gate,
    ordered by node id and capped at ``${blocking_cap}`` (bound by the caller to the limit plus one).
    The caller binds ``${blocking_ids_<index>}`` to ``[[label, id property], ...]`` for each declared
    target label of the edge: a node is named by the declared label it carries and *that* label's id
    property, never another target label's (a node of none of them, or without its id, is not named).
    Edge type and target property are spec identifiers passed through ``sanitize_label``; every
    value, the label/id-property pairs included, is a parameter.
    """
    from engine.config.schema import GateType

    edges = getattr(getattr(domain_spec, "ontology", None), "edges", None) or []
    result: dict[int, tuple[str, str, list[list[str]]]] = {}
    for index, gate in enumerate(gates):
        compiled = _blocking_expression_for_gate(
            domain_spec, gate, compiler, candidate_label, index, edges=edges, gate_type=GateType
        )
        if compiled is not None:
            result[index] = compiled
    return result


def _blocking_where_clause(gate: Any, compiler: GateCompiler, *, domain_id: str) -> str:
    """The exclusion-gate WHERE fragment, including withdrawn-edge filtering."""
    where = ""
    if gate.queryparam is not None and gate.candidateprop:
        where = f" WHERE excluded.{sanitize_label(gate.candidateprop)} = {compiler._operand(gate)}"
    if withdrawn_edges_excluded(domain_id):
        # WITHDRAWN-READERS: a node reached only over a withdrawn edge blocks nothing (as the gate).
        where = f"{where} AND {live_edge()}" if where else f" WHERE {live_edge()}"
    return where


def _blocking_expression_for_gate(
    domain_spec: DomainSpec,
    gate: Any,
    compiler: GateCompiler,
    candidate_label: str,
    index: int,
    *,
    edges: list[Any],
    gate_type: Any,
) -> tuple[str, str, list[list[str]]] | None:
    """Compile one exclusion gate's blocking-node expression, or None when it does not apply."""
    if gate.type != gate_type.EXCLUSION or not gate.edgetype:
        return None
    edge_type = sanitize_label(gate.edgetype)
    targets = sorted({e.to for e in edges if e.type == gate.edgetype and e.from_ == candidate_label})
    if not targets:
        return None
    pairs = [[label, _candidate_id_property(domain_spec, label)] for label in targets]
    where = _blocking_where_clause(gate, compiler, domain_id=domain_spec.domain.id)
    blocking_rel = WITHDRAWN_REL if withdrawn_edges_excluded(domain_spec.domain.id) else ""
    expression = (
        f"CASE WHEN {index} IN failed THEN COLLECT {{ "
        f"MATCH (candidate)-[{blocking_rel}:{edge_type}]->(excluded){where} "
        f"WITH DISTINCT head([pair IN ${{blocking_ids_{index}}} WHERE pair[0] IN labels(excluded) "
        "| [pair[0], toString(excluded[pair[1]])]]) AS hit "
        "WHERE hit IS NOT NULL AND hit[1] IS NOT NULL "
        "WITH hit[1] AS node_id, hit[0] AS label "
        "ORDER BY node_id, label LIMIT ${blocking_cap} "
        "RETURN {node_id: node_id, label: label} } ELSE null END"
    )
    return (expression, edge_type, pairs)


def _traversal_gate_evidence(
    domain_spec: DomainSpec, compiler: GateCompiler, match_direction: str
) -> tuple[list[str], list[tuple[str, str, str]]]:
    """GR-EVREF: per top-level traversal gate, the step-edge filter (E2) and the mirrored gate edge.

    Returns ``(step_filters, gate_edges)``; a gate edge is ``(edge type, target label clause,
    target filter)``, the target filter written over ``t``.
    """
    from engine.config.schema import GateType
    from engine.config.settings import settings as _ev_settings

    step_filters: list[str] = []
    gate_edges: list[tuple[str, str, str]] = []
    if not _ev_settings.traversal_gate_exists_subquery:
        return step_filters, gate_edges
    for gate in _excluded_gate_list(domain_spec, match_direction):
        if gate.type != GateType.TRAVERSAL:
            continue
        edge_type, label_clause, target_filter = _traversal_gate_edge(gate, compiler)
        gate_edges.append((edge_type, label_clause, target_filter))
        if target_filter:
            # E2 (audit on #690): a step edge this gate constrains -- its type, leaving the
            # candidate -- counts only when it satisfies the gate's own target predicate, so a
            # row cites only the edges bound to the request (e.g. not an edge to another objective).
            type_param = compiler._bind(gate, "evref_type", edge_type)
            labels_param = compiler._bind(gate, "evref_labels", [sanitize_label(gate.tonode)] if gate.tonode else [])
            step_filters.append(
                f"(type(rel) <> {type_param} OR startNode(rel) <> candidate OR "
                f"(all(label IN {labels_param} WHERE label IN labels(endNode(rel))) AND "
                f"{re.sub(r'\bt\.', 'endNode(rel).', target_filter)}))"
            )
    return step_filters, gate_edges


def _traversal_gate_edge(gate: Any, compiler: GateCompiler) -> tuple[str, str, str]:
    """GR-EVREF: a traversal gate's edge type, target label clause and target filter (over ``t``)."""
    from engine.config.settings import settings as _ev_settings

    edge_type = sanitize_label(gate.edgetype) if gate.edgetype else "RELATES_TO"
    label_clause = f":{sanitize_label(gate.tonode)}" if gate.tonode else ""
    target_filter = ""
    if gate.candidateprop and gate.queryparam is not None:
        target_filter = f"t.{sanitize_label(gate.candidateprop)} = {compiler._operand(gate)}"
    edgepredicates = getattr(gate, "edgepredicates", None)
    if _ev_settings.buyer_line_identity_enabled and isinstance(edgepredicates, list) and edgepredicates:
        edge_filter = compiler._edge_predicate_filter(gate)
        target_filter = f"{target_filter} AND {edge_filter}" if target_filter else edge_filter
    return edge_type, label_clause, target_filter


def _fact_plan(
    domain_spec: DomainSpec, compiler: GateCompiler, match_direction: str, candidate_label: str
) -> facts.FactPlan | None:
    """FACT-STATUS: the fact the pack declares for this direction, bound through ``compiler``; None without one."""
    from engine.config.settings import settings as _fact_settings

    if not domain_setting("MATCH_FACT_STATUS_ENABLED", domain_spec.domain.id) or not domain_spec.factstatus:
        return None
    gates = {gate.name: gate for gate in _excluded_gate_list(domain_spec, match_direction)}
    for entry in domain_spec.factstatus:
        gate = gates.get(entry.gate)
        if gate is None:
            continue
        edge_type, _, target_filter = _traversal_gate_edge(gate, compiler)
        head, _, tail = entry.evidencerefprefix.partition(facts.OBSERVER)
        hop = entry.observeredge
        return facts.FactPlan(
            candidate_label=candidate_label,
            candidate_id=_candidate_id_property(domain_spec, candidate_label),
            edge_type=edge_type,
            target_label=str(gate.tonode),
            target_id=_candidate_id_property(domain_spec, str(gate.tonode)),
            target_filter=target_filter,
            observer_property=entry.observerproperty,
            observer_edge=(
                (hop.type, hop.to_label, _candidate_id_property(domain_spec, hop.to_label)) if hop else None
            ),
            prefix_head=head,
            prefix_tail=tail,
            limit=int(_fact_settings.match_fact_status_limit),
            live_only=withdrawn_edges_excluded(domain_spec.domain.id),
        )
    return None


async def _fact_read(
    graph_driver: GraphDriver, ctx: dict[str, Any], tenant: str, statement: Callable[[facts.FactPlan], str]
) -> list[dict[str, Any]] | None:
    """FACT-STATUS: one read beside the ranking; None when it failed, or when the direction declares no fact."""
    compiler = GateCompiler(ctx["domain_spec"])
    plan = _fact_plan(ctx["domain_spec"], compiler, ctx["match_direction"], ctx["candidate_labels"][0])
    if plan is None:
        return None
    try:
        rows = await graph_driver.execute_query(
            cypher=statement(plan),
            parameters={**ctx["resolved_query"], **compiler.last_query_params, **plan.parameters},
            database=ctx["domain_spec"].domain.id,
        )
    except GraphDriver.query_failures():  # a report beside the ranking: its failure is stated, not raised
        logger.exception("Retired-candidate read failed for tenant=%s", tenant)
        return None
    return [dict(row) for row in rows]


async def _match_fact_status(
    graph_driver: GraphDriver,
    candidates_out: list[Any],
    ctx: dict[str, Any],
    tenant: str,
    before: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """FACT-STATUS: attach each ranked row's status and read who is fully retired; the response keys to add.

    The ranked rows' facts were read by the match statement that scored them. ``before`` was read ahead of it and the
    retired list is read here; when either fails the answer says so in ``fact_status_gaps`` and the ranking stands.
    """
    plan: facts.FactPlan | None = ctx["fact_plan"]
    if plan is None:
        return {}
    retired = await _fact_read(graph_driver, ctx, tenant, facts.retired_query) if before is not None else None
    added, gaps = facts.attach(candidates_out, retired, plan, before)
    return added | ({facts.GAPS_KEY: gaps} if gaps else {})


def _step_evidence_branch(
    traversal_clauses: list[str], where_clause: str, step_filters: list[str], *, domain_id: str
) -> str:
    """GR-EVREF: the traversal steps re-bound under path variables, filtered by the match's own gates."""
    matches: list[str] = []
    relationships: list[str] = []
    live = withdrawn_edges_excluded(domain_id)
    for index, clause in enumerate(traversal_clauses):
        keyword, pattern = (
            ("OPTIONAL MATCH", clause[len("OPTIONAL MATCH ") :])
            if clause.startswith("OPTIONAL MATCH ")
            else ("MATCH", clause[len("MATCH ") :])
        )
        if live:
            # WITHDRAWN-READERS: the assembler's `_tp<i> = <pattern> WHERE <filter>`; spec patterns carry no
            # WHERE, so the step pattern is the text between the path binding and the filter.
            pattern = pattern.split(" = ", 1)[1].split(" WHERE ", 1)[0]
            matches.append(f"{keyword} ev_p{index} = {pattern} WHERE {live_path(f'ev_p{index}')}")
        else:
            matches.append(f"{keyword} ev_p{index} = {pattern}")
        relationships.append(f"coalesce(relationships(ev_p{index}), [])")
    bound = "".join(
        f" AND all(rel IN {rels} WHERE {condition})" for rels in relationships for condition in step_filters
    )
    return (
        "WITH candidate "
        + " ".join(matches)
        + f" WITH * WHERE {where_clause}{bound}"
        + f" UNWIND {' + '.join(relationships)} AS rel RETURN rel.evidence_ref AS ref"
    )


def _edge_evidence_summary_expression(
    domain_spec: DomainSpec,
    compiler: GateCompiler,
    match_direction: str,
    traversal_clauses: list[str],
    where_clause: str,
) -> str | None:
    """GR-EVREF (F-S4-5): the Cypher map ``{refs, dropped}`` for one returned match row.

    ``refs`` are the ``evidence_ref`` values of the edges that admitted ``candidate``:

    * every traversal step, re-bound under a path variable (``ev_p<i>``) and filtered by the very
      ``where_clause`` the match applies, so an edge counts exactly when it lies on a traversal row
      of the candidate that passes every gate;
    * every top-level traversal gate of the direction, mirrored from ``GateCompiler`` with a
      relationship variable and the same bound operand, so an edge counts exactly when it is one
      the gate's ``EXISTS`` found.

    The values are deduplicated and ordered, only namespaced refs (``${ev_pattern}``, bound by the
    caller to ``ENTITY_REF_PATTERN``) are kept, never rewritten, and the list is capped at
    ``${ev_cap}``; ``dropped`` counts the stored values that are not namespaced refs. Edge types,
    labels and properties pass ``sanitize_label``; every value is a parameter. None when the
    direction has neither a traversal step nor a traversal gate (no edge admits a candidate).
    """
    step_filters, gate_edges = _traversal_gate_evidence(domain_spec, compiler, match_direction)
    branches: list[str] = []
    if traversal_clauses:
        branches.append(
            _step_evidence_branch(traversal_clauses, where_clause, step_filters, domain_id=domain_spec.domain.id)
        )
    for edge_type, label_clause, target_filter in gate_edges:
        conditions = [
            c for c in (target_filter, live_edge("rel") if withdrawn_edges_excluded(domain_spec.domain.id) else "") if c
        ]
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        branches.append(
            f"WITH candidate MATCH (candidate)-[rel:{sanitize_label(edge_type)}]->(t{label_clause}){where} "
            "RETURN rel.evidence_ref AS ref"
        )
    if not branches:
        return None
    valid = "coalesce(ref =~ ${ev_pattern}, false)"
    return (
        "head([raw IN [COLLECT { CALL { "
        + " UNION ".join(branches)
        + " } WITH DISTINCT ref WHERE ref IS NOT NULL RETURN ref ORDER BY ref }] | "
        + f"{{refs: [ref IN raw WHERE {valid}][..${{ev_cap}}], "
        + f"dropped: size([ref IN raw WHERE NOT {valid}])}}])"
    )


def _gate_exclusion_checks(compiler: GateCompiler, gates: list[Any], match_direction: str) -> list[str]:
    """One Cypher check per gate: null when the gate passes, else its index (null fails)."""
    # The same direction-scoped compile ``compile_all_gates`` uses for ranking, so a
    # direction-sensitive gate (e.g. a freshness cutoff's date/datetime choice) is identical.
    return [
        f"CASE WHEN coalesce(({compiler._compile_for(gate, match_direction)}), false) THEN null ELSE {index} END"
        for index, gate in enumerate(gates)
    ]


def _gate_exclusion_cypher(
    *,
    candidate_label: str,
    traversal_clauses: list[str],
    gate_row_boundary: str,
    checks: list[str],
    blocking: dict[int, Any],
    gate_count: int,
) -> str:
    """The exclusion query with ``{id_ref}``, ``{limit_param}`` and blocking placeholders unbound.

    DIAG-BOUND: candidates are walked in id order and each one's traversal rows are judged in its
    own ``CALL`` subquery, so ``ORDER BY ... LIMIT`` stops the walk at the first ``limit``
    excluded candidates (an id index provides the order and the planner elides the sort) instead
    of judging every candidate first. The rows are the ones the single-aggregation form returned:
    the first excluded candidates by id, each with its closest row's failures. A candidate with no
    traversal row yields no row (``size(per_row) > 0``), as it formed no group before. Blocking
    nodes are computed for the returned rows only.
    """
    blocking_return = ""
    if blocking:
        blocking_return = (
            ", [" + ", ".join(blocking[i][0] if i in blocking else "null" for i in range(gate_count)) + "] AS blocking"
        )
    return (
        f"MATCH (candidate:{sanitize_label(candidate_label)})\n"
        "WITH candidate ORDER BY {id_ref} ASC\n"
        "CALL {\nWITH candidate\n"
        + "\n".join(traversal_clauses)
        + "\n"
        + gate_row_boundary
        + f"WITH candidate, [x IN [{', '.join(checks)}] WHERE x IS NOT NULL] AS failed\n"
        + "WITH collect(failed) AS per_row\n"
        + "WHERE size(per_row) > 0 AND all(f IN per_row WHERE size(f) > 0)\n"
        + "RETURN reduce(best = head(per_row), f IN per_row | "
        + "CASE WHEN size(f) < size(best) THEN f ELSE best END) AS failed\n"
        + "}\n"
        + "WITH candidate, failed ORDER BY {id_ref} ASC LIMIT ${limit_param}\n"
        + "RETURN candidate, failed"
        + blocking_return
        + " ORDER BY {id_ref} ASC LIMIT ${limit_param}"
    )


def _bind_gate_exclusion_params(
    cypher: str,
    parameters: dict[str, Any],
    *,
    id_ref: str,
    limit: int,
    blocking: dict[int, Any],
    blocking_limit: int,
) -> str:
    """Bind the placeholders to fresh parameter names, adding their values to ``parameters``."""
    limit_param = _unbound_param_name("gate_exclusion_limit", set(parameters))
    cypher = cypher.replace("{id_ref}", id_ref).replace("{limit_param}", limit_param)
    parameters[limit_param] = limit
    if not blocking:
        return cypher
    # One more than the cap, so a capped list is reported as truncated.
    cap_param = _unbound_param_name("gate_blocking_cap", set(parameters))
    cypher = cypher.replace("{blocking_cap}", cap_param)
    parameters[cap_param] = blocking_limit + 1
    for index, (_, _, pairs) in blocking.items():
        ids_param = _unbound_param_name(f"gate_blocking_ids_{index}", set(parameters))
        cypher = cypher.replace(f"{{blocking_ids_{index}}}", ids_param)
        parameters[ids_param] = pairs
    return cypher


def _attach_blocking_nodes(
    failed_gates: list[dict[str, Any]],
    failed: list[int],
    found_per_gate: list[Any],
    blocking: dict[int, Any],
    blocking_limit: int,
) -> None:
    """GATEDIAG: name the capped blocking nodes on each failed exclusion gate entry."""
    for entry, index in zip(failed_gates, failed, strict=True):
        if index not in blocking:
            continue  # not an exclusion gate: a failed traversal is a missing path, no node
        found = found_per_gate[index] or []
        entry["blocking_nodes"] = [
            {"node_id": str(item["node_id"]), "label": str(item["label"]), "edge_type": blocking[index][1]}
            for item in found[:blocking_limit]
        ]
        entry["blocking_nodes_truncated"] = len(found) > blocking_limit


def _gate_exclusion_row(
    record: Any,
    gates: list[Any],
    domain_spec: DomainSpec,
    *,
    id_property: str,
    active_dimensions: list[str],
    normalized: bool,
    blocking: dict[int, Any],
    blocking_limit: int,
    evidence_gap_plan: EvidenceGapPlan | None = None,
) -> dict[str, Any]:
    """One excluded candidate as an ineligible MatchCandidate-shaped row.

    WP2.1: with an ``evidence_gap_plan`` the row also lists its candidate-side ``evidence_gaps``,
    judged on the full node the diagnostic read (field names only; the row still carries the
    identity alone).
    """
    full = dict(record["candidate"]) if record["candidate"] is not None else {}
    # A row the match filtered out carries its identity only, never its other properties.
    node = {id_property: full.get(id_property)}
    if "entity_ref" in full:
        node["entity_ref"] = full["entity_ref"]
    failed_gates = [
        {
            "gate_id": gates[index].name,
            "reason": f"{gates[index].type.value} gate '{gates[index].name}' not satisfied",
            "evidence_refs": _gate_evidence_refs(domain_spec, gates[index].name, full),
        }
        for index in record["failed"]
    ]
    if blocking:
        _attach_blocking_nodes(failed_gates, record["failed"], record["blocking"], blocking, blocking_limit)
    row: dict[str, Any] = {
        "candidate": node,
        "score": None,
        "eligible": False,
        "rank": None,
        "score_scale": _match_score_scale(None, normalized=normalized),
        "failed_gates": failed_gates,
        "feature_contributions": [],
        "missing_evidence": list(active_dimensions),
    }
    entity_ref = _namespaced_entity_ref(node.get("entity_ref")) or _namespaced_entity_ref(node.get(id_property))
    if entity_ref is not None:
        row["entity_ref"] = entity_ref
    if evidence_gap_plan is not None:
        # Never scored: every dimension's stored properties are judged on the node (missing_dimensions=None).
        row["evidence_gaps"] = row_evidence_gaps(
            evidence_gap_plan,
            full,
            missing_dimensions=None,
            failed_gates=[entry["gate_id"] for entry in failed_gates],
        )
    return row


async def _gate_exclusion_rows(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    *,
    match_direction: str,
    candidate_label: str,
    traversal_clauses: list[str],
    gate_row_boundary: str,
    resolved_query: dict[str, Any],
    id_property: str,
    active_dimensions: list[str],
    normalized: bool,
    limit: int,
    evidence_gap_plan: EvidenceGapPlan | None = None,
) -> list[dict[str, Any]]:
    """AG-04R GAP-3: candidates the gates excluded, as ineligible MatchCandidate-shaped rows.

    A candidate is excluded when every traversal row of it fails at least one gate;
    it is reported with the failures of its closest row (fewest failed gates). Each
    gate is compiled on its own by a fresh ``GateCompiler`` with the same parameters
    as the match; a gate counts as failed unless its predicate is true (null fails,
    as in the match WHERE). Bounded by ``limit``, ordered by candidate id. The rows
    carry no score (none was computed) and only the candidate's identity (its id and
    entity_ref), never the other properties of a record the match filtered out.
    """
    gates = _excluded_gate_list(domain_spec, match_direction)
    if not gates:
        return []
    compiler = GateCompiler(domain_spec)
    checks = _gate_exclusion_checks(compiler, gates, match_direction)
    from engine.config.settings import settings as _diag_settings

    blocking_limit = int(_diag_settings.match_gate_blocking_nodes_limit)
    blocking = (
        _blocking_node_expressions(domain_spec, gates, compiler, candidate_label)
        if _diag_settings.match_gate_blocking_nodes_enabled
        else {}
    )
    cypher = _gate_exclusion_cypher(
        candidate_label=candidate_label,
        traversal_clauses=traversal_clauses,
        gate_row_boundary=gate_row_boundary,
        checks=checks,
        blocking=blocking,
        gate_count=len(gates),
    )
    parameters: dict[str, Any] = {**resolved_query, **compiler.last_query_params}
    cypher = _bind_gate_exclusion_params(
        cypher,
        parameters,
        id_ref=f"candidate.{sanitize_label(id_property)}",
        limit=limit,
        blocking=blocking,
        blocking_limit=blocking_limit,
    )
    records = await graph_driver.execute_query(cypher=cypher, parameters=parameters, database=domain_spec.domain.id)
    return [
        _gate_exclusion_row(
            record,
            gates,
            domain_spec,
            id_property=id_property,
            active_dimensions=active_dimensions,
            normalized=normalized,
            blocking=blocking,
            blocking_limit=blocking_limit,
            evidence_gap_plan=evidence_gap_plan,
        )
        for record in records
    ]


def _reconcile_weighted_contributions(
    contributions: list[dict[str, Any]], score: float | None, weighted_total: float
) -> None:
    """AG-04R GAP-5: make the weighted contributions add up to the returned score.

    Each term is ``effective weight x dimension value``. ``weighted_total`` is that sum over
    every projected dimension, unknown or absent ones included, i.e. the score before any
    score-level adjustment. Only when the returned score differs from it (the composite
    clamp, a soft arbitration penalty, score normalization) is every reported term scaled
    by the same factor ``score / weighted_total``, so each dimension keeps its proportional
    share; a dimension left out of the contributions (unknown, absent) keeps its own share
    unattributed rather than moving it onto known features. With no adjustment the terms
    stay exactly ``weight x value``. When the weighted total is zero but the score is not
    (normalization promoting a lone zero score), there are no shares to scale and the score
    is split equally across the reported terms.
    """
    if score is None or not contributions or _same_score(weighted_total, score):
        return
    if math.isclose(weighted_total, 0.0, rel_tol=0.0, abs_tol=_SCORE_IDENTITY_ABS_TOL):
        share = score / len(contributions)
        for item in contributions:
            item["contribution"] = share
        return
    factor = score / weighted_total
    for item in contributions:
        item["contribution"] = float(item["contribution"]) * factor


def _apply_knownness(candidates: list[Any], *, coverage: bool, abstain: bool) -> None:
    """GR-KNOWN: report the Cypher's knownness columns on each row and take abstained rows out of the ranking.

    ``known_weight_fraction`` stays on the row only with ``coverage`` (and only when the Cypher could
    compute it). A row the Cypher marked ``knownness_abstained`` (its unknown weight exceeds the bound)
    keeps its partial score and is reported with ``eligible`` false, ``rank`` null and ``abstained``
    ``"insufficient_evidence"``; the Cypher already ordered those rows after every ranked row, so the
    ranked rows keep their relative order and are renumbered from 1.
    """
    next_rank = 1
    for row in candidates:
        if not isinstance(row, dict):
            continue
        fraction = row.pop("known_weight_fraction", None)
        abstained = bool(row.pop("knownness_abstained", False))
        if coverage and isinstance(fraction, (int, float)):
            row["known_weight_fraction"] = float(fraction)
        if abstain and abstained:
            row["eligible"] = False
            row["rank"] = None
            row["abstained"] = "insufficient_evidence"
        elif abstain and row.get("rank") is not None:
            row["rank"] = next_rank
            next_rank += 1


def _apply_explanation_catalog(candidates: list[Any], domain_spec: DomainSpec) -> None:
    """GR-3: render the pack's explanation catalog onto every row (ranked, abstained, gate-excluded).

    Only a pack that declares ``explanations`` is touched. Each row gets ``recommended_actions`` from
    ``engine.config.explanations.recommended_actions``, the one semantics for the catalog's actions,
    and its ``feature_contributions`` are ordered by the catalog's ``contribution_ordering``.
    """
    from engine.config.explanations import order_feature_contributions, recommended_actions

    if "explanations" not in domain_spec.model_fields_set:
        return
    catalog = domain_spec.explanations
    for row in candidates:
        if not isinstance(row, dict):
            continue
        row["recommended_actions"] = recommended_actions(catalog, row)
        contributions = row.get("feature_contributions")
        if isinstance(contributions, list):
            row["feature_contributions"] = order_feature_contributions(contributions, catalog)


def _attach_evidence_gaps(candidates: list[Any], plan: EvidenceGapPlan) -> None:
    """WP2.1 (``match_evidence_gap_fields_enabled``): list, on each ranked row, the candidate fields whose value is missing.

    Reads the row's ``missing_evidence`` (the dimension names the consumer contract already reports) and
    its candidate node; ``engine.health.evidence_gaps.row_evidence_gaps`` decides the entries. Only adds
    the key: which rows pass, their scores, order and every other field are untouched. The request side
    is not a row's: ``handle_match`` reports it once, as ``query_evidence_gaps``.
    """
    for row in candidates:
        if not isinstance(row, dict):
            continue
        node = row.get("candidate")
        missing = [name for name in row.get("missing_evidence") or [] if isinstance(name, str)]
        # A row without a readable node judges no candidate property: unread is not missing.
        row["evidence_gaps"] = row_evidence_gaps(
            plan, node if isinstance(node, dict) else None, missing_dimensions=missing
        )


def _attach_null_passed_gates(candidates: list[Any], props_by_gate: dict[str, tuple[str, ...]]) -> None:
    """M2-L5A (``match_null_pass_gate_marker_enabled``): name, on each ranked row, the PASS gates it passed on a null.

    ``props_by_gate`` is the compiler's record of the candidate properties each such gate's null wrap
    lets through; a gate is listed (in gate order) when one of them is absent or null on the returned
    candidate. Only adds the key: which rows pass, their scores and order are untouched.
    """
    for row in candidates:
        if not isinstance(row, dict):
            continue
        node = row.get("candidate")
        props = node if isinstance(node, dict) else {}
        row["null_passed_gates"] = [
            gate for gate, names in props_by_gate.items() if any(props.get(name) is None for name in names)
        ]


_CANDIDATE_PROPERTY_READ = re.compile(r"\bcandidate\.([A-Za-z_]\w*)", re.ASCII)
_OUTCOME_WRITE = "an outcome write"
_MATCH_OUTCOME = "MATCH (o:"
_CANDIDATE_INDIRECT_READ = re.compile(r"\bcandidate\s*\[|\b(?:properties|keys)\s*\(\s*candidate\s*\)")


def _dimension_candidate_reads(domain_spec: DomainSpec) -> dict[str, frozenset[str] | None]:
    """M2-L5B: per scoring dimension, the candidate properties its compiled score reads.

    Taken from the scoring compiler's own output (a fresh ``ScoringAssembler``, so the match's state is
    untouched): every ``candidate.<property>`` the compiled expression references, metadata-declared and
    compiler-default inputs included. ``None`` (unknown) for ``customcypher``, for an expression that
    reaches the candidate indirectly (``candidate[...]``, ``properties(candidate)``), and for a dimension
    the compiler refuses. A dimension sourced from a traversal alias reads no candidate property.
    """
    from engine.config.schema import ComputationType
    from engine.scoring.assembler import ScoringAssembler

    assembler = ScoringAssembler(domain_spec)
    reads: dict[str, frozenset[str] | None] = {}
    for dimension in domain_spec.scoring.dimensions:
        if dimension.computation is ComputationType.CUSTOMCYPHER:
            reads[dimension.name] = None
            continue
        try:
            compiled = assembler._compile_dimension(dimension)
        except ValueError:  # a refused compilation (every compiler refusal is a ValueError) leaves it unknown
            reads[dimension.name] = None
            continue
        if _CANDIDATE_INDIRECT_READ.search(compiled):
            reads[dimension.name] = None
            continue
        reads[dimension.name] = frozenset(_CANDIDATE_PROPERTY_READ.findall(compiled))
    return reads


def _stored_conflict_payload(raw: Any) -> dict[str, Any]:
    """The JSON object sync stored for a conflict, or ``{}`` when it is not that object."""
    import json

    try:
        stored = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        stored = None
    if isinstance(stored, dict):
        return stored
    return {}


def _conflict_markers_for_props(
    props: dict[str, Any], governed: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Conflicting and unknown markers for one candidate's stored properties."""
    from engine.sync.row_contract import MARKER_CONFLICTING, MARKER_UNKNOWN, marker_keys

    conflicting: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    for name in governed:
        state_key, conflict_key = marker_keys(name)
        state = props.get(state_key)
        if state == MARKER_CONFLICTING:
            stored = _stored_conflict_payload(props.get(conflict_key))
            conflicting.append(
                {
                    "field": name,
                    "state": MARKER_CONFLICTING,
                    "candidates": stored.get("candidates"),
                    "evidence_ref": stored.get("evidence_ref"),
                }
            )
        elif state == MARKER_UNKNOWN:
            unknown.append({"field": name, "reason": "unknown_by_source"})
    return conflicting, unknown


def _mark_contested_contributions(
    row: dict[str, Any], contested: set[str], reads: dict[str, frozenset[str] | None]
) -> None:
    """Mark each feature contribution contested from the candidate's conflicting fields."""
    for item in row.get("feature_contributions") or []:
        if not isinstance(item, dict):
            continue
        read = reads.get(str(item.get("feature_id")))
        item["contested"] = False if not contested else (None if read is None else bool(read & contested))


def _attach_one_conflicting_row(row: Any, governed: list[str], reads: dict[str, frozenset[str] | None]) -> None:
    """Lift conflict markers onto one match row."""
    if not isinstance(row, dict):
        return
    node = row.get("candidate")
    props = node if isinstance(node, dict) else {}
    conflicting, unknown = _conflict_markers_for_props(props, governed)
    contested = {entry["field"] for entry in conflicting}
    row["conflicting_evidence"] = conflicting
    _mark_contested_contributions(row, contested, reads)
    if unknown:
        row["missing_evidence"] = [*(row.get("missing_evidence") or []), *unknown]


def _attach_conflicting_evidence(candidates: list[Any], domain_spec: DomainSpec, candidate_label: str) -> None:
    """M2-L5B (``match_consumer_conflicting_evidence_enabled``): the stored conflict carrier, read onto each row.

    For each provenance-governed field of the candidate node (in name order): a stored ``F_state``
    ``conflicting`` is listed in ``conflicting_evidence`` with its stored candidates and
    ``evidence_ref``; ``unknown`` is appended to ``missing_evidence`` with reason ``unknown_by_source``.
    Fields are the ones sync admits a marker for (``conflict_marker_fields``: never PII, never a field
    whose ``F_state`` / ``F_conflict`` the pack declares). Each feature contribution is marked
    ``contested`` when its compiled score reads a conflicting candidate property
    (``_dimension_candidate_reads``), ``None`` when those reads cannot be resolved and the candidate
    has a conflict, else ``False``. A stored conflict that is not the JSON sync wrote is reported with
    ``candidates`` null, never guessed. Only adds keys: candidates, scores and order are untouched.
    """
    from engine.sync.row_contract import conflict_marker_fields, pii_field_names

    node_spec = next((node for node in domain_spec.ontology.nodes if node.label == candidate_label), None)
    governed = (
        sorted(conflict_marker_fields(list(node_spec.properties), pii_field_names(domain_spec)))
        if node_spec is not None
        else []
    )
    reads = _dimension_candidate_reads(domain_spec)
    for row in candidates:
        _attach_one_conflicting_row(row, governed, reads)


def _attach_match_consumer_fields(
    candidates: list[Any],
    *,
    id_property: str,
    active_dimensions: list[str],
    normalized: bool,
    domain_spec: DomainSpec,
    query: dict[str, Any],
    candidate_label: str,
    effective_weights: dict[str, float] | None = None,
    dimension_evidence: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Lift the fields a match consumer reads onto each returned row.

    The candidate identity is a stored namespaced ref, or the domain id when
    that id is already namespaced. A bare id is omitted. A non-finite
    score is not eligible and receives no rank. A finite dimension projection is
    evidence only when its source was stored; a clamped zero from an absent
    source stays missing evidence. The draft MatchResponse model is not emitted.

    AG-04R, each behind its own flag (default off, byte-identical output when off):
    ``match_consumer_knownness_missing_evidence_enabled`` also treats a dimension
    whose ``dimension_known`` is ``False`` as missing evidence (GAP-1);
    ``match_consumer_weighted_contribution_enabled`` reports each contribution as
    ``effective weight x dimension value``, the amount that enters the score, scaled by one
    common factor when the score was adjusted as a whole so the reported terms reconcile to
    it (``_reconcile_weighted_contributions``) (GAP-5);
    ``match_consumer_evidence_refs_enabled`` fills ``evidence_refs`` from the candidate
    property the feature catalog names, and lists a required feature without a valid
    reference in ``missing_evidence`` (GAP-2).
    """
    from engine.config.settings import settings as _consumer_settings

    ctx = {
        "id_property": id_property,
        "active_dimensions": active_dimensions,
        "normalized": normalized,
        "domain_spec": domain_spec,
        "query": query,
        "candidate_label": candidate_label,
        "knownness_missing": _consumer_settings.match_consumer_knownness_missing_evidence_enabled,
        "weighted": _consumer_settings.match_consumer_weighted_contribution_enabled,
        "weights": effective_weights or {},
        "evidence_sources": (
            _feature_evidence_sources(domain_spec) if _consumer_settings.match_consumer_evidence_refs_enabled else {}
        ),
        "edge_required": _feature_evidence_required(domain_spec) if dimension_evidence else {},
        "dimension_evidence": dimension_evidence,
    }
    next_rank = 1
    for row in candidates:
        next_rank = _attach_one_consumer_row(row, next_rank, ctx)


def _consumer_entity_ref(row: dict[str, Any], node: dict[str, Any], id_property: str) -> None:
    """Lift a namespaced entity_ref onto the row, or drop a bare one."""
    entity_ref = (
        _namespaced_entity_ref(row.get("entity_ref"))
        or _namespaced_entity_ref(node.get("entity_ref"))
        or _namespaced_entity_ref(node.get(id_property))
    )
    if entity_ref is not None:
        row["entity_ref"] = entity_ref
    elif "entity_ref" in row:
        row.pop("entity_ref")


def _consumer_rank_row(row: dict[str, Any], next_rank: int, *, normalized: bool) -> tuple[float | None, int]:
    """Write score, eligibility, rank and score_scale; return the score and the next rank."""
    score = _finite_match_score(row.get("score"))
    # A null or non-finite score is not a zero and is not eligible. Writing
    # it back stops NaN from leaving the row as a number a consumer can rank.
    row["score"] = score
    eligible = score is not None
    row["eligible"] = eligible
    if eligible:
        row["rank"] = next_rank
        next_rank += 1
    else:
        row["rank"] = None
    row["score_scale"] = _match_score_scale(score, normalized=normalized)
    raw_failed = row.get("failed_gates")
    row["failed_gates"] = list(raw_failed) if isinstance(raw_failed, list) else []
    return score, next_rank


def _consumer_absent_sources(row: dict[str, Any], *, knownness_missing: bool) -> set[str]:
    """Dimension names whose source is absent, optionally including unknown knownness."""
    raw_absent = row.get("absent_sources")
    absent = {str(name) for name in raw_absent} if isinstance(raw_absent, list) else set()
    if not knownness_missing:
        return absent
    raw_known = row.get("dimension_known")
    if isinstance(raw_known, dict):
        absent |= {str(name) for name, known in raw_known.items() if known is False}
    return absent


def _consumer_weighted_total(dims: dict[str, Any], weights: dict[str, float], *, weighted: bool) -> float:
    """Sum of weight x value over every projected dimension, including absent ones."""
    if not weighted:
        return 0.0
    total = 0.0
    for name, raw in dims.items():
        if name in {"candidate", "score"}:
            continue
        value = _finite_match_score(raw)
        if value is not None:
            total += value * float(weights.get(str(name), 0.0))
    return total


def _consumer_feature_refs(
    name: str,
    node: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[list[str], Any, bool]:
    """Evidence refs, edge-evidence payload, and whether a reference is required."""
    refs: list[str] = []
    source = ctx["evidence_sources"].get(str(name))
    if source is not None:
        refs = _valid_evidence_refs(node.get(source[0]))
    edge_evidence = (
        (ctx["dimension_evidence"] or {}).get(_candidate_id(node, ctx["id_property"], ""), {}).get(str(name))
    )
    if isinstance(edge_evidence, dict):
        # GR-EVREF B: the Cypher selected, validated and capped these; they join the property refs.
        refs = list(dict.fromkeys([*refs, *(edge_evidence.get("refs") or [])]))
    required = (
        source[1]
        if source is not None
        else bool(isinstance(edge_evidence, dict) and ctx["edge_required"].get(str(name), False))
    )
    return refs, edge_evidence, required


def _consumer_contributions(
    dims: dict[str, Any],
    absent: set[str],
    node: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Feature contributions and the set of dimensions that count as present evidence."""
    contributions: list[dict[str, Any]] = []
    present: set[str] = set()
    for name, raw in dims.items():
        if name in {"candidate", "score"} or str(name) in absent:
            continue
        number = _finite_match_score(raw)
        if number is None:
            continue
        present.add(str(name))
        if ctx["weighted"]:
            number *= float(ctx["weights"].get(str(name), 0.0))
        refs, edge_evidence, required = _consumer_feature_refs(str(name), node, ctx)
        # A required feature without a valid reference; with declared edge evidence, the catalog's
        # evidence_required holds whether or not the entry names a property (Codex P2 on #690).
        if required and not refs:
            present.discard(str(name))
        contribution: dict[str, Any] = {"feature_id": str(name), "contribution": number, "evidence_refs": refs}
        if isinstance(edge_evidence, dict):
            contribution["evidence_refs_dropped"] = int(edge_evidence.get("dropped") or 0)
        contributions.append(contribution)
    return contributions, present


def _attach_one_consumer_row(row: Any, next_rank: int, ctx: dict[str, Any]) -> int:
    """Lift consumer fields onto one match row; return the next eligible rank."""
    if not isinstance(row, dict):
        return next_rank
    node = row.get("candidate")
    node = node if isinstance(node, dict) else {}
    _consumer_entity_ref(row, node, ctx["id_property"])
    score, next_rank = _consumer_rank_row(row, next_rank, normalized=bool(ctx["normalized"]))
    raw_dims = row.get("dimension_scores")
    dims = raw_dims if isinstance(raw_dims, dict) else {}
    absent = _consumer_absent_sources(row, knownness_missing=bool(ctx["knownness_missing"]))
    weighted_total = _consumer_weighted_total(dims, ctx["weights"], weighted=bool(ctx["weighted"]))
    contributions, present = _consumer_contributions(dims, absent, node, ctx)
    if ctx["weighted"]:
        _reconcile_weighted_contributions(contributions, score, weighted_total)
    row["feature_contributions"] = contributions
    row["missing_evidence"] = [name for name in ctx["active_dimensions"] if name not in present]
    capacity = _capacity_evidence(ctx["domain_spec"], ctx["candidate_label"], node, ctx["query"])
    if capacity is not None:
        row["capacity_evidence"] = capacity
    return next_rank


def _candidate_id(candidate: Any, id_property: str, fallback: Any) -> str:
    """Read the declared id off a returned candidate node, falling back to `entity_id`, then `fallback`."""
    if not isinstance(candidate, dict):
        return str(fallback)
    value = candidate.get(id_property)
    if value is None and id_property != _FALLBACK_CANDIDATE_ID_PROPERTY:
        value = candidate.get(_FALLBACK_CANDIDATE_ID_PROPERTY)
    return str(fallback if value is None else value)


def _declared_id_predicate(
    domain_spec: DomainSpec,
    variable: str,
    param: str,
    match_direction: str | None = None,
) -> str | None:
    """RU-002 / CEG-COR-002: a label-scoped candidate-id predicate, or None for legacy.

    Scoped to the candidate label(s) of ``match_direction`` when it names a
    declared direction, else to every declared candidate label, each matched on
    its own declared id property (``_candidate_id_property``):
    ``(c:L1 AND c.p1 = $param) OR (c:L2 AND c.p2 = $param)``. Labels and
    properties pass ``sanitize_label``; the value stays a parameter (C-9).
    Returns None with ``spec_declared_candidate_id`` off or no declared
    candidate label, so the caller keeps its ``{entity_id: $param}`` lookup.
    """
    from engine.config.settings import settings as _id_settings

    if not _id_settings.spec_declared_candidate_id:
        return None
    candidates = domain_spec.matchentities.candidate
    labels = [c.label for c in candidates if match_direction and c.matchdirection == match_direction]
    if not labels:
        labels = [c.label for c in candidates]
    var = sanitize_label(variable)
    key = sanitize_label(param)
    parts: list[str] = []
    for label in dict.fromkeys(labels):
        prop = sanitize_label(_candidate_id_property(domain_spec, label))
        parts.append(f"({var}:{sanitize_label(label)} AND {var}.{prop} = ${key})")
    return " OR ".join(parts) or None


def _weighted_contribution_view(cand: Any, effective_weights: dict[str, float]) -> dict[str, Any]:
    """One candidate's ``weight * value`` map for the weighted monoculture check."""
    raw = cand.get("dimension_scores") if isinstance(cand, dict) else None
    contributions: dict[str, float] = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(value, (int, float)):
                contributions[name] = value * effective_weights.get(name, 1.0)
    return {"dimension_scores": contributions}


def _annotate_one_weighted_confidence(
    cand: Any,
    idx: int,
    mono: dict[Any, dict[str, Any]],
    agreement: dict[Any, dict[str, Any]],
) -> None:
    """Attach weighted-monoculture flags to one candidate row."""
    from engine.scoring.confidence import apply_confidence_flags

    if not isinstance(cand, dict):
        return
    flags: list[str] = []
    detail: dict[str, Any] = {}
    if idx in mono:
        flags.append(mono[idx]["flag"])
        detail["dominant_dimension"] = mono[idx]["dominant_dimension"]
        detail["contribution"] = mono[idx]["contribution"]
    if idx in agreement:
        flags.append(agreement[idx]["flag"])
        detail["dimensional_agreement"] = agreement[idx]["confidence"]
    apply_confidence_flags(cand, flags, detail)


def _annotate_weighted_confidence(
    checker: Any,
    candidates: list[Any],
    effective_weights: dict[str, float],
) -> None:
    """RU-032 / CEG-COR-167: run the W2-03 confidence checks with weighted monoculture.

    The monoculture check measures one dimension's share of the *score*, so it
    is fed ``weight * value`` per dimension (the coefficients the assembler
    emitted). Dimensional agreement compares the raw values and keeps reading
    them, and each row's ``dimension_scores`` stays the raw projection. The
    annotation shape matches ``ConfidenceChecker.annotate_candidates``.
    """
    contribution_views = [_weighted_contribution_view(cand, effective_weights) for cand in candidates]
    mono = {f["candidate_index"]: f for f in checker.check_monoculture(contribution_views)}
    agreement = {f["candidate_index"]: f for f in checker.check_dimensional_agreement(candidates)}
    for idx, cand in enumerate(candidates):
        _annotate_one_weighted_confidence(cand, idx, mono, agreement)


def _apply_pareto_precut(
    results: list[dict[str, Any]],
    domain_spec: DomainSpec,
    *,
    id_property: str,
    top_n: int,
    pool_limit: int,
    constraints_applied: bool = False,
    active_dimensions: list[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """SI-06: decision arbitration on the fetched pool, before the ``top_n`` cut.

    Hard / soft constraints apply to the whole pool first, exactly as the
    post-cut path applies them to the cut list; the survivors are then ordered
    by Pareto front over the declared objectives (``pareto_precut``) and cut.
    """
    from engine.scoring.pareto_integrator import apply_constraint_penalties, pareto_precut

    arbitration = domain_spec.decision_arbitration
    constraint_dicts = _arbitration_constraint_dicts(domain_spec, active_dimensions)
    # ND-ARB: ``constraints_applied`` means the match Cypher already applied them
    # (match_arbitration_in_cypher_enabled); the dormant SI-06 front reorder of
    # the pool is a recorded known exception to D4 and stays as it was.
    stats: dict[str, int] = {}
    if constraint_dicts and not constraints_applied:
        results = apply_constraint_penalties(results, constraint_dicts, stats=stats)
    objectives = arbitration.pareto_config.objectives
    ordered, meta = pareto_precut(
        results,
        [obj.dimension for obj in objectives],
        top_n=top_n,
        pool_limit=pool_limit,
        candidate_id_key=id_property,
        directions={obj.dimension: obj.direction for obj in objectives},
    )
    if constraint_dicts and _unknown_fails_constraint():
        meta["unknown_rejected"] = None if constraints_applied else stats.get("unknown_rejected", 0)
    return ordered, meta


def _precut_rankable_first(
    pool: list[Any],
    top_n: int,
    precut: Callable[[list[Any]], tuple[list[Any], dict[str, Any]]],
) -> tuple[list[Any], dict[str, Any]]:
    """GR-KNOWN with the SI-06 pre-cut: the front reorder and the ``top_n`` cut see rankable rows only.

    Rows the match Cypher marked ``knownness_abstained`` never displace a rankable row: they keep the
    Cypher's order and only fill the slots the pre-cut leaves below ``top_n``.
    """
    abstained = [r for r in pool if isinstance(r, dict) and r.get("knownness_abstained")]
    rankable = [r for r in pool if not (isinstance(r, dict) and r.get("knownness_abstained"))]
    ordered, meta = precut(rankable)
    return [*ordered, *abstained[: max(0, top_n - len(ordered))]], meta


def _unknown_fails_constraint() -> bool:
    from engine.config.settings import settings as _arb_settings

    return bool(_arb_settings.arbitration_unknown_fails_constraint_enabled)


def _arbitration_constraint_dicts(
    domain_spec: DomainSpec, active_dimensions: list[str] | None = None
) -> list[dict[str, Any]]:
    """The declared constraints as the Python pass reads them.

    SCR-03: under ``arbitration_unknown_fails_constraint_enabled`` a constraint on
    a dimension inactive for the direction is dropped, as the Cypher compiler
    drops it: every candidate lacks that value, so "unknown fails" would reject
    them all for a constraint the direction never scores.
    """
    keep = set(active_dimensions) if active_dimensions is not None and _unknown_fails_constraint() else None
    return [
        {
            "dimension": c.dimension,
            "threshold": c.threshold,
            "hard": c.hard,
            "penalty": c.penalty,
        }
        for c in domain_spec.decision_arbitration.constraints
        if keep is None or c.dimension in keep
    ]


def _match_request_as_legacy(tenant: str, payload: dict[str, Any], domain_loader: DomainPackLoader) -> dict[str, Any]:
    """RU-012 / CEG-COR-063 (R1a-DEC-04): admit a contract-versioned MatchRequest.

    A payload without ``contract_version`` is the legacy MatchPayload and is
    returned unchanged. One with it is validated as
    ``engine.models.payloads.MatchRequest`` against the tenant's
    ``DomainContract`` (domain, declared direction, extra=forbid, transport
    fields refused) and mapped onto the legacy keys handle_match reads:
    ``direction`` -> ``match_direction``, ``query.facts`` -> ``query``,
    ``top_n``. Gated by ``match_request_contract_admission``.
    """
    from engine.config.settings import settings as _contract_settings

    if "contract_version" not in payload or not _contract_settings.match_request_contract_admission:
        return payload
    from pydantic import ValidationError as _PydanticValidationError

    from engine.models.payloads import DomainContract, MatchRequest, admit_payload

    contract = DomainContract.from_spec(domain_loader.load_domain(tenant))
    try:
        request = admit_payload(MatchRequest, payload, contract)
    except _PydanticValidationError as exc:
        raise ValidationError(
            f"MatchRequest admission failed: {exc}",
            action="match",
            tenant=tenant,
            detail="RU-012: contract_version payloads are admitted as MatchRequest",
        ) from exc
    return {"query": dict(request.query.facts), "match_direction": request.direction, "top_n": request.top_n}


def _admitted_contract_version(payload: Any) -> str | None:
    """CONTRACT-ENVELOPE: the request's ``contract_version`` when it is admitted as ``MatchRequest``, else None."""
    from engine.config.settings import settings as _contract_settings

    if not _contract_settings.match_request_contract_admission or not isinstance(payload, dict):
        return None
    version = payload.get("contract_version")
    return version if isinstance(version, str) else None


def _match_response_envelope(contract_version: str, domain_spec: DomainSpec) -> dict[str, str]:
    """CONTRACT-ENVELOPE: the draft envelope's identity fields for a contract-form request's response.

    ``contract_version`` echoes the admitted request's; ``domain`` and ``domain_spec_version`` are
    the served spec's ``domain.id`` and ``domain.version``; ``model_version`` is the engine version,
    the one versioned scoring source (no separate scoring-model constant exists).
    """
    from engine import __version__

    return {
        "contract_version": contract_version,
        "domain": domain_spec.domain.id,
        "domain_spec_version": domain_spec.domain.version,
        "model_version": f"ceg-{__version__}",
    }


def _match_evaluation_coordinates(
    tenant: str, served_revision: ServedRevision, request: dict[str, Any]
) -> dict[str, Any]:
    """GAP-4: where a match was evaluated, reproducible from the response alone.

    ``evaluation_id`` is the sha256 of the canonical JSON of (tenant, served spec
    digest, normalized request). Two calls with the same request against the same
    spec revision share it; a different spec revision or request changes it. It
    complements the per-call ``query_id`` and does not replace it.
    """
    spec_digest = f"sha256:{served_revision['sha256']}"
    identity = {"tenant": tenant, "spec_digest": spec_digest, "request": request}
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return {
        "evaluation_id": f"e_{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}",
        "spec_digest": spec_digest,
        "served_revision": dict(served_revision),
    }


def _match_top_n(payload: dict[str, Any]) -> int:
    """Clamp ``top_n`` to [1, 1000]; a non-integer falls back to 10."""
    raw_top_n = payload.get("top_n", 10)
    try:
        return max(1, min(int(raw_top_n), 1000))
    except (TypeError, ValueError):
        return 10


def _match_admit_request(tenant: str, payload: dict[str, Any], domain_loader: DomainPackLoader) -> dict[str, Any]:
    """Admit the match payload, clamp top_n, and optionally validate supplied weights."""
    from engine.config.settings import settings

    request_contract_version = _admitted_contract_version(payload)
    payload = _match_request_as_legacy(tenant, payload, domain_loader)
    query = _require_key(payload, "query", "match", tenant)
    match_direction = _require_key(payload, "match_direction", "match", tenant)
    top_n = _match_top_n(payload)
    weights = payload.get("weights", {})
    strict_weights = bool(settings.match_request_weight_strict_enabled)
    if strict_weights:
        weights = _request_weights_mapping(weights, tenant)
    validate_weights = bool(weights) and (strict_weights or settings.score_clamp_enabled)
    effective_weight_check = bool(settings.match_effective_weight_validation)
    if validate_weights and not effective_weight_check:
        _validate_match_weights(weights, tenant)
    served_revision: ServedRevision | None = None
    if settings.match_evaluation_coordinates_enabled:
        domain_spec, served_revision = domain_loader.load_domain_revision(tenant)
    else:
        domain_spec = domain_loader.load_domain(tenant)
    _enforce_capability(tenant, "match", domain_spec)
    if validate_weights and effective_weight_check:
        weight_merge = ScoringAssembler(domain_spec)
        _validate_match_weights(
            weights,
            tenant,
            effective_weights=weight_merge.merged_request_weights(match_direction, weights),
            known_weightkeys={
                d.weightkey
                for d in domain_spec.scoring.dimensions
                if not (d.matchdirections and match_direction not in d.matchdirections)
            },
        )
    return {
        "request_contract_version": request_contract_version,
        "query": query,
        "match_direction": match_direction,
        "top_n": top_n,
        "weights": weights,
        "domain_spec": domain_spec,
        "served_revision": served_revision,
    }


def _match_backfill_query(domain_spec: DomainSpec, query: dict[str, Any], tenant: str) -> dict[str, Any]:
    """Resolve derived parameters and backfill queryschema defaults plus scoring queryprops."""
    from engine.config.settings import settings as _param_settings

    if _param_settings.query_defaults_before_derived:
        query = {
            **{f.name: f.default for f in domain_spec.queryschema.fields if f.name not in query},
            **query,
        }
    resolver = ParameterResolver(domain_spec)
    try:
        resolved_query = resolver.resolve_parameters(query)
    except ParameterResolutionError as exc:
        raise ValidationError(
            str(exc),
            action="match",
            tenant=tenant,
            detail="Derived parameter resolution failed (W1-05 strict mode)",
        ) from exc
    for field in domain_spec.queryschema.fields:
        if field.name not in resolved_query:
            resolved_query[field.name] = field.default
    for dim in domain_spec.scoring.dimensions:
        if dim.queryprop and dim.queryprop not in resolved_query:
            resolved_query[dim.queryprop] = None
    return resolved_query


def _match_validate_null_gates(
    gate_compiler: GateCompiler, resolved_query: dict[str, Any], match_direction: str, tenant: str
) -> None:
    """W1-03 strict_null_gates pre-pass on the resolved query."""
    from engine.config.settings import settings

    if not settings.strict_null_gates:
        return
    from engine.gates.compiler import UnboundGateParameterError

    try:
        gate_compiler.validate_gates(resolved_query, match_direction=match_direction, reject_unbound=True)
    except UnboundGateParameterError as exc:
        raise ValidationError(
            str(exc),
            action="match",
            tenant=tenant,
            detail="W1-03 strict_null_gates: undeclared or required gate parameter is null",
        ) from exc


async def _match_prepare_compilers(
    tenant: str,
    admitted: dict[str, Any],
    gate_compiler: GateCompiler,
    traversal_assembler: TraversalAssembler,
    scoring_assembler: ScoringAssembler,
) -> dict[str, Any]:
    """Compliance, query resolution, gate/traversal/scoring compilation."""
    from engine.config.settings import settings

    domain_spec = admitted["domain_spec"]
    query = admitted["query"]
    match_direction = admitted["match_direction"]
    compliance = _get_compliance_engine(domain_spec)
    if compliance.enabled:
        compliance.validate_gates(domain_spec.gates, tenant=tenant)
        compliance.validate_scoring(domain_spec.scoring.dimensions, tenant=tenant)
        query = compliance.check_match_request(
            tenant=tenant,
            query=query,
            match_direction=match_direction,
        )
    resolved_query = _match_backfill_query(domain_spec, query, tenant)
    parameter_groups: dict[str, dict[str, Any]] = {}
    if settings.match_parameter_groups_enabled:
        resolved_query, parameter_groups = resolve_parameter_groups(domain_spec, resolved_query, match_direction)
    _match_validate_null_gates(gate_compiler, resolved_query, match_direction, tenant)
    where_clause = gate_compiler.compile_all_gates(match_direction)
    traversal_clauses = traversal_assembler.assemble_traversal(match_direction)
    if _feedback_effective(domain_spec) and domain_spec.feedbackloop.signal_weights.enabled:
        await scoring_assembler.load_learned_weights()
    scoring_clause, pareto_metadata = scoring_assembler.assemble_scoring_clause(match_direction, admitted["weights"])
    candidate_labels = [c.label for c in domain_spec.matchentities.candidate if c.matchdirection == match_direction]
    if not candidate_labels:
        raise ValidationError(
            f"No candidate entity for direction {match_direction!r}",
            action="match",
            tenant=tenant,
        )
    return {
        **admitted,
        "compliance": compliance,
        "resolved_query": resolved_query,
        "parameter_groups": parameter_groups,
        "gate_compiler": gate_compiler,
        "where_clause": where_clause,
        "traversal_clauses": traversal_clauses,
        "scoring_assembler": scoring_assembler,
        "scoring_clause": scoring_clause,
        "pareto_metadata": pareto_metadata,
        "applied_weights": scoring_assembler.last_effective_weights,
        "candidate_labels": candidate_labels,
    }


def _match_projection_state(ctx: dict[str, Any]) -> dict[str, Any]:
    """Dimension projection aliases and knownness map for the match RETURN."""
    from engine.config.settings import settings as _match_settings

    scoring_assembler = ctx["scoring_assembler"]
    project_dimensions = bool(_match_settings.match_dimension_projection)
    dim_projection = ""
    dim_aliases: list[str] = []
    absent_expr = scoring_assembler.absent_sources_expr()
    known_map = scoring_assembler.dimension_known_projection() if project_dimensions else None
    known_projection = f", {known_map} AS dimension_known" if known_map is not None else ""
    if project_dimensions:
        dim_aliases = [sanitize_label(name) for name in scoring_assembler.last_active_dimension_names]
        dim_map = ", ".join(f"{alias}: {alias}" for alias in dim_aliases)
        dim_projection = f"{{{dim_map}}} AS dimension_scores"
    return {
        "project_dimensions": project_dimensions,
        "dim_projection": dim_projection,
        "dim_aliases": dim_aliases,
        "absent_expr": absent_expr,
        "known_map": known_map,
        "known_projection": known_projection,
    }


def _match_tiebreak_orders(ctx: dict[str, Any], projection: dict[str, Any]) -> tuple[str, str]:
    """ORDER BY clauses for the final cut and the path collapse."""
    from engine.config.settings import settings as _match_settings

    final_order = "ORDER BY score DESC"
    collapse_order = "ORDER BY score DESC"
    if not _match_settings.match_candidate_tiebreak_enabled:
        return final_order, collapse_order
    domain_spec = ctx["domain_spec"]
    candidate_label = ctx["candidate_labels"][0]
    identity = _declared_candidate_identity(domain_spec, candidate_label)
    if identity is not None:
        final_order += f", candidate.{sanitize_label(identity)} ASC"
    else:
        declared_ids = tuple(
            sorted(
                {
                    e.idproperty
                    for e in (domain_spec.sync.endpoints if domain_spec.sync else [])
                    if e.targetnode == candidate_label and e.idproperty
                }
            )
        )
        _warn_unordered_ties(
            domain_spec.domain.id,
            str(domain_spec.domain.version),
            ctx["match_direction"],
            candidate_label,
            declared_ids,
        )
    if projection["project_dimensions"]:
        collapse_order += "".join(f", dimension_scores.{alias} DESC" for alias in projection["dim_aliases"])
    return final_order, collapse_order


def _match_return_line(projection: dict[str, Any], collapse_order: str) -> str:
    """RETURN / collapse clause for one match query."""
    from engine.config.settings import settings as _match_settings

    if _match_settings.match_collapse_traversal_rows:
        if projection["project_dimensions"]:
            row_projection = (
                f"WITH candidate, score, {projection['dim_projection']}{projection['known_projection']}, "
                f"{projection['absent_expr']} AS absent_sources\n"
            )
            known_field = ", dimension_known: dimension_known" if projection["known_projection"] else ""
            best_row = (
                f"{{score: score, dimension_scores: dimension_scores, absent_sources: absent_sources{known_field}}}"
            )
            return_line = (
                "RETURN candidate, best.score AS score, best.dimension_scores AS dimension_scores, "
                "best.absent_sources AS absent_sources"
                + (", best.dimension_known AS dimension_known" if known_field else "")
                + "\n"
            )
        else:
            row_projection = "WITH candidate, score\n"
            best_row = "{score: score}"
            return_line = "RETURN candidate, best.score AS score\n"
        return (
            row_projection
            + f"{collapse_order}\n"
            + f"WITH candidate, head(collect({best_row})) AS best\n"
            + return_line
        )
    if projection["project_dimensions"]:
        return (
            f"RETURN candidate, score, {projection['dim_projection']}{projection['known_projection']}, "
            f"{projection['absent_expr']} AS absent_sources\n"
        )
    return "RETURN candidate, score\n"


def _match_knownness_columns(
    ctx: dict[str, Any], projection: dict[str, Any], return_line: str, final_order: str
) -> tuple[str, str, dict[str, Any], bool]:
    """Knownness coverage / abstention columns appended to the RETURN."""
    from engine.config.settings import settings as _match_settings

    knownness_params: dict[str, Any] = {}
    knownness_on = bool(
        _match_settings.match_knownness_coverage_enabled or _match_settings.match_knownness_abstain_enabled
    )
    if not (knownness_on and projection["project_dimensions"] and projection["known_map"] is not None):
        return return_line, final_order, knownness_params, knownness_on
    known_ref = "best.dimension_known" if _match_settings.match_collapse_traversal_rows else projection["known_map"]
    taken = {
        *ctx["resolved_query"],
        *ctx["gate_compiler"].last_query_params,
        *ctx["scoring_assembler"].last_query_params,
        "top_n",
    }
    weights_param = _unbound_param_name("knownness_weights", taken)
    knownness_params[weights_param] = [
        [name, abs(float(weight))]
        for name, weight in sorted(ctx["scoring_assembler"].last_effective_weights.items())
        if abs(float(weight)) > 0.0
    ]
    total = f"reduce(t = 0.0, p IN ${weights_param} | t + p[1])"
    known = (
        f"reduce(k = 0.0, p IN ${weights_param} | "
        f"k + CASE WHEN coalesce({known_ref}[p[0]], false) THEN p[1] ELSE 0.0 END)"
    )
    fraction = f"CASE WHEN {total} > 0 THEN {known} / {total} ELSE null END"
    columns = f", {fraction} AS known_weight_fraction"
    if _match_settings.match_knownness_abstain_enabled:
        max_param = _unbound_param_name("knownness_max_unknown", taken | {weights_param})
        knownness_params[max_param] = float(_match_settings.match_knownness_max_unknown_weight)
        columns += f", coalesce(1.0 - ({fraction}) > ${max_param} + 1.0e-9, false) AS knownness_abstained"
        final_order = final_order.replace("ORDER BY ", "ORDER BY knownness_abstained ASC, ", 1)
    return return_line.rstrip("\n") + columns + "\n", final_order, knownness_params, knownness_on


def _match_gate_row_boundary(traversal_clauses: list[str], *, domain_id: str) -> str:
    """``WITH *`` so gates filter rows after OPTIONAL MATCH / withdrawn-edge WHEREs."""
    from engine.config.settings import settings as _match_settings

    gate_row_boundary = "WITH *\n" if _match_settings.gate_where_row_scope else ""
    if not gate_row_boundary and traversal_clauses and withdrawn_edges_excluded(domain_id):
        gate_row_boundary = "WITH *\n"
    return gate_row_boundary


def _match_precut_limit(domain_spec: DomainSpec, top_n: int) -> tuple[bool, int]:
    """Whether Pareto pre-cut is active, and the LIMIT the query should fetch."""
    from engine.config.settings import settings as _match_settings

    arbitration_spec = domain_spec.decision_arbitration
    precut_active = bool(
        _match_settings.pareto_precut_enabled and arbitration_spec.enabled and arbitration_spec.pareto_config.objectives
    )
    fetch_limit = top_n
    if precut_active:
        from engine.scoring.pareto_integrator import precut_pool_limit

        fetch_limit = precut_pool_limit(top_n)
    # Joint selection binds the same bounded pool. Pre-cut takes precedence when both are on.
    if _match_settings.joint_selection_enabled and not precut_active:
        from engine.scoring.pareto_integrator import precut_pool_limit

        fetch_limit = precut_pool_limit(top_n)
    return precut_active, fetch_limit


def _match_arbitration_clause(ctx: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
    """Cypher arbitration WHERE / penalty WITH, when in-query arbitration is on."""
    from engine.config.settings import settings as _match_settings

    arbitration_in_cypher = bool(_match_settings.match_arbitration_in_cypher_enabled)
    if not arbitration_in_cypher:
        return False, "", {}
    scoring_assembler = ctx["scoring_assembler"]
    active_dims = scoring_assembler.last_active_dimension_names
    reserved = {
        *ctx["resolved_query"],
        *ctx["gate_compiler"].last_query_params,
        *scoring_assembler.last_query_params,
        "top_n",
    }
    known_aliases = scoring_assembler.last_dimension_known_aliases
    hard_predicate, soft_factor, arbitration_params = _arbitration_constraint_cypher(
        ctx["domain_spec"], active_dims, reserved, known_aliases
    )
    arbitration_clause = ""
    if hard_predicate:
        arbitration_clause += f"WHERE {hard_predicate}\n"
    if soft_factor:
        passthrough = "".join(f", {sanitize_label(name)}" for name in active_dims)
        passthrough += "".join(f", {sanitize_label(alias)}" for alias in known_aliases.values())
        penalised = f"score * {soft_factor}"
        if _match_settings.arbitration_unknown_fails_constraint_enabled:
            penalised = f"CASE WHEN {penalised} < score THEN {penalised} ELSE score END"
        arbitration_clause += f"WITH candidate{passthrough}, {penalised} AS score\n"
    return True, arbitration_clause, arbitration_params


def _match_compile_query(ctx: dict[str, Any]) -> dict[str, Any]:
    """Assemble the gate-then-score Cypher and the parameters it binds."""
    from engine.config.settings import settings as _match_settings

    projection = _match_projection_state(ctx)
    final_order, collapse_order = _match_tiebreak_orders(ctx, projection)
    return_line = _match_return_line(projection, collapse_order)
    return_line, final_order, knownness_params, knownness_on = _match_knownness_columns(
        ctx, projection, return_line, final_order
    )
    gate_row_boundary = _match_gate_row_boundary(ctx["traversal_clauses"], domain_id=ctx["domain_spec"].domain.id)
    precut_active, fetch_limit = _match_precut_limit(ctx["domain_spec"], ctx["top_n"])
    arbitration_in_cypher, arbitration_clause, arbitration_params = _match_arbitration_clause(ctx)
    edge_evidence = (
        _edge_evidence_summary_expression(
            ctx["domain_spec"],
            ctx["gate_compiler"],
            ctx["match_direction"],
            ctx["traversal_clauses"],
            ctx["where_clause"],
        )
        if _match_settings.match_edge_evidence_refs_enabled
        else None
    )
    tail = f"{final_order}\n" + "LIMIT $top_n"
    fact_plan = _fact_plan(ctx["domain_spec"], ctx["gate_compiler"], ctx["match_direction"], ctx["candidate_labels"][0])
    reports = [f"{edge_evidence} AS evidence_ref_summary"] if edge_evidence is not None else []
    if fact_plan is not None:
        reports.append(f"{facts.facts_expression(fact_plan)} AS {facts.RAW_KEY}")
    if reports:
        head, _, projected = return_line.rpartition("RETURN ")
        return_line = f"{head}WITH {projected}"
        tail += f"\nRETURN *, {', '.join(reports)}\n{final_order}"
    cypher = (
        f"MATCH (candidate:{sanitize_label(ctx['candidate_labels'][0])})\n"
        + "\n".join(ctx["traversal_clauses"])
        + "\n"
        + gate_row_boundary
        + f"WHERE {ctx['where_clause']}\n"
        + f"{ctx['scoring_clause']}\n"
        + arbitration_clause
        + return_line
        + tail
    )
    return {
        **ctx,
        "project_dimensions": projection["project_dimensions"],
        "knownness_on": knownness_on,
        "knownness_params": knownness_params,
        "gate_row_boundary": gate_row_boundary,
        "precut_active": precut_active,
        "fetch_limit": fetch_limit,
        "arbitration_in_cypher": arbitration_in_cypher,
        "arbitration_params": arbitration_params,
        "edge_evidence": edge_evidence,
        "fact_plan": fact_plan,
        "cypher": cypher,
    }


def _match_query_bindings(ctx: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Bind match-query parameters, including optional evidence-ref placeholders."""
    from engine.config.settings import settings as _match_settings

    parameters = {
        **ctx["resolved_query"],
        "top_n": ctx["fetch_limit"],
        **ctx["gate_compiler"].last_query_params,
        **ctx["scoring_assembler"].last_query_params,
        **ctx["arbitration_params"],
        **ctx["knownness_params"],
    }
    if ctx["fact_plan"] is not None:
        parameters |= ctx["fact_plan"].parameters
    cypher = ctx["cypher"]
    if ctx["edge_evidence"] is not None:
        from engine.models.payloads import ENTITY_REF_PATTERN

        pattern_param = _unbound_param_name("ev_pattern", set(parameters))
        parameters[pattern_param] = ENTITY_REF_PATTERN
        cap_param = _unbound_param_name("ev_cap", set(parameters) | {pattern_param})
        parameters[cap_param] = int(_match_settings.match_edge_evidence_refs_limit)
        cypher = cypher.replace("{ev_pattern}", pattern_param).replace("{ev_cap}", cap_param)
    return cypher, parameters


def _match_apply_precut(results: list[Any], ctx: dict[str, Any]) -> tuple[list[Any], dict[str, Any] | None]:
    """SI-06 Pareto pre-cut of the fetched pool down to top_n."""
    from engine.config.settings import settings as _match_settings

    if not (ctx["precut_active"] and results):
        return results, None
    precut_id_property = _candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0])

    def _precut(pool: list[Any]) -> tuple[list[Any], dict[str, Any]]:
        return _apply_pareto_precut(
            pool,
            ctx["domain_spec"],
            id_property=precut_id_property,
            top_n=ctx["top_n"],
            pool_limit=ctx["fetch_limit"],
            constraints_applied=ctx["arbitration_in_cypher"],
            active_dimensions=ctx["scoring_assembler"].last_active_dimension_names,
        )

    if _match_settings.match_knownness_abstain_enabled:
        return _precut_rankable_first(list(results), ctx["top_n"], _precut)
    return _precut(list(results))


def _pareto_dimension_scores(row: dict[str, Any], *, project_dimensions: bool) -> dict[str, float]:
    """Numeric dimension scores Pareto reads off one match row."""
    projected = row.get("dimension_scores") if project_dimensions else None
    source = projected if isinstance(projected, dict) else row
    return {k: float(v) for k, v in source.items() if k not in ("candidate", "score") and isinstance(v, (int, float))}


def _match_apply_joint(results: list[Any], ctx: dict[str, Any]) -> list[Any]:
    """Optional joint selection on the fetched pool. Pre-cut takes precedence."""
    from engine.config.settings import settings as _match_settings

    if ctx["precut_active"] or not results or not _match_settings.joint_selection_enabled:
        return results
    from engine.scoring.joint_selection import select_rows

    selected, _joint_record = select_rows(
        list(results),
        id_key=_candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0]),
        top_n=ctx["top_n"],
        time_limit=_match_settings.joint_selection_time_limit_seconds,
        budgets=_match_settings.joint_selection_budgets,
        exclusion_property=_match_settings.joint_selection_exclusion_property,
        prerequisite_property=_match_settings.joint_selection_prerequisite_property,
    )
    return selected


def _match_pareto_front(results: list[Any], ctx: dict[str, Any], id_property: str) -> Any:
    """Recompute Pareto front metadata from the returned rows."""
    from engine.config.settings import settings as _settings
    from engine.scoring.pareto import ParetoCandidate

    if not _settings.pareto_enabled:
        return ctx["pareto_metadata"]
    pareto_candidates_input = [
        ParetoCandidate(
            candidate_id=_candidate_id(r.get("candidate", {}), id_property, i),
            dimension_scores=_pareto_dimension_scores(r, project_dimensions=bool(ctx["project_dimensions"])),
        )
        for i, r in enumerate(results)
        if not (isinstance(r, dict) and r.get("knownness_abstained"))
    ]
    _, pareto_metadata = ctx["scoring_assembler"].assemble_scoring_clause(
        ctx["match_direction"], ctx["weights"], pareto_candidates=pareto_candidates_input
    )
    return pareto_metadata


def _match_python_arbitration(
    results: list[Any], ctx: dict[str, Any], pareto_metadata: Any, id_property: str
) -> tuple[list[Any], Any]:
    """Python constraint penalties and Pareto filter when pre-cut did not already apply them."""
    from engine.config.settings import settings as _settings
    from engine.scoring.pareto_integrator import apply_constraint_penalties, apply_pareto_filter

    domain_spec = ctx["domain_spec"]
    constraint_dicts = _arbitration_constraint_dicts(domain_spec, ctx["scoring_assembler"].last_active_dimension_names)
    constraint_stats: dict[str, int] = {}
    if constraint_dicts and not ctx["arbitration_in_cypher"]:
        results = apply_constraint_penalties(list(results), constraint_dicts, stats=constraint_stats)
    arb_config = domain_spec.decision_arbitration.pareto_config
    arb_dims = [obj.dimension for obj in arb_config.objectives]
    if arb_dims and len(results) > 1:
        arb_pareto = apply_pareto_filter(
            results,
            arb_dims,
            candidate_id_key=id_property,
            directions={obj.dimension: obj.direction for obj in arb_config.objectives},
            front_size_limit=arb_config.front_size_limit,
        )
        if pareto_metadata is None:
            pareto_metadata = {}
        pareto_metadata["arbitration"] = {
            "frontsize": arb_pareto["frontsize"],
            "pruned_pct": arb_pareto["pruned_pct"],
            "nondominated_ids": arb_pareto["nondominated"],
        }
        if _settings.arbitration_objective_direction:
            pareto_metadata["arbitration"]["trimmed_ids"] = arb_pareto["trimmed"]
    if constraint_dicts and _unknown_fails_constraint():
        if pareto_metadata is None:
            pareto_metadata = {}
        pareto_metadata.setdefault("arbitration", {})["unknown_rejected"] = (
            None if ctx["arbitration_in_cypher"] else constraint_stats.get("unknown_rejected", 0)
        )
    return results, pareto_metadata


def _match_rank_results(results: list[Any], ctx: dict[str, Any]) -> tuple[list[Any], Any]:
    """Pre-cut, Pareto front, and Python arbitration after the match query."""
    results, precut_meta = _match_apply_precut(results, ctx)
    results = _match_apply_joint(results, ctx)
    pareto_metadata = ctx["pareto_metadata"]
    if not results:
        return results, pareto_metadata
    id_property = _candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0])
    pareto_metadata = _match_pareto_front(results, ctx, id_property)
    if precut_meta is not None:
        if pareto_metadata is None:
            pareto_metadata = {}
        pareto_metadata["arbitration"] = precut_meta
        return results, pareto_metadata
    if ctx["domain_spec"].decision_arbitration.enabled:
        results, pareto_metadata = _match_python_arbitration(results, ctx, pareto_metadata, id_property)
    return results, pareto_metadata


def _finite_scores_on_rows(candidates_out: list[Any]) -> list[float]:
    """Rewrite each row's score to a finite float or None; return the finite values."""
    finite_scores: list[float] = []
    for cand in candidates_out:
        if not isinstance(cand, dict):
            continue
        finite = _finite_match_score(cand.get("score"))
        if finite is None:
            cand["score"] = None
            continue
        cand["score"] = finite
        finite_scores.append(finite)
    return finite_scores


def _scale_score_range(candidates_out: list[Any], raw_min: float, score_range: float) -> bool:
    """Min-max scale finite scores; return whether any score changed."""
    changed = False
    for cand in candidates_out:
        if isinstance(cand, dict) and isinstance(cand.get("score"), (int, float)):
            scaled = round((cand["score"] - raw_min) / score_range, 6)
            changed = changed or not _same_score(cast("float", scaled), cast("float", cand["score"]))
            cand["score"] = scaled
    return changed


def _promote_lone_score(candidates_out: list[Any]) -> bool:
    """Promote a singleton finite score to 1.0; return whether any score changed."""
    changed = False
    for cand in candidates_out:
        if isinstance(cand, dict) and isinstance(cand.get("score"), (int, float)):
            if not _same_score(cast("float", cand["score"]), 1.0):
                cand["score"] = 1.0
                changed = True
    return changed


def _normalize_finite_scores(
    candidates_out: list[Any], finite_scores: list[float], scoring_meta: dict[str, Any]
) -> None:
    """Min-max normalize finite scores, promoting a lone finite score to 1.0."""
    raw_max = scoring_meta["raw_max"]
    raw_min = scoring_meta["raw_min"]
    score_range = raw_max - raw_min
    if score_range > 0:
        scoring_meta["normalization_applied"] = _scale_score_range(candidates_out, raw_min, score_range)
        return
    if len(finite_scores) == 1:
        scoring_meta["normalization_applied"] = _promote_lone_score(candidates_out)
        return
    scoring_meta["normalization_applied"] = False


def _match_normalize_scores(candidates_out: list[Any], scoring_meta: dict[str, Any]) -> None:
    """W2-04 score normalization and optional null-to-zero rewrite."""
    from engine.config.settings import settings as _w2_settings

    if not candidates_out:
        scoring_meta["raw_max"] = 0.0
        scoring_meta["raw_min"] = 0.0
        return
    finite_scores = _finite_scores_on_rows(candidates_out)
    if finite_scores:
        scoring_meta["raw_max"] = max(finite_scores)
        scoring_meta["raw_min"] = min(finite_scores)
    else:
        scoring_meta["raw_max"] = 0.0
        scoring_meta["raw_min"] = 0.0
    if _w2_settings.score_normalize and finite_scores:
        _normalize_finite_scores(candidates_out, finite_scores, scoring_meta)
    if not _w2_settings.null_score_ineligible_enabled:
        for cand in candidates_out:
            if isinstance(cand, dict) and cand.get("score") is None:
                cand["score"] = 0.0


def _backfill_dimension_scores(candidates_out: list[Any], dim_names: list[str]) -> None:
    """Copy per-dimension aliases onto ``dimension_scores`` when the projection is absent."""
    for candidate in candidates_out:
        if not isinstance(candidate, dict) or candidate.get("dimension_scores"):
            continue
        dim_scores: dict[str, float] = {}
        for name in dim_names:
            if name in candidate:
                dim_scores[name] = candidate[name]
        if dim_scores:
            candidate["dimension_scores"] = dim_scores


def _match_confidence(candidates_out: list[Any], ctx: dict[str, Any]) -> list[Any]:
    """W2-03 confidence checks, weighted or raw monoculture."""
    from engine.config.settings import settings as _w2_settings

    if not _w2_settings.confidence_check_enabled:
        return candidates_out
    _backfill_dimension_scores(candidates_out, ctx["scoring_assembler"].last_active_dimension_names)
    from engine.scoring.confidence import ConfidenceChecker

    checker = ConfidenceChecker(
        monoculture_threshold=_w2_settings.monoculture_threshold,
        ensemble_max_divergence=_w2_settings.ensemble_max_divergence,
    )
    if _w2_settings.monoculture_weighted_contribution:
        _annotate_weighted_confidence(checker, candidates_out, ctx["scoring_assembler"].last_effective_weights)
        return candidates_out
    return checker.annotate_candidates(candidates_out)


async def _match_causal_explanations(graph_driver: GraphDriver, candidates_out: list[Any], ctx: dict[str, Any]) -> None:
    """Attach BFS causal explanations when the domain enables the causal subgraph."""
    domain_spec = ctx["domain_spec"]
    if not (domain_spec.causal.enabled and candidates_out):
        return
    from engine.causal.serializer import CausalSubgraphSerializer

    serializer = CausalSubgraphSerializer(graph_driver, domain_spec)
    candidate_label = ctx["candidate_labels"][0]
    id_property = _candidate_id_property(domain_spec, candidate_label)
    for candidate in candidates_out:
        if not isinstance(candidate, dict):
            continue
        cand = candidate.get("candidate", {})
        entity_id = _candidate_id(cand, id_property, "") if isinstance(cand, dict) else ""
        if not entity_id:
            continue
        candidate["match_explanation"] = await serializer.serialize_neighborhood(
            node_id=entity_id,
            node_label=candidate_label,
            max_depth=min(domain_spec.causal.chain_depth_limit, 2),
            id_property=id_property,
        )


def _lift_edge_evidence_refs(candidates_out: list[Any]) -> None:
    """Lift Cypher-selected evidence refs onto each match row."""
    for row in candidates_out:
        if not isinstance(row, dict):
            continue
        summary = row.pop("evidence_ref_summary", None)
        summary = summary if isinstance(summary, dict) else {}
        row["evidence_refs"] = list(summary.get("refs") or [])
        row["evidence_refs_dropped"] = int(summary.get("dropped") or 0)


async def _match_consumer_annotations(
    graph_driver: GraphDriver,
    candidates_out: list[Any],
    ctx: dict[str, Any],
    scoring_meta: dict[str, Any],
    tenant: str,
) -> tuple[list[Any], dict[str, dict[str, Any]]]:
    """Dimension evidence, consumer fields, conflict markers and null-pass gates."""
    from engine.config.settings import settings as _w2_settings

    dimension_evidence: dict[str, dict[str, Any]] = {}
    if candidates_out and _w2_settings.match_dimension_evidence_edges_enabled:
        dimension_evidence = await _dimension_evidence(
            graph_driver,
            ctx["domain_spec"],
            ctx["candidate_labels"][0],
            list(ctx["scoring_assembler"].last_active_dimension_names),
            candidates_out,
            tenant=tenant,
        )
    if ctx["edge_evidence"] is not None:
        _lift_edge_evidence_refs(candidates_out)
    if candidates_out and _w2_settings.match_consumer_contract_enabled:
        _attach_match_consumer_fields(
            candidates_out,
            id_property=_candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0]),
            active_dimensions=list(ctx["scoring_assembler"].last_active_dimension_names),
            normalized=bool(scoring_meta["normalization_applied"]),
            domain_spec=ctx["domain_spec"],
            query=ctx["resolved_query"],
            candidate_label=ctx["candidate_labels"][0],
            effective_weights=ctx["scoring_assembler"].last_effective_weights,
            dimension_evidence=dimension_evidence,
        )
    evidence_gap_plan: EvidenceGapPlan | None = None
    if _w2_settings.match_consumer_contract_enabled and _w2_settings.match_evidence_gap_fields_enabled:
        # WP2.1: resolved once from the compilers that built this match; the excluded rows below reuse it.
        # The priority weighs each dimension by the coefficient this match's score expression applied
        # (request override, learned adjustment), whether or not evaluation coordinates report it.
        evidence_gap_plan = build_evidence_gap_plan(
            ctx["domain_spec"],
            ctx["scoring_assembler"],
            ctx["gate_compiler"],
            candidate_label=ctx["candidate_labels"][0],
            match_direction=ctx["match_direction"],
            active_dimensions=ctx["scoring_assembler"].last_active_dimension_names,
            resolved_query=ctx["resolved_query"],
            effective_weights=ctx["applied_weights"],
        )
        _attach_evidence_gaps(candidates_out, evidence_gap_plan)
    if (
        candidates_out
        and _w2_settings.match_consumer_contract_enabled
        and _w2_settings.match_consumer_conflicting_evidence_enabled
    ):
        _attach_conflicting_evidence(candidates_out, ctx["domain_spec"], ctx["candidate_labels"][0])
    if candidates_out and _w2_settings.match_null_pass_gate_marker_enabled:
        _attach_null_passed_gates(candidates_out, ctx["gate_compiler"].last_null_pass_candidate_props)
    return candidates_out, dimension_evidence


def _match_ranked_count(candidates_out: list[Any], *, knownness_on: bool) -> int:
    """Count ranked rows, excluding abstentions when that flag is on."""
    from engine.config.settings import settings as _w2_settings

    if knownness_on:
        _apply_knownness(
            candidates_out,
            coverage=bool(_w2_settings.match_knownness_coverage_enabled),
            abstain=bool(_w2_settings.match_knownness_abstain_enabled),
        )
    ranked_count = len(candidates_out)
    if _w2_settings.match_knownness_abstain_enabled:
        ranked_count = sum(1 for row in candidates_out if not (isinstance(row, dict) and row.get("abstained")))
    return ranked_count


async def _match_exclusion_diagnostics(
    graph_driver: GraphDriver,
    candidates_out: list[Any],
    ctx: dict[str, Any],
    scoring_meta: dict[str, Any],
    tenant: str,
    *,
    evidence_gap_plan: EvidenceGapPlan | None = None,
) -> list[Any]:
    """Append gate-exclusion diagnostic rows that are not already ranked."""
    from engine.config.settings import settings as _w2_settings

    if not _w2_settings.match_gate_exclusion_diagnostics_enabled:
        return candidates_out
    try:
        excluded_rows = await _gate_exclusion_rows(
            graph_driver,
            ctx["domain_spec"],
            match_direction=ctx["match_direction"],
            candidate_label=ctx["candidate_labels"][0],
            traversal_clauses=ctx["traversal_clauses"],
            gate_row_boundary=ctx["gate_row_boundary"],
            resolved_query=ctx["resolved_query"],
            id_property=_candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0]),
            active_dimensions=list(ctx["scoring_assembler"].last_active_dimension_names),
            normalized=bool(scoring_meta["normalization_applied"]),
            limit=int(_w2_settings.match_gate_exclusion_diagnostics_limit),
            evidence_gap_plan=evidence_gap_plan,
        )
    # broad-except retained (#642): any diagnostics failure is logged and becomes ExecutionError (failure contract)
    except Exception as exc:
        logger.exception("Gate exclusion diagnostics failed for tenant=%s", tenant)
        raise ExecutionError(
            "Gate exclusion diagnostics failed",
            action="match",
            tenant=tenant,
            detail="Query execution error",
        ) from exc
    id_property = _candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0])
    ranked_ids = {
        row["candidate"].get(id_property)
        for row in candidates_out
        if isinstance(row, dict) and isinstance(row.get("candidate"), dict)
    }
    return [
        *candidates_out,
        *(row for row in excluded_rows if row["candidate"].get(id_property) not in ranked_ids),
    ]


def _match_success_response(
    tenant: str,
    ctx: dict[str, Any],
    candidates_out: list[Any],
    ranked_count: int,
    execution_time_ms: float,
    *,
    scoring_meta: dict[str, Any],
    pareto_metadata: Any,
    evidence_gap_plan: EvidenceGapPlan | None = None,
) -> dict[str, Any]:
    """Assemble the match success payload, including flag-gated additive keys."""
    from engine.config.settings import settings

    response: dict[str, Any] = {
        "status": "success",
        "candidates": candidates_out,
        "query_id": f"q_{uuid.uuid4().hex[:12]}",
        "match_direction": ctx["match_direction"],
        "direction": ctx["match_direction"],
        "total_candidates": ranked_count,
        "execution_time_ms": round(execution_time_ms, 2),
        "scoring_meta": scoring_meta,
    }
    if evidence_gap_plan is not None:
        # WP2.1: the request fields that resolved to null, once for the match (rows carry the candidate side).
        response["query_evidence_gaps"] = query_evidence_gaps(evidence_gap_plan)
    if ctx["parameter_groups"]:
        response["parameter_groups"] = ctx["parameter_groups"]
    if settings.outcome_evaluation_binding_enabled:
        response["match_id"] = response["query_id"]
    if ctx["served_revision"] is not None:
        response["evaluation"] = _match_evaluation_coordinates(
            tenant,
            ctx["served_revision"],
            {
                "match_direction": ctx["match_direction"],
                "query": ctx["resolved_query"],
                "top_n": ctx["top_n"],
                "weights": ctx["weights"],
            },
        )
    if pareto_metadata:
        response["pareto"] = pareto_metadata
    if settings.match_response_contract_envelope_enabled and isinstance(ctx["request_contract_version"], str):
        response.update(_match_response_envelope(ctx["request_contract_version"], ctx["domain_spec"]))
    return response


async def handle_match(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Gate-then-score graph traversal."""
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "match")
    start_time = time.monotonic()

    admitted = _match_admit_request(tenant, payload, domain_loader)
    domain_spec = admitted["domain_spec"]
    gate_compiler = GateCompiler(domain_spec)
    traversal_assembler = TraversalAssembler(domain_spec)
    scoring_assembler = ScoringAssembler(domain_spec, graph_driver=graph_driver)
    ctx = await _match_prepare_compilers(
        tenant,
        admitted,
        gate_compiler,
        traversal_assembler,
        scoring_assembler,
    )
    ctx = _match_compile_query(ctx)
    cypher, parameters = _match_query_bindings(ctx)
    ended_before = await _fact_read(graph_driver, ctx, tenant, facts.ended_query)
    try:
        results = await graph_driver.execute_query(
            cypher=cypher,
            parameters=parameters,
            database=ctx["domain_spec"].domain.id,
        )
    # broad-except retained (#642): any match-query failure is logged and becomes ExecutionError (failure contract)
    except Exception as exc:
        logger.exception("Match query failed for tenant=%s", tenant)
        raise ExecutionError(
            "Match query execution failed",
            action="match",
            tenant=tenant,
            detail="Query execution error",
        ) from exc
    results, pareto_metadata = _match_rank_results(results, ctx)
    execution_time_ms = (time.monotonic() - start_time) * 1000

    from engine.config.settings import settings as _w2_settings

    candidates_out = list(results)
    dimension_evidence: dict[str, dict[str, Any]] = {}
    if candidates_out and _w2_settings.match_dimension_evidence_edges_enabled:
        dimension_evidence = await _dimension_evidence(
            graph_driver,
            ctx["domain_spec"],
            ctx["candidate_labels"][0],
            list(ctx["scoring_assembler"].last_active_dimension_names),
            candidates_out,
            tenant=tenant,
        )
    scoring_meta: dict[str, Any] = {
        "weights_used": ctx["applied_weights"] if ctx["served_revision"] is not None else ctx["weights"],
        "normalization_applied": False,
    }
    _match_normalize_scores(candidates_out, scoring_meta)
    candidates_out = _match_confidence(candidates_out, ctx)
    await _match_causal_explanations(graph_driver, candidates_out, ctx)
    if ctx["edge_evidence"] is not None:
        _lift_edge_evidence_refs(candidates_out)
    if candidates_out and _w2_settings.match_consumer_contract_enabled:
        _attach_match_consumer_fields(
            candidates_out,
            id_property=_candidate_id_property(ctx["domain_spec"], ctx["candidate_labels"][0]),
            active_dimensions=list(ctx["scoring_assembler"].last_active_dimension_names),
            normalized=bool(scoring_meta["normalization_applied"]),
            domain_spec=ctx["domain_spec"],
            query=ctx["resolved_query"],
            candidate_label=ctx["candidate_labels"][0],
            effective_weights=ctx["scoring_assembler"].last_effective_weights,
            dimension_evidence=dimension_evidence,
        )
    if (
        candidates_out
        and _w2_settings.match_consumer_contract_enabled
        and _w2_settings.match_consumer_conflicting_evidence_enabled
    ):
        _attach_conflicting_evidence(candidates_out, ctx["domain_spec"], ctx["candidate_labels"][0])
    if candidates_out and _w2_settings.match_null_pass_gate_marker_enabled:
        _attach_null_passed_gates(candidates_out, ctx["gate_compiler"].last_null_pass_candidate_props)
    evidence_gap_plan: EvidenceGapPlan | None = None
    if _w2_settings.match_consumer_contract_enabled and _w2_settings.match_evidence_gap_fields_enabled:
        evidence_gap_plan = build_evidence_gap_plan(
            ctx["domain_spec"],
            ctx["scoring_assembler"],
            ctx["gate_compiler"],
            candidate_label=ctx["candidate_labels"][0],
            match_direction=ctx["match_direction"],
            active_dimensions=ctx["scoring_assembler"].last_active_dimension_names,
            resolved_query=ctx["resolved_query"],
            effective_weights=ctx["applied_weights"],
        )
        _attach_evidence_gaps(candidates_out, evidence_gap_plan)

    note_unmeasured_candidates(domain_spec, ctx["parameter_groups"], candidates_out, ctx["match_direction"])
    ranked_count = _match_ranked_count(candidates_out, knownness_on=bool(ctx["knownness_on"]))
    fact_keys = await _match_fact_status(graph_driver, candidates_out, ctx, tenant, ended_before)
    candidates_out = await _match_exclusion_diagnostics(
        graph_driver,
        candidates_out,
        ctx,
        scoring_meta,
        tenant,
        evidence_gap_plan=evidence_gap_plan,
    )
    if _w2_settings.match_explanation_catalog_enabled:
        _apply_explanation_catalog(candidates_out, ctx["domain_spec"])

    response = _match_success_response(
        tenant,
        ctx,
        candidates_out,
        ranked_count,
        execution_time_ms,
        scoring_meta=scoring_meta,
        pareto_metadata=pareto_metadata,
        evidence_gap_plan=evidence_gap_plan,
    )
    response.update(fact_keys)
    await ctx["compliance"].flush_audit_for_request()
    if ctx["compliance"].enabled:
        response = ctx["compliance"].redact_response(response, tenant)
    return response


async def _sync_outcomes_unified(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    batch: list[Any],
) -> dict[str, Any]:
    """RU-006 / CEG-COR-015: sync ``outcome`` items through the handle_outcomes writer.

    Each item's ``outcome`` maps onto success|failure|partial
    (_SYNC_OUTCOME_VOCABULARY); the node is the domain's outcome label with the
    same properties, RESULTED_IN edge and causal check as handle_outcomes. Items
    that are not maps, carry an unknown outcome or a malformed ``fingerprint``
    are skipped, as unknown outcomes always were.
    """
    synced = 0
    rejected_count = 0
    for item in batch:
        if not isinstance(item, dict):
            continue
        outcome_val = _SYNC_OUTCOME_VOCABULARY.get(item.get("outcome"))  # type: ignore[arg-type]
        if outcome_val is None:
            continue
        match_id = item.get("match_id")
        create_resulted_in = _resulted_in_permitted(domain_spec, item)
        try:
            cypher, parameters = _build_outcome_write(
                domain_spec,
                tenant,
                outcome_id=f"out_{uuid.uuid4().hex[:12]}",
                match_id=match_id,
                candidate_id=item.get("chosen_candidate_id"),
                outcome=outcome_val,
                value=item.get("value"),
                fingerprint=item.get("fingerprint", {}),
                create_resulted_in=create_resulted_in,
            )
        except ValueError as exc:
            logger.warning("Skipping outcome sync item for match_id=%s: %s", match_id, exc)
            continue
        try:
            await graph_driver.execute_query(cypher=cypher, parameters=parameters, database=domain_spec.domain.id)
        # broad-except retained (#642): one outcome's sync failure is logged and skipped; the others still sync
        except Exception:
            logger.warning("Failed to sync outcome for match_id=%s", match_id, exc_info=True)
            continue
        synced += 1
        if not create_resulted_in:
            rejected_count += 1
    response: dict[str, Any] = {"status": "success", "entity_type": "outcome", "synced_count": synced}
    if rejected_count:
        response["rejected_count"] = rejected_count
    return response


def _check_sync_rows(domain_spec: DomainSpec, endpoint_spec: Any, batch: list[Any], *, tenant: str) -> None:
    """Refuse a node sync batch whose rows disagree with the declared types (``SyncRowContract``).

    Relationship endpoints have their own row contract (``normalize_relationship_rows``).
    With ``sync_row_type_validation_enabled`` off only the stale-write guard's
    version requirement is checked (``SyncRowContract.version_defects``): a row
    the guard cannot compare never reaches the write.
    """
    from engine.config.settings import settings as _row_settings
    from engine.sync.row_contract import SyncRowContract

    if endpoint_spec.targetedge:
        return
    validating = _row_settings.sync_row_type_validation_enabled
    if not validating and not _row_settings.sync_provenance_precedence_enabled:
        return
    try:
        contract = SyncRowContract.from_spec(domain_spec, endpoint_spec)
    except ValueError as exc:
        raise ValidationError(
            f"Sync refused, nothing written: the endpoint's fields are not declared by the spec: {exc}",
            action="sync",
            tenant=tenant,
        ) from exc
    if validating:
        defects = contract.defects(batch, refuse_undeclared=_row_settings.sync_undeclared_property_refusal_enabled)
    else:
        defects = contract.version_defects(batch)
    if defects:
        raise SyncRowRejectedError(defects, action="sync", tenant=tenant)


_ENRICHED = "enriched"


def _enriched_marker(row: Any) -> str | None:
    """The path of the first enriched provenance marker in ``row``, or None.

    Checked in order: ``line_provenance``; any ``<X>_provenance`` key; any line
    item ``provenance`` in a list field (``<field>[<n>].provenance``), keyed or
    not. Only a value exactly equal to ``"enriched"`` counts; a non-mapping row
    or item has no marker and is left to the other checks.
    """
    if not isinstance(row, Mapping):
        return None
    if row.get("line_provenance") == _ENRICHED:
        return "line_provenance"
    for key, value in row.items():
        if isinstance(key, str) and key.endswith("_provenance") and value == _ENRICHED:
            return key
    for key, value in row.items():
        if not isinstance(key, str) or not isinstance(value, list):
            continue
        for index, item in enumerate(value):
            if isinstance(item, Mapping) and item.get("provenance") == _ENRICHED:
                return f"{key}[{index}].provenance"
    return None


def _refuse_unlive_two_writer_batch(batch: list[Any], *, tenant: str, domain_id: str) -> None:
    """M16: refuse the whole batch when any row is enriched while the two-writer contract is off for the domain."""
    from engine.config.settings import settings as _unlive_settings

    # A domain that left the contract has one writer: nothing else would stop an enriched row, so this does
    # not depend on the process-wide refusal setting.
    if domain_setting("SYNC_LINE_PROVENANCE_MARKER_ENABLED", domain_id):
        if not _unlive_settings.sync_unlive_contract_refusal_enabled:
            return
        if _unlive_settings.sync_provenance_precedence_enabled:
            return
    for index, row in enumerate(batch):
        where = _enriched_marker(row)
        if where is not None:
            raise TwoWriterContractNotLiveError(index, where, action="sync", tenant=tenant)


async def _sync_legacy_outcomes(
    graph_driver: GraphDriver, domain_spec: DomainSpec, tenant: str, batch: list[Any]
) -> dict[str, Any]:
    """Legacy Outcome CREATE path used when the unified outcome schema is off."""
    outcome_candidate_predicate = _declared_id_predicate(domain_spec, "c", "candidate_id")
    synced = 0
    for item in batch:
        if not isinstance(item, dict):
            continue
        match_id = item.get("match_id")
        candidate_id = item.get("chosen_candidate_id")
        outcome_val = item.get("outcome")
        if outcome_val not in ("positive", "negative", "neutral"):
            continue
        outcome_id = f"out_{uuid.uuid4().hex[:12]}"
        cypher = """
            CREATE (o:Outcome {
                outcome_id: $outcome_id, match_id: $match_id,
                candidate_id: $candidate_id, outcome: $outcome,
                created_at: datetime(), tenant: $tenant
            })
            WITH o
            OPTIONAL MATCH (c {entity_id: $candidate_id})
            FOREACH (_ IN CASE WHEN c IS NOT NULL THEN [1] ELSE [] END |
                CREATE (c)-[:HAS_OUTCOME]->(o)
            )
            """
        if outcome_candidate_predicate is not None:
            cypher = cypher.replace(
                "OPTIONAL MATCH (c {entity_id: $candidate_id})",
                f"OPTIONAL MATCH (c) WHERE {outcome_candidate_predicate}",
            )
        try:
            await graph_driver.execute_query(
                cypher=cypher,
                parameters={
                    "outcome_id": outcome_id,
                    "match_id": match_id,
                    "candidate_id": candidate_id,
                    "outcome": outcome_val,
                    "tenant": tenant,
                },
                database=domain_spec.domain.id,
            )
            synced += 1
        # broad-except retained (#642): one outcome's sync failure is logged and skipped; the others still sync
        except Exception:
            logger.warning("Failed to sync outcome for match_id=%s", match_id, exc_info=True)
    return {"status": "success", "entity_type": "outcome", "synced_count": synced}


async def _sync_feedback_outcomes(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    entity_type: str,
    batch: list[Any],
) -> dict[str, Any] | None:
    """Outcome-via-sync path, or None when ``outcome`` is an ordinary entity type.

    ``domain_spec`` is the one spec ``handle_sync`` loaded for this request.
    """
    if entity_type != "outcome" or not _feedback_effective(domain_spec):
        return None
    _enforce_capability(tenant, "sync", domain_spec)
    from engine.config.settings import settings as _sync_outcome_settings

    if _sync_outcome_settings.outcome_schema_unified:
        return await _sync_outcomes_unified(graph_driver, domain_spec, tenant, batch)
    return await _sync_legacy_outcomes(graph_driver, domain_spec, tenant, batch)


def _sync_endpoint_for_type(domain_spec: DomainSpec, entity_type: str, tenant: str) -> Any:
    """The sync endpoint whose path ends in ``entity_type``."""
    if not domain_spec.sync:
        raise ValidationError("No sync endpoints configured", action="sync", tenant=tenant)
    endpoint_spec = next(
        (e for e in domain_spec.sync.endpoints if e.path.rstrip("/").rsplit("/", 1)[-1] == entity_type),
        None,
    )
    if not endpoint_spec:
        raise ValidationError(
            f"No sync endpoint for entity type {entity_type!r}",
            action="sync",
            tenant=tenant,
        )
    return endpoint_spec


def _refuse_disabled_relationship_sync(endpoint_spec: Any, tenant: str) -> None:
    """Refuse a relationship endpoint while RELATIONSHIP_SYNC_ENABLED is off."""
    if not endpoint_spec.targetedge:
        return
    from chassis.errors import FeatureNotEnabled
    from engine.config.settings import settings as _relationship_settings

    if not _relationship_settings.relationship_sync_enabled:
        raise FeatureNotEnabled(
            "Relationship evidence sync",
            flag="RELATIONSHIP_SYNC_ENABLED",
            action="sync",
            tenant=tenant,
        )


def _admit_sync_batch(
    domain_spec: DomainSpec, endpoint_spec: Any, batch: list[Any], tenant: str, entity_type: str
) -> tuple[Any, list[Any], dict[str, Any] | None]:
    """Two-writer admission, namespace, provenance and typed-row checks."""
    from engine.sync.row_contract import extensions_ack, sync_ack, writer_admission

    _refuse_unlive_two_writer_batch(batch, tenant=tenant, domain_id=domain_spec.domain.id)
    admission = writer_admission(domain_spec, endpoint_spec, batch)
    batch = admission.admitted
    if admission.applies and not batch:
        ack, _ = sync_ack(admission.refusals, [])
        return (
            admission,
            batch,
            {
                "status": "success",
                "entity_type": entity_type,
                "synced_count": 0,
                "stale_count": 0,
                **ack,
                **extensions_ack(admission, []),
            },
        )
    identity_defects = ref_namespace_defects(domain_spec, endpoint_spec, batch)
    if identity_defects:
        raise ValidationError(
            f"Sync refused, nothing written: {'; '.join(identity_defects[:10])}",
            action="sync",
            tenant=tenant,
        )
    from engine.config.settings import settings as _provenance_settings

    provenance_defects = observed_association_defects(
        endpoint_spec, batch, require=_provenance_settings.observed_association_required
    )
    if provenance_defects:
        raise ObservedAssociationRejectedError(
            f"Sync refused, nothing written: {'; '.join(provenance_defects[:10])}",
            action="sync",
            tenant=tenant,
        )
    _check_sync_rows(domain_spec, endpoint_spec, batch, tenant=tenant)
    return admission, batch, None


async def _sync_relationship_batch(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    endpoint_spec: Any,
    request: dict[str, Any],
    compliance: ComplianceEngine,
    *,
    check_sync: Callable[[ComplianceEngine], None],
) -> dict[str, Any]:
    """Write a relationship batch and flush its audit trail."""
    relationship_result = await _sync_relationships(
        graph_driver,
        domain_spec,
        endpoint_spec,
        entity_type=request["entity_type"],
        batch=request["batch"],
        tenant=request["tenant"],
    )
    if request["audit_on_commit"] and compliance.enabled:
        check_sync(compliance)
    await compliance.flush_audit()
    return relationship_result


def _causal_filter_sync_batch(
    domain_spec: DomainSpec, payload: dict[str, Any], batch: list[Any]
) -> tuple[list[Any], int]:
    """Drop causally rejected rows when the domain has causal edges enabled."""
    if not (domain_spec.causal.enabled and payload.get("edge_type")):
        return batch, 0
    from engine.causal.causal_validator import CausalEdgeRuntimeValidator

    validator = CausalEdgeRuntimeValidator(domain_spec.causal)
    kept, rejected = validator.validate_batch(batch, payload["edge_type"])
    return kept, len(rejected)


def _project_sync_batch(
    generator: SyncGenerator, endpoint_spec: Any, batch: list[Any], entity_type: str
) -> tuple[list[Any], dict[str, int]]:
    """Project a node batch onto declared writable properties when that flag is on."""
    from engine.config.settings import settings as _projection_settings

    if not _projection_settings.sync_declared_projection_enabled:
        return batch, {}
    write_batch, undeclared = generator.project_batch(endpoint_spec, batch)
    if undeclared:
        logger.warning(
            "sync %s: dropped undeclared properties (not written) %s",
            entity_type,
            ", ".join(f"{name}={count}" for name, count in undeclared.items()),
        )
    return write_batch, undeclared


async def _taxonomy_guard_sync_write(
    graph_driver: GraphDriver,
    generator: SyncGenerator,
    endpoint_spec: Any,
    write_batch: list[Any],
    domain_spec: DomainSpec,
    *,
    tenant: str,
    entity_type: str,
) -> tuple[dict[str, int], bool]:
    """Report or refuse taxonomy edges whose target node does not exist."""
    from engine.config.settings import settings as _projection_settings

    report_unlinked = _projection_settings.sync_taxonomy_unlinked_report_enabled
    refuse_unlinked = _projection_settings.sync_taxonomy_missing_target_refused_enabled
    taxonomy_unlinked: dict[str, int] = {}
    taxonomy_check_failed = False
    if report_unlinked or refuse_unlinked:
        try:
            taxonomy_unlinked = await _taxonomy_unlinked_counts(
                graph_driver, generator, endpoint_spec, write_batch, domain_spec.domain.id, tenant=tenant
            )
        except ExecutionError:
            if refuse_unlinked:
                raise
            taxonomy_check_failed = True
            logger.warning("sync %s: taxonomy target check failed; writing without the report", entity_type)
    if taxonomy_unlinked and refuse_unlinked:
        missing = ", ".join(f"{edge_type}={count}" for edge_type, count in taxonomy_unlinked.items())
        raise ValidationError(
            f"Sync refused, nothing written: taxonomy edge targets do not exist ({missing}); "
            "sync the target nodes first",
            action="sync",
            tenant=tenant,
        )
    return taxonomy_unlinked, taxonomy_check_failed


async def _enforced_required_properties(
    graph_driver: GraphDriver, domain_spec: DomainSpec, label: str, required: set[str]
) -> set[str]:
    """The ``required`` properties of ``label`` the tenant database refuses a node without.

    The pack's list alone is not enough: a database without the existence
    constraints (Community Edition, or schema creation at boot switched off)
    accepts a node that lacks one, and a sync creates it there. Only an enforced
    property fails a batch. An unreadable constraint list enforces nothing here,
    so the write runs as sent and the database decides.
    """
    try:
        rows = await graph_driver.execute_query(
            cypher="SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties "
            "WHERE type IN ['NODE_PROPERTY_EXISTENCE', 'NODE_KEY'] AND $label IN labelsOrTypes RETURN properties",
            parameters={"label": label},
            database=domain_spec.domain.id,
        )
    except GraphDriver.query_failures() as exc:
        logger.warning("sync %s: constraints not readable, every row goes to the write: %s", label, exc)
        return set()
    return required & {name for row in rows for name in row["properties"]}


async def _rows_with_a_node(
    graph_driver: GraphDriver,
    generator: SyncGenerator,
    endpoint_spec: SyncEndpointSpec,
    batch: list[Any],
    write_batch: list[Any],
    *,
    tenant: str,
) -> tuple[list[Any], list[Any]]:
    """``batch`` and ``write_batch`` without the rows that can only update a node that does not exist.

    A row that omits a property its target node requires cannot create the
    node where the database enforces that property: the database refuses it,
    and the whole batch with it. Such a row
    updates the node when the graph holds it, or when an earlier row of the
    batch creates it; otherwise there is nothing to do and it is left out. The
    graph is asked only when the batch holds such a row.

    Every other row stays and fails or succeeds as before: one that states a
    required property as null, one without a usable id, and an enriched one,
    whose sender must not read values the graph never stored as delivered.
    """
    from engine.config.schema import SyncStrategy
    from engine.config.settings import settings as _row_settings

    domain_spec = generator.domain_spec
    id_property = endpoint_spec.idproperty
    if not _row_settings.sync_incomplete_row_update_only_enabled or endpoint_spec.batchstrategy != (
        SyncStrategy.UNWINDMERGE
    ):
        return batch, write_batch
    required = {name for label, name in _schema_required_properties(domain_spec) if label == endpoint_spec.targetnode}
    declared = _row_settings.sync_declared_projection_enabled
    ids = [
        (projected["node"] if declared else projected).get(id_property) if isinstance(row, dict) else None
        for row, projected in zip(batch, write_batch, strict=True)
    ]
    incomplete = {
        index: required - row.keys()
        for index, row in enumerate(batch)
        if isinstance(ids[index], str | int) and not required <= row.keys() and _enriched_marker(row) is None
    }
    if not incomplete:
        return batch, write_batch
    enforced = await _enforced_required_properties(graph_driver, domain_spec, str(endpoint_spec.targetnode), required)
    update_only = {index for index, missing in incomplete.items() if missing & enforced}
    if not update_only:
        return batch, write_batch
    asked = sorted({ids[index] for index in update_only}, key=str)
    probe = "absent-" + uuid.uuid4().hex
    try:
        absent_rows = await graph_driver.execute_query(
            cypher=generator.absent_ids_query(endpoint_spec),
            parameters={"ids": asked, "probe": probe},
            database=domain_spec.domain.id,
        )
    except GraphDriver.query_failures() as exc:
        raise ExecutionError("Sync existing-node check failed", action="sync", tenant=tenant, detail=str(exc)) from exc
    absent = {record["id"] for record in absent_rows}
    kept: list[int] = []
    for index, row_id in enumerate(ids):
        if index in update_only and row_id in absent:
            continue
        kept.append(index)
        if isinstance(row_id, str | int):
            absent.discard(row_id)  # this row creates it, so a later row finds it
    if len(kept) < len(batch):
        logger.info(
            "sync %s: %d row(s) without a required property name no existing node; nothing to update",
            endpoint_spec.targetnode,
            len(batch) - len(kept),
        )
    return [batch[index] for index in kept], [write_batch[index] for index in kept]


def _sync_write_result(write: dict[str, Any]) -> dict[str, Any]:
    """Assemble the node-sync success payload from the write result."""
    from engine.sync.row_contract import extensions_ack, sync_ack

    batch = write["batch"]
    write_rows = write["write_rows"]
    admission = write["admission"]
    result: dict[str, Any] = {
        "status": "success",
        "entity_type": write["entity_type"],
        "synced_count": len(batch),
    }
    if write["undeclared"]:
        result["undeclared_properties"] = write["undeclared"]
    if write["taxonomy_unlinked"] and write["report_unlinked"]:
        result["taxonomy_unlinked"] = write["taxonomy_unlinked"]
    if write["taxonomy_check_failed"]:
        result["taxonomy_unlinked_unavailable"] = True
    from engine.config.schema import SyncStrategy
    from engine.config.settings import settings as _sync_settings

    stale = 0
    if admission.applies:
        ack, stale = sync_ack(admission.refusals, list(write_rows or []))
        result["stale_count"] = stale
        result["synced_count"] = len(batch) - stale
        result.update(ack)
        result.update(extensions_ack(admission, list(write_rows or []), batch))
    elif write_rows and isinstance(write_rows[0], dict) and "stale_count" in write_rows[0]:
        stale = int(write_rows[0].get("stale_count") or 0)
        result["stale_count"] = stale
        result["synced_count"] = len(batch) - stale
    endpoint_spec = write["endpoint_spec"]
    if _sync_settings.sync_count_from_write_result and endpoint_spec.batchstrategy == SyncStrategy.UNWINDMATCHSET:
        matched = 0
        if write_rows and isinstance(write_rows[0], dict):
            matched = int(write_rows[0].get("synced_count") or 0)
        result["synced_count"] = matched
        result["unmatched_count"] = len(batch) - matched - stale
    if write["rejected_count"] > 0:
        result["rejected_count"] = write["rejected_count"]
    return result


async def handle_sync(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Batch UNWIND MERGE/MATCH SET for graph entities."""
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "sync")

    entity_type = _require_key(payload, "entity_type", "sync", tenant)
    batch = _require_key(payload, "batch", "sync", tenant)

    if not isinstance(batch, list) or len(batch) == 0:
        raise ValidationError(
            "Sync batch must be a non-empty list",
            action="sync",
            tenant=tenant,
        )

    # One load per request: the outcome path and the ordinary path read the same spec.
    domain_spec = domain_loader.load_domain(tenant)
    outcome_result = await _sync_feedback_outcomes(graph_driver, domain_spec, tenant, entity_type, batch)
    if outcome_result is not None:
        return outcome_result

    _enforce_capability(tenant, "sync", domain_spec)
    endpoint_spec = _sync_endpoint_for_type(domain_spec, entity_type, tenant)
    _refuse_disabled_relationship_sync(endpoint_spec, tenant)

    admission, batch, empty_ack = _admit_sync_batch(domain_spec, endpoint_spec, batch, tenant, entity_type)
    if empty_ack is not None:
        return empty_ack

    compliance = _get_compliance_engine(domain_spec)
    from engine.config.settings import settings as _sync_settings

    audit_on_commit = bool(endpoint_spec.targetedge) and _sync_settings.relationship_sync_audit_on_commit_enabled

    def _check_sync(engine: ComplianceEngine) -> None:
        engine.check_sync_request(tenant=tenant, entity_type=entity_type, batch=batch, endpoint_spec=endpoint_spec)

    if compliance.enabled:
        _check_sync(ComplianceEngine(domain_spec) if audit_on_commit else compliance)

    if endpoint_spec.targetedge:
        return await _sync_relationship_batch(
            graph_driver,
            domain_spec,
            endpoint_spec,
            {
                "entity_type": entity_type,
                "batch": batch,
                "tenant": tenant,
                "audit_on_commit": audit_on_commit,
            },
            compliance,
            check_sync=_check_sync,
        )

    batch, rejected_count = _causal_filter_sync_batch(domain_spec, payload, batch)
    if rejected_count and not batch:
        return {
            "status": "all_rejected",
            "entity_type": entity_type,
            "synced_count": 0,
            "rejected_count": rejected_count,
        }

    generator = SyncGenerator(domain_spec)
    cypher = generator.generate_sync_query(endpoint_spec, batch)
    write_batch, undeclared = _project_sync_batch(generator, endpoint_spec, batch, entity_type)
    received = len(batch)
    batch, write_batch = await _rows_with_a_node(
        graph_driver, generator, endpoint_spec, batch, write_batch, tenant=tenant
    )
    taxonomy_unlinked, taxonomy_check_failed = await _taxonomy_guard_sync_write(
        graph_driver, generator, endpoint_spec, write_batch, domain_spec, tenant=tenant, entity_type=entity_type
    )

    try:
        write_rows = await graph_driver.execute_query(
            cypher=cypher,
            parameters={"batch": write_batch, "tenant": tenant, **generator.query_parameters()},
            database=domain_spec.domain.id,
        )
    # broad-except retained (#642): any sync write failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Sync query execution failed",
            action="sync",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    await compliance.flush_audit_for_request()
    from engine.config.settings import settings as _projection_settings

    result = _sync_write_result(
        {
            "entity_type": entity_type,
            "batch": batch,
            "write_rows": write_rows,
            "admission": admission,
            "undeclared": undeclared,
            "taxonomy_unlinked": taxonomy_unlinked,
            "taxonomy_check_failed": taxonomy_check_failed,
            "report_unlinked": bool(_projection_settings.sync_taxonomy_unlinked_report_enabled),
            "endpoint_spec": endpoint_spec,
            "rejected_count": rejected_count,
        }
    )
    _count_graph_application(tenant, result)
    if len(batch) < received:
        # Settled with nothing to write: counted as synced, or a sender comparing counts would resend them.
        result["synced_count"] += received - len(batch)
        result["unmatched_count"] = received - len(batch)
    await _schedule_graph_inference(graph_driver, domain_spec, endpoint_spec, batch, tenant=tenant)
    return result


async def _taxonomy_unlinked_counts(
    graph_driver: GraphDriver,
    generator: SyncGenerator,
    endpoint_spec: SyncEndpointSpec,
    batch: list[Any],
    database: str,
    *,
    tenant: str | None = None,
) -> dict[str, int]:
    """F-S4-6: per taxonomy edge type, the edges a node sync will not write because the target is absent.

    Read-only, before the write, over the exact ``$batch`` the write reads. Only
    non-zero counts are returned; an endpoint without taxonomy edges sends no query.
    """
    counts: dict[str, int] = {}
    for edge_type, cypher in generator.taxonomy_target_probes(endpoint_spec):
        try:
            rows = await graph_driver.execute_query(cypher=cypher, parameters={"batch": batch}, database=database)
        # broad-except retained (#642): any taxonomy-probe failure becomes ExecutionError (failure contract)
        except Exception as exc:
            raise ExecutionError(
                "Sync taxonomy target check failed", action="sync", tenant=tenant or database, detail=str(exc)
            ) from exc
        first = rows[0] if isinstance(rows, list) and rows else None
        missing = first.get("missing") if isinstance(first, dict) else None
        if isinstance(missing, int) and not isinstance(missing, bool) and missing > 0:
            counts[edge_type] = counts.get(edge_type, 0) + missing
    return counts


def _count_graph_application(tenant: str, result: dict[str, Any]) -> None:
    """M2-L3 (L3-x): a committed node sync's graph application in the tenant's stage counters.

    ``synced`` and ``stale`` rows, and under contract v1 Half B the fields ``withdrawn`` and those left
    ``withdrawal_not_applicable_observed``. Nothing at all while ``graph_inference_stage_counters_enabled`` is off.
    """
    from engine.config.settings import settings as _counter_settings

    if not _counter_settings.graph_inference_stage_counters_enabled:
        return
    withdrawals = result.get("withdrawals") or {}
    counts = {
        "synced": int(result.get("synced_count") or 0),
        "stale": int(result.get("stale_count") or 0),
        "withdrawn": len(withdrawals.get("withdrawn") or []),
        "withdrawal_not_applicable_observed": len(withdrawals.get("not_applicable_observed") or []),
    }
    get_state().count_inference_stages(tenant, "graph_application", counts)


# ── L10 extensions_report (FROZEN addendum A2, D20) ───────────────────────────

_EXTENSION_TYPE_SAMPLES = 5
# Distinct captured keys reported per scope (node label or line edge): it bounds
# the report's queries at one count query plus this many sample queries per scope.
_EXTENSION_REPORT_MAX_KEYS = 100


def _extension_value_type(value: Any) -> str:
    """The pack type a captured value would be declared as (``list<...>`` for a list)."""
    if isinstance(value, list):
        inner = sorted({_extension_value_type(element) for element in value})
        return f"list<{inner[0]}>" if len(inner) == 1 else "list"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "string"


async def _extension_keys(
    graph_driver: GraphDriver, database: str, match: str, variable: str
) -> tuple[list[dict[str, Any]], bool]:
    """Captured key names under ``match``, how many entities carry each, and their value types.

    Values are read (at most ``_EXTENSION_TYPE_SAMPLES`` per key) only to name
    their type; none is returned: a captured value may be personal data. At
    most ``_EXTENSION_REPORT_MAX_KEYS`` keys are reported (the first by name);
    the flag says whether the scope held more.
    """
    from engine.sync.row_contract import CONFIDENCE_SUFFIX, EXTENSION_PREFIX, PROVENANCE_SUFFIX

    rows = await graph_driver.execute_query(
        cypher=(
            f"MATCH {match} "
            f"UNWIND [key IN keys({variable}) WHERE key STARTS WITH $prefix "
            "AND NOT key ENDS WITH $confidence AND NOT key ENDS WITH $provenance] AS key "
            "RETURN key, count(*) AS count ORDER BY key LIMIT $max_keys"
        ),
        parameters={
            "prefix": EXTENSION_PREFIX,
            "confidence": CONFIDENCE_SUFFIX,
            "provenance": PROVENANCE_SUFFIX,
            "max_keys": _EXTENSION_REPORT_MAX_KEYS + 1,
        },
        database=database,
    )
    rows = list(rows or [])
    truncated = len(rows) > _EXTENSION_REPORT_MAX_KEYS
    found: list[dict[str, Any]] = []
    for row in rows[:_EXTENSION_REPORT_MAX_KEYS]:
        samples = await graph_driver.execute_query(
            cypher=(
                f"MATCH {match} WHERE {variable}[$key] IS NOT NULL RETURN {variable}[$key] AS value LIMIT $samples"
            ),
            parameters={"key": row["key"], "samples": _EXTENSION_TYPE_SAMPLES},
            database=database,
        )
        found.append(
            {
                "key": str(row["key"])[len(EXTENSION_PREFIX) :],
                "stored_as": row["key"],
                "count": int(row["count"]),
                "types": sorted({_extension_value_type(sample["value"]) for sample in samples or []}),
            }
        )
    return found, truncated


async def _extensions_report(
    tenant: str, payload: dict[str, Any], graph_driver: GraphDriver, domain_loader: DomainPackLoader
) -> dict[str, Any]:
    """Admin ``extensions_report`` (D20): what enriched extension capture has stored, read-only.

    Per node sync endpoint under the two-writer contract: each captured key on
    the target nodes and on its keyed line edges, with the entity count, the
    value types, and whether the served pack now declares the key (promotion
    pending, D22). Values are never returned.
    """
    from engine.config.settings import settings as _ext_settings
    from engine.sync.row_contract import extension_capture_enabled

    if not extension_capture_enabled():
        return {
            "status": "disabled",
            "message": (
                "Enriched extension capture is disabled. Set SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED=True "
                f"(requires SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED, now {_ext_settings.sync_writer_scoped_line_delete_enabled})."
            ),
        }
    domain_id = _bind_admin_domain(tenant, payload, required=False, default=tenant)
    spec = domain_loader.load_domain(domain_id)
    database = spec.domain.id
    captures: list[dict[str, Any]] = []
    truncated = False
    try:
        for endpoint in spec.sync.endpoints if spec.sync else []:
            endpoint_captures, endpoint_truncated = await _extension_captures_for_endpoint(
                spec, endpoint, graph_driver, database
            )
            captures.extend(endpoint_captures)
            truncated = truncated or endpoint_truncated
    except EngineError:
        raise
    # broad-except retained (#642): any extensions-report failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Failed to read captured extensions", action="admin", tenant=tenant, detail=str(exc)
        ) from exc
    logger.info("admin extensions_report tenant=%s domain=%s keys=%d", tenant, domain_id, len(captures))
    return {"status": "extensions_report", "domain_id": domain_id, "captures": captures, "truncated": truncated}


async def _extension_captures_for_endpoint(
    spec: DomainSpec,
    endpoint: Any,
    graph_driver: GraphDriver,
    database: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Captured extension keys for one node sync endpoint, or empty when it is out of scope."""
    from engine.sync.row_contract import SyncRowContract
    from engine.utils.security import sanitize_label

    if endpoint.targetedge:
        return [], False
    try:
        contract = SyncRowContract.from_spec(spec, endpoint)
    except ValueError:
        return [], False
    if not contract.writer_scoped:
        return [], False
    label = sanitize_label(contract.target_label)
    captures: list[dict[str, Any]] = []
    node_keys, truncated = await _extension_keys(graph_driver, database, f"(n:{label})", "n")
    for entry in node_keys:
        captures.append(
            {
                "kind": "node",
                "label": contract.target_label,
                **entry,
                "declared": entry["key"] in contract.stored,
            }
        )
    line_captures, line_truncated = await _extension_line_captures(endpoint, contract, graph_driver, database, label)
    captures.extend(line_captures)
    return captures, truncated or line_truncated


async def _extension_line_captures(
    endpoint: Any,
    contract: Any,
    graph_driver: GraphDriver,
    database: str,
    label: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Captured extension keys on keyed child-sync line edges of one endpoint."""
    from engine.utils.security import sanitize_label

    captures: list[dict[str, Any]] = []
    truncated = False
    label = sanitize_label(label)
    for child, projection in zip(endpoint.childsync or [], contract.children, strict=True):
        if not projection.keyed:
            continue
        edge = sanitize_label(child.edgetype)
        arrow = f"-[r:{edge}]->" if child.edgedirection == "parenttochild" else f"<-[r:{edge}]-"
        match = f"(:{label}){arrow}(:{sanitize_label(child.targetnode)})"
        line_keys, line_truncated = await _extension_keys(graph_driver, database, match, "r")
        truncated = truncated or line_truncated
        for entry in line_keys:
            captures.append(
                {
                    "kind": "line",
                    "label": contract.target_label,
                    "edge": child.edgetype,
                    "field": child.field,
                    **entry,
                    "declared": entry["key"] in projection.edge_keys,
                }
            )
    return captures, truncated


async def _schedule_graph_inference(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    endpoint_spec: SyncEndpointSpec,
    batch: list[Any],
    *,
    tenant: str,
) -> None:
    """A3: after a committed node sync, evaluate graph inference and schedule delivery.

    Runs after the source write returned, records its obligations in a separate
    statement, and never awaits the Gate round trip: delivery is scheduled to
    run after this ``sync`` has answered. Any failure here is logged and leaves
    the sync result untouched — the source write already committed, and an
    unrecorded evaluation is recovered by the next sync of the same entity.
    """
    from engine.config.settings import settings as _trigger_settings
    from engine.feedback import graph_inference_trigger as trigger

    if not trigger.trigger_active(_trigger_settings, domain_spec):
        return
    if not endpoint_spec.targetnode or not endpoint_spec.idproperty:
        return
    ids = [row.get(endpoint_spec.idproperty) for row in batch if isinstance(row, dict)]
    try:
        report = await trigger.evaluate_and_record(
            graph_driver,
            domain_spec,
            tenant=tenant,
            label=endpoint_spec.targetnode,
            id_property=endpoint_spec.idproperty,
            ids=ids,
        )
        trigger.schedule_deliveries(
            graph_driver, domain_spec, tenant=tenant, label=endpoint_spec.targetnode, report=report
        )
        logger.info("graph inference after sync tenant=%s: %s", tenant, report.decisions)
    # broad-except retained (#642): inference after a sync never fails the sync; any failure is logged
    except Exception:
        logger.warning("graph inference after sync tenant=%s not evaluated", tenant, exc_info=True)


def _bind_admin_domain(
    tenant: str,
    payload: dict[str, Any],
    *,
    required: bool,
    default: str | None = None,
) -> Any:
    """RU-003 / CEG-COR-003: the admin subaction's domain is the packet tenant's.

    Every domain-bearing admin subaction reads ``domain_id`` here. A required
    key still goes through ``_require_key`` (C-23); an optional one falls back
    to ``default``. With ``admin_tenant_bound_domain`` on, a value that differs
    from the packet tenant is rejected before any load_domain or driver call —
    the identity contract binds tenant and domain id, mirroring HEALTH-05.
    Off: the caller-chosen domain_id, exactly as before.
    """
    from engine.config.settings import settings as _admin_settings

    domain_id = _require_key(payload, "domain_id", "admin", tenant) if required else payload.get("domain_id", default)
    if _admin_settings.admin_tenant_bound_domain and domain_id is not None and domain_id != tenant:
        raise ValidationError(
            f"admin domain_id {domain_id!r} does not match the packet tenant {tenant!r}; "
            "admin subactions operate on the caller's own domain only",
            action="admin",
            tenant=tenant,
        )
    return domain_id


def _admin_response_contract(
    handler: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]:
    """RU-014 / CEG-COR-075: stamp the C-23 response envelope on every admin success.

    Every return carries ``status`` (``success`` where the subaction set none;
    existing values are kept) and ``subaction`` (the request's). One wrapper at
    dispatch exit instead of edits at each of the subaction return sites.
    """

    @functools.wraps(handler)
    async def _stamped(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = await handler(tenant, payload)
        result.setdefault("status", "success")
        result["subaction"] = payload["subaction"]
        return result

    return _stamped


def _admin_served_revision(revision: ServedRevision) -> dict[str, Any]:
    """SERVED-SPEC-ID: a served revision as admin reports it, with the schema version when enabled."""
    from engine.config.domain_spec_schema_version import DOMAIN_SPEC_SCHEMA_VERSION
    from engine.config.settings import settings as _rev_settings

    record: dict[str, Any] = dict(revision)
    if _rev_settings.admin_served_revision_schema_version_enabled:
        record["schema_version"] = DOMAIN_SPEC_SCHEMA_VERSION
    return record


def _admin_list_domains(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    # Issue #400 F4: one admission pass yields the names and, per tenant,
    # the digest/version/stage the loader admitted (no path, no content).
    revisions = domain_loader.list_domain_revisions()
    return {
        "domains": [revision["tenant_id"] for revision in revisions],
        "served_revisions": {revision["tenant_id"]: _admin_served_revision(revision) for revision in revisions},
    }


def _admin_get_domain(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec, revision = domain_loader.load_domain_revision(domain_id)
    return {"domain": spec.model_dump(mode="json"), "served_revision": _admin_served_revision(revision)}


async def _admin_init_schema(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    count = await _init_schema(graph_driver, spec)
    return {"status": "schema_initialized", "constraints_created": count}


async def _admin_trigger_gds(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    job_name = _require_key(payload, "job_name", "admin", tenant)
    spec = domain_loader.load_domain(domain_id)
    scheduler = _get_or_create_scheduler(spec, graph_driver)
    result = await scheduler.trigger_job(job_name)
    return {"status": "triggered", "job": job_name, "result": result}

    # --- W2-01: Score Calibration ---


def _admin_calibration_run(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    from engine.scoring.calibration import ScoreCalibrator

    calibrator = ScoreCalibrator(spec)
    report = calibrator.generate_calibration_report(domain_id)
    return {"status": "calibration_report", **report}

    # --- W2-02: Score Feedback ---


async def _admin_score_feedback(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    # The tenant id is the spec id (identity contract 2026-10-22), so the
    # caller's own pack decides the domain half of the predicate.
    if not _feedback_effective(domain_loader.load_domain(tenant)):
        return {"status": "disabled", "message": _FEEDBACK_DISABLED_MESSAGE}
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    # Read recent outcomes from Neo4j. The outcome node label is the domain's
    # (feedbackloop.outcome_node_label), not a fixed engine vocabulary.
    outcome_label = _outcome_label(spec, tenant, "admin", "admin score_feedback")
    from engine.feedback.signal_weights import read_recent_outcomes

    # The one bounded outcome read (also the value-lift learner's): the 500
    # newest outcomes of the tenant, newest first. RU-006: it projects and
    # decodes the per-dimension scores the writers persist.
    try:
        outcome_records = await read_recent_outcomes(
            graph_driver,
            outcome_label,
            tenant,
            database=spec.domain.id,
        )
    # broad-except retained (#642): any score_feedback read failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Failed to read outcomes for feedback",
            action="admin",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    from engine.scoring.feedback import OutcomeFeedback

    feedback = OutcomeFeedback(outcome_records)
    result = feedback.compute_feedback()
    return {"status": "feedback_computed", **result}


async def _admin_apply_weight_proposal(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    # The tenant id is the spec id (identity contract 2026-10-22), so the
    # domain whose weights are being applied is the caller's own.
    weight_spec = domain_loader.load_domain(tenant)
    if not _feedback_effective(weight_spec):
        return {"status": "disabled", "message": _FEEDBACK_DISABLED_MESSAGE}
    from engine.config.settings import settings as _admission_settings
    from engine.feedback import weight_admission

    # WP5 (FEATURE_GATES §34): three forms that never mix. The weights form
    # computes on the absolute [0, 1] scale and is never persisted; a recorded
    # candidate is admitted, or its admission reverted, only behind the flag.
    try:
        form = weight_admission.request_form(payload)
        if form is None:
            proposed = _require_key(payload, "proposed_weights", "admin", tenant)
            current = _require_key(payload, "current_weights", "admin", tenant)
            from engine.scoring.feedback import OutcomeFeedback

            new_weights = OutcomeFeedback.apply_weights(current, proposed)
            return {"status": "weights_applied", "new_weights": new_weights, "persisted": False}
        if not _admission_settings.learned_weight_admission_enabled:
            return {
                "status": "disabled",
                "message": weight_admission.WEIGHT_ADMISSION_DISABLED_MESSAGE,
                "persisted": False,
            }
        if form == weight_admission.KIND_ADMISSION and not weight_spec.feedbackloop.signal_weights.enabled:
            # The scorer loads learned weights only for a pack that learns them
            # (handle_match): a weight admitted here could never take effect.
            return {
                "status": "disabled",
                "message": weight_admission.SIGNAL_WEIGHTS_DISABLED_MESSAGE,
                "persisted": False,
            }
        return await weight_admission.apply_recorded_change(
            graph_driver, weight_spec, weight_admission.parse_request(payload, form)
        )
    except weight_admission.WeightAdmissionRequestError as exc:
        raise ValidationError(str(exc), action="admin", tenant=tenant) from exc
    except weight_admission.WeightAdmissionStoreError as exc:
        cause = exc.__cause__
        raise ExecutionError(
            str(exc), action="admin", tenant=tenant, detail=None if cause is None else str(cause)
        ) from exc

    # ── W3-04: Capability Delegation ────────────────────────────


def _admin_delegate_capability(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    source_tenant = _require_key(payload, "source_tenant", "admin", tenant)
    target_tenant = _require_key(payload, "target_tenant", "admin", tenant)
    domain_id = _require_key(payload, "domain_id", "admin", tenant)
    actions = _require_key(payload, "actions", "admin", tenant)
    expires_in = payload.get("expires_in_seconds", 0.0)

    if not all(isinstance(value, str) and value for value in (source_tenant, target_tenant, domain_id)):
        raise ValidationError(
            "Capability delegation tenant and domain identifiers must be non-empty strings",
            action="admin",
            tenant=tenant,
        )
    if source_tenant != tenant:
        raise ValidationError(
            "Capability delegation source_tenant must equal the packet tenant",
            action="admin",
            tenant=tenant,
        )
    if (
        not isinstance(actions, list)
        or not actions
        or not all(isinstance(action, str) and action for action in actions)
    ):
        raise ValidationError(
            "Capability delegation actions must be a non-empty list of capability strings",
            action="admin",
            tenant=tenant,
        )
    if isinstance(expires_in, bool) or not isinstance(expires_in, (int, float)) or expires_in < 0:
        raise ValidationError(
            "Capability delegation expires_in_seconds must be a non-negative number",
            action="admin",
            tenant=tenant,
        )

    validator = get_capability_validator()

    # Only a previously registered, active capability owned by the packet
    # tenant may delegate. Payload values must never synthesize a root.
    parent_cap = None
    for cap in validator._registry.values():
        if cap.tenant_id == source_tenant and cap.is_active():
            if all(a in cap.allowed_actions for a in actions):
                parent_cap = cap
                break

    if parent_cap is None:
        raise ValidationError(
            "Capability delegation requires an existing active parent grant owned by the packet tenant",
            action="admin",
            tenant=tenant,
        )

    try:
        child_cap = validator.derive_capability(
            parent_cap,
            scope_restriction={
                "domain_id": domain_id,
                "allowed_actions": actions,
            },
            expires_in_seconds=expires_in,
            target_tenant=target_tenant,
        )
    except PermissionError as exc:
        raise ValidationError(
            f"Capability delegation exceeds parent authority: {exc}",
            action="admin",
            tenant=tenant,
        ) from exc

    # Audit the delegation
    domain_spec_for_audit = domain_loader.load_domain(domain_id) if domain_id != "*" else None
    compliance_engine = ComplianceEngine(domain_spec_for_audit) if domain_spec_for_audit else None
    if compliance_engine:
        compliance_engine.log_admin(tenant=tenant, subaction="delegate_capability")
    logger.info(
        "Capability delegated: %s → %s (domain=%s, actions=%s, cap_id=%s)",
        source_tenant,
        target_tenant,
        domain_id,
        actions,
        child_cap.capability_id,
    )
    return {
        "status": "delegated",
        "capability": child_cap.to_dict(),
        "delegation": {
            "source_tenant": source_tenant,
            "target_tenant": target_tenant,
            "domain_id": domain_id,
            "actions": actions,
        },
    }


def _admin_revoke_capability(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    capability_id = _require_key(payload, "capability_id", "admin", tenant)
    validator = get_capability_validator()
    from engine.config.settings import settings as _cap_settings

    # CAP-TENANT-01: a tenant revokes only what it owns or delegated. An
    # unowned id is refused exactly like an unknown one, before any
    # mutation, so revoke is not an oracle for other tenants' ids.
    tenant_bound = bool(_cap_settings.capability_tenant_binding_enabled)
    owned = not tenant_bound or validator.is_owned_by(capability_id, tenant)
    revoked = owned and validator.revoke_capability(capability_id)
    if not revoked:
        raise ValidationError(
            f"Capability '{capability_id}' not found in registry",
            action="admin",
            tenant=tenant,
        )

    # Audit the revocation
    logger.info("Capability revoked: %s (by tenant=%s)", capability_id, tenant)
    return {
        "status": "revoked",
        "capability_id": capability_id,
        "audit": validator.audit_summary(tenant if tenant_bound else None),
    }


def _admin_capability_audit(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    validator = get_capability_validator()
    from engine.config.settings import settings as _cap_settings

    scope = tenant if _cap_settings.capability_tenant_binding_enabled else None
    return {
        "status": "audit",
        "summary": validator.audit_summary(scope),
    }

    # --- W6-01: KGE Activation Pathway ---


async def _admin_trigger_kge(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from chassis.errors import FeatureNotEnabled
    from engine.config.settings import settings as _kge_s

    if not _kge_s.kge_enabled:
        raise FeatureNotEnabled("KGE", flag="KGE_ENABLED", action="admin", tenant=tenant)
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    if spec.kge is None:
        raise ValidationError(
            "Domain spec has no 'kge' section — cannot activate KGE",
            action="admin",
            tenant=tenant,
        )
    # Validate embedding dimension consistency (W1-01 cross-ref)
    if spec.kge.embeddingdim != _kge_s.kge_embedding_dim:
        raise ValidationError(
            f"Domain spec kge.embeddingdim={spec.kge.embeddingdim} differs from "
            f"settings.kge_embedding_dim={_kge_s.kge_embedding_dim}",
            action="admin",
            tenant=tenant,
        )
    # CEG-KGE-PARK: the only implemented model, CompoundE3D, is parked.
    # Refuse explicitly while parked; never fall back to another model.
    from engine.kge.parked import (
        COMPOUND_E3D,
        PARKED_FLAG,
        ParkedSubsystemError,
        construct_compound_e3d,
    )

    if spec.kge.model != COMPOUND_E3D:
        raise ValidationError(
            f"KGE model '{spec.kge.model}' has no implementation in this engine",
            action="admin",
            tenant=tenant,
        )
    try:
        construct_compound_e3d(spec.kge)  # instantiation validates config
    except ParkedSubsystemError as exc:
        raise FeatureNotEnabled(
            COMPOUND_E3D,
            flag=PARKED_FLAG,
            message=str(exc),
            action="admin",
            tenant=tenant,
            detail="parked",
            context=exc.to_context(),
        ) from exc
    # An index is only a prerequisite. It is not evidence that extraction,
    # training, ICP construction, writeback, or verification succeeded.
    index_name = spec.kge.vectorindex.name if spec.kge.vectorindex else f"{domain_id}_kge_index"
    try:
        rows = await graph_driver.execute_query(
            "SHOW INDEXES YIELD name WHERE name = $idx RETURN name",
            parameters={"idx": index_name},
            database=domain_id,
        )
    # broad-except retained (#642): any vector-index check failure becomes ExecutionError naming the index
    except Exception as exc:
        msg = f"KGE not activated: vector index check for '{index_name}' failed: {exc}"
        raise ExecutionError(msg, action="admin", tenant=tenant) from exc
    if not any(row.get("name") == index_name for row in rows or []):
        msg = f"KGE not activated: vector index '{index_name}' does not exist in database '{domain_id}'"
        raise ExecutionError(msg, action="admin", tenant=tenant)
    try:
        from engine.kge.lifecycle import KGERuntimeError, run_lifecycle

        receipt = await run_lifecycle(graph_driver, tenant, domain_id, spec)
    except KGERuntimeError as exc:
        msg = f"KGE not activated: {exc}"
        raise ExecutionError(msg, action="admin", tenant=tenant) from exc
    # broad-except retained (#642): a lifecycle failure after a verified index is still not activation
    except Exception as exc:
        msg = f"KGE not activated: lifecycle failed after index verification: {exc}"
        raise ExecutionError(msg, action="admin", tenant=tenant) from exc
    return receipt.to_dict()


def _admin_kge_status(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from engine.config.settings import settings as _kge_s
    from engine.kge.parked import PARKED_DECISION, PARKED_KGE_MODELS, is_parked_model, parked_subsystems_enabled

    domain_id = _bind_admin_domain(tenant, payload, required=False)
    kge_config_info: dict[str, Any] = {}
    if domain_id:
        try:
            spec = domain_loader.load_domain(domain_id)
            if spec.kge:
                kge_config_info = {
                    "model": spec.kge.model,
                    "model_parked": is_parked_model(spec.kge.model),
                    "embeddingdim": spec.kge.embeddingdim,
                    "training_relations": list(spec.kge.trainingrelations),
                }
        # broad-except retained (#642): any kge_status spec load failure is reported in kge_config, not raised
        except Exception:
            kge_config_info = {"error": f"Could not load domain '{domain_id}'"}
    return {
        "status": "ok",
        "kge_enabled": _kge_s.kge_enabled,
        "kge_embedding_dim": _kge_s.kge_embedding_dim,
        "kge_confidence_threshold": _kge_s.kge_confidence_threshold,
        "parked": {
            "decision": PARKED_DECISION,
            "models": sorted(PARKED_KGE_MODELS),
            "active": not parked_subsystems_enabled(),
        },
        "domain_config": kge_config_info,
    }

    # --- W6-02: GDPR Erasure Endpoint ---


async def _admin_erase_subject(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from chassis.errors import FeatureNotEnabled
    from engine.compliance.pii import ERASURE_REMAINS, PIIHandler
    from engine.config.settings import settings as _gdpr_s

    if not _gdpr_s.gdpr_erasure_enabled:
        raise FeatureNotEnabled("GDPR Erasure", flag="GDPR_ERASURE_ENABLED", action="admin", tenant=tenant)
    data_subject_id = _require_key(payload, "data_subject_id", "admin", tenant)
    domain_id = _bind_admin_domain(tenant, payload, required=False, default=tenant)
    spec = domain_loader.load_domain(domain_id)
    # RU-066: the subject property is the domain's declared field, sanitized
    # before any query (an invalid name raises ValueError here).
    from engine.utils.security import sanitize_label as _gdpr_label

    subject_property = _gdpr_label(spec.compliance.gdpr_subject_id_field if spec.compliance else "data_subject_id")

    pii_handler = PIIHandler()

    if _gdpr_s.gdpr_dry_run:
        # Dry-run: compute what WOULD be erased without executing
        try:
            count_result = await graph_driver.execute_query(
                f"MATCH (n {{{subject_property}: $dsid}}) RETURN count(n) AS cnt",
                parameters={"dsid": data_subject_id},
                database=domain_id,
            )
            node_count = count_result[0]["cnt"] if count_result else 0
        # broad-except retained (#642): any dry-run node count failure reports node_count -1, not an error
        except Exception:
            node_count = -1
        # RU-066 follow-up: the dry run also scopes the packet step — the
        # requesting tenant's PacketStore rows gdpr_erase_subject would
        # delete. None when PacketStore is disabled (packets not erasable,
        # as in the real summary); -1 when the count fails, like graph_nodes.
        packet_count: int | None = None
        if _gdpr_s.packet_store_enabled:
            try:
                from engine.packet.packet_store import get_packet_store

                dry_pool = await get_packet_store().get_pool()
                packet_count = await pii_handler.count_subject_packets(data_subject_id, dry_pool, tenant=tenant)
            # broad-except retained (#642): any dry-run packet count failure is logged and reports -1
            except Exception:
                logger.exception("GDPR dry-run packet-store count failed")
                packet_count = -1
        return {
            "status": "dry_run",
            "data_subject_id": data_subject_id,
            "dry_run": True,
            "would_affect": {"graph_nodes": node_count, "packets": packet_count},
            "remains": list(ERASURE_REMAINS),
        }

    # Real erasure. RU-066 / DEC-26: packets live in the PacketStore database,
    # so its pool is used when PacketStore is enabled; otherwise packets are
    # reported as not erasable. The erasure is audited in the domain's
    # ComplianceEngine trail before anything is deleted, and that flush is
    # strict (RU-066 follow-up): a missing audit pool or a failed flush
    # raises here, so nothing is deleted without a durable audit entry —
    # compliance_audit_soft_sink no longer lets the delete proceed.
    try:
        packet_pool = None
        if _gdpr_s.packet_store_enabled:
            from engine.packet.packet_store import get_packet_store

            packet_pool = await get_packet_store().get_pool()
        erasure_audit = _get_compliance_engine(spec)
        erasure_audit.log_pii_erasure(
            tenant=tenant,
            data_subject_id=data_subject_id,
            detail=f"Erasure requested for subject in domain {domain_id} (property {subject_property})",
        )
        await erasure_audit.flush_audit_before_erasure()
        result = await pii_handler.erase_subject(
            data_subject_id=data_subject_id,
            graph_driver=graph_driver,
            db_pool=packet_pool,
            # DB-STRICT-01: the same domain database the dry-run count above
            # queries; the driver no longer falls back to 'neo4j'.
            database=domain_id,
            subject_property=subject_property,
            performed_by=tenant,
            # RU-066 follow-up: packets are erased for this tenant only.
            tenant=tenant,
        )
    # broad-except retained (#642): any erasure failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "GDPR erasure failed",
            action="admin",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    return {
        # No packet deleted is no proof that none speaks of the person: most packets do not name one in the header.
        "status": "erased" if result["packets_deleted"] else "no_packets_erased",
        "data_subject_id": data_subject_id,
        "dry_run": False,
        "summary": result,
        "remains": list(ERASURE_REMAINS),
    }

    # --- W6-03: GDS Job History Exposure ---


async def _admin_gds_status(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    scheduler = _get_or_create_scheduler(spec, graph_driver)
    history = await scheduler.get_job_history()
    # Summarize per-job last run (prefer job name, fallback to algorithm)
    last_runs: dict[str, Any] = {}
    for entry in reversed(history):
        job_key = entry.get("job") or entry.get("algorithm", "unknown")
        if job_key not in last_runs:
            last_runs[job_key] = {
                "last_run": entry.get("timestamp"),
                "status": entry.get("status"),
            }
    return {
        "status": "ok",
        "domain_id": domain_id,
        "last_runs": last_runs,
        "history_count": len(history),
        "recent_history": history[-10:] if len(history) > 10 else history,
    }


async def _admin_gds_trigger(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    job_name = _require_key(payload, "job_name", "admin", tenant)
    spec = domain_loader.load_domain(domain_id)
    # Validate algorithm name exists in domain spec
    valid_jobs = {j.name for j in spec.gdsjobs}
    if job_name not in valid_jobs:
        raise ValidationError(
            f"Job '{job_name}' not found in domain spec. Available: {sorted(valid_jobs)}",
            action="admin",
            tenant=tenant,
        )
    scheduler = _get_or_create_scheduler(spec, graph_driver)
    result = await scheduler.trigger_job(job_name)
    return {"status": "triggered", "job": job_name, "result": result}


def _gds_health_payload(
    domain_id: str,
    policy: Any,
    algorithms: dict[str, Any],
    healthy: bool,
) -> dict[str, Any]:
    """Shared gds_health envelope for the last-attempt and legacy history paths."""
    return {
        "status": "healthy" if healthy else "degraded",
        "domain_id": domain_id,
        "max_staleness_hours": int(policy.max_staleness.total_seconds() // 3600),
        "staleness_per_schedule": policy.per_schedule,
        "staleness_grace_minutes": int(policy.grace.total_seconds() // 60),
        "algorithms": algorithms,
    }


def _legacy_gds_algo_health(
    history: list[dict[str, Any]],
    jobs: dict[str, Any],
    spec_jobs: list[Any],
    now: Any,
    policy: Any,
) -> dict[str, Any]:
    """Per-job health from the most recent history entry, then never-run jobs."""
    from engine.gds.staleness import job_staleness, parse_history_timestamp

    algo_health: dict[str, Any] = {}
    for entry in reversed(history):
        algo = entry.get("job") or entry.get("algorithm", "unknown")
        if algo in algo_health:
            continue
        ts_str = entry.get("timestamp")
        verdict = job_staleness(jobs.get(algo), parse_history_timestamp(ts_str), now, policy)
        algo_health[algo] = {
            "last_run": ts_str,
            "status": entry.get("status"),
            "stale": verdict.stale,
            "stale_after": verdict.deadline.isoformat() if verdict.deadline else None,
        }
    for job in spec_jobs:
        if job.name not in algo_health:
            algo_health[job.name] = {"last_run": None, "status": "never_run", "stale": True, "stale_after": None}
    return algo_health


async def _admin_gds_health(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from datetime import UTC, datetime

    from engine.gds.staleness import StalenessPolicy

    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    scheduler = _get_or_create_scheduler(spec, graph_driver)
    history = await scheduler.get_job_history()
    policy = StalenessPolicy.from_settings()
    jobs = {job.name: job for job in spec.gdsjobs}
    now = datetime.now(tz=UTC)
    from engine.config.settings import settings as _gds_health_settings

    if _gds_health_settings.gds_health_last_attempt_enabled:
        # CEG-NATIVE-CLOSURE-001 F06: latest attempt AND fresh latest success.
        from engine.gds.staleness import assess_gds_health

        verdicts = assess_gds_health(list(spec.gdsjobs), history, now, policy)
        algorithms = {name: v.as_dict() for name, v in verdicts.items()}
        return _gds_health_payload(domain_id, policy, algorithms, all(v.healthy for v in verdicts.values()))
    algo_health = _legacy_gds_algo_health(history, jobs, list(spec.gdsjobs), now, policy)
    all_healthy = all(not v.get("stale") for v in algo_health.values())
    return _gds_health_payload(domain_id, policy, algo_health, all_healthy)

    # --- W6-04: Feature Status ---


def _admin_feature_status(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from engine.config.settings import settings as _fs

    return {
        "status": "ok",
        "feature_gates": {
            # --- Phase 4 / KGE ---
            "kge_enabled": _fs.kge_enabled,
            # --- GDS ---
            "gds_enabled": _fs.gds_enabled,
            # --- Pareto ---
            "pareto_enabled": _fs.pareto_enabled,
            "pareto_weight_discovery_enabled": _fs.pareto_weight_discovery_enabled,
            # --- Wave 1: Invariant Hardening ---
            "domain_strict_validation": _fs.domain_strict_validation,
            "score_clamp_enabled": _fs.score_clamp_enabled,
            "strict_null_gates": _fs.strict_null_gates,
            "param_strict_mode": _fs.param_strict_mode,
            # --- Wave 7: Explicit Tenant Database Binding (DB-STRICT-01) ---
            "strict_tenant_database": _fs.strict_tenant_database,
            "tenant_allowlist_required_in_prod": _fs.tenant_allowlist_required_in_prod,
            # --- Persistence (PERSIST-01) ---
            "packet_store_enabled": _fs.packet_store_enabled,
            # --- Health commercial model (HEALTH-02 / COMM-01 / COMM-02) ---
            "health_commercial_mode_enabled": _fs.health_commercial_mode_enabled,
            "health_entitled_tier": _fs.health_entitled_tier,
            # --- Wave 2: Refinement Scoring ---
            "feedback_enabled": _fs.feedback_enabled,
            "confidence_check_enabled": _fs.confidence_check_enabled,
            "score_normalize": _fs.score_normalize,
            # --- Wave 6: Dormant Feature Activation ---
            "gdpr_erasure_enabled": _fs.gdpr_erasure_enabled,
            "gdpr_dry_run": _fs.gdpr_dry_run,
            "gds_max_staleness_hours": _fs.gds_max_staleness_hours,
            "gds_staleness_per_schedule_enabled": _fs.gds_staleness_per_schedule_enabled,
            # --- Constellation seam (EIE <-> Gate <-> CEG) ---
            "graph_inference_feedback_enabled": _fs.graph_inference_feedback_enabled,
            "health_api_enabled": _fs.health_api_enabled,
            "auto_create_domain_database": _fs.auto_create_domain_database,
            # --- Domain pack admission (generic; the engine names no domain) ---
            "unvalidated_domain_packs_enabled": _fs.unvalidated_domain_packs_enabled,
            "dormant_domain_packs_enabled": _fs.dormant_domain_packs_enabled,
            # --- CEG-ENRICH-GATE: local enrich property writer ---
            "enrich_local_writer_enabled": _fs.enrich_local_writer_enabled,
        },
    }

    # --- HGKR: Evaluation Endpoint ---


async def _admin_evaluate(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    return await _handle_evaluate(tenant, payload, graph_driver, domain_loader)

    # --- S2-08: Auto-generate calibration pairs from outcomes ---


async def _admin_generate_calibration_pairs(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)

    # Read recent outcomes with scores (outcome node label is the domain's)
    outcome_label = _outcome_label(spec, tenant, "admin", "admin generate_calibration_pairs")
    outcome_cypher = f"""
    {_MATCH_OUTCOME}{outcome_label})
    WHERE o.tenant = $tenant AND o.outcome IN ['success', 'failure']
    RETURN o.match_id AS match_id, o.candidate_id AS candidate_id,
           o.outcome AS outcome, o.value AS score
    ORDER BY o.created_at DESC
    LIMIT 500
    """
    try:
        outcome_records = await graph_driver.execute_query(
            cypher=outcome_cypher,
            parameters={"tenant": tenant},
            database=spec.domain.id,
        )
    # broad-except retained (#642): any calibration-pair read failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Failed to read outcomes for calibration pair generation",
            action="admin",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    from engine.scoring.hgkr_utils import generate_calibration_pairs

    pairs = generate_calibration_pairs(list(outcome_records))
    return {
        "status": "calibration_pairs_generated",
        "total_pairs": len(pairs),
        "pairs": [
            {
                "node_a": p.node_a,
                "node_b": p.node_b,
                "expected_range": [p.expected_score_min, p.expected_score_max],
                "label": p.label,
            }
            for p in pairs
        ],
    }

    # --- S2-21: Domain density report ---


async def _admin_domain_density_report(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)

    # Query graph statistics
    stats_cypher = """
    MATCH (n)
    WITH count(n) AS total_nodes
    OPTIONAL MATCH ()-[r]-()
    WITH total_nodes, count(r) / 2 AS total_edges
    RETURN total_nodes, total_edges
    """
    try:
        stats = await graph_driver.execute_query(
            cypher=stats_cypher,
            parameters={},
            database=spec.domain.id,
        )
    # broad-except retained (#642): any density-report read failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Failed to read graph statistics",
            action="admin",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    total_nodes = stats[0]["total_nodes"] if stats else 0
    total_edges = stats[0]["total_edges"] if stats else 0

    from engine.scoring.hgkr_utils import DensityReport, generate_density_report

    density_report: DensityReport = generate_density_report(
        domain_id=domain_id,
        total_nodes=total_nodes,
        total_edges=total_edges,
    )
    return {
        "status": "density_report",
        "domain_id": density_report.domain_id,
        "total_nodes": density_report.total_nodes,
        "total_edges": density_report.total_edges,
        "avg_degree": density_report.avg_degree,
        "density_class": density_report.density_class,
        "recommended_sample_size": density_report.recommended_sample_size,
        "recommendations": density_report.recommendations,
    }

    # --- S2-23: Auto-tune aggregation strategies ---


def _admin_auto_tune(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)

    from engine.scoring.hgkr_utils import build_ablation_configs

    configs = build_ablation_configs(spec.gdsjobs)
    return {
        "status": "auto_tune_configs_generated",
        "domain_id": domain_id,
        "total_configs": len(configs),
        "configs": configs,
        "instructions": (
            "Run 'evaluate' subaction with each config's gds_overrides "
            "to compare AUC across aggregation strategies. Select the "
            "config with highest AUC and apply to domain spec."
        ),
    }

    # --- Milestone 2.2: Pareto Weight Discovery ---


def _parsed_discover_dimension_scores(raw_scores: Any) -> dict[str, float] | None:
    """Parse one stored dimension_scores value; None means the row is skipped."""
    scores = raw_scores
    if isinstance(scores, str):
        try:
            scores = json.loads(scores)
        except (ValueError, TypeError):
            return None
    if not isinstance(scores, dict):
        return None
    try:
        return {key: float(value) for key, value in scores.items()}
    except (ValueError, TypeError):
        return None


def _discover_outcome_history(raw_outcomes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert Neo4j outcome rows into the weight-discovery history format."""
    outcome_history: list[dict[str, Any]] = []
    for rec in raw_outcomes:
        dimension_scores = _parsed_discover_dimension_scores(rec.get("dimension_scores"))
        if dimension_scores is None:
            continue
        outcome_history.append(
            {
                "dimension_scores": dimension_scores,
                "was_selected": bool(rec.get("was_selected", False)),
            }
        )
    return outcome_history


def _discover_weights_success(weight_vectors: list[Any], outcome_history: list[dict[str, Any]]) -> dict[str, Any]:
    """Serialize discovered Pareto weight vectors for the admin response."""
    return {
        "status": "weights_discovered",
        "discovered_weights": [
            {
                "weights": wv.weights,
                "ndcg_score": round(wv.ndcg_score, 6),
                "diversity_score": round(wv.diversity_score, 6),
                "coverage_score": round(wv.coverage_score, 6),
            }
            for wv in weight_vectors
        ],
        "front_size": len(weight_vectors),
        "outcome_history_size": len(outcome_history),
    }


async def _admin_discover_weights(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from chassis.errors import FeatureNotEnabled
    from engine.config.settings import settings as _pw_settings

    if not _pw_settings.pareto_weight_discovery_enabled:
        raise FeatureNotEnabled(
            "Pareto Weight Discovery",
            flag="PARETO_WEIGHT_DISCOVERY_ENABLED",
            action="admin",
            tenant=tenant,
        )

    domain_id = _bind_admin_domain(tenant, payload, required=True)
    spec = domain_loader.load_domain(domain_id)
    n_samples = _discover_weights_n_samples(payload, tenant, _pw_settings)

    if not spec.decision_arbitration or not spec.decision_arbitration.enabled:
        msg = "Decision arbitration not enabled in domain spec"
        raise ValidationError(msg, action="admin", tenant=tenant)

    dimension_names = [obj.dimension for obj in spec.decision_arbitration.pareto_config.objectives]

    if not dimension_names:
        msg = "No Pareto objectives defined in decision_arbitration.pareto_config"
        raise ValidationError(msg, action="admin", tenant=tenant)

    # Read outcome history from Neo4j (outcome node label is the domain's)
    outcome_label = _outcome_label(spec, tenant, "admin", "admin discover_weights")
    outcome_cypher = f"""
    {_MATCH_OUTCOME}{outcome_label})
    WHERE o.tenant = $tenant AND o.dimension_scores IS NOT NULL
    RETURN o.dimension_scores AS dimension_scores,
           o.was_selected AS was_selected
    ORDER BY o.created_at DESC
    LIMIT 1000
    """
    try:
        raw_outcomes = await graph_driver.execute_query(
            cypher=outcome_cypher,
            parameters={"tenant": tenant},
            database=spec.domain.id,
        )
    # broad-except retained (#642): any discover_weights read failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Failed to read outcomes for weight discovery",
            action="admin",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    outcome_history = _discover_outcome_history(list(raw_outcomes))
    if len(outcome_history) < 10:
        return {
            "status": "insufficient_data",
            "error": "Insufficient outcome history for weight discovery",
            "min_required": 10,
            "current_count": len(outcome_history),
        }

    from engine.scoring.weight_discovery import adaptive_weight_discovery

    # NUM-DIR: rank outcomes with each objective's declared direction.
    objective_directions = (
        {obj.dimension: obj.direction for obj in spec.decision_arbitration.pareto_config.objectives}
        if _pw_settings.pareto_weight_discovery_direction_enabled
        else None
    )
    weight_vectors = await adaptive_weight_discovery(
        dimension_names=dimension_names,
        outcome_history=outcome_history,
        n_samples=n_samples,
        directions=objective_directions,
    )
    return _discover_weights_success(list(weight_vectors), outcome_history)

    # ── CEG-006 / HEALTH-01: AI-readiness health, reachable from an inbound packet
    # engine/health/api.py implemented three handlers and was imported by
    # nothing (CEG-006). The trigger that once dispatched enrichment from here
    # moved to EIE (operator decision 2026-11-15). The canonical route is the
    # advertised `health-assess` action (handle_health_assess; operator decision
    # 2026-10-22). The subactions stay on `admin` as the operator surface so a
    # direct dev call keeps working; both routes share _dispatch_health.


async def _admin_health(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    subaction = _require_key(payload, "subaction", "admin", tenant)
    return await _dispatch_health(tenant, payload, subaction, action="admin")

    # ── EIE-008: hand graph-derived field values back to EIE through Gate ────
    # EIE advertises and implements `graph-inference-result` end to end and no
    # code here ever produced one, so the feedback loop the architecture implies
    # had a consumer and no producer. Flag-gated: it spends EIE budget.


async def _admin_emit_inference_feedback(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    from engine.config.settings import settings as _inf_settings

    if not _inf_settings.graph_inference_feedback_enabled:
        return {
            "status": "disabled",
            "message": ("Graph inference feedback is disabled. Set GRAPH_INFERENCE_FEEDBACK_ENABLED=True."),
        }

    from engine.gate_egress import emit_graph_inference_result
    from engine.inference_rule_registry import (
        InferenceContext,
        authorized_rules,
        execute_rule,
    )

    if _inf_settings.graph_inference_trigger_enabled:
        return await _emit_inference_from_graph(tenant, payload, graph_driver, domain_loader)

    entity = _require_key(payload, "entity", "admin", tenant)
    entity_id = _require_key(payload, "entity_id", "admin", tenant)
    domain_id = _bind_admin_domain(tenant, payload, required=False, default=tenant)

    # The domain owns which inference may run for it (plugins.inference_rules).
    # `rules` absent means "every rule the domain authorizes"; `rules: []`
    # means "none" and must not silently become "all"; a rule the domain did
    # not authorize is rejected rather than executed. A non-list is rejected
    # rather than iterated — a bare string would otherwise be walked
    # character by character and every char looked up as a rule name.
    inference_spec = domain_loader.load_domain(domain_id)
    requested = _requested_inference_rules(payload, authorized_rules(inference_spec), domain_id, tenant)

    context = InferenceContext(
        tenant_id=tenant,
        domain_id=domain_id,
        pass_number=int(payload.get("pass_number", 1)),
        known_fields=dict(entity),
        # The domain's declared vocabulary for rules that need one (infer_buyer_persona).
        rule_parameters=dict(inference_spec.plugins.inference_rule_parameters) if inference_spec.plugins else {},
    )
    # Named `inferred`, not `result`: `result` is already bound to a
    # dict[str, Any] earlier in this function, and reusing it here is a type
    # error mypy catches (and did).
    results = [
        inferred for rule_name in requested if (inferred := execute_rule(rule_name, entity, context)) is not None
    ]
    dispatch = await emit_graph_inference_result(
        tenant=tenant,
        entity_id=str(entity_id),
        results=results,
    )
    return {
        "status": "inference_feedback_emitted",
        "entity_id": entity_id,
        "rules_run": list(requested),
        "results_produced": len(results),
        "dispatch": dispatch,
    }


async def _admin_extensions_report(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    return await _extensions_report(tenant, payload, graph_driver, domain_loader)


@_admin_response_contract
async def handle_admin(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Admin: introspection, schema init, GDS trigger, capability delegation."""
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "admin")
    subaction = _require_key(payload, "subaction", "admin", tenant)

    # RU-008 / CEG-COR-017: admin honours the tenant's spec capabilities like
    # sync/outcomes/enrich do (every admin permission maps to admin:write).
    # Call unconditionally so a production/staging deploy cannot skip the
    # CAPABILITY_AUTH_ENABLED=False fail-closed branch inside _enforce_capability.
    _enforce_capability(tenant, "admin", domain_loader.load_domain(tenant))

    async def _dispatch_admin_1() -> dict[str, Any] | None:
        if subaction == "list_domains":
            return _admin_list_domains(tenant, payload, graph_driver, domain_loader)
        if subaction == "get_domain":
            return _admin_get_domain(tenant, payload, graph_driver, domain_loader)
        if subaction == "init_schema":
            return await _admin_init_schema(tenant, payload, graph_driver, domain_loader)
        if subaction == "trigger_gds":
            return await _admin_trigger_gds(tenant, payload, graph_driver, domain_loader)
        if subaction == "calibration_run":
            return _admin_calibration_run(tenant, payload, graph_driver, domain_loader)
        if subaction == "score_feedback":
            return await _admin_score_feedback(tenant, payload, graph_driver, domain_loader)
        return None

    async def _dispatch_admin_2() -> dict[str, Any] | None:
        if subaction == "apply_weight_proposal":
            return await _admin_apply_weight_proposal(tenant, payload, graph_driver, domain_loader)
        if subaction == "delegate_capability":
            return _admin_delegate_capability(tenant, payload, graph_driver, domain_loader)
        if subaction == "revoke_capability":
            return _admin_revoke_capability(tenant, payload, graph_driver, domain_loader)
        if subaction == "capability_audit":
            return _admin_capability_audit(tenant, payload, graph_driver, domain_loader)
        if subaction == "trigger_kge":
            return await _admin_trigger_kge(tenant, payload, graph_driver, domain_loader)
        if subaction == "kge_status":
            return _admin_kge_status(tenant, payload, graph_driver, domain_loader)
        return None

    async def _dispatch_admin_3() -> dict[str, Any] | None:
        if subaction == "erase_subject":
            return await _admin_erase_subject(tenant, payload, graph_driver, domain_loader)
        if subaction == "gds_status":
            return await _admin_gds_status(tenant, payload, graph_driver, domain_loader)
        if subaction == "gds_trigger":
            return await _admin_gds_trigger(tenant, payload, graph_driver, domain_loader)
        if subaction == "gds_health":
            return await _admin_gds_health(tenant, payload, graph_driver, domain_loader)
        if subaction == "feature_status":
            return _admin_feature_status(tenant, payload, graph_driver, domain_loader)
        if subaction == "evaluate":
            return await _admin_evaluate(tenant, payload, graph_driver, domain_loader)
        return None

    async def _dispatch_admin_4() -> dict[str, Any] | None:
        if subaction == "generate_calibration_pairs":
            return await _admin_generate_calibration_pairs(tenant, payload, graph_driver, domain_loader)
        if subaction == "domain_density_report":
            return await _admin_domain_density_report(tenant, payload, graph_driver, domain_loader)
        if subaction == "auto_tune":
            return _admin_auto_tune(tenant, payload, graph_driver, domain_loader)
        if subaction == "discover_weights":
            return await _admin_discover_weights(tenant, payload, graph_driver, domain_loader)
        if subaction in _HEALTH_SUBACTIONS:
            return await _admin_health(tenant, payload, graph_driver, domain_loader)
        if subaction == "emit_inference_feedback":
            return await _admin_emit_inference_feedback(tenant, payload, graph_driver, domain_loader)
        return None

    async def _dispatch_admin_5() -> dict[str, Any] | None:
        if subaction == "extensions_report":
            return await _admin_extensions_report(tenant, payload, graph_driver, domain_loader)
        return None

    dispatched = await _dispatch_admin_1()
    if dispatched is not None:
        return dispatched

    dispatched = await _dispatch_admin_2()
    if dispatched is not None:
        return dispatched

    dispatched = await _dispatch_admin_3()
    if dispatched is not None:
        return dispatched

    dispatched = await _dispatch_admin_4()
    if dispatched is not None:
        return dispatched

    dispatched = await _dispatch_admin_5()
    if dispatched is not None:
        return dispatched

    msg = f"Unknown admin subaction: {subaction!r}"
    raise ValidationError(msg, action="admin", tenant=tenant)


def _requested_inference_rules(
    payload: dict[str, Any], authorized: list[str], domain_id: str, tenant: str
) -> list[str]:
    """``rules`` absent: every authorized rule; ``[]``: none; an unauthorized name: refused."""
    if "rules" not in payload:
        return list(authorized)
    requested = payload["rules"]
    if not isinstance(requested, list) or not all(isinstance(r, str) for r in requested):
        raise ValidationError("admin.rules must be a list of rule-name strings", action="admin", tenant=tenant)
    unauthorized = sorted(set(requested) - set(authorized))
    if unauthorized:
        raise ValidationError(
            f"admin.rules {unauthorized} are not authorized by domain {domain_id!r} "
            "(declare them under plugins.inference_rules in the domain spec)",
            action="admin",
            tenant=tenant,
        )
    return list(requested)


async def _emit_inference_from_graph(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    """A3: ``emit_inference_feedback`` over the node the graph holds, not a caller ``entity``.

    Payload: ``entity_type`` (a node sync endpoint of the tenant's spec, as for
    ``sync``), ``entity_id``, optional ``rules``, optional ``retry`` (re-deliver
    the entity's recorded, not-accepted obligation under its original key).
    The domain is always the packet tenant's. Delivery is awaited here: admin is
    an operator call, not a ``sync`` whose answer another node is waiting on.
    """
    from engine.feedback import graph_inference_trigger as trigger
    from engine.inference_rule_registry import authorized_rules

    if "entity" in payload:
        raise ValidationError(
            "admin.entity is not accepted while graph_inference_trigger_enabled: inference reads the "
            "entity from the graph (send entity_type and entity_id)",
            action="admin",
            tenant=tenant,
        )
    entity_type = _require_key(payload, "entity_type", "admin", tenant)
    entity_id = str(_require_key(payload, "entity_id", "admin", tenant))
    domain_id = payload.get("domain_id", tenant)
    if domain_id != tenant:
        raise ValidationError(
            f"admin domain_id {domain_id!r} does not match the packet tenant {tenant!r}",
            action="admin",
            tenant=tenant,
        )
    spec = domain_loader.load_domain(tenant)
    endpoint = next(
        (
            e
            for e in (spec.sync.endpoints if spec.sync else [])
            if e.path.rstrip("/").rsplit("/", 1)[-1] == entity_type and not e.targetedge
        ),
        None,
    )
    if endpoint is None or not endpoint.targetnode or not endpoint.idproperty:
        raise ValidationError(f"No node sync endpoint for entity type {entity_type!r}", action="admin", tenant=tenant)
    requested = _requested_inference_rules(payload, authorized_rules(spec), tenant, tenant)

    if payload.get("retry") is True:
        dispatch = await trigger.retry_pending(
            graph_driver, spec, tenant=tenant, label=endpoint.targetnode, entity_id=entity_id
        )
        return {
            "status": "inference_feedback_retried" if dispatch is not None else "nothing_to_retry",
            "entity_id": entity_id,
            "rules_run": [],
            "results_produced": 0,
            "dispatch": dispatch or {"status": "skipped", "error": "no_retriable_obligation"},
        }

    report = await trigger.evaluate_and_record(
        graph_driver,
        spec,
        tenant=tenant,
        label=endpoint.targetnode,
        id_property=endpoint.idproperty,
        ids=[entity_id],
        rules=requested,
    )
    deliveries = [
        await trigger.deliver(graph_driver, spec, tenant=tenant, label=endpoint.targetnode, pending=pending)
        for pending in report.pending
    ]
    findings = sum(len(p.outputs) for p in report.pending)
    return {
        "status": "inference_feedback_emitted" if deliveries else "inference_feedback_not_emitted",
        "entity_id": entity_id,
        "rules_run": requested,
        "results_produced": findings,
        "dispatch": deliveries[0] if deliveries else {"status": "skipped", "trigger": report.as_dict()},
        "trigger": report.as_dict(),
    }


async def _handle_evaluate(
    tenant: str,
    payload: dict[str, Any],
    graph_driver: GraphDriver,
    domain_loader: DomainPackLoader,
) -> dict[str, Any]:
    """Evaluate scoring quality against a labeled test set.

    Computes precision@K, recall@K, F1@K, and NDCG@K for a batch
    of test cases run through handle_match.

    Payload:
        - domain_id: str — domain to evaluate against
        - test_set: list[dict] — each with "query", "match_direction",
          "expected_ids" (list[str] of known-good candidate entity_ids)
        - k: int — top-K for evaluation (default 10)
        - weights: dict — optional scoring weight overrides

    There is no ``ablation`` key: dimension ablation is not implemented here,
    and an ``ablation`` value in the payload is ignored.
    """
    domain_id = _bind_admin_domain(tenant, payload, required=True)
    test_set = _require_key(payload, "test_set", "admin", tenant)
    k = int(payload.get("k", 10))
    weight_overrides = payload.get("weights", {})

    if not isinstance(test_set, list) or len(test_set) == 0:
        raise ValidationError(
            "test_set must be a non-empty list",
            action="admin",
            tenant=tenant,
        )

    from engine.config.settings import settings as _eval_settings

    # RU-002: read each returned candidate's declared id for the case direction
    # (`entity_id` only, without loading the spec, while the flag is off).
    eval_spec = domain_loader.load_domain(domain_id) if _eval_settings.spec_declared_candidate_id else None

    def eval_id_property(direction: str) -> str:
        if eval_spec is None:
            return _FALLBACK_CANDIDATE_ID_PROPERTY
        labels = [c.label for c in eval_spec.matchentities.candidate if c.matchdirection == direction]
        return _candidate_id_property(eval_spec, labels[0]) if labels else _FALLBACK_CANDIDATE_ID_PROPERTY

    per_case_results: list[dict[str, Any]] = []
    total_precision = 0.0
    total_recall = 0.0
    total_ndcg = 0.0

    for case_idx, case in enumerate(test_set):
        case_result, raw_metrics = await _evaluate_one_case(
            tenant,
            domain_id,
            case_idx,
            case,
            k,
            weight_overrides=weight_overrides,
            eval_id_property=eval_id_property,
            bound_to_tenant=bool(_eval_settings.admin_tenant_bound_domain),
        )
        per_case_results.append(case_result)
        if raw_metrics is None:
            continue
        total_precision += raw_metrics["precision"]
        total_recall += raw_metrics["recall"]
        total_ndcg += raw_metrics["ndcg"]

    evaluated_count = sum(1 for r in per_case_results if "precision_at_k" in r)
    avg_precision = total_precision / evaluated_count if evaluated_count > 0 else 0.0
    avg_recall = total_recall / evaluated_count if evaluated_count > 0 else 0.0
    avg_ndcg = total_ndcg / evaluated_count if evaluated_count > 0 else 0.0
    f1 = (2 * avg_precision * avg_recall / (avg_precision + avg_recall)) if (avg_precision + avg_recall) > 0 else 0.0

    return {
        "status": "evaluation_complete",
        "k": k,
        "test_cases": len(test_set),
        "evaluated": evaluated_count,
        "aggregate": {
            "precision_at_k": round(avg_precision, 4),
            "recall_at_k": round(avg_recall, 4),
            "f1_at_k": round(f1, 4),
            "ndcg_at_k": round(avg_ndcg, 4),
        },
        "per_case": per_case_results,
    }


def _evaluate_returned_ids(candidates: list[Any], k: int, id_property: str) -> list[str]:
    """Declared ids of the first ``k`` ranked candidates."""
    returned_ids: list[str] = []
    for candidate in candidates[:k]:
        if isinstance(candidate, dict):
            cand_node = candidate.get("candidate", {})
            if isinstance(cand_node, dict):
                returned_ids.append(_candidate_id(cand_node, id_property, ""))
            else:
                returned_ids.append("")
        else:
            returned_ids.append("")
    return returned_ids


def _evaluate_ranking_metrics(returned_ids: list[str], expected_ids: set[Any], k: int) -> dict[str, float]:
    """Precision@K, recall@K and NDCG@K for one evaluation case."""
    import math

    relevant_returned = sum(1 for rid in returned_ids if rid in expected_ids)
    precision = relevant_returned / len(returned_ids) if returned_ids else 0.0
    recall = relevant_returned / len(expected_ids) if expected_ids else 0.0
    dcg = 0.0
    for rank, rid in enumerate(returned_ids, start=1):
        if rid in expected_ids:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_count = min(len(expected_ids), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
    ndcg = dcg / idcg if idcg > 0 else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "ndcg": ndcg,
        "relevant_returned": float(relevant_returned),
    }


async def _evaluate_one_case(
    tenant: str,
    domain_id: str,
    case_idx: int,
    case: dict[str, Any],
    k: int,
    *,
    weight_overrides: dict[str, Any],
    eval_id_property: Callable[[str], str],
    bound_to_tenant: bool,
) -> tuple[dict[str, Any], dict[str, float] | None]:
    """Run one labeled evaluation case through handle_match and score precision/recall/NDCG."""
    query = case.get("query", {})
    match_direction = case.get("match_direction", "")
    expected_ids = set(case.get("expected_ids", []))
    if not expected_ids:
        return {"case_index": case_idx, "skipped": True, "reason": "no expected_ids"}, None

    match_payload: dict[str, Any] = {
        "query": query,
        "match_direction": match_direction,
        "top_n": k,
    }
    if weight_overrides:
        match_payload["weights"] = weight_overrides

    try:
        # RU-003: with the domain bound to the tenant, match runs as the tenant.
        match_result = await handle_match(tenant if bound_to_tenant else domain_id, match_payload)
    # broad-except retained (#642): one evaluation case's failure is recorded on that case; the others still run
    except Exception as exc:
        return {"case_index": case_idx, "error": str(exc)}, None

    # AG-04R GAP-3: gate-exclusion diagnostic rows (ineligible, with failed gates) are never
    # retrieved results; only the rows match ranked are scored.
    candidates = [
        c
        for c in match_result.get("candidates", [])
        if not (isinstance(c, dict) and c.get("eligible") is False and c.get("failed_gates"))
    ]
    returned_ids = _evaluate_returned_ids(candidates, k, eval_id_property(match_direction))
    metrics = _evaluate_ranking_metrics(returned_ids, expected_ids, k)
    return {
        "case_index": case_idx,
        "precision_at_k": round(metrics["precision"], 4),
        "recall_at_k": round(metrics["recall"], 4),
        "ndcg_at_k": round(metrics["ndcg"], 4),
        "returned_count": len(returned_ids),
        "relevant_returned": int(metrics["relevant_returned"]),
    }, metrics


def _schema_breaker_refusal(breaker: Any) -> str | None:
    """Why schema DDL must not be sent while the Neo4j circuit breaker is unhealthy."""
    if breaker is None:
        return None
    import time as _schema_time

    from engine.graph.circuit_breaker import BreakerState as _SchemaBreakerState

    if breaker.state == _SchemaBreakerState.HALF_OPEN:
        return None
    metrics = breaker.get_metrics()
    if breaker.is_open:
        if _schema_time.monotonic() - metrics.last_state_change_time >= breaker.recovery_timeout:
            return None
        return "schema DDL not sent: Neo4j circuit breaker is open"
    streak = metrics.consecutive_failures
    if streak > 0 and streak + 1 >= breaker.failure_threshold:
        return (
            f"schema DDL not sent: Neo4j circuit breaker at {streak}/{breaker.failure_threshold} "
            "consecutive failures; one more would open it"
        )
    return None


async def _schema_ensure(driver: GraphDriver, db: str, cypher: str, breaker: Any, *, strict: bool) -> None:
    """Run one schema statement, retrying transient deadlocks under strict boot."""
    import asyncio as _schema_asyncio
    import random as _schema_random

    from neo4j.exceptions import TransientError as _SchemaTransientError

    attempts = 4 if strict else 1
    for attempt in range(attempts):
        refusal = _schema_breaker_refusal(breaker)
        if refusal is not None:
            raise RuntimeError(refusal)
        try:
            await driver.execute_query(cypher, database=db)
        # broad-except retained (#642): classifies any schema DDL failure: transient retries, anything else re-raised
        except Exception as exc:
            transient = isinstance(exc, _SchemaTransientError) or isinstance(exc.__cause__, _SchemaTransientError)
            if not transient or attempt == attempts - 1:
                raise
            await _schema_asyncio.sleep(_schema_random.uniform(0.05, 0.25) * (attempt + 1))
        else:
            return


def _schema_required_properties(spec: DomainSpec) -> list[tuple[str, str]]:
    """Sanitized (label, property) pairs the ontology marks required."""
    return [
        (sanitize_label(node.label), sanitize_label(prop.name))
        for node in spec.ontology.nodes
        for prop in node.properties
        if prop.required
    ]


async def _schema_probe_edition(driver: GraphDriver, db: str, breaker: Any, required: list[tuple[str, str]]) -> str:
    """Neo4j edition string, or empty when the probe is skipped or fails."""
    probe_refusal = _schema_breaker_refusal(breaker) if required else None
    if probe_refusal is not None:
        logger.warning("init_schema: Neo4j edition probe skipped for %s: %s", db, probe_refusal)
        return ""
    if not required:
        return ""
    try:
        rows = await driver.execute_query("CALL dbms.components() YIELD edition RETURN edition", database=db)
        return str(rows[0].get("edition", "")).lower() if rows and isinstance(rows[0], dict) else ""
    # broad-except retained (#642): any edition-probe failure is logged; schema init continues
    except Exception as exc:
        logger.warning("init_schema: Neo4j edition probe failed for %s: %s", db, exc)
        return ""


async def _schema_existence_constraints(
    driver: GraphDriver,
    db: str,
    breaker: Any,
    required: list[tuple[str, str]],
    edition: str,
    *,
    strict: bool,
) -> tuple[int, list[str]]:
    """Create property-existence constraints, skipping them on Community Edition."""
    if edition == "community":
        logger.warning(
            "init_schema: property existence constraints not enforceable on Neo4j community edition (database=%s): %s",
            db,
            ", ".join(f"{label}.{name}" for label, name in required),
        )
        return 0, []
    count = 0
    failed: list[str] = []
    for label, name in required:
        safe_label = sanitize_label(label)
        safe_name = sanitize_label(name)
        cypher = f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{safe_label}) REQUIRE n.{safe_name} IS NOT NULL"
        try:
            await _schema_ensure(driver, db, cypher, breaker, strict=strict)
            count += 1
        # broad-except retained (#642): any existence-constraint failure is logged and listed in failed
        except Exception as exc:
            logger.warning("Constraint failed for %s.%s: %s", label, name, exc)
            failed.append(f"{safe_label}.{safe_name} IS NOT NULL: {type(exc).__name__}: {exc}")
    return count, failed


def _schema_declared_ids(spec: DomainSpec, *, strict: bool) -> set[tuple[str, str]]:
    """Declared sync identity pairs used for uniqueness under strict boot."""
    if not (strict and spec.sync):
        return set()
    return {
        (endpoint.targetnode, endpoint.idproperty)
        for endpoint in spec.sync.endpoints
        if endpoint.targetnode and endpoint.idproperty
    }


def _schema_id_properties(node: Any, declared_ids: set[tuple[str, str]], *, strict: bool) -> list[Any]:
    """Properties that receive a uniqueness constraint on ``node``."""
    if strict:
        return [p for p in node.properties if (node.label, p.name) in declared_ids]
    return [p for p in node.properties if p.required and "id" in p.name.lower()]


async def _schema_uniqueness_constraints(
    driver: GraphDriver, spec: DomainSpec, db: str, breaker: Any, *, strict: bool
) -> tuple[int, list[str]]:
    """Create uniqueness constraints for declared identity or the admin heuristic."""
    declared_ids = _schema_declared_ids(spec, strict=strict)
    count = 0
    failed: list[str] = []
    for node in spec.ontology.nodes:
        label = sanitize_label(node.label)
        for prop in _schema_id_properties(node, declared_ids, strict=strict):
            cypher = f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.{sanitize_label(prop.name)} IS UNIQUE"
            try:
                await _schema_ensure(driver, db, cypher, breaker, strict=strict)
                count += 1
            # broad-except retained (#642): any uniqueness-constraint failure is logged and listed in failed
            except Exception as exc:
                logger.warning("Uniqueness constraint failed %s.%s: %s", label, prop.name, exc)
                failed.append(f"{label}.{prop.name} IS UNIQUE: {type(exc).__name__}: {exc}")
    return count, failed


async def _schema_obligation_constraints(
    driver: GraphDriver, db: str, breaker: Any, *, strict: bool
) -> tuple[int, list[str]]:
    """Create the graph-inference obligation constraint and optional sweep index."""
    from engine.config.settings import settings as _schema_settings

    if not _schema_settings.graph_inference_trigger_enabled:
        return 0, []
    from engine.feedback.graph_inference_trigger import obligation_constraint_cypher, obligation_sweep_index_cypher

    count = 0
    failed: list[str] = []
    try:
        await _schema_ensure(driver, db, obligation_constraint_cypher(), breaker, strict=strict)
        count += 1
    # broad-except retained (#642): any obligation-constraint failure is re-raised (strict) or logged and listed
    except Exception as exc:
        if not strict:
            raise
        logger.warning("Obligation constraint failed in %s: %s", db, exc)
        failed.append(f"ceg_inference_obligation_key: {type(exc).__name__}: {exc}")
    try:
        await _schema_ensure(driver, db, obligation_sweep_index_cypher(), breaker, strict=strict)
    # broad-except retained (#642): any obligation sweep index failure is logged; the index is optional
    except Exception as exc:
        logger.warning("Obligation sweep index failed in %s: %s", db, exc)
    return count, failed


async def _init_schema(driver: GraphDriver, spec: DomainSpec, *, strict: bool = False) -> int:
    """Create Neo4j constraints and indexes from ontology.

    Idempotent: every statement is ``CREATE CONSTRAINT ... IF NOT EXISTS``, so
    boot (D8, ``init_schema_at_boot_enabled``) and ``admin init_schema`` may both
    run it, concurrently included. Spec-required properties get a
    property-existence constraint where the server enforces one (Neo4j
    Enterprise). On Community Edition they are reported as not enforceable and
    skipped rather than failed: Community has no property-existence constraint.

    ``strict`` (boot): a required-property or uniqueness constraint that cannot
    be created raises once every statement has been attempted, instead of being
    logged and skipped (missing tenant database, missing privilege, data that
    violates the constraint). ``admin init_schema`` keeps the best-effort default.
    The Community-edition skip applies either way.
    """
    db = spec.domain.id
    from engine.graph.circuit_breaker import CircuitBreaker as _SchemaBreaker

    _driver_breaker = getattr(driver, "circuit_breaker", None)
    breaker = _driver_breaker if isinstance(_driver_breaker, _SchemaBreaker) else None
    required = _schema_required_properties(spec)
    edition = await _schema_probe_edition(driver, db, breaker, required)
    count, failed = await _schema_existence_constraints(driver, db, breaker, required, edition, strict=strict)
    unique_count, unique_failed = await _schema_uniqueness_constraints(driver, spec, db, breaker, strict=strict)
    count += unique_count
    failed.extend(unique_failed)
    obligation_count, obligation_failed = await _schema_obligation_constraints(driver, db, breaker, strict=strict)
    count += obligation_count
    failed.extend(obligation_failed)
    if strict and failed:
        msg = f"init_schema failed for {len(failed)} constraint(s) in database {db}: " + "; ".join(failed)
        raise RuntimeError(msg)
    return count


def _get_or_create_scheduler(spec: DomainSpec, driver: GraphDriver) -> GDSScheduler:
    state = get_state()
    domain_id = spec.domain.id
    if domain_id not in state.gds_schedulers:
        from engine.config.settings import settings as _gds_reg_settings

        scheduler = GDSScheduler(spec, driver)
        scheduler.register_jobs()
        # RU-007 / CEG-COR-016: boot registers its schedulers here too, so this
        # branch only runs for a domain boot did not start. With GDS disabled the
        # jobs are registered for manual trigger and no cron scheduler starts.
        if not _gds_reg_settings.gds_shared_scheduler_registry or _gds_reg_settings.gds_enabled:
            scheduler.start()
        state.gds_schedulers[domain_id] = scheduler
    result: GDSScheduler = state.gds_schedulers[domain_id]
    return result


# RU-006 / CEG-COR-015 (R1a-DEC-02): the sync `outcome` entity type used a
# second vocabulary. It maps onto the canonical success|failure|partial that
# handle_outcomes writes and every established reader counts.
_SYNC_OUTCOME_VOCABULARY: dict[str, str] = {
    "positive": "success",
    "negative": "failure",
    "neutral": "partial",
    "success": "success",
    "failure": "failure",
    "partial": "partial",
}


def _resulted_in_permitted(domain_spec: DomainSpec, record: dict[str, Any]) -> bool:
    """R3 / CEG-FIX-001: may the RESULTED_IN edge for this outcome be created?

    A rejection by CausalEdgeRuntimeValidator suppresses the edge (when
    enforcement is on); the outcome node is the observation and is still written.
    """
    if not domain_spec.causal.enabled:
        return True
    from engine.causal.causal_validator import CausalEdgeRuntimeValidator
    from engine.config.settings import settings as _causal_settings

    validator = CausalEdgeRuntimeValidator(domain_spec.causal)
    edge_record = {
        "edge_type": "RESULTED_IN",
        "source_ts": record.get("source_ts"),
        "target_ts": record.get("target_ts"),
        "confidence": record.get("confidence"),
    }
    _valid, rejected = validator.validate_batch([edge_record], "RESULTED_IN")
    if rejected:
        logger.info(
            "Causal validation rejected RESULTED_IN edge: %s",
            rejected[0].get("rejection_reason"),
        )
        return not _causal_settings.causal_rejection_enforcement_enabled
    return True


# OUTCOME-UNATTACHED: ``resulted_in_edges`` is the number of candidate-to-outcome edges
# the write that created the outcome made, summed over the matched candidate rows. Other
# edges into the outcome (a query entity's preference history) are not counted. The keyed writer stores that count (``resulted_in_candidate_edges``) and the
# causal decision (``resulted_in_permitted``) on the outcome, and a replay returns the
# stored values: its own causal inputs are not part of the outcome's identity.
_RESULTED_IN_PERMITTED_FIELD = "resulted_in_permitted"
_RESULTED_IN_EDGES_FIELD = "resulted_in_candidate_edges"
_PLAIN_RETURN = "RETURN o.outcome_id AS outcome_id"
_KEYED_RETURN = "RETURN DISTINCT o.outcome_id AS outcome_id, created,"
_KEYED_CREATED_AT = "o.created_at = datetime(),"


def _with_resulted_in_count(cypher: str, *, keyed: bool) -> str:
    """Return the candidate edges a write created as ``resulted_in_edges`` (stored on keyed outcomes)."""
    anchors = (_KEYED_RETURN, _KEYED_CREATED_AT) if keyed else (_PLAIN_RETURN,)
    if any(cypher.count(anchor) != 1 for anchor in anchors):
        msg = "outcome write has no single anchor to extend"
        raise RuntimeError(msg)
    if not keyed:
        created = "sum(CASE WHEN c IS NOT NULL AND $create_resulted_in THEN 1 ELSE 0 END)"
        return cypher.replace(
            _PLAIN_RETURN, f"WITH o, {created} AS resulted_in_edges\n    {_PLAIN_RETURN}, resulted_in_edges"
        )
    permitted = sanitize_label(_RESULTED_IN_PERMITTED_FIELD)
    edges = sanitize_label(_RESULTED_IN_EDGES_FIELD)
    created = "sum(CASE WHEN created AND c IS NOT NULL AND $create_resulted_in THEN 1 ELSE 0 END)"
    cypher = cypher.replace(_KEYED_CREATED_AT, f"o.{permitted} = $create_resulted_in,\n        {_KEYED_CREATED_AT}")
    return cypher.replace(
        _KEYED_RETURN,
        f"WITH o, created, {created} AS created_edges\n"
        f"    FOREACH (_ IN CASE WHEN created THEN [1] ELSE [] END | SET o.{edges} = created_edges)\n"
        f"    RETURN DISTINCT o.outcome_id AS outcome_id, o.{edges} AS resulted_in_edges, "
        f"o.{permitted} AS stored_{permitted}, created,",
    )


def _outcome_not_attached(rows: list[dict[str, Any]], create_resulted_in: bool, *, replayed: bool) -> bool:
    """True when the causal gate allowed the candidate edge and the outcome has none.

    Only a returned count of 0 is evidence; a row without the count claims nothing. A replay
    uses the decision stored by the first write; an outcome stored without one claims nothing.
    """
    if not rows or rows[0].get("resulted_in_edges") != 0:
        return False
    if replayed:
        return rows[0].get(f"stored_{_RESULTED_IN_PERMITTED_FIELD}") is True
    return create_resulted_in


def _outcome_feedback_fields(fingerprint: dict[str, Any]) -> tuple[str | None, bool | None]:
    """RU-006: optional ``fingerprint.dimension_scores`` / ``was_selected``.

    ``dimension_scores`` is a map of dimension name to a finite number, stored
    as sorted-key JSON (RU-005 codec) because Neo4j cannot hold a map property;
    ``was_selected`` is a bool. Either absent is stored as null. Raises
    ValueError on any other shape.
    """
    import math

    from engine.models.outcomes import encode_outcome_map

    raw_scores = fingerprint.get("dimension_scores")
    encoded: str | None = None
    if raw_scores is not None:
        if not isinstance(raw_scores, dict):
            msg = "fingerprint.dimension_scores must be a map of dimension -> number"
            raise ValueError(msg)
        for dim, score in raw_scores.items():
            numeric = isinstance(score, (int, float)) and not isinstance(score, bool)
            if not isinstance(dim, str) or not numeric or not math.isfinite(score):
                msg = f"fingerprint.dimension_scores[{dim!r}] must be a finite number"
                raise ValueError(msg)
        encoded = encode_outcome_map(raw_scores)
    was_selected = fingerprint.get("was_selected")
    if was_selected is not None and not isinstance(was_selected, bool):
        msg = "fingerprint.was_selected must be a boolean"
        raise ValueError(msg)
    return encoded, was_selected


def _build_outcome_write(
    domain_spec: DomainSpec,
    tenant: str,
    *,
    outcome_id: str,
    match_id: Any,
    candidate_id: Any,
    outcome: str,
    value: Any,
    fingerprint: Any,
    create_resulted_in: bool,
    keyed: bool = False,
    binding: dict[str, str] | None = None,
    scoring_context: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """The one outcome-record writer (handle_outcomes; sync ``outcome`` under RU-006).

    Writes the domain's ``feedbackloop.outcome_node_label`` node with the match
    fingerprint and a RESULTED_IN edge from the candidate found by its declared
    id (RU-002). With ``outcome_schema_unified`` the node also carries
    ``dimension_scores`` (JSON) and ``was_selected`` for score_feedback and
    discover_weights. Raises ValueError for a malformed fingerprint. OUTCOME-BIND:
    ``binding`` (``evaluation_id``, ``spec_digest``) is stored on the node when given.
    WP3: ``scoring_context`` (the ``_SCORING_CONTEXT_FIELDS`` values) is stored when given;
    without it neither form of the write names those properties.
    """
    from engine.config.settings import settings as _outcome_settings
    from engine.models.outcomes import encode_outcome_map

    unified = bool(_outcome_settings.outcome_schema_unified)
    if unified and not isinstance(fingerprint, dict):
        msg = "fingerprint must be a map"
        raise ValueError(msg)
    active_dimensions = fingerprint.get("active_dimensions", [])
    dimension_weights = fingerprint.get("dimension_weights", {})
    gates_passed = fingerprint.get("gates_passed", [])
    match_direction = fingerprint.get("match_direction")
    candidate_count = fingerprint.get("candidate_count", 0)
    feedback_fields = _outcome_feedback_fields(fingerprint) if unified else None

    # The outcome node label is the domain's (feedbackloop.outcome_node_label);
    # a pack that declares none is refused here, before any Cypher (Stage 2
    # follow-up), on both the outcomes and the sync-outcome path.
    outcome_label = _outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE)
    feedback_props = (
        ",\n        dimension_scores: $dimension_scores,\n        was_selected: $was_selected" if unified else ""
    )
    cypher = (
        f"\n    CREATE (o:{outcome_label} {{"
        """
        outcome_id: $outcome_id, match_id: $match_id,
        candidate_id: $candidate_id, outcome: $outcome,
        value: $value, created_at: datetime(), tenant: $tenant,
        domain_id: $domain_id,
        active_dimensions: $active_dimensions,
        dimension_weights: $dimension_weights,
        gates_passed: $gates_passed,
        match_direction: $match_direction,
        candidate_count: $candidate_count"""
        f"{feedback_props}"
        f"{_binding_props(binding)}"
        f"{_scoring_context_props(scoring_context)}"
        """
    })
    WITH o
    OPTIONAL MATCH (c {entity_id: $candidate_id})
    FOREACH (_ IN CASE WHEN c IS NOT NULL AND $create_resulted_in THEN [1] ELSE [] END |
        CREATE (c)-[:RESULTED_IN]->(o)
    )
    RETURN o.outcome_id AS outcome_id
    """
    )

    if keyed:
        cypher = _keyed_outcome_write_cypher(
            outcome_label, unified, binding=binding is not None, scoring_context=scoring_context is not None
        )

    # RU-005 / CEG-COR-056: one decodable encoding (JSON) for the map-valued
    # fingerprint field; off restores the Python repr writer.
    stored_dimension_weights = (
        encode_outcome_map(dimension_weights) if _outcome_settings.outcome_map_json_encoding else str(dimension_weights)
    )

    # RU-002: link the outcome to the candidate by its declared id property,
    # scoped to the fingerprint's direction when it names a declared one.
    outcome_candidate_predicate = _declared_id_predicate(domain_spec, "c", "candidate_id", match_direction)
    if outcome_candidate_predicate is not None:
        cypher = cypher.replace(
            "OPTIONAL MATCH (c {entity_id: $candidate_id})",
            f"OPTIONAL MATCH (c) WHERE {outcome_candidate_predicate}",
        )
    if _outcome_settings.outcome_unattached_signal_enabled:
        cypher = _with_resulted_in_count(cypher, keyed=keyed)
    parameters: dict[str, Any] = {
        "outcome_id": outcome_id,
        "match_id": match_id,
        "candidate_id": candidate_id,
        "outcome": outcome,
        "value": value,
        "tenant": tenant,
        "domain_id": domain_spec.domain.id,
        "active_dimensions": active_dimensions,
        "dimension_weights": stored_dimension_weights,
        "gates_passed": gates_passed,
        "match_direction": match_direction,
        "candidate_count": candidate_count,
        "create_resulted_in": create_resulted_in,
    }
    if keyed:
        parameters["request_token"] = uuid.uuid4().hex
    if feedback_fields is not None:
        parameters["dimension_scores"], parameters["was_selected"] = feedback_fields
    if binding is not None:
        parameters.update({name: binding[name] for name in _OUTCOME_BINDING_FIELDS})
    if scoring_context is not None:
        parameters.update({name: scoring_context[name] for name in _SCORING_CONTEXT_FIELDS})
    return cypher, parameters


_OUTCOME_BINDING_FIELDS = ("evaluation_id", "spec_digest")
_EVALUATION_ID_PATTERN = re.compile(EVALUATION_ID_PATTERN)
_SPEC_DIGEST_PATTERN = re.compile(SPEC_DIGEST_PATTERN)
# WP3: where an outcome's scoring context came from, stored with the outcome only under
# ``outcome_fingerprint_from_recorded_match_enabled`` (both writer forms).
_SCORING_CONTEXT_SOURCE_FIELD = "scoring_context_source"
_SCORING_CONTEXT_FIELDS = (
    _SCORING_CONTEXT_SOURCE_FIELD,  # ceg_recorded_match | caller | none
    "scoring_context_weights_recorded",  # whether the match recorded its effective weights
    "scoring_context_candidate_rank",  # 1-based rank among the recommended rows served
    "scoring_context_match_packet_id",  # packet_store row of CEG's own response
)


def _binding_props(binding: dict[str, str] | None) -> str:
    """OUTCOME-BIND: the CREATE-map entries for a binding; empty without one."""
    if binding is None:
        return ""
    return "".join(f",\n        {sanitize_label(name)}: ${sanitize_label(name)}" for name in _OUTCOME_BINDING_FIELDS)


def _scoring_context_props(scoring_context: dict[str, Any] | None) -> str:
    """WP3: the CREATE-map entries for the scoring-context provenance; empty without one."""
    if scoring_context is None:
        return ""
    return "".join(f",\n        {sanitize_label(name)}: ${sanitize_label(name)}" for name in _SCORING_CONTEXT_FIELDS)


def _outcome_binding_request(payload: dict[str, Any], tenant: str) -> dict[str, str] | None:
    """OUTCOME-BIND: the caller's ``evaluation_id`` / ``spec_digest`` pair, validated.

    None when the flag is off or the caller supplied neither key: no binding is invented.
    Supplying one without the other, or either malformed, is a ValidationError.
    """
    from engine.config.settings import settings as _bind_settings

    if not _bind_settings.outcome_evaluation_binding_enabled:
        return None
    if not any(name in payload for name in _OUTCOME_BINDING_FIELDS):
        return None
    evaluation_id, spec_digest = payload.get("evaluation_id"), payload.get("spec_digest")
    if not isinstance(evaluation_id, str) or not isinstance(spec_digest, str):
        msg = "evaluation_id and spec_digest must be supplied together, as strings"
        raise ValidationError(msg, action="outcomes", tenant=tenant)
    if _EVALUATION_ID_PATTERN.fullmatch(evaluation_id) is None:
        msg = "evaluation_id must be a match evaluation id (e_<64 hex>)"
        raise ValidationError(msg, action="outcomes", tenant=tenant)
    if _SPEC_DIGEST_PATTERN.fullmatch(spec_digest) is None:
        msg = "spec_digest of the evaluation must be sha256:<64 hex>"
        raise ValidationError(msg, action="outcomes", tenant=tenant)
    return {"evaluation_id": evaluation_id, "spec_digest": spec_digest}


class _OutcomeScoring(NamedTuple):
    """WP3: the fingerprint an outcome is written with and where its scoring context came from."""

    fingerprint: Any
    provenance: dict[str, Any]  # the _SCORING_CONTEXT_FIELDS values stored on the node
    match_packet_id: str | None  # packet_store row of the recorded match; None when nothing resolved


def _scoring_provenance(source: str, context: Any = None) -> dict[str, Any]:
    """The ``_SCORING_CONTEXT_FIELDS`` values; the three details are null unless a record resolved."""
    weights, rank, packet = _SCORING_CONTEXT_FIELDS[1:]
    return {
        _SCORING_CONTEXT_SOURCE_FIELD: source,
        weights: None if context is None else context.weights_recorded,
        rank: None if context is None else context.candidate_rank,
        packet: None if context is None else context.match_packet_id,
    }


async def _outcome_already_recorded(
    graph_driver: GraphDriver, domain_spec: DomainSpec, tenant: str, outcome_id: str
) -> bool:
    """WP3: whether a keyed outcome exists already, so its replay reads no recorded match.

    A read by the key the keyed writer MERGEs on. A first write that loses a race to another
    writer of the same key after this answers False reads the store once and then writes nothing.
    """
    label = sanitize_label(_outcome_label(domain_spec, tenant, "outcomes", "an outcome write"))
    cypher = f"MATCH (o:{label} {{outcome_id: $outcome_id}}) RETURN count(o) > 0 AS recorded"
    try:
        rows = await graph_driver.execute_query(
            cypher=cypher, parameters={"outcome_id": outcome_id}, database=domain_spec.domain.id
        )
    except GraphDriver.query_failures() as exc:
        raise ExecutionError(
            "Outcome write could not check for a prior recording; nothing written",
            action="outcomes",
            tenant=tenant,
            detail=str(exc),
        ) from exc
    return bool(rows and rows[0].get("recorded"))


async def _outcome_scoring_from_recorded_match(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    payload: dict[str, Any],
    fingerprint: Any,
    *,
    outcome_id: str,
    keyed: bool,
) -> _OutcomeScoring:
    """WP3: the fingerprint to write, with CEG's own record of the cited match in place of caller scores.

    Reads ``PacketStore.get_match_response(tenant, match_id)`` and takes the context of
    ``candidate_id`` from it, found by the id property of each candidate label of the
    recorded ``match_direction`` (as ``handle_match`` identified its rows). Resolved, the
    record replaces the caller's ``dimension_scores``, ``active_dimensions`` and
    ``candidate_count``, and its ``dimension_weights`` when the match recorded them
    (``fingerprint_with_context``). Nothing is taken from the record, and the caller's
    fingerprint is written as before, when the store has no usable record, the recorded
    direction names no candidate label of the served spec, the candidate was not
    recommended in that match, or the payload's ``spec_digest`` / ``evaluation_id`` /
    ``fingerprint.match_direction`` contradicts the record. The caller's fingerprint is
    validated first, so a request the writer refuses reads no store, and a keyed replay
    reads none either. Logs ids and a reason, never a body.
    """
    from engine.config.settings import settings as _context_settings
    from engine.feedback.match_scoring_context import (
        SOURCE_CALLER,
        SOURCE_NONE,
        SOURCE_RECORDED_MATCH,
        contradicts_outcome,
        fingerprint_with_context,
        scoring_context_for_candidate,
    )
    from engine.packet.packet_store import get_packet_store as _get_match_store

    if not isinstance(fingerprint, dict):
        # Not a map: the writer refuses it (or fails on it) exactly as before.
        return _OutcomeScoring(fingerprint, _scoring_provenance(SOURCE_NONE), None)
    caller_source = SOURCE_NONE if fingerprint.get("dimension_scores") is None else SOURCE_CALLER
    unresolved = _OutcomeScoring(fingerprint, _scoring_provenance(caller_source), None)
    if _context_settings.outcome_schema_unified:
        try:
            _outcome_feedback_fields(fingerprint)
        except ValueError as exc:
            raise ValidationError(str(exc), action="outcomes", tenant=tenant) from exc
    if keyed and await _outcome_already_recorded(graph_driver, domain_spec, tenant, outcome_id):
        return unresolved

    recorded = await _get_match_store().get_match_response(tenant, payload["match_id"])
    context = None
    if recorded is None:
        reason: str | None = "no_recorded_match"  # the store logged which case
    else:
        direction = recorded.data.get("match_direction")
        labels = [
            c.label
            for c in domain_spec.matchentities.candidate
            if isinstance(direction, str) and c.matchdirection == direction
        ]
        id_properties = list(dict.fromkeys(_candidate_id_property(domain_spec, label) for label in labels))
        context = scoring_context_for_candidate(recorded, payload["candidate_id"], id_properties=id_properties)
        if not labels:
            reason = "recorded_direction_not_declared"
        elif context is None:
            reason = "candidate_not_recommended"
        else:
            reason = contradicts_outcome(
                context,
                recorded_direction=direction,
                claimed_direction=fingerprint.get("match_direction"),
                claimed_spec_digest=payload.get("spec_digest"),
                claimed_evaluation_id=payload.get("evaluation_id"),
            )
    if context is None or reason is not None:
        logger.info(
            "Outcome scoring context not taken from a recorded match: reason=%s tenant=%s outcome_id=%s source=%s",
            reason,
            tenant,
            outcome_id,
            caller_source,
        )
        return unresolved
    logger.info(
        "Outcome scoring context taken from the recorded match: tenant=%s outcome_id=%s "
        "match_packet_id=%s candidate_rank=%s weights_recorded=%s",
        tenant,
        outcome_id,
        context.match_packet_id,
        context.candidate_rank,
        context.weights_recorded,
    )
    return _OutcomeScoring(
        fingerprint_with_context(fingerprint, context),
        _scoring_provenance(SOURCE_RECORDED_MATCH, context),
        context.match_packet_id,
    )


def _scoring_context_reply(scoring: _OutcomeScoring, rows: list[dict[str, Any]], *, replayed: bool) -> str:
    """WP3: the reply's ``scoring_context``: recorded | caller | none.

    A replay wrote nothing, so it reports what the stored outcome says. An outcome stored
    before the flag has no source; its scores, if it has any, can only be the caller's.
    """
    from engine.feedback.match_scoring_context import REPLY_BY_SOURCE, SOURCE_CALLER, SOURCE_NONE

    source = scoring.provenance[_SCORING_CONTEXT_SOURCE_FIELD]
    if replayed:
        row = rows[0] if rows else {}
        source = row.get(f"stored_{_SCORING_CONTEXT_SOURCE_FIELD}")
        if source not in REPLY_BY_SOURCE:
            source = SOURCE_CALLER if row.get("stored_dimension_scores_present") else SOURCE_NONE
    return REPLY_BY_SOURCE[source]


_OUTCOME_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$")
_OUTCOME_STORED_FIELDS = ("match_id", "candidate_id", "outcome", "tenant")
# What the keyed writer returns for the replay check: the identity plus the direction (CEG-15).
_OUTCOME_REPLAY_FIELDS = ("match_id", "candidate_id", "outcome", "tenant", "match_direction")
# CEG-03 / CEG-14: every property an outcome writer (both forms of _build_outcome_write),
# the replay binding, the propagation claim or the counterfactual claim owns on the
# outcome node. A preference-history SET on one would corrupt the observation, so the
# history write set may name none. tests/unit/test_outcome_preference_history.py reads
# every owner's Cypher and fails if one sets an outcome property missing here.
_PREFERENCE_RESERVED_OUTCOME_FIELDS = frozenset(
    (
        *_OUTCOME_STORED_FIELDS,
        *_OUTCOME_BINDING_FIELDS,
        *_SCORING_CONTEXT_FIELDS,
        _RESULTED_IN_PERMITTED_FIELD,
        _RESULTED_IN_EDGES_FIELD,
        "outcome_id",
        "value",
        "created_at",
        "domain_id",
        "active_dimensions",
        "dimension_weights",
        "gates_passed",
        "match_direction",
        "candidate_count",
        "dimension_scores",
        "was_selected",
        "_created_by_request",
        "query_entity_id",
        "query_entity_label",
        "query_entity_property",
        # engine/feedback/score_propagator.py: the keyed propagation claim.
        "_propagation_lock",
        "propagated_at",
        # engine/causal/counterfactual.py: the per-outcome generation claim (CEG-14). A
        # history value here would read as "already generated" and suppress scenarios.
        "_counterfactual_lock",
        "counterfactual_generated_at",
    )
)


def _validated_outcome_id(value: Any, tenant: str) -> str:
    """A caller-supplied outcome_id: the replay key (FEEDBACK-IDEMP-01)."""
    if not isinstance(value, str) or not _OUTCOME_ID_PATTERN.match(value):
        raise ValidationError(
            "outcome_id must be 1-128 characters of letters, digits, '_', '.', ':' or '-', starting alphanumeric",
            action="outcomes",
            tenant=tenant,
        )
    return value


def _outcome_id_constraint_query(outcome_label: str) -> str:
    """Uniqueness of ``outcome_id`` on the domain's outcome label (idempotent).

    MERGE alone cannot stop two concurrent first writes of one key both
    creating a node; the constraint makes the database refuse the second.
    A schema statement, so it runs in its own transaction, never with the write.
    """
    label = sanitize_label(outcome_label)
    return f"CREATE CONSTRAINT {_outcome_id_constraint_name(outcome_label)} IF NOT EXISTS FOR (o:{label}) REQUIRE o.outcome_id IS UNIQUE"


def _outcome_id_constraint_name(outcome_label: str) -> str:
    """The name of the ``outcome_id`` uniqueness constraint on ``outcome_label``."""
    return f"ceg_outcome_id_{sanitize_label(outcome_label)}"


# outcome_id_constraint_ensure_enabled: read the schema, create only when absent.
_OUTCOME_ID_CONSTRAINT_PRESENT_CYPHER = "SHOW CONSTRAINTS YIELD name WHERE name = $name RETURN name"
_OUTCOME_ID_CONSTRAINT_ATTEMPTS = 3
# Neo4j's answer to the CREATE when an index of the constraint's name stands without the constraint: a
# creation that lost a schema-lock deadlock after its index was built leaves that index behind, and every
# later CREATE is then refused. The server judges this under the exclusive lock on the name, which a running
# creation holds until it ends, so what the answer names is a leftover and not a creation in progress.
# SHOW INDEXES cannot tell the two apart: both are POPULATING and have no owner.
_LEFTOVER_INDEX_CODE = "Neo.ClientError.Schema.IndexWithNameAlreadyExists"
_LEFTOVER_INDEX_CYPHER = (
    "SHOW INDEXES YIELD name, type, entityType, labelsOrTypes, properties, owningConstraint "
    "WHERE name = $name AND owningConstraint IS NULL AND type = 'RANGE' AND entityType = $entity_type "
    "AND labelsOrTypes = [$label] AND properties = $properties RETURN name"
)


def _keyed_outcome_write_cypher(
    outcome_label: str, unified: bool, binding: bool = False, scoring_context: bool = False
) -> str:
    """MERGE form of the outcome write for a caller-supplied outcome_id.

    The node is created once; a replay matches it and changes nothing.
    ``created`` is true only for the transaction whose per-request token was
    written ON CREATE (the token is removed before commit). RESULTED_IN is only
    created with the node. The stored identity fields are returned so the
    handler can refuse a replay whose content differs. WP3: with ``scoring_context`` the
    provenance is set with the node and the stored source is returned, so a replay reports
    where the first write's scores came from.
    """
    label = sanitize_label(outcome_label)
    fields = [
        "match_id",
        "candidate_id",
        "outcome",
        "value",
        "tenant",
        "domain_id",
        "active_dimensions",
        "dimension_weights",
        "gates_passed",
        "match_direction",
        "candidate_count",
    ]
    if unified:
        fields += ["dimension_scores", "was_selected"]
    if binding:
        fields += list(_OUTCOME_BINDING_FIELDS)
    if scoring_context:
        fields += list(_SCORING_CONTEXT_FIELDS)
    # Property and parameter names are code constants; sanitize_label keeps them identifiers (C-009).
    assignments = ",\n        ".join(f"o.{sanitize_label(name)} = ${sanitize_label(name)}" for name in fields)
    replay_fields = (*_OUTCOME_REPLAY_FIELDS, *_OUTCOME_BINDING_FIELDS) if binding else _OUTCOME_REPLAY_FIELDS
    stored = ", ".join(f"o.{sanitize_label(name)} AS stored_{sanitize_label(name)}" for name in replay_fields)
    if scoring_context:
        source = sanitize_label(_SCORING_CONTEXT_SOURCE_FIELD)
        stored += f", o.{source} AS stored_{source}, o.dimension_scores IS NOT NULL AS stored_dimension_scores_present"
    return f"""
    MERGE (o:{label} {{outcome_id: $outcome_id}})
    ON CREATE SET
        {assignments},
        o.created_at = datetime(),
        o._created_by_request = $request_token
    WITH o, coalesce(o._created_by_request = $request_token, false) AS created
    REMOVE o._created_by_request
    WITH o, created
    OPTIONAL MATCH (c {{entity_id: $candidate_id}})
    FOREACH (_ IN CASE WHEN created AND c IS NOT NULL AND $create_resulted_in THEN [1] ELSE [] END |
        CREATE (c)-[:RESULTED_IN]->(o)
    )
    RETURN DISTINCT o.outcome_id AS outcome_id, created, {stored}
    """


def _keyed_outcome_replayed(
    rows: list[dict[str, Any]],
    expected: dict[str, Any],
    tenant: str,
) -> bool:
    """Whether a keyed outcome write matched an existing node (a replay).

    A replay whose identity fields differ from the stored outcome is refused:
    one outcome_id names one observation.
    """
    if not rows:
        raise ExecutionError("Outcome write returned no row", action="outcomes", tenant=tenant)
    row = rows[0]
    if row.get("created"):
        return False
    conflicts = sorted(name for name in _OUTCOME_STORED_FIELDS if row.get(f"stored_{name}") != expected.get(name))
    if conflicts:
        raise ValidationError(
            f"outcome_id {expected['outcome_id']!r} is already recorded with different {', '.join(conflicts)}",
            action="outcomes",
            tenant=tenant,
        )
    from engine.config.settings import settings as _replay_settings

    # CEG-15: the direction is part of the observation, checked here so a replay
    # into a direction with no history plan (no claim) is refused as well.
    stored_direction = row.get("stored_match_direction") or None
    if _replay_settings.outcome_preference_history_enabled and stored_direction != (
        expected.get("match_direction") or None
    ):
        raise ValidationError(
            f"outcome_id {expected['outcome_id']!r} is already recorded under match direction "
            f"{stored_direction!r}; a replay cannot change it",
            action="outcomes",
            tenant=tenant,
        )
    # OUTCOME-BIND: a replay that cites an evaluation must cite the one stored with the outcome
    # (an outcome first recorded without one included); a replay writes nothing, so a different
    # binding would be acknowledged without being persisted.
    binding_conflicts = sorted(
        name for name in _OUTCOME_BINDING_FIELDS if name in expected and row.get(f"stored_{name}") != expected[name]
    )
    if binding_conflicts:
        raise ValidationError(
            f"outcome_id {expected['outcome_id']!r} is already recorded with a different evaluation binding "
            f"({', '.join(binding_conflicts)}); a replay cannot change it",
            action="outcomes",
            tenant=tenant,
        )
    return True


_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1


def _preference_history_plan(
    domain_spec: DomainSpec,
    tenant: str,
    payload: dict[str, Any],
    outcome_label: str,
) -> list[tuple[str, dict[str, Any]]]:
    """The writes that put one outcome in the shape ``preference_attention`` reads (L8, item 3).

    ``preference_attention`` reads ``(qe)-[:<outcome_relation>]->(o:<outcome
    node>)`` with ``o.<success_property>`` and ``o.<outcome community property>``;
    the outcome writer links only the candidate to ``o``. With
    ``outcome_preference_history_enabled`` and a payload ``query_entity_id``,
    each ``preference_attention`` dimension of the outcome's direction gets one
    statement: ``MERGE`` the query entity's edge to the outcome node, store the
    outcome under the dimension's success property and copy the candidate's
    declared community onto the outcome. Labels and properties pass
    ``sanitize_label``; every value is a parameter. Validated before the
    outcome is written, so a refusal writes nothing. Empty when the flag is
    off, the payload names no query entity or the pack has no such dimension.
    """
    from engine.config.schema import ComputationType
    from engine.config.settings import settings as _history_settings

    query_entity_id = payload.get("query_entity_id")
    if not _history_settings.outcome_preference_history_enabled or query_entity_id is None:
        return []
    _validate_query_entity_id(query_entity_id, tenant)
    fingerprint = payload.get("fingerprint") or {}
    direction = fingerprint.get("match_direction") if isinstance(fingerprint, dict) else None
    dimensions = _preference_attention_dimensions(domain_spec, direction, ComputationType)
    if not dimensions:
        return []
    query_label, query_id = _preference_query_identity(domain_spec, direction, tenant)
    label = sanitize_label(outcome_label)
    candidate_predicate = _declared_id_predicate(domain_spec, "c", "candidate_id", direction)
    if candidate_predicate is None:
        candidate_predicate = "c." + _FALLBACK_CANDIDATE_ID_PROPERTY + " = $candidate_id"
    ctx = {
        "tenant": tenant,
        "outcome_label": outcome_label,
        "label": label,
        "query_label": query_label,
        "query_id": query_id,
        "candidate_predicate": candidate_predicate,
        "feedback": domain_spec.feedbackloop,
        "declared_community": bool(_history_settings.preference_attention_declared_community_enabled),
    }
    plan: list[tuple[str, dict[str, Any]]] = []
    # CEG-03: the complete history write set, property -> (dimension, role, value or source),
    # so no two dimensions write one property differently.
    write_set: dict[str, tuple[str, str, str]] = {}
    for dim in dimensions:
        plan.append(_preference_dimension_statement(dim, ctx, write_set))
    return plan


def _validate_query_entity_id(query_entity_id: Any, tenant: str) -> None:
    """Refuse a query_entity_id that is empty, boolean, or outside signed 64-bit."""
    if (
        isinstance(query_entity_id, bool)
        or not isinstance(query_entity_id, str | int)
        or query_entity_id == ""
        or (isinstance(query_entity_id, int) and not _INT64_MIN <= query_entity_id <= _INT64_MAX)
    ):
        msg = "query_entity_id must be a non-empty string or a signed 64-bit integer"
        raise ValidationError(msg, action="outcomes", tenant=tenant)


def _preference_attention_dimensions(domain_spec: DomainSpec, direction: Any, computation_type: Any) -> list[Any]:
    """preference_attention dimensions that apply to the outcome's direction."""
    return [
        d
        for d in domain_spec.scoring.dimensions
        if d.computation == computation_type.PREFERENCEATTENTION
        and (direction is None or not d.matchdirections or direction in d.matchdirections)
    ]


def _preference_query_identity(domain_spec: DomainSpec, direction: Any, tenant: str) -> tuple[str, str]:
    """The single query-entity label and its sanitized id property."""
    query_labels = [
        q.label for q in domain_spec.matchentities.queryentity if direction is None or q.matchdirection == direction
    ]
    query_labels = list(dict.fromkeys(query_labels))
    if len(query_labels) != 1:
        raise ValidationError(
            "query_entity_id needs one query entity label: name a declared fingerprint.match_direction "
            f"(found {len(query_labels)} candidate labels)",
            action="outcomes",
            tenant=tenant,
        )
    return sanitize_label(query_labels[0]), sanitize_label(_candidate_id_property(domain_spec, query_labels[0]))


def _preference_claim(
    write_set: dict[str, tuple[str, str, str]],
    prop: str,
    name: str,
    role: str,
    source: str,
    *,
    tenant: str,
) -> None:
    """Record one history write, refusing two dimensions that would store the same property differently."""
    prior = write_set.setdefault(prop, (name, role, source))
    if prior[1:] == (role, source):
        return
    if prior[1] == role == "success":
        detail = f"declare different success_values ({prior[2]!r}, {source!r}); one would overwrite the other"
    else:
        detail = f"would both write it (as {prior[1]} from {prior[2]!r} and as {role} from {source!r})"
    raise ValidationError(
        f"preference_attention dimensions {prior[0]!r} and {name!r} both store {role if prior[1] == role else 'outcome'} "
        f"property {prop!r} but {detail}",
        action="outcomes",
        tenant=tenant,
    )


def _preference_success_value(dim: Any, tenant: str) -> str:
    """The declared success_value the preference_attention reader compares against."""
    metadata = dim.metadata
    success_value = metadata.success_value if metadata else None
    if not isinstance(success_value, str) or not success_value.strip():
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} declares no non-empty success_value, "
            "so no stored outcome could match the value its reader compares against",
            action="outcomes",
            tenant=tenant,
        )
    if success_value in ("failure", "partial"):
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} declares success_value {success_value!r}, "
            "an outcome that is not a success; its history would count non-successes",
            action="outcomes",
            tenant=tenant,
        )
    return success_value


def _preference_outcome_community(dim: Any, metadata: Any, *, declared_community: bool) -> str:
    """The outcome property that stores the candidate community snapshot."""
    if declared_community:
        return sanitize_label((metadata.outcome_community_property if metadata else None) or dim.candidateprop)
    from engine.config.structural_vocabulary import _LEGACY_DEFAULTS

    return _LEGACY_DEFAULTS["community"]


def _preference_dimension_statement(
    dim: Any, ctx: dict[str, Any], write_set: dict[str, tuple[str, str, str]]
) -> tuple[str, dict[str, Any]]:
    """Validate one preference_attention dimension and compile its history write."""
    tenant = str(ctx["tenant"])
    metadata = dim.metadata
    declared_node = metadata.outcome_node if metadata else None
    if declared_node is not None and declared_node != ctx["outcome_label"]:
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} reads outcome node {declared_node!r}, "
            f"but outcomes are written as {ctx['outcome_label']!r}",
            action="outcomes",
            tenant=tenant,
        )
    if not dim.candidateprop:
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} declares no candidateprop (its community property)",
            action="outcomes",
            tenant=tenant,
        )
    relation = sanitize_label((metadata.outcome_relation if metadata else None) or ctx["feedback"].outcome_edge_type)
    success_property = sanitize_label((metadata.success_property if metadata else None) or "outcome_type")
    success_value = _preference_success_value(dim, tenant)
    if success_property in _PREFERENCE_RESERVED_OUTCOME_FIELDS:
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} declares success_property {success_property!r}, "
            "an outcome identity field the history must not overwrite",
            action="outcomes",
            tenant=tenant,
        )
    candidate_community = sanitize_label(dim.candidateprop)
    outcome_community = sanitize_label(
        _preference_outcome_community(dim, metadata, declared_community=bool(ctx["declared_community"]))
    )
    if outcome_community in _PREFERENCE_RESERVED_OUTCOME_FIELDS or outcome_community == success_property:
        raise ValidationError(
            f"preference_attention dimension {dim.name!r} stores its community in {outcome_community!r}, "
            "an outcome identity field or its own success property",
            action="outcomes",
            tenant=tenant,
        )
    _preference_claim(write_set, success_property, dim.name, "success", success_value, tenant=tenant)
    _preference_claim(write_set, outcome_community, dim.name, "community", candidate_community, tenant=tenant)
    outcome_label = sanitize_label(str(ctx["label"]))
    query_label = sanitize_label(str(ctx["query_label"]))
    query_id = sanitize_label(str(ctx["query_id"]))
    cypher = (
        _MATCH_OUTCOME + outcome_label + " {outcome_id: $outcome_id})\n"
        "MATCH (qe:" + query_label + ") WHERE qe." + query_id + " = $query_entity_id\n"
        "OPTIONAL MATCH (c) WHERE " + ctx["candidate_predicate"] + "\n"
        "WITH o, qe, head(collect(c)) AS c\n"
        "MERGE (qe)-[:" + relation + "]->(o)\n"
        "SET o."
        + success_property
        + " = CASE WHEN $outcome = 'success' THEN $success_value ELSE $outcome END, o."
        + outcome_community
        + " = coalesce(o."
        + outcome_community
        + ", c."
        + candidate_community
        + ")\n"
        "RETURN count(o) AS linked"
    )
    params = {
        "success_value": success_value,
        "query_entity_label": ctx["query_label"],
        "query_entity_property": ctx["query_id"],
    }
    return dim.name, {"cypher": cypher, "params": params}


class _OutcomeWriteRefused(ExpectedWriteOutcome):
    """Rolls back the outcome-and-history transaction, carrying the handler error to raise."""

    def __init__(self, error: Exception) -> None:
        super().__init__(str(error))
        self.error = error


def _preference_claim_cypher(outcome_label: str) -> str:
    """Bind the outcome to its resolved query entity once; returns the one it was already bound to.

    CEG-04: the binding is the resolved graph identity: the query entity's label
    for the outcome's direction, the id property that resolved it, and its id. So
    one local id under another label, or resolved through another property, is
    another entity. CEG-15: the binding also carries the outcome's direction,
    ``o.match_direction`` written once with the outcome; one label can serve two
    directions with different history plans. A binding stored before the label
    and id property were (a legacy binding) is returned as stored and never
    completed from graph evidence: the replay that meets it is refused.
    """
    label = sanitize_label(outcome_label)
    return (
        _MATCH_OUTCOME + label + " {outcome_id: $outcome_id})\n"
        "WITH o, o.query_entity_id AS prior, o.match_direction AS prior_direction,\n"
        "     o.query_entity_label AS prior_label, o.query_entity_property AS prior_property\n"
        "SET o.query_entity_id = coalesce(prior, $query_entity_id),\n"
        "    o.query_entity_label = CASE WHEN prior IS NULL THEN $query_entity_label ELSE prior_label END,\n"
        "    o.query_entity_property = CASE WHEN prior IS NULL THEN $query_entity_property ELSE prior_property END\n"
        "RETURN prior, prior_label, prior_property, prior_direction"
    )


def _preference_replay_guard_cypher(outcome_label: str, query_label: str, query_property: str) -> str:
    """On a keyed replay, whether the query entity resolves to exactly one node that is not the candidate.

    The history statements ``MATCH`` every ``query_label`` node whose
    ``query_property`` holds the id; on an id property without a uniqueness
    constraint that can be several nodes, the outcome's candidate among them.
    A replay links history only when the match is one node and that node does
    not carry the outcome's ``candidate_id`` in any property (the rule the legacy
    evidence uses); zero, several or the candidate refuse the replay before any
    ``MERGE``.
    """
    label = sanitize_label(outcome_label)
    query = sanitize_label(query_label)
    query_id = sanitize_label(query_property)
    return (
        _MATCH_OUTCOME + label + " {outcome_id: $outcome_id})\n"
        "OPTIONAL MATCH (qe:" + query + ") WHERE qe." + query_id + " = $query_entity_id\n"
        "WITH o, collect(qe) AS matched\n"
        "RETURN size(matched) = 1\n"
        "       AND NOT any(k IN keys(matched[0]) WHERE matched[0][k] = o.candidate_id) AS resolvable,\n"
        "       size(matched) AS matched_count"
    )


async def _write_outcome_with_preference_history(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    *,
    outcome: tuple[str, dict[str, Any]],
    keyed: bool,
    plan: list[tuple[str, dict[str, Any]]],
    history: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool, dict[str, Any]]:
    """Write the outcome and its preference history in one transaction (L8 item 3).

    All or nothing: a failure rolls the outcome back too, so a retry is a first
    write and every completion step after it runs once. A keyed replay whose
    identity differs, or that names a different query entity than the outcome
    was recorded for, is refused and changes nothing. Returns the outcome rows,
    whether the write was a replay, and the dimensions linked.
    """
    cypher, parameters = outcome
    first = plan[0][1]["params"]
    claim = _preference_claim_cypher(_outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE))
    guard = _preference_replay_guard_cypher(
        _outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE),
        first["query_entity_label"],
        first["query_entity_property"],
    )
    # CEG-04: the resolved query entity (its label for this direction, every plan
    # statement carries the same one) is part of the binding, not only its local id.
    binding = {
        **history,
        "query_entity_label": first["query_entity_label"],
        "query_entity_property": first["query_entity_property"],
        "match_direction": parameters.get("match_direction"),
    }

    async def _work(tx: Any) -> tuple[list[dict[str, Any]], bool, list[str]]:
        rows = await (await tx.run(cypher, parameters)).data()
        try:
            replayed = keyed and _keyed_outcome_replayed(rows, parameters, tenant)
        except (ValidationError, ExecutionError) as exc:
            raise _OutcomeWriteRefused(exc) from exc
        [bound] = await (await tx.run(claim, binding)).data() or [{"prior": None}]
        prior = bound.get("prior")
        if prior is not None and (bound.get("prior_direction") or None) != (binding["match_direction"] or None):
            raise _OutcomeWriteRefused(
                ValidationError(
                    f"outcome_id {parameters['outcome_id']!r} is already recorded under match direction "
                    f"{bound.get('prior_direction')!r}; a replay cannot change it",
                    action="outcomes",
                    tenant=tenant,
                )
            )
        if prior is not None and None in (bound.get("prior_label"), bound.get("prior_property")):
            # A legacy binding (stored before its label and id property were) fails
            # closed: graph evidence cannot tell its query entity apart reliably.
            raise _OutcomeWriteRefused(
                ValidationError(
                    f"outcome_id {parameters['outcome_id']!r} was recorded before its query entity's label "
                    "and id property were stored; a keyed replay cannot resolve it. Record the outcome "
                    "again without outcome_id, or under a new outcome_id with the current pack",
                    action="outcomes",
                    tenant=tenant,
                )
            )
        if prior is not None and (prior, bound.get("prior_label"), bound.get("prior_property")) != (
            binding["query_entity_id"],
            binding["query_entity_label"],
            binding["query_entity_property"],
        ):
            raise _OutcomeWriteRefused(
                ValidationError(
                    f"outcome_id {parameters['outcome_id']!r} is already recorded for another query entity",
                    action="outcomes",
                    tenant=tenant,
                )
            )
        if replayed and prior is None:
            # "No query entity" is part of the observation: an outcome first
            # recorded without one cannot gain one on replay. The claim above is
            # rolled back with the transaction, so nothing changes.
            raise _OutcomeWriteRefused(
                ValidationError(
                    f"outcome_id {parameters['outcome_id']!r} was recorded without a query entity; "
                    "a replay cannot add one",
                    action="outcomes",
                    tenant=tenant,
                )
            )
        if replayed:
            # CEG-04: a replay links history from exactly one verified query node.
            [verdict] = await (await tx.run(guard, binding)).data() or [{"resolvable": False, "matched_count": 0}]
            if not verdict.get("resolvable"):
                raise _OutcomeWriteRefused(
                    ValidationError(
                        f"outcome_id {parameters['outcome_id']!r}: the query entity does not resolve to exactly "
                        f"one node other than the outcome's candidate ({verdict.get('matched_count')} matched); "
                        "a replay cannot link its history",
                        action="outcomes",
                        tenant=tenant,
                    )
                )
        linked = []
        for name, statement in plan:
            result = await (await tx.run(statement["cypher"], {**history, **statement["params"]})).data()
            if result and result[0].get("linked"):
                linked.append(name)
        return rows, replayed, linked

    rows, replayed, linked = await graph_driver.execute_write(_work, database=domain_spec.domain.id)
    return rows, replayed, {"query_entity_id": history["query_entity_id"], "linked_dimensions": linked}


def _load_outcomes_spec(domain_loader: DomainPackLoader, tenant: str, binding: dict[str, str] | None) -> DomainSpec:
    """Load the tenant spec, using the served revision when an outcome cites a binding."""
    if binding is None:
        domain_spec = domain_loader.load_domain(tenant)
        _enforce_capability(tenant, "outcomes", domain_spec)
        return domain_spec
    domain_spec, served = domain_loader.load_domain_revision(tenant)
    _enforce_capability(tenant, "outcomes", domain_spec)
    if binding["spec_digest"] != f"sha256:{served['sha256']}":
        raise OutcomeEvaluationMismatchError(
            "Outcome cites an evaluation whose spec_digest is not the tenant's served revision",
            action="outcomes",
            tenant=tenant,
            detail="outcome_evaluation_spec_mismatch",
        )
    return domain_spec


def _constraint_confirmed(graph_driver: GraphDriver, database: str, statement: str) -> bool:
    """``constraint_ensure_memo_enabled``: this process confirmed the constraint recently; skip the ensure.

    Off: always False, so every request ensures. The memo is EngineState's:
    bounded, expiring, per (driver, database, constraint statement).
    """
    from engine.config.settings import settings as _memo_settings

    return bool(_memo_settings.constraint_ensure_memo_enabled) and get_state().constraint_confirmed(
        graph_driver, database, statement
    )


def _confirm_constraint(graph_driver: GraphDriver, database: str, statement: str, asked_at: float) -> None:
    """Remember a constraint whose ensure just returned (``constraint_ensure_memo_enabled`` only).

    Never called for an ensure that raised or has not returned, so a failed or
    in-flight ensure covers no request.
    """
    from engine.config.settings import settings as _memo_settings

    if _memo_settings.constraint_ensure_memo_enabled:
        get_state().confirm_constraint(graph_driver, database, statement, asked_at)


async def _ensure_keyed_outcome_constraint(
    graph_driver: GraphDriver, domain_spec: DomainSpec, tenant: str, *, keyed: bool
) -> None:
    """Create the outcome_id uniqueness constraint before a keyed write.

    Under ``constraint_ensure_memo_enabled`` the ensure is skipped while this
    process holds a confirmation of the constraint in this database younger than
    the memo's TTL; either ensure below, once it returned, is that confirmation.
    """
    if not keyed:
        return
    from engine.config.settings import settings as _constraint_settings

    confirmation: tuple[str, str] | None = None
    if _constraint_settings.constraint_ensure_memo_enabled:
        confirmation = (
            domain_spec.domain.id,
            _outcome_id_constraint_query(_outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE)),
        )
        if _constraint_confirmed(graph_driver, *confirmation):
            return
    asked_at = time.monotonic()
    if _constraint_settings.outcome_id_constraint_ensure_enabled:
        await _ensure_outcome_id_constraint_present(graph_driver, domain_spec, tenant)
    else:
        try:
            await graph_driver.execute_query(
                cypher=_outcome_id_constraint_query(_outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE)),
                database=domain_spec.domain.id,
            )
        # broad-except retained (#642): any outcome write failure becomes ExecutionError (failure contract)
        except Exception as exc:
            if not _names_a_leftover_index(exc):
                raise ExecutionError(
                    "Outcome write could not enforce outcome_id uniqueness; nothing written",
                    action="outcomes",
                    tenant=tenant,
                    detail=str(exc),
                ) from exc
            await _ensure_outcome_id_constraint_present(graph_driver, domain_spec, tenant, failure=exc)
    if confirmation is not None:
        _confirm_constraint(graph_driver, *confirmation, asked_at)


def _names_a_leftover_index(failure: Exception | None) -> bool:
    return getattr(failure, "code", None) == _LEFTOVER_INDEX_CODE


async def _drop_leftover_index(graph_driver: GraphDriver, database: str, index: dict[str, Any]) -> None:
    """Drop the index a failed creation of a uniqueness constraint left behind.

    Called only after the server answered ``_LEFTOVER_INDEX_CODE``. Another caller may
    have cleared the leftover since and be creating the constraint again; the server
    then holds this DROP on the name lock until that creation ends and refuses it,
    because the index belongs to the constraint. No ``IF EXISTS``: that form takes a
    lock on the label first, and with it the DROP could deadlock a running creation. A
    refused DROP is an expected answer, not an outage; the caller reads the schema again.
    """
    name = index["name"]  # built from a sanitised label or type only, so a plain identifier
    if not await graph_driver.execute_query(cypher=_LEFTOVER_INDEX_CYPHER, parameters=index, database=database):
        return

    async def _drop(tx: Any) -> None:
        try:
            await (await tx.run(f"DROP INDEX {name}")).consume()
        except (ClientError, DatabaseError) as exc:
            raise ExpectedWriteOutcome(str(exc)) from exc

    try:
        await graph_driver.execute_write(_drop, database=database)
    except ExpectedWriteOutcome as refused:
        logger.info("Index %s in database %s was not dropped: %s", name, database, refused)
        return
    logger.warning("Dropped index %s in database %s: a failed creation left it without its constraint", name, database)


def _outcome_id_index(outcome_label: str) -> dict[str, Any]:
    """The ``outcome_id`` constraint's index, as ``_LEFTOVER_INDEX_CYPHER`` asks for it."""
    name, label = _outcome_id_constraint_name(outcome_label), sanitize_label(outcome_label)
    return {"name": name, "entity_type": "NODE", "label": label, "properties": ["outcome_id"]}


async def _ensure_outcome_id_constraint_present(
    graph_driver: GraphDriver, domain_spec: DomainSpec, tenant: str, *, failure: Exception | None = None
) -> None:
    """Make sure the outcome_id constraint exists, without a schema statement per write.

    Read first, so an established database runs no schema statement. A missing
    constraint is created in a managed transaction, which the driver retries when
    concurrent first callers deadlock on the schema lock; after a failure the
    schema is read again, since a concurrent caller may have created it. A failure
    (``failure``: the caller's own) that names a leftover index is followed by that
    index's removal. Bounded: after ``_OUTCOME_ID_CONSTRAINT_ATTEMPTS`` the write is
    refused, nothing written.
    """
    outcome_label = _outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE)
    name = _outcome_id_constraint_name(outcome_label)
    database = domain_spec.domain.id
    for _ in range(_OUTCOME_ID_CONSTRAINT_ATTEMPTS):
        try:
            if _names_a_leftover_index(failure):
                await _drop_leftover_index(graph_driver, database, _outcome_id_index(outcome_label))
            present = await graph_driver.execute_query(
                cypher=_OUTCOME_ID_CONSTRAINT_PRESENT_CYPHER, parameters={"name": name}, database=database
            )
            if present:
                return
            await graph_driver.execute_write(
                cypher=_outcome_id_constraint_query(outcome_label), parameters={}, database=database
            )
        # broad-except retained (#642): any schema read/create failure is re-checked, then becomes ExecutionError
        except Exception as exc:
            failure = exc
            continue
        return
    raise ExecutionError(
        "Outcome write could not enforce outcome_id uniqueness; nothing written",
        action="outcomes",
        tenant=tenant,
        detail=str(failure),
    ) from failure


async def _execute_outcome_write(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    write: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool, dict[str, Any] | None]:
    """Write the outcome, with preference history in the same transaction when planned."""
    preference_history: dict[str, Any] | None = None
    replayed = False
    try:
        if write["preference_plan"]:
            write_rows, replayed, preference_history = await _write_outcome_with_preference_history(
                graph_driver,
                domain_spec,
                tenant,
                outcome=(write["cypher"], write["parameters"]),
                keyed=write["keyed"],
                plan=write["preference_plan"],
                history={
                    "outcome_id": write["outcome_id"],
                    "outcome": write["outcome"],
                    "candidate_id": write["candidate_id"],
                    "query_entity_id": write["query_entity_id"],
                },
            )
        else:
            write_rows = await graph_driver.execute_query(
                cypher=write["cypher"],
                parameters=write["parameters"],
                database=domain_spec.domain.id,
            )
    except _OutcomeWriteRefused as refused:
        raise refused.error from None
    # broad-except retained (#642): any preference-update failure becomes ExecutionError (failure contract)
    except Exception as exc:
        # constraint_ensure_memo_enabled: a failed write is no evidence the constraint still stands.
        get_state().forget_constraints(domain_spec.domain.id)
        raise ExecutionError(
            "Outcome write failed",
            action="outcomes",
            tenant=tenant,
            detail=str(exc),
        ) from exc
    if not write["preference_plan"]:
        replayed = write["keyed"] and _keyed_outcome_replayed(write_rows, write["parameters"], tenant)
    return write_rows, replayed, preference_history


async def _outcome_counterfactual(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    tenant: str,
    outcome_id: str,
    outcome: str,
    *,
    replayed: bool,
    retry_safe: bool,
) -> None:
    """Generate counterfactuals for a failure outcome; failures are logged, never raised."""
    if not (domain_spec.counterfactual.enabled and outcome == "failure" and (not replayed or retry_safe)):
        return
    try:
        from engine.causal.counterfactual import CounterfactualGenerator

        generator = CounterfactualGenerator(
            counterfactual_spec=domain_spec.counterfactual,
            graph_driver=graph_driver,
            domain_id=domain_spec.domain.id,
            outcome_label=_outcome_label(domain_spec, tenant, "outcomes", "counterfactual generation"),
        )
        await generator.generate_for_outcome(outcome_id)
    # broad-except retained (#642): counterfactual generation is non-fatal for an outcome; any failure is logged
    except Exception:
        logger.warning("Counterfactual generation failed for %s", outcome_id, exc_info=True)


def _outcome_base_response(
    outcome_id: str,
    preference_history: dict[str, Any] | None,
    *,
    replayed: bool,
    create_resulted_in: bool,
    write_rows: list[dict[str, Any]],
    unattached_enabled: bool,
    tenant: str,
) -> dict[str, Any]:
    """The recorded-outcome payload before feedback, persistence and causal extras."""
    response: dict[str, Any] = {"status": "recorded", "outcome_id": outcome_id}
    if preference_history is not None:
        response["preference_history"] = preference_history
    if replayed:
        response["replayed"] = True
        logger.info("Outcome replay tenant=%s outcome_id=%s", tenant, outcome_id)
    elif not create_resulted_in:
        response["rejected_count"] = 1
    if unattached_enabled and _outcome_not_attached(write_rows, create_resulted_in, replayed=replayed):
        response["outcome_not_attached"] = True
    return response


async def _outcome_feedback(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    response: dict[str, Any],
    outcome_data: dict[str, Any],
) -> None:
    """Propagate a recorded outcome through the feedback loop when it is effective."""
    if not _feedback_effective(domain_spec):
        return
    from engine.feedback.convergence import ConvergenceLoop

    loop = ConvergenceLoop(graph_driver, domain_spec)
    response["feedback"] = await loop.on_outcome_recorded(outcome_data)


async def _outcome_persist(
    payload: dict[str, Any],
    tenant: str,
    response: dict[str, Any],
    recorded: dict[str, Any],
    *,
    replayed: bool,
    recorded_match_packet_id: str | None = None,
) -> None:
    """Link a newly recorded outcome to PacketStore when persistence is enabled.

    WP3: ``recorded_match_packet_id`` (the row CEG stored for the match, which the
    consumer's wire packet id never names) replaces ``payload.match_packet_id`` when given.
    """
    from engine.config.settings import settings as _outcome_settings

    if not (_outcome_settings.outcome_persistence_enabled and not replayed):
        return
    match_packet_id = payload.get("match_packet_id")
    if recorded_match_packet_id is not None:
        match_packet_id = recorded_match_packet_id
    if match_packet_id:
        from engine.packet.packet_store import get_packet_store as _get_store

        await _get_store().record_outcome(
            match_packet_id=match_packet_id,
            tenant=tenant,
            outcome_id=recorded["outcome_id"],
            outcome=recorded["outcome"],
            match_id=recorded["match_id"],
            candidate_id=recorded["candidate_id"],
            value=payload.get("value"),
            feedback_metadata=response.get("feedback"),
        )
        return
    logger.debug(
        "W2-02b: outcome_persistence_enabled=True but "
        "payload.match_packet_id not provided -- PacketStore linkage skipped. "
        "tenant=%s outcome_id=%s",
        tenant,
        recorded["outcome_id"],
    )


async def _outcome_causal_edges(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    recorded: dict[str, Any],
    *,
    create_resulted_in: bool,
) -> None:
    """Create RESULTED_IN causal edges for a newly recorded outcome."""
    from engine.causal.causal_compiler import CausalCompiler

    compiler = CausalCompiler(domain_spec)
    for edge_spec in domain_spec.causal.causal_edges:
        if edge_spec.edge_type != "RESULTED_IN" or not create_resulted_in:
            continue
        edge_cypher = compiler.compile_causal_edge_create(
            edge_spec,
            source_id_property=_candidate_id_property(domain_spec, edge_spec.source_label),
        )
        try:
            await graph_driver.execute_query(
                cypher=edge_cypher,
                parameters={
                    "source_id": recorded["candidate_id"],
                    "target_id": recorded["outcome_id"],
                    "confidence": 1.0,
                    "mechanism": f"outcome_{recorded['outcome']}",
                    "confidence_threshold": edge_spec.confidence_threshold,
                },
                database=domain_spec.domain.id,
            )
        # broad-except retained (#642): causal edge creation is non-fatal for an outcome; any failure is logged
        except Exception:
            logger.warning("Causal edge creation failed for outcome=%s", recorded["outcome_id"], exc_info=True)


async def _outcome_attribution(
    graph_driver: GraphDriver, domain_spec: DomainSpec, outcome_id: str, response: dict[str, Any]
) -> None:
    """Attach causal attribution when the domain enables it."""
    if not domain_spec.causal.attribution_enabled:
        return
    from engine.causal.attribution import AttributionCalculator

    attr_calc = AttributionCalculator(graph_driver, domain_spec)
    try:
        response["attribution"] = await attr_calc.compute_attribution(outcome_id)
    # broad-except retained (#642): attribution is non-fatal for an outcome; any failure is logged
    except Exception:
        logger.warning("Attribution calculation failed for outcome=%s", outcome_id, exc_info=True)


async def handle_outcomes(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Write the domain's outcome node (feedbackloop.outcome_node_label) with match fingerprint and RESULTED_IN edge."""
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "outcomes")

    match_id = _require_key(payload, "match_id", "outcomes", tenant)
    candidate_id = _require_key(payload, "candidate_id", "outcomes", tenant)
    outcome = _require_key(payload, "outcome", "outcomes", tenant)

    if outcome not in ("success", "failure", "partial"):
        raise ValidationError(
            f"Invalid outcome: {outcome!r}. Must be success|failure|partial.",
            action="outcomes",
            tenant=tenant,
        )

    binding = _outcome_binding_request(payload, tenant)
    domain_spec = _load_outcomes_spec(domain_loader, tenant, binding)
    from engine.config.settings import settings as _idempotency_settings

    replay_key = payload.get("outcome_id")
    keyed = bool(_idempotency_settings.outcome_idempotency_enabled) and replay_key is not None
    outcome_id = _validated_outcome_id(replay_key, tenant) if keyed else f"out_{uuid.uuid4().hex[:12]}"
    create_resulted_in = _resulted_in_permitted(domain_spec, payload)
    fingerprint = payload.get("fingerprint", {})
    preference_plan = _preference_history_plan(
        domain_spec, tenant, payload, _outcome_label(domain_spec, tenant, "outcomes", _OUTCOME_WRITE)
    )
    # WP3: the scoring context CEG itself served for this candidate replaces the caller's.
    scoring: _OutcomeScoring | None = None
    if _idempotency_settings.outcome_fingerprint_from_recorded_match_enabled:
        scoring = await _outcome_scoring_from_recorded_match(
            graph_driver, domain_spec, tenant, payload, fingerprint, outcome_id=outcome_id, keyed=keyed
        )
        fingerprint = scoring.fingerprint
    try:
        cypher, parameters = _build_outcome_write(
            domain_spec,
            tenant,
            outcome_id=outcome_id,
            match_id=match_id,
            candidate_id=candidate_id,
            outcome=outcome,
            value=payload.get("value"),
            fingerprint=fingerprint,
            create_resulted_in=create_resulted_in,
            keyed=keyed,
            binding=binding,
            scoring_context=None if scoring is None else scoring.provenance,
        )
    except ValueError as exc:
        raise ValidationError(str(exc), action="outcomes", tenant=tenant) from exc
    await _ensure_keyed_outcome_constraint(graph_driver, domain_spec, tenant, keyed=keyed)
    write_rows, replayed, preference_history = await _execute_outcome_write(
        graph_driver,
        domain_spec,
        tenant,
        {
            "cypher": cypher,
            "parameters": parameters,
            "preference_plan": preference_plan,
            "keyed": keyed,
            "outcome_id": outcome_id,
            "outcome": outcome,
            "candidate_id": candidate_id,
            "query_entity_id": payload.get("query_entity_id"),
        },
    )

    await _outcome_counterfactual(
        graph_driver,
        domain_spec,
        tenant,
        outcome_id,
        outcome,
        replayed=replayed,
        retry_safe=bool(_idempotency_settings.counterfactual_dedupe_and_spec_label),
    )

    compliance = _get_compliance_engine(domain_spec)
    if compliance.enabled and not replayed:
        compliance.log_outcome(tenant=tenant, outcome_id=outcome_id, outcome=outcome)

    response = _outcome_base_response(
        outcome_id,
        preference_history,
        replayed=replayed,
        create_resulted_in=create_resulted_in,
        write_rows=write_rows,
        unattached_enabled=bool(_idempotency_settings.outcome_unattached_signal_enabled),
        tenant=tenant,
    )
    if scoring is not None:
        response["scoring_context"] = _scoring_context_reply(scoring, write_rows, replayed=replayed)
    recorded = {
        "outcome_id": outcome_id,
        "match_id": match_id,
        "candidate_id": candidate_id,
        "outcome": outcome,
        "value": payload.get("value"),
    }
    await _outcome_feedback(graph_driver, domain_spec, response, recorded)
    await _outcome_persist(
        payload,
        tenant,
        response,
        recorded,
        replayed=replayed,
        recorded_match_packet_id=None if scoring is None else scoring.match_packet_id,
    )
    if domain_spec.causal.enabled and not replayed:
        await _outcome_causal_edges(graph_driver, domain_spec, recorded, create_resulted_in=create_resulted_in)
        await _outcome_attribution(graph_driver, domain_spec, outcome_id, response)
    return response


async def handle_resolve(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Entity resolution: create RESOLVED_FROM edge between duplicate entities.

    When semantic_registry is enabled, uses multi-signal similarity scoring
    to find duplicates and link each one to a canonical entity with a
    ``(duplicate)-[:RESOLVED_FROM]->(canonical)`` edge. Otherwise, falls back
    to manual ``(source)-[:RESOLVED_FROM]->(target)`` edge creation.

    Resolution is linkage only (RU-102): no relationships are moved and match
    does not consult RESOLVED_FROM; ``merged_count`` counts links created.
    """
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "resolve")

    entity_type = _require_key(payload, "entity_type", "resolve", tenant)
    domain_spec = domain_loader.load_domain(tenant)
    _enforce_capability(tenant, "resolve", domain_spec)

    # R8: Semantic registry-based resolution
    if domain_spec.semantic_registry.enabled and entity_type in domain_spec.semantic_registry.entity_labels:
        from engine.resolution.resolver import EntityResolver

        resolver = EntityResolver(
            registry_spec=domain_spec.semantic_registry,
            graph_driver=graph_driver,
            domain_id=domain_spec.domain.id,
            # The spec admitted above: declared ids and outcome label come from
            # this revision, not from a second admission inside the scorer.
            domain_spec=domain_spec,
        )

        # Batch mode: resolve all entities of this type
        if payload.get("mode") == "batch":
            try:
                result = await resolver.resolve_batch(
                    entity_label=entity_type,
                    threshold=payload.get("threshold"),
                )
            # broad-except retained (#642): any batch-resolution failure becomes ExecutionError (failure contract)
            except Exception as exc:
                raise ExecutionError(
                    "Batch entity resolution failed",
                    action="resolve",
                    tenant=tenant,
                    detail=str(exc),
                ) from exc
            else:
                return {"status": "batch_resolved", **result}

        # Single entity mode
        source_id = _require_key(payload, "source_id", "resolve", tenant)
        try:
            result = await resolver.resolve_entity(
                entity_id=source_id,
                entity_label=entity_type,
            )
        # broad-except retained (#642): any entity-resolution failure becomes ExecutionError (failure contract)
        except Exception as exc:
            raise ExecutionError(
                "Entity resolution failed",
                action="resolve",
                tenant=tenant,
                detail=str(exc),
            ) from exc
        else:
            return {"status": "resolved", **result}

    # Legacy manual resolution
    source_id = _require_key(payload, "source_id", "resolve", tenant)
    target_id = _require_key(payload, "target_id", "resolve", tenant)
    confidence = payload.get("confidence", 1.0)
    signal = payload.get("signal", "manual")

    label = sanitize_label(entity_type)
    resolution_id = f"res_{uuid.uuid4().hex[:12]}"
    # RU-002: the declared id property for this label (entity_id with the flag off).
    id_prop = sanitize_label(_candidate_id_property(domain_spec, entity_type))

    cypher = f"""
    MATCH (source:{label} {{{id_prop}: $source_id}})
    MATCH (target:{label} {{{id_prop}: $target_id}})
    CREATE (source)-[r:RESOLVED_FROM {{
        resolution_id: $resolution_id, confidence: $confidence,
        signal: $signal, created_at: datetime(), tenant: $tenant
    }}]->(target)
    RETURN r.resolution_id AS resolution_id
    """
    try:
        created = await graph_driver.execute_query(
            cypher=cypher,
            parameters={
                "source_id": source_id,
                "target_id": target_id,
                "resolution_id": resolution_id,
                "confidence": confidence,
                "signal": signal,
                "tenant": tenant,
            },
            database=domain_spec.domain.id,
        )
    # broad-except retained (#642): any resolution write failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Entity resolution failed",
            action="resolve",
            tenant=tenant,
            detail=str(exc),
        ) from exc

    from engine.config.settings import settings as _resolve_settings

    # RU-004 / CEG-COR-014: no returned row means a MATCH found nothing and no
    # RESOLVED_FROM edge exists; report it (RETURN_VALUES.md error propagation).
    if _resolve_settings.resolve_requires_created_edge and not created:
        raise ValidationError(
            f"source or target entity not found for {entity_type}",
            action="resolve",
            tenant=tenant,
        )

    return {
        "status": "resolved",
        "resolution_id": resolution_id,
        "source_id": source_id,
        "target_id": target_id,
    }


# Named status constants — never use string literals for health evaluation
_HEALTH_OK = "ok"
_HEALTH_NEO4J_CONN_FAILED = "error: connection_failed"
_HEALTH_DOMAIN_TENANT_MISSING = "ok: tenant not found; fallback available"
_HEALTH_DOMAIN_NO_PACKS = "error: no_domains_found"
_HEALTH_DOMAIN_CONFIG_INVALID = "error: config_invalid"


async def handle_health(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Health check: Neo4j connectivity and domain spec validity."""
    from engine.config.loader import DomainNotFoundError

    graph_driver, domain_loader = _require_deps()
    checks: dict[str, str] = {"neo4j": "unknown", "domain_spec": "unknown"}

    try:
        # Query the 'neo4j' default database — 'system' only accepts DDL (SHOW/CREATE DATABASE)
        await graph_driver.execute_query("RETURN 1 AS ping", database="neo4j")
        checks["neo4j"] = _HEALTH_OK
    # broad-except retained (#642): any Neo4j ping failure is the health check's failed state, not an error
    except Exception:
        checks["neo4j"] = _HEALTH_NEO4J_CONN_FAILED

    try:
        domain_loader.load_domain(tenant)
        checks["domain_spec"] = _HEALTH_OK
    except DomainNotFoundError:
        # Tenant spec absent — check whether any domain packs are loaded at all.
        # A generic /v1/health probe (tenant="default") should not fail when the
        # deployment is healthy but the "default" tenant hasn't been seeded.
        available = domain_loader.list_domains()
        if available:
            from engine.config.settings import settings as _health_settings

            # RU-013 / CEG-COR-074: the probe tenant is arbitrary and the probe is
            # unauthenticated, so report how many packs exist, not their ids.
            if _health_settings.health_probe_domain_count_only:
                checks["domain_spec"] = f"{_HEALTH_DOMAIN_TENANT_MISSING}: {len(available)} domain packs"
            else:
                checks["domain_spec"] = f"{_HEALTH_DOMAIN_TENANT_MISSING}: {available}"
        else:
            checks["domain_spec"] = _HEALTH_DOMAIN_NO_PACKS
    # broad-except retained (#642): any domain load failure is the health check's invalid state, not an error
    except Exception:
        # Unexpected loader error — real configuration problem, not just missing tenant
        checks["domain_spec"] = _HEALTH_DOMAIN_CONFIG_INVALID

    neo4j_ok = checks["neo4j"] == _HEALTH_OK
    domain_ok = checks["domain_spec"] == _HEALTH_OK
    overall = "healthy" if (neo4j_ok and domain_ok) else "degraded"
    response: dict[str, Any] = {"status": overall, "checks": checks}
    from engine.config.settings import settings as _stage_settings

    # M2-L6: this tenant's graph-read inference stage counters; absent while the flag is off.
    if _stage_settings.graph_inference_stage_counters_enabled:
        from engine.state import get_state

        response["graph_inference_stages"] = get_state().inference_stage_snapshot(tenant)
    # M2-L7: the obligation recovery loop's state and reason; absent while the flag is off.
    if _stage_settings.obligation_recovery_health_enabled:
        from engine.feedback.obligation_recovery import recovery_loop_status

        response["obligation_recovery"] = recovery_loop_status()
    return response


async def handle_healthcheck(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Alias for handle_health (spec compatibility)."""
    return await handle_health(tenant, payload)


# ── HEALTH-01: canonical `health-assess` action ──────────────────────────────
# Gate's action-ownership map gives `health-assess` to `ceg` (Constellation.Gate
# lane G3): consumer and operator keys may call it; worker keys are refused it,
# except EIE's node `enrichment-engine`, admitted for `health-assess` alone
# (HEALTH-01 amendment 2026-11-15, Constellation.Gate #43). CEG checks only Gate
# provenance, never caller kind.
# `admin` is never advertised and never routed by Gate, so the health subactions
# need a route of their own. The subaction names are kept so a payload that
# works through `admin` in dev works unchanged through Gate.
HEALTH_ASSESS_ACTION = "health-assess"
_HEALTH_SUBACTIONS: frozenset[str] = frozenset({"health_assess", "health_batch_assess", "health_report"})


async def _dispatch_health(tenant: str, payload: dict[str, Any], subaction: str, *, action: str) -> dict[str, Any]:
    """Shared body of the three health subactions (CEG-006, HEALTH-05).

    Reached from ``health-assess`` (the canonical Gate route) and from ``admin``
    (operator surface); ``action`` only labels the errors. Both callers have
    already confined ``subaction`` to ``_HEALTH_SUBACTIONS``. Order matters: the
    feature flag answers before any tenant-bound check so a disabled API reads
    as disabled, and the HEALTH-05 check runs before any domain pack is loaded.
    """
    from engine.config.settings import settings as _health_settings

    # Mechanism ships dormant, operator activates — the same contract every
    # other behavioural surface here follows. These handlers assess and report
    # only; CEG dispatches no enrichment (the trigger lives in EIE).
    if not _health_settings.health_api_enabled:
        return {
            "status": "disabled",
            "subaction": subaction,
            "message": "Health API is disabled. Set HEALTH_API_ENABLED=True.",
        }

    # HEALTH-05: tenant id == domain spec id == Neo4j database name, with no
    # mapping layer. A payload.domain naming any other spec is a cross-tenant
    # read; reject it here, before any domain pack is loaded.
    requested_domain = payload.get("domain")
    if requested_domain is not None and requested_domain != tenant:
        raise ValidationError(
            f"payload.domain {requested_domain!r} does not match packet tenant {tenant!r} "
            f"for {subaction}; health subactions read only the tenant's own domain",
            action=action,
            tenant=tenant,
        )

    from engine.health import api as health_api

    # Resolved per call, not bound at import: tests patch these on the module.
    health_handlers = {
        "health_assess": health_api.handle_health_assess,
        "health_batch_assess": health_api.handle_health_batch_assess,
        "health_report": health_api.handle_health_report,
    }
    return await health_handlers[subaction](tenant, payload)


async def handle_health_assess(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Canonical health route (HEALTH-01): Gate action ``health-assess``.

    Dispatches exactly ``payload.subaction`` in {``health_assess``,
    ``health_batch_assess``, ``health_report``} to ``engine/health/api.py``.
    Any other subaction is refused with ``ValidationError``, so nothing else
    ``handle_admin`` offers is reachable from a Gate-routed packet: Gate routes
    ``health-assess`` and never ``admin``. Same preconditions as the admin path:
    initialised engine, tenant allowlist (CEG-AUTH-01), HEALTH-05 tenant-bound
    domain.
    """
    _require_deps()
    _validate_tenant_access(tenant, HEALTH_ASSESS_ACTION)
    subaction = _require_key(payload, "subaction", HEALTH_ASSESS_ACTION, tenant)
    if subaction not in _HEALTH_SUBACTIONS:
        raise ValidationError(
            f"subaction {subaction!r} is not a health subaction; {HEALTH_ASSESS_ACTION} dispatches only "
            f"{sorted(_HEALTH_SUBACTIONS)} and never the rest of admin",
            action=HEALTH_ASSESS_ACTION,
            tenant=tenant,
        )
    return await _dispatch_health(tenant, payload, subaction, action=HEALTH_ASSESS_ACTION)


ENRICH_LOCAL_WRITER_FLAG = "ENRICH_LOCAL_WRITER_ENABLED"


def _enrich_declared_properties(domain_spec: DomainSpec, label: str) -> set[str]:
    """Every property the ontology declares on ``label`` (empty when undeclared)."""
    return {prop.name for node in domain_spec.ontology.nodes if node.label == label for prop in node.properties}


def _enrich_sync_owned_properties(domain_spec: DomainSpec, label: str) -> frozenset[str]:
    """Node properties of ``label`` the pack assigns to ``sync`` (CEG-ENRICH-GATE).

    Ownership follows what ``engine/sync/generator.py`` actually writes:

    * An ``UNWINDMATCHSET`` endpoint that declares ``fieldsupdated`` writes only
      those fields plus ``updated_at`` (and the system ``_tenant``), matching
      on ``idproperty``; it owns exactly those, never the rest of the node.
    * Any other node endpoint targeting ``label`` (MERGE, declared-projection
      MERGE, or ``UNWINDMATCHSET`` without ``fieldsupdated``, which runs
      ``SET n += row``) owns its ``idproperty``, every property the ontology
      declares on that node, its ``fieldsupdated`` fields, and the row keys its
      taxonomy edges and childsync read.

    A childsync whose ``targetnode`` is ``label`` owns that child's
    ``targetid`` and every property declared on the child node, because sync
    writes ``c += child_row`` there. A label no endpoint writes owns nothing.
    """
    owned: set[str] = set()
    for endpoint in domain_spec.sync.endpoints if domain_spec.sync else []:
        if endpoint.targetnode == label and not endpoint.targetedge:
            owned |= _enrich_node_endpoint_owned(domain_spec, label, endpoint)
        if any(child.targetnode == label for child in endpoint.childsync or []):
            owned |= _enrich_declared_properties(domain_spec, label)
            owned.update(child.targetid for child in endpoint.childsync or [] if child.targetnode == label)
    return frozenset(owned)


def _enrich_matchset_owned(domain_spec: DomainSpec, label: str, endpoint: SyncEndpointSpec) -> set[str]:
    """UNWINDMATCHSET ownership: declared updated fields, ``updated_at``, and provenance companions."""
    updated_fields = endpoint.fieldsupdated or []
    owned = {*updated_fields, "updated_at"}
    from engine.config.settings import settings as _provenance_settings
    from engine.sync.row_contract import provenance_companion, provenance_governed, two_writer_domain

    if not (_provenance_settings.sync_provenance_precedence_enabled and two_writer_domain(domain_spec)):
        return owned
    # A governed field's provenance companion is written with it (#351 revision).

    node = next((n for n in domain_spec.ontology.nodes if n.label == label), None)
    governed = provenance_governed(node.properties) if node is not None else frozenset()
    owned.update(provenance_companion(field) for field in updated_fields if field in governed)
    return owned


def _enrich_merge_owned(domain_spec: DomainSpec, label: str, endpoint: SyncEndpointSpec) -> set[str]:
    """MERGE / full-row ownership: declared node properties plus the endpoint's row keys."""
    owned = _enrich_declared_properties(domain_spec, label)
    owned.update(endpoint.fieldsupdated or [])
    owned.update(edge.field for edge in endpoint.taxonomyedges or [])
    owned.update(child.field for child in endpoint.childsync or [])
    return owned


def _enrich_node_endpoint_owned(domain_spec: DomainSpec, label: str, endpoint: SyncEndpointSpec) -> set[str]:
    """Properties one node sync endpoint targeting ``label`` writes (see the caller's rules)."""
    if endpoint.batchstrategy == SyncStrategy.UNWINDMATCHSET and endpoint.fieldsupdated:
        owned = _enrich_matchset_owned(domain_spec, label, endpoint)
    else:
        owned = _enrich_merge_owned(domain_spec, label, endpoint)
    if endpoint.idproperty:
        owned.add(endpoint.idproperty)
    return owned


def _enrich_governed_properties(domain_spec: DomainSpec, label: str) -> frozenset[str]:
    """Properties of ``label`` whose ``<name>_provenance`` companion is declared (two-writer governed)."""
    from engine.sync.row_contract import provenance_governed

    node = next((n for n in domain_spec.ontology.nodes if n.label == label), None)
    return provenance_governed(node.properties) if node is not None else frozenset()


def _enrich_refuse_owned(
    tenant: str,
    label: str,
    props: list[str],
    owned: frozenset[str],
    governed: frozenset[str] = frozenset(),
) -> None:
    """Refuse, before any Cypher runs, an enrichment of a sync-owned, system or sync-generated property.

    Sync-generated (l-enrich-guard, finding F-A): any captured-extension ``xenr_*``
    name (D18-D22) and the ``<X>_confidence`` companion of a governed ``X`` (A2).
    """
    from engine.sync.row_contract import EXTENSION_PREFIX, confidence_companion

    system = sorted({p for p in props if p.startswith("_")})
    if system:
        msg = f"enrich may not write system properties {system} on {label!r}; they are sync/engine owned"
        raise ValidationError(msg, action="enrich", tenant=tenant)
    extensions = sorted({p for p in props if p.startswith(EXTENSION_PREFIX)})
    if extensions:
        msg = (
            f"enrich may not write {extensions} on {label!r}: {EXTENSION_PREFIX!r} is the captured-extension "
            "namespace that only sync capture writes"
        )
        raise ValidationError(msg, action="enrich", tenant=tenant)
    confidences = sorted(set(props) & {confidence_companion(name) for name in governed})
    if confidences:
        msg = (
            f"enrich may not write {confidences} on {label!r}: sync generates the confidence companion "
            "of a provenance-governed property"
        )
        raise ValidationError(msg, action="enrich", tenant=tenant)
    clash = sorted(set(props) & owned)
    if clash:
        msg = (
            f"enrich may not write {clash} on {label!r}: a sync endpoint of the pack owns them "
            "and scoring reads the sync-written value"
        )
        raise ValidationError(msg, action="enrich", tenant=tenant)


async def handle_enrich(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Enrich action: add computed properties to graph entities.

    CEG-ENRICH-GATE: dormant behind ``enrich_local_writer_enabled``. Off, the
    call raises ``FeatureNotEnabled`` before any spec load or graph access. On,
    a property any node sync endpoint of the target label owns (or any
    ``_``-prefixed system property) is refused before any Cypher runs.

    Payload schema:
      - entity_type: str       # Node label to enrich
      - entity_ids: list[str]  # Optional: specific entities (all if omitted)
      - enrichments: list[dict] # Each: {property: str, expression: str}

    Returns:
      - enriched_count: int
      - entity_type: str
      - tenant: str
    """
    from engine.config.settings import settings as _enrich_settings

    if not _enrich_settings.enrich_local_writer_enabled:
        logger.info("enrich refused for tenant %s: %s is false", tenant, ENRICH_LOCAL_WRITER_FLAG)
        raise FeatureNotEnabled(
            "Local enrich property writer",
            flag=ENRICH_LOCAL_WRITER_FLAG,
            action="enrich",
            tenant=tenant,
        )
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, "enrich")
    domain_spec = domain_loader.load_domain(tenant)
    _enforce_capability(tenant, "enrich", domain_spec)

    entity_type = payload.get("entity_type")
    if not entity_type:
        raise ValidationError("entity_type required", action="enrich", tenant=tenant)

    entity_ids = payload.get("entity_ids", [])
    enrichments = payload.get("enrichments", [])

    if not enrichments:
        return {"status": "success", "enriched_count": 0, "entity_type": entity_type, "tenant": tenant}

    label = sanitize_label(entity_type)

    set_clauses = []
    safe_props: list[str] = []
    for enrich in enrichments:
        prop = enrich.get("property", "")
        expr = enrich.get("expression", "")
        if prop and expr:
            safe_prop = sanitize_label(prop)
            safe_expr = _sanitize_expression(expr)
            safe_props.append(safe_prop)
            set_clauses.append(f"n.{safe_prop} = {safe_expr}")

    _enrich_refuse_owned(
        tenant,
        label,
        safe_props,
        _enrich_sync_owned_properties(domain_spec, label),
        _enrich_governed_properties(domain_spec, label),
    )

    if not set_clauses:
        return {"status": "success", "enriched_count": 0, "entity_type": entity_type, "tenant": tenant}

    if entity_ids:
        # RU-002: filter on the label's declared id property (entity_id with the flag off).
        id_prop = sanitize_label(_candidate_id_property(domain_spec, entity_type))
        cypher = f"""
        MATCH (n:{label})
        WHERE n.{id_prop} IN $entity_ids
        SET {", ".join(set_clauses)}
        RETURN count(n) AS enriched_count
        """
        params = {"entity_ids": entity_ids}
    else:
        cypher = f"""
        MATCH (n:{label})
        SET {", ".join(set_clauses)}
        RETURN count(n) AS enriched_count
        """
        params = {}

    result = await graph_driver.execute_query(
        cypher=cypher,
        parameters=params,
        database=domain_spec.domain.id,
    )

    count = result[0]["enriched_count"] if result else 0
    return {"status": "success", "enriched_count": count, "entity_type": entity_type, "tenant": tenant}


SCORE_ACTION = "score"
_SCORE_READER_BLOCKED = (
    "no evidence binding supplied: a local caller passes a GraphEvidenceBinding with a "
    "server-approved relevance map; the remote route is handle_score_remote"
)


async def handle_score(
    tenant: str,
    payload: dict[str, Any],
    *,
    binding: EvidenceBinding | None = None,
) -> dict[str, Any]:
    """Local ``graph_evidence_priority_v1`` cohort scoring (QM.POC0.CEG.SCORE.001).

    Deliberately NOT in ``ACTION_HANDLERS``: the Gate-routed ``score`` action
    is ``handle_score_remote``, which checks activation and the tenant's
    ``score:read`` grant and then calls this with the binding it built from the
    admitted spec (SCORING-GATE-01). It loads no domain pack and calls
    nothing on the match path. ``tenant`` comes from the caller's context only;
    by HEALTH-05 it is also the Neo4j database the binding may read. The request
    is validated in full before any read. With no ``binding``, or one that
    cannot read its graph (``EvidenceUnavailableError``: absent database, no
    connection), nothing is scored and the result is ``blocked``. The Neo4j
    binding is ``engine.scoring.graph_evidence.GraphEvidenceBinding``, built by
    the local caller with a server-approved relevance map.
    """
    _validate_tenant_access(tenant, SCORE_ACTION)
    try:
        request = parse_score_request(payload)
    except ScoreRequestError as exc:
        raise ValidationError(str(exc), action=SCORE_ACTION, tenant=tenant) from exc
    defect = tenant_id_defect(tenant)
    if defect is not None:
        raise ValidationError(
            f"tenant {defect}; it names the database a score read is confined to",
            action=SCORE_ACTION,
            tenant=tenant,
        )
    if binding is None:
        return blocked_result(request, _SCORE_READER_BLOCKED)
    try:
        read = await binding.read(database=tenant, entity_refs=request.entity_refs)
    except EvidenceUnavailableError as exc:
        return blocked_result(request, str(exc))
    if read.database != tenant:
        raise ExecutionError(
            f"evidence binding read database {read.database!r}, not the tenant database {tenant!r}",
            action=SCORE_ACTION,
            tenant=tenant,
        )
    from engine.config.settings import settings as _score_settings

    return score_cohort(
        request,
        read,
        binding.approved_relevance,
        identity_per_type=_score_settings.evidence_identity_per_type_enabled,
    )


def _require_score_grant(tenant: str, domain_spec: DomainSpec) -> None:
    """Explicit tenant ``score:read`` (SCORING-GATE-01 §1.3), whatever CAPABILITY_AUTH_ENABLED says.

    ``_enforce_capability`` is not used: it returns when the global switch is off
    or the spec declares no capabilities. Here a missing declaration, a missing
    ``score:read`` entry, a wildcard or another tenant's grant all deny.
    """
    cap_set = _build_capability_set(domain_spec)
    if cap_set is None or not cap_set.grants_explicitly(tenant, PERM_SCORE_READ):
        msg = f"Tenant '{tenant}' holds no explicit '{PERM_SCORE_READ}' grant; a wildcard never grants score"
        logger.warning("score refused: %s", msg)
        raise AuthorizationError(msg, action=SCORE_ACTION, tenant=tenant)


async def handle_score_remote(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Gate-routed ``score`` (SCORING-GATE-01): the secured adapter onto ``handle_score``.

    ``tenant`` is the SDK transport's, which GATE-KEY-01 binds to a Gate
    signature. Every refusal happens before the binding exists, so a refused
    call reads no graph: ``remote_score_enabled`` off, typed evidence identity
    off, an unauthorised tenant, a malformed request, no explicit
    ``score:read``, or a spec with no approved relevance or no declared evidence
    type. The binding is built here from the admitted spec and the injected
    driver; nothing in the payload reaches it. ``handle_score`` and the
    algorithm are unchanged.
    """
    from engine.config.settings import settings as _score_settings

    # The SDK returns only the error type to the caller; these lines are the operator's diagnosis.
    if not _score_settings.remote_score_enabled:
        logger.info("score refused for tenant %s: REMOTE_SCORE_ENABLED is false", tenant)
        raise FeatureNotEnabled("Remote score", flag="REMOTE_SCORE_ENABLED", action=SCORE_ACTION, tenant=tenant)
    if not _score_settings.evidence_identity_per_type_enabled:
        logger.warning("score refused for tenant %s: EVIDENCE_IDENTITY_PER_TYPE_ENABLED is false", tenant)
        raise FeatureNotEnabled(
            "Remote score typed evidence identity",
            flag="EVIDENCE_IDENTITY_PER_TYPE_ENABLED",
            message=(
                "remote score requires EVIDENCE_IDENTITY_PER_TYPE_ENABLED=true: relationship sync writes "
                "(relationship_type, evidence_ref) identity and a ref-only rank is refused"
            ),
            action=SCORE_ACTION,
            tenant=tenant,
        )
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, SCORE_ACTION)
    defect = tenant_id_defect(tenant)
    if defect is not None:
        raise ValidationError(f"tenant {defect}", action=SCORE_ACTION, tenant=tenant)
    try:
        request = parse_score_request(payload)
    except ScoreRequestError as exc:
        raise ValidationError(str(exc), action=SCORE_ACTION, tenant=tenant) from exc
    domain_spec = domain_loader.load_domain(tenant)
    _require_score_grant(tenant, domain_spec)
    relevance = approved_relevance_from_spec(domain_spec)
    evidence_types = declared_evidence_types(domain_spec)
    if not relevance or not evidence_types:
        logger.info("score blocked for tenant %s: spec has no approved relevance or evidence type", tenant)
        return blocked_result(
            request,
            "tenant spec is not admissible for scoring: it needs approved evidencerelevance at "
            "-reviewed/-production and at least one declared targetedge evidence type",
        )
    binding = GraphEvidenceBinding(graph_driver, relevance, relationship_types=evidence_types)
    return await handle_score(tenant, payload, binding=binding)


# ── GR-1: subject-anchored bounded subgraph read ────────────────────────────

SUBGRAPH_ACTION = "subgraph"
_SUBGRAPH_KEYS = frozenset({"subject_label", "subject_id", "edge_types", "direction", "max_hops", "limit"})
# (left arrow, right arrow) around the relationship, read from the anchor's side.
_SUBGRAPH_ARROWS = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}
_SUBGRAPH_MAX_ID_LEN = 256
_SUBGRAPH_MAX_EDGE_TYPES = 16


def _subgraph_int(payload: dict[str, Any], key: str, *, low: int, high: int, default: int | None, tenant: str) -> int:
    value = payload.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        msg = f"{key} must be an integer from {low} to {high}"
        raise ValidationError(msg, action=SUBGRAPH_ACTION, tenant=tenant)
    return value


def _subgraph_request(payload: dict[str, Any], domain_spec: DomainSpec, tenant: str) -> dict[str, Any]:
    """GR-1: the validated request. Every check runs before any Cypher; any defect is a ValidationError."""
    from engine.config.settings import settings as _sg

    def refuse(msg: str) -> ValidationError:
        return ValidationError(msg, action=SUBGRAPH_ACTION, tenant=tenant)

    if not isinstance(payload, dict):
        raise refuse("payload must be an object")
    unknown = sorted(set(payload) - _SUBGRAPH_KEYS)
    if unknown:
        raise refuse(f"unknown keys: {unknown}")
    labels = {node.label for node in domain_spec.ontology.nodes}
    subject_label = payload.get("subject_label")
    if not isinstance(subject_label, str) or subject_label not in labels:
        raise refuse("subject_label must be a node label the pack's ontology declares")
    id_property = _declared_candidate_identity(domain_spec, subject_label)
    if id_property is None:
        raise refuse(f"label {subject_label!r} declares no identity (sync idproperty)")
    subject_id = payload.get("subject_id")
    if isinstance(subject_id, bool) or not isinstance(subject_id, (str, int)):
        raise refuse("subject_id must be a string or an integer")
    if isinstance(subject_id, str) and not 0 < len(subject_id) <= _SUBGRAPH_MAX_ID_LEN:
        raise refuse(f"subject_id must be 1 to {_SUBGRAPH_MAX_ID_LEN} characters")
    declared_types = {edge.type for edge in domain_spec.ontology.edges}
    edge_types = payload.get("edge_types")
    if (
        not isinstance(edge_types, list)
        or not 0 < len(edge_types) <= _SUBGRAPH_MAX_EDGE_TYPES
        or len(set(map(str, edge_types))) != len(edge_types)
        or not all(isinstance(t, str) and t in declared_types for t in edge_types)
    ):
        raise refuse(
            f"edge_types must be 1 to {_SUBGRAPH_MAX_EDGE_TYPES} distinct edge types the pack's ontology declares"
        )
    direction = payload.get("direction", "out")
    if not isinstance(direction, str) or direction not in _SUBGRAPH_ARROWS:
        raise refuse("direction must be one of out, in, both")
    hop_cap = min(_sg.subgraph_max_hops, _sg.max_hop_hard_cap)
    return {
        "subject_label": subject_label,
        "id_property": id_property,
        "subject_id": subject_id,
        "edge_types": sorted(edge_types),
        "direction": direction,
        "max_hops": _subgraph_int(payload, "max_hops", low=1, high=hop_cap, default=None, tenant=tenant),
        "limit": _subgraph_int(
            payload, "limit", low=1, high=_sg.subgraph_result_cap, default=_sg.subgraph_result_cap, tenant=tenant
        ),
    }


def _subgraph_identities(domain_spec: DomainSpec) -> list[list[str]]:
    """``[[label, id property], ...]`` for every declared label with a declared identity, bound as a parameter."""
    pairs = []
    for node in domain_spec.ontology.nodes:
        identity = _declared_candidate_identity(domain_spec, node.label)
        if identity is not None:
            pairs.append([node.label, identity])
    return pairs


def _subgraph_fact_plans(domain_spec: DomainSpec) -> list[facts.FactPlan]:
    """FACT-STATUS: every fact the pack declares, without a request; empty with the flag off or no block."""
    if not domain_setting("MATCH_FACT_STATUS_ENABLED", domain_spec.domain.id) or not domain_spec.factstatus:
        return []
    gates = {gate.name: gate for gate in domain_spec.gates}
    plans: dict[tuple[str, str, str], facts.FactPlan] = {}
    for entry in domain_spec.factstatus:
        gate, hop = gates[entry.gate], entry.observeredge
        directions = gate.matchdirections or domain_spec.queryschema.matchdirections
        head, _, tail = entry.evidencerefprefix.partition(facts.OBSERVER)
        for label in sorted({c.label for c in domain_spec.matchentities.candidate if c.matchdirection in directions}):
            plan = facts.FactPlan(
                candidate_label=label,
                candidate_id=_candidate_id_property(domain_spec, label),
                edge_type=str(gate.edgetype),
                target_label=str(gate.tonode),
                target_id=_candidate_id_property(domain_spec, str(gate.tonode)),
                target_filter="",  # an edge is read as it is stored: no request narrows it
                observer_property=entry.observerproperty,
                observer_edge=(
                    (hop.type, hop.to_label, _candidate_id_property(domain_spec, hop.to_label)) if hop else None
                ),
                prefix_head=head,
                prefix_tail=tail,
                limit=1,
                live_only=True,
            )
            plans.setdefault((label, plan.edge_type, plan.target_label), plan)
    return list(plans.values())


def _subgraph_level(plans: list[facts.FactPlan]) -> str:
    """The fact level of ``r`` over all plans; an edge belongs to one fact at most, so the first that knows it."""
    levels = ", ".join(facts.edge_level(plan, number) for number, plan in enumerate(plans))
    return f"coalesce({levels}, null) AS fs_edge"


def _subgraph_count_cypher(edge_types: list[str], direction: str, plans: list[facts.FactPlan]) -> str:
    """The live edges of one hop that are skipped because the fact they belong to is retired by its other edge."""
    return (
        f"{_subgraph_head(edge_types, direction)}AND coalesce(r._withdrawn, false) = false "
        "WITH DISTINCT r, startNode(r) AS candidate, endNode(r) AS fs_end "
        f"WITH r, {_subgraph_level(plans)} WHERE fs_edge = 0 RETURN collect(elementId(r)) AS retired"
    )


def _subgraph_beyond_cypher(edge_types: list[str], direction: str, plans: list[facts.FactPlan]) -> str:
    """Whether one more hop from ``$frontier`` would add an edge: one that no hop read and that would be returned."""
    return (
        f"{_subgraph_head(edge_types, direction)}AND coalesce(r._withdrawn, false) = false "
        "AND NOT elementId(r) IN $read "
        "AND any(p IN $ids WHERE p[0] IN labels(b) AND b[p[1]] IS NOT NULL) "
        "WITH DISTINCT r, startNode(r) AS candidate, endNode(r) AS fs_end "
        f"WITH r, {_subgraph_level(plans)} WHERE coalesce(fs_edge, 1) > 0 RETURN elementId(r) AS rid LIMIT 1"
    )


def _subgraph_head(edge_types: list[str], direction: str) -> str:
    """The edges of one hop from ``$frontier``, inside the tenant."""
    left, right = _SUBGRAPH_ARROWS[direction]
    types = "|".join(sanitize_label(edge_type) for edge_type in edge_types)
    return (
        "UNWIND $frontier AS fid MATCH (a) WHERE elementId(a) = fid "
        f"MATCH (a){left}[r:{types}]{right}(b) "
        "WHERE b._tenant = $tenant AND coalesce(r._tenant, $tenant) = $tenant "
    )


def _subgraph_hop_cypher(
    edge_types: list[str], direction: str, withdrawn: bool, plans: list[facts.FactPlan] | None = None
) -> str:
    """One breadth-first hop from ``$frontier`` (element ids). Only sanitized, ontology-declared edge
    types are interpolated; every value is a parameter. ``withdrawn`` counts the skipped edges instead.
    With ``plans`` each edge has the level of its fact, and an edge of a retired fact is left out before the cap."""
    head = _subgraph_head(edge_types, direction)
    if withdrawn:
        return head + "AND r._withdrawn = true RETURN collect(DISTINCT elementId(r)) AS withdrawn"
    level = reported = ""
    if plans:
        level = (
            "WITH a, r, b, aid, bid, startNode(r) AS candidate, endNode(r) AS fs_end "
            f"WITH a, r, b, aid, bid, {_subgraph_level(plans)} WHERE coalesce(fs_edge, 1) > 0 "
        )
        reported = ", fs_edge"
    return head + (
        "AND coalesce(r._withdrawn, false) = false "
        "WITH a, r, b, "
        "head([p IN $ids WHERE p[0] IN labels(a) | [p[0], toString(a[p[1]])]]) AS aid, "
        "head([p IN $ids WHERE p[0] IN labels(b) | [p[0], toString(b[p[1]])]]) AS bid "
        "WHERE aid IS NOT NULL AND aid[1] IS NOT NULL AND bid IS NOT NULL AND bid[1] IS NOT NULL "
        f"{level}"
        "RETURN elementId(r) AS rid, type(r) AS type, startNode(r) = a AS forward, r.evidence_ref AS evidence_ref, "
        f"elementId(b) AS bid_element, aid, bid, properties(b) AS props{reported} "
        "ORDER BY bid[0], bid[1], type, aid[0], aid[1], coalesce(evidence_ref, ''), forward DESC, rid "
        "LIMIT $row_cap"
    )


def _subgraph_properties(domain_spec: DomainSpec, label: str, props: dict[str, Any]) -> dict[str, Any]:
    declared = {p.name for node in domain_spec.ontology.nodes if node.label == label for p in node.properties}
    return {k: v for k, v in sorted(props.items()) if k in declared and not k.startswith("_")}


def _subgraph_merge(
    result: dict[str, Any],
    rows: list[Any],
    *,
    hop: int,
    seen: set[str],
    edges_seen: set[str],
    domain_spec: DomainSpec,
    with_status: bool = False,
) -> list[str]:
    """GR-1: add one hop's rows to ``result`` under the node and edge caps; return the next frontier."""
    limit = result["limits"]["limit"]
    next_frontier: list[str] = []
    for row in rows:
        if row["bid_element"] not in seen:
            if len(result["nodes"]) >= limit:
                result["truncated"]["nodes"] = True
                continue
            seen.add(row["bid_element"])
            next_frontier.append(row["bid_element"])
            node_label, node_id = row["bid"]
            props = _subgraph_properties(domain_spec, node_label, dict(row["props"] or {}))
            result["nodes"].append({"label": node_label, "id": node_id, "hop": hop, "properties": props})
        if row["rid"] in edges_seen:
            continue
        if len(result["edges"]) >= limit:
            result["truncated"]["edges"] = True
            continue
        edges_seen.add(row["rid"])
        a = {"label": row["aid"][0], "id": row["aid"][1]}
        b = {"label": row["bid"][0], "id": row["bid"][1]}
        start, end = (a, b) if row["forward"] else (b, a)
        edge = {"type": row["type"], "from": start, "to": end, "hop": hop, "evidence_ref": row["evidence_ref"]}
        # Null says "not known" in words: the pack declares no fact for this edge, or the fact is not complete.
        result["edges"].append(edge | ({"status": facts.status_of(row["fs_edge"])} if with_status else {}))
    return next_frontier


async def handle_subgraph(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    """GR-1: the bounded subgraph around one declared node (FEATURE_GATES "Subgraph read").

    Breadth-first, one query per hop (no variable-length path), over the requested ontology edge
    types only, in the tenant's database and filtered on ``_tenant``. Withdrawn edges (#666) are
    never traversed and are counted. At most ``limit`` nodes and ``limit`` edges are returned; a cut
    is reported in ``truncated``. Results are ordered by hop, then label, id and edge type.

    With ``match_fact_status_enabled`` and a pack that declares facts, each edge has the status of its fact, an edge
    whose fact is retired by its other edge is skipped and counted, and ``hop_bound_cut`` says whether ``max_hops``
    left edges unread. Without either, the statements and the answer are unchanged.
    """
    from engine.config.settings import settings as _sg

    if not _sg.subgraph_read_enabled:
        raise FeatureNotEnabled("Subgraph read", flag="SUBGRAPH_READ_ENABLED", action=SUBGRAPH_ACTION, tenant=tenant)
    graph_driver, domain_loader = _require_deps()
    _validate_tenant_access(tenant, SUBGRAPH_ACTION)
    domain_spec = domain_loader.load_domain(tenant)
    _enforce_capability(tenant, SUBGRAPH_ACTION, domain_spec)
    request = _subgraph_request(payload, domain_spec, tenant)
    database = domain_spec.domain.id
    limit = request["limit"]
    label = sanitize_label(request["subject_label"])
    id_property = sanitize_label(request["id_property"])
    anchor = await graph_driver.execute_query(
        cypher=f"MATCH (s:{label} {{{id_property}: $subject_id}}) WHERE s._tenant = $tenant "
        "RETURN elementId(s) AS eid LIMIT 1",
        parameters={"subject_id": request["subject_id"], "tenant": tenant},
        database=database,
    )
    subject = {"label": request["subject_label"], "id": str(request["subject_id"]), "found": bool(anchor)}
    result: dict[str, Any] = {
        "status": "success",
        "subject": subject,
        "nodes": [],
        "edges": [],
        "truncated": {"nodes": False, "edges": False, "frontier": False},
        "hops_reached": 0,
        "withdrawn_skipped": 0,
        "limits": {"max_hops": request["max_hops"], "limit": limit},
    }
    plans = _subgraph_fact_plans(domain_spec)
    if plans:
        result |= {"retired_skipped": 0, "hop_bound_cut": False}
    if not anchor:
        return result
    seen = {anchor[0]["eid"]}
    edges_seen: set[str] = set()
    withdrawn: set[str] = set()
    frontier = [anchor[0]["eid"]]
    ids = _subgraph_identities(domain_spec)
    asked = (request["edge_types"], request["direction"])
    cypher = _subgraph_hop_cypher(*asked, withdrawn=False, plans=plans)
    count_cypher = _subgraph_hop_cypher(*asked, withdrawn=True)
    read: set[str] = set()
    retired: set[str] = set()
    for hop in range(1, request["max_hops"] + 1):
        if not frontier:
            break
        result["hops_reached"] = hop
        params = {"frontier": frontier, "tenant": tenant, "ids": ids} | facts.edge_parameters(plans)
        skipped = await graph_driver.execute_query(cypher=count_cypher, parameters=params, database=database)
        withdrawn.update(skipped[0]["withdrawn"] if skipped else [])  # counted once across hops (SG1)
        result["withdrawn_skipped"] = len(withdrawn)
        if any(plan.observer_edge for plan in plans):  # a live edge is retired only where a fact rests on two
            ended = await graph_driver.execute_query(
                cypher=_subgraph_count_cypher(*asked, plans), parameters=params, database=database
            )
            retired.update(ended[0]["retired"] if ended else [])
            result["retired_skipped"] = len(retired)
        row_cap = 2 * limit - len(result["nodes"]) - len(result["edges"]) + 1
        rows = await graph_driver.execute_query(
            cypher=cypher, parameters={**params, "row_cap": row_cap}, database=database
        )
        # The extra row is merged too: the caps decide what it adds, and say what was cut.
        result["truncated"]["frontier"] = result["truncated"]["frontier"] or len(rows) == row_cap
        read.update(row["rid"] for row in rows)
        frontier = _subgraph_merge(
            result,
            rows,
            hop=hop,
            seen=seen,
            edges_seen=edges_seen,
            domain_spec=domain_spec,
            with_status=bool(plans),
        )
    if plans and frontier:
        params = {"frontier": frontier, "tenant": tenant, "ids": ids, "read": sorted(read)}
        beyond = await graph_driver.execute_query(
            cypher=_subgraph_beyond_cypher(*asked, plans),
            parameters=params | facts.edge_parameters(plans),
            database=database,
        )
        result["hop_bound_cut"] = bool(beyond)
    return result


# CONTRACT-02: single source of truth for the engine's action surface.
# Both chassis implementations (legacy chassis/actions.py and the SDK-native
# chassis/handler_registration.py) route off this dict rather than each
# maintaining their own action list, so the two chassis can't drift apart.
def _relationship_endpoint_defect(check: dict[str, Any]) -> str | None:
    """Why a row's endpoints cannot carry an evidence edge, from its precheck result, else None."""
    if check["from_any"] > check["from_count"] or check["to_any"] > check["to_count"]:
        return "an endpoint id resolves to a node outside this tenant"
    if check["from_count"] != 1 or check["to_count"] != 1:
        return (
            f"endpoints must each resolve to exactly one existing node "
            f"(from: {check['from_count']}, to: {check['to_count']})"
        )
    return None


def _relationship_row_defect(check: dict[str, Any], row: dict[str, Any]) -> str | None:
    """Why one relationship row cannot be written, from its precheck result, else None."""
    endpoint_defect = _relationship_endpoint_defect(check)
    if endpoint_defect is not None:
        return endpoint_defect
    for existing in check["existing"]:
        same = (
            existing["from_id"] == row["from_id"]
            and existing["to_id"] == row["to_id"]
            and stored_evidence(existing["props"]) == row["props"]
        )
        if not same:
            return (
                "evidence_ref is already recorded with different endpoints or evidence; provenance is not overwritten"
            )
    return None


class _RelationshipNotRecordedError(ExpectedWriteOutcome):
    """The write did not record exactly the submitted evidence.

    Raised inside the managed write transaction so the driver rolls the whole
    batch back; converted to ``ExecutionError`` outside it.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _relationship_defects(checks: list[dict[str, Any]], by_ref: dict[str, dict[str, Any]]) -> tuple[list[str], int]:
    """Per-row refusals from the precheck, and how many rows replay an identical stored edge."""
    defects = []
    replayed = 0
    for check in checks:
        row = by_ref[check["evidence_ref"]]
        defect = _relationship_row_defect(check, row)
        if defect is not None:
            defects.append(f"{check['evidence_ref']}: {defect}")
        elif check["existing"]:
            replayed += 1
    return sorted(defects), replayed


RelationshipWrite = Callable[[Any], Awaitable[tuple[list[str], Any]]]


async def _run_relationship_write(
    graph_driver: GraphDriver, write: RelationshipWrite, database: str, tenant: str
) -> tuple[list[str], Any]:
    """One managed write transaction; a constraint failure propagates for the caller to classify.

    A constraint failure or any other database failure also drops this database's
    confirmed constraints (``constraint_ensure_memo_enabled``), so the next
    relationship sync ensures the identity constraint again before it writes.
    """
    try:
        # The callable form returns whatever the transaction function returns.
        result = cast("tuple[list[str], Any]", await graph_driver.execute_write(write, database=database))
    except ConstraintError:
        get_state().forget_constraints(database)
        raise
    except _RelationshipNotRecordedError as exc:
        raise ExecutionError(
            "Relationship sync did not record the submitted evidence; rolled back",
            action="sync",
            tenant=tenant,
            detail=exc.detail,
        ) from exc
    # broad-except retained (#642): any relationship write failure becomes ExecutionError (failure contract)
    except Exception as exc:
        get_state().forget_constraints(database)
        raise ExecutionError("Relationship sync failed", action="sync", tenant=tenant, detail=str(exc)) from exc
    return result


async def _write_relationships_once_retried(
    graph_driver: GraphDriver, write: RelationshipWrite, database: str, tenant: str
) -> tuple[list[str], Any]:
    """Run the relationship write transaction; retry once if a concurrent writer won the identity race.

    The uniqueness constraint refuses the losing commit (rolled back whole).
    The retry's precheck then sees the winner's edge: an identical assertion
    replays, a different one is refused. A second constraint failure means the
    evidence_ref is held by an edge the precheck cannot see (the same type
    between other labels), which is a refusal, not an outage.
    """
    try:
        return await _run_relationship_write(graph_driver, write, database, tenant)
    except ConstraintError:
        logger.info("Relationship sync lost an evidence identity race in %s; re-checking once", database)
    try:
        return await _run_relationship_write(graph_driver, write, database, tenant)
    except ConstraintError as exc:
        raise ValidationError(
            f"Relationship sync refused, nothing written: an evidence_ref is already recorded ({exc.code})",
            action="sync",
            tenant=tenant,
        ) from exc


async def _sync_relationships(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    endpoint_spec: SyncEndpointSpec,
    *,
    entity_type: str,
    batch: list[Any],
    tenant: str,
) -> dict[str, Any]:
    """Relationship evidence sync for a `targetedge` endpoint (QM.POC0.CEG.GRAPH_EVIDENCE.002A).

    All-or-nothing: the declaration and every row are validated before any
    graph I/O; then the precheck, the write and the post-write comparison run in
    ONE managed write transaction, so a refused or unrecorded batch leaves the
    graph unchanged. The tenant-scoped ``(type, evidence_ref)`` identity is a
    database uniqueness constraint, so two concurrent writers can never both
    commit one ``evidence_ref``: the loser's commit fails, and its single retry
    re-reads the winner's edge and answers replay or conflict like any other.
    Endpoints must already exist under this tenant; no node is created here.
    """
    if domain_setting("RELATIONSHIP_WITHDRAWAL_ENABLED", domain_spec.domain.id):
        return await _sync_relationships_versioned(
            graph_driver, domain_spec, endpoint_spec, entity_type=entity_type, batch=batch, tenant=tenant
        )
    try:
        declaration = resolve_relationship_declaration(domain_spec, endpoint_spec)
        rows = normalize_relationship_rows(batch)
    except ValueError as exc:
        raise ValidationError(str(exc), action="sync", tenant=tenant) from exc

    database = domain_spec.domain.id
    params = {"batch": rows, "tenant": tenant, "schema": RELATIONSHIP_EVIDENCE_SCHEMA}
    by_ref = {row["evidence_ref"]: row for row in rows}
    precheck = relationship_precheck_query(declaration)
    merge = relationship_merge_query(declaration)

    await _ensure_relationship_identity(graph_driver, declaration, database, tenant)

    async def _write(tx: Any) -> tuple[list[str], int]:
        checks = await (await tx.run(precheck, params)).data()
        defects, replayed = _relationship_defects(checks, by_ref)
        if defects:
            # Nothing has been written; the empty transaction commits.
            return defects, 0
        written = await (await tx.run(merge, params)).data()
        mismatched = sorted(
            entry["evidence_ref"]
            for entry in written
            if stored_evidence(entry["stored"]) != by_ref[entry["evidence_ref"]]["props"]
        )
        if mismatched or len(written) != len(rows):
            detail = f"mismatched={mismatched} written={len(written)} expected={len(rows)}"
            raise _RelationshipNotRecordedError(detail)
        return [], replayed

    defects, replayed = await _write_relationships_once_retried(graph_driver, _write, database, tenant)
    if defects:
        raise ValidationError(
            f"Relationship sync refused, nothing written: {'; '.join(defects)}",
            action="sync",
            tenant=tenant,
        )
    return {
        "status": "success",
        "entity_type": entity_type,
        "synced_count": len(batch),
        "created_count": len(rows) - replayed,
        "replayed_count": replayed,
    }


async def _ensure_relationship_identity(
    graph_driver: GraphDriver, declaration: Any, database: str, tenant: str
) -> None:
    """Create the per-type ``(_tenant, evidence_ref)`` uniqueness constraint, or refuse the sync.

    Under ``constraint_ensure_memo_enabled`` the statement is skipped while this
    process holds a confirmation of it in ``database`` younger than the memo's
    TTL; a statement that raised is never such a confirmation. A leftover index
    of the constraint (``_LEFTOVER_INDEX_CODE``) is dropped and the statement sent once more.
    """
    try:
        statement = relationship_uniqueness_constraint_query(declaration)
        if _constraint_confirmed(graph_driver, database, statement):
            return
        asked_at = time.monotonic()
        # Schema statements cannot share a transaction with data writes.
        try:
            await graph_driver.execute_query(cypher=statement, database=database)
        except ClientError as exc:
            if not _names_a_leftover_index(exc):
                raise
            edge_type = sanitize_label(declaration.edge_type)
            index: dict[str, Any] = {"name": f"ceg_relationship_evidence_{edge_type}", "entity_type": "RELATIONSHIP"}
            index |= {"label": edge_type, "properties": ["_tenant", "evidence_ref"]}
            await _drop_leftover_index(graph_driver, database, index)
            await graph_driver.execute_query(cypher=statement, database=database)
    # broad-except retained (#642): any relationship-identity failure becomes ExecutionError (failure contract)
    except Exception as exc:
        raise ExecutionError(
            "Relationship sync could not enforce evidence identity (the per-type uniqueness "
            "constraint requires Neo4j Enterprise 5.7+); nothing written",
            action="sync",
            tenant=tenant,
            detail=str(exc),
        ) from exc
    _confirm_constraint(graph_driver, database, statement, asked_at)


def _versioned_ack_row(
    index: int, evidence_ref: str | None, op: str | None, outcome: str, *, stored: Any, incoming: Any
) -> dict[str, Any]:
    def _version(value: Any) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return {
        "index": index,
        "evidence_ref": evidence_ref,
        "op": op,
        "outcome": outcome,
        "stored_version": _version(stored),
        "incoming_version": _version(incoming),
    }


_VERSIONED_CHANGE_OUTCOMES = ("withdrawn", "reinstated", "version_advanced")


def _plan_versioned_rows(
    rows: list[dict[str, Any]], checks: dict[str, dict[str, Any]], writer: str | None
) -> tuple[list[str], dict[str, tuple[dict[str, Any], str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Classify each admitted M2-L9 row against its precheck: batch defects, decisions, creates, changes.

    ``decided`` holds one (row, outcome, stored_version) per unique evidence row; changes are
    settled under the write lock by :func:`_apply_versioned_changes`.
    """
    defects: list[str] = []
    decided: dict[str, tuple[dict[str, Any], str, Any]] = {}
    creates: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for row in rows:
        check = checks[row["evidence_ref"]]
        outcome, stored = classify_versioned_row(row, check["existing"], writer)
        # The endpoint checks of today's path, for every assertion.
        defect = _relationship_endpoint_defect(check) if row["op"] == "assert" else None
        if defect is not None:
            defects.append(f"{row['evidence_ref']}: {defect}")
            continue
        if outcome == "conflict":
            defects.append(
                f"{row['evidence_ref']}: evidence_ref is already recorded with different endpoints "
                "or evidence; provenance is not overwritten"
            )
            continue
        if outcome == "created":
            creates.append(row)
        elif outcome in _VERSIONED_CHANGE_OUTCOMES:
            changes.append(
                {
                    "evidence_ref": row["evidence_ref"],
                    "op": row["op"],
                    "evidence_version": row["evidence_version"],
                    "reason": row.get("reason"),
                }
            )
        decided[row["evidence_ref"]] = (row, outcome, stored)
    return defects, decided, creates, changes


async def _write_versioned_creates(tx: Any, merge: str, params: dict[str, Any], creates: list[dict[str, Any]]) -> None:
    """Create new evidence edges and read back exactly what was stored, or roll back."""
    written = await (await tx.run(merge, {**params, "batch": creates, "schema": RELATIONSHIP_EVIDENCE_SCHEMA})).data()
    by_ref = {row["evidence_ref"]: row for row in creates}
    mismatched = sorted(
        entry["evidence_ref"]
        for entry in written
        if stored_evidence(entry["stored"]) != by_ref[entry["evidence_ref"]]["props"]
    )
    if mismatched or len(written) != len(creates):
        raise _RelationshipNotRecordedError(f"mismatched={mismatched} written={len(written)} expected={len(creates)}")


async def _apply_versioned_changes(
    tx: Any,
    lock: str,
    apply: str,
    change_params: dict[str, Any],
    decided: dict[str, tuple[dict[str, Any], str, Any]],
) -> None:
    """Lock, re-read and apply changes; record each change's final outcome in ``decided``.

    Lock first (own statement), then re-read and apply under the lock: a precheck that a
    concurrent newer change overtook settles as stale / not newer instead of writing (A-1).
    """
    changes = change_params["changes"]
    await (await tx.run(lock, change_params)).consume()
    applied = await (await tx.run(apply, change_params)).data()
    if len(applied) != len(changes):
        raise _RelationshipNotRecordedError(f"changed={len(applied)} expected={len(changes)}")
    for entry in applied:
        row, _, _ = decided[entry["evidence_ref"]]
        outcome = locked_change_outcome(
            row["op"],
            row["evidence_version"],
            applied=bool(entry["applied"]),
            prior=entry["prior_version"],
            was_withdrawn=bool(entry["was_withdrawn"]),
        )
        stored_now = entry["stored"]
        if entry["applied"] and (
            stored_now.get("evidence_version") != row["evidence_version"]
            or (stored_now.get("_withdrawn") is True) != (row["op"] == "withdraw")
        ):
            raise _RelationshipNotRecordedError(f"wrong={entry['evidence_ref']}")
        decided[entry["evidence_ref"]] = (row, outcome, entry["prior_version"])


async def _sync_relationships_versioned(
    graph_driver: GraphDriver,
    domain_spec: DomainSpec,
    endpoint_spec: SyncEndpointSpec,
    *,
    entity_type: str,
    batch: list[Any],
    tenant: str,
) -> dict[str, Any]:
    """Relationship sync under ``relationship_withdrawal_enabled`` (M2-L9, contract v1).

    Same transaction, identity constraint, endpoint checks and conflict refusal as
    :func:`_sync_relationships` for assertions. A row whose withdrawal keys are
    malformed is refused alone; every other row gets one outcome in
    ``relationship_rows``: created, replayed, version_advanced, reinstated,
    assertion_not_newer, withdrawn, withdrawal_not_newer,
    withdrawal_evidence_not_found, withdrawal_not_owner or stale_evidence_version.
    Only created / version_advanced / reinstated / withdrawn rows change the graph,
    and nothing is ever deleted. The owner is the verified writer node stamped on
    the edge at creation (``_asserted_by``); an edge without one has no owner check.
    """
    from datetime import UTC, datetime

    from engine.sync.writer_context import current_writer_node

    try:
        declaration = resolve_relationship_declaration(domain_spec, endpoint_spec)
        # resolve_relationship_declaration refuses an endpoint without targetedge.
        rows, refusals = admit_versioned_relationship_rows(batch, str(endpoint_spec.targetedge))
    except ValueError as exc:
        raise ValidationError(str(exc), action="sync", tenant=tenant) from exc

    acks = [
        _versioned_ack_row(r.index, r.evidence_ref, r.op, "withdrawal_row_invalid", stored=None, incoming=None)
        | {"detail": r.detail}
        for r in refusals
    ]
    created = replayed = 0
    if rows:
        database = domain_spec.domain.id
        writer = current_writer_node()
        now = datetime.now(tz=UTC).isoformat()
        precheck = relationship_precheck_query(declaration)
        merge = relationship_versioned_merge_query(declaration)
        lock = relationship_change_lock_query(declaration)
        apply = relationship_withdrawal_apply_query(declaration)
        await _ensure_relationship_identity(graph_driver, declaration, database, tenant)

        async def _write(tx: Any) -> tuple[list[str], list[tuple[dict[str, Any], str, Any]]]:
            params = {"batch": rows, "tenant": tenant}
            checks = {check["evidence_ref"]: check for check in await (await tx.run(precheck, params)).data()}
            defects, decided, creates, changes = _plan_versioned_rows(rows, checks, writer)
            if defects:
                # Nothing has been written; the empty transaction commits.
                return sorted(defects), []
            if creates:
                await _write_versioned_creates(tx, merge, {**params, "writer": writer}, creates)
            if changes:
                await _apply_versioned_changes(
                    tx, lock, apply, {"changes": changes, "tenant": tenant, "now": now}, decided
                )
            return [], list(decided.values())

        defects, decisions = await _write_relationships_once_retried(graph_driver, _write, database, tenant)
        if defects:
            raise ValidationError(
                f"Relationship sync refused, nothing written: {'; '.join(defects)}",
                action="sync",
                tenant=tenant,
            )
        acks += [
            _versioned_ack_row(
                index, row["evidence_ref"], row["op"], outcome, stored=stored, incoming=row["evidence_version"]
            )
            for row, outcome, stored in decisions
            for index in row["indexes"]
        ]
        # A-2: counted per evidence edge, as today's path does, not per input row.
        created = sum(1 for _, outcome, _ in decisions if outcome == "created")
        replayed = sum(1 for _, outcome, _ in decisions if outcome == "replayed")
    return {
        "status": "success",
        "entity_type": entity_type,
        "synced_count": len(batch),
        "created_count": created,
        "replayed_count": replayed,
        "relationship_ack_schema": RELATIONSHIP_WITHDRAWAL_ACK_SCHEMA,
        "relationship_rows": sorted(acks, key=lambda entry: entry["index"]),
    }


ActionHandler = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]

ACTION_HANDLERS: dict[str, ActionHandler] = {
    "match": handle_match,
    "sync": handle_sync,
    "admin": handle_admin,
    "outcomes": handle_outcomes,
    "resolve": handle_resolve,
    "health": handle_health,
    "healthcheck": handle_healthcheck,
    "health-assess": handle_health_assess,
    "enrich": handle_enrich,
    SCORE_ACTION: handle_score_remote,
    SUBGRAPH_ACTION: handle_subgraph,
}


def register_all(chassis_router: Any) -> None:
    """Register every action handler with a legacy chassis router interface.

    The primary registration path is via chassis.actions._init_engine()
    which consumes ACTION_HANDLERS directly. This function exists for
    chassis implementations that use a router.register_handler() pattern.
    """
    for action, handler in ACTION_HANDLERS.items():
        chassis_router.register_handler(action, handler)
    logger.info(
        "Registered %d action handlers: %s",
        len(ACTION_HANDLERS),
        ", ".join(ACTION_HANDLERS),
    )
