"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [benchmark, match, feature-gates, diag-bench, manual]
owner: engine-team
status: active
--- /L9_META ---

DIAG-BENCH: the latency of ``handle_match`` with the match-intelligence diagnostics on and off.

A manual benchmark that is never collected by pytest (it lives outside ``tests/``) and never runs
in CI. It boots the engine against Neo4j (a testcontainers ``neo4j:5.18-enterprise`` unless
``--neo4j-uri`` names one), loads the neutral synthetic pack ``tests/fixtures/match_profile``
scaled to N tasks through the real ``handle_sync`` path, and times ``handle_match`` under each
flag configuration in ``CONFIGS``, interleaved per round so drift hits every configuration alike.

Graph shape per N tasks (seeded, so a rerun builds the same graph): every task SERVES one goal of
max(10, N/200), and a second with probability 0.3; 20 % NEED_APPROVAL of max(10, N/50) approvals,
half of them not granted; each task USES 0..5 of max(10, N/20) resources and sits in one of 50
categories. The match asks for goal G1, so it ranks about N/200 tasks while every other task
reaches the exclusion diagnostics through the serves_goal gate.

Usage::

    python -m tools.bench.match_intelligence_bench --sizes 1000,10000,50000 \\
        --json artifacts/bench/match-intelligence.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import random
import shutil
import statistics
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.path_policy import PathPolicyError, resolve_root, resolve_under_root, write_text_no_follow

logger = logging.getLogger("match_intelligence_bench")

TENANT = "match-profile"
FIXTURE = REPOSITORY_ROOT / "tests" / "fixtures" / "match_profile" / TENANT
SYNC_BATCH = 500  # engine/sync/generator.py MAX_RELATIONSHIP_BATCH

_OFF = {
    "match_gate_exclusion_diagnostics_enabled": False,
    "match_gate_blocking_nodes_enabled": False,
    "match_dimension_evidence_edges_enabled": False,
}
CONFIGS: dict[str, dict[str, bool]] = {
    "baseline": dict(_OFF),
    "diagnostics": {**_OFF, "match_gate_exclusion_diagnostics_enabled": True},
    "diagnostics+blocking_nodes": {
        **_OFF,
        "match_gate_exclusion_diagnostics_enabled": True,
        "match_gate_blocking_nodes_enabled": True,
    },
    "dimension_evidence_edges": {**_OFF, "match_dimension_evidence_edges_enabled": True},
}


# Multi-hop: resource_use cites the USES edges of Task -> Resource <- Task -> Resource, a path that
# fans out through every task sharing a resource (about 2.5 * N / resources tasks per resource).
MULTIHOP_CONFIGS: dict[str, dict[str, bool]] = {
    "baseline (3-hop spec)": dict(_OFF),
    "dimension_evidence_edges (3-hop path)": {**_OFF, "match_dimension_evidence_edges_enabled": True},
}
_ONE_HOP = "          - - {type: USES, direction: out, to_label: Resource}\n"
_THREE_HOPS = (
    _ONE_HOP
    + "            - {type: USES, direction: in, to_label: Task}\n"
    + "            - {type: USES, direction: out, to_label: Resource}\n"
)


def _multihop_spec(text: str) -> str:
    """The fixture spec with its one-hop resource_use evidence path made three hops long."""
    if text.count(_ONE_HOP) != 1:
        raise RuntimeError("the match-profile fixture no longer declares the one-hop USES evidence path")
    return text.replace(_ONE_HOP, _THREE_HOPS)


def _edge(source: str, target: str, ref: str) -> dict[str, Any]:
    return {
        "from_id": source,
        "to_id": target,
        "evidence_ref": ref,
        "source_ref": "synthetic:diag-bench",
        "confidence": 1.0,
        "assertion_status": "reported",
        "polarity": "positive",
    }


def build_graph(n: int, seed: int, graph: str = "typical") -> list[tuple[str, list[dict[str, Any]]]]:
    """The neutral synthetic tenant for ``n`` tasks, as ``(entity_type, rows)`` sync batches.

    ``most_pass`` is the diagnostics' worst case: every task serves G1 and only the last ten need
    an approval that is not granted, so fewer candidates are excluded than the diagnostics limit
    and the walk reads every candidate.
    """
    rng = random.Random(seed)
    goals = max(10, n // 200)
    approvals = max(10, n // 50)
    resources = max(10, n // 20)
    tasks: list[dict[str, Any]] = []
    serves: list[dict[str, Any]] = []
    needs: list[dict[str, Any]] = []
    uses: list[dict[str, Any]] = []
    for index in range(n):
        task = f"T{index}"
        tasks.append(
            {
                "task_id": task,
                "category_id": f"K{rng.randrange(50)}",
                "effort": round(rng.uniform(0.0, 100.0), 2),
                "record_evidence_ref": f"synthetic:task:{task}",
            }
        )
        targets = {1} if graph == "most_pass" else {rng.randrange(goals)}
        if rng.random() < 0.3:
            targets.add(rng.randrange(goals))
        serves.extend(_edge(task, f"G{g}", f"synthetic:serves:{task}:{g}") for g in sorted(targets))
        if graph == "most_pass" and index >= n - 10:
            needs.append(_edge(task, "A1", f"synthetic:needs:{task}"))  # A1 is never granted
        elif graph != "most_pass" and rng.random() < 0.2:
            approval = rng.randrange(approvals)
            needs.append(_edge(task, f"A{approval}", f"synthetic:needs:{task}"))
        for resource in sorted(rng.sample(range(resources), rng.randint(0, 5))):
            uses.append(_edge(task, f"R{resource}", f"synthetic:uses:{task}:{resource}"))
    return [
        ("goals", [{"goal_id": f"G{g}"} for g in range(goals)]),
        ("approvals", [{"approval_id": f"A{a}", "granted": a % 2 == 0} for a in range(approvals)]),
        ("resources", [{"resource_id": f"R{r}"} for r in range(resources)]),
        ("categories", [{"category_id": f"K{k}"} for k in range(50)]),
        ("tasks", tasks),
        ("serves", serves),
        ("needs-approval", needs),
        ("uses", uses),
    ]


@contextmanager
def _neo4j(uri: str | None, user: str, password: str) -> Iterator[dict[str, str]]:
    if uri:
        yield {"uri": uri, "user": user, "password": password}
        return
    from testcontainers.neo4j import Neo4jContainer

    container = Neo4jContainer(image="neo4j:5.18-enterprise")  # the image tests/conftest.py uses
    container.with_env("NEO4J_ACCEPT_LICENSE_AGREEMENT", "yes")
    container.start()
    try:
        yield {"uri": container.get_connection_url(), "user": "neo4j", "password": "password"}
    finally:
        container.stop()


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(fraction * len(ordered)) - 1))]


async def _load(n: int, seed: int, graph: str) -> dict[str, int]:
    from engine.handlers import handle_sync

    counts: dict[str, int] = {}
    for entity_type, rows in build_graph(n, seed, graph):
        for start in range(0, len(rows), SYNC_BATCH):
            response = await handle_sync(
                TENANT, {"entity_type": entity_type, "batch": rows[start : start + SYNC_BATCH]}
            )
            if response.get("status") != "success":
                raise RuntimeError(f"sync {entity_type} failed: {response}")
        counts[entity_type] = len(rows)
    return counts


async def _time_match(request: dict[str, Any]) -> tuple[float, int]:
    from engine.handlers import handle_match

    start = time.perf_counter()
    response = await handle_match(TENANT, json.loads(json.dumps(request)))
    return (time.perf_counter() - start) * 1000.0, len(response.get("candidates", []))


async def _measure(
    configs: dict[str, dict[str, bool]],
    request: dict[str, Any],
    *,
    iterations: int,
    warmup: int,
    timings: dict[str, list[float]],
    rows: dict[str, int],
) -> None:
    """Time each configuration, interleaved per round; warmup rounds are discarded."""
    from engine.config.settings import settings

    for name in configs:
        timings[name] = []
    for round_index in range(warmup + iterations):
        for name, flags in configs.items():
            for flag, value in flags.items():
                setattr(settings, flag, value)
            elapsed, returned = await _time_match(request)
            if round_index >= warmup:
                timings[name].append(elapsed)
            rows[name] = returned
    for flag, value in _OFF.items():
        setattr(settings, flag, value)


async def run_size(
    n: int, neo4j: dict[str, str], *, seed: int, iterations: int, warmup: int, top_n: int, graph: str = "typical"
) -> dict[str, Any]:
    """Load ``n`` tasks into a fresh database and time every configuration."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.graph.driver import GraphDriver
    from engine.state import get_state

    root = Path(tempfile.mkdtemp(prefix="diag-bench-"))
    shutil.copytree(FIXTURE, root / TENANT)
    admin = GraphDriver(uri=neo4j["uri"], username=neo4j["user"], password=neo4j["password"])
    await admin.connect()
    await admin.execute_query(cypher=f"CREATE OR REPLACE DATABASE `{TENANT}` WAIT", parameters={}, database="system")
    await admin.close()
    for name, value in {
        "neo4j_uri": neo4j["uri"],
        "neo4j_username": neo4j["user"],
        "neo4j_password": neo4j["password"],
        "domains_root": root,
        "gds_enabled": False,
        "init_schema_at_boot_enabled": True,
    }.items():
        setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        load_start = time.perf_counter()
        counts = await _load(n, seed, graph)
        load_seconds = time.perf_counter() - load_start
        request = {"query": {"goal_id": "G1"}, "match_direction": "ready_work", "top_n": top_n}
        timings: dict[str, list[float]] = {}
        rows: dict[str, int] = {}
        await _measure(CONFIGS, request, iterations=iterations, warmup=warmup, timings=timings, rows=rows)
        if graph != "most_pass":  # the worst case skips the three-hop pass
            # The same data under a spec whose resource_use evidence path is three hops long.
            await lifecycle.shutdown()
            spec = root / TENANT / "spec.yaml"
            spec.write_text(_multihop_spec(spec.read_text(encoding="utf-8")), encoding="utf-8")
            get_state().reset()
            lifecycle = GraphLifecycle()
            await lifecycle.startup()
            await _measure(MULTIHOP_CONFIGS, request, iterations=iterations, warmup=warmup, timings=timings, rows=rows)
    finally:
        await lifecycle.shutdown()
        get_state().reset()
        shutil.rmtree(root, ignore_errors=True)
    return {
        "tasks": n,
        "graph": graph,
        "counts": counts,
        "load_seconds": round(load_seconds, 1),
        "configs": {
            name: {
                "p50_ms": round(statistics.median(values), 1),
                "p95_ms": round(_percentile(values, 0.95), 1),
                "max_ms": round(max(values), 1),
                "rows_returned": rows[name],
            }
            for name, values in timings.items()
        },
    }


def render_markdown(results: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """The results as the table docs/benchmarks/ commits."""
    lines = [
        (
            f"Host: {meta['host']} · Neo4j {meta['neo4j_image']} · iterations {meta['iterations']} "
            f"(warmup {meta['warmup']}) · top_n {meta['top_n']} · seed {meta['seed']}"
        ),
        "",
        "| Tasks | Configuration | p50 ms | p95 ms | p95 / baseline | Rows returned |",
        "|------:|---------------|-------:|-------:|---------------:|--------------:|",
    ]
    for result in results:
        for name, stats in result["configs"].items():
            base_name = "baseline (3-hop spec)" if "3-hop" in name else "baseline"
            base = result["configs"][base_name]["p95_ms"] or 1.0
            tasks = f"{result['tasks']:,}" + (" (most pass)" if result.get("graph") == "most_pass" else "")
            lines.append(
                f"| {tasks} | {name} | {stats['p50_ms']} | {stats['p95_ms']} | "
                f"{stats['p95_ms'] / base:.2f}x | {stats['rows_returned']} |"
            )
    return "\n".join(lines) + "\n"


async def _main(args: argparse.Namespace) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    runs = [(int(v), "typical") for v in args.sizes.split(",") if v.strip()]
    runs += [(int(v), "most_pass") for v in args.worst_sizes.split(",") if v.strip()]
    results = []
    with _neo4j(args.neo4j_uri, args.neo4j_user, args.neo4j_password) as neo4j:
        for n, graph in runs:
            logger.warning("DIAG-BENCH: loading and timing %d tasks (%s)", n, graph)
            results.append(
                await run_size(
                    n,
                    neo4j,
                    seed=args.seed,
                    iterations=args.iterations,
                    warmup=args.warmup,
                    top_n=args.top_n,
                    graph=graph,
                )
            )
    meta = {
        "host": f"{platform.machine()} {platform.system()}, {os.cpu_count()} CPU",
        "neo4j_image": "external" if args.neo4j_uri else "neo4j:5.18-enterprise (testcontainers)",
        "iterations": args.iterations,
        "warmup": args.warmup,
        "top_n": args.top_n,
        "seed": args.seed,
    }
    return results, meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    parser.add_argument("--sizes", default="1000,10000,50000", help="comma-separated task counts")
    parser.add_argument("--worst-sizes", default="", help="task counts for the most-pass worst case")
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--top-n", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--neo4j-uri", default=None, help="use this Neo4j instead of a testcontainer")
    parser.add_argument("--neo4j-user", default="neo4j")
    parser.add_argument("--neo4j-password", default="password")
    parser.add_argument("--json", default=None, help="also write the raw results here (under --root)")
    parser.add_argument("--root", default=".", help="allowed root for --json (default: current directory)")
    args = parser.parse_args(argv)
    json_path: Path | None = None
    if args.json:
        try:
            json_path = resolve_under_root(args.json, resolve_root(args.root), option="--json")
        except PathPolicyError as exc:
            parser.error(str(exc))
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("engine").setLevel(logging.ERROR)  # per-call audit-flush noise, not results
    results, meta = asyncio.run(_main(args))
    sys.stdout.write(render_markdown(results, meta))
    if json_path is not None:
        payload = json.dumps({"meta": meta, "results": results}, indent=2) + "\n"
        write_text_no_follow(json_path.parent, json_path.name, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
