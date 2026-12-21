"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools, ci]
tags: [ci, secrets-scan, coverage, dependency-review, quality-gate]
owner: engine-team
status: active
--- /L9_META ---

Native outcome classification for the CI controls that call an outside service.

A job conclusion says whether a job's steps exited zero. It does not say that
GitGuardian scanned, or that GitHub reviewed dependencies. This module names what each control actually did, so a workflow
can report it and the Quality Gate cannot count a control that did not run.

It changes no policy: which outcomes fail a job is what the workflows already
did, written down once (``BLOCKING_GITGUARDIAN``,
``ADVISORY_NOT_EXECUTED_GITGUARDIAN``). Standard library only, because the
workflow steps run it with the runner's python3 before anything is installed.
Each subcommand reads its inputs from the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

# ── GitGuardian ──────────────────────────────────────────────────────────────


class GitGuardianOutcome(StrEnum):
    SCANNED_CLEAN = "SCANNED_CLEAN"
    SECRET_DETECTED = "SECRET_DETECTED"  # noqa: S105  # NOSONAR
    KEY_ABSENT = "KEY_ABSENT"
    TOKEN_LACKS_SCOPE = "TOKEN_LACKS_SCOPE"  # noqa: S105  # NOSONAR
    CONTAINER_FAILED_TO_START = "CONTAINER_FAILED_TO_START"
    SCANNER_FAILED = "SCANNER_FAILED"


# The scan ran to a verdict.
EXECUTED_GITGUARDIAN = frozenset({GitGuardianOutcome.SCANNED_CLEAN, GitGuardianOutcome.SECRET_DETECTED})
# Policy carried over unchanged from the workflow this replaces: these fail the job.
BLOCKING_GITGUARDIAN = frozenset({GitGuardianOutcome.SECRET_DETECTED, GitGuardianOutcome.SCANNER_FAILED})
# Policy carried over unchanged: these did not scan and do not fail the job.
# They are reported as NOT EXECUTED and are never counted as an executed control.
ADVISORY_NOT_EXECUTED_GITGUARDIAN = frozenset(
    {
        GitGuardianOutcome.KEY_ABSENT,
        GitGuardianOutcome.TOKEN_LACKS_SCOPE,
        GitGuardianOutcome.CONTAINER_FAILED_TO_START,
    }
)

# `docker run` reserves these for its own failures: 125 the daemon or the image
# pull failed, 126 the command could not be invoked, 127 it was not found.
# ggshield exits 0, 1, 2, 3, 4 or 128 (ggshield/core/errors.py ExitCode, v1.53.0).
_DOCKER_RUN_FAILURES = {
    125: "docker could not create the container (daemon unavailable or image pull failed)",
    126: "the container command could not be invoked",
    127: "the container command was not found",
}
_GGSHIELD_SECRETS_FOUND = 1
_SCOPE_MARKER = "missing the required scope"
_CI_CONTEXT_MARKER = "should only be used in a ci environment"
_SERVER_SKIP_MARKER = "skipping ggshield checks"

# What ggshield needs to recognise GitHub Actions from inside the container
# (ggshield/cmd/secret/scan/ci.py and core/git_hooks/ci/, v1.53.0): `CI` or it
# refuses to run, `GITHUB_ACTIONS` to pick the provider, `GITHUB_SHA` and the
# range variables to pick the commits.
GGSHIELD_CI_ENV = (
    "CI",
    "GITHUB_ACTIONS",
    "GITHUB_SHA",
    "GITHUB_PUSH_BEFORE_SHA",
    "GITHUB_PUSH_BASE_SHA",
    "GITHUB_PULL_BASE_SHA",
    "GITHUB_DEFAULT_BRANCH",
)


@dataclass(frozen=True)
class GitGuardianResult:
    outcome: GitGuardianOutcome
    reason: str

    @property
    def executed(self) -> bool:
        return self.outcome in EXECUTED_GITGUARDIAN

    @property
    def blocking(self) -> bool:
        return self.outcome in BLOCKING_GITGUARDIAN


def _unignored_incidents(report: str) -> tuple[int, list[str]] | None:
    """Count the incidents in a `--json` report that ggshield did not itself ignore.

    The field relied on is ``ignore_reason`` on each incident under
    ``entities_with_incidents[].incidents[]`` of every scan collection
    (ggshield v1.53.0, ``verticals/secret/output/schemas.py``
    ``JSONScanCollectionSchema``). ggshield sets it to an object such as
    ``{"kind": "not_introduced", "detail": null}`` for a finding it ignored,
    for example a known secret on a line the commit removes, and to null for
    a finding it reports. Without ``--all-secrets`` it omits ignored findings
    altogether, so a clean report usually lists none.

    A collection is the schema's shape: ``total_incidents`` (its one required
    field) is an integer; ``entities_with_incidents``, ``errors`` and nested
    ``scans`` are lists when present. ggshield omits ``entities_with_incidents``
    for a commit with no file results (a merge commit, for one). A collection
    that reports ``errors`` was not fully scanned.

    The counts must agree with what is listed (``secret_json_output_handler.py``
    ``create_scan_dict``): an entity's ``total_incidents`` is the number of
    incidents it lists, and a collection's is the sum of its entities' plus
    its nested scans' totals. A report that counts an incident it does not list
    names a finding no ``ignore_reason`` can be read from, so it fails closed.

    Returns the number of incidents with no ``ignore_reason`` and the ignore
    kinds of the rest, or None when the report is not that shape, its counts
    disagree with its lists, or it reports a scan error.
    """
    try:
        data = json.loads(report)
    except ValueError:
        return None
    unignored = 0
    ignored_kinds: list[str] = []
    pending: list[object] = [data]
    while pending:
        collection = pending.pop()
        if not isinstance(collection, dict) or type(collection.get("total_incidents")) is not int:
            return None
        entities = collection.get("entities_with_incidents", [])
        errors = collection.get("errors", [])
        scans = collection.get("scans", [])
        if not (isinstance(entities, list) and isinstance(errors, list) and isinstance(scans, list)) or errors:
            return None
        pending.extend(scans)
        nested = _nested_incident_total(scans)
        if nested is None:
            return None
        counted = _entity_incident_counts(entities, ignored_kinds)
        if counted is None:
            return None
        listed, added_unignored = counted
        unignored += added_unignored
        if collection["total_incidents"] != listed + nested:
            return None
    return unignored, ignored_kinds


def _nested_incident_total(scans: list[object]) -> int | None:
    nested = 0
    for scan in scans:
        total = scan.get("total_incidents") if isinstance(scan, dict) else None
        if type(total) is not int:
            return None
        nested += total
    return nested


def _entity_incident_counts(entities: list[object], ignored_kinds: list[str]) -> tuple[int, int] | None:
    listed = 0
    unignored = 0
    for entity in entities:
        counted = _one_entity_incidents(entity, ignored_kinds)
        if counted is None:
            return None
        entity_listed, entity_unignored = counted
        listed += entity_listed
        unignored += entity_unignored
    return listed, unignored


def _one_entity_incidents(entity: object, ignored_kinds: list[str]) -> tuple[int, int] | None:
    incidents = entity.get("incidents") if isinstance(entity, dict) else None
    if not isinstance(incidents, list) or not all(isinstance(incident, dict) for incident in incidents):
        return None
    if entity.get("total_incidents", len(incidents)) != len(incidents):
        return None
    unignored = 0
    for incident in incidents:
        outcome = _incident_ignore_kind(incident)
        if outcome is False:
            return None
        if outcome is None:
            unignored += 1
        else:
            ignored_kinds.append(outcome)
    return len(incidents), unignored


def _incident_ignore_kind(incident: dict[str, object]) -> str | bool | None:
    """None if unignored, the ignore kind, or False when the reason is malformed."""
    reason = incident.get("ignore_reason")
    if reason is None:
        return None
    if isinstance(reason, dict) and isinstance(reason.get("kind"), str) and reason["kind"]:
        return reason["kind"]
    return False


def classify_gitguardian(
    *, key_present: bool, exit_code: int | None, output: str, report: str = ""
) -> GitGuardianResult:
    """Name what the scan did from the key, the `docker run` exit code, its output and its report.

    The exit code decides. Output text (stderr and stdout) only refines an exit
    code that is already known, because `docker run` prints "Unable to find
    image ... locally" before every successful cold pull. An exit 0 is a clean
    scan only when *report*, ggshield's `--json` stdout, parses and lists no
    incident without an ``ignore_reason`` (see ``_unignored_incidents``).
    """
    if not key_present:
        return GitGuardianResult(GitGuardianOutcome.KEY_ABSENT, "GITGUARDIAN_API_KEY is not set in this context")
    if exit_code is None:
        return GitGuardianResult(GitGuardianOutcome.CONTAINER_FAILED_TO_START, "docker is not available on this runner")
    if exit_code in _DOCKER_RUN_FAILURES:
        return GitGuardianResult(GitGuardianOutcome.CONTAINER_FAILED_TO_START, _DOCKER_RUN_FAILURES[exit_code])

    text = output.lower()
    if exit_code == 0:
        if _SERVER_SKIP_MARKER in text:
            return GitGuardianResult(
                GitGuardianOutcome.SCANNER_FAILED, "ggshield exited 0 after skipping its checks (server unavailable)"
            )
        counted = _unignored_incidents(report)
        if counted is None:
            return GitGuardianResult(
                GitGuardianOutcome.SCANNER_FAILED, "ggshield exited 0 without a readable JSON scan report"
            )
        unignored, ignored_kinds = counted
        if unignored:
            return GitGuardianResult(
                GitGuardianOutcome.SECRET_DETECTED,
                f"ggshield exited 0 but reported {unignored} incident(s) it did not ignore",
            )
        if ignored_kinds:
            return GitGuardianResult(
                GitGuardianOutcome.SCANNED_CLEAN,
                "ggshield scanned the commit range; every finding it listed is one it ignored "
                f"({', '.join(sorted(set(ignored_kinds)))})",
            )
        return GitGuardianResult(GitGuardianOutcome.SCANNED_CLEAN, "ggshield scanned the commit range")
    if _SCOPE_MARKER in text:
        return GitGuardianResult(GitGuardianOutcome.TOKEN_LACKS_SCOPE, "the API token is missing a required scope")
    if exit_code == _GGSHIELD_SECRETS_FOUND:
        return GitGuardianResult(GitGuardianOutcome.SECRET_DETECTED, "ggshield reported at least one incident")
    if _CI_CONTEXT_MARKER in text:
        return GitGuardianResult(
            GitGuardianOutcome.SCANNER_FAILED, "ci_context_missing: ggshield did not see a CI environment"
        )
    return GitGuardianResult(GitGuardianOutcome.SCANNER_FAILED, f"ggshield exited {exit_code}")


# The only image the scan may run: ggshield at a release tag, pinned by digest.
# GGSHIELD_IMAGE comes from the environment and lands in `docker run` argv, so
# a value outside this shape (a docker option such as `--privileged` or
# `-v /:/host`, another image, an unpinned tag) is refused before any process
# starts (CEG #642, dangerous-subprocess-use-tainted-env-args).
GGSHIELD_IMAGE_PATTERN = re.compile(r"gitguardian/ggshield:v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}")


def ggshield_image_defect(image: str) -> str | None:
    """Why *image* may not reach `docker run`, or None when it is a digest-pinned ggshield image."""
    if not image:
        return "GGSHIELD_IMAGE is not set; the workflow must name the pinned image"
    if not GGSHIELD_IMAGE_PATTERN.fullmatch(image):
        return (
            f"GGSHIELD_IMAGE {image!r} is not a digest-pinned ggshield image "
            "(gitguardian/ggshield:vX.Y.Z@sha256:<64 hex>)"
        )
    return None


def gitguardian_docker_argv(image: str, workdir: Path) -> list[str]:
    """The `docker run` command: the pinned image, the key and the CI context by name only."""
    defect = ggshield_image_defect(image)
    if defect is not None:
        raise ValueError(defect)
    argv = ["docker", "run", "--rm", "--entrypoint", "ggshield", "-e", "GITGUARDIAN_API_KEY"]
    for name in GGSHIELD_CI_ENV:
        argv += ["-e", name]
    argv += ["-v", f"{workdir}:/src", "-w", "/src", image, "secret", "scan", "ci", "--json"]
    return argv


def gitguardian_exit_code(result: GitGuardianResult, scanner_exit_code: int | None) -> int:
    return (scanner_exit_code or 1) if result.blocking else 0


def gitguardian_report(result: GitGuardianResult) -> list[str]:
    verdict = {
        GitGuardianOutcome.SCANNED_CLEAN: "EXECUTED: scanned, no secret found",
        GitGuardianOutcome.SECRET_DETECTED: "EXECUTED: secret detected (blocking)",
        GitGuardianOutcome.SCANNER_FAILED: "NOT EXECUTED: the scanner started and failed (blocking)",
    }.get(result.outcome, "NOT EXECUTED: advisory skip under the existing policy; this is not a clean scan")
    return [
        "### GitGuardian secrets scan",
        "",
        f"- outcome: `{result.outcome.value}`",
        f"- executed: `{str(result.executed).lower()}`",
        f"- reason: {result.reason}",
        f"- {verdict}",
    ]


def run_gitguardian_scan() -> int:
    image = os.environ.get("GGSHIELD_IMAGE", "")
    defect = ggshield_image_defect(image)
    if defect is not None:
        _annotate("error", defect)
        return 2
    key_present = bool(os.environ.get("GITGUARDIAN_API_KEY"))
    exit_code: int | None = None
    output = report = ""
    if key_present and shutil.which("docker"):
        # stdout is ggshield's JSON report; docker's pull progress and ggshield's
        # messages go to stderr, so the two are kept apart.
        completed = subprocess.run(
            gitguardian_docker_argv(image, Path.cwd()),
            capture_output=True,
            text=True,
            check=False,
        )
        exit_code, report = completed.returncode, completed.stdout
        output = completed.stderr + completed.stdout
        sys.stdout.write(output if output.endswith("\n") or not output else output + "\n")

    result = classify_gitguardian(key_present=key_present, exit_code=exit_code, output=output, report=report)
    _write_outputs({"outcome": result.outcome.value, "executed": str(result.executed).lower(), "reason": result.reason})
    _write_summary(gitguardian_report(result))
    title = f"GitGuardian {result.outcome.value}"
    if result.blocking:
        _annotate("error", f"{title}: {result.reason}")
    elif not result.executed:
        _annotate("warning", f"{title}: NOT EXECUTED, not a clean scan. {result.reason}")
    else:
        sys.stdout.write(f"{title}: {result.reason}\n")
    return gitguardian_exit_code(result, exit_code)


# ── Quality Gate aggregate ───────────────────────────────────────────────────

SECRETS_JOB = "secrets-scan"
QUALITY_GATE_JOBS = ("semgrep", SECRETS_JOB, "yaml-validate")


@dataclass(frozen=True)
class GateVerdict:
    passed: bool
    executed: tuple[str, ...]
    not_executed: tuple[str, ...]
    failed: tuple[str, ...]
    lines: tuple[str, ...] = ()


def quality_gate_verdict(job_results: dict[str, str], secrets_native: str) -> GateVerdict:
    """Aggregate job conclusions without letting a conclusion stand in for a native result.

    A job that did not conclude `success` fails the gate, as before. The secrets
    job is also read through its native outcome: `success` counts as an executed
    control only when the scan ran clean. An advisory skip passes under the
    existing policy and is listed as not executed. `success` with a missing,
    unknown or blocking native outcome is a contradiction and fails.
    """
    executed: list[str] = []
    not_executed: list[str] = []
    failed: list[str] = []
    lines: list[str] = []

    for job in QUALITY_GATE_JOBS:
        conclusion = job_results.get(job, "")
        if conclusion != "success":
            failed.append(job)
            detail = f" (native outcome: {secrets_native or 'none reported'})" if job == SECRETS_JOB else ""
            lines.append(f"FAILED        {job}: job concluded '{conclusion or 'unknown'}'{detail}")
            continue
        if job != SECRETS_JOB:
            executed.append(job)
            lines.append(f"EXECUTED      {job}: success")
            continue
        _record_secrets_success(job, secrets_native, executed, not_executed, failed, lines=lines)

    return GateVerdict(not failed, tuple(executed), tuple(not_executed), tuple(failed), tuple(lines))


def _record_secrets_success(
    job: str,
    secrets_native: str,
    executed: list[str],
    not_executed: list[str],
    failed: list[str],
    *,
    lines: list[str],
) -> None:
    try:
        native = GitGuardianOutcome(secrets_native)
    except ValueError:
        failed.append(job)
        lines.append(
            f"FAILED        {job}: job concluded 'success' with no recognised native outcome "
            f"('{secrets_native}'); it cannot be counted as an executed scan"
        )
        return
    if native is GitGuardianOutcome.SCANNED_CLEAN:
        executed.append(job)
        lines.append(f"EXECUTED      {job}: {native.value}")
        return
    if native in ADVISORY_NOT_EXECUTED_GITGUARDIAN:
        not_executed.append(job)
        lines.append(f"NOT EXECUTED  {job}: {native.value} (advisory skip under the existing policy)")
        return
    failed.append(job)
    lines.append(f"FAILED        {job}: job concluded 'success' but the native outcome is {native.value}")


def run_quality_gate() -> int:
    # yaml-validate -> YAML_VALIDATE_RESULT, and so on: one variable per job the gate needs.
    job_results = {job: os.environ.get(f"{job.upper().replace('-', '_')}_RESULT", "") for job in QUALITY_GATE_JOBS}
    verdict = quality_gate_verdict(job_results, os.environ.get("SECRETS_SCAN_NATIVE", ""))
    total = len(QUALITY_GATE_JOBS)
    headline = (
        f"Quality gate {'passed' if verdict.passed else 'FAILED'}: "
        f"{len(verdict.executed)} of {total} controls executed, "
        f"{len(verdict.not_executed)} not executed, {len(verdict.failed)} failed."
    )
    footer = "This gate did not run pytest. The full catalog is deep-plan.yml."
    sys.stdout.write("\n".join(["QUALITY GATE SUMMARY", "", *verdict.lines, "", headline, footer]) + "\n")
    _write_summary(["### Quality Gate", "", "```", *verdict.lines, "```", "", headline, "", footer])
    buckets = {"executed": verdict.executed, "not_executed": verdict.not_executed, "failed": verdict.failed}
    _write_outputs({name: ",".join(jobs) for name, jobs in buckets.items()})
    for job in verdict.not_executed:
        _annotate("warning", f"{job} was NOT EXECUTED and is not counted as a passed control")
    if not verdict.passed:
        _annotate("error", headline)
        return 1
    return 0


# ── Dependency review ────────────────────────────────────────────────────────


class GraphAvailability(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class ReviewExecution(StrEnum):
    EXECUTED_PASSED = "EXECUTED_PASSED"
    EXECUTED_FAILED = "EXECUTED_FAILED"
    NOT_EXECUTED = "NOT_EXECUTED"


# The compare API answers 404 or 403 when the dependency graph is not enabled
# or not readable with this token. Any other failure says nothing about the graph.
_GRAPH_NOT_READABLE_STATUS = frozenset({"403", "404"})


def classify_dependency_review(
    graph_available: str, review_step_outcome: str, http_status: str = ""
) -> tuple[GraphAvailability, ReviewExecution]:
    """Two separate facts: could the dependency graph be read, and did the review run."""
    if graph_available == "true":
        graph = GraphAvailability.AVAILABLE
    elif graph_available == "false" and http_status in _GRAPH_NOT_READABLE_STATUS:
        graph = GraphAvailability.UNAVAILABLE
    else:
        graph = GraphAvailability.UNKNOWN
    review = {"success": ReviewExecution.EXECUTED_PASSED, "failure": ReviewExecution.EXECUTED_FAILED}.get(
        review_step_outcome, ReviewExecution.NOT_EXECUTED
    )
    return graph, review


def run_dependency_review_report() -> int:
    http_status = os.environ.get("GRAPH_HTTP_STATUS", "")
    graph, review = classify_dependency_review(
        os.environ.get("GRAPH_AVAILABLE", ""), os.environ.get("REVIEW_STEP_OUTCOME", ""), http_status
    )
    graph_detail = {
        GraphAvailability.AVAILABLE: "the compare API answered",
        GraphAvailability.UNAVAILABLE: f"the compare API answered HTTP {http_status}: not enabled or not readable",
        GraphAvailability.UNKNOWN: (
            f"the availability check failed (HTTP {http_status or 'unknown'}); the graph state is not known"
        ),
    }[graph]
    lines = ["### Dependency review", "", f"- dependency graph: `{graph.value}` ({graph_detail})"]
    lines.append(f"- review: `{review.value}`")
    if review is ReviewExecution.NOT_EXECUTED:
        lines.append("- No dependency was reviewed. This run says nothing about vulnerabilities or licences.")
        _annotate(
            "warning",
            f"Dependency review NOT EXECUTED (dependency graph {graph.value}: {graph_detail}); "
            "this is not a clean review",
        )
    _write_summary(lines)
    _write_outputs({"graph": graph.value, "review": review.value})
    sys.stdout.write(f"dependency graph: {graph.value} ({graph_detail})\nreview: {review.value}\n")
    return 0


# ── Coverage upload ──────────────────────────────────────────────────────────


# ── GitHub Actions plumbing ──────────────────────────────────────────────────


def _append(env_name: str, lines: list[str]) -> None:
    target = os.environ.get(env_name)
    if not target:
        return
    with Path(target).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def _write_outputs(values: dict[str, str]) -> None:
    _append("GITHUB_OUTPUT", [f"{name}={value}" for name, value in values.items()])


def _write_summary(lines: list[str]) -> None:
    _append("GITHUB_STEP_SUMMARY", [*lines, ""])


def _annotate(level: str, message: str) -> None:
    sys.stdout.write(f"::{level}::{message}\n")


_COMMANDS = {
    "gitguardian-scan": run_gitguardian_scan,
    "quality-gate": run_quality_gate,
    "dependency-review": run_dependency_review_report,
}


def main(argv: list[str] | None = None) -> int:
    sections = (__doc__ or "").split("\n\n")
    parser = argparse.ArgumentParser(description=sections[1] if len(sections) > 1 else None)
    parser.add_argument("command", choices=sorted(_COMMANDS))
    return _COMMANDS[parser.parse_args(argv).command]()


if __name__ == "__main__":
    raise SystemExit(main())
