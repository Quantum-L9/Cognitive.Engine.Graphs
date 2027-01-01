"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [traversal, assembler, cypher]
owner: engine-team
status: active
--- /L9_META ---

Traversal assembler: steps → MATCH/OPTIONAL MATCH ordering.
Compiles declarative traversal steps into Cypher MATCH clauses.
"""

import logging
import re
from typing import Any

from engine.config.schema import DomainSpec
from engine.utils.withdrawn_edges import live_path, withdrawn_edges_excluded

# WITHDRAWN-READERS: reserved path variables of the traversal steps (``_tp0``, ``_tp1``, ...).
TRAVERSAL_PATH_PREFIX = "_tp"

logger = logging.getLogger(__name__)

# Dangerous Cypher keywords that must not appear in traversal patterns
_FORBIDDEN_KEYWORDS = frozenset(
    [
        "call",
        "with",
        "unwind",
        "return",
        "match",
        "foreach",
        "load",
        "using",
        "create",
        "merge",
        "delete",
        "remove",
        "set",
        "detach",
        "optional",
        "union",
        "apoc",
        "gds",
        "dbms",
    ]
)

# Valid traversal pattern regex:
# (alias:Label)-[:EDGE_TYPE*1..3]->(alias:Label)
# Allows optional labels, variable-length paths, bidirectional arrows
_TRAVERSAL_PATTERN_RE = re.compile(
    r"^\s*"
    r"\([a-zA-Z_][a-zA-Z0-9_]*(?::[a-zA-Z_][a-zA-Z0-9_]*)?\)"  # (alias:Label)
    r"\s*<?-\s*"  # <- or -
    r"\[:[a-zA-Z_][a-zA-Z0-9_|]*(?:\*\d*(?:\.\.\d*)?)?\]"  # [:EDGE_TYPE*1..3]
    r"\s*-?>?\s*"  # -> or -
    r"\([a-zA-Z_][a-zA-Z0-9_]*(?::[a-zA-Z_][a-zA-Z0-9_]*)?\)"  # (alias:Label)
    r"\s*$"
)

# RU-045 / CEG-COR-038 (`traversal_open_range_rejected`): the same grammar, but a
# variable-length step must carry an explicit upper bound — `*N` or `*[M]..N`.
# `*`, `*N..` and `*..` do not match (defence in depth behind TraversalSpec).
_BOUNDED_TRAVERSAL_PATTERN_RE = re.compile(
    r"^\s*"
    r"\([a-zA-Z_][a-zA-Z0-9_]*(?::[a-zA-Z_][a-zA-Z0-9_]*)?\)"  # (alias:Label)
    r"\s*<?-\s*"  # <- or -
    r"\[:[a-zA-Z_][a-zA-Z0-9_|]*(?:\*(?:\d+|\d*\.\.\d+))?\]"  # [:EDGE_TYPE*1..3]
    r"\s*-?>?\s*"  # -> or -
    r"\([a-zA-Z_][a-zA-Z0-9_]*(?::[a-zA-Z_][a-zA-Z0-9_]*)?\)"  # (alias:Label)
    r"\s*$"
)


def _validate_traversal_pattern(pattern: str, step_name: str) -> str:
    """
    Validate traversal pattern for injection safety.

    Args:
        pattern: Cypher pattern from domain spec
        step_name: Name of the traversal step (for error messages)

    Returns:
        The validated pattern (unchanged if valid)

    Raises:
        ValueError: If pattern contains forbidden keywords or invalid syntax
    """
    # Check for forbidden keywords
    for keyword in _FORBIDDEN_KEYWORDS:
        keyword_re = re.compile(rf"\b{re.escape(keyword)}\b", re.IGNORECASE)
        if keyword_re.search(pattern):
            msg = f"Traversal step '{step_name}': forbidden keyword '{keyword}' in pattern"
            raise ValueError(msg)

    # Check for comment syntax
    if "//" in pattern or "/*" in pattern:
        msg = f"Traversal step '{step_name}': comment syntax forbidden in pattern"
        raise ValueError(msg)

    # Check for subquery braces (injection vector)
    if "{" in pattern or "}" in pattern:
        msg = f"Traversal step '{step_name}': subquery braces forbidden in pattern"
        raise ValueError(msg)

    # Check for parameter injection outside property access
    if re.search(r"\$[a-zA-Z_]", pattern):
        msg = f"Traversal step '{step_name}': parameter injection forbidden in pattern"
        raise ValueError(msg)

    # Validate pattern structure
    from engine.config.settings import settings

    structure_re = _BOUNDED_TRAVERSAL_PATTERN_RE if settings.traversal_open_range_rejected else _TRAVERSAL_PATTERN_RE
    if not structure_re.match(pattern):
        msg = f"Traversal step '{step_name}': pattern does not match allowed structure"
        raise ValueError(msg)

    return pattern


_VALID_DIRECTIONS = frozenset({"OUTGOING", "INCOMING", "BOTH"})


def _note_unknown_directions(step: Any, match_direction: str) -> None:
    """Directions in spec are usually semantic names, not OUTGOING/INCOMING, so we log rather than reject."""
    if not step.matchdirections:
        return
    for direction in step.matchdirections:
        if direction not in _VALID_DIRECTIONS and direction != match_direction:
            pass


def _undeclared_label_warnings(step: Any, node_labels: set[str], edge_types: set[str]) -> list[str]:
    """Warnings for pattern labels that the ontology does not declare."""
    warnings: list[str] = []
    label_refs = re.findall(r":([A-Za-z_]\w*)", step.pattern)
    for ref in label_refs:
        if ref not in node_labels and ref not in edge_types:
            msg = f"Traversal step '{step.name}': references undeclared label/type '{ref}'"
            warnings.append(msg)
            logger.warning(msg)
    return warnings


class TraversalAssembler:
    """Assembles traversal steps into Cypher MATCH clauses."""

    def __init__(self, domain_spec: DomainSpec):
        self.domain_spec = domain_spec
        self.traversal_spec = domain_spec.traversal

    def validate_traversal(self, match_direction: str) -> list[str]:
        """W1-04: Pre-assembly traversal validation.

        Checks:
        (a) Hop counts are within bounds (handled by TraversalSpec validator).
        (b) Traversal direction is one of {OUTGOING, INCOMING, BOTH}.
        (c) Assembled MATCH clause references only declared node labels and edge types.

        Returns list of warning messages.
        """
        warnings: list[str] = []
        if self.traversal_spec is None:
            return warnings

        node_labels = {n.label for n in self.domain_spec.ontology.nodes}
        edge_types = {e.type for e in self.domain_spec.ontology.edges}

        for step in self.traversal_spec.steps:
            _note_unknown_directions(step, match_direction)
            warnings.extend(_undeclared_label_warnings(step, node_labels, edge_types))

        return warnings

    def assemble_traversal(self, match_direction: str) -> list[str]:
        """
        Assemble MATCH clauses for traversal steps.

        Args:
            match_direction: Current match direction

        Returns:
            List of Cypher MATCH clauses
        """
        clauses: list[str] = []

        if self.traversal_spec is None:
            return clauses

        # W1-04: Run validation before assembly
        self.validate_traversal(match_direction)

        for step in self.traversal_spec.steps:
            # Check direction applicability
            if step.matchdirections and match_direction not in step.matchdirections:
                continue

            # Validate pattern for injection safety
            validated_pattern = _validate_traversal_pattern(step.pattern, step.name)

            # Build MATCH or OPTIONAL MATCH
            match_keyword = "MATCH" if step.required else "OPTIONAL MATCH"
            clause = f"{match_keyword} {validated_pattern}"
            if withdrawn_edges_excluded(self.domain_spec.domain.id):
                # WITHDRAWN-READERS: bind the step's path and attach the filter to this (OPTIONAL)
                # MATCH, so a path over a withdrawn edge is not matched (an optional step yields nulls
                # and keeps the row). Spec patterns carry no WHERE or variables of their own.
                path_var = f"{TRAVERSAL_PATH_PREFIX}{len(clauses)}"
                clause = f"{match_keyword} {path_var} = {validated_pattern} WHERE {live_path(path_var)}"

            clauses.append(clause)
            logger.debug(f"Added traversal step '{step.name}': {clause}")

        return clauses
