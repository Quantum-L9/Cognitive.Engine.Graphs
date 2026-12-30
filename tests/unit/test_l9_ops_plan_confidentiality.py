"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-ops, domain-pack, confidentiality]
owner: engine-team
status: active
--- /L9_META ---

The l9-ops pack holds no text of the Strategic Plan and none of its names.

``match`` returns every property of a candidate to any caller that may query the tenant, so what the pack
declares is what a reader sees. The Plan's words, and its descriptive refs, stay in L9 Memory (Founder, 2026-12-30).
"""

from __future__ import annotations

import pytest
import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

# Opaque keys, kinds and provenance. A new property needs a decision about who may read it.
PLAN_PROPERTIES = {
    "StrategicPlanRevision": {
        "plan_revision_ref",
        "plan_ref",
        "graph_digest",
        "predecessor_revision_ref",
        "record_ref",
        "source_class",
    },
    "StrategicNode": {
        "strategic_node_id",
        "node_key",
        "node_kind",
        "epistemic_class",
        "plan_revision_ref",
        "record_ref",
        "source_class",
    },
}


@pytest.mark.parametrize("label", sorted(PLAN_PROPERTIES))
def test_a_plan_node_declares_opaque_keys_and_kinds_only(label: str) -> None:
    spec = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml").read_text(encoding="utf-8"))
    (node,) = [n for n in spec["ontology"]["nodes"] if n["label"] == label]
    assert {p["name"] for p in node["properties"]} == PLAN_PROPERTIES[label]


def test_only_the_frontier_direction_can_return_a_plan_node() -> None:
    """``repository_dependents`` and ``capability_providers`` answer with records Topology stated, never the Plan's."""
    spec = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml").read_text(encoding="utf-8"))
    candidates = {c["matchdirection"]: c["label"] for c in spec["matchentities"]["candidate"]}
    assert candidates == {
        "capability_providers": "Repository",
        "repository_dependents": "RepositoryDependency",
        "strategic_frontier": "StrategicNode",
    }
    (dependency,) = [n for n in spec["ontology"]["nodes"] if n["label"] == "RepositoryDependency"]
    assert not {p["name"] for p in dependency["properties"]} & {"strategic_node_id", "node_key", "plan_revision_ref"}
    ends = {(e["from"], e["to"]) for e in spec["ontology"]["edges"] if "RepositoryDependency" in (e["from"], e["to"])}
    assert ends == {("RepositoryDependency", "Repository")}


def test_the_pack_declares_no_statement_property_anywhere() -> None:
    spec = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml").read_text(encoding="utf-8"))
    names = {p["name"] for n in spec["ontology"]["nodes"] for p in n.get("properties", [])}
    assert not names & {"statement", "node_ref", "text", "body", "title"}
