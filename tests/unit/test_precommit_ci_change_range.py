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

CEG-PRECOMMIT-CI: the CI pre-commit job checks the change range it reports on.

Four hooks read the staging area (``git diff --cached``):
- ``block-fastapi-in-engine``;
- ``check-cypher-interpolation``;
- ``terminology-guard``;
- ``check-added-large-files``, through pre-commit-hooks' added-file filter.

On a plain CI checkout nothing is staged, so they passed without reading a
file (docs/ci/CI-DEDUP-CEG.md, Finding). ci.yml's ``precommit`` job now stages
the change range first (``git reset --soft <base>``), and leaves every hook
entry untouched, so local behaviour is unchanged. Spec:
docs/campaigns/last-mile-11-30-26/lanes/ceg-precommit-ci.md.

These tests execute the staging step's own ``run:`` script from ci.yml and the
hook entries from .pre-commit-config.yaml, both unmodified, in throwaway git
repositories. Each hook must fail on a deliberately bad changed file once the
range is staged, must pass on a clean change, and must have passed on the
plain checkout: that last fact is the vacuous pass being fixed.
"""

# ruff: noqa: S603 — only git, bash and the repository's own ci.yml step and hook
# entries run, inside a throwaway repository.
from __future__ import annotations

import hashlib
import json
import os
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
STAGE_STEP = "Stage the change range for the staging-area hooks"
RG_STEP = "Require ripgrep for check-cypher-interpolation"
RUN_STEP = "Run Pre-commit Hooks"
RANGE_HOOKS = (
    "block-fastapi-in-engine",
    "check-cypher-interpolation",
    "terminology-guard",
    "check-added-large-files",
)
# sha256 of the four hooks' definitions, in RANGE_HOOKS order, as on main
# 1e2df883 (json, sorted keys): the lane changes CI only, never a hook's entry
# or arguments.
RANGE_HOOKS_DIGEST = "47bddca96f1bf8a570e0d76aaa340f325054eba7fd98e10ee224762fb6d08570"
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"


# ── what CI and pre-commit declare ───────────────────────────────────────────


def _jobs() -> dict[str, Any]:
    doc = yaml.safe_load(CI.read_text(encoding="utf-8"))
    jobs: dict[str, Any] = doc["jobs"]
    return jobs


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _jobs()["precommit"]["steps"]
    return steps


def _step(name: str) -> dict[str, Any]:
    found = [step for step in _steps() if step.get("name") == name]
    assert len(found) == 1, f"precommit job has {len(found)} step(s) named {name!r}"
    return found[0]


def _hooks() -> dict[str, dict[str, Any]]:
    doc = yaml.safe_load(PRECOMMIT.read_text(encoding="utf-8"))
    return {hook["id"]: hook for repo in doc["repos"] for hook in repo["hooks"]}


# ── a throwaway repository and the CI step run inside it ─────────────────────


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run([GIT, *args], cwd=repo, capture_output=True, text=True, check=True, timeout=60)
    return out.stdout.strip()


def _commit(repo: Path, files: dict[str, str | bytes], message: str) -> str:
    for rel, body in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            path.write_bytes(body)
        else:
            path.write_text(body, encoding="utf-8")
    _git(repo, "add", "--", *files)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path) -> tuple[Path, str]:
    """A repository whose main holds one clean engine module; returns (repo, base sha)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "ci@example.invalid")
    _git(repo, "config", "user.name", "ci")
    _git(repo, "config", "commit.gpgsign", "false")
    base = _commit(repo, {"engine/__init__.py": '"""engine."""\n'}, "base")
    return repo, base


def _pull_request(tmp_path: Path, files: dict[str, str | bytes]) -> tuple[Path, str]:
    """A PR adding ``files``, checked out as GitHub's test merge commit; returns (repo, base)."""
    repo, base = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    _commit(repo, files, "pr")
    _git(repo, "checkout", "-q", "main")
    # main moves on after the PR branched: the range must still be the PR's own.
    _commit(repo, {"engine/later.py": '"""later on main."""\n'}, "main moves")
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", "feature")
    _git(repo, "checkout", "-q", "--detach", "HEAD")
    return repo, base


def _stage(repo: Path, tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run ci.yml's staging step script, unmodified, as Actions would (bash -e)."""
    github_env = tmp_path / "github_env"
    github_env.touch()
    script = _step(STAGE_STEP)["run"]
    return subprocess.run(
        [BASH, "-e", "-c", script],
        cwd=repo,
        env={
            **os.environ,
            "GITHUB_ENV": str(github_env),
            "EVENT_NAME": "",
            "PR_BASE_SHA": "",
            "PUSH_BEFORE_SHA": "",
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _hook(repo: Path, hook_id: str) -> subprocess.CompletedProcess[str]:
    """Run a ``pass_filenames: false`` hook's entry exactly as pre-commit spawns it."""
    hook = _hooks()[hook_id]
    assert hook.get("pass_filenames") is False, hook_id
    argv = shlex.split(hook["entry"]) + list(hook.get("args", []))
    return subprocess.run(argv, cwd=repo, capture_output=True, text=True, timeout=60, check=False)


def _staged_added(repo: Path) -> list[str]:
    """pre-commit-hooks v4.5.0 util.added_files(): what check-added-large-files keeps."""
    out = _git(repo, "diff", "--staged", "--name-only", "--diff-filter=A")
    return out.splitlines() if out else []


BAD = {
    "block-fastapi-in-engine": {"engine/bad_api.py": "from fastapi import FastAPI\n"},
    "check-cypher-interpolation": {"engine/bad_cypher.py": 'label = "Facility"\nq = f"MATCH (n:{label}) RETURN n"\n'},
    "terminology-guard": {"engine/bad_terms.py": "x: Optional[int] = None\n"},
}
CLEAN = {"engine/good.py": "x: int | None = None\n"}


def _needs_rg(hook_id: str) -> None:
    # check-cypher-interpolation exits 0 when rg is absent (its local
    # behaviour, kept). CI installs rg before the hooks run (RG_STEP), so only
    # a test host without rg cannot execute this hook's rule.
    if hook_id == "check-cypher-interpolation" and shutil.which("rg") is None:
        pytest.skip("rg is not installed on this test host; CI's precommit job requires it")


# ── the defect, reproduced ───────────────────────────────────────────────────


@pytest.mark.parametrize("hook_id", sorted(BAD))
def test_a_plain_checkout_passes_the_bad_change_vacuously(tmp_path: Path, hook_id: str) -> None:
    _needs_rg(hook_id)
    repo, _ = _pull_request(tmp_path, BAD[hook_id])
    result = _hook(repo, hook_id)
    assert result.returncode == 0, result


def test_a_plain_checkout_selects_no_added_file(tmp_path: Path) -> None:
    repo, _ = _pull_request(tmp_path, {"big.bin": b"\0" * 1_100_000})
    assert _staged_added(repo) == []


# ── the fix: each hook fails on a bad change, passes on a clean one ─────────


@pytest.mark.parametrize("hook_id", sorted(BAD))
def test_each_hook_fails_on_a_bad_pull_request(tmp_path: Path, hook_id: str) -> None:
    _needs_rg(hook_id)
    repo, base = _pull_request(tmp_path, BAD[hook_id])
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA=base)
    assert staged.returncode == 0, staged
    result = _hook(repo, hook_id)
    assert result.returncode != 0, result


@pytest.mark.parametrize("hook_id", sorted(BAD))
def test_each_hook_passes_on_a_clean_pull_request(tmp_path: Path, hook_id: str) -> None:
    _needs_rg(hook_id)
    repo, base = _pull_request(tmp_path, CLEAN)
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA=base)
    assert staged.returncode == 0, staged
    result = _hook(repo, hook_id)
    assert result.returncode == 0, result


def test_the_range_is_the_pull_request_s_own_change(tmp_path: Path) -> None:
    repo, base = _pull_request(tmp_path, BAD["terminology-guard"])
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA=base)
    assert staged.returncode == 0, staged
    # Not main's later commit, and the tree is untouched.
    assert _git(repo, "diff", "--cached", "--name-only").splitlines() == ["engine/bad_terms.py"]
    assert _git(repo, "status", "--porcelain", "--untracked-files=no").splitlines() == ["A  engine/bad_terms.py"]


def test_large_file_selection_sees_the_added_file(tmp_path: Path) -> None:
    repo, base = _pull_request(tmp_path, {"big.bin": b"\0" * 1_100_000})
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA=base)
    assert staged.returncode == 0, staged
    assert _staged_added(repo) == ["big.bin"]
    assert _hooks()["check-added-large-files"]["args"] == ["--maxkb=1000"]


def test_a_non_merge_checkout_uses_the_merge_base(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    _commit(repo, BAD["block-fastapi-in-engine"], "pr")
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA=base)
    assert staged.returncode == 0, staged
    assert _hook(repo, "block-fastapi-in-engine").returncode != 0


def test_a_push_stages_the_pushed_range(tmp_path: Path) -> None:
    repo, before = _repo(tmp_path)
    _commit(repo, BAD["block-fastapi-in-engine"], "pushed")
    staged = _stage(repo, tmp_path, EVENT_NAME="push", PUSH_BEFORE_SHA=before)
    assert staged.returncode == 0, staged
    assert _hook(repo, "block-fastapi-in-engine").returncode != 0


# ── no range: skipped, never a vacuous pass; an unresolvable base fails ──────


@pytest.mark.parametrize(
    "env",
    [
        {"EVENT_NAME": "workflow_dispatch"},
        {"EVENT_NAME": "push", "PUSH_BEFORE_SHA": "0" * 40},
        {"EVENT_NAME": "push", "PUSH_BEFORE_SHA": ""},
    ],
    ids=["dispatch", "push-new-branch", "push-no-before"],
)
def test_without_a_range_the_four_hooks_are_skipped(tmp_path: Path, env: dict[str, str]) -> None:
    repo, _ = _repo(tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    staged = _stage(repo, tmp_path, **env)
    assert staged.returncode == 0, staged
    assert _git(repo, "rev-parse", "HEAD") == head
    lines = (tmp_path / "github_env").read_text(encoding="utf-8").splitlines()
    assert lines == ["PRECOMMIT_RANGE_SKIP=," + ",".join(RANGE_HOOKS)], lines
    assert "::warning" in staged.stdout


def test_an_unresolvable_pull_request_base_fails_closed(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    _commit(repo, CLEAN, "pr")
    staged = _stage(repo, tmp_path, EVENT_NAME="pull_request", PR_BASE_SHA="f" * 40)
    assert staged.returncode != 0, staged


def test_a_push_with_an_unknown_before_fails_closed(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    staged = _stage(repo, tmp_path, EVENT_NAME="push", PUSH_BEFORE_SHA="e" * 40)
    assert staged.returncode != 0, staged


# ── the job's shape ──────────────────────────────────────────────────────────


def test_the_job_stages_and_requires_rg_before_the_hooks_run() -> None:
    names = [step.get("name") for step in _steps()]
    run = names.index(RUN_STEP)
    assert names.index(STAGE_STEP) < run
    assert names.index(RG_STEP) < run
    rg = _step(RG_STEP)["run"]
    assert "ripgrep" in rg
    assert "command -v rg" in rg


def test_the_stage_step_reads_the_event_from_github() -> None:
    env = _step(STAGE_STEP)["env"]
    assert env == {
        "EVENT_NAME": "${{ github.event_name }}",
        "PR_BASE_SHA": "${{ github.event.pull_request.base.sha }}",
        "PUSH_BEFORE_SHA": "${{ github.event.before }}",
    }


def test_the_hooks_still_run_on_all_files_with_the_range_skip_appended() -> None:
    step = _step(RUN_STEP)
    extra = (step.get("with") or {}).get("extra_args", "--all-files")
    assert "--all-files" in extra
    skip = step["env"]["SKIP"]
    assert skip.endswith("${{ env.PRECOMMIT_RANGE_SKIP }}"), skip
    for hook_id in RANGE_HOOKS:
        assert hook_id not in skip.replace("${{ env.PRECOMMIT_RANGE_SKIP }}", ""), hook_id


def test_no_hook_definition_changed() -> None:
    hooks = _hooks()
    found = [hooks[hook_id] for hook_id in RANGE_HOOKS]
    digest = hashlib.sha256(json.dumps(found, sort_keys=True).encode("utf-8")).hexdigest()
    assert digest == RANGE_HOOKS_DIGEST
