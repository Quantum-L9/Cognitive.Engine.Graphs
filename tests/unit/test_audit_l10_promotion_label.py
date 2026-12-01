"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, two-writer, extensions, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit finding (l-audit, PR #616): D22 promotion must keep the enriched label.

Decision D22 (docs/campaigns/last-mile-11-30-26/DECISIONS.md): "automatic
flag-gated promotion when a reviewed pack declares the key, captured values
keep the enriched label". A captured value carries its label in
``xenr_<p>_provenance = "enriched"`` (contract A2 (b)). When a reviewed pack
declares ``p`` WITHOUT a ``p_provenance`` companion, the promotion clause
copies the value into ``p`` and REMOVEs ``xenr_<p>_provenance`` without
writing any other label, so the promoted value is left with no enriched
label at all (engine/sync/generator.py ``_promotion_clauses``).

The assertion is deliberately storage-neutral: after promotion SOME enriched
label for ``p`` must survive, either a ``p_provenance`` set to the enriched
value or the captured ``xenr_<p>_provenance`` left in place.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.settings import settings

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"


@pytest.fixture
def capture(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(
        settings,
        "sync_writer_node_provenance",
        {"odoo-plasticos-sync": "observed", "enrichment-engine": "enriched"},
    )
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)
    monkeypatch.setattr(settings, "sync_extension_promotion_enabled", True)


def _pack_declaring_ungoverned(tmp_path: Path, name: str) -> Any:
    from engine.config.loader import DomainPackLoader

    source = (PACKS / "twowriter" / "spec.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(source)
    site = next(node for node in data["ontology"]["nodes"] if node["label"] == "Site")
    site["properties"].append({"name": name, "type": "string"})  # declared, no companion
    target = tmp_path / "twowriter"
    target.mkdir()
    (target / "spec.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return DomainPackLoader(config_path=str(tmp_path)).load_domain("twowriter")


def test_promotion_of_an_ungoverned_declared_key_keeps_an_enriched_label(tmp_path: Path, capture: None) -> None:
    from engine.sync.generator import SyncGenerator

    spec = _pack_declaring_ungoverned(tmp_path, "grade")
    cypher = SyncGenerator(spec).generate_sync_query(spec.sync.endpoints[0], [])

    assert "n.xenr_grade" in cypher, "precondition: grade is promoted from its capture"
    sets_enriched_label = re.search(r"n\.grade_provenance\s*=\s*CASE[^|]*\$provenance_enriched", cypher) is not None
    removes_captured_label = re.search(r"REMOVE[^\n]*n\.xenr_grade_provenance", cypher) is not None
    assert sets_enriched_label or not removes_captured_label, (
        "D22 violated: promotion of grade drops xenr_grade_provenance and writes no enriched label for grade"
    )
