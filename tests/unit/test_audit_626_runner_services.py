"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, audit, evaluation, benchmark]
owner: engine-team
status: active
--- /L9_META ---

Audit finding on PR #626 (lane l-eval-ci) at head 90a4cea2.

Spec docs/campaigns/last-mile-11-30-26/lanes/l-eval-ci.md (as amended by D34 on
PR #625), Design 1: the measure job gets two Neo4j Enterprise services of its
own, one per runner on separate ports, so that neither runner shares a database
with the other and neither needs --reset ("One service is not enough: make eval
seeds database orbital-logistics and leaves its nodes, and
tools/release_benchmark.py refuses ... when that database holds any node other
than its lease"). Acceptance: "The workflow test asserts each runner has its
own Neo4j service."

At 90a4cea2 the job has one service, and the benchmark and the evaluation both
point at bolt://localhost:7687; correctness then rests on step order alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deep-plan.yml"
BENCH_STEP = "Release benchmark (measure mode)"
EVAL_STEP = "Release evaluation (measure mode)"


def _measure() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["measure"]


def _step_env(job: dict[str, Any], name: str) -> dict[str, Any]:
    [step] = [step for step in job["steps"] if step.get("name") == name]
    return dict(step.get("env") or {})


def _neo4j_host_ports(job: dict[str, Any]) -> set[int]:
    """Host bolt ports published by the job's Neo4j Enterprise services."""
    ports: set[int] = set()
    for service in (job.get("services") or {}).values():
        if not str(service.get("image", "")).startswith("neo4j:5.18-enterprise@sha256:"):
            continue
        for mapping in service.get("ports") or []:
            host, _, container = str(mapping).partition(":")
            if container == "7687":
                ports.add(int(host))
    return ports


def test_the_measure_job_has_one_neo4j_service_per_runner() -> None:
    assert len(_neo4j_host_ports(_measure())) >= 2, "spec Design 1: one Neo4j service per runner"


def test_the_benchmark_and_the_evaluation_use_different_neo4j_services() -> None:
    job = _measure()
    bench = urlparse(str(_step_env(job, BENCH_STEP).get("NEO4J_URI"))).port
    evaluation = urlparse(str(_step_env(job, EVAL_STEP).get("NEO4J_TEST_URI"))).port
    services = _neo4j_host_ports(job)
    assert bench in services, bench
    assert evaluation in services, evaluation
    assert bench != evaluation, "both runners share one Neo4j service"
