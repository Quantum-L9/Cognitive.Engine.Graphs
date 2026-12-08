"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests, architecture]
tags: [tests, architecture, intake, import-boundary]
owner: engine-team
status: active
--- /L9_META ---

engine/intake import-boundary guard.

The intake pipeline (CRM-to-YAML compile + impact reporting) is a self-contained
subsystem behind ``engine/intake/``. Nothing outside the package may import it:
``engine/handlers.py`` does not wire it, and the chassis never calls it directly.
Its only sanctioned consumers are its own unit tests, recorded below in an
explicit allowlist.

This guard is an evidence-only static AST scan over ``engine/``, ``chassis/``,
``tools/`` and ``tests/`` (excluding this file). It walks every ``.py`` file and
detects the absolute import spellings that reach the package: ``import
engine.intake``, ``import engine.intake.<sub>``, ``from engine.intake import x``,
``from engine.intake.<sub> import x`` and ``from engine import intake``. A
relative ImportFrom (``level > 0``) is first resolved against the scanned file's
package, derived from its repository-relative path, into an absolute module name,
so the relative spellings ``from .intake import x``, ``from .intake.<sub> import
x`` and ``from . import intake`` are detected exactly like their absolute
counterparts. Planted self-checks on synthetic sources prove the scanner detects
these spellings rather than passing vacuously.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
_SELF = Path(__file__).resolve()

_SCAN_ROOTS = ("engine", "chassis", "tools", "tests")
_INTAKE_PREFIX = "engine/intake/"

# The only sanctioned importers outside the package: intake's own unit tests.
# They exercise the pipeline and are evidence, not wiring. Any other importer
# must be added here deliberately, with the reason recorded in the commit.
_ALLOWED_IMPORTERS = frozenset(
    {
        "tests/unit/test_intake.py",
        "tests/unit/test_intake_yaml_return_type.py",
        "tests/unit/test_domains_root_required.py",
    }
)


def _is_intake_module(name: str) -> bool:
    return name == "engine.intake" or name.startswith("engine.intake.")


def _package_of(rel: str) -> str:
    """Module package a scanned file belongs to, from its repo-relative path."""
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return parent.replace("/", ".")


def _resolve_import_from(node: ast.ImportFrom, package: str) -> str:
    """Absolute module name a (possibly relative) ImportFrom reaches."""
    if node.level == 0:
        return node.module or ""
    parts = package.split(".") if package else []
    keep = len(parts) - (node.level - 1)
    base = parts[:keep] if keep >= 0 else []
    if node.module:
        base.extend(node.module.split("."))
    return ".".join(base)


def _intake_imports_in_source(src: str, rel: str) -> list[str]:
    """Import statements in ``src`` that reach ``engine.intake``."""
    hits: list[str] = []
    package = _package_of(rel)
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_intake_module(alias.name):
                    hits.append(f"{rel}:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = _resolve_import_from(node, package)
            if _is_intake_module(module):
                names = ", ".join(alias.name for alias in node.names)
                hits.append(f"{rel}:{node.lineno} from {module} import {names}")
            elif module == "engine":
                for alias in node.names:
                    if alias.name == "intake":
                        hits.append(f"{rel}:{node.lineno} from engine import intake")
    return hits


def _intake_imports(path: Path) -> list[str]:
    return _intake_imports_in_source(
        path.read_text(encoding="utf-8"),
        path.relative_to(ROOT).as_posix(),
    )


def _scanned_files() -> Iterator[tuple[str, Path]]:
    for root in _SCAN_ROOTS:
        base = ROOT / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if path.resolve() == _SELF:
                continue
            yield path.relative_to(ROOT).as_posix(), path


def _external_importers() -> dict[str, list[str]]:
    importers: dict[str, list[str]] = {}
    for rel, path in _scanned_files():
        if rel.startswith(_INTAKE_PREFIX):
            continue
        if hits := _intake_imports(path):
            importers[rel] = hits
    return importers


def test_scan_sees_real_surfaces() -> None:
    """The scan must visit every root and exclude itself, so it cannot pass vacuously."""
    rels = {rel for rel, _ in _scanned_files()}
    assert "engine/intake/intake_compiler.py" in rels
    for root in _SCAN_ROOTS:
        assert any(rel.startswith(f"{root}/") for rel in rels), f"scan root not visited: {root}"
    assert "tests/architecture/test_intake_unreachable.py" not in rels


def test_no_module_outside_intake_imports_engine_intake() -> None:
    importers = _external_importers()
    unexpected = sorted(set(importers) - _ALLOWED_IMPORTERS)
    stale = sorted(_ALLOWED_IMPORTERS - set(importers))
    assert unexpected == [], (
        f"module outside engine/intake imports engine.intake without an allowlist entry: {unexpected}"
    )
    assert stale == [], f"allowlist records importers that no longer import intake: {stale}"


def test_scan_detects_both_intake_import_spellings() -> None:
    """Planted self-check: the scanner must see both canonical spellings."""
    synthetic = "import engine.intake\nfrom engine.intake import compile_intake\nimport engine.config\n"
    assert _intake_imports_in_source(synthetic, "<synthetic>") == [
        "<synthetic>:1 import engine.intake",
        "<synthetic>:2 from engine.intake import compile_intake",
    ]


_REM_SCAN_IMPORTER = "engine/_rem_import_probe.py"

_RELATIVE_SPELLINGS = (
    ("from . import intake", "from engine import intake"),
    ("from .intake import compile_intake", "from engine.intake import compile_intake"),
    (
        "from .intake.intake_compiler import compile_intake",
        "from engine.intake.intake_compiler import compile_intake",
    ),
)


@pytest.mark.parametrize(("source", "expected"), _RELATIVE_SPELLINGS)
def test_rem_scan_detects_relative_imports_of_intake(source: str, expected: str) -> None:
    """A relative ImportFrom under ``engine/`` resolves to the same hit as its absolute spelling."""
    assert _intake_imports_in_source(source, _REM_SCAN_IMPORTER) == [
        f"{_REM_SCAN_IMPORTER}:1 {expected}"
    ]
