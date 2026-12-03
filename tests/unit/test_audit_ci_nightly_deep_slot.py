"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, nightly, deep-plan, audit]
owner: platform
status: active
--- /L9_META ---

Auditor findings for CI-NIGHTLY-CEG (N3/N4): the Deep slot must name its
failure truthfully. A Deep plan apply run that has already *completed* without
an admitted ``Admit deep dispatch`` job (cancelled while queued by the slot's
concurrency group, or a ``startup_failure`` with no jobs) is not an admission
that "has not finished". Reporting it as ``ADMISSION_PENDING`` sends the
operator to wait for a result that will never arrive. The step's Python is
executed, never the workflow.
"""

from __future__ import annotations

import runpy
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "nightly.yml"
SLOT = "2026-12-03"


@pytest.fixture(scope="module")
def decide(tmp_path_factory: pytest.TempPathFactory) -> Any:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["deep-slot"]["steps"]
    script = next(step for step in steps if step.get("shell") == "python")["run"]
    path = tmp_path_factory.mktemp("audit_deep_slot") / "deep_slot.py"
    path.write_text(script, encoding="utf-8")
    return runpy.run_path(str(path), run_name="audit_nightly_deep_slot")["decide"]


def _completed_apply(run_id: int, conclusion: str) -> dict[str, Any]:
    return {
        "id": run_id,
        "display_title": f"deep apply {SLOT} ceg-deep/v1 key-{run_id}",
        # A genuine Core-scheduled slot run: dispatched on the default branch.
        "event": "workflow_dispatch",
        "head_branch": "main",
        "status": "completed",
        "conclusion": conclusion,
        "head_sha": f"{run_id:040x}",
    }


@pytest.mark.parametrize("conclusion", ["cancelled", "startup_failure"])
def test_audit_completed_apply_without_admit_job_is_not_reported_pending(decide: Any, conclusion: str) -> None:
    # The run is over and no admit job ever ran: main() records it with no admit status.
    runs = [_completed_apply(7, conclusion)]
    jobs = {7: {"admit": None, "admit_status": None, "deep": None, "deep_status": None, "refusal": None}}
    ok, code, lines = decide(SLOT, runs, jobs, lambda _sha: True)
    assert ok is False
    assert code != "ADMISSION_PENDING", lines
    assert not any("has not finished" in line for line in lines), lines
