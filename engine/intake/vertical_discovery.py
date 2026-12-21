"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [intake]
tags: [intake, vertical, discovery]
owner: engine-team
status: active
--- /L9_META ---

Vertical discovery — identifies standard fields for a customer vertical.

Deterministic implementation: looks up domain YAML by vertical keyword,
extracts ontology properties tagged as vertical-standard. No external
API calls — actual Sonar discovery happens in EIE.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import structlog
import yaml

from engine.config.schema import DomainSpec

logger: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)


class VerticalDiscoveryResult:
    """Result of vertical field discovery."""

    def __init__(
        self,
        *,
        vertical_fields: list[str],
        vertical_name: str,
        discovery_suggested: bool = False,
    ) -> None:
        self.vertical_fields = vertical_fields
        self.vertical_name = vertical_name
        self.discovery_suggested = discovery_suggested

    def __repr__(self) -> str:
        return (
            f"VerticalDiscoveryResult(vertical={self.vertical_name!r}, "
            f"fields={len(self.vertical_fields)}, "
            f"discovery_suggested={self.discovery_suggested})"
        )


# Domain neutrality (Stage 2, R06): the engine carries no industry keyword
# table. A caller that wants keyword → domain detection (the sales
# demonstration) supplies its own mapping explicitly; with none supplied, no
# vertical is detected and discovery is suggested instead.
VerticalKeywords = Mapping[str, str]


def _detect_vertical(business_profile: str, vertical_keywords: VerticalKeywords | None) -> str | None:
    """Match business profile text against caller-supplied keyword → domain-id pairs."""
    if not vertical_keywords:
        return None
    profile_lower = business_profile.lower()
    for keyword, vertical in vertical_keywords.items():
        if keyword.lower() in profile_lower:
            return vertical
    return None


def _load_domain_fields(
    vertical: str,
    domains_dir: str | Path,
) -> list[str]:
    """Extract property names from the domain YAML for a given vertical."""
    domains_path = Path(domains_dir)
    candidates = [
        domains_path / f"{vertical}_domain_spec.yaml",
        domains_path / vertical / "spec.yaml",
        domains_path / f"{vertical}_spec.yaml",
    ]
    for spec_path in candidates:
        fields = _fields_from_spec_path(spec_path, vertical)
        if fields is not None:
            return fields
    return []


def _ontology_nodes(raw_nodes: object) -> list[dict[str, object]]:
    """Ontology nodes as a list, flattening a dict-of-lists layout."""
    if not isinstance(raw_nodes, dict):
        return raw_nodes  # type: ignore[return-value]
    node_list: list[dict[str, object]] = []
    for group in raw_nodes.values():
        if isinstance(group, list):
            node_list.extend(group)
    return node_list


def _property_names(nodes: list[dict[str, object]]) -> list[str]:
    """Property names declared on ontology nodes."""
    fields: list[str] = []
    for node in nodes:
        properties = node.get("properties", [])
        if not isinstance(properties, list):
            continue
        for prop in properties:
            if not isinstance(prop, dict):
                continue
            name = prop.get("name", "")
            if isinstance(name, str) and name:
                fields.append(name)
    return fields


def _fields_from_spec_path(spec_path: Path, vertical: str) -> list[str] | None:
    """Property names from one candidate spec path, or None when the file is absent or empty."""
    if not spec_path.exists():
        return None
    with spec_path.open() as fh:
        raw = yaml.safe_load(fh)
    if not raw or "ontology" not in raw:
        return None
    fields = _property_names(_ontology_nodes(raw["ontology"].get("nodes", [])))
    logger.info(
        "vertical_fields_loaded",
        vertical=vertical,
        field_count=len(fields),
        source=str(spec_path),
    )
    return fields


def discover_vertical_fields(
    business_profile: str,
    spec: DomainSpec | None = None,
    *,
    domains_dir: str | Path | None = None,
    vertical_keywords: VerticalKeywords | None = None,
) -> VerticalDiscoveryResult:
    """
    Discover vertical-standard fields from business profile.

    Parameters
    ----------
    business_profile:
        Free-text description of the customer's business.
    spec:
        Optional pre-loaded DomainSpec (takes priority over YAML lookup).
    domains_dir:
        Pack root for the YAML lookup made when no ``spec`` is given. There is
        no default directory (issue #400 A5): without one and without a spec,
        no lookup runs and discovery is suggested.
    vertical_keywords:
        Caller-supplied ``keyword → domain id`` pairs used to detect the
        vertical. The engine ships no table of its own; without one, the
        vertical is ``"unknown"`` and discovery is suggested.

    Returns
    -------
    VerticalDiscoveryResult with field names and discovery suggestion flag.
    """
    vertical = _detect_vertical(business_profile, vertical_keywords)

    if vertical is None:
        logger.info("vertical_not_detected", profile_snippet=business_profile[:80])
        return VerticalDiscoveryResult(
            vertical_fields=[],
            vertical_name="unknown",
            discovery_suggested=True,
        )

    # If spec already provided, extract directly
    if spec is not None:
        fields = [prop.name for node in spec.ontology.nodes for prop in node.properties]
        return VerticalDiscoveryResult(
            vertical_fields=fields,
            vertical_name=vertical,
            discovery_suggested=False,
        )

    # Load from YAML, only from a root the caller names
    fields = _load_domain_fields(vertical, domains_dir) if domains_dir is not None else []
    if not fields:
        logger.info(
            "vertical_yaml_missing",
            vertical=vertical,
        )
        return VerticalDiscoveryResult(
            vertical_fields=[],
            vertical_name=vertical,
            discovery_suggested=True,
        )

    return VerticalDiscoveryResult(
        vertical_fields=fields,
        vertical_name=vertical,
        discovery_suggested=False,
    )
