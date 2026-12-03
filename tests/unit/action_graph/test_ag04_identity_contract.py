"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, action-graph, identity, ref-namespace, ag-04]
owner: engine-team
status: active
--- /L9_META ---

AG-04 identity contract (A17), no graph: the producer's optional graph-ref
namespace, and the pack-level limit on namespacing target and context nodes.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.fixtures.action_graph.producer import DOMAIN_ID, action_id, offer

pytestmark = pytest.mark.unit

ENTITY_REF = re.compile(r"^[a-z0-9_.-]+:[^\s]+$")  # engine/models/payloads.py ENTITY_REF_PATTERN
BASE = {"delta_probability": 0.5, "cost": 50.0, "expected_downside": 0.0, "requires_terms": False}


def test_namespace_prefixes_the_unchanged_local_id() -> None:
    local = action_id("offer", "acc-1", "ctx-1", BASE)
    assert local == "offer|acc-1|ctx-1|" + local.rsplit("|", 1)[1]
    assert ENTITY_REF.fullmatch(local) is None  # a bare id is not a contract entity_ref
    namespaced = action_id("offer", "acc-1", "ctx-1", BASE, "action")
    assert namespaced == f"action:{local}"
    assert ENTITY_REF.fullmatch(namespaced)
    assert offer("acc-1", "ctx-1", dp=0.5, cost=50.0, namespace="action")["action_id"] == namespaced
    assert offer("acc-1", "ctx-1", dp=0.5, cost=50.0)["action_id"] == local


@pytest.mark.parametrize("namespace", ["", "Action", "act ion", "a:b", "x" * 65])
def test_namespace_outside_the_ref_grammar_is_refused(namespace: str) -> None:
    with pytest.raises(ValueError, match="is not a graph-ref namespace"):
        action_id("offer", "acc-1", "ctx-1", BASE, namespace)


def test_target_and_context_cannot_carry_a_ref_namespace_in_this_pack(tmp_path: Path) -> None:
    """Account and CommercialContext are written through the Action endpoint's taxonomyedges, so a
    namespace on their own endpoints is refused at load (engine/config/tenant_mapping.py)."""
    from engine.config.loader import DomainPackLoader, DomainSpecError
    from tests.integration.action_graph.conftest import pack_variant

    for label, namespace in (("Account", "account"), ("CommercialContext", "context")):

        def mutate(raw: dict[str, Any], label: str = label, namespace: str = namespace) -> None:
            for endpoint in raw["sync"]["endpoints"]:
                if endpoint["targetnode"] == label:
                    endpoint["refnamespace"] = namespace

        root = tmp_path / label
        (root / DOMAIN_ID).mkdir(parents=True)
        (root / DOMAIN_ID / "spec.yaml").write_text(
            yaml.safe_dump(pack_variant(DOMAIN_ID, mutate), sort_keys=False), encoding="utf-8"
        )
        loader = DomainPackLoader(config_path=str(root))
        with pytest.raises(
            DomainSpecError, match=f"node '{label}' has a refnamespace .* not by childsync or taxonomyedges"
        ):
            loader.load_domain(DOMAIN_ID)
