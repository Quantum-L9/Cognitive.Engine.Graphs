"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, m2b, conflict-carrier, sync, two-writer, consumer-contract]
owner: engine-team
status: active
--- /L9_META ---

M2-L5B (CEG-M2B-EVIDENCE-INTEGRITY, census row M2-P04 gap 2): conflict carrier v1, CEG side.

Contract v1 (CEG v0 + EIE's three amendments): the CEG side is accepted and the CEG implementation
is verified; joint CEG/EIE admission is pending authoritative confirmation (operator D10 = B). An
enriched node row may carry, for a
provenance-governed field ``F``, ``F_state`` (``known`` | ``conflicting`` | ``unknown``) and, with
``conflicting`` only, ``F_conflict`` (2..8 candidates, each a scalar value of at most 256
characters, a source and a confidence in [0, 1], plus an optional ``evidence_ref``).

Unit level: the two flags, start-up, admission refusals (L5B-5), the write shape, the flag-off byte
identity (L5B-6) and the match-row lowering. The real-graph behaviour is
``tests/integration/m2_conflict/test_conflict_real_graph.py``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from engine.config.loader import DomainPackLoader
from engine.config.schema import ComplianceSpec, PIISpec
from engine.config.settings import WRITER_SCOPED_LINE_DELETE_REQUIRES, Settings, settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import writer_admission
from engine.sync.writer_context import writer_node

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "tests" / "fixtures" / "test_only_packs"
STORE, PROJECT = "sync_conflict_marker_enabled", "match_consumer_conflicting_evidence_enabled"
FLAGS = (STORE, PROJECT)

# sha256 of what main (90a4ba5c) generates and admits for the inputs below, computed from that tree
# before this lane changed any engine file.
MAIN_DIGESTS = {
    "writer_scoped_sync": "7b9a4c18544f200faebe3f2ef8de529ce3d82ddd79cea030d4615ce5c833c473",
    "marker_row_projection": "9b16d2f028a87b526284f0ab6a6e67a752b6d140c941ec72fed26df392b58fa9",
    "marker_row_admission": "695578323bd033ac98289ccff9691eb6125ca3a530c647411957f58d09c22ebf",
    "writer_scoped_sync[capture]": "d8ea9b8cb3c03678f11cb70cd8d5ee8c5a060889811344806006a790f904c39c",
    "marker_row_projection[capture]": "5f5a7450e8e9eefcb4e5f0fef34b7009e6e089fe697bffc2960e8e12fb3f6d9b",
    "marker_row_admission[capture]": "95652c039de1d5bcfd06c77076eb2d5d3ab08f88148bb3bc18cf62491164d02f",
}

CANDIDATES = [
    {"value": 300, "source": "observation", "confidence": 0.9},
    {"value": 800, "source": "claim", "confidence": 0.6},
]
MARKER_ROW: dict[str, Any] = {
    "station_id": "s",
    "sync_version": 2,
    "line_provenance": "enriched",
    "max_load": 800.0,
    "max_load_provenance": "enriched",
    "max_load_state": "conflicting",
    "max_load_conflict": {"candidates": CANDIDATES, "evidence_ref": "ev-1"},
    "region_state": "unknown",
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spec() -> Any:
    return DomainPackLoader(config_path=str(PACKS)).load_domain("synthneutral")


def _two_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {"odoo": "observed", "eie": "enriched"})


def _digests(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The same inputs main's digests were computed from."""
    spec = _spec()
    _two_writer(monkeypatch)
    endpoint = spec.sync.endpoints[0]
    out: dict[str, str] = {}
    for capture in (False, True):
        monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", capture)
        generator = SyncGenerator(spec)
        suffix = "[capture]" if capture else ""
        out[f"writer_scoped_sync{suffix}"] = _digest(generator.generate_sync_query(endpoint, []))
        with writer_node("eie"):
            rows, dropped = generator.project_batch(endpoint, [MARKER_ROW])
            admission = writer_admission(spec, endpoint, [MARKER_ROW])
        out[f"marker_row_projection{suffix}"] = _digest(json.dumps([rows, dropped], sort_keys=True, default=str))
        out[f"marker_row_admission{suffix}"] = _digest(
            json.dumps([[r.reason for r in admission.refusals], admission.admitted], sort_keys=True, default=str)
        )
    return out


# ── flags, start-up, byte identity (L5B-6) ──────────────────────────────────────


@pytest.mark.parametrize("name", FLAGS)
def test_each_lane_flag_is_a_bool_that_defaults_off_and_is_documented(name: str) -> None:
    field = Settings.model_fields[name]
    assert (field.annotation, field.default) == (bool, False)
    assert name in (ROOT / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")


def test_the_store_flag_without_the_two_writer_contract_refuses_start_up() -> None:
    with pytest.raises(ValidationError, match="sync_conflict_marker_enabled requires sync_provenance_precedence"):
        Settings(sync_conflict_marker_enabled=True, sync_provenance_precedence_enabled=False)
    with pytest.raises(ValidationError, match="sync_conflict_marker_enabled requires sync_writer_scoped_line_delete"):
        Settings(sync_conflict_marker_enabled=True, sync_provenance_precedence_enabled=True)
    on = dict.fromkeys(WRITER_SCOPED_LINE_DELETE_REQUIRES, True)
    live = Settings(sync_conflict_marker_enabled=True, sync_writer_scoped_line_delete_enabled=True, **on)
    assert live.sync_conflict_marker_enabled


def test_the_projection_flag_without_the_consumer_contract_refuses_start_up() -> None:
    with pytest.raises(ValidationError, match="match_consumer_conflicting_evidence_enabled requires"):
        Settings(match_consumer_conflicting_evidence_enabled=True, match_consumer_contract_enabled=False)
    live = Settings(match_consumer_conflicting_evidence_enabled=True, match_consumer_contract_enabled=True)
    assert live.match_consumer_conflicting_evidence_enabled


def test_with_both_flags_off_every_touched_statement_projection_and_admission_is_mains(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in FLAGS:
        monkeypatch.setattr(settings, name, False)
    assert _digests(monkeypatch) == MAIN_DIGESTS


def test_the_store_flag_changes_exactly_what_it_governs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The byte-identity pin is not a tautology: the store flag moves the sync statement and projection.

    Admission moves only under extension capture, where main captured (and refused) the marker keys as
    ``xenr_`` extensions. Without capture main already admitted the well-formed marker row whole and so
    does the flag; the refusal tests below prove the admission is live.
    """
    monkeypatch.setattr(settings, STORE, True)
    moved = _digests(monkeypatch)
    assert {key for key in MAIN_DIGESTS if moved[key] != MAIN_DIGESTS[key]} == set(MAIN_DIGESTS) - {
        "marker_row_admission"
    }
    monkeypatch.setattr(settings, STORE, False)
    monkeypatch.setattr(settings, PROJECT, True)
    assert _digests(monkeypatch) == MAIN_DIGESTS  # the projection flag never touches sync


# ── admission (L5B-5: every refusal code) ───────────────────────────────────────


def _admit(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], *, node: str = "eie", spec: Any = None) -> list[str]:
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, True)
    spec = spec if spec is not None else _spec()
    base = {"station_id": "s", "sync_version": 2, "line_provenance": "enriched" if node == "eie" else "observed"}
    with writer_node(node):
        admission = writer_admission(spec, spec.sync.endpoints[0], [{**base, **row}])
    return [refusal.reason for refusal in admission.refusals]


def _conflict(*candidates: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"candidates": list(candidates) if candidates else CANDIDATES, **extra}


def _candidate(value: Any = 1, source: str = "inference", confidence: Any = 0.5, **extra: Any) -> dict[str, Any]:
    return {"value": value, "source": source, "confidence": confidence, **extra}


@pytest.mark.parametrize(
    "row",
    [
        {"max_load_state": "conflicting", "max_load_conflict": _conflict()},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(evidence_ref=None)},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(*[_candidate(i) for i in range(8)])},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate("x" * 256), _candidate(True))},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(0.0, confidence=0), _candidate())},
        {"max_load_state": "unknown"},
        {"max_load_state": "known"},
        {"max_load_state": None},
        {"max_load_state": "known", "max_load_conflict": None},
        {"region_state": "unknown", "band_state": "conflicting", "band_conflict": _conflict()},
    ],
)
def test_a_well_formed_marker_on_a_governed_field_is_admitted(
    monkeypatch: pytest.MonkeyPatch, row: dict[str, Any]
) -> None:
    assert _admit(monkeypatch, row) == []


@pytest.mark.parametrize(
    "row",
    [
        {"station_id_state": "unknown"},  # the id is never governed
        {"nosuch_state": "unknown"},  # undeclared base field
        {"sync_version_state": "unknown"},  # declared, but has no provenance companion
        {"max_load_provenance_state": "unknown"},  # a companion is not a governed field
        {"nosuch_conflict": _conflict()},
    ],
)
def test_a_marker_on_a_field_that_is_not_provenance_governed_is_refused(
    monkeypatch: pytest.MonkeyPatch, row: dict[str, Any]
) -> None:
    assert _admit(monkeypatch, row) == ["conflict_marker_field_not_governed"]


@pytest.mark.parametrize(
    "row",
    [
        {"max_load_state": "maybe"},
        {"max_load_state": 7},
        {"max_load_state": "Conflicting"},
        {"max_load_state": "conflicting"},  # conflicting without F_conflict
        {"max_load_conflict": _conflict()},  # F_conflict without conflicting (absent means known)
        {"max_load_state": "known", "max_load_conflict": _conflict()},
        {"max_load_state": "unknown", "max_load_conflict": _conflict()},
        {"max_load_state": "conflicting", "max_load_conflict": "300|800"},
        {"max_load_state": "conflicting", "max_load_conflict": {"candidates": CANDIDATES, "extra": 1}},
        {"max_load_state": "conflicting", "max_load_conflict": {"evidence_ref": "ev"}},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate())},  # 1 candidate
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(*[_candidate(i) for i in range(9)])},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate("x" * 257), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(None), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate({"v": 1}), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate([1, 2]), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(source="rumor"), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(confidence=1.5), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(confidence=-0.1), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(confidence=True), _candidate())},
        {
            "max_load_state": "conflicting",
            "max_load_conflict": _conflict(_candidate(confidence=float("nan")), _candidate()),
        },
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(confidence="0.5"), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(extra=1), _candidate())},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(_candidate(), "not-a-map")},
        {"max_load_state": "conflicting", "max_load_conflict": _conflict(evidence_ref=7)},
    ],
)
def test_a_malformed_marker_is_refused_invalid(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any]) -> None:
    assert _admit(monkeypatch, row) == ["conflict_marker_invalid"]


def test_a_marker_on_an_observed_row_is_refused_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract v1 names the enriched writer only; the system of record never sends a marker."""
    assert _admit(monkeypatch, {"max_load_state": "unknown"}, node="odoo") == ["conflict_marker_invalid"]


@pytest.mark.parametrize(
    "marker", [{"band_state": "unknown"}, {"band_state": "conflicting", "band_conflict": _conflict()}]
)
def test_a_marker_on_a_declared_pii_field_is_refused(monkeypatch: pytest.MonkeyPatch, marker: dict[str, Any]) -> None:
    spec = _spec()
    spec = spec.model_copy(update={"compliance": ComplianceSpec(pii=PIISpec(fields=["Band"]))})
    assert _admit(monkeypatch, marker, spec=spec) == ["conflict_marker_pii_field"]
    assert _admit(monkeypatch, {"max_load_state": "unknown"}, spec=spec) == []  # only the PII field is refused


def test_with_the_store_flag_off_a_marker_key_is_left_to_mains_admission(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, False)
    spec = _spec()
    with writer_node("eie"):
        admission = writer_admission(spec, spec.sync.endpoints[0], [{**MARKER_ROW, "nosuch_state": "maybe"}])
    assert admission.refusals == []


# ── write shape ─────────────────────────────────────────────────────────────────


def _project(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], *, capture: bool = False) -> tuple[Any, Any]:
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, True)
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", capture)
    spec = _spec()
    return SyncGenerator(spec).project_batch(spec.sync.endpoints[0], [row])


def test_an_enriched_row_projects_one_marker_entry_per_governed_field(monkeypatch: pytest.MonkeyPatch) -> None:
    [projected], dropped = _project(monkeypatch, MARKER_ROW)
    assert dropped == {}  # a marker key is a contract key, never an undeclared drop
    assert "max_load_state" not in projected["node"]
    assert "max_load_conflict" not in projected["node"]
    marker = projected["marker"]
    assert set(marker) == {
        f"{name}_{part}"
        for name in ("band", "max_load", "postal_code", "region", "title")
        for part in ("state", "conflict")
    }
    assert marker["max_load_state"] == "conflicting"
    assert json.loads(marker["max_load_conflict"]) == {"candidates": CANDIDATES, "evidence_ref": "ev-1"}
    assert (marker["region_state"], marker["region_conflict"]) == ("unknown", None)
    # absent (and so known) fields reset: a null state and conflict are what a strictly newer row writes
    assert (marker["title_state"], marker["title_conflict"]) == (None, None)


def test_an_explicit_known_state_projects_as_the_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    [projected], _ = _project(monkeypatch, {**MARKER_ROW, "max_load_state": "known", "max_load_conflict": None})
    assert (projected["marker"]["max_load_state"], projected["marker"]["max_load_conflict"]) == (None, None)


def test_an_observed_row_projects_no_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    row = {"station_id": "s", "sync_version": 2, "line_provenance": "observed", "max_load": 1.0}
    row["max_load_provenance"] = "observed"
    [projected], _ = _project(monkeypatch, row)
    assert projected["marker"] == {}


def test_under_extension_capture_a_marker_key_is_never_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    [projected], dropped = _project(monkeypatch, MARKER_ROW, capture=True)
    assert dropped == {}
    assert not any("state" in key or "conflict" in key for key in projected["ext"]), projected["ext"]


def test_the_sync_statement_writes_the_marker_only_for_a_strictly_newer_enriched_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, True)
    spec = _spec()
    cypher = SyncGenerator(spec).generate_sync_query(spec.sync.endpoints[0], [])
    applies = (
        "row.line_provenance = $provenance_enriched AND "
        "(stored_version IS NULL OR row.node.sync_version > stored_version)"
    )
    for name in ("band", "max_load", "postal_code", "region", "title"):
        for part in ("state", "conflict"):
            key = f"{name}_{part}"
            assert f"n.{key} = CASE WHEN {applies} THEN row.marker.{key} ELSE n.{key} END" in cypher, key
    assert "station_id_state" not in cypher
    assert "sync_version_state" not in cypher


# ── match-row lowering ──────────────────────────────────────────────────────────


def _rows() -> list[dict[str, Any]]:
    conflict = json.dumps({"candidates": CANDIDATES, "evidence_ref": "ev-1"}, sort_keys=True)
    return [
        {
            "candidate": {
                "station_id": "a",
                "max_load": 300.0,
                "max_load_state": "conflicting",
                "max_load_conflict": conflict,
            },
            "feature_contributions": [{"feature_id": "load_headroom", "contribution": 0.4, "evidence_refs": []}],
            "missing_evidence": [],
        },
        {
            "candidate": {"station_id": "b", "max_load": 300.0, "region_state": "unknown"},
            "feature_contributions": [{"feature_id": "load_headroom", "contribution": 0.4, "evidence_refs": []}],
            "missing_evidence": ["region_fit"],
        },
        {"candidate": {"station_id": "c", "max_load": 300.0}, "feature_contributions": [], "missing_evidence": []},
    ]


def test_the_match_row_lists_conflicting_and_unknown_fields_and_marks_contested_contributions() -> None:
    from engine.handlers import _attach_conflicting_evidence

    rows = _rows()
    _attach_conflicting_evidence(rows, _spec(), "Station")
    contested, unknown, plain = rows
    assert contested["conflicting_evidence"] == [
        {"field": "max_load", "state": "conflicting", "candidates": CANDIDATES, "evidence_ref": "ev-1"}
    ]
    assert contested["feature_contributions"] == [
        {"feature_id": "load_headroom", "contribution": 0.4, "evidence_refs": [], "contested": True}
    ]
    assert contested["missing_evidence"] == []
    assert unknown["conflicting_evidence"] == []
    assert unknown["feature_contributions"][0]["contested"] is False
    assert unknown["missing_evidence"] == ["region_fit", {"field": "region", "reason": "unknown_by_source"}]
    assert (plain["conflicting_evidence"], plain["missing_evidence"]) == ([], [])


def test_the_lowering_never_touches_candidate_score_or_rank() -> None:
    from engine.handlers import _attach_conflicting_evidence

    rows = [{**row, "score": 0.4, "rank": index + 1} for index, row in enumerate(_rows())]
    before = json.dumps([{k: row[k] for k in ("candidate", "score", "rank")} for row in rows], sort_keys=True)
    _attach_conflicting_evidence(rows, _spec(), "Station")
    after = json.dumps([{k: row[k] for k in ("candidate", "score", "rank")} for row in rows], sort_keys=True)
    assert after == before


def test_an_unreadable_stored_conflict_is_reported_not_guessed() -> None:
    """A stored conflict that is not the JSON the sync wrote stays explicit (L9-UNKNOWN-001): no candidates invented."""
    from engine.handlers import _attach_conflicting_evidence

    rows = [
        {
            "candidate": {"station_id": "a", "max_load_state": "conflicting", "max_load_conflict": "{not json"},
            "feature_contributions": [],
            "missing_evidence": [],
        }
    ]
    _attach_conflicting_evidence(rows, _spec(), "Station")
    assert rows[0]["conflicting_evidence"] == [
        {"field": "max_load", "state": "conflicting", "candidates": None, "evidence_ref": None}
    ]


# ── review of #664 (Codex P2 x3) ────────────────────────────────────────────────


def _with_station_properties(spec: Any, *props: Any) -> Any:
    """``spec`` with extra properties declared on Station (a copy; the committed pack is untouched)."""
    nodes = [
        node.model_copy(update={"properties": [*node.properties, *props]}) if node.label == "Station" else node
        for node in spec.ontology.nodes
    ]
    return spec.model_copy(update={"ontology": spec.ontology.model_copy(update={"nodes": nodes})})


def _with_dimensions(spec: Any, *dims: Any) -> Any:
    scoring = spec.scoring.model_copy(update={"dimensions": [*spec.scoring.dimensions, *dims]})
    return spec.model_copy(update={"scoring": scoring})


def test_a_pack_declared_state_property_keeps_its_meaning_on_both_sides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review of #664: a pack-owned ``F_state`` is neither admitted as a marker nor read back as one."""
    from engine.config.schema import PropertySpec
    from engine.handlers import _attach_conflicting_evidence
    from engine.sync.row_contract import SyncRowContract

    spec = _with_station_properties(_spec(), PropertySpec(name="max_load_state", type="string"))
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, True)
    assert "max_load" not in SyncRowContract.from_spec(spec, spec.sync.endpoints[0]).marked
    rows = [
        {
            "candidate": {"station_id": "a", "max_load": 300.0, "max_load_state": "unknown"},
            "feature_contributions": [{"feature_id": "load_headroom", "contribution": 0.4, "evidence_refs": []}],
            "missing_evidence": [],
        }
    ]
    _attach_conflicting_evidence(rows, spec, "Station")
    assert (rows[0]["conflicting_evidence"], rows[0]["missing_evidence"]) == ([], [])


def test_a_pii_field_is_never_read_back_as_a_marker() -> None:
    from engine.handlers import _attach_conflicting_evidence

    spec = _spec().model_copy(update={"compliance": ComplianceSpec(pii=PIISpec(fields=["region"]))})
    rows = [
        {
            "candidate": {"station_id": "a", "region_state": "unknown"},
            "feature_contributions": [],
            "missing_evidence": [],
        }
    ]
    _attach_conflicting_evidence(rows, spec, "Station")
    assert rows[0]["missing_evidence"] == []


def test_a_maximum_length_governed_field_compiles_its_marker_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review of #664: a 64-character base name takes ``_state`` / ``_conflict`` like its other companions."""
    from engine.config.schema import PropertySpec

    name = "f" * 64
    spec = _with_station_properties(
        _spec(),
        PropertySpec(name=name, type="float"),
        PropertySpec(name=f"{name}_provenance", type="enum", values=["observed", "enriched"]),
    )
    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, STORE, True)
    cypher = SyncGenerator(spec).generate_sync_query(spec.sync.endpoints[0], [])
    assert f"n.{name}_state = CASE WHEN" in cypher
    assert f"n.{name}_conflict = CASE WHEN" in cypher


def test_contested_follows_the_properties_the_compiled_dimension_reads() -> None:
    """Review of #664: a dimension is contested when any candidate property its compiled score reads conflicts.

    ``community_bridge`` declares its inputs in ``metadata.community_properties`` (no ``candidateprop``).
    A ``customcypher`` dimension's reads cannot be resolved, so with a conflict on the candidate it is
    reported ``None`` (unknown), never a guessed ``False``.
    """
    from engine.config.schema import ScoringDimensionSpec
    from engine.handlers import _attach_conflicting_evidence

    spec = _with_dimensions(
        _spec(),
        ScoringDimensionSpec(
            name="bridge",
            source="candidateproperty",
            computation="community_bridge",
            weightkey="w_bridge",
            defaultweight=0.0,
            metadata={"community_properties": ["region"]},
        ),
        ScoringDimensionSpec(
            name="custom",
            source="candidateproperty",
            computation="customcypher",
            expression="1.0",
            weightkey="w_custom",
            defaultweight=0.0,
        ),
    )
    conflict = json.dumps({"candidates": CANDIDATES, "evidence_ref": None})
    rows = [
        {
            "candidate": {
                "station_id": "a",
                "region": "West",
                "region_state": "conflicting",
                "region_conflict": conflict,
            },
            "feature_contributions": [
                {"feature_id": name, "contribution": 0.1, "evidence_refs": []}
                for name in ("load_headroom", "bridge", "custom")
            ],
            "missing_evidence": [],
        },
        {
            "candidate": {"station_id": "b", "region": "West"},
            "feature_contributions": [{"feature_id": "custom", "contribution": 0.1, "evidence_refs": []}],
            "missing_evidence": [],
        },
    ]
    _attach_conflicting_evidence(rows, spec, "Station")
    assert [(c["feature_id"], c["contested"]) for c in rows[0]["feature_contributions"]] == [
        ("load_headroom", False),
        ("bridge", True),
        ("custom", None),
    ]
    assert rows[1]["feature_contributions"][0]["contested"] is False  # nothing conflicts on this candidate
