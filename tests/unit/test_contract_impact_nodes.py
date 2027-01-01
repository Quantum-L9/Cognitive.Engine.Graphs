"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, semantic-compiler, contract-impact, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-IMP-NODE: a node is found by the contracts of the packages it was built
against, or the answer says that they were not read; and a declared product relation is shown as what it is. Every
product here is invented (``tests/fixtures/l9_facts/contracts/synthetic.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

V1, V2 = syn.CONTRACT_V1, syn.CONTRACT_V2
NODE = "example/node"
NEED = {"capability_ref": syn.capability(V1), "contract_refs": [V1]}
STATED = syn.product_manifest(NODE, [NEED], syn.record(syn.PROVIDER, V1))
WITHOUT_RECORDS = syn.product_manifest(NODE, [NEED])
LINKS = ("bound-to", "uses-contract", "on-contract")


@pytest.fixture
def store(tmp_path: Path) -> syn.Store:
    return syn.Store(tmp_path)


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for p in payloads if p["entity_type"] == entity_type for row in p["batch"]]


def _answer(store: syn.Store, *bodies: dict[str, Any], contract: str = V1) -> dict[str, Any]:
    for body in bodies:
        store.add(body)
    return impact.answer(*impact.lower(store.documents()), contract)


def _links(store: syn.Store) -> list[dict[str, Any]]:
    """Every link that leads away from the node, whatever its kind."""
    payloads, _ = impact.lower(store.documents())
    packages = {p["manifest_digest"] for p in _rows(payloads, "compiled-packages") if p["product_id"] == NODE}
    statements = {s["statement_id"] for s in _rows(payloads, "dependence-statements") if s["product_id"] == NODE}
    return [row for t in LINKS for row in _rows(payloads, t) if row["from_id"] in packages | statements]


# ── The joined case ──────────────────────────────────────────────────────────


def test_a_node_is_found_through_the_product_manifest_that_it_names(store: syn.Store) -> None:
    node = syn.node(STATED)
    answer = _answer(store, syn.PROVIDER, node, STATED)
    (row,) = answer["touched"]
    assert row["path"] == [NODE, "example/pricing", V1]
    assert row["path_digests"] == [impact.sha256(impact.canonical(b)) for b in (node, syn.PROVIDER)]
    assert row["status"] == "confirmed"
    assert row["evidence_refs"] == ["product-manifest:" + STATED["manifest_digest"]]  # the document that states it
    assert not {"dependencies_not_read", "product_relations"} & set(answer)
    assert answer["required_with_no_package_seen"] == []


def test_every_edge_of_a_node_names_a_document_that_was_supplied(store: syn.Store) -> None:
    for body in (syn.PROVIDER, syn.node(STATED), STATED):
        store.add(body)
    payloads, account = impact.lower(store.documents())
    supplied = {entry["digest"] for entry in store.entries}
    edges = [row for t in impact.EDGE_TYPES for row in _rows(payloads, t)]
    assert edges
    assert {row["source_ref"].split("@")[-1].split("#")[0] for row in edges} <= supplied
    assert account["product_manifests_of_no_supplied_package"] == []


def test_a_node_is_also_found_through_a_lower_layer_and_by_a_behavior_contract(store: syn.Store) -> None:
    order = "example.contract/order@1"
    stated = syn.product_manifest(NODE, None, syn.record(syn.DIRECT, order))
    touched = _answer(store, syn.PROVIDER, syn.DIRECT, stated, syn.node(stated))["touched"]
    assert [t["path"] for t in touched if t["product_id"] == NODE] == [[NODE, "example/shop", "example/pricing", V1]]
    (row,) = _answer(store, contract="example.behavior/order@1")["touched"]
    assert (row["product_id"], row["contract_kind"]) == (NODE, "behavior")


def test_the_order_of_the_documents_does_not_matter(store: syn.Store) -> None:
    for body in (STATED, syn.node(STATED), syn.PROVIDER):
        store.add(body)
    first = impact.lower(store.documents())
    store.entries.reverse()
    assert impact.lower(store.documents()) == first


# ── What a node offers ───────────────────────────────────────────────────────


@pytest.mark.parametrize("offered", ["example.behavior/price@2", "order.place", "example.port/orders"])
def test_a_node_offers_what_its_own_manifest_states(store: syn.Store, offered: str) -> None:
    (offer,) = _answer(store, syn.node(STATED, offers=[V2]), contract=offered)["offered_by"]
    assert (offer["product_id"], offer["status"]) == (NODE, "confirmed")


def test_the_digest_of_a_node_covers_its_whole_manifest(store: syn.Store) -> None:
    """``manifest_digest`` inside it belongs to the product manifest, so it is part of what is digested."""
    node = syn.node(STATED)
    store.add(node)["digest"] = node["manifest_digest"]
    with pytest.raises(impact.ImpactError, match="digest does not verify"):
        store.documents()


# ── Dependencies that were not read ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("node", "supplied", "reason"),
    [
        (syn.node(STATED), [], "was not supplied"),
        (syn.node(WITHOUT_RECORDS), [WITHOUT_RECORDS], "holds no consumed_packages"),
        (syn.node(STATED), [WITHOUT_RECORDS], "join refused"),
        (syn.node(WITHOUT_RECORDS), [STATED], "join refused"),
    ],
    ids=["no-product-manifest", "no-records", "another-build-without-records", "another-build-with-records"],
)
def test_without_the_join_a_node_has_no_link_and_the_answer_says_so(
    store: syn.Store, node: dict[str, Any], supplied: list[dict[str, Any]], reason: str
) -> None:
    answer = _answer(store, syn.PROVIDER, node, *supplied)
    assert answer["touched"] == _links(store) == []
    (row,) = answer["dependencies_not_read"]
    assert (row["product_id"], row["note"]) == (NODE, "dependencies not read")
    assert row["manifest_digest"] == impact.sha256(impact.canonical(node))
    assert reason in row["reason"]
    assert node["manifest_digest"] in row["reason"]
    if reason == "join refused":
        assert supplied[0]["manifest_digest"] in row["reason"]


def test_a_product_manifest_whose_own_digest_is_wrong_is_refused(store: syn.Store) -> None:
    """The node names the field's value, and the file does not give it: nothing is joined and nothing is written."""
    forged = {**WITHOUT_RECORDS, "provenance": STATED["provenance"]}
    for body in (syn.PROVIDER, syn.node(WITHOUT_RECORDS), forged):
        store.add(body)
    with pytest.raises(impact.ImpactError, match=r"^2\.yaml: digest does not verify"):
        store.documents()


def test_records_that_are_stated_and_empty_are_read(store: syn.Store) -> None:
    body = {k: v for k, v in WITHOUT_RECORDS.items() if k != "manifest_digest"} | {
        "provenance": {"consumed_packages": []}
    }
    stated = body | {"manifest_digest": impact.sha256(impact.canonical(body))}
    answer = _answer(store, syn.PROVIDER, syn.node(stated), stated)
    assert answer["touched"] == []
    assert "dependencies_not_read" not in answer


def test_after_a_newer_node_that_was_not_read_the_older_use_is_not_judged(store: syn.Store) -> None:
    """``unconfirmed`` would say that the newest build does not state the use. Nobody read what it states."""
    store.add(syn.PROVIDER)
    store.add(syn.node(STATED))
    store.add(STATED)
    store.add(syn.node(WITHOUT_RECORDS), syn.LATER)
    (row,) = _answer(store)["touched"]
    assert (row["status"], row["observed_at"]) == (None, syn.FIRST)


def test_a_node_of_another_product_than_its_product_manifest_is_refused(store: syn.Store) -> None:
    other = syn.node(STATED) | {"product_ref": "example/other"}
    with pytest.raises(impact.ImpactError, match="states other consumed packages"):
        _answer(store, other, STATED)


@pytest.mark.parametrize("field", ["behavior_contracts", "actions", "bound", "manifest_digest"])
def test_a_node_manifest_without_its_fields_is_refused_by_name(store: syn.Store, field: str) -> None:
    short = {k: v for k, v in syn.node(STATED).items() if k != field}
    with pytest.raises(impact.ImpactError, match=r"^0\.yaml: not a complete"):
        _answer(store, short)


def test_every_answer_says_where_the_records_of_a_node_stand(store: syn.Store) -> None:
    for body in (syn.PROVIDER, syn.node(STATED)):
        (limit,) = [line for line in _answer(store, body)["limits"] if "node-build" in line]
        assert "0.27.0 node-build takes consumed packages" in limit
        assert "the product manifest of the same build" in limit
        assert "an older node carries none" in limit


# ── Relations a product manifest declares ────────────────────────────────────


def _relation(answer: dict[str, Any]) -> tuple[Any, ...]:
    (row,) = answer["product_relations"]
    assert row["note"] == "stated in a product manifest, not used as a link"
    return tuple(row[k] for k in ("consumer", "provider", "contract_ref", "contract_stated_in"))


def test_a_consumer_that_is_only_declared_is_named_with_the_contract_and_is_no_link(store: syn.Store) -> None:
    relation = {"product_ref": "example/kiosk", "relation": "provide_to", "contract_refs": [V1]}
    stated = syn.product_manifest("example/pricing", None, relations=[relation])
    answer = _answer(store, syn.package("example/pricing", offers=[V1], needs=stated["manifest_digest"]), stated)
    assert _relation(answer) == ("example/kiosk", "example/pricing", V1, "relationships")
    assert answer["touched"] == []
    payloads, _ = impact.lower(store.documents())
    assert not [t for t in LINKS if _rows(payloads, t)]
    assert "product_relations" not in _answer(store, contract=V2)


def test_a_declared_use_is_named_when_the_manifest_requires_the_contract(store: syn.Store) -> None:
    """The product manifest alone: its records are not used either, since no build is known to have been made from it."""
    relations = [{"product_ref": "example/pricing", "relation": "compose"}]
    stated = syn.product_manifest(NODE, [NEED], syn.record(syn.PROVIDER, V1), relations=relations)
    answer = _answer(store, syn.PROVIDER, stated)
    assert _relation(answer) == (NODE, "example/pricing", V1, "capabilities.requires")
    assert answer["touched"] == []


def test_a_relation_without_a_contract_is_shown_unless_its_provider_offers_others(store: syn.Store) -> None:
    stated = syn.product_manifest(NODE, None)
    assert _relation(_answer(store, stated)) == (NODE, "example/pricing", None, None)  # its offers were not read
    answer = _answer(store, syn.PROVIDER, contract="example.contract/other@1")
    assert "product_relations" not in answer
    assert _relation(_answer(store)) == (NODE, "example/pricing", None, None)


def test_what_the_records_of_the_build_do_not_cover_of_a_relation_is_left(store: syn.Store) -> None:
    relation = {"product_ref": "example/pricing", "relation": "compose", "contract_refs": [V1, V2]}
    stated = syn.product_manifest(NODE, None, syn.record(syn.PROVIDER, V1), relations=[relation])
    assert "product_relations" not in _answer(store, syn.PROVIDER, syn.node(stated), stated)
    assert _relation(_answer(store, contract=V2)) == (NODE, "example/pricing", V2, "relationships")
