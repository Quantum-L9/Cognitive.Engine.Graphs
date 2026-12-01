"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, contracts, sync, extensions]
owner: engine-team
status: active
--- /L9_META ---

FROZEN two-writer addendum A2, "never scored": a captured extension
(``xenr_<name>``) reaches no gate, score or traversal until a reviewed pack
declares the key itself.

With ``sync_enriched_extension_capture_enabled`` on, every pack the loader
admits compiles gate, scoring and traversal Cypher without ``xenr_`` in any
direction; and admission withholds a pack whose gate, scoring dimension or
traversal names an ``xenr_`` property, so no admitted pack can produce one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import settings
from engine.sync.row_contract import EXTENSION_PREFIX

pytestmark = pytest.mark.unit

TWO_WRITER_PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"


@pytest.fixture
def capture_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)


def _admitted_packs() -> list[tuple[str, Any]]:
    from engine.config.loader import DomainPackLoader
    from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

    packs: list[tuple[str, Any]] = []
    for root in (Path(DESIGN_PACKS_ROOT), TWO_WRITER_PACKS):
        loader = DomainPackLoader(config_path=str(root))
        for name in sorted(path.name for path in root.iterdir() if path.is_dir()):
            try:
                packs.append((name, loader.load_domain(name)))
            except Exception:  # a withheld pack is served nowhere: nothing to compile
                continue
    return packs


def _compiled(spec: Any) -> list[str]:
    """Every gate, scoring and traversal fragment ``handle_match`` would compile, per direction."""
    from engine.gates.compiler import GateCompiler
    from engine.scoring.assembler import ScoringAssembler
    from engine.traversal.assembler import TraversalAssembler

    fragments: list[str] = []
    for gate in spec.gates:
        try:
            fragments.append(GateCompiler(spec).compile(gate))
        except (ValueError, KeyError):
            continue  # refused at compile time: it reaches no query either
    for direction in spec.queryschema.matchdirections:
        for build in (
            lambda d=direction: TraversalAssembler(spec).assemble_traversal(d),
            lambda d=direction: [GateCompiler(spec).compile_all_gates(d)],
            lambda d=direction: [ScoringAssembler(spec).assemble_scoring_clause(d, {})[0]],
        ):
            try:
                fragments.extend(build())
            except (ValueError, KeyError):
                continue
    return fragments


def test_admitted_packs_compile_no_xenr_reader(capture_on: None) -> None:
    packs = _admitted_packs()
    names = [name for name, _ in packs]
    assert "twowriter" in names, names  # the capture witness pack is admitted and checked
    for name, spec in packs:
        fragments = _compiled(spec)
        assert fragments, f"{name}: compiled nothing"
        leaked = [fragment for fragment in fragments if EXTENSION_PREFIX in fragment]
        assert leaked == [], f"{name}: compiled Cypher reads a captured extension"


@pytest.mark.parametrize(
    ("section", "mutate"),
    [
        ("gate", lambda data: data["gates"][0].update(candidateprop="xenr_code")),
        ("scoring", lambda data: data["scoring"]["dimensions"][0].update(candidateprop="xenr_capacity")),
        (
            "declaration",
            lambda data: data["ontology"]["nodes"][0]["properties"].append({"name": "xenr_grade", "type": "float"}),
        ),
    ],
)
def test_admission_withholds_a_pack_that_would_read_a_capture(capture_on: None, section: str, mutate: Any) -> None:
    from engine.config.loader import DomainPackLoader, withholding_reason

    spec = DomainPackLoader(config_path=str(TWO_WRITER_PACKS)).load_domain("twowriter")
    assert withholding_reason(spec) is None
    data = spec.model_dump(mode="json", exclude_unset=True)
    mutate(data)
    reason = withholding_reason(type(spec).model_validate(data))
    assert reason is not None, section
    assert EXTENSION_PREFIX in reason, reason
