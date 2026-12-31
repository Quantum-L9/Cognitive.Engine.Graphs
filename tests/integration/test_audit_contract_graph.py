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

Audit criteria for lane DIX-FND-3: the graph answers alike whether documents arrive in one run or in several.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.fixtures.l9_facts.contracts import synthetic as syn
from tests.integration.test_l9_facts_contracts import V1, _ask, _expected, _load, graph, lowered  # noqa: F401

pytestmark = pytest.mark.integration

BASE = ((syn.PROVIDER, syn.FIRST), (syn.DIRECT, syn.FIRST))


async def test_a_consumer_loaded_in_a_run_of_its_own_is_named(graph: Any, lowered: Any) -> None:  # noqa: F811
    """AC-1 and AC-6. Each producer publishes for itself; the stored links already join the consumer by digest."""
    through = (syn.THROUGH, syn.FIRST)
    for run in (lowered(*BASE), lowered(through)):
        await _load(run[0])
    assert await _ask(V1) == _expected(lowered(*BASE, through), V1)


async def test_a_rebuilt_consumer_loaded_in_a_run_of_its_own_stays_confirmed(graph: Any, lowered: Any) -> None:  # noqa: F811
    """AC-6. The newest package of portal states the same binding, so its dependence is not unconfirmed."""
    first = (*BASE, (syn.THROUGH, syn.FIRST))
    rebuilt = (syn.package("example/portal", syn.record(syn.DIRECT, "example.contract/order@1"), build="2"), syn.LATER)
    for run in (lowered(*first), lowered(rebuilt)):
        await _load(run[0])
    assert await _ask(V1) == _expected(lowered(*first, rebuilt), V1)
