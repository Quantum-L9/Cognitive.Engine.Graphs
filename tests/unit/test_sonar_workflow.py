"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, sonar]
owner: platform
status: active
--- /L9_META ---

The pull-request Sonar job never ends green without an analysis.

Until 2026-12-29 a head with no `Analyze (central Core)` run skipped the scan and the job passed, so no pull
request was analysed for a week and nothing said so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/sonar.yml"
MEASURED = "steps.analyze.outputs.run-id != ''"
ABSENT = "steps.analyze.outputs.absent == 'true'"


@pytest.fixture(scope="module")
def steps() -> list[dict[str, Any]]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sonar"]["steps"]


def _scans(steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        s["if"]: s for s in steps if "run-sonar@" in s.get("uses", "") or "sonarqube-scan-action@" in s.get("uses", "")
    }


def test_each_outcome_of_the_analyze_wait_has_its_own_scan(steps: list[dict[str, Any]]) -> None:
    assert set(_scans(steps)) == {MEASURED, ABSENT}
    wait = next(s for s in steps if s.get("id") == "analyze")["run"]
    # The wait passes only by naming a run or by saying it is absent; every other exit is a failure.
    assert wait.count("exit 0") == 2
    assert wait.count('echo "absent=true" >> "$GITHUB_OUTPUT"') == 1
    assert wait.count('echo "run-id=${run_id}"') == 1


def test_the_scan_without_coverage_excludes_it_and_waits_for_the_quality_gate(steps: list[dict[str, Any]]) -> None:
    args = _scans(steps)[ABSENT]["with"]["args"].split()
    assert "-Dsonar.coverage.exclusions=**/*" in args
    assert "-Dsonar.qualitygate.wait=true" in args


def test_the_summary_says_coverage_was_not_measured(steps: list[dict[str, Any]]) -> None:
    said = [s["run"] for s in steps if s.get("if") == ABSENT and "run" in s]
    assert len(said) == 1
    assert "coverage not measured" in said[0]
    assert "GITHUB_STEP_SUMMARY" in said[0]


def test_no_step_may_fail_quietly(steps: list[dict[str, Any]]) -> None:
    assert not [s["name"] for s in steps if s.get("continue-on-error")]
