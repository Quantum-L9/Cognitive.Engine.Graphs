"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, first-proof, test-only-pack, synthneutral]
owner: engine-team
status: active
--- /L9_META ---

M2-L1 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE): the r9 change to the TEST_ONLY
``synthneutral`` pack is minimal and recorded.

* A request that sends no ``w_region`` scores exactly as r8 did: ``region_fit``
  defaults to weight 0.0 and is excluded, so the compiled scoring clause is
  byte-identical to the pack without it.
* A request that sends ``w_region`` scores ``region`` (the governed, versioned
  rule output) against the request's ``region``.
* ``TEST_ONLY.json`` records the committed bytes' sha256 and an r9 note.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.scoring.assembler import ScoringAssembler

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs"
SPEC = PACKS / "synthneutral" / "spec.yaml"
MANIFEST = PACKS / "TEST_ONLY.json"
DIRECTION = "request_to_station"


def _raw() -> dict[str, Any]:
    return yaml.safe_load(SPEC.read_text(encoding="utf-8"))


def _without_r9_scoring(raw: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(raw)
    out["scoring"]["dimensions"] = [d for d in out["scoring"]["dimensions"] if d["name"] != "region_fit"]
    return out


@pytest.fixture
def scoring_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "zero_weight_dimension_excluded_enabled", True)
    monkeypatch.setattr(settings, "score_clamp_enabled", True)


@pytest.mark.usefixtures("scoring_flags")
@pytest.mark.parametrize("weights", [{}, {"w_load": 0.5}], ids=["defaults", "w_load_only"])
def test_without_w_region_the_scoring_clause_is_byte_identical_to_the_pack_without_region_fit(
    weights: dict[str, float],
) -> None:
    r9 = ScoringAssembler(DomainSpec.model_validate(_raw())).assemble_scoring_clause(DIRECTION, dict(weights))
    r8 = ScoringAssembler(DomainSpec.model_validate(_without_r9_scoring(_raw()))).assemble_scoring_clause(
        DIRECTION, dict(weights)
    )
    assert r9 == r8


@pytest.mark.usefixtures("scoring_flags")
def test_with_w_region_region_fit_scores_the_candidate_region_against_the_request() -> None:
    clause, _ = ScoringAssembler(DomainSpec.model_validate(_raw())).assemble_scoring_clause(
        DIRECTION, {"w_load": 0.5, "w_region": 0.5}
    )
    assert "candidate.region = $region" in clause, clause
    assert "(0.5 * region_fit)" in clause, clause


def test_r9_declares_only_the_score_term_the_request_field_and_the_outcome_label() -> None:
    raw = _raw()
    [region_fit] = [d for d in raw["scoring"]["dimensions"] if d["name"] == "region_fit"]
    assert (region_fit["candidateprop"], region_fit["queryprop"], region_fit["defaultweight"]) == (
        "region",
        "region",
        0.0,
    )
    assert {"name": "region", "type": "string"} in raw["queryschema"]["fields"]
    assert raw["feedbackloop"] == {"outcome_node_label": "StationOutcome"}
    [station] = [n for n in raw["ontology"]["nodes"] if n["label"] == "Station"]
    names = {p["name"] for p in station["properties"]}
    # region stays a governed, versioned field: its companion and the row version exist.
    assert {"region", "region_provenance", "sync_version"} <= names


R9_REVISION_NOTE = (
    "r9: synthneutral (lane M2-L1, CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE) adds a region_fit scorin"
    "g dimension (communitymatch of Station.region against a new optional queryschema field reg"
    "ion; bias 1.0; weightkey w_region, defaultweight 0.0, so a request without w_region compil"
    "es as in r8) and feedbackloop.outcome_node_label StationOutcome; no ontology property chan"
    "ges. The EIE cartridge counterpart must mirror whatever of this its cartridge carries; the"
    " EIE CTO owns that, CEG does not edit EIE, and the eie_cartridge sha256 above is unchanged"
    " here."
)


def test_test_only_manifest_records_the_r9_bytes() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entry = manifest["packs"]["synthneutral"]
    assert entry["ceg_spec_sha256"] == hashlib.sha256(SPEC.read_bytes()).hexdigest()
    # r16 (plasticos 1.11.1) is the newest entry; r15 (plasticos contamination ranking), r14 (ADR-115, plasticos distance
    # limit), r13 (ADR-114, plasticos line
    # specification), r12 (LANE-D, plasticos relationship mapping), r11 (ADR-113, plasticos units)
    # and r10 (M2-L3, L3-9) follow it and the r9 entry stays, byte for byte.
    assert manifest["revision_note"].startswith("r16:"), manifest["revision_note"][:40]
    assert " r15: plasticos 1.10.0 (founder decision 2026-12-24) scores" in manifest["revision_note"]
    assert " r14: plasticos 1.9.0 (ADR-115) declares the parameter group viability" in manifest["revision_note"]
    assert " r13: plasticos 1.8.0 (ADR-114) declares the specification a line accepts" in manifest["revision_note"]
    assert " r12: plasticos 1.7.0 declares the closed-load relationship mapping" in manifest["revision_note"]
    assert " r11: plasticos 1.6.1 declares units" in manifest["revision_note"]
    assert " r10: EIE counterpart of r9 published" in manifest["revision_note"]
    assert R9_REVISION_NOTE in manifest["revision_note"]
