"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, evaluation, benchmark]
owner: engine-team
status: active
--- /L9_META ---

Deep-plan release measure job (lane l-eval-ci; decisions D6 and D34).

The workflow half parses .github/workflows/deep-plan.yml: the `measure` job sits
behind the admission job in apply mode only, has no continue-on-error, runs the
benchmark and the evaluation in measure mode, uploads both receipts, and leaves
the run-name and concurrency that l9-ci-core reads untouched. No job of the
workflow checks out a revision taken from an input (lane CEG-DEEP-CHECKOUT).

The exit-code half proves the distinction D34 rests on, using the runners' own
exit-code contracts: a measured value, however poor, exits 0 in measure mode;
a setup failure exits non-zero, which fails the job and so the run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml

from tests.unit.test_release_benchmark import _fake_measure
from tests.unit.test_release_eval import DATASET_DIR, FakeDriver
from tools import release_benchmark, release_eval

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "deep-plan.yml"

# The l9-ci-core nightly deep consumer contract reads display_title through this
# exact template; it must stay byte-identical.
RUN_NAME = "deep ${{ inputs.mode }} ${{ inputs.utc_slot }} ${{ inputs.deep_contract }} ${{ inputs.dispatch_key }}"
GENERATED_PASSWORD = "ceg-measure-${{ github.run_id }}-${{ github.run_attempt }}"
APPLY_GATE = "needs.admit.result == 'success' && needs.admit.outputs.mode == 'apply'"
# A revision or repository that a script fetches would go around the checkout step.
SCRIPT_CHECKOUT = re.compile(
    r"\b(?:git\s+(?:clone|checkout|switch|fetch|pull|reset|worktree)|gh\s+(?:pr\s+checkout|repo\s+clone))\b"
)


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def measure(workflow: dict[str, Any]) -> dict[str, Any]:
    return workflow["jobs"]["measure"]


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [step for step in job["steps"] if step.get("name") == name]
    assert len(matches) == 1, f"expected exactly one step named {name!r}"
    return matches[0]


def _names(job: dict[str, Any]) -> list[str]:
    return [str(step.get("name")) for step in job["steps"]]


# ── (1) gated on the admission job, apply mode only ─────────────────────────


def test_measure_needs_admission_and_runs_in_apply_mode_only(measure: dict[str, Any]) -> None:
    assert measure["needs"] == "admit"
    assert measure["if"] == APPLY_GATE


@pytest.mark.parametrize("job_id", ["deep", "measure"])
def test_a_heavy_job_proves_the_admitted_sha_before_any_heavy_step(workflow: dict[str, Any], job_id: str) -> None:
    job = workflow["jobs"][job_id]
    names = _names(job)
    checkout = _step(job, "Checkout admitted SHA")
    # No dispatch-input ref: the job checks out github.sha, which `admit` proved equals expected_sha.
    assert "ref" not in checkout["with"]
    assert checkout["with"]["persist-credentials"] is False
    prove = _step(job, "Prove the checkout is the admitted SHA")
    assert prove["env"] == {"EXPECTED_SHA": "${{ inputs.expected_sha }}"}
    assert '[[ "${head}" == "${EXPECTED_SHA}" ]]' in prove["run"]
    assert names.index("Prove the checkout is the admitted SHA") == names.index("Checkout admitted SHA") + 1
    assert names.index("Prove the checkout is the admitted SHA") < names.index("Install dependencies")


def _chosen_revisions(document: dict[str, Any]) -> list[str]:
    """Steps of any job that check out anything but the run's own commit, as ``job: step``."""
    return [
        f"{job_id}: {step.get('name')}"
        for job_id, job in document["jobs"].items()
        for step in job.get("steps", [])
        if (
            str(step.get("uses")).startswith("actions/checkout@")
            and {"ref", "repository"} & set(step.get("with") or {})
        )
        or SCRIPT_CHECKOUT.search(str(step.get("run")))
    ]


def test_no_job_checks_out_a_chosen_revision(workflow: dict[str, Any]) -> None:
    assert _chosen_revisions(workflow) == []


@pytest.mark.parametrize(
    "step",
    [
        {"uses": "actions/checkout@v4", "with": {"ref": "${{ inputs.expected_sha }}"}},
        {"uses": "actions/checkout@v4", "with": {"ref": "${{ github.event.inputs.expected_sha }}"}},
        {"uses": "actions/checkout@v4", "with": {"repository": "${{ inputs.repository }}"}},
        {"run": 'git fetch origin "${EXPECTED_SHA}"\ngit checkout FETCH_HEAD'},
    ],
)
def test_a_chosen_revision_is_found(step: dict[str, Any]) -> None:
    assert _chosen_revisions({"jobs": {"j": {"steps": [{"name": "s", **step}]}}}) == ["j: s"]


# ── (2) no continue-on-error anywhere in the job ────────────────────────────


def test_measure_has_no_continue_on_error(measure: dict[str, Any]) -> None:
    assert "continue-on-error" not in measure
    for step in measure["steps"]:
        assert "continue-on-error" not in step, step.get("name")
    assert "continue-on-error" not in json.dumps(measure)


def test_measure_steps_use_default_failure_semantics(measure: dict[str, Any]) -> None:
    """No `if:` override (always()/failure()) lets a failed runner be followed by a green upload."""
    for step in measure["steps"]:
        assert "if" not in step, step.get("name")


# ── (3) run-name and the deep contract's workflow shape unchanged ───────────


def test_run_name_is_unchanged(workflow: dict[str, Any]) -> None:
    assert workflow["run-name"] == RUN_NAME
    assert f"run-name: {RUN_NAME}\n" in WORKFLOW.read_text(encoding="utf-8")


def test_trigger_is_still_workflow_dispatch_only(workflow: dict[str, Any]) -> None:
    triggers = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` key as True
    assert list(triggers) == ["workflow_dispatch"]
    assert list(triggers["workflow_dispatch"]["inputs"]) == [
        "expected_sha",
        "utc_slot",
        "deep_contract",
        "dispatch_key",
        "mode",
    ]


def test_deep_job_is_still_the_admitted_apply_job(workflow: dict[str, Any]) -> None:
    deep = workflow["jobs"]["deep"]
    assert deep["needs"] == "admit"
    assert deep["if"] == APPLY_GATE
    assert "Run the one deep plan" in _names(deep)
    assert not any("make eval" in str(s.get("run")) or "make bench" in str(s.get("run")) for s in deep["steps"])


# ── (4) both runners in measure mode, both receipts uploaded ────────────────


def test_benchmark_and_evaluation_run_in_measure_mode(measure: dict[str, Any]) -> None:
    bench = _step(measure, "Release benchmark (measure mode)")
    evaluate = _step(measure, "Release evaluation (measure mode)")
    assert bench["run"].strip().splitlines()[-1] == "make bench"
    # The runner's password variable is exported from the job's NEO4J_TEST_* value, never a literal.
    exports = dict(
        line.removeprefix("export ").split("=", 1) for line in bench["run"].splitlines() if line.startswith("export ")
    )
    assert set(exports) == {"NEO4J_PASSWORD"}
    assert set(exports.values()) == {'"${NEO4J_TEST_PASSWORD}"'}
    assert evaluate["run"].strip() == "make eval"
    for step in (bench, evaluate):
        assert "--thresholds" not in step["run"]
        assert "THRESHOLDS" not in json.dumps(step)
    assert {"NEO4J_URI", "NEO4J_TEST_PASSWORD"} <= set(bench["env"])
    assert {"NEO4J_TEST_URI", "NEO4J_TEST_PASSWORD"} <= set(evaluate["env"])
    names = _names(measure)
    # Separate services make order irrelevant to correctness; the job keeps bench first.
    assert names.index("Release benchmark (measure mode)") < names.index("Release evaluation (measure mode)")


@pytest.mark.parametrize(
    ("step_name", "artifact", "path"),
    [
        (
            "Upload the release benchmark receipt",
            "ceg-release-benchmark",
            "artifacts/eval/release_benchmark_receipt.json",
        ),
        ("Upload the release eval receipt", "ceg-release-eval", "artifacts/eval/release_eval_receipt.json"),
    ],
)
def test_receipts_are_uploaded_as_artifacts(measure: dict[str, Any], step_name: str, artifact: str, path: str) -> None:
    upload = _step(measure, step_name)
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"] == {"name": artifact, "path": path, "if-no-files-found": "error"}
    names = _names(measure)
    assert names.index(step_name) > names.index("Release evaluation (measure mode)")


def test_measure_job_password_is_generated_per_run_never_a_literal(measure: dict[str, Any]) -> None:
    """D39: the throwaway Neo4j password comes from the run's own id, so no commit carries a literal."""
    assert "${{ github.run_id }}" in GENERATED_PASSWORD
    assert "${{ github.run_attempt }}" in GENERATED_PASSWORD
    for name in ("Release benchmark (measure mode)", "Release evaluation (measure mode)"):
        assert _step(measure, name)["env"]["NEO4J_TEST_PASSWORD"] == GENERATED_PASSWORD, name
    for service in measure["services"].values():
        assert service["env"]["NEO4J_AUTH"] == f"neo4j/{GENERATED_PASSWORD}"
        assert f"-p {GENERATED_PASSWORD} " in service["options"]
    # The literal the deep job uses on main appears nowhere in this job.
    assert "l9-test-password" not in json.dumps(measure)


def test_each_runner_has_its_own_neo4j_service(measure: dict[str, Any], workflow: dict[str, Any]) -> None:
    """Spec Design 1 (D34): one Neo4j service per runner, on separate host ports."""
    reference = workflow["jobs"]["deep"]["services"]["neo4j"]
    services = measure["services"]
    assert set(services) == {"neo4j", "neo4j-bench"}
    host_port: dict[str, int] = {}
    for name, service in services.items():
        # Same digest-pinned image, licence and GDS plugin as `deep`; only the password differs (D39).
        assert service["image"] == reference["image"], name
        assert {k: v for k, v in service["env"].items() if k != "NEO4J_AUTH"} == {
            k: v for k, v in reference["env"].items() if k != "NEO4J_AUTH"
        }, name
        assert service["env"]["NEO4J_AUTH"] == f"neo4j/{GENERATED_PASSWORD}", name
        # Same health check as `deep`, against this service's own password.
        assert service["options"] == reference["options"].replace(
            reference["env"]["NEO4J_AUTH"].removeprefix("neo4j/"), GENERATED_PASSWORD
        ), name
        [mapping] = service["ports"]
        host, _, container = str(mapping).partition(":")
        assert container == "7687", name
        host_port[name] = int(host)
    assert host_port == {"neo4j": 7687, "neo4j-bench": 7688}

    bench = _step(measure, "Release benchmark (measure mode)")["env"]
    evaluate = _step(measure, "Release evaluation (measure mode)")["env"]
    bench_port = urlparse(bench["NEO4J_URI"]).port
    eval_port = urlparse(evaluate["NEO4J_TEST_URI"]).port
    assert (bench_port, eval_port) == (host_port["neo4j-bench"], host_port["neo4j"])
    assert bench_port != eval_port


@pytest.mark.parametrize(
    ("target", "flag", "receipt"),
    [
        ("bench", "--output", "artifacts/eval/release_benchmark_receipt.json"),
        ("eval", "--out", "artifacts/eval/release_eval_receipt.json"),
    ],
)
def test_make_target_renders_measure_mode_without_thresholds(target: str, flag: str, receipt: str) -> None:
    if shutil.which("make") is None:
        pytest.fail("make is required to render the Repo.mk targets")
    env = {k: v for k, v in os.environ.items() if k not in {"BENCH_THRESHOLDS", "EVAL_THRESHOLDS"}}
    rendered = subprocess.run(  # noqa: S603 - fixed argv
        ["make", "-n", target],  # noqa: S607 - make from PATH, checked above
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert f'{flag} "{receipt}"' in rendered
    assert "--thresholds" not in rendered


def test_make_bench_passes_thresholds_only_when_set() -> None:
    rendered = subprocess.run(
        ["make", "-n", "bench", "BENCH_THRESHOLDS=signed.json"],  # noqa: S607 - make from PATH
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert '--thresholds "signed.json"' in rendered


# ── (5) cancel-in-progress stays false ──────────────────────────────────────


def test_cancel_in_progress_is_false(workflow: dict[str, Any], measure: dict[str, Any]) -> None:
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert "concurrency" not in measure


# ── measured value vs setup failure (D34) ───────────────────────────────────


def _bench_argv(tmp_path: Path) -> list[str]:
    return ["--output", str(tmp_path / "out" / "receipt.json"), "--candidates", "30", "--sync-batch-size", "5"]


def test_benchmark_measured_value_beyond_any_notional_limit_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    code = release_benchmark.main(_bench_argv(tmp_path), measure=_fake_measure(warm_ms=1e9))
    assert code == release_benchmark.EXIT_OK
    receipt = json.loads((tmp_path / "out" / "receipt.json").read_text(encoding="utf-8"))
    assert (receipt["mode"], receipt["thresholds"], receipt["verdict"]) == ("measure", None, "measured")


def test_benchmark_setup_failure_exits_non_zero_with_no_receipt(tmp_path: Path) -> None:
    """The CI invocation itself, with the Neo4j environment absent: exit 2, nothing uploaded."""
    env = {k: v for k, v in os.environ.items() if k not in {"NEO4J_URI", "NEO4J_PASSWORD", "NEO4J_USERNAME"}}
    env["PYTHONPATH"] = str(ROOT)
    receipt = tmp_path / "release_benchmark_receipt.json"
    result = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and a repository tool
        [sys.executable, str(ROOT / "tools" / "release_benchmark.py"), "--output", receipt.name],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == release_benchmark.EXIT_SETUP != 0
    assert "setup error" in result.stderr
    assert not receipt.exists()


@pytest.fixture
def eval_workspace(tmp_path: Path) -> Path:
    shutil.copytree(DATASET_DIR, tmp_path / "eval")
    return tmp_path


def _run_eval(workspace: Path, *extra: str, **kwargs: Any) -> tuple[int, dict[str, Any]]:
    code = release_eval.main(
        ["--root", str(workspace), "--dataset", "eval/dataset.json", "--out", "receipt.json", *extra],
        **kwargs,
    )
    return code, json.loads((workspace / "receipt.json").read_text(encoding="utf-8"))


def test_evaluation_measured_value_below_a_notional_threshold_exits_zero(
    eval_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import engine.handlers

    async def worst_ranking(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"candidates": [{"candidate": {"depot_id": "eval-d06", "entity_id": "eval-d06"}}]}

    monkeypatch.setattr(engine.handlers, "handle_match", worst_ranking)
    driver = FakeDriver()
    code, receipt = _run_eval(eval_workspace, driver_factory=lambda: driver)
    assert code == release_eval.EXIT_OK
    assert (receipt["mode"], receipt["thresholds"], receipt["verdict"]) == ("measure", None, "measured")
    # The same value is below a notional minimum: enforce mode would breach on it.
    assert receipt["metrics"]["10"]["precision_at_k"] == 0.0


def test_evaluation_setup_failure_exits_non_zero(eval_workspace: Path) -> None:
    """The CI invocation itself, with NEO4J_TEST_URI absent: exit 2 and a failed receipt."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("NEO4J_TEST_")}
    env["PYTHONPATH"] = str(ROOT)
    argv = ["--root", str(eval_workspace), "--dataset", "eval/dataset.json", "--out", "receipt.json"]
    result = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and a repository tool
        [sys.executable, str(ROOT / "tools" / "release_eval.py"), *argv],
        cwd=eval_workspace,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == release_eval.EXIT_FAILED != 0
    receipt = json.loads((eval_workspace / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["verdict"] == "failed"
    assert receipt["failure"] == {"stage": "neo4j", "reason": "NEO4J_TEST_URI is not set"}
