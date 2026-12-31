"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sce, repository-spec, dependencies]
owner: engine-team
status: active
--- /L9_META ---

``repository-spec.yaml`` states the version and runtime dependencies of ``pyproject.toml`` truthfully.

The version is equal in both files. The compiler takes the product version from the spec and never
reads ``pyproject.toml``, so a release that sets only one of them fails here.

The semantic compiler reads the requirement strings, so the spec has to hold them. It says that
each range lies within the declared one, not that the two are equal: Dependabot raises an upper
bound in ``pyproject.toml`` and never edits the spec, and such a raise leaves the statement true.
An added, removed or narrowed dependency makes it false and fails here.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

if TYPE_CHECKING:
    from packaging.specifiers import SpecifierSet

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SPEC = "repository-spec.yaml"


def _declared() -> tuple[list[str], dict[str, Any]]:
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return manifest["project"]["dependencies"], manifest["tool"]["uv"]["sources"]


def _packaging() -> dict[str, Any]:
    return yaml.safe_load((ROOT / SPEC).read_text(encoding="utf-8"))["packaging"]


def _by_name(requirements: list[str]) -> dict[str, Requirement]:
    parsed = [Requirement(text) for text in requirements]
    named = {canonicalize_name(requirement.name): requirement for requirement in parsed}
    assert len(named) == len(parsed), "a distribution is listed twice"
    return named


def _within(inner: SpecifierSet, outer: SpecifierSet) -> bool:
    """Whether every version ``inner`` admits is one ``outer`` admits.

    Reads the operators these files use. Any other operator is only accepted when ``inner``
    repeats the clause, so an unread operator is never taken for agreement.
    """
    exact = [Version(clause.version) for clause in inner if clause.operator == "==" and "*" not in clause.version]
    if exact:
        return all(outer.contains(version, prereleases=True) for version in exact)
    lower = [Version(clause.version) for clause in inner if clause.operator == ">="]
    upper = [Version(clause.version) for clause in inner if clause.operator == "<"]
    for clause in outer:
        if clause in inner:
            continue
        if clause.operator == ">=" and any(bound >= Version(clause.version) for bound in lower):
            continue
        if clause.operator == "<" and any(bound <= Version(clause.version) for bound in upper):
            continue
        return False
    return True


def _disagreements(stated: list[str], declared: list[str], sources: dict[str, Any]) -> list[str]:
    """Every way the spec's list is false against the manifest, by distribution."""
    spec, manifest = _by_name(stated), _by_name(declared)
    found = [f"{name}: declared, not in {SPEC}" for name in manifest.keys() - spec.keys()]
    found += [f"{name}: in {SPEC}, not declared" for name in spec.keys() - manifest.keys()]
    for name in manifest.keys() & spec.keys():
        source = sources.get(name)
        url = f"git+{source['git']}@{source['tag']}" if source else None
        if spec[name].url != url:
            found.append(f"{name}: source {spec[name].url}, declared {url}")
        if spec[name].extras != manifest[name].extras or spec[name].marker != manifest[name].marker:
            found.append(f"{name}: extras or marker differ")
        if not _within(spec[name].specifier, manifest[name].specifier):
            found.append(f"{name}: {spec[name].specifier} is not within the declared {manifest[name].specifier}")
    return sorted(found)


def test_the_version_is_the_one_pyproject_declares() -> None:
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared, stated = manifest["project"]["version"], _packaging()["version"]
    assert stated == declared, f"set packaging.version in {SPEC} and [project].version in pyproject.toml together"


def test_every_runtime_dependency_statement_is_true_of_pyproject() -> None:
    declared, sources = _declared()
    assert _disagreements(_packaging()["runtime_dependencies"], declared, sources) == []


def test_the_gate_sdk_commit_is_read_from_the_lock_and_not_repeated() -> None:
    """A copied commit or version is false after the next lock update."""
    resolution = _packaging()["gate_sdk_constraint"]["locked_resolution"]
    assert resolution == {"source": "uv.lock", "package": "constellation-node-sdk"}
    lock = tomllib.loads((ROOT / resolution["source"]).read_text(encoding="utf-8"))
    assert [entry["name"] for entry in lock["package"]].count(resolution["package"]) == 1


SOURCES = {"sdk": {"git": "https://example.invalid/sdk.git", "tag": "v1"}}
STATED = ["web[standard]>=0.42,<0.55", "db>=5.25.0,<6.0.0", "sdk @ git+https://example.invalid/sdk.git@v1"]


@pytest.mark.parametrize(
    "web",
    [
        "web[standard]>=0.42,<0.55",
        "web[standard]<0.55,>=0.42",
        "web[standard]>=0.42,<0.59",
        "web[standard]>=0.42",
    ],
    ids=["equal", "reordered", "raised", "unbounded"],
)
def test_a_range_raised_in_pyproject_alone_leaves_the_statement_true(web: str) -> None:
    assert _disagreements(STATED, [web, "db>=5.25.0,<6.0.0", "sdk"], SOURCES) == []


@pytest.mark.parametrize(
    ("declared", "sources"),
    [
        (["web[standard]>=0.42,<0.55", "db>=5.25.0,<6.0.0", "sdk", "added>=1"], SOURCES),
        (["web[standard]>=0.42,<0.55", "sdk"], SOURCES),
        (["web[standard]>=0.42,<0.50", "db>=5.25.0,<6.0.0", "sdk"], SOURCES),
        (["web[standard]>=0.45,<0.55", "db>=5.25.0,<6.0.0", "sdk"], SOURCES),
        (["web[standard]>=0.42,<0.55,!=0.50", "db>=5.25.0,<6.0.0", "sdk"], SOURCES),
        (["web>=0.42,<0.55", "db>=5.25.0,<6.0.0", "sdk"], SOURCES),
        (["web[standard]>=0.42,<0.55", "db>=5.25.0,<6.0.0", "sdk"], {"sdk": SOURCES["sdk"] | {"tag": "v2"}}),
    ],
    ids=["added", "removed", "upper-lowered", "lower-raised", "version-excluded", "extra-dropped", "source-moved"],
)
def test_a_change_that_makes_the_statement_false_is_found(declared: list[str], sources: dict[str, Any]) -> None:
    assert len(_disagreements(STATED, declared, sources)) == 1
