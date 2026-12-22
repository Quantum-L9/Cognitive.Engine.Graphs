"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test, ci]
tags: [test, unit, ci, workflows, node-mesh]
owner: platform
status: active
--- /L9_META ---

Witnesses for CEG's node seam proof, .github/workflows/node-seam-acceptance.yml.

The job checks out Constellation.Gate, Enrichment.Inference.Engine and this
repository and runs Gate's own seam harness from the Gate checkout. A public
repository cannot call a reusable workflow that lives in a private one, so the
earlier call of Gate's accept-node-seam.yml failed at startup on every run.

Held here:

* no job calls a reusable workflow, and no trigger is ``pull_request_target``;
* Gate (private) and EIE float at their ``main`` head, CEG is this run's own
  commit, and the commits they resolve to are recorded before anything runs;
* nothing is pinned: no commit literal names Gate, and no binding moves one;
* a run without the read token fails at its first step, naming the secret;
  only a fork pull request is skipped;
* the read token reaches the guard (set or not) and the Gate checkout only;
* the job copies none of Gate's harness: every seam step is one call of Gate's
  rail, so images, floors and commands come from the Gate commit checked out.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "node-seam-acceptance.yml"
BINDINGS = ROOT / ".l9" / "bindings.yaml"
GATE = "Quantum-L9/Constellation.Gate"
EIE = "Quantum-L9/Enrichment.Inference.Engine"
JOB = "gate-seam-acceptance"
READ_TOKEN = "${{ secrets.L9_GITHUB_READ_TOKEN }}"
TOKEN_SET = "${{ secrets.L9_GITHUB_READ_TOKEN != '' }}"
# Gate's rail, as a path inside the Gate checkout (the workspace root).
RAIL_CALL = "bash constellation-gate/tests/e2e/seam/run_live_seam.sh"
# Every rail step the job runs, in order, by the id (or the name) of its step.
RAIL_STEPS = {
    "revisions": "revisions",
    "Gate venv (requirements locks)": "gate-venv",
    "Sibling venvs (uv.lock)": "sibling-venvs",
    "credentials": "credentials",
    "services": "services",
    "Wait for services and create database plasticos": "wait",
    "seam": "seam",
    "verdict": "verdict",
    "service-logs": "service-logs",
    "scan": "scan",
}
SIBLINGS = "_siblings"
# uv for the sibling venvs: this repository's own hash-locked bootstrap (ci.yml).
UV_STEP = "Install uv (hash-locked)"
UV_BOOTSTRAP = f"bash {SIBLINGS}/Cognitive.Engine.Graphs/tools/deps/install_locked.sh uv"
# The actions the repository's other workflows already pin; this one adds none.
ACTIONS = {"actions/checkout", "actions/setup-python", "actions/upload-artifact"}
COMMIT = re.compile(r"\b[0-9a-f]{40}\b")
PINNED_ACTION = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _code() -> str:
    """The workflow without its comments: what GitHub evaluates."""
    return "\n".join(line for line in _text().splitlines() if not line.lstrip().startswith("#"))


def _workflow() -> dict[Any, Any]:
    return yaml.safe_load(_text())


def _triggers() -> dict[str, Any]:
    document = _workflow()
    # YAML 1.1 reads the bare key `on` as boolean True.
    return document.get("on", document.get(True))


def _job() -> dict[str, Any]:
    return _workflow()["jobs"][JOB]


def _steps() -> list[dict[str, Any]]:
    return _job()["steps"]


def _step(step_id: str) -> dict[str, Any]:
    matches = [step for step in _steps() if step.get("id") == step_id]
    assert len(matches) == 1, f"exactly one step with id {step_id!r}"
    return matches[0]


def _index(step_id: str) -> int:
    return _steps().index(_step(step_id))


def _checkouts() -> list[dict[str, Any]]:
    return [step for step in _steps() if str(step.get("uses", "")).startswith("actions/checkout@")]


def _bare(condition: object) -> str:
    text = " ".join(str(condition or "").split())
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    return text


# --- no reusable workflow, no privileged trigger -----------------------------------------


def test_no_job_calls_a_reusable_workflow() -> None:
    """A public repository cannot call a private repository's reusable workflow:
    that `uses:` failed every run at startup, with no job."""
    document = _workflow()
    assert list(document["jobs"]) == [JOB]
    for name, job in document["jobs"].items():
        assert "uses" not in job, f"{name} calls a reusable workflow"
        assert "secrets" not in job, name
        assert "with" not in job, name
    assert ".github/workflows/" not in _code().replace(".github/workflows/node-seam-acceptance.yml", "")
    assert "accept-node-seam.yml@" not in _text()


def test_every_action_is_pinned_by_commit_and_none_is_gate_s() -> None:
    used = [step["uses"] for step in _steps() if "uses" in step]
    assert used, "the job uses no action"
    for reference in used:
        assert PINNED_ACTION.fullmatch(reference), reference
        assert not reference.startswith("Quantum-L9/"), reference
    assert {reference.split("@", 1)[0] for reference in used} == ACTIONS
    assert "continue-on-error" not in _code()


def test_uv_is_this_repository_s_hash_locked_bootstrap() -> None:
    """The rail needs `uv` on PATH for the two sibling venvs. It is the version
    CEG and EIE lock with, installed with pip --require-hashes from the CEG
    checkout, after Python is set up and before the rail builds a venv."""
    steps = _steps()
    names = [step.get("name") for step in steps]
    uv = steps[names.index(UV_STEP)]
    assert uv["run"] == UV_BOOTSTRAP
    assert "if" not in uv
    assert _index("python") < names.index(UV_STEP) < names.index("Gate venv (requirements locks)")
    assert (ROOT / "tools" / "deps" / "install_locked.sh").is_file()
    assert (ROOT / "tools" / "deps" / "uv-bootstrap.txt").is_file()


def test_no_privileged_trigger_and_read_only_permissions() -> None:
    triggers = _triggers()
    assert set(triggers) == {"pull_request", "push", "workflow_dispatch"}
    assert "pull_request_target" not in _code()
    assert triggers["push"] == {"branches": ["main"]}
    assert _workflow()["permissions"] == {"contents": "read"}
    assert "permissions" not in _job()


def test_a_pull_request_that_changes_what_the_seam_runs_is_proved() -> None:
    paths = _triggers()["pull_request"]["paths"]
    for path in (
        ".github/workflows/node-seam-acceptance.yml",
        "engine/handlers.py",
        "engine/packet/**",
        "engine/sync/**",
        "chassis/**",
        "pyproject.toml",
        "uv.lock",
        # The pack the harness serves: pack 1.7.0 changed only this directory
        # and tests, and broke the seam on main.
        "tests/fixtures/design_packs/plasticos/**",
    ):
        assert path in paths, path


def test_fork_pull_requests_are_skipped_and_nothing_else_is() -> None:
    condition = _bare(_job()["if"])
    assert condition == (
        "github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository"
    )


# --- the three checkouts ---------------------------------------------------------------


def test_the_job_checks_out_gate_eie_and_this_repository() -> None:
    checkouts = _checkouts()
    assert len(checkouts) == 3
    gate, eie, ceg = checkouts
    # Gate is the workspace root: the rail is called by its path in that checkout.
    assert gate["with"]["repository"] == GATE
    assert "path" not in gate["with"]
    assert eie["with"]["repository"] == EIE
    assert eie["with"]["path"] == f"{SIBLINGS}/Enrichment.Inference.Engine"
    # No `repository:` is this repository, the node under test.
    assert "repository" not in ceg["with"]
    assert ceg["with"]["path"] == f"{SIBLINGS}/Cognitive.Engine.Graphs"
    for step in checkouts:
        assert step["with"]["persist-credentials"] is False, step["name"]
        assert "if" not in step, step["name"]
    env = _job()["env"]
    assert env["L9_SEAM_EIE_ROOT"] == "${{ github.workspace }}/" + eie["with"]["path"]
    assert env["L9_SEAM_CEG_ROOT"] == "${{ github.workspace }}/" + ceg["with"]["path"]


def test_gate_and_eie_float_at_main_and_ceg_is_this_run_s_commit() -> None:
    gate, eie, ceg = _checkouts()
    assert gate["with"]["ref"] == "main"
    assert eie["with"]["ref"] == "main"
    # The run's own commit, never a pull request head ref (pull_request code
    # runs here only for same-repository pull requests).
    assert ceg["with"]["ref"] == "${{ github.sha }}"
    for head in ("head.sha", "head.ref", "head_ref"):
        assert head not in _code(), head


def test_nothing_is_pinned_by_hand() -> None:
    """The only commit literals in the workflow are the action pins."""
    code = _code()
    actions = PINNED_ACTION.findall(code)
    assert sorted(COMMIT.findall(code)) == sorted(pin.split("@", 1)[1] for pin in actions)
    assert "gate_revision" not in _text()


def test_the_resolved_commits_are_recorded_before_anything_runs() -> None:
    """Floating is honest only if the run says what it resolved: the rail's first
    step writes the three commits to the evidence bundle and the job summary."""
    steps = _steps()
    last_checkout = max(steps.index(step) for step in _checkouts())
    revisions = _index("revisions")
    assert revisions == last_checkout + 1
    assert steps[revisions]["run"] == f"{RAIL_CALL} revisions"
    assert "if" not in steps[revisions]
    # The refs the rail records beside the commits they resolved to.
    env = _workflow()["env"]
    assert env == {"MODE": "run", "GATE_REF": "main", "EIE_REF": "main", "CEG_REF": "${{ github.sha }}"}
    # The scan, and so the upload, need that record; the bundle is the artifact.
    assert "steps.revisions.outcome == 'success'" in _bare(_step("scan")["if"])
    assert _step("upload")["with"]["path"] == "${{ env.EVIDENCE }}"
    assert _job()["env"]["EVIDENCE"] == "${{ github.workspace }}/_seam-evidence"


def test_no_binding_pins_gate_s_seam() -> None:
    """Nothing is pinned, so there is nothing for Core's binding engine to move."""
    document = yaml.safe_load(BINDINGS.read_text(encoding="utf-8"))
    for binding in document["bindings"]:
        assert binding["producer"] != GATE, binding["id"]
        assert binding.get("class") != "workflow-ref", binding["id"]
        assert binding.get("file") != ".github/workflows/node-seam-acceptance.yml", binding["id"]


# --- the read token ---------------------------------------------------------------------


def test_a_run_without_the_token_fails_at_the_first_step() -> None:
    steps = _steps()
    guard = steps[0]
    assert guard["id"] == "read-token"
    assert "if" not in guard
    assert "continue-on-error" not in guard
    assert guard["env"] == {"READ_TOKEN_SET": TOKEN_SET}
    # The script reads only that variable: no expression is written into it.
    assert "${{" not in guard["run"]


def _guard(token_set: str) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    assert bash, "bash is required to run the guard step"
    env = {
        "PATH": "/usr/bin:/bin",
        "READ_TOKEN_SET": token_set,
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_ACTOR": "someone",
    }
    return subprocess.run(  # noqa: S603
        [bash, "-e", "-c", _step("read-token")["run"]], env=env, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("token_set", ["false", ""])
def test_the_guard_names_the_missing_secret_in_one_line(token_set: str) -> None:
    done = _guard(token_set)
    assert done.returncode == 1
    lines = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()]
    assert len(lines) == 1, lines
    assert lines[0].startswith("::error::secrets.L9_GITHUB_READ_TOKEN is not available")
    assert "Constellation.Gate" in lines[0]
    assert "did not run" in lines[0]


def test_the_guard_passes_when_the_token_is_set() -> None:
    done = _guard("true")
    assert done.returncode == 0, done.stderr
    assert "::error::" not in done.stdout


def test_the_token_reaches_the_guard_and_the_gate_checkout_only() -> None:
    code = _code()
    assert set(re.findall(r"secrets\.(\w+)", code)) == {"L9_GITHUB_READ_TOKEN"}
    assert code.count("${{ secrets.") == 2
    assert code.count(TOKEN_SET) == 1
    assert code.count(READ_TOKEN) == 1
    holders = [step for step in _steps() if "${{ secrets." in repr(step)]
    assert [step.get("id") or step["with"]["repository"] for step in holders] == ["read-token", GATE]
    gate = _checkouts()[0]
    assert gate["with"]["token"] == READ_TOKEN
    for step in _checkouts()[1:]:
        assert "token" not in step["with"], step["name"]
    # Not in any environment: no run step can read its value.
    assert "${{ secrets." not in repr(_workflow()["env"])
    assert "${{ secrets." not in repr(_job()["env"])


# --- Gate owns the harness ---------------------------------------------------------------


def test_every_seam_step_is_one_call_of_gate_s_rail() -> None:
    steps = _steps()
    tail = steps[_index("revisions") :]
    called = {step.get("id") or step["name"]: step["run"] for step in tail if "run" in step}
    uv_bootstrap = called.pop(UV_STEP)
    assert uv_bootstrap == UV_BOOTSTRAP
    assert called == {step: f"{RAIL_CALL} {name}" for step, name in RAIL_STEPS.items()}
    assert list(called) == list(RAIL_STEPS)
    # The only other commands in the job are the guard and the uv bootstrap.
    runs = [step.get("id") or step["name"] for step in steps if "run" in step]
    assert sorted(runs) == sorted(["read-token", UV_STEP, *RAIL_STEPS])
    rail = [step for step in tail if str(step.get("run", "")).startswith(RAIL_CALL)]
    assert [step.get("id") or step["name"] for step in rail] == list(RAIL_STEPS)
    for step in tail:
        assert "working-directory" not in step, step.get("name")
        assert "shell" not in step, step.get("name")


def test_the_job_copies_none_of_gate_s_harness() -> None:
    """Images, floors and commands are read from the Gate commit checked out."""
    code = _code()
    for copied in (
        "@sha256:",
        "neo4j:",
        "postgres:",
        "min-live",
        "min_live",
        "MIN_LIVE",
        "pytest",
        "docker ",
        "uv sync",
        "make setup",
        "nightly_rail",
        "cypher",
        "token_hex",
    ):
        assert copied not in code, copied
    # CEG's sync flags are the harness's choice, per configuration.
    assert not re.search(r"\bSYNC_[A-Z_]+", code)
    # The floors are not a number here: the matrix names the configurations only.
    strategy = _job()["strategy"]
    assert strategy == {"fail-fast": False, "matrix": {"configuration": ["default", "two-writer"]}}
    assert _job()["env"]["L9_SEAM_CONFIGURATION"] == "${{ matrix.configuration }}"


def test_the_verdict_runs_after_a_failed_seam_and_the_bundle_is_scanned_before_upload() -> None:
    assert "if" not in _step("seam")
    assert _index("seam") < _index("verdict") < _index("service-logs") < _index("scan") < _index("upload")
    assert _bare(_step("verdict")["if"]) == "!cancelled() && steps.seam.outcome != 'skipped'"
    assert _bare(_step("service-logs")["if"]) == "failure() && steps.services.outcome != 'skipped'"
    scan = _step("scan")
    assert _bare(scan["if"]) == "!cancelled() && steps.revisions.outcome == 'success'"
    assert scan["env"] == {
        "CREDENTIALS_OUTCOME": "${{ steps.credentials.outcome }}",
        "SEAM_OUTCOME": "${{ steps.seam.outcome }}",
    }
    upload = _step("upload")
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert _bare(upload["if"]) == "!cancelled() && steps.scan.outcome == 'success'"
    assert upload["with"]["if-no-files-found"] == "error"
    assert "${{ matrix.configuration }}" in upload["with"]["name"]
    # The harness's secrets file is outside the uploaded bundle.
    env = _job()["env"]
    assert not env["L9_SEAM_SECRETS_FILE"].startswith(env["EVIDENCE"])
    assert env["L9_SEAM_RECEIPT_DIR"].startswith(env["EVIDENCE"] + "/")
