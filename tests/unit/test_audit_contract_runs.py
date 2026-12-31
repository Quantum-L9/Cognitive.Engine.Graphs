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


def _statements(root: Path, *bodies: dict[str, Any]) -> set[str]:
    """The keys of the statements that one run over *bodies*, all of one publication, stores."""
    root.mkdir()
    store = syn.Store(root)
    for body in bodies:
        store.add(body, syn.FIRST)
    payloads, _ = impact.lower(store.documents())
    return {row["statement_id"] for p in payloads if p["entity_type"] == "dependence-statements" for row in p["batch"]}


def test_one_observation_states_one_fact_once_however_its_documents_are_split(tmp_path: Path) -> None:
    """AC-6. A closure and the manifest of one build are one observation, whether they come in one run or in two."""
    closed = syn.closure(syn.DIRECT)
    together = _statements(tmp_path / "together", syn.DIRECT, closed)
    apart = _statements(tmp_path / "closure", closed) | _statements(tmp_path / "manifest", syn.DIRECT)
    assert apart == together
