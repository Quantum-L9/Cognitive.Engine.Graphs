# ruff: noqa: S603 — only bash and the repository's own hook entries run, on
# files the test writes into a throwaway directory.
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, pre-commit]
owner: engine-team
status: active
--- /L9_META ---

CEG-PRECOMMIT-CI: the CI pre-commit job checks the files a pull request changes.

Four hooks passed in CI having read nothing (docs/ci/CI-DEDUP-CEG.md, Finding):
- ``block-fastapi-in-engine``, ``check-cypher-interpolation`` and
  ``terminology-guard`` read ``git diff --cached``;
- ``check-added-large-files`` kept only ``git diff --staged --diff-filter=A``.

A CI checkout stages nothing. Now the three take their file names from
pre-commit (``pass_filenames: true`` with a ``files:`` filter), the large-file
hook checks every file it is given (``--enforce-all``), and ci.yml runs
pre-commit with ``--from-ref <base> --to-ref <head>`` on pull requests.
Spec: docs/campaigns/last-mile-11-30-26/lanes/ceg-precommit-ci.md.

The hook entries are executed exactly as pre-commit spawns them (entry, args,
then the file names), on files written at test time. The planted violations
are built from fragments, so this module itself holds none of the strings the
hooks forbid.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
PRECOMMIT = ROOT / ".pre-commit-config.yaml"
RUN_STEP = "Run Pre-commit Hooks"
RG_STEP = "Require ripgrep for check-cypher-interpolation"
FILE_HOOKS = ("block-fastapi-in-engine", "check-cypher-interpolation", "terminology-guard")
STAGING_READS = ("--cached", "--staged")
# gitleaks' `protect --staged` would read nothing in CI too, but the job SKIPs
# it and the `security` job scans the commit range (CI-DEDUP-CEG Finding). The
# lane notes it and does not change it.
STAGING_EXEMPT = frozenset({"gitleaks"})

# Planted violations, assembled so no forbidden term appears in this file.
FASTAPI_IMPORT = "from fast" + "api import FastAPI\n"
UNSANITIZED_CYPHER = 'label = "F"\nq = f"MATCH (n:{' + 'label}) RETURN n"\n'
OPTIONAL_HINT = "x: Opt" + "ional[int] = None\n"
PRINT_CALL = "pri" + "nt(1)\n"
LIST_HINT = "x: Li" + "st[int] = []\n"
DICT_HINT = "x: Di" + "ct[str, int] = {}\n"
CLEAN = "x: int | None = None\n"


# ── what pre-commit and CI declare ───────────────────────────────────────────


def _hooks() -> dict[str, dict[str, Any]]:
    doc = yaml.safe_load(PRECOMMIT.read_text(encoding="utf-8"))
    return {hook["id"]: hook for repo in doc["repos"] for hook in repo["hooks"]}


def _steps() -> list[dict[str, Any]]:
    doc = yaml.safe_load(CI.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = doc["jobs"]["precommit"]["steps"]
    return steps


def _step(name: str) -> dict[str, Any]:
    found = [step for step in _steps() if step.get("name") == name]
    assert len(found) == 1, f"precommit job has {len(found)} step(s) named {name!r}"
    return found[0]


def _selected(hook_id: str, path: str) -> bool:
    """Whether pre-commit hands ``path`` to the hook (its ``files`` / ``exclude``)."""
    hook = _hooks()[hook_id]
    exclude = hook.get("exclude")
    return bool(re.search(hook.get("files", ""), path)) and not (exclude and re.search(exclude, path))


def _run(tmp_path: Path, hook_id: str, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Write ``files`` and run the hook as pre-commit does: entry, args, then file names."""
    for rel, body in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    names = [rel for rel in files if _selected(hook_id, rel)]
    assert names, f"{hook_id} would be handed none of {sorted(files)}"
    hook = _hooks()[hook_id]
    argv = shlex.split(hook["entry"]) + list(hook.get("args", [])) + names
    return subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)


def _needs_rg(hook_id: str) -> None:
    # check-cypher-interpolation exits 0 when rg is absent (its local
    # behaviour, kept); CI installs rg first (RG_STEP). Only a test host
    # without rg cannot execute this hook's rule.
    if hook_id == "check-cypher-interpolation" and shutil.which("rg") is None:
        pytest.skip("rg is not installed on this test host; CI's precommit job requires it")


# ── no hook reads the staging area ───────────────────────────────────────────


def test_no_hook_entry_reads_the_staging_area() -> None:
    for hook_id, hook in _hooks().items():
        if hook_id in STAGING_EXEMPT:
            continue
        text = " ".join([str(hook.get("entry", "")), *map(str, hook.get("args", []))])
        for read in STAGING_READS:
            assert read not in text, f"{hook_id} reads the staging area ({read})"


@pytest.mark.parametrize("hook_id", FILE_HOOKS)
def test_the_hook_takes_file_names(hook_id: str) -> None:
    hook = _hooks()[hook_id]
    assert hook["pass_filenames"] is True
    assert hook["files"]
    assert '"$@"' in hook["entry"]
    # pre-commit appends the file names after the entry: the trailing `--` is
    # bash's $0, so every name reaches "$@".
    assert shlex.split(hook["entry"])[-1] == "--"


def test_the_large_file_hook_checks_every_file_it_is_given() -> None:
    assert _hooks()["check-added-large-files"]["args"] == ["--maxkb=1000", "--enforce-all"]


# ── each hook fails on a planted violation and passes without it ─────────────


BAD: dict[str, dict[str, str]] = {
    "block-fastapi-in-engine": {"engine/bad_api.py": FASTAPI_IMPORT},
    "check-cypher-interpolation": {"engine/bad_cypher.py": UNSANITIZED_CYPHER},
    "terminology-guard": {"engine/bad_terms.py": OPTIONAL_HINT},
}


@pytest.mark.parametrize("hook_id", FILE_HOOKS)
def test_each_hook_fails_on_a_planted_violation(tmp_path: Path, hook_id: str) -> None:
    _needs_rg(hook_id)
    result = _run(tmp_path, hook_id, {**BAD[hook_id], "engine/good.py": CLEAN})
    assert result.returncode != 0, result


@pytest.mark.parametrize("hook_id", FILE_HOOKS)
def test_each_hook_passes_without_it(tmp_path: Path, hook_id: str) -> None:
    _needs_rg(hook_id)
    result = _run(tmp_path, hook_id, {"engine/good.py": CLEAN})
    assert result.returncode == 0, result


@pytest.mark.parametrize("term", [PRINT_CALL, OPTIONAL_HINT, LIST_HINT, DICT_HINT])
def test_terminology_guard_keeps_every_term(tmp_path: Path, term: str) -> None:
    assert _run(tmp_path, "terminology-guard", {"tests/t.py": term}).returncode != 0


def test_the_rules_keep_their_scope() -> None:
    # FastAPI: engine/ only (handlers.py allowed by the entry); terminology:
    # engine/ and tests/; Cypher: any Python file.
    assert _selected("block-fastapi-in-engine", "engine/x.py")
    assert not _selected("block-fastapi-in-engine", "chassis/x.py")
    assert _selected("terminology-guard", "tests/unit/x.py")
    assert not _selected("terminology-guard", "tools/x.py")
    assert _selected("check-cypher-interpolation", "tools/x.py")
    assert not _selected("check-cypher-interpolation", "docs/x.md")


def test_fastapi_stays_allowed_in_handlers(tmp_path: Path) -> None:
    result = _run(tmp_path, "block-fastapi-in-engine", {"engine/handlers.py": FASTAPI_IMPORT})
    assert result.returncode == 0, result


def test_cypher_in_a_test_path_or_sanitized_passes(tmp_path: Path) -> None:
    _needs_rg("check-cypher-interpolation")
    sanitized = "from engine.utils.security import sanitize_label\n" + UNSANITIZED_CYPHER
    result = _run(
        tmp_path,
        "check-cypher-interpolation",
        {"engine/sanitized.py": sanitized, "engine/test_helper.py": UNSANITIZED_CYPHER},
    )
    assert result.returncode == 0, result


# ── CI hands the hooks the pull request's changed files ──────────────────────


def test_pull_requests_run_on_the_base_to_head_range() -> None:
    extra = " ".join(_step(RUN_STEP)["with"]["extra_args"].split())
    assert extra == (
        "${{ github.event_name == 'pull_request' "
        "&& format('--from-ref {0} --to-ref {1}', github.event.pull_request.base.sha, "
        "github.event.pull_request.head.sha) "
        "|| '--all-files' }}"
    )


def test_the_job_requires_rg_before_the_hooks_run() -> None:
    names = [step.get("name") for step in _steps()]
    assert names.index(RG_STEP) < names.index(RUN_STEP)
    rg = _step(RG_STEP)["run"]
    assert "ripgrep" in rg
    assert "command -v rg" in rg


def test_the_checkout_has_the_history_the_range_needs() -> None:
    checkout = _steps()[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0
