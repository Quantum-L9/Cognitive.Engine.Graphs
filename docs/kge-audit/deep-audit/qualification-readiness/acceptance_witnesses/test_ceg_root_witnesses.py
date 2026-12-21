"""CEG_ROOT handling witnesses (code-scanning alert #1334).

CEG_ROOT comes from the environment. It must be validated before it reaches
sys.path, and the receipt's revision must be read without a shell. These test
scratch code only and must PASS on any CEG revision."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import qual_lib as q  # noqa: E402


def _checkout(path: Path) -> Path:
    (path / "engine").mkdir(parents=True)
    return path


def _git_repo(path: Path) -> str:
    _checkout(path)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "engine" / "__init__.py").write_text("")
    subprocess.run(["git", "-C", str(path), "add", "engine/__init__.py"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=w", "-c", "user.email=w@example.invalid", "commit", "-q", "-m", "w"],
        check=True,
    )
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_resolve_accepts_a_ceg_checkout(tmp_path: Path) -> None:
    root = _checkout(tmp_path / "ceg")
    assert q.resolve_ceg_root(str(root)) == root.resolve()


@pytest.mark.parametrize(
    "raw",
    ["", "relative/ceg", "/nonexistent/ceg-root-witness", "/tmp/a\x00b"],
)
def test_resolve_rejects_unsafe_or_missing_values(raw: str) -> None:
    with pytest.raises(ValueError, match="CEG_ROOT"):
        q.resolve_ceg_root(raw)


def test_resolve_rejects_a_file_and_a_non_checkout(tmp_path: Path) -> None:
    f = tmp_path / "file"
    f.write_text("x")
    with pytest.raises(ValueError, match="not a directory"):
        q.resolve_ceg_root(str(f))
    with pytest.raises(ValueError, match="not a CEG checkout"):
        q.resolve_ceg_root(str(tmp_path))


def test_resolve_rejects_shell_payload(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    with pytest.raises(ValueError, match="CEG_ROOT"):
        q.resolve_ceg_root(f"{tmp_path}; touch {marker}")
    assert not marker.exists()


def test_revision_is_read_without_a_shell(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    root = tmp_path / f"ceg;touch {marker.name};$(touch {marker.name})"
    sha = _git_repo(root)
    assert q.ceg_revision(q.resolve_ceg_root(str(root))) == sha
    assert not marker.exists()
    assert not (Path.cwd() / marker.name).exists()


def test_revision_of_a_non_repository_is_unknown(tmp_path: Path) -> None:
    root = _checkout(tmp_path / "ceg")
    assert q.ceg_revision(root) == "UNKNOWN"


@pytest.mark.parametrize("script", ["run_qualification.py", "run_icp.py"])
def test_runners_use_no_shell_and_validate_ceg_root(script: str) -> None:
    tree = ast.parse((HERE / script).read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    for call in calls:
        fn = call.func
        if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            assert (fn.value.id, fn.attr) not in {("os", "popen"), ("os", "system")}, script
        for kw in call.keywords:
            assert not (kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value), script
    resolved = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr == "resolve_ceg_root"]
    assert resolved, f"{script} must validate CEG_ROOT before sys.path"
