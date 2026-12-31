"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, public, supply-chain]
owner: engine-team
status: active
--- /L9_META ---

This repository is public, so its CI fetches public repositories only (lane CEG-PUBLIC-TESTS).

A public run's logs and artifacts are readable by anyone, and l9-ci-core withholds a declared
external checkout it cannot prove public. These checks fail when such a declaration returns, or
when a CI file names a repository that is not on ``PUBLIC_REPOSITORIES``.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
DECLARATION = ROOT / ".l9" / "external-checkout.json"

# Owners whose repositories can be private. A third-party action is public by construction.
OWNERS = {"quantum-l9", "cryptoxdog"}
# Each read anonymously on 2026-12-31. Add one only after reading it without a credential.
PUBLIC_REPOSITORIES = {
    "quantum-l9/.github",
    "quantum-l9/cognitive.engine.graphs",
    "quantum-l9/enrichment.inference.engine",
    "quantum-l9/gate_sdk",
    "quantum-l9/l9-ci-core",
}
# The one recorded exception (owner decision 2026-12-22, in that workflow's header): the live seam
# proof runs Gate's own harness. No other file may use it, and it goes when that checkout goes.
RECORDED_EXCEPTIONS = {("node-seam-acceptance.yml", "quantum-l9/constellation.gate")}

_GITHUB_URL = re.compile(r"(?:github\.com[/:]|raw\.githubusercontent\.com/)([\w.-]+)/([\w.-]+)", re.IGNORECASE)
_THIS_REPOSITORY = {"${{ github.repository }}", "${{github.repository}}"}


def _nodes(node: object) -> Iterator[dict[str, Any]]:
    """Every mapping in a parsed YAML document."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _nodes(value)


def _urls(text: str) -> set[str]:
    """``owner/name`` of each repository a script or manifest names by URL."""
    found = {f"{owner}/{name.removesuffix('.git')}".lower() for owner, name in _GITHUB_URL.findall(text)}
    return {repository for repository in found if repository.split("/")[0] in OWNERS}


def _fetched(document: object) -> set[str]:
    """Repositories a workflow fetches: ``uses``, a checkout's ``repository``, a URL in ``run``."""
    found: set[str] = set()
    for node in _nodes(document):
        uses = node.get("uses")
        if isinstance(uses, str) and uses.split("/")[0].lower() in OWNERS:
            found.add("/".join(uses.split("@")[0].split("/")[:2]).lower())
        inputs = node.get("with")
        repository = inputs.get("repository") if isinstance(inputs, dict) else None
        if isinstance(repository, str) and repository not in _THIS_REPOSITORY:
            found.add(repository.lower())
        run = node.get("run")
        if isinstance(run, str):
            found |= _urls(run)
    return found


def _external_checkout_uses(document: object) -> list[str]:
    """Steps that run Core's external-checkout action."""
    return [str(node["uses"]) for node in _nodes(document) if "/checkout-external@" in str(node.get("uses"))]


def _workflow_files() -> list[Path]:
    files = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml"), *ROOT.glob(".github/actions/**/action.y*ml")])
    assert files, "no workflow was found"
    return files


def test_no_external_checkout_is_declared() -> None:
    assert not DECLARATION.exists(), "a public repository declares no external checkout (lane CEG-PUBLIC-TESTS)"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda path: path.name)
def test_a_workflow_fetches_public_repositories_only(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    document = yaml.safe_load(text)
    assert _external_checkout_uses(document) == []
    assert "L9_EXTERNAL_READ_TOKEN" not in text
    allowed = PUBLIC_REPOSITORIES | {repository for name, repository in RECORDED_EXCEPTIONS if name == path.name}
    assert _fetched(document) - allowed == set()


def test_the_recorded_exception_is_still_in_use() -> None:
    """The exception list only shrinks: an entry nothing uses is removed."""
    for name, repository in RECORDED_EXCEPTIONS:
        document = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
        assert repository in _fetched(document), name


def test_the_make_and_install_files_fetch_public_repositories_only() -> None:
    files = [ROOT / "Makefile", ROOT / "Repo.mk", *sorted((ROOT / "tools" / "deps").glob("*.sh"))]
    for path in files:
        assert _urls(path.read_text(encoding="utf-8")) - PUBLIC_REPOSITORIES == set(), path.name


def test_the_python_dependencies_come_from_public_repositories_only() -> None:
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    sources = manifest["tool"]["uv"]["sources"].values()
    assert _urls(" ".join(source.get("git", "") for source in sources)) - PUBLIC_REPOSITORIES == set()
    assert _urls((ROOT / "uv.lock").read_text(encoding="utf-8")) - PUBLIC_REPOSITORIES == set()


@pytest.mark.parametrize(
    "step",
    [
        {"uses": "actions/checkout@v4", "with": {"repository": "Quantum-L9/not-listed"}},
        {"uses": "actions/checkout@v4", "with": {"repository": "${{ inputs.repository }}"}},
        {"uses": "Quantum-L9/not-listed/.github/actions/x@v1"},
        {"run": "git clone --depth 1 https://github.com/Quantum-L9/not-listed.git x"},
        {"run": "git clone git@github.com:cryptoxdog/not-listed.git"},
    ],
)
def test_a_fetch_of_an_unlisted_repository_is_found(step: dict[str, Any]) -> None:
    assert _fetched({"jobs": {"j": {"steps": [step]}}}) - PUBLIC_REPOSITORIES


def test_a_use_of_the_external_checkout_action_is_found() -> None:
    step = {"uses": "Quantum-L9/l9-ci-core/.github/actions/checkout-external@0000000"}
    assert _external_checkout_uses({"jobs": {"j": {"steps": [step]}}}) == [step["uses"]]


def test_the_deep_plan_runs_one_catalog_and_fails_closed_on_its_services() -> None:
    deep = yaml.safe_load((WORKFLOWS / "deep-plan.yml").read_text(encoding="utf-8"))["jobs"]["deep"]
    assert set(deep["services"]) == {"neo4j", "postgres"}
    assert all("--health-cmd" in service["options"] for service in deep["services"].values())
    catalogs = [step for step in deep["steps"] if "make test-deep" in str(step.get("run")).splitlines()]
    assert len(catalogs) == 1
    # tests/conftest.py turns every skip under tests/integration into a failure under this flag.
    assert catalogs[0]["env"]["CEG_REQUIRE_INTEGRATION"] == "1"
    assert catalogs[0]["env"]["NEO4J_TEST_URI"]
    assert "export PACKET_STORE_TEST_DSN=" in catalogs[0]["run"]
    assert not any("continue-on-error" in step or "if" in step for step in deep["steps"])

    recipe = re.search(r"^test-deep:.*\n((?:\t.*\n)+)", (ROOT / "Repo.mk").read_text(encoding="utf-8"), re.MULTILINE)
    assert recipe, "Repo.mk has no test-deep recipe"
    assert recipe[1].count("-m pytest tests/ ") == 1
    assert "CEG_REQUIRE_INTEGRATION=1" in recipe[1]
