"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [intake]
tags: [intake, scanner, crm]
owner: engine-team
status: active
--- /L9_META ---

CRM field scanner — maps CRM exports against graph spec node properties.

Accepts raw CRM field names, attempts exact → normalized → fuzzy matching
against the ontology, and returns a ScanResult with coverage breakdown.
"""

from __future__ import annotations

import re

import structlog

from engine.config.schema import DomainSpec, GateSpec, NodeSpec, PropertySpec, gates_in_force
from engine.intake.intake_schema import FieldMapping, FieldOrigin, ScanResult

logger: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

# ── Normalisation helpers ──────────────────────────────────

# Separator pattern: underscores, hyphens, and whitespace runs.
_SEPARATOR_PATTERN = r"[_\-\s]+"

_STRIP_RE = re.compile(_SEPARATOR_PATTERN)


def _normalise(name: str) -> str:
    """Lowercase and strip underscores/hyphens/spaces for fuzzy comparison."""
    return _STRIP_RE.sub("", name).lower()


def _token_overlap(a: str, b: str) -> float:
    """Token-level Jaccard similarity between two field names."""
    tokens_a = set(re.split(_SEPARATOR_PATTERN, a.lower()))
    tokens_b = set(re.split(_SEPARATOR_PATTERN, b.lower()))
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union)


def _fuzzy_canonical(
    crm_name: str,
    prop_index: dict[str, tuple[NodeSpec, PropertySpec]],
    fuzzy_threshold: float,
) -> str | None:
    """Best token-overlap canonical name at or above ``fuzzy_threshold``."""
    best_score = 0.0
    best_name: str | None = None
    for spec_name in prop_index:
        score = _token_overlap(crm_name, spec_name)
        if score > best_score:
            best_score = score
            best_name = spec_name
    if best_name is None or best_score < fuzzy_threshold:
        return None
    logger.info(
        "fuzzy_match",
        crm_field=crm_name,
        canonical=best_name,
        score=round(best_score, 3),
    )
    return best_name


def _resolve_canonical(
    crm_name: str,
    prop_index: dict[str, tuple[NodeSpec, PropertySpec]],
    norm_index: dict[str, str],
    fuzzy_threshold: float,
) -> str | None:
    """Exact, then normalised, then fuzzy match of a CRM field to a spec property."""
    if crm_name in prop_index:
        return crm_name
    norm = _normalise(crm_name)
    if norm in norm_index:
        return norm_index[norm]
    return _fuzzy_canonical(crm_name, prop_index, fuzzy_threshold)


def _match_crm_field(
    crm_name: str,
    prop_index: dict[str, tuple[NodeSpec, PropertySpec]],
    norm_index: dict[str, str],
    gate_critical: set[str],
    scoring_weights: dict[str, float],
    *,
    fuzzy_threshold: float,
) -> FieldMapping | None:
    """One customer-provided mapping, or None when the CRM field is unmatched."""
    canonical = _resolve_canonical(crm_name, prop_index, norm_index, fuzzy_threshold)
    if canonical is None:
        return None
    return FieldMapping(
        crm_field_name=crm_name,
        canonical_name=canonical,
        origin=FieldOrigin.CUSTOMER_PROVIDED,
        node_label=prop_index[canonical][0].label,
        is_gate_critical=canonical in gate_critical,
        scoring_weight=scoring_weights.get(canonical, 0.0),
    )


# ── Gate-critical detection ────────────────────────────────


def _gate_critical_fields(gates: list[GateSpec]) -> set[str]:
    """Extract property names referenced by gates (gate-critical)."""
    critical: set[str] = set()
    for gate in gates:
        if gate.candidateprop:
            critical.add(gate.candidateprop)
        if gate.candidateprop_lon:
            critical.add(gate.candidateprop_lon)
        if gate.candidateprop_min:
            critical.add(gate.candidateprop_min)
        if gate.candidateprop_max:
            critical.add(gate.candidateprop_max)
        if gate.candidateprop_start:
            critical.add(gate.candidateprop_start)
        if gate.candidateprop_end:
            critical.add(gate.candidateprop_end)
    return critical


def _scoring_weight_map(spec: DomainSpec) -> dict[str, float]:
    """Map property names → scoring weights from scoring dimensions."""
    weights: dict[str, float] = {}
    for dim in spec.scoring.dimensions:
        if dim.candidateprop:
            weights[dim.candidateprop] = dim.defaultweight
    return weights


# ── Public API ─────────────────────────────────────────────


def scan_crm_fields(
    crm_fields: dict[str, str] | list[str],
    spec: DomainSpec,
    *,
    fuzzy_threshold: float = 0.6,
) -> ScanResult:
    """
    Scan CRM fields against the graph spec ontology.

    Parameters
    ----------
    crm_fields:
        Dict of ``{field_name: field_type}`` or list of field names.
    spec:
        Loaded DomainSpec to match against.
    fuzzy_threshold:
        Minimum token-overlap score for fuzzy matching (0-1).

    Returns
    -------
    ScanResult with matched/unmatched/missing breakdowns.
    """
    if isinstance(crm_fields, list):
        crm_fields = dict.fromkeys(crm_fields, "string")

    # Build lookup: canonical_name → (NodeSpec, PropertySpec)
    prop_index: dict[str, tuple[NodeSpec, PropertySpec]] = {}
    norm_index: dict[str, str] = {}  # normalised → canonical

    for node in spec.ontology.nodes:
        for prop in node.properties:
            prop_index[prop.name] = (node, prop)
            norm_index[_normalise(prop.name)] = prop.name

    gate_critical = _gate_critical_fields(gates_in_force(spec))
    scoring_weights = _scoring_weight_map(spec)

    matched: list[FieldMapping] = []
    unmatched: list[str] = []
    matched_canonical: set[str] = set()

    for crm_name in crm_fields:
        mapping = _match_crm_field(
            crm_name, prop_index, norm_index, gate_critical, scoring_weights, fuzzy_threshold=fuzzy_threshold
        )
        if mapping is None:
            unmatched.append(crm_name)
            continue
        matched.append(mapping)
        matched_canonical.add(mapping.canonical_name)

    # Determine missing fields
    all_spec_fields = set(prop_index.keys())
    missing = all_spec_fields - matched_canonical

    missing_critical = sorted(f for f in missing if f in gate_critical)
    missing_scoring = sorted(f for f in missing if f in scoring_weights and f not in gate_critical)

    total_spec = len(all_spec_fields)
    coverage_pct = (len(matched_canonical) / total_spec * 100.0) if total_spec > 0 else 0.0

    logger.info(
        "crm_scan_complete",
        matched=len(matched),
        unmatched=len(unmatched),
        coverage_pct=round(coverage_pct, 1),
    )

    return ScanResult(
        matched=matched,
        unmatched=unmatched,
        missing_critical=missing_critical,
        missing_scoring=missing_scoring,
        coverage_pct=round(coverage_pct, 2),
    )
