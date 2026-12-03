"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, consumer-contract, feature-flags, ag-04r]
owner: engine-team
status: active
--- /L9_META ---

AG-04R: the consumer-field repair flags (R5) and their effect on
``_attach_match_consumer_fields`` without a graph. Real-Neo4j witnesses live in
``tests/integration/action_graph/test_ag04r_consumer_repair_real_graph.py``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import Settings, settings

pytestmark = pytest.mark.unit

FLAGS = (
    "match_consumer_knownness_missing_evidence_enabled",
    "match_consumer_weighted_contribution_enabled",
    "match_consumer_evidence_refs_enabled",
    "match_gate_exclusion_diagnostics_enabled",
)
REPO = Path(__file__).resolve().parents[2]
FEATURE_GATES = Path(__file__).resolve().parents[2] / "docs" / "FEATURE_GATES.md"


@pytest.mark.parametrize("name", FLAGS)
def test_r5_flag_is_a_bool_that_defaults_off(name: str) -> None:
    field = Settings.model_fields[name]
    assert field.annotation is bool
    assert field.default is False


@pytest.mark.parametrize("name", FLAGS)
def test_r5_flag_is_documented_in_feature_gates(name: str) -> None:
    text = FEATURE_GATES.read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if f"`{name}`" in line]
    assert len(rows) == 1, name
    assert f"`{name.upper()}`" in rows[0]
    assert "| `False` |" in rows[0]


def _rows() -> list[dict[str, Any]]:
    return [
        {
            "candidate": {"action_id": "known"},
            "score": 0.3,
            "dimension_scores": {"utility": 0.6, "fit": 0.0},
            "dimension_known": {"utility": True, "fit": True},
            "absent_sources": [],
        },
        {
            "candidate": {"action_id": "unknown-fit"},
            "score": 0.2,
            "dimension_scores": {"utility": 0.4, "fit": 0.0},
            "dimension_known": {"utility": True, "fit": False},
            "absent_sources": [],
        },
    ]


def _attach(rows: list[dict[str, Any]], weights: dict[str, float]) -> list[dict[str, Any]]:
    from engine.handlers import _attach_match_consumer_fields

    spec: Any = type(
        "Spec", (), {"ontology": type("O", (), {"nodes": []})(), "queryschema": type("Q", (), {"fields": []})()}
    )()
    _attach_match_consumer_fields(
        rows,
        id_property="action_id",
        active_dimensions=["utility", "fit"],
        normalized=False,
        domain_spec=spec,
        query={},
        candidate_label="Action",
        effective_weights=weights,
    )
    return rows


def _contributions(row: dict[str, Any]) -> list[tuple[str, float]]:
    return [(c["feature_id"], c["contribution"]) for c in row["feature_contributions"]]


WEIGHTS = {"utility": 0.5, "fit": 0.5}


def test_flags_off_keep_the_previous_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FLAGS:
        monkeypatch.setattr(settings, name, False)
    known, unknown = _attach(_rows(), WEIGHTS)
    assert _contributions(known) == [("utility", 0.6), ("fit", 0.0)]
    assert _contributions(unknown) == [("utility", 0.4), ("fit", 0.0)]  # GAP-1 characterization
    assert unknown["missing_evidence"] == []


def test_gap_1_flag_lists_an_unknown_dimension_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[0], True)
    monkeypatch.setattr(settings, FLAGS[1], False)
    known, unknown = _attach(_rows(), WEIGHTS)
    assert _contributions(known) == [("utility", 0.6), ("fit", 0.0)]  # a known zero stays evidence
    assert known["missing_evidence"] == []
    assert _contributions(unknown) == [("utility", 0.4)]
    assert unknown["missing_evidence"] == ["fit"]


def test_gap_5_flag_weights_each_contribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[0], False)
    monkeypatch.setattr(settings, FLAGS[1], True)
    rows = _rows()
    raw = copy.deepcopy([row["dimension_scores"] for row in rows])
    known, unknown = _attach(rows, WEIGHTS)
    assert _contributions(known) == [("utility", pytest.approx(0.3)), ("fit", 0.0)]
    assert sum(c for _, c in _contributions(known)) == pytest.approx(known["score"])
    assert raw == [known["dimension_scores"], unknown["dimension_scores"]]  # raw values untouched


def test_gap_5_a_dimension_without_an_effective_weight_contributes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, FLAGS[1], True)
    (known, _unknown) = _attach(_rows(), {"utility": 0.5})
    assert _contributions(known) == [("utility", pytest.approx(0.3)), ("fit", 0.0)]


# ── GAP-2: the catalog field is optional and existing packs admit unchanged ────

PACKS = sorted(REPO.glob("tests/fixtures/**/spec.yaml"))  # every committed domain pack


def test_r8_feature_catalog_evidence_ref_property_defaults_to_none() -> None:
    from engine.config.schema import FeatureCatalogEntry

    entry = FeatureCatalogEntry(feature_id="f", owner="ceg")
    assert entry.evidence_ref_property is None
    assert FeatureCatalogEntry(
        feature_id="f", owner="ceg", evidence_ref_property="evidence_ref"
    ).evidence_ref_property == ("evidence_ref")
    with pytest.raises(ValueError, match="evidence_ref_property"):
        FeatureCatalogEntry(feature_id="f", owner="ceg", evidence_ref_property="not a property")


@pytest.mark.parametrize("path", PACKS, ids=lambda p: str(p.relative_to(REPO)))
def test_r8_existing_packs_admit_unchanged(path: Path) -> None:
    """Every shipped pack that parsed before still parses, with no evidence property declared."""
    import yaml

    from engine.config.schema import DomainSpec

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "domain" not in raw:
        pytest.fail(f"{path} is not a domain pack")  # the glob names packs only
    spec = DomainSpec(**raw)
    assert [entry.evidence_ref_property for entry in spec.feature_catalog or []] == [None] * len(
        spec.feature_catalog or []
    )


def _catalog_spec(evidence_required: bool = True) -> Any:
    from engine.config.schema import FeatureCatalogEntry

    entry = FeatureCatalogEntry(
        feature_id="utility",
        owner="ceg",
        scoring_dimension="utility",
        evidence_required=evidence_required,
        evidence_ref_property="evidence_ref",
    )
    return type(
        "Spec",
        (),
        {
            "ontology": type("O", (), {"nodes": []})(),
            "queryschema": type("Q", (), {"fields": []})(),
            "feature_catalog": [entry],
        },
    )()


def _attach_with(spec: Any, refs: Any) -> dict[str, Any]:
    from engine.handlers import _attach_match_consumer_fields

    row: dict[str, Any] = {
        "candidate": {"action_id": "a", "evidence_ref": refs},
        "score": 0.4,
        "dimension_scores": {"utility": 0.4},
        "dimension_known": {"utility": True},
        "absent_sources": [],
    }
    _attach_match_consumer_fields(
        [row],
        id_property="action_id",
        active_dimensions=["utility"],
        normalized=False,
        domain_spec=spec,
        query={},
        candidate_label="Action",
        effective_weights={"utility": 1.0},
    )
    return row


@pytest.mark.parametrize(
    ("refs", "emitted", "missing"),
    [
        ("evidence:ev-1", ["evidence:ev-1"], []),
        (["evidence:ev-1", "evidence:ev-2", "evidence:ev-1"], ["evidence:ev-1", "evidence:ev-2"], []),
        ("ev-1", [], ["utility"]),
        (["evidence:ev-1", "bare"], [], ["utility"]),
        (None, [], ["utility"]),
        ([], [], ["utility"]),
        (7, [], ["utility"]),
    ],
    ids=["one", "list-dedup", "bare", "one-invalid-in-list", "missing", "empty-list", "non-string"],
)
def test_gap_2_flag_emits_only_valid_references(
    monkeypatch: pytest.MonkeyPatch, refs: Any, emitted: list[str], missing: list[str]
) -> None:
    monkeypatch.setattr(settings, "match_consumer_evidence_refs_enabled", True)
    row = _attach_with(_catalog_spec(), refs)
    assert row["feature_contributions"][0]["evidence_refs"] == emitted
    assert row["missing_evidence"] == missing


def test_gap_2_an_optional_feature_without_a_reference_is_not_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_consumer_evidence_refs_enabled", True)
    row = _attach_with(_catalog_spec(evidence_required=False), None)
    assert row["feature_contributions"][0]["evidence_refs"] == []
    assert row["missing_evidence"] == []


def test_gap_2_flag_off_keeps_empty_references(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_consumer_evidence_refs_enabled", False)
    row = _attach_with(_catalog_spec(), "evidence:ev-1")
    assert row["feature_contributions"][0]["evidence_refs"] == []
    assert row["missing_evidence"] == []


@pytest.mark.parametrize(
    ("terms", "total", "score", "expected"),
    [
        ([0.3, 0.1], 0.4, 0.4, [0.3, 0.1]),  # nothing adjusted the score: terms untouched
        ([0.3, 0.1], 0.4, 0.2, [0.15, 0.05]),  # a 0.5 penalty: same factor on every term
        ([0.8, 0.6], 1.4, 1.0, [0.8 / 1.4, 0.6 / 1.4]),  # the composite clamp at 1.0
        ([0.0, 0.0], 0.0, 0.0, [0.0, 0.0]),  # zero score, zero terms: already agree
        ([0.0, 0.0], 0.0, 1.0, [0.5, 0.5]),  # normalization promoted a lone zero score
    ],
    ids=["unchanged", "penalty", "clamp", "zero", "zero-promoted"],
)
def test_gap_5_contributions_reconcile_to_the_returned_score(
    terms: list[float], total: float, score: float, expected: list[float]
) -> None:
    from engine.handlers import _reconcile_weighted_contributions

    contributions = [{"feature_id": f"d{i}", "contribution": t, "evidence_refs": []} for i, t in enumerate(terms)]
    _reconcile_weighted_contributions(contributions, score, total)
    assert [c["contribution"] for c in contributions] == [pytest.approx(e) for e in expected]
    assert sum(c["contribution"] for c in contributions) == pytest.approx(score)


def test_gap_5_an_unknown_dimension_share_is_never_moved_onto_known_features(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review (CodeRabbit): an unknown dimension with a substituted value keeps its own share unattributed."""
    monkeypatch.setattr(settings, FLAGS[0], True)
    monkeypatch.setattr(settings, FLAGS[1], True)
    row = {
        "candidate": {"action_id": "a"},
        "score": 0.5,  # 0.5 * 0.6 + 0.5 * 0.4, the unknown fit substituted at 0.4; no score-level adjustment
        "dimension_scores": {"utility": 0.6, "fit": 0.4},
        "dimension_known": {"utility": True, "fit": False},
        "absent_sources": [],
    }
    (row,) = _attach([row], WEIGHTS)
    assert _contributions(row) == [("utility", pytest.approx(0.3))]  # weight x value, not rescaled to 0.5
    assert row["missing_evidence"] == ["fit"]


def test_r3_the_exclusion_diagnostic_is_bounded_by_a_small_default() -> None:
    field = Settings.model_fields["match_gate_exclusion_diagnostics_limit"]
    assert field.default == 20
    with pytest.raises(ValueError, match="match_gate_exclusion_diagnostics_limit"):
        Settings(match_gate_exclusion_diagnostics_limit=0)
    with pytest.raises(ValueError, match="match_gate_exclusion_diagnostics_limit"):
        Settings(match_gate_exclusion_diagnostics_limit=1001)
    text = FEATURE_GATES.read_text(encoding="utf-8")
    assert "`MATCH_GATE_EXCLUSION_DIAGNOSTICS_LIMIT`" in text


def test_gap_3_failed_gate_evidence_comes_from_a_catalog_feature_named_like_the_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.config.schema import FeatureCatalogEntry
    from engine.handlers import _gate_evidence_refs

    spec: Any = type(
        "Spec",
        (),
        {
            "feature_catalog": [
                FeatureCatalogEntry(feature_id="available", owner="ceg", evidence_ref_property="availability_ref")
            ]
        },
    )()
    node = {"availability_ref": "evidence:stock-feed-1"}
    monkeypatch.setattr(settings, "match_consumer_evidence_refs_enabled", False)
    assert _gate_evidence_refs(spec, "available", node) == []
    monkeypatch.setattr(settings, "match_consumer_evidence_refs_enabled", True)
    assert _gate_evidence_refs(spec, "available", node) == ["evidence:stock-feed-1"]
    assert _gate_evidence_refs(spec, "correct_target", node) == []
    assert _gate_evidence_refs(spec, "available", {"availability_ref": "stock feed"}) == []
