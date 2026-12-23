"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [intake]
tags: [intake, compiler, yaml]
owner: engine-team
status: active
--- /L9_META ---

Intake compiler — three-source hierarchy → domain_spec.yaml.

Orchestrates CRM scan, vertical discovery, and inference derivation
to produce a compiled domain spec YAML with full field provenance.

Compilation rules (adapted from L9 Spec Compiler):
1. Every field has a source tag and evidence (anti-hallucination).
2. Ambiguous CRM fields get resolved or flagged (anti-vagueness).
3. Every l9_enrichable field MUST have derived_from list.
4. Gate/scoring auto-proposal for categorical and numeric fields.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, cast

import structlog
import yaml

from engine.config.schema import (
    DomainSpec,
    GateType,
    PropertySpec,
    PropertyType,
    gates_in_force,
)
from engine.intake.crm_field_scanner import _gate_critical_fields, _scoring_weight_map, scan_crm_fields
from engine.intake.intake_schema import (
    FieldMapping,
    FieldOrigin,
    IntakeResult,
    ScanResult,
)
from engine.intake.vertical_discovery import discover_vertical_fields

logger: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

# ── Derivation graph & ambiguity patterns ─────────────────────────────────
#
# Domain neutrality (Stage 2, R06): the engine carries no built-in derivation
# recipes ("contamination_tolerance derives from process_type + facility_role")
# and no industry field-name disambiguation table. Both are vertical knowledge
# the caller supplies explicitly — the sales demonstration passes its example
# data; a generic caller passes nothing and gets no derivation or ambiguity
# flags. Real derivation is EIE's.

DerivationGraph = Mapping[str, Sequence[str]]
AmbiguityPatterns = Mapping[str, Sequence[str]]


def _check_ambiguous(field_name: str, patterns: AmbiguityPatterns | None) -> list[str] | None:
    """Return possible resolutions if the caller declared the field name ambiguous."""
    if not patterns:
        return None
    lower = field_name.lower().strip()
    resolutions = patterns.get(lower)
    return list(resolutions) if resolutions else None


# ── Gate/scoring auto-proposal ─────────────────────────────


def _propose_gate_type(prop: PropertySpec) -> GateType | None:
    """Propose a gate type based on property characteristics."""
    if prop.type == PropertyType.BOOL:
        return GateType.BOOLEAN
    if prop.type == PropertyType.ENUM and prop.values:
        return GateType.ENUMMAP
    if prop.type in (PropertyType.FLOAT, PropertyType.INT):
        return GateType.RANGE
    return None


def _propose_scoring(prop: PropertySpec) -> bool:
    """Return True if property is a good scoring candidate."""
    return prop.type in (PropertyType.FLOAT, PropertyType.INT)


# ── Compiler core ──────────────────────────────────────────


def compile_intake(
    crm_fields: dict[str, str] | list[str],
    business_profile: str,
    spec: DomainSpec,
    *,
    fuzzy_threshold: float = 0.6,
    vertical_keywords: Mapping[str, str] | None = None,
    derivation_graph: DerivationGraph | None = None,
    ambiguity_patterns: AmbiguityPatterns | None = None,
) -> IntakeResult:
    """
    Compile CRM fields + business profile into domain_spec.yaml.

    Three-source hierarchy:
      Priority 1: CRM scan → customer_provided
      Priority 2: Vertical discovery → vertical_standard
      Priority 3: Inference derivation → l9_enrichable

    Parameters
    ----------
    crm_fields:
        Customer CRM export fields.
    business_profile:
        Free-text business description.
    spec:
        Target DomainSpec to compile against.
    fuzzy_threshold:
        Minimum score for fuzzy field matching.
    vertical_keywords:
        Caller-supplied ``keyword → domain id`` pairs for vertical detection.
        The engine ships none; absent, no vertical is detected.
    derivation_graph:
        Caller-supplied ``target field → source fields`` chains that may be
        proposed as ``l9_enrichable``. The engine ships none.
    ambiguity_patterns:
        Caller-supplied ``ambiguous CRM name → candidate canonical names``.
        The engine ships none.

    Returns
    -------
    IntakeResult with scan, impact placeholder, YAML, and field origins.
    """
    # Phase 1: CRM scan (customer_provided)
    scan = scan_crm_fields(crm_fields, spec, fuzzy_threshold=fuzzy_threshold)
    field_origins: dict[str, str] = {}
    all_mappings: list[FieldMapping] = list(scan.matched)

    for mapping in scan.matched:
        field_origins[mapping.canonical_name] = FieldOrigin.CUSTOMER_PROVIDED

    matched_names = {m.canonical_name for m in scan.matched}

    # Gate/scoring metadata for vertical and derived mappings comes from the
    # same spec-derived sets the scanner applies to customer fields
    # (CEG-COR-103); otherwise an already-gated or already-scored field is
    # re-proposed because its mapping origin is not customer_provided.
    gate_critical = _gate_critical_fields(gates_in_force(spec))
    scoring_weights = _scoring_weight_map(spec)

    # Phase 2: Vertical discovery (vertical_standard) — keyword table is the caller's
    vertical = discover_vertical_fields(business_profile, spec=spec, vertical_keywords=vertical_keywords)
    vertical_additions = _vertical_additions(
        vertical, spec, matched_names, field_origins, gate_critical, scoring_weights=scoring_weights
    )
    all_mappings.extend(vertical_additions)

    # Phase 3: Inference derivation (l9_enrichable) — derivation graph is the caller's
    enrichable_additions = _enrichable_additions(
        derivation_graph, spec, matched_names, field_origins, gate_critical, scoring_weights=scoring_weights
    )
    all_mappings.extend(enrichable_additions)

    ambiguous_flags = _ambiguous_crm_flags(crm_fields, ambiguity_patterns)
    _log_enrichable_without_derivation(enrichable_additions)
    gate_proposals, scoring_proposals = _auto_proposals(all_mappings, spec)

    # Build YAML output
    domain_yaml = _build_domain_yaml(all_mappings, spec, gate_proposals, scoring_proposals)
    updated_scan = _updated_scan(scan, vertical)

    logger.info(
        "intake_compiled",
        customer_fields=len(scan.matched),
        vertical_fields=len(vertical_additions),
        enrichable_fields=len(enrichable_additions),
        total_coverage=len(matched_names),
        ambiguous=len(ambiguous_flags),
    )

    # Import here to avoid circular — impact_reporter uses IntakeResult indirectly
    from engine.intake.impact_reporter import analyse_impact

    impact = analyse_impact(all_mappings, spec)

    return IntakeResult(
        scan=updated_scan,
        impact=impact,
        domain_spec_yaml=domain_yaml,
        field_origins=field_origins,
        delivery_tier=impact.tier_recommendation,
    )


# ── Helpers ────────────────────────────────────────────────


def _vertical_additions(
    vertical: Any,
    spec: DomainSpec,
    matched_names: set[str],
    field_origins: dict[str, str],
    gate_critical: set[str],
    *,
    scoring_weights: dict[str, float],
) -> list[FieldMapping]:
    """Vertical-standard mappings for fields the CRM scan did not already match."""
    additions: list[FieldMapping] = []
    for field_name in vertical.vertical_fields:
        if field_name in matched_names:
            continue
        node_label = _find_node_label(field_name, spec)
        if not node_label:
            continue
        additions.append(
            FieldMapping(
                crm_field_name=f"[vertical:{vertical.vertical_name}]",
                canonical_name=field_name,
                origin=FieldOrigin.VERTICAL_STANDARD,
                node_label=node_label,
                is_gate_critical=field_name in gate_critical,
                scoring_weight=scoring_weights.get(field_name, 0.0),
            )
        )
        field_origins[field_name] = FieldOrigin.VERTICAL_STANDARD
        matched_names.add(field_name)
    return additions


def _enrichable_additions(
    derivation_graph: DerivationGraph | None,
    spec: DomainSpec,
    matched_names: set[str],
    field_origins: dict[str, str],
    gate_critical: set[str],
    *,
    scoring_weights: dict[str, float],
) -> list[FieldMapping]:
    """l9_enrichable mappings whose source fields are already matched."""
    additions: list[FieldMapping] = []
    for target, sources in (derivation_graph or {}).items():
        if target in matched_names:
            continue
        if not all(s in matched_names for s in sources):
            continue
        node_label = _find_node_label(target, spec)
        if not node_label:
            continue
        additions.append(
            FieldMapping(
                crm_field_name=f"[derived:{'+'.join(sources)}]",
                canonical_name=target,
                origin=FieldOrigin.L9_ENRICHABLE,
                node_label=node_label,
                derived_from=list(sources),
                is_gate_critical=target in gate_critical,
                scoring_weight=scoring_weights.get(target, 0.0),
            )
        )
        field_origins[target] = FieldOrigin.L9_ENRICHABLE
        matched_names.add(target)
    return additions


def _ambiguous_crm_flags(
    crm_fields: dict[str, str] | list[str],
    ambiguity_patterns: AmbiguityPatterns | None,
) -> list[str]:
    """Ambiguous CRM field names and their possible resolutions."""
    flags: list[str] = []
    for crm_name in crm_fields if isinstance(crm_fields, list) else crm_fields.keys():
        resolutions = _check_ambiguous(crm_name, ambiguity_patterns)
        if not resolutions:
            continue
        flags.append(f"{crm_name} → {resolutions}")
        logger.warning(
            "ambiguous_field",
            crm_field=crm_name,
            possible_resolutions=resolutions,
        )
    return flags


def _log_enrichable_without_derivation(mappings: list[FieldMapping]) -> None:
    """Log enrichable mappings that lack a derived_from list."""
    for mapping in mappings:
        if not mapping.derived_from:
            logger.error(
                "enrichable_without_derivation",
                field=mapping.canonical_name,
            )


def _auto_proposals(
    mappings: list[FieldMapping],
    spec: DomainSpec,
) -> tuple[list[dict[str, str]], list[str]]:
    """Gate and scoring proposals for compiled mappings."""
    gate_proposals: list[dict[str, str]] = []
    scoring_proposals: list[str] = []
    for mapping in mappings:
        prop = _find_property(mapping.canonical_name, spec)
        if not prop:
            continue
        gate_type = _propose_gate_type(prop)
        if gate_type and not mapping.is_gate_critical:
            gate_proposals.append({"field": mapping.canonical_name, "gate_type": gate_type.value})
        if _propose_scoring(prop) and math.isclose(mapping.scoring_weight, 0.0, abs_tol=1e-9):
            scoring_proposals.append(mapping.canonical_name)
    return gate_proposals, scoring_proposals


def _updated_scan(scan: ScanResult, vertical: Any) -> ScanResult:
    """Scan result with missing_standard filled from vertical discovery."""
    missing_standard = (
        [f for f in vertical.vertical_fields if f not in {m.canonical_name for m in scan.matched}]
        if not vertical.discovery_suggested
        else []
    )
    return ScanResult(
        matched=scan.matched,
        unmatched=scan.unmatched,
        missing_critical=scan.missing_critical,
        missing_scoring=scan.missing_scoring,
        missing_standard=missing_standard,
        coverage_pct=scan.coverage_pct,
    )


def _find_node_label(field_name: str, spec: DomainSpec) -> str | None:
    """Find which node label owns a property."""
    for node in spec.ontology.nodes:
        for prop in node.properties:
            if prop.name == field_name:
                return node.label
    return None


def _find_property(field_name: str, spec: DomainSpec) -> PropertySpec | None:
    """Find a PropertySpec by name across all nodes."""
    for node in spec.ontology.nodes:
        for prop in node.properties:
            if prop.name == field_name:
                return prop
    return None


def _build_domain_yaml(
    mappings: list[FieldMapping],
    spec: DomainSpec,
    gate_proposals: list[dict[str, str]],
    scoring_proposals: list[str],
) -> str:
    """Build a domain spec YAML string from compiled mappings."""
    nodes_by_label: dict[str, list[dict[str, object]]] = {}
    for mapping in mappings:
        label = mapping.node_label
        if label not in nodes_by_label:
            nodes_by_label[label] = []
        entry: dict[str, object] = {
            "name": mapping.canonical_name,
            "origin": mapping.origin.value,
        }
        if mapping.derived_from:
            entry["derived_from"] = mapping.derived_from
        if mapping.is_gate_critical:
            entry["gate_critical"] = True
        if mapping.scoring_weight > 0:
            entry["scoring_weight"] = mapping.scoring_weight
        nodes_by_label[label].append(entry)

    output: dict[str, object] = {
        "domain": {
            "id": spec.domain.id,
            "name": spec.domain.name,
            "version": spec.domain.version,
        },
        "intake_compilation": {
            "nodes": {label: {"fields": fields} for label, fields in nodes_by_label.items()},
        },
    }

    if gate_proposals:
        output["gate_proposals"] = gate_proposals
    if scoring_proposals:
        output["scoring_proposals"] = scoring_proposals

    return cast("str", yaml.dump(output, default_flow_style=False, sort_keys=False))
