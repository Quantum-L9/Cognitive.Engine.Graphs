"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, semantic-compiler, contract-impact, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criteria for lane DIX-FND-3: an answer that is known to be partial claims no status it cannot know, and the graph
names the same evidence as the tool.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.fixtures.l9_facts.contracts import synthetic as syn
from tests.integration.test_l9_facts_contracts import (  # noqa: F401
    ORDER,
    V1,
    _ask,
    _direct_users,
    _expected,
    _load,
    _whole,
    graph,
    lowered,
)

pytestmark = pytest.mark.integration

CORE_CONTRACT = "example.contract/core@1"


async def test_a_dependence_beyond_the_bound_is_not_called_unconfirmed(graph: Any, lowered: Any) -> None:  # noqa: F811
    """The newest portal still rests on V1 through shop, one binding further away than the answer looked."""
    core = syn.package("example/core", syn.record(syn.PROVIDER, V1), offers=[CORE_CONTRACT])
    shop = syn.package("example/shop", syn.record(core, CORE_CONTRACT), offers=[ORDER], build="2")
    portal = syn.package("example/portal", syn.record(shop, ORDER), build="2")
    first = [(body, syn.FIRST) for body in (syn.PROVIDER, syn.DIRECT, syn.THROUGH)]
    run = lowered(*first, *((body, syn.LATER) for body in (core, shop, portal)))
    await _load(run[0])
    assert [r["status"] for r in _expected(run, V1) if r["product_id"] == "example/portal"] == ["confirmed"]
    near = await _whole(V1, 2)
    assert near["bound_reached"] is True
    assert "unconfirmed" not in [r["status"] for r in near["touched"] if r["product_id"] == "example/portal"]


async def test_a_dependence_whose_link_was_cut_is_not_called_unconfirmed(
    graph: Any,  # noqa: F811
    lowered: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every newest package states the use. A read that left some links out may not say that one of them does not."""
    from engine.config.settings import settings

    builds = [
        (syn.package(f"example/user-{n}", syn.record(syn.PROVIDER, V1), build=build), at)
        for n in range(4)
        for build, at in (("1", syn.FIRST), ("2", syn.LATER))
    ]
    await _load(lowered((syn.PROVIDER, syn.FIRST), *builds)[0])
    wrong = []
    for cap in range(2, 8):  # each product has two observations, so those are always read whole
        monkeypatch.setattr(settings, "subgraph_result_cap", cap)
        answer = await _whole(V1)
        assert answer["cut"] is True
        wrong += [(cap, r["product_id"]) for r in answer["touched"] if r["status"] == "unconfirmed"]
    assert wrong == []


async def test_a_package_with_several_closures_has_the_tools_evidence(graph: Any, lowered: Any) -> None:  # noqa: F811
    """A consumer two steps away, built again at other revisions: several closures, no manifest of it, one load."""
    closures = [(syn.closure(syn.THROUGH, f"example-org/repo@{n}"), syn.FIRST) for n in range(4)]
    run = lowered((syn.DIRECT, syn.FIRST), *closures)
    await _load(run[0])
    assert await _ask(V1) == _expected(run, V1)


async def test_match_names_a_user_once_when_its_two_documents_come_in_two_loads(graph: Any, lowered: Any) -> None:  # noqa: F811
    """One publication, one observation, one use: its manifest and its closure in separate loads."""
    for body in (syn.DIRECT, syn.closure(syn.DIRECT)):
        await _load(lowered((body, syn.FIRST))[0])
    assert await _direct_users(V1) == {"example/shop": 1.0}
