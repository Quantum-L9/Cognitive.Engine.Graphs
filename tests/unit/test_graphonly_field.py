"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, config, schema, graphonly]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_graphonly_field.py — ``PropertySpec.graphonly`` (L10 l-l10-capture amendment).

A declared property that lives only in the graph (no CRM column). It is a marker
for consumers: it parses, defaults to False, and changes no compiled gate or
scoring Cypher, whether or not a pack sets it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from engine.config.schema import PropertySpec, PropertyType

pytestmark = pytest.mark.unit

# sha256 of the gate and scoring Cypher every loadable design pack compiles to on
# main (0fcbad8e), for each declared match direction, with default settings.
# Retaken for plasticos 1.8.0 (ADR-114): it adds line_specification_gate; no other pack moved.
# Retaken for plasticos 1.10.0: only contamination_tolerance_score changed; with the old score put back the
# former digest is reproduced, and no other pack moved.
MAIN_GATE_SCORING_SHA256 = "04b7433da0929087002889945912e682f556a89ac2468a2632188ca978e5c48c"
# The served design packs the digest above was taken over. A pack added later (l9-org, CEG-DOMAIN-NEUTRAL-DOGFOOD
# S1) is covered by test_setting_graphonly_changes_no_gate_or_scoring_cypher, not by this main-identity pin.
MAIN_DIGEST_PACKS = ("freight-matching", "mortgage-brokerage", "plasticos")


def test_graphonly_parses_and_defaults_false() -> None:
    assert PropertySpec(name="grade", type=PropertyType.STRING).graphonly is False
    assert PropertySpec.model_validate({"name": "grade", "type": "string", "graphonly": True}).graphonly is True
    nested = PropertySpec.model_validate(
        {
            "name": "lines",
            "type": "list",
            "items": {"type": "map", "properties": [{"name": "code", "type": "string", "graphonly": True}]},
        }
    )
    assert nested.items is not None
    assert nested.items.properties is not None
    assert nested.items.properties[0].graphonly is True


def _mark_graphonly(properties: list[dict[str, Any]] | None) -> None:
    for prop in properties or []:
        prop["graphonly"] = True
        _mark_graphonly(prop.get("properties"))
        _mark_graphonly((prop.get("items") or {}).get("properties"))


def _with_graphonly(spec: Any) -> Any:
    data = spec.model_dump(mode="json", exclude_unset=True)
    for node in data["ontology"]["nodes"]:
        _mark_graphonly(node.get("properties"))
    for edge in data["ontology"].get("edges") or []:
        _mark_graphonly(edge.get("properties"))
    return type(spec).model_validate(data)


def _compiled(spec: Any) -> str:
    from engine.gates.compiler import GateCompiler
    from engine.scoring.assembler import ScoringAssembler

    parts: list[str] = []
    for direction in spec.queryschema.matchdirections:
        try:
            gates = GateCompiler(spec).compile_all_gates(direction)
        except Exception as exc:  # recorded the same way on main
            gates = f"ERR {type(exc).__name__}"
        try:
            scoring, _ = ScoringAssembler(spec).assemble_scoring_clause(direction, {})
        except Exception as exc:
            scoring = f"ERR {type(exc).__name__}"
        parts.append(f"{direction}\n{gates}\n{scoring}\n")
    return "".join(parts)


def _design_packs() -> list[Any]:
    from engine.config.loader import DomainPackLoader
    from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

    loader = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT))
    packs = []
    for name in sorted(path.name for path in Path(DESIGN_PACKS_ROOT).iterdir() if path.is_dir()):
        try:
            packs.append(loader.load_domain(name))
        except Exception:  # a withheld pack compiles nothing, on main as here
            continue
    return packs


def test_without_the_key_gate_and_scoring_cypher_is_byte_identical_to_main() -> None:
    digest = hashlib.sha256()
    packs = [spec for spec in _design_packs() if spec.domain.id in MAIN_DIGEST_PACKS]
    assert [spec.domain.id for spec in packs] == list(MAIN_DIGEST_PACKS)
    for spec in packs:
        digest.update(f"{spec.domain.id}\n{_compiled(spec)}".encode())
    assert digest.hexdigest() == MAIN_GATE_SCORING_SHA256


def test_setting_graphonly_changes_no_gate_or_scoring_cypher() -> None:
    for spec in _design_packs():
        assert _compiled(_with_graphonly(spec)) == _compiled(spec), spec.domain.id
