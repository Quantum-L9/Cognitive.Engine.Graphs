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

Witnesses that a workflow does not run twice for one commit under review.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _document_triggers(document: object) -> object:
    if not isinstance(document, dict):
        return None
    # YAML 1.1 reads the bare key `on` as boolean True.
    return document.get("on", document.get(True))


def _triggers(name: str) -> dict:
    document = yaml.safe_load((WORKFLOWS / name).read_text())
    triggers = _document_triggers(document)
    return triggers if isinstance(triggers, dict) else {}


# workflow_call-only acceptance producers re-run CEG checks when another
# repository calls them. They never run on pull_request or push, so they
# are not a second owner of a local check.
WORKFLOW_CALL_EVENT = "workflow_call"


def _is_local_check_workflow(document: object) -> bool:
    """True when the workflow can run as a local pull-request or push check."""
    triggers = _document_triggers(document)
    if isinstance(triggers, str):
        return triggers != WORKFLOW_CALL_EVENT
    if isinstance(triggers, list):
        events = {str(item) for item in triggers}
        return bool(events - {WORKFLOW_CALL_EVENT})
    if not isinstance(triggers, dict):
        return True
    events = {str(event) for event in triggers}
    return bool(events - {WORKFLOW_CALL_EVENT})


def test_contracts_push_runs_only_on_main() -> None:
    """An unfiltered push trigger ran every contracts job twice per commit on a PR branch."""
    triggers = _triggers("contracts.yml")
    # No branch or path filter: every PR, whatever its base, still runs the contract jobs.
    assert "pull_request" in triggers
    assert not triggers["pull_request"]
    assert triggers["push"] == {"branches": ["main"]}


def _repository_files() -> list[str]:
    """Tracked files only: an untracked local file must not satisfy a filter that a clean checkout fails."""
    git = shutil.which("git")
    assert git, "git is required to list tracked files"
    listing = subprocess.run([git, "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True)  # noqa: S603
    return [name for name in listing.stdout.decode().split("\0") if name]


def _glob_regex(pattern: str) -> re.Pattern[str]:
    """GitHub filter glob, matched against whole file paths.

    `**` crosses `/`; `*` does not. `?` and `+` apply to the preceding character
    (zero or one, one or more). `[...]` is a character class.
    """
    tokens: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            tokens.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            tokens.append(".*")
            i += 2
        elif pattern[i] == "*":
            tokens.append("[^/]*")
            i += 1
        elif pattern[i] in "?+" and tokens:
            tokens[-1] = f"(?:{tokens[-1]}){pattern[i]}"
            i += 1
        elif pattern[i] == "[" and "]" in pattern[i + 1 :]:
            end = pattern.index("]", i + 1)
            tokens.append(pattern[i : end + 1])
            i = end + 1
        else:
            tokens.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(tokens) + r"\Z")


def _selected(patterns: list[str], file: str) -> bool:
    """Apply the patterns in order, as GitHub does: a later `!pattern` excludes, a later pattern re-includes."""
    selected = False
    for pattern in patterns:
        negated = pattern.startswith("!")
        if _glob_regex(pattern[1:] if negated else pattern).match(file):
            selected = not negated
    return selected


def test_path_filter_matcher_follows_github_semantics() -> None:
    assert _selected(["docs/**"], "docs/a/b.md")
    assert not _selected(["docs"], "docs/a.md"), "a directory name does not match the files in it"
    assert not _selected(["docs/*"], "docs/a/b.md"), "a single * does not cross /"
    assert _selected(["**/*.py"], "engine/x.py")
    assert _selected(["**/*.py"], "x.py")
    assert _selected(["**.py"], "x.py"), "**.py is accepted by GitHub and matches at any depth"
    assert _selected(["**.py"], "engine/x.py")
    assert not _selected(["docs/**", "!docs/**"], "docs/a.md"), "a later negation excludes"
    assert _selected(["docs/**", "!docs/**", "docs/a.md"], "docs/a.md"), "a later pattern re-includes"
    assert _selected(["tests/[u]nit/**"], "tests/unit/x.py"), "[...] is a character class"
    assert _selected(["tests/uni?t/**"], "tests/unit/x.py"), "? makes the preceding character optional"
    assert _selected(["tests/uni?t/**"], "tests/unt/x.py")
    assert _selected(["tests/unit+/**"], "tests/unittt/x.py"), "+ repeats the preceding character"
    assert not _selected(["tests/unit+/**"], "tests/uni/x.py")


def test_no_workflow_has_a_path_filter_that_can_never_match() -> None:
    """dev-layer-gmp.yml filtered on two paths that never existed, so it never ran a test."""
    files = _repository_files()
    dead = []
    workflows = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    for path in workflows:
        triggers = _triggers(path.name) or {}
        if not isinstance(triggers, dict):
            continue
        for event, config in triggers.items():
            patterns = config.get("paths") if isinstance(config, dict) else None
            if patterns and not any(_selected(patterns, file) for file in files):
                dead.append(f"{path.name}:{event}")
    assert dead == []


# One local owner per check. The required Analyze (central Core) job runs the
# same Repo.mk leaves (`make validate`, `make check`) on every pull request.
LOCAL_OWNERS = {
    "ruff check": "l9-lint-test.yml",
    "ruff format --check": "l9-lint-test.yml",
    "mypy engine/": "l9-lint-test.yml",
    "tools/contract_scanner.py": "contracts.yml",
    "tools/verify_contracts.py": "contracts.yml",
    "tools/l9_meta_injector.py": "contracts.yml",
    "tools/check_action_refs.py": "contracts.yml",
}


# Not a second owner: lint-autofix.yml rewrites main and opens a fix PR.
NOT_CHECK_OWNERS = {"lint-autofix.yml"}


def _run_commands(document: object) -> list[str]:
    """Every step's `run` script, comment lines dropped and whitespace collapsed.

    Step names, `uses:` and comments are not commands, so they never count.
    """
    commands: list[str] = []
    jobs = document.get("jobs") if isinstance(document, dict) else None
    for job in (jobs or {}).values():
        for step in (job or {}).get("steps") or []:
            run = step.get("run") if isinstance(step, dict) else None
            if not isinstance(run, str):
                continue
            lines = (line for line in run.splitlines() if not line.lstrip().startswith("#"))
            commands.append(" ".join(" ".join(lines).split()))
    return commands


def _runs(document: object, command: str) -> bool:
    """True when a `run` script invokes `command` as whole tokens."""
    wanted = " ".join(command.split())
    return any(f" {wanted} " in f" {script} " for script in _run_commands(document))


def test_owner_detection_reads_run_commands_only() -> None:
    def workflow(step: dict) -> dict:
        return {"jobs": {"j": {"steps": [step]}}}

    assert _runs(workflow({"run": "ruff  check ."}), "ruff check"), "extra whitespace is still ruff check"
    assert _runs(workflow({"run": "set -e\nruff check .\n"}), "ruff check")
    assert not _runs(workflow({"name": "ruff check", "run": "echo hi"}), "ruff check"), "a step name is not a command"
    assert not _runs(workflow({"run": "# ruff check\necho hi"}), "ruff check"), "a comment is not a command"
    assert not _runs(workflow({"run": "ruff checkout"}), "ruff check"), "tokens match whole"


def test_workflow_call_only_is_not_a_local_check_owner() -> None:
    called = {
        "on": {"workflow_call": {"inputs": {"ceg_revision": {"required": True}}}},
        "jobs": {"accept": {"steps": [{"run": "python tools/contract_scanner.py"}]}},
    }
    local = {
        True: {"pull_request": None, "push": {"branches": ["main"]}},
        "jobs": {"scan": {"steps": [{"run": "python tools/contract_scanner.py"}]}},
    }
    mixed = {"on": {"workflow_call": {}, "pull_request": None}, "jobs": {}}
    assert not _is_local_check_workflow(called)
    assert _is_local_check_workflow(local)
    assert _is_local_check_workflow(mixed)
    assert _runs(called, "tools/contract_scanner.py")


ACCEPTANCE_PRODUCERS = ("accept-eie-ceg.yml", "accept-gate-seam.yml")
WORKFLOW_SHA_BIND_STEP = "Bind ceg_revision to the called workflow SHA"


def test_acceptance_producers_bind_ceg_revision_to_called_workflow_sha() -> None:
    """A caller must not load workflow YAML from commit A and qualify CEG at commit B."""
    for name in ACCEPTANCE_PRODUCERS:
        text = (WORKFLOWS / name).read_text()
        document = yaml.safe_load(text)
        steps = document["jobs"]["accept"]["steps"]
        names = [step.get("name") for step in steps]
        bind = next(step for step in steps if step.get("name") == WORKFLOW_SHA_BIND_STEP)
        # job.workflow_sha, read out of the whole job context: actionlint 1.7.12
        # does not know the property and reports the direct expression.
        assert bind["env"] == {
            "CEG_REVISION": "${{ inputs.ceg_revision }}",
            "JOB_CONTEXT": "${{ toJSON(job) }}",
        }
        assert "${{ github.workflow_sha }}" not in text
        assert names.index(WORKFLOW_SHA_BIND_STEP) < names.index("Checkout exact CEG revision")


@pytest.mark.parametrize("name", ACCEPTANCE_PRODUCERS)
@pytest.mark.parametrize(
    ("job_context", "accepted"),
    [
        ({"status": "success", "workflow_sha": "a" * 40}, True),
        ({"status": "success", "workflow_sha": "b" * 40}, False),
        ({"status": "success", "workflow_sha": None}, False),
        ({"status": "success"}, False),
    ],
)
def test_the_bind_step_admits_only_the_called_workflow_commit(name: str, job_context: dict, accepted: bool) -> None:
    """Run the real script: another commit, or a context without the SHA, fails closed."""
    bash = shutil.which("bash")
    assert bash, "bash is required to run the workflow step"
    steps = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]["accept"]["steps"]
    bind = next(step for step in steps if step.get("name") == WORKFLOW_SHA_BIND_STEP)
    result = subprocess.run(  # noqa: S603 -- the repository's own workflow step
        [bash, "-c", bind["run"]],
        env={**os.environ, "CEG_REVISION": "a" * 40, "JOB_CONTEXT": json.dumps(job_context)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (0 if accepted else 2), result.stderr


TRUSTED_CHECKOUT = re.compile(r"Quantum-L9/l9-ci-core/\.github/actions/trusted-checkout@[0-9a-f]{40}")


@pytest.mark.parametrize("name", ACCEPTANCE_PRODUCERS)
def test_acceptance_producers_check_out_only_through_trusted_checkout(name: str) -> None:
    """A caller names the revision, so it may be a fork's: prove it is on main before fetching it.

    CodeQL actions/untrusted-checkout reports any actions/checkout, or git or gh
    fetch, of a caller-chosen revision. Core's trusted-checkout fetches only a
    commit it has proven reachable from the default branch.
    """
    document = yaml.safe_load((WORKFLOWS / name).read_text())
    steps = document["jobs"]["accept"]["steps"]
    assert not [step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")]
    commands = " ".join(_run_commands(document))
    assert not re.search(r"\bgit (?:clone|fetch|pull)\b|\bgh (?:pr|repo)\b", commands)
    checkouts = [step for step in steps if TRUSTED_CHECKOUT.fullmatch(str(step.get("uses", "")))]
    assert len(checkouts) == 1
    assert checkouts[0]["with"] == {
        "repository": "Quantum-L9/Cognitive.Engine.Graphs",
        "ref": "${{ inputs.ceg_revision }}",
        "path": "ceg",
        "token": "${{ secrets.L9_GITHUB_READ_TOKEN || github.token }}",
    }


def test_each_local_check_has_one_workflow_owner() -> None:
    """ruff and mypy once ran in seven places per PR; each local check now has one owner."""
    workflows = [
        path
        for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
        if path.name not in NOT_CHECK_OWNERS
    ]
    documents = {path.name: yaml.safe_load(path.read_text()) for path in workflows}
    for command, owner in LOCAL_OWNERS.items():
        runners = [
            name
            for name, document in documents.items()
            if _is_local_check_workflow(document) and _runs(document, command)
        ]
        assert runners == [owner], f"{command}: {runners}"
