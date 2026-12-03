"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, knownness, gates, health]
owner: engine-team
status: active
--- /L9_META ---

M2-L5A (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P04).

* Gap 3: ``GateCompiler.compile_all_gates`` records, per top-level gate whose null
  behaviour is PASS, the candidate properties its null wrap lets through; the compiled
  WHERE clause is unchanged. ``match_null_pass_gate_marker_enabled`` is a bool,
  default off, documented.
* Gap 4 (characterization): health counts a known 0 as populated exactly like any
  other value (``engine/health/field_analyzer.py:49``, ``is_populated = value is not None``);
  it has no known-zero or conflict state. No health change in this lane.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import Settings, settings
from engine.gates.compiler import GateCompiler

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "tests" / "fixtures" / "test_only_packs"
DIRECTION = "request_to_station"


def _spec():  # the synthneutral DomainSpec
    return DomainPackLoader(config_path=str(PACKS)).load_domain("synthneutral")


def test_the_marker_flag_is_a_bool_that_defaults_off_and_is_documented() -> None:
    field = Settings.model_fields["match_null_pass_gate_marker_enabled"]
    assert (field.annotation, field.default) == (bool, False)
    assert "match_null_pass_gate_marker_enabled" in (ROOT / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("operands_from_predicate", [True, False], ids=["operands", "legacy"])
def test_the_compiler_records_the_candidate_properties_a_pass_gate_lets_through_when_null(
    monkeypatch: pytest.MonkeyPatch, operands_from_predicate: bool
) -> None:
    monkeypatch.setattr(settings, "gate_null_operands_from_predicate", operands_from_predicate)
    compiler = GateCompiler(_spec())
    compiler.compile_all_gates(DIRECTION)
    # load_threshold: threshold, nullbehavior pass, on candidate.max_load. kind_capability_gate is a
    # traversal gate with nullbehavior fail, so it never passes on a null.
    assert compiler.last_null_pass_candidate_props == {"load_threshold": ("max_load",)}


@pytest.mark.parametrize("operands_from_predicate", [True, False], ids=["operands", "legacy"])
def test_recording_does_not_change_the_compiled_where_clause(
    monkeypatch: pytest.MonkeyPatch, operands_from_predicate: bool
) -> None:
    """The clause is byte-identical to the one ``main`` (13eb75c) compiles for this pack and direction.

    The expected text below was produced by the ``main`` compiler under both settings of
    ``gate_null_operands_from_predicate`` (audit finding on #658: the witness must pin a main baseline).
    """
    monkeypatch.setattr(settings, "gate_null_operands_from_predicate", operands_from_predicate)
    where = GateCompiler(_spec()).compile_all_gates(DIRECTION)
    assert where == (
        "((candidate.max_load IS NULL OR $load IS NULL OR (candidate.max_load >= $load))) AND "
        "(($kind_code IS NOT NULL AND (EXISTS { MATCH (candidate)-[rel:HANDLES]->(t:Kind) "
        "WHERE t.code = $kind_code AND rel.direction = $gate_kind_capability_gate_edge0 })))"
    )


def test_a_new_compilation_resets_the_record(monkeypatch: pytest.MonkeyPatch) -> None:
    compiler = GateCompiler(_spec())
    compiler.compile_all_gates(DIRECTION)
    compiler.compile_all_gates("not_a_direction")
    assert compiler.last_null_pass_candidate_props == {}


def test_health_counts_a_known_zero_as_populated_like_any_value() -> None:
    """CHARACTERIZATION of census gap P04-(4): health has no known-zero or conflict state."""
    from engine.health.field_analyzer import analyze_entity_fields

    spec = _spec()

    def populated(entity: dict) -> dict[str, bool]:
        fields = analyze_entity_fields(entity, spec, "Station")
        return {f.field_name: f.is_populated for f in fields if f.field_name == "max_load"}

    assert populated({"station_id": "z", "title": "Z", "max_load": 0.0}) == {"max_load": True}
    assert populated({"station_id": "n", "title": "N", "max_load": 300.0}) == {"max_load": True}
    assert populated({"station_id": "a", "title": "A"}) == {"max_load": False}
    fields = analyze_entity_fields({"station_id": "z", "title": "Z", "max_load": 0.0}, spec, "Station")
    [zero] = [f for f in fields if f.field_name == "max_load"]
    assert not any("zero" in name or "conflict" in name for name in type(zero).model_fields), type(zero).model_fields


@pytest.mark.parametrize("logic", ["AND", "OR"])
def test_a_pass_subgate_is_attributed_to_its_enclosing_composite(monkeypatch: pytest.MonkeyPatch, logic: str) -> None:
    """Review finding on #658: a PASS subgate inside a composite compiles only through the
    composite (RU-043), so its null-pass is recorded under the composite's name."""
    from engine.config.schema import GateSpec

    monkeypatch.setattr(settings, "gate_null_operands_from_predicate", True)
    spec = _spec()
    composite = GateSpec(name="load_composite", type="composite", logic=logic, subgates=["load_threshold"])
    spec = spec.model_copy(update={"gates": [*spec.gates, composite]})
    compiler = GateCompiler(spec)
    where = compiler.compile_all_gates(DIRECTION)
    assert "candidate.max_load IS NULL" in where
    assert compiler.last_null_pass_candidate_props == {"load_composite": ("max_load",)}
