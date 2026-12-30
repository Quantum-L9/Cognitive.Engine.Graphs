"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test, ci]
tags: [test, unit, ci, workflows]
owner: engine-team
status: active
--- /L9_META ---

CI-DEDUP-CEG: no check runs twice for one pull-request head.

On a pull request into the default branch, Core's required Analyze (central
Core), CodeQL and Biome jobs run what these local jobs ran. Each removal is a
job-level condition that skips only that case; push, dispatch and pull requests
into any other base (stacked lanes) still run the local job, because Core does
not. Spec and proving job ids: docs/ci/CI-DEDUP-CEG.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
SPEC = ROOT / "docs" / "ci" / "CI-DEDUP-CEG.md"

SKIP_DEFAULT_BASE_PR = (
    "github.event_name != 'pull_request' || "
    "github.event.pull_request.base.ref != github.event.repository.default_branch"
)

#: (workflow, job id) -> the Core job id and the local job id on PR #639 head ac897bc8.
REMOVED = {
    ("l9-lint-test.yml", "lint"): ("143057184993", "143057184026"),
    ("contracts.yml", "action-refs"): ("143057184993", "143057185391"),
    ("contracts.yml", "contract-files"): ("143057184993", "143057185386"),
    ("contracts.yml", "contract-scan"): ("143057184993", "143057185004"),
    ("contracts.yml", "meta-headers"): ("143057184993", "143057185530"),
    ("ci.yml", "scorecard"): ("143057188837", "143057185903"),
}
CODEQL_PROOF = ("143057185000", "143057183751")
PRECOMMIT_JOB = "143057618794"
DEFAULT = "main"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(document: dict) -> dict:
    # YAML 1.1 reads the bare key `on` as boolean True.
    return document.get("on", document.get(True))


def _value(term: str, event: str, base: str | None) -> str:
    context = {
        "github.event_name": event,
        "github.event.pull_request.base.ref": base or "",
        "github.event.repository.default_branch": DEFAULT,
    }
    term = term.strip()
    if term.startswith("'") and term.endswith("'"):
        return term[1:-1]
    return context[term]


def _evaluate(condition: str, event: str, base: str | None = None) -> bool:
    """Evaluate the one expression shape used here: `a != b || c != d`."""
    result = False
    for clause in condition.split("||"):
        left, right = clause.split("!=")
        result = result or _value(left, event, base) != _value(right, event, base)
    return result


def test_the_evaluator_reads_the_condition() -> None:
    assert _evaluate("github.event_name != 'pull_request'", "push")
    assert not _evaluate("github.event_name != 'pull_request'", "pull_request", DEFAULT)


@pytest.mark.parametrize(("workflow", "job"), sorted(REMOVED))
def test_each_removed_job_skips_only_a_pull_request_into_the_default_branch(workflow: str, job: str) -> None:
    condition = _workflow(workflow)["jobs"][job]["if"]
    assert condition == SKIP_DEFAULT_BASE_PR
    assert not _evaluate(condition, "pull_request", DEFAULT), "Core runs it here"
    assert _evaluate(condition, "pull_request", "lane/stacked-base"), "Core does not run on a stacked base"
    assert _evaluate(condition, "pull_request", "develop")
    for event in ("push", "workflow_dispatch", "schedule"):
        assert _evaluate(condition, event), event


def test_the_skips_are_exactly_the_removed_jobs() -> None:
    """Nothing kept (Semgrep, Sonar, gitleaks, the SDK lock check, ...) carries the skip."""
    carrying = set()
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        jobs = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("jobs") or {}
        for job_id, job in jobs.items():
            if SKIP_DEFAULT_BASE_PR in str((job or {}).get("if", "")):
                carrying.add((path.name, job_id))
            for step in (job or {}).get("steps") or []:
                assert SKIP_DEFAULT_BASE_PR not in str(step.get("if", "")), (path.name, job_id)
    assert carrying == set(REMOVED)


def test_the_removed_jobs_keep_their_names_and_triggers() -> None:
    names = {
        ("l9-lint-test.yml", "lint"): "Lint and Type Check",
        ("contracts.yml", "action-refs"): "Validate Action References",
        ("contracts.yml", "contract-files"): "Verify Contract Files Exist",
        ("contracts.yml", "contract-scan"): "Scan for Contract Violations",
        ("contracts.yml", "meta-headers"): "Verify L9_META Headers",
        ("ci.yml", "scorecard"): "OpenSSF Scorecard",
    }
    for (workflow, job), name in names.items():
        assert _workflow(workflow)["jobs"][job]["name"] == name
    for workflow in ("l9-lint-test.yml", "contracts.yml"):
        assert "pull_request" in _triggers(_workflow(workflow)), workflow


def test_no_workflow_calls_a_reusable_workflow_of_the_ci_sdk() -> None:
    """The SDK keeps its Biome workflow for itself since 2026-10-15; Core runs the check for consumers."""
    callers = [p.name for p in WORKFLOWS.glob("*.y*ml") if "l9-ci-sdk/.github/workflows/" in p.read_text("utf-8")]
    assert callers == []


def test_ci_gate_does_not_require_the_skipped_scorecard() -> None:
    gate = _workflow("ci.yml")["jobs"]["ci-gate"]["steps"][0]["run"]
    assert 'needs.scorecard.result }}" != "success"' not in gate


def test_supply_chain_keeps_the_sarif_uploading_scorecard_on_pull_requests() -> None:
    document = _workflow("supply-chain.yml")
    assert _triggers(document)["pull_request"]["branches"][0] == DEFAULT
    steps = document["jobs"]["scorecard"]["steps"]
    assert any("ossf/scorecard-action@" in str(step.get("uses", "")) for step in steps)
    assert any("codeql-action/upload-sarif@" in str(step.get("uses", "")) for step in steps)
    assert "if" not in document["jobs"]["scorecard"]


def test_codeql_runs_on_push_and_schedule_but_not_on_pull_requests() -> None:
    triggers = _triggers(_workflow("codeql.yml"))
    assert "pull_request" not in triggers
    assert "pull_request_target" not in triggers
    assert triggers["push"] == {"branches": ["main"]}
    assert triggers["schedule"]


def test_the_conditional_checks_stay_because_ci_pre_commit_does_not_check_them() -> None:
    """Master rule: a hook is not a CI gate unless a CI job runs it on the same head.

    When #644 landed, block-fastapi-in-engine and terminology-guard read
    `git diff --cached`; under ci.yml's `pre-commit run --all-files` nothing
    was staged, so both passed having read no file. CEG-PRECOMMIT-CI (#645)
    made them take their file names and gave ci.yml's pre-commit job the pull
    request's base...head range, so they now check the PR's changed files.
    check-yaml is a parse check that excludes `.github/*.yml`; YAML Validation
    is yamllint with its own rules. None of the three local checks is removed:
    compliance.yml and terminology-guard.yml also run on push and on every
    base, and removing them is no part of either lane.
    """
    hooks = {
        hook["id"]: hook
        for repo in yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))["repos"]
        for hook in repo["hooks"]
    }
    # CEG-PRECOMMIT-CI (#645): the hooks take their file names, and ci.yml's
    # pre-commit job hands them the pull request's base...head range.
    for hook in ("block-fastapi-in-engine", "terminology-guard"):
        assert "git diff --cached" not in hooks[hook]["entry"], hook
        assert hooks[hook]["pass_filenames"] is True, hook
        assert '"$@"' in hooks[hook]["entry"], hook
    precommit_run = next(
        step for step in _workflow("ci.yml")["jobs"]["precommit"]["steps"] if step.get("name") == "Run Pre-commit Hooks"
    )
    assert "--from-ref" in precommit_run["with"]["extra_args"]
    assert r"\.github/.*\.yml" in hooks["check-yaml"]["exclude"]

    compliance = _workflow("compliance.yml")["jobs"]["compliance"]
    assert "if" not in compliance
    assert any("from fastapi import" in str(step.get("run", "")) for step in compliance["steps"])
    assert "pull_request" in _triggers(_workflow("compliance.yml"))

    quality = _workflow("ci-quality.yml")["jobs"]["yaml-validate"]
    assert "if" not in quality
    assert any("yamllint" in str(step.get("run", "")) for step in quality["steps"])

    terminology = _workflow("terminology-guard.yml")
    assert _triggers(terminology)["pull_request"] is None, "every base, stacked ones included"
    assert "if" not in terminology["jobs"]["check-terminology"]


def _hooks() -> dict[str, dict]:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    return {hook["id"]: hook for repo in config["repos"] for hook in repo["hooks"]}


#: The hooks CEG-PRECOMMIT-CI (#645) took off the staging area, with what the
#: Finding's fixed-state table must cite for each.
FIXED_BY_PRECOMMIT_CI = {
    "block-fastapi-in-engine": "pass_filenames: true",
    "check-cypher-interpolation": "pass_filenames: true",
    "terminology-guard": "pass_filenames: true",
    "check-added-large-files": "--enforce-all",
}


def _hook_lines(hook_id: str) -> str:
    """`.pre-commit-config.yaml:<first>-<last>`: the hook's definition as the file holds it now.

    It runs from the hook's `- id:` line to the line before the next blank
    line, comment, hook or repo.
    """
    lines = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8").splitlines()
    first = next(n for n, line in enumerate(lines, 1) if line.strip() == f"- id: {hook_id}")
    last = first
    for line in lines[first:]:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "- id:", "- repo:")):
            break
        last += 1
    return f".pre-commit-config.yaml:{first}-{last}"


def _ci_line(text: str) -> str:
    """`.github/workflows/ci.yml:<n>`: the first line of ci.yml holding ``text``."""
    lines = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8").splitlines()
    return f".github/workflows/ci.yml:{next(n for n, line in enumerate(lines, 1) if text in line)}"


def test_the_finding_lists_every_hook_that_reads_only_the_staging_area() -> None:
    """These hooks pass in ci.yml's pre-commit job without reading a file (spec "Finding").

    A hook that lands on this list, or leaves it, must update the Finding table.
    CEG-PRECOMMIT-CI (#645) took four of the five off it; only gitleaks, which
    the job SKIPs, still reads the staging area. The Finding's fixed-state table
    must cite each of the four at its current `.pre-commit-config.yaml` lines,
    with what fixed it, and the ci.yml line that hands pull requests their range.
    """
    staged_only = set()
    for hook_id, hook in _hooks().items():
        entry = " ".join([str(hook.get("entry", "")), *map(str, hook.get("args", []))])
        if "git diff --cached" in entry or "--staged" in entry:
            staged_only.add(hook_id)
    # check-added-large-files filters to `git diff --staged` inside the
    # pre-commit-hooks package unless --enforce-all is given.
    if "--enforce-all" not in _hooks()["check-added-large-files"].get("args", []):
        staged_only.add("check-added-large-files")
    assert staged_only == {"gitleaks"}
    spec = SPEC.read_text(encoding="utf-8")
    for hook_id in staged_only:
        assert f"`{hook_id}`" in spec, hook_id
    assert "CEG-PRECOMMIT-CI" in spec
    # Each fixed hook: one Finding table row names it, its current lines and its fix.
    rows = [line for line in spec.splitlines() if line.startswith("|")]
    for hook_id, fix in FIXED_BY_PRECOMMIT_CI.items():
        cited = [row for row in rows if f"`{hook_id}`" in row and f"`{_hook_lines(hook_id)}`" in row and fix in row]
        assert cited, (hook_id, _hook_lines(hook_id), fix)
    assert f"`{_ci_line('extra_args:')}`" in spec
    assert "--from-ref" in spec


def test_the_spec_cites_both_proving_jobs_for_every_removal() -> None:
    spec = SPEC.read_text(encoding="utf-8")
    for core, local in [*REMOVED.values(), CODEQL_PROOF]:
        assert core in spec, core
        assert local in spec, local
    assert PRECOMMIT_JOB in spec
    assert "PR-time gates before / after" in spec
