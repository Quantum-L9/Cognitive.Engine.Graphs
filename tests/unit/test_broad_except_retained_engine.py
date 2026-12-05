"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test, security]
tags: [broad-except, cwe-396, isolation-boundary]
owner: engine-team
status: active
--- /L9_META ---

EXCEPTS-ENGINE-B (#642 item 5, slice 3): the broad catches in the engine's
driver, state, loader and packet store are isolation boundaries, retained.

None of them can be narrowed without a behavior change: each guards code
whose raise set is open (the neo4j driver, asyncpg, APScheduler, caller
transaction functions, the native validators). Each carries a one-line
``# broad-except retained (#642): <reason>`` comment, and this module keeps
that true: a new broad catch in these files fails here until it is narrowed
or given its reason.

The loader's three authoring catches are pinned byte-for-byte: a validator
that raises a non-``ValueError`` error (``re.error`` here) still yields the
same FAIL row and verdict, which is why they stay broad.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from engine.compliance.prohibited_factors import ProhibitedFactorValidator
from engine.config import loader
from engine.gates.compiler import GateCompiler
from engine.traversal.assembler import TraversalAssembler

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
MARKER = "# broad-except retained (#642): "
RETAINED = {
    "engine/graph/driver.py": 5,
    "engine/state.py": 3,
    "engine/config/loader.py": 3,
    "engine/packet/packet_store.py": 1,
    # EXCEPTS-REST (#642 slice D): GDS jobs, lifecycle boot (markers only) and parked modules.
    "engine/gds/scheduler.py": 11,
    "engine/boot.py": 8,
    "engine/hoprag/indexer.py": 1,
    "engine/kge/beam_search.py": 1,
    "engine/kge/ensemble.py": 1,
    "engine/kge/pareto_ensemble.py": 1,
}
# Left unmarked on purpose: whether a breaker should record a non-Neo4j error
# as neutral rather than as a failure is an open design question, outside
# this slice. Its one broad catch is counted so it cannot multiply unseen.
BREAKER = ("engine/graph/circuit_breaker.py", 1)
# A pack whose gates, traversal and compliance checks all run and pass.
PACK = ROOT / "tests/fixtures/design_packs/mortgage-brokerage/spec.yaml"
TENANT = "mortgage-brokerage"


def _broad_handlers(relative: str) -> list[int]:
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
        and (node.type is None or (isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}))
    ]


@pytest.mark.parametrize(("relative", "expected"), sorted(RETAINED.items()))
def test_every_retained_broad_catch_names_its_reason(relative: str, expected: int) -> None:
    lines = (ROOT / relative).read_text(encoding="utf-8").splitlines()
    handlers = _broad_handlers(relative)
    assert len(handlers) == expected, f"{relative}: {len(handlers)} broad catches, {expected} reviewed"
    for lineno in handlers:
        above = lines[lineno - 2].strip()
        assert above.startswith(MARKER), f"{relative}:{lineno} broad catch without a retained reason"
        assert len(above) > len(MARKER) + 10, f"{relative}:{lineno} retained reason is empty"


def test_the_breaker_keeps_its_single_unreviewed_catch() -> None:
    relative, expected = BREAKER
    assert len(_broad_handlers(relative)) == expected


@pytest.mark.parametrize(
    ("owner", "method", "check", "message"),
    [
        (GateCompiler, "compile_all_gates", "W1-03-gate-compile", "Gate compilation failed: "),
        (TraversalAssembler, "validate_traversal", "W1-04-traversal", "Traversal validation failed: "),
        (ProhibitedFactorValidator, "validate_gate", "W3-02-prohibited-factors", "Prohibited factor violation: "),
    ],
    ids=["gate-compile", "traversal", "prohibited-factors"],
)
def test_a_non_value_error_from_a_validator_is_still_a_fail_row(
    monkeypatch: pytest.MonkeyPatch, owner: type, method: str, check: str, message: str
) -> None:
    assert not issubclass(re.error, ValueError), "the pin needs an error a ValueError-only catch would miss"
    baseline, verdict = loader.validate_authoring_file(PACK, TENANT)
    assert verdict == 0
    assert all(row["status"] == "PASS" for row in baseline if row["check"] == check)

    calls: list[str] = []

    def pattern_error(*_args: object, **_kwargs: object) -> None:
        calls.append(method)
        raise re.error("unterminated character set")

    monkeypatch.setattr(owner, method, pattern_error)
    results, verdict = loader.validate_authoring_file(PACK, TENANT)

    assert calls, f"{owner.__name__}.{method} was never reached"
    assert verdict == 1
    assert [row for row in results if row["check"] == check] == [
        {"check": check, "status": "FAIL", "message": message + "unterminated character set"}
    ]
