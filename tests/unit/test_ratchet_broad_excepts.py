"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, exceptions, ratchet, l9-python-broad-except]
owner: engine-team
status: active
--- /L9_META ---

RATCHET-EXCEPTS (#642): the nightly scan's new ``L9-PYTHON-BROAD-EXCEPT`` sites catch only what the
guarded call raises, and an unexpected exception propagates.

``engine/handlers.py`` ``_dimension_candidate_reads`` (M2-L5B): a scoring compiler refusal is a
``ValueError``. Every ``raise`` reachable through ``ScoringAssembler._compile_dimension`` (the
assembler and the ``engine.utils.security`` helpers it calls) raises ``ValueError``; the first test
pins that, so a new refusal type cannot slip past the narrowed handler unnoticed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.handlers import _dimension_candidate_reads
from engine.scoring.assembler import ScoringAssembler

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "tests" / "fixtures" / "domains" / "orbital-logistics" / "spec.yaml"
COMPILER_MODULES = ("engine/scoring/assembler.py", "engine/utils/security.py")


def _spec() -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(SPEC.read_text(encoding="utf-8")))


@pytest.mark.parametrize("module", COMPILER_MODULES)
def test_every_compiler_refusal_is_a_value_error(module: str) -> None:
    tree = ast.parse((REPO / module).read_text(encoding="utf-8"))
    raised = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            raised.add(target.id if isinstance(target, ast.Name) else ast.unparse(target))
    assert raised == {"ValueError"}, f"{module} raises {sorted(raised)}; widen the handler's tuple to match"


def test_a_refused_dimension_reads_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec()
    assert _dimension_candidate_reads(spec)["depot_reliability"] is not None  # compiles as shipped

    def _refuse(self: ScoringAssembler, dimension: object) -> str:
        raise ValueError("refused")

    monkeypatch.setattr(ScoringAssembler, "_compile_dimension", _refuse)
    reads = _dimension_candidate_reads(spec)
    assert reads
    assert all(value is None for value in reads.values())


def test_an_unexpected_compiler_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def _bug(self: ScoringAssembler, dimension: object) -> str:
        raise RuntimeError("a compiler bug, not a refusal")

    monkeypatch.setattr(ScoringAssembler, "_compile_dimension", _bug)
    with pytest.raises(RuntimeError, match="compiler bug"):
        _dimension_candidate_reads(_spec())
