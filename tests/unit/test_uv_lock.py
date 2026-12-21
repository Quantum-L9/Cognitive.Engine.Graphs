"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, dependencies, supply-chain]
owner: engine-team
status: active
--- /L9_META ---

uv.lock is the repository's single dependency lock, and it stays in step with
pyproject.toml.

CI and the images install only from uv.lock (tools/deps/install_locked.sh runs
`uv sync --locked`), and Dependabot's uv ecosystem updates pyproject.toml and
uv.lock together. These checks are offline: the networked `uv lock --check`
runs in ci.yml (Gate_SDK Channel). They fail when

* a dependency in pyproject.toml is not what uv.lock was resolved from,
* a registry package in uv.lock has no wheel or no hash (so an install could
  build from source or skip verification),
* a second dependency manifest or lock reappears (requirements*.txt,
  requirements-*.lock, poetry.lock): two places to pin a version is drift.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "l9-engine"
SDK = "constellation-node-sdk"


def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _lock() -> dict[str, Any]:
    return tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))


def _root_package() -> dict[str, Any]:
    return next(p for p in _lock()["package"] if p["name"] == PROJECT)


def _from_pyproject(spec: str) -> tuple[str, tuple[str, ...], str]:
    req = Requirement(spec)
    return canonicalize_name(req.name), tuple(sorted(req.extras)), str(req.specifier)


def _from_lock(entry: dict[str, Any]) -> tuple[str, tuple[str, ...], str]:
    return canonicalize_name(entry["name"]), tuple(sorted(entry.get("extras", []))), entry.get("specifier", "")


def _normalized(items: list[tuple[str, tuple[str, ...], str]]) -> list[tuple[str, tuple[str, ...], str]]:
    # packaging orders specifier clauses by its own rule; compare clause sets.
    return sorted((n, e, ",".join(sorted(s.split(",")))) for n, e, s in items)


def _declared_marker(spec: str, extra: str | None) -> str:
    own = Requirement(spec).marker
    if extra is None:
        return "" if own is None else str(own)
    return f"extra == '{extra}'" if own is None else f"{own} and extra == '{extra}'"


def test_lock_resolves_the_project_dependencies_of_pyproject() -> None:
    # requires-dist holds [project].dependencies and every optional extra, the
    # latter marked `extra == '<name>'`; both are compared, markers included.
    project = _pyproject()["project"]
    declared = [(*_from_pyproject(s), _declared_marker(s, None)) for s in project["dependencies"]]
    declared += [
        (*_from_pyproject(s), _declared_marker(s, extra))
        for extra, specs in project.get("optional-dependencies", {}).items()
        for s in specs
    ]
    root = _root_package()
    locked = [(*_from_lock(e), e.get("marker", "")) for e in root["metadata"]["requires-dist"]]
    assert sorted((n, e, ",".join(sorted(s.split(","))), m) for n, e, s, m in declared) == sorted(
        (n, e, ",".join(sorted(s.split(","))), m) for n, e, s, m in locked
    ), "uv.lock is stale: run `uv lock` after editing [project].dependencies or optional-dependencies"
    assert sorted(project.get("optional-dependencies", {})) == sorted(root["metadata"].get("provides-extras", []))


def test_lock_resolves_every_dependency_group_of_pyproject() -> None:
    groups = _pyproject()["dependency-groups"]
    locked = _root_package()["metadata"]["requires-dev"]
    assert set(groups) == set(locked), "uv.lock is stale: run `uv lock` after adding or removing a group"
    for name, specs in groups.items():
        declared = _normalized([_from_pyproject(s) for s in specs])
        assert declared == _normalized([_from_lock(e) for e in locked[name]]), (
            f"uv.lock is stale for group {name!r}: run `uv lock`"
        )


def test_lock_matches_the_project_python_range() -> None:
    requires = _pyproject()["project"]["requires-python"]
    assert requires == ">=3.12,<3.13"
    assert _lock()["requires-python"] == "==3.12.*"


def test_gate_sdk_is_a_git_source_on_the_major_tag() -> None:
    source = _pyproject()["tool"]["uv"]["sources"][SDK]
    assert source == {"git": "https://github.com/Quantum-L9/Gate_SDK.git", "tag": "v1"}
    locked = next(p for p in _lock()["package"] if p["name"] == SDK)
    assert re.fullmatch(r"https://github\.com/Quantum-L9/Gate_SDK\.git\?tag=v1#[0-9a-f]{40}", locked["source"]["git"])


def test_every_registry_package_installs_from_a_hashed_wheel() -> None:
    registry = [p for p in _lock()["package"] if "registry" in p.get("source", {})]
    assert registry, "uv.lock lists no registry packages"
    no_wheel = sorted(p["name"] for p in registry if not p.get("wheels"))
    unhashed = sorted(
        p["name"] for p in registry if any("hash" not in w for w in [*p.get("wheels", []), p.get("sdist", {})] if w)
    )
    assert not no_wheel, f"would build from source (no wheel locked): {no_wheel}"
    assert not unhashed, f"unhashed distributions in uv.lock: {unhashed}"


def test_no_second_dependency_manifest_or_lock() -> None:
    stray = sorted(
        p.name
        for pattern in ("requirements*.txt", "requirements*.lock", "poetry.lock", "Pipfile*")
        for p in ROOT.glob(pattern)
    )
    assert not stray, f"uv.lock is the only lock and pyproject.toml the only manifest; remove {stray}"


def test_uv_bootstrap_pins_one_hashed_uv() -> None:
    text = (ROOT / "tools" / "deps" / "uv-bootstrap.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)", text, re.MULTILINE)
    assert [name for name, _ in pins] == ["uv"], pins
    assert len(re.findall(r"--hash=sha256:[0-9a-f]{64}", text)) >= 2
