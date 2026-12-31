"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, semantic-compiler, contract-impact, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criteria for ``tools/lower_contract_impact.py`` (lane DIX-FND-2). Every product is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

V1, V2 = syn.CONTRACT_V1, syn.CONTRACT_V2


def _lower(root: Path, *documents: tuple[dict[str, Any], str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    store = syn.Store(root)
    for body, at in documents:
        store.add(body, at)
    return impact.lower(store.documents())


def test_an_offer_the_newest_build_no_longer_makes_is_not_shown_like_a_current_one(tmp_path: Path) -> None:
    """The newest build of pricing offers V2 only. The answer for V1 must not present its old offer as current."""
    second = syn.package("example/pricing", offers=[V2], build="2")
    payloads, account = _lower(tmp_path, (syn.PROVIDER, syn.FIRST), (second, syn.LATER))
    offers = [
        row for row in impact.answer(payloads, account, V1)["offered_by"] if row["product_id"] == "example/pricing"
    ]
    assert all(row.get("status") == "unconfirmed" for row in offers)


def test_the_shortest_way_is_the_one_that_is_kept(tmp_path: Path) -> None:
    """The lane document says so; no other test has two ways through one direct package."""
    order = "example.contract/order@1"
    middle = syn.package("example/middle", syn.record(syn.DIRECT, order), offers=["example.contract/middle@1"])
    both = syn.package(
        "example/both",
        syn.record(syn.PROVIDER, V1),
        syn.record(middle, "example.contract/middle@1"),
        offers=["example.contract/both@1"],
    )
    top = syn.package("example/top", syn.record(both, "example.contract/both@1"))
    bodies = (syn.PROVIDER, syn.DIRECT, middle, both, top)
    payloads, account = _lower(tmp_path, *((body, syn.FIRST) for body in bodies))
    ways = [
        row["path"] for row in impact.answer(payloads, account, V1)["touched"] if row["product_id"] == "example/top"
    ]
    assert ways == [["example/top", "example/both", "example/pricing", V1]]


def test_a_link_joined_by_digest_is_marked_as_inferred(tmp_path: Path) -> None:
    bodies = (syn.PROVIDER, syn.DIRECT, syn.THROUGH)
    payloads, _ = _lower(tmp_path, *((body, syn.FIRST) for body in bodies))
    rows = {
        t: [r for p in payloads if p["entity_type"] == t for r in p["batch"]]
        for t in ("dependence-statements", "on-contract")
    }
    bindings = {row["statement_id"]: row["bindings"] for row in rows["dependence-statements"]}
    marked = {(bindings[row["from_id"]] > 1, row["assertion_status"]) for row in rows["on-contract"]}
    assert marked == {(False, "observed"), (True, "inferred")}


def test_a_product_manifest_that_disagrees_with_its_package_is_refused(tmp_path: Path) -> None:
    stated = syn.product_manifest("example/shop", [], syn.record(syn.PROVIDER, V1))
    package = syn.package("example/shop", needs=stated["manifest_digest"])
    with pytest.raises(impact.ImpactError, match="states other consumed packages"):
        _lower(tmp_path, (package, syn.FIRST), (stated, syn.FIRST))
