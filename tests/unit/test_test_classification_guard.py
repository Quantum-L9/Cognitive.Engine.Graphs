"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci]
owner: engine-team
status: active
--- /L9_META ---

The collection guard in tests/conftest.py: every test carries a classifying
marker, so `make test` (`pytest -m unit`) never silently skips one. It judges
tests/ only: a run that is also given the audit witnesses under docs/ starts.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import CLASSIFYING_MARKERS, unclassified_nodeids

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
WITNESS = "docs/kge-audit/code-correctness-audit/witnesses/test_kge_controls.py"
USAGE_ERROR = int(pytest.ExitCode.USAGE_ERROR)


def _item(nodeid: str, *markers: str) -> Any:
    names = set(markers)
    return SimpleNamespace(
        nodeid=nodeid,
        path=REPO_ROOT / nodeid.partition("::")[0],
        get_closest_marker=lambda name: name if name in names else None,
    )


def _pytest(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A real pytest run in its own process."""
    return subprocess.run(  # noqa: S603 - fixed arguments, this interpreter
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def suite_copy(tmp_path: Path) -> Path:
    """A small checkout with this repository's conftest and pytest.ini, one marked test and one witness."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "docs").mkdir()
    shutil.copy(REPO_ROOT / "pytest.ini", tmp_path / "pytest.ini")
    shutil.copy(REPO_ROOT / "tests" / "conftest.py", tmp_path / "tests" / "conftest.py")
    marked = "import pytest\n\npytestmark = pytest.mark.unit\n\n\ndef test_marked():\n    pass\n"
    (tmp_path / "tests" / "test_marked.py").write_text(marked, encoding="utf-8")
    (tmp_path / "docs" / "test_witness.py").write_text("def test_witness():\n    pass\n", encoding="utf-8")
    return tmp_path


def test_classifying_markers_are_the_three_selection_axes() -> None:
    assert frozenset({"unit", "integration", "performance"}) == CLASSIFYING_MARKERS


@pytest.mark.parametrize("marker", sorted(CLASSIFYING_MARKERS))
def test_a_classified_test_passes(marker: str) -> None:
    assert unclassified_nodeids([_item("tests/x.py::t", marker)]) == []


def test_an_unclassified_test_is_reported_even_with_other_markers() -> None:
    items = [_item("tests/a.py::ok", "unit"), _item("tests/b.py::bare", "security", "finding")]
    assert unclassified_nodeids(items) == ["tests/b.py::bare"]


def test_an_unclassified_test_outside_the_suite_is_not_judged() -> None:
    items = [_item(f"{WITNESS}::bare"), _item("tests/b.py::bare")]
    assert unclassified_nodeids(items) == ["tests/b.py::bare"]


def test_a_run_given_a_suite_file_and_a_docs_witness_starts() -> None:
    """On this repository's own files: the suite file runs and the witness is deselected."""
    suite_file = "tests/unit/test_core_toolchain_pins.py"
    alone = _pytest(REPO_ROOT, "-m", "unit", suite_file)
    together = _pytest(REPO_ROOT, "-m", "unit", suite_file, WITNESS)

    assert alone.returncode == 0, alone.stdout + alone.stderr
    assert together.returncode == 0, together.stdout + together.stderr
    passed = re.search(r"\d+ passed", alone.stdout)
    assert passed
    assert "deselected" not in alone.stdout
    assert re.search(rf"\b{passed[0]}, [1-9]\d* deselected", together.stdout), together.stdout


def test_without_a_marker_filter_the_docs_witness_runs_too(suite_copy: Path) -> None:
    result = _pytest(suite_copy, "tests/test_marked.py", "docs/test_witness.py")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


@pytest.mark.parametrize("extra", [(), ("docs/test_witness.py",)], ids=["suite-only", "with-docs"])
def test_an_unmarked_suite_test_still_stops_the_run(suite_copy: Path, extra: tuple[str, ...]) -> None:
    (suite_copy / "tests" / "test_bare.py").write_text("def test_bare():\n    pass\n", encoding="utf-8")

    result = _pytest(suite_copy, "-m", "unit", "tests", *extra)

    assert result.returncode == USAGE_ERROR, result.stdout + result.stderr
    assert "1 collected test(s) carry no classifying marker" in result.stderr
    assert "tests/test_bare.py::test_bare" in result.stderr
    assert "test_witness" not in result.stderr


def test_an_unmarked_suite_test_that_is_a_symlink_still_stops_the_run(suite_copy: Path) -> None:
    """F-933-1: ``tests/test_linked.py`` is a suite test, wherever the link points."""
    (suite_copy / "tests" / "test_linked.py").symlink_to("../docs/test_witness.py")

    result = _pytest(suite_copy, "-m", "unit", "tests")

    assert result.returncode == USAGE_ERROR, result.stdout + result.stderr
    assert "tests/test_linked.py::test_witness" in result.stderr
