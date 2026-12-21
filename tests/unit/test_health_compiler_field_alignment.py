"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, health, feature-flags, golden, field-mapping]
owner: engine-team
status: active
--- /L9_META ---

WP2.1 (``health_compiler_field_alignment_enabled``): health names the fields the scoring compiler reads.

* The flag is a bool, default off, documented.
* Flag off, ``health-assess`` returns what main ``a10544c`` returned, byte for byte
  (``MAIN_HEALTH_ASSESS``, taken on that commit before the flag existed).
* Flag on, the only keys that move are the ones derived from a field's ``scoring_weight``:
  the weight and its impact tier, a target's priority, order and cost estimate, and the scoring
  coverage with the readiness score, grade and priority class computed from it. Which fields are
  gate-critical, ``critical_gaps``, gate completeness and which fields are named as targets do
  not move.
* On the plasticos pack a missing ``lon`` is a scored field: the geodecay dimensions read it.

The mapping itself (zero differences from the compiler, every pack) is
``tests/unit/test_evidence_gap_field_mapping.py``.

Fixtures: the design and synthetic packs, read only. The assessed entity is built from the pack's
own node declaration, so no value here names a pack's vocabulary. plasticos is left out of the
byte pins on purpose: another open change edits that pack, and a pin would tie the two together.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import Settings, settings
from engine.health import api as health_api
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT, SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = REPO / "docs" / "FEATURE_GATES.md"
FLAG = "health_compiler_field_alignment_enabled"

# sha256 of the canonical JSON of handle_health_assess for (pack, node label), entity as built by
# _entity, produced by main a10544c. A deliberate edit to one of these packs moves its digest:
# re-pin it from a flag-off run, after confirming the other packs' digests did not move.
MAIN_HEALTH_ASSESS = {
    ("_template", "Candidate"): "955a5f4b655b0db689990a04331ee16192b0d626958b0bede8d05d31b330e8b2",
    ("freight-matching", "Carrier"): "fa0e7e467e00fce46773ba78b8975ed7ad04c8b6107d747c7f1170bb4e4e5bc0",
    ("mortgage-brokerage", "Lender"): "3021784eb2d948b81c27b421a32c13d1b9e611d1ec3231fbd4f0bfa0ce2e14bc",
    ("roofing-company", "Contractor"): "646a50b2319dd9bf62b180a2aaf79b5031a7e9fcb8b174d240894cd00a276f3c",
    ("cheese-aging", "AgingCave"): "2eb0f095082cb0c29d5c27c17ab943bf0133487ad526ff4a0258862604a88f5a",
    ("orbital-logistics", "OrbitalDepot"): "a22c8e0bdebc626fe70c38ba7176473145f7890fba892eb2e49ca368a2a075a6",
}
# The pinned assessments whose bytes the flag changes (a field weight moves on that node).
MOVED_BY_THE_FLAG = {("_template", "Candidate"), ("freight-matching", "Carrier"), ("mortgage-brokerage", "Lender")}

# EntityHealth keys that depend on a field's scoring_weight; every other key must not move.
WEIGHT_DERIVED = {
    "readiness_score",
    "grade",
    "scoring_dimension_coverage",
    "next_enrichment_priority",
    "field_health",
    "enrichment_targets",
}


def _pack_path(pack: str) -> Path:
    for candidate in (
        DESIGN_PACKS_ROOT / pack / "spec.yaml",
        DESIGN_PACKS_ROOT / f"{pack}.yaml",
        SYNTHETIC_DOMAINS_ROOT / pack / "spec.yaml",
    ):
        if candidate.is_file():
            return candidate
    msg = f"no fixture pack {pack!r}"
    raise FileNotFoundError(msg)


def _spec(pack: str) -> DomainSpec:
    return DomainSpec(**yaml.safe_load(_pack_path(pack).read_text(encoding="utf-8")))


def _all_packs() -> list[str]:
    found = []
    for root in (DESIGN_PACKS_ROOT, SYNTHETIC_DOMAINS_ROOT):
        for path in sorted(root.rglob("*.yaml")):
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "domain" in raw and "scoring" in raw:
                found.append(path.parent.name if path.name == "spec.yaml" else path.stem)
    return found


class _Loader:
    """Serves one already-parsed spec to the health handlers."""

    def __init__(self, spec: DomainSpec) -> None:
        self.spec = spec

    def load_domain(self, _domain: str) -> DomainSpec:
        return self.spec


def _entity(spec: DomainSpec, label: str, *, missing: set[str] | None = None) -> dict[str, Any]:
    """Every other declared property populated; with ``missing``, every property but those."""
    node = next(n for n in spec.ontology.nodes if n.label == label)
    if missing is not None:
        return {p.name: 1 for p in node.properties if p.name not in missing}
    return {p.name: 1 for i, p in enumerate(node.properties) if i % 2 == 0}


async def _assess(
    monkeypatch: pytest.MonkeyPatch,
    spec: DomainSpec,
    label: str,
    *,
    flag: bool,
    missing: set[str] | None = None,
) -> dict[str, Any]:
    monkeypatch.setattr(settings, FLAG, flag)
    monkeypatch.setattr(health_api, "_domain_loader", _Loader(spec))
    payload = {"entity_id": "e1", "node_label": label, "entity_data": _entity(spec, label, missing=missing)}
    return await health_api.handle_health_assess(spec.domain.id, payload)


def _digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=False, separators=(",", ":"), ensure_ascii=False, default=repr)
    return hashlib.sha256(canonical.encode()).hexdigest()


# ── The flag ──────────────────────────────────────────────────────────────────


def test_the_flag_is_a_bool_that_defaults_off_and_is_documented_once_in_a_table() -> None:
    field = Settings.model_fields[FLAG]
    assert (field.annotation, field.default) == (bool, False)
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and f"`{FLAG}`" in line
    ]
    assert len(rows) == 1
    assert f"`{FLAG.upper()}`" in rows[0]
    assert "| `False` |" in rows[0]


# ── Flag off is main ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("pack", "label"), sorted(MAIN_HEALTH_ASSESS))
async def test_flag_off_is_byte_identical_to_main(monkeypatch: pytest.MonkeyPatch, pack: str, label: str) -> None:
    response = await _assess(monkeypatch, _spec(pack), label, flag=False)
    assert _digest(response) == MAIN_HEALTH_ASSESS[(pack, label)]


@pytest.mark.parametrize(("pack", "label"), sorted(MAIN_HEALTH_ASSESS))
async def test_flag_on_changes_the_bytes_only_where_a_field_weight_moves(
    monkeypatch: pytest.MonkeyPatch, pack: str, label: str
) -> None:
    response = await _assess(monkeypatch, _spec(pack), label, flag=True)
    assert (_digest(response) != MAIN_HEALTH_ASSESS[(pack, label)]) == ((pack, label) in MOVED_BY_THE_FLAG)


# ── Flag on moves only what a field's scoring weight feeds ────────────────────


@pytest.mark.parametrize("pack", _all_packs())
async def test_the_flag_moves_only_what_derives_from_a_field_scoring_weight(
    monkeypatch: pytest.MonkeyPatch, pack: str
) -> None:
    spec = _spec(pack)
    for node in spec.ontology.nodes:
        off = await _assess(monkeypatch, spec, node.label, flag=False)
        on = await _assess(monkeypatch, spec, node.label, flag=True)
        assert {k: v for k, v in on.items() if k != "entity_health"} == {
            k: v for k, v in off.items() if k != "entity_health"
        }
        health_off, health_on = off["entity_health"], on["entity_health"]
        assert {k: v for k, v in health_on.items() if k not in WEIGHT_DERIVED} == {
            k: v for k, v in health_off.items() if k not in WEIGHT_DERIVED
        }, node.label
        # Explicitly: nothing about the gates moves.
        for key in ("critical_gaps", "gate_completeness", "recommended_actions"):
            assert health_on[key] == health_off[key], (node.label, key)

        def strip(field: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in field.items() if k not in ("scoring_weight", "impact_tier")}

        assert [strip(f) for f in health_on["field_health"]] == [strip(f) for f in health_off["field_health"]]

        # The same fields are named as targets, with the same gate-critical flag and unlocks.
        def named(targets: list[dict[str, Any]]) -> dict[str, tuple[bool, list[str]]]:
            return {t["field_name"]: (t["is_gate_critical"], t["unlocks_rules"]) for t in targets}

        assert named(health_on["enrichment_targets"]) == named(health_off["enrichment_targets"]), node.label


# ── plasticos: the longitude a geo-distance dimension reads ───────────────────


async def test_on_plasticos_a_missing_longitude_is_a_scored_field(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec("plasticos")
    # The weight health credits a geodecay property: the last dimension reading it (never summed).
    geo = [d for d in spec.scoring.dimensions if d.candidateprop == "lat" and d.candidateprop_lon == "lon"]
    assert geo, "the pack no longer declares a lat/lon geodecay dimension"
    weight = geo[-1].defaultweight
    assert weight > 0

    for label in ("Facility", "SupplyOpportunity"):  # the pack's two candidate labels
        off = (await _assess(monkeypatch, spec, label, flag=False, missing={"lon"}))["entity_health"]
        on = (await _assess(monkeypatch, spec, label, flag=True, missing={"lon"}))["entity_health"]

        def lon(health: dict[str, Any]) -> dict[str, Any]:
            return next(f for f in health["field_health"] if f["field_name"] == "lon")

        def lat(health: dict[str, Any]) -> dict[str, Any]:
            return next(f for f in health["field_health"] if f["field_name"] == "lat")

        # Off: only latitude carries the dimension's weight; the missing longitude ranks at the floor.
        assert (lat(off)["scoring_weight"], lon(off)["scoring_weight"]) == (weight, 0.0)
        assert [(t["field_name"], t["priority_score"], t["estimated_tokens"]) for t in off["enrichment_targets"]] == [
            ("lon", pytest.approx(10.0), 400)
        ]
        assert off["scoring_dimension_coverage"] == pytest.approx(1.0)
        # On: longitude carries it too, so the same gap ranks by the weight and costs coverage.
        assert (lat(on)["scoring_weight"], lon(on)["scoring_weight"]) == (weight, weight)
        assert [(t["field_name"], t["priority_score"], t["estimated_tokens"]) for t in on["enrichment_targets"]] == [
            ("lon", pytest.approx(10.0 + weight * 50), int(400 * (1.0 + weight * 2)))
        ]
        scored = sum(f["scoring_weight"] for f in on["field_health"])
        assert on["scoring_dimension_coverage"] == pytest.approx((scored - weight) / scored)
        assert on["readiness_score"] < off["readiness_score"]
        # It is not a gate field under either rule.
        assert off["critical_gaps"] == on["critical_gaps"] == []
        assert lon(on)["is_gate_critical"] is False
