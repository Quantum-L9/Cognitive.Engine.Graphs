"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, contract-impact, design-pack, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND-3: the pack declares exactly the classes that
``tools/lower_contract_impact.py`` sends, with every property a row can carry.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config.loader import validate_native_bytes
from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

PACK = Path(__file__).resolve().parents[1] / "fixtures/l9_facts/contracts/pack/spec.yaml"


def test_the_pack_declares_what_the_tool_sends(tmp_path: Path) -> None:
    store = syn.Store(tmp_path)
    stated = syn.product_manifest("example/node", None, syn.record(syn.PROVIDER, syn.CONTRACT_V1))
    bodies = (syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    for body in (*bodies, stated, syn.node(stated, offers=[syn.OTHER_CONTRACT])):
        store.add(body)
    payloads, account = impact.lower(store.documents())
    spec = validate_native_bytes(PACK.read_bytes())
    assert spec.domain.id == impact.TENANT == account["tenant"]
    endpoints = {e.path.rsplit("/", 1)[1]: e for e in spec.sync.endpoints}
    assert set(endpoints) == {*impact.NODE_TYPES, *impact.EDGE_TYPES} == {p["entity_type"] for p in payloads}
    assert {t: endpoints[t].targetedge for t in impact.EDGE_TYPES} == impact.EDGE_TYPES
    properties = {n.label: {p.name for p in n.properties} for n in spec.ontology.nodes}
    for payload in payloads:
        if payload["entity_type"] in impact.NODE_TYPES:
            endpoint = endpoints[payload["entity_type"]]
            assert (endpoint.targetnode, endpoint.idproperty) == impact.NODE_TYPES[payload["entity_type"]]
            assert {name for row in payload["batch"] for name in row} <= properties[str(endpoint.targetnode)]
