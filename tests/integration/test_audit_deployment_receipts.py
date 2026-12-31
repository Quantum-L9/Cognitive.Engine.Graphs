"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-facts, releases, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criterion for lane DIX-REL-1 on a real graph: loading a recorded input again changes no answer. Synthetic inputs.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.releases import synthetic as syn
from tests.integration.test_l9_facts_releases import _load, _production, folder, graph  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_loading_an_input_again_changes_no_answer_when_two_observations_differ(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """Criterion 4. Two recordings of one receipt hold different verified observations of the producer."""
    failed = syn.receipt(syn.C110, "2031-01-07T10:00:00Z", status="FAIL", steps=[syn.restored_step(syn.C100)])
    first = syn.first_example(folder("first")).artifact(failed, observed=syn.observation(failed, "unknown"))
    second = syn.first_example(folder("second")).artifact(failed, observed=syn.observation(failed, "rolled_back"))
    await _load(first.index())
    await _load(second.index())
    answer = await _production(graph)
    await _load(first.index())
    assert await _production(graph) == answer
