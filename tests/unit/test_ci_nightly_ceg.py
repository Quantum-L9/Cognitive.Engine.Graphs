"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, nightly, deep-plan]
owner: platform
status: active
--- /L9_META ---

Static contract tests for ``.github/workflows/nightly.yml`` (CI-NIGHTLY-CEG).

The workflow is parsed, never run. N1 (triggers), N3 (the Deep slot job reads,
never dispatches; ``actions: read`` only) and N5 (least privilege, SHA-pinned
actions, L9_META header) are asserted on the YAML. The Deep slot's decision is a
pure ``decide()`` inside the step's Python; it is executed here against a table
of run histories so the named failure reasons (N3) and the refusal-versus-failure
distinction (N4) are witnessed, not just present as text.
"""

from __future__ import annotations

import re
import runpy
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "nightly.yml"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
# The one non-SHA reference tools/check_action_refs.py admits (Core's installer channel).
CORE_INSTALLER = "Quantum-L9/l9-ci-core/.github/actions/install-consumer-ci@v2"
SLOT = "2026-12-03"


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    # PyYAML (YAML 1.1) reads the bare key `on` as the boolean True.
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict), triggers
    return triggers


def _steps(workflow: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(job_id, step) for job_id, job in workflow["jobs"].items() for step in job.get("steps", [])]


# ── N1: triggers ───────────────────────────────────────────────────────────────


def test_n1_schedule_and_dispatch_only(workflow: dict[str, Any]) -> None:
    triggers = _triggers(workflow)
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert "pull_request" not in triggers
    assert "push" not in triggers
    assert "pull_request_target" not in triggers


def test_n1_one_cron_after_the_deep_window_off_the_hour(workflow: dict[str, Any]) -> None:
    crons = [entry["cron"] for entry in _triggers(workflow)["schedule"]]
    assert len(crons) == 1
    minute, hour, *rest = crons[0].split()
    assert rest == ["*", "*", "*"], crons[0]
    assert minute.isdigit(), crons[0]
    assert int(minute) != 0, crons[0]
    assert hour.isdigit(), crons[0]
    assert 9 <= int(hour) <= 23, "must run after the ~07:30 UTC deep window"


# ── N2: the phases and Semgrep, each a named job ───────────────────────────────


def test_n2_make_v2_phases_and_semgrep_are_named_jobs(workflow: dict[str, Any]) -> None:
    runs_by_job = {
        job_id: " ".join(step.get("run", "") for step in job.get("steps", []))
        for job_id, job in workflow["jobs"].items()
    }
    for job_id, phase in {"setup": "setup", "validate": "validate", "check": "check", "test": "test"}.items():
        assert workflow["jobs"][job_id]["name"]
        assert re.search(rf"\bmake {phase}\b", runs_by_job[job_id]), job_id
        assert "make setup" in runs_by_job[job_id], job_id
    semgrep = workflow["jobs"]["semgrep"]
    assert semgrep["name"] == "Semgrep Policy Check"
    assert any(step.get("uses") == CORE_INSTALLER for step in semgrep["steps"])
    assert "scan --config .semgrep/ --error" in runs_by_job["semgrep"]


# ── N3: Deep slot reads, never dispatches ──────────────────────────────────────


def test_n3_deep_slot_permissions_are_read_only(workflow: dict[str, Any]) -> None:
    job = workflow["jobs"]["deep-slot"]
    assert job["name"] == "Deep slot"
    assert job["permissions"] == {"contents": "read", "actions": "read"}


def test_n3_no_step_dispatches_or_reruns_a_workflow() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for forbidden in (
        "/dispatches",
        "workflow run",
        "gh workflow",
        "/rerun",
        "createWorkflowDispatch",
        "-X POST",
        "--method",
    ):
        assert forbidden not in text, forbidden


# ── N5: least privilege, pinned actions, header ────────────────────────────────


def test_n5_top_level_contents_read_and_no_write_anywhere(workflow: dict[str, Any]) -> None:
    assert workflow["permissions"] == {"contents": "read"}
    for job_id, job in workflow["jobs"].items():
        permissions = job.get("permissions")
        assert isinstance(permissions, dict), f"{job_id}: permissions must be job-scoped and explicit"
        assert all(level == "read" for level in permissions.values()), (job_id, permissions)
        assert set(permissions) <= {"contents", "actions"}, (job_id, permissions)
        if set(permissions) != {"contents"}:
            assert job_id == "deep-slot", f"{job_id}: only the Deep slot needs actions: read"


def test_n5_every_action_is_sha_pinned(workflow: dict[str, Any]) -> None:
    for job_id, step in _steps(workflow):
        uses = step.get("uses")
        if uses is None or uses == CORE_INSTALLER:
            continue
        _action, _, ref = uses.partition("@")
        assert FULL_SHA.match(ref), f"{job_id}: {uses} is not pinned to a 40-hex SHA"


def test_n5_l9_meta_header_present() -> None:
    head = WORKFLOW.read_text(encoding="utf-8").splitlines()[:9]
    assert head[0] == "# --- L9_META ---"
    assert "# l9_schema: 1" in head
    assert "# --- /L9_META ---" in head


# ── N3 / N4: the Deep slot decision, executed ──────────────────────────────────


@pytest.fixture(scope="module")
def deep_slot(workflow: dict[str, Any], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The Deep slot step's Python, loaded as a module without running its main()."""
    steps = workflow["jobs"]["deep-slot"]["steps"]
    script = next(step for step in steps if step.get("shell") == "python")["run"]
    path = tmp_path_factory.mktemp("deep_slot") / "deep_slot.py"
    path.write_text(script, encoding="utf-8")
    return runpy.run_path(str(path), run_name="nightly_deep_slot_under_test")


@pytest.fixture(scope="module")
def decide(deep_slot: dict[str, Any]) -> Any:
    return deep_slot["decide"]


@pytest.fixture(scope="module")
def refusal_from_log(deep_slot: dict[str, Any]) -> Any:
    return deep_slot["refusal_from_log"]


def test_n4_refusal_reason_is_the_emitted_line_not_the_echoed_source(refusal_from_log: Any) -> None:
    # Line shapes from the real admit log of Deep plan run 46876221127 (2026-12-02 re-dispatch).
    admit_log = "\n".join(
        [
            '2026-12-02T11:57:01.4102760Z \x1b[36;1mrefuse() { echo "REFUSED: $*" >&2; exit 1; }\x1b[0m',
            "2026-12-02T11:57:01.4211307Z \x1b[36;1m              f\"REFUSED: duplicate apply run {run.get('id')} name={title}\",\x1b[0m",
            (
                "2026-12-02T11:57:03.0880793Z REFUSED: duplicate apply run 46833534842 name=deep apply 2026-12-02 "
                "ceg-deep/v1 nd1-4ccab10732fd97ef884ff180246e6322c28c0695"
            ),
        ]
    )
    assert refusal_from_log(admit_log).startswith("duplicate apply run 46833534842 ")
    assert refusal_from_log(admit_log.rsplit("\n", 1)[0]) is None
    assert refusal_from_log("") is None


def _run(run_id: int, mode: str = "apply", slot: str = SLOT, conclusion: str | None = "success") -> dict[str, Any]:
    return {
        "id": run_id,
        "display_title": f"deep {mode} {slot} ceg-deep/v1 key-{run_id}",
        "event": "workflow_dispatch",
        "head_branch": "main",
        "status": "completed",
        "conclusion": conclusion,
        "head_sha": f"{run_id:040x}",
    }


def _jobs(admit: str | None, deep: str | None, refusal: str | None = None, *, running: bool = False) -> dict[str, Any]:
    return {
        "admit": admit,
        "admit_status": "completed" if admit is not None else "in_progress",
        "deep": deep,
        "deep_status": "in_progress" if running else ("completed" if deep is not None else None),
        "refusal": refusal,
    }


def _always(_sha: str) -> bool:
    return True


def test_n3_no_apply_run_fails_named(decide: Any) -> None:
    runs = [_run(1, mode="plan"), _run(2, slot="2026-12-02")]
    ok, code, _lines = decide(SLOT, runs, {}, _always)
    assert (ok, code) == (False, "NO_APPLY")


def test_n3_admitted_apply_that_failed_is_a_failed_deep_plan(decide: Any) -> None:
    runs = [_run(1, conclusion="failure")]
    ok, code, lines = decide(SLOT, runs, {1: _jobs("success", "failure")}, _always)
    assert (ok, code) == (False, "DEEP_FAILED")
    assert "not a refusal" in lines[-1]


def test_n3_success_not_ancestor_of_main_fails_named(decide: Any) -> None:
    runs = [_run(1)]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", "success")}, lambda _sha: False)
    assert (ok, code) == (False, "NOT_ANCESTOR")


def test_n3_success_ancestor_of_main_passes(decide: Any) -> None:
    runs = [_run(1)]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", "success")}, _always)
    assert (ok, code) == (True, "OK")


def test_n3_unfinished_deep_plan_is_not_a_pass(decide: Any) -> None:
    runs = [{**_run(1, conclusion=None), "status": "in_progress"}]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", None, running=True)}, _always)
    assert (ok, code) == (False, "DEEP_RUNNING")


def test_n4_refused_duplicate_is_reported_as_refusal_not_test_failure(decide: Any) -> None:
    # The 2026-12-02 shape: the admitted apply failed, the re-dispatch was refused as a duplicate.
    runs = [_run(1, conclusion="failure"), _run(2, conclusion="failure")]
    jobs = {
        1: _jobs("success", "failure"),
        2: _jobs("failure", None, refusal="duplicate apply run 1 name=deep apply 2026-12-03 ceg-deep/v1 key-1"),
    }
    ok, code, lines = decide(SLOT, runs, jobs, _always)
    assert (ok, code) == (False, "DEEP_FAILED")
    refusal = next(line for line in lines if line.startswith("Run 2:"))
    assert "REFUSED (duplicate apply)" in refusal
    assert "not a test failure" in refusal


def test_n4_only_refused_applies_fail_as_refused_admission(decide: Any) -> None:
    runs = [_run(3, conclusion="failure")]
    jobs = {3: _jobs("failure", None, refusal="utc_slot 2026-12-02 is not the current UTC day 2026-12-03")}
    ok, code, lines = decide(SLOT, runs, jobs, _always)
    assert (ok, code) == (False, "REFUSED_ADMISSION")
    assert "REFUSED (admission)" in lines[0]


def test_n4_a_refused_duplicate_beside_a_good_apply_still_passes(decide: Any) -> None:
    runs = [_run(1), _run(2, conclusion="failure")]
    jobs = {1: _jobs("success", "success"), 2: _jobs("failure", None, refusal="duplicate apply run 1")}
    ok, code, lines = decide(SLOT, runs, jobs, _always)
    assert (ok, code) == (True, "OK")
    assert any("REFUSED (duplicate apply)" in line for line in lines)


def test_n3_an_apply_not_dispatched_on_the_default_branch_is_not_the_slot(decide: Any) -> None:
    runs = [{**_run(1), "head_branch": "feature"}, {**_run(2), "event": "push"}]
    jobs = {1: _jobs("success", "success"), 2: _jobs("success", "success")}
    ok, code, lines = decide(SLOT, runs, jobs, _always)
    assert (ok, code) == (False, "NO_APPLY")
    assert sum("ignored" in line for line in lines) == 2


def test_n3_deep_plan_passed_but_run_unfinished_is_running_not_failed(decide: Any) -> None:
    # Release measure runs beside Deep plan; the run can still be in progress after Deep plan succeeds.
    runs = [{**_run(1, conclusion=None), "status": "in_progress"}]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", "success")}, _always)
    assert (ok, code) == (False, "DEEP_RUNNING")


@pytest.mark.parametrize("conclusion", ["cancelled", "startup_failure"])
def test_n4_apply_that_ended_before_admission_is_not_admitted(decide: Any, conclusion: str) -> None:
    runs = [_run(7, conclusion=conclusion)]
    jobs = {7: {"admit": None, "admit_status": None, "deep": None, "deep_status": None, "refusal": None}}
    ok, code, lines = decide(SLOT, runs, jobs, _always)
    assert (ok, code) == (False, "NOT_ADMITTED")
    assert any(f"ended {conclusion!r} before admission ran" in line for line in lines)


# ── CICV-M124: a slot Core owed nothing is not a missed slot ───────────────────
# Core's scheduler (l9-ci-core tools/nightly_dispatch.py _classify) dispatches only
# when main changed since its last successful deep run. From 2026-12-13 to -15 it
# recorded CEG SKIPPED_INACTIVE (outside_window) with main at bd6c2b37, already
# deep-tested by run 48946618014, and every nightly failed NO_APPLY.

GOOD = "b" * 40


def _baseline(newer: list[tuple[str, str]] | None = None, sha: str | None = GOOD) -> dict[str, Any]:
    return {"status": "known", "run_id": 48946618014, "sha": sha, "newer": newer}


def test_m124_a_unchanged_since_a_successful_deep_run_owes_nothing(decide: Any) -> None:
    ok, code, lines = decide(SLOT, [], {}, _always, baseline=_baseline([]))
    assert (ok, code) == (True, "UNCHANGED_SINCE_SUCCESS")
    assert GOOD in lines[-1]
    assert "48946618014" in lines[-1]


def test_m124_a_commits_after_the_dispatch_are_owed_to_the_next_slot(decide: Any) -> None:
    newer = [("c" * 40, f"{SLOT}T07:17:00Z"), ("d" * 40, f"{SLOT}T09:00:00Z")]
    ok, code, _lines = decide(SLOT, [], {}, _always, baseline=_baseline(newer))
    assert (ok, code) == (True, "CHANGED_AFTER_DISPATCH")


def test_m124_b_a_duplicate_refusal_on_a_tested_main_is_satisfied(decide: Any) -> None:
    runs = [_run(2, conclusion="failure")]
    jobs = {2: _jobs("failure", None, refusal="duplicate apply run 1 name=deep apply 2026-12-03 ceg-deep/v1 key-1")}
    ok, code, _lines = decide(SLOT, runs, jobs, _always, baseline=_baseline([]))
    assert (ok, code) == (True, "DUPLICATE_SATISFIED")


def test_m124_b_a_duplicate_refusal_on_an_untested_main_still_fails(decide: Any) -> None:
    runs = [_run(2, conclusion="failure")]
    jobs = {2: _jobs("failure", None, refusal="duplicate apply run 1")}
    newer = [("c" * 40, "2026-12-02T20:00:00Z")]
    ok, code, _lines = decide(SLOT, runs, jobs, _always, baseline=_baseline(newer))
    assert (ok, code) == (False, "REFUSED_ADMISSION")


def test_m124_b_a_non_duplicate_refusal_is_never_satisfied(decide: Any) -> None:
    runs = [_run(3, conclusion="failure")]
    jobs = {3: _jobs("failure", None, refusal="utc_slot 2026-12-02 is not the current UTC day 2026-12-03")}
    ok, code, _lines = decide(SLOT, runs, jobs, _always, baseline=_baseline([]))
    assert (ok, code) == (False, "REFUSED_ADMISSION")


def test_m124_c_a_run_that_was_owed_and_succeeded_passes_as_before(decide: Any) -> None:
    runs = [_run(1)]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", "success")}, _always, baseline=_baseline(None))
    assert (ok, code) == (True, "OK")


def test_m124_d_a_failed_run_is_not_rescued_by_an_older_success(decide: Any) -> None:
    runs = [_run(1, conclusion="failure")]
    ok, code, _lines = decide(SLOT, runs, {1: _jobs("success", "failure")}, _always, baseline=_baseline([]))
    assert (ok, code) == (False, "DEEP_FAILED")


@pytest.mark.parametrize(
    ("baseline", "detail"),
    [
        (_baseline([("c" * 40, "2026-12-02T20:00:00Z")]), "before the 2026-12-03T07:17:00Z dispatch are untested"),
        (_baseline([("c" * 40, f"{SLOT}T07:16:59Z"), ("d" * 40, f"{SLOT}T09:00:00Z")]), "1 commit(s)"),
        (_baseline(None), "not on main"),
        (_baseline(None, sha=None), "No successful"),
    ],
)
def test_m124_d_an_owed_run_that_never_ran_still_fails_no_apply(
    decide: Any, baseline: dict[str, Any], detail: str
) -> None:
    ok, code, lines = decide(SLOT, [], {}, _always, baseline=baseline)
    assert (ok, code) == (False, "NO_APPLY")
    assert detail in lines[-1]


def test_m124_e_unreadable_scheduling_evidence_fails_named(decide: Any) -> None:
    baseline = {"status": "unavailable", "reason": "CalledProcessError: gh api returned 502"}
    ok, code, lines = decide(SLOT, [], {}, _always, baseline=baseline)
    assert (ok, code) == (False, "EVIDENCE_UNAVAILABLE")
    assert "gh api returned 502" in lines[-1]


def test_m124_without_a_baseline_a_missing_run_fails_as_before(decide: Any) -> None:
    ok, code, _lines = decide(SLOT, [], {}, _always)
    assert (ok, code) == (False, "NO_APPLY")
