"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [health, services]
tags: [health, domain-mapper, field-metadata]
owner: engine-team
status: active
--- /L9_META ---

Maps domain YAML ontology properties to FieldHealth metadata.
Extracts gate_critical, scoring_weight, required from property definitions
and domain-level gates/scoring configuration.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from engine.config.schema import DomainSpec, NodeSpec, ScoringDimensionSpec, gates_in_force
from engine.scoring.assembler import ScoringAssembler

logger = logging.getLogger(__name__)


@dataclass
class FieldMetadata:
    """Enriched metadata for a single field derived from domain spec."""

    name: str
    required: bool = False
    gate_critical: bool = False
    scoring_weight: float = 0.0
    impact_tier: str = "low"


@dataclass
class DomainFieldMap:
    """Structured mapping of all fields for a node label within a domain."""

    domain_id: str
    node_label: str
    fields: dict[str, FieldMetadata] = field(default_factory=dict)
    # Inference-rule descriptors ({input_fields, output_field}) for gap
    # prioritisation. See _extract_inference_rules for why this is empty today.
    inference_rules: list[dict[str, Any]] = field(default_factory=list)


def get_node_definition(domain_spec: DomainSpec, node_label: str) -> NodeSpec:
    """Resolve a NodeSpec by label from the domain ontology."""
    for node in domain_spec.ontology.nodes:
        if node.label == node_label:
            return node
    msg = f"Node label '{node_label}' not found in domain '{domain_spec.domain.id}'"
    raise ValueError(msg)


# Every GateSpec key that names a candidate property the gate reads.
_GATE_CANDIDATE_KEYS = (
    "candidateprop",
    "candidateprop_min",
    "candidateprop_max",
    "candidateprop_start",
    "candidateprop_end",
    "candidateprop_lon",
)


def dimension_scoring_field(dim: ScoringDimensionSpec) -> str:
    """The property health credits a scoring dimension's weight to: its declared ``candidateprop``.

    Empty when the dimension declares none. This is health's own rule and is not the
    scoring compiler's source resolution (``ScoringAssembler.dimension_source``): the two
    differ for a compiler-default property, a ``customcypher`` dimension that also declares
    ``candidateprop``, and a secondary property (geodecay's longitude). The known
    differences are pinned in ``tests/unit/test_evidence_gap_field_mapping.py``.
    ``scoring_field_resolver`` applies this rule unless
    ``health_compiler_field_alignment_enabled`` replaces it with the compiler's resolution.
    """
    return dim.candidateprop or ""


def scoring_field_resolver(domain_spec: DomainSpec) -> Callable[[ScoringDimensionSpec], tuple[str, ...]]:
    """The rule in force for which properties a scoring dimension's weight is credited to.

    ``health_compiler_field_alignment_enabled`` off: the declared ``candidateprop`` alone
    (``dimension_scoring_field``), health's rule since it was written.

    On: every stored candidate property the scoring compiler reads for the dimension
    (``ScoringAssembler.dimension_source``, the resolution the match response's
    ``evidence_gaps`` uses), so health names the fields a match needs: geodecay's longitude
    and weightedrate's confidence beside the primary property, the compiler's default
    property when no ``candidateprop`` is declared, and nothing for a dimension whose source
    is not on the candidate (``customcypher``, a traversal alias).
    """
    from engine.config.settings import settings

    if not settings.health_compiler_field_alignment_enabled:

        def declared(dim: ScoringDimensionSpec) -> tuple[str, ...]:
            name = dimension_scoring_field(dim)
            return (name,) if name else ()

        return declared

    assembler = ScoringAssembler(domain_spec)

    def compiled(dim: ScoringDimensionSpec) -> tuple[str, ...]:
        return assembler.dimension_source(dim).candidate_properties

    return compiled


def build_field_map(domain_spec: DomainSpec, node_label: str) -> DomainFieldMap:
    """Build a DomainFieldMap by cross-referencing ontology, gates, and scoring."""
    node_def = get_node_definition(domain_spec, node_label)

    from engine.config.settings import settings

    # Collect gate-critical fields from domain gates. With
    # health_range_gate_fields_enabled (CEG-COR-045) every candidate property a
    # gate reads counts — candidateprop plus the range/window bounds
    # candidateprop_min/max/start/end (the enumeration
    # engine/intake/impact_reporter._gate_required_fields uses). Off: the legacy
    # candidateprop-only set, under which a range gate's bounds were "low".
    gate_critical_fields = _gate_critical_fields(domain_spec, settings.health_range_gate_fields_enabled)
    scoring_weights = _scoring_weights(domain_spec)

    field_map = DomainFieldMap(
        domain_id=domain_spec.domain.id,
        node_label=node_label,
    )

    for prop in node_def.properties:
        is_gate = prop.name in gate_critical_fields
        weight = scoring_weights.get(prop.name, 0.0)
        tier = _compute_impact_tier(is_gate, weight, prop.required)

        field_map.fields[prop.name] = FieldMetadata(
            name=prop.name,
            required=prop.required,
            gate_critical=is_gate,
            scoring_weight=weight,
            impact_tier=tier,
        )

    # Load inference rules if plugins.inference_rules exists
    field_map.inference_rules = _extract_inference_rules(domain_spec)

    return field_map


def _gate_critical_fields(domain_spec: DomainSpec, range_bounds_enabled: bool) -> set[str]:
    """Candidate properties gates read; range bounds count when the health flag is on."""
    bound_keys = _GATE_CANDIDATE_KEYS if range_bounds_enabled else ("candidateprop",)
    fields: set[str] = set()
    for gate in gates_in_force(domain_spec):
        for key in bound_keys:
            prop = getattr(gate, key, None)
            if isinstance(prop, str) and prop:
                fields.add(prop)
    return fields


def _scoring_weights(domain_spec: DomainSpec) -> dict[str, float]:
    """Default scoring weights keyed by candidate property."""
    weights: dict[str, float] = {}
    if domain_spec.scoring and domain_spec.scoring.dimensions:
        credited_fields = scoring_field_resolver(domain_spec)
        for dim in domain_spec.scoring.dimensions:
            for prop_name in credited_fields(dim):
                weights[prop_name] = dim.defaultweight
    return weights


def _compute_impact_tier(is_gate: bool, scoring_weight: float, required: bool) -> str:
    """Determine impact tier from field characteristics."""
    if is_gate:
        return "critical"
    if scoring_weight >= 0.15:
        return "high"
    if scoring_weight > 0 or required:
        return "medium"
    return "low"


def _extract_inference_rules(domain_spec: DomainSpec) -> list[dict[str, Any]]:
    """Inference-rule descriptors for gap prioritisation and inference potential.

    ``plugins.inference_rules`` names the registered rules a domain *authorizes*
    (ADR-112); it carries no ``input_fields`` / ``output_field`` descriptors, and
    no shipped domain contract ever has — before the field existed this read an
    absent key and returned ``[]`` for every pack. Health therefore scores no
    inference unlock until a domain contract supplies descriptors; authorization
    names are not substituted for them.
    """
    from engine.inference_rule_registry import authorized_rules

    if authorized_rules(domain_spec):
        logger.debug(
            "domain %s authorizes inference rules; health has no field descriptors for them",
            domain_spec.domain.id,
        )
    return []
