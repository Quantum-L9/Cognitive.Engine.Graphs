"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test, security]
tags: [broad-except, cwe-396, isolation-boundary, handlers]
owner: engine-team
status: active
--- /L9_META ---

EXCEPTS-HANDLERS (#642 slice C): every ``except Exception`` in ``engine/handlers.py`` is a retained
boundary (ledger: docs/contracts/BROAD_EXCEPT_BOUNDARIES.md, slice C). Each one either converts any
failure of the code it guards into the handlers' ``ExecutionError`` failure contract, isolates a
non-fatal step (logs and continues), turns a failure into a fallback value, or classifies a schema
statement's failure. The guarded code is the graph driver, whose ``_translate_query_failure`` passes
an unrecognised error through unchanged, or an engine component with an open raise set, so a narrowed
catch would let that error escape the conversion: a behaviour change.

This module keeps every site marked with ``# broad-except retained (#642): <reason>`` and counted, and
pins the behaviour that makes two representative sites broad: a non-Neo4j error from the driver still
becomes ``ExecutionError`` (convert) and still answers the health check (fallback).
"""

from __future__ import annotations

import ast
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec
from engine.graph.driver import GraphDriver
from engine.handlers import ExecutionError, _dimension_evidence, handle_health, init_dependencies

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
HANDLERS = "engine/handlers.py"
MARKER = "# broad-except retained (#642): "
RETAINED = 37
PROFILE = ROOT / "tests" / "fixtures" / "match_profile" / "match-profile" / "spec.yaml"


def _broad_handlers() -> list[int]:
    tree = ast.parse((ROOT / HANDLERS).read_text(encoding="utf-8"))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
        and (node.type is None or (isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}))
    ]


def test_every_broad_catch_in_handlers_names_its_reason() -> None:
    lines = (ROOT / HANDLERS).read_text(encoding="utf-8").splitlines()
    handlers = _broad_handlers()
    assert len(handlers) == RETAINED, f"{HANDLERS}: {len(handlers)} broad catches, {RETAINED} reviewed"
    for lineno in handlers:
        above = lines[lineno - 2].strip()
        assert above.startswith(MARKER), f"{HANDLERS}:{lineno} broad catch without a retained reason"
        assert len(above) > len(MARKER) + 10, f"{HANDLERS}:{lineno} retained reason is empty"


class _Failing:
    """A graph driver whose every statement fails with an error the driver does not translate."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def execute_query(self, *_args: Any, **_kwargs: Any) -> list[Any]:
        raise self.exc


def _driver(exc: Exception) -> GraphDriver:
    return cast("GraphDriver", _Failing(exc))


async def test_any_driver_error_still_becomes_the_execution_error_contract() -> None:
    spec = DomainSpec.model_validate(yaml.safe_load(PROFILE.read_text(encoding="utf-8")))
    bug = RuntimeError("not a neo4j error")
    driver = _driver(bug)
    rows = [{"candidate": {"task_id": "T1"}}]
    with pytest.raises(ExecutionError, match="dimension evidence query failed") as excinfo:
        await _dimension_evidence(driver, spec, "Task", ["resource_use"], rows, tenant="match-profile")
    assert excinfo.value.__cause__ is bug


async def test_any_ping_error_still_answers_the_health_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config import loader as loader_module

    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    (tmp_path / "match-profile").mkdir()
    shutil.copy(PROFILE, tmp_path / "match-profile" / "spec.yaml")
    driver = _driver(RuntimeError("not a neo4j error"))
    init_dependencies(driver, DomainPackLoader(str(tmp_path)))
    result = await handle_health("match-profile", {})
    assert result["checks"]["neo4j"] == "error: connection_failed"
    assert result["checks"]["domain_spec"] == "ok"
