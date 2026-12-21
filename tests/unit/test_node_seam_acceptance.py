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

Witnesses for the NODE-MESH seam caller, .github/workflows/node-seam-acceptance.yml.

The called workflow (Constellation.Gate accept-node-seam.yml) checks Gate out at
`gate_revision`, so the `uses:` ref and that input must name one commit; Core's
binding engine moves both together only while the binding names this job.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "node-seam-acceptance.yml"
BINDINGS = ROOT / ".l9" / "bindings.yaml"
PRODUCER = "Quantum-L9/Constellation.Gate"
CALLED = ".github/workflows/accept-node-seam.yml"
JOB = "gate-seam-acceptance"
USES = re.compile(rf"^{re.escape(PRODUCER)}/{re.escape(CALLED)}@(?P<sha>[0-9a-f]{{40}})$")


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _triggers() -> dict:
    document = _workflow()
    # YAML 1.1 reads the bare key `on` as boolean True.
    return document.get("on", document.get(True))


def _binding() -> dict:
    document = yaml.safe_load(BINDINGS.read_text())
    matches = [b for b in document["bindings"] if b["id"] == JOB]
    assert len(matches) == 1, "exactly one gate-seam-acceptance binding"
    return matches[0]


def test_the_pin_and_gate_revision_name_one_commit() -> None:
    job = _workflow()["jobs"][JOB]
    match = USES.match(job["uses"])
    assert match, f"uses: must be {PRODUCER}/{CALLED}@<40-hex>, got {job['uses']!r}"
    assert job["with"] == {"gate_revision": match["sha"]}


def test_only_the_read_token_is_passed() -> None:
    job = _workflow()["jobs"][JOB]
    assert job["secrets"] == {"L9_GITHUB_READ_TOKEN": "${{ secrets.L9_GITHUB_READ_TOKEN }}"}


def test_one_job_calls_the_producer_workflow() -> None:
    callers = [
        name
        for name, job in _workflow()["jobs"].items()
        if str(job.get("uses", "")).startswith(f"{PRODUCER}/{CALLED}@")
    ]
    assert callers == [JOB]


def test_no_privileged_trigger_and_read_only_permissions() -> None:
    triggers = _triggers()
    assert set(triggers) == {"pull_request", "push", "workflow_dispatch"}
    assert triggers["push"] == {"branches": ["main"]}
    assert _workflow()["permissions"] == {"contents": "read"}


def test_fork_pull_requests_are_skipped() -> None:
    condition = " ".join(_workflow()["jobs"][JOB]["if"].split())
    assert condition == (
        "github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository"
    )


def test_core_binding_owns_the_pair() -> None:
    binding = _binding()
    assert binding["class"] == "workflow-ref"
    assert binding["producer"] == PRODUCER
    assert binding["file"] == ".github/workflows/node-seam-acceptance.yml"
    assert binding["call"] == {"job": JOB, "workflow": CALLED, "input": "gate_revision"}
    assert binding["version_source"] == {"kind": "producer-head", "branch": "main"}
