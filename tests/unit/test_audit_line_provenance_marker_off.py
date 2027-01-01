"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, audit, sync, domain-settings, two-writer]
owner: engine-team
status: active
--- /L9_META ---

Auditor's criterion for lane CEG-DOMAIN-TWO-WRITER (F-990-2): a domain that has left the two-writer contract has one
writer, so nothing of it is ranked or labelled, its childsync lines included. An unlabelled line counts as ``enriched``
in the ranking, so its one writer could not correct a stored observed value.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.sync.generator import SyncGenerator

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "design_packs"
CONTRACT = ("sync_provenance_precedence_enabled", "sync_writer_scoped_line_delete_enabled")


def _statements() -> list[str]:
    spec = DomainPackLoader(str(PACKS)).load_domain("plasticos")
    assert spec.sync is not None
    return [SyncGenerator(spec).generate_sync_query(e, []) for e in spec.sync.endpoints if not e.targetedge]


@pytest.mark.parametrize("left", [False, True], ids=["in-the-contract", "left-the-contract"])
def test_a_domain_that_left_the_contract_ranks_no_line_item(monkeypatch: pytest.MonkeyPatch, left: bool) -> None:
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(settings, "l9_env", "dev")
    for name in (*CONTRACT, "sync_declared_projection_enabled", "buyer_line_identity_enabled"):
        monkeypatch.setattr(settings, name, True)
    overrides = {"plasticos": {"SYNC_LINE_PROVENANCE_MARKER_ENABLED": False}} if left else {}
    monkeypatch.setattr(settings, "domain_setting_overrides", overrides)
    ranked = [s for s in _statements() if "$provenance_enriched" in s]
    assert bool(ranked) is not left
