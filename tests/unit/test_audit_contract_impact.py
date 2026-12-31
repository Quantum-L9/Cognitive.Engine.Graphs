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

Audit criteria for ``tools/lower_contract_impact.py`` (lane DIX-FND-1). Every product is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

EARLIER, NEWER = "2026-12-28T00:00:00.100000Z", "2026-12-28T00:00:00.900000Z"
REBUILT = syn.package("example/shop", build="2")


def _observation(store: syn.Store) -> dict[str, Any]:
    payloads, _ = impact.lower(store.documents())
    (row,) = next(p["batch"] for p in payloads if p["entity_type"] == "compilation-observations")
    return row


def test_two_compilations_with_different_stated_times_are_not_refused(tmp_path: Path) -> None:
    """The index states which one is newer, so the refusal "which is newer is not stated" is wrong."""
    store = syn.Store(tmp_path)
    store.add(syn.DIRECT, EARLIER)
    store.add(REBUILT, NEWER)
    _, account = impact.lower(store.documents())
    assert account["covers"][-1]["manifest_digest"] == impact.sha256(impact.canonical(REBUILT))


def test_the_newer_of_two_separately_loaded_compilations_can_be_told(tmp_path: Path) -> None:
    """AC-6. Each run holds one compilation, so nothing is refused; the stored times have to keep the order."""
    rows = []
    for name, body, at in (("old", syn.DIRECT, EARLIER), ("new", REBUILT, NEWER)):
        (tmp_path / name).mkdir()
        store = syn.Store(tmp_path / name)
        store.add(body, at)
        rows.append(_observation(store))
    older, newer = ((row["observed_epoch"], row["observed_at"]) for row in rows)
    assert older < newer
