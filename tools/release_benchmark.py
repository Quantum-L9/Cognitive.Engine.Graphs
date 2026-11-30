"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [tools, benchmark, performance, evaluation]
owner: engine-team
status: active
--- /L9_META ---

tools/release_benchmark.py — release benchmark runner (CEG #440, Phase A of
docs/contracts/eval/benchmarks.yaml). It measures and records; it sets no thresholds.

Without ``--thresholds`` the receipt has ``"thresholds": null``, ``"mode": "measure"`` and
never fails on a value. Neo4j comes from ``NEO4J_URI`` / ``NEO4J_USERNAME`` / ``NEO4J_PASSWORD``.
Scenarios (``handle_match``, ``handle_sync`` on the orbital-logistics pack, cold and warm)
and statistics (nearest-rank, order-statistic confidence intervals) are described in the receipt.

Exit codes: 0 measured or limits held; 1 a limit breached; 2 setup/measurement error, no receipt.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

RECEIPT_SCHEMA = "l9.ceg.release-benchmark/v1"
THRESHOLDS_SCHEMA = "l9.ceg.release-benchmark-thresholds/v1"
CONTRACT_ID = "CEG-EVAL-BENCHMARKS-v1"
GENERATOR_VERSION = "release-benchmark-dataset/v1"

DOMAIN_ID = "orbital-logistics"
DIRECTION = "window_to_depot"
PACK_ROOT = REPO_ROOT / "tests" / "fixtures" / "domains"
SYNC_ENTITY = "orbital-depots"

PERCENTILES: tuple[tuple[str, float], ...] = (("p50", 0.50), ("p95", 0.95), ("p99", 0.99))
PATHS = ("cold", "warm")
MATCH_TOP_N_MAX = 1000  # handle_match clamps top_n to this (engine/handlers.py)
LEASE_CREATE = "CREATE (:ReleaseBenchmarkLease {key: 'lease', run_id: $run_id})"
LEASE_RELEASE = "MATCH (l:ReleaseBenchmarkLease {run_id: $run_id}) DELETE l"
# Cold p95 needs n >= 72 for a 95% upper bound; warm p99 needs n >= 368.
SIZE_DEFAULTS = {
    "candidates": 200,
    "top-n": 25,
    "sync-batch-size": 1000,
    "match-warmup": 20,
    "match-samples": 400,
    "match-cold-samples": 80,
    "sync-warmup": 3,
    "sync-samples": 80,
    "sync-cold-samples": 80,
}

EXIT_OK, EXIT_BREACH, EXIT_SETUP = 0, 1, 2


class SetupError(Exception):
    """The benchmark could not be set up or measured as declared; no receipt is written."""


class ThresholdError(SetupError):
    """The thresholds file is unreadable, malformed, or names a statistic the receipt lacks."""


def nearest_rank(ordered: Sequence[float], q: float) -> float:
    """Nearest-rank q-quantile of ascending ``ordered`` (rank ceil(q*n), 1-indexed)."""
    if not ordered:
        raise ValueError("nearest_rank of an empty sample")
    if not 0.0 < q <= 1.0:
        raise ValueError(f"quantile {q} outside (0, 1]")
    rank = max(1, math.ceil(q * len(ordered)))
    return float(ordered[rank - 1])


def binomial_cdf(k: int, n: int, q: float) -> float:
    """P(B <= k) for B ~ Binomial(n, q), summed in log space so large n does not overflow."""
    if k < 0 or k >= n:
        return 0.0 if k < 0 else 1.0
    log_q, log_1q = math.log(q), math.log1p(-q)
    log_n = math.lgamma(n + 1)
    terms = (log_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_q + (n - i) * log_1q for i in range(k + 1))
    return min(math.fsum(math.exp(t) for t in terms), 1.0)


def quantile_ci(ordered: Sequence[float], q: float, level: float) -> dict[str, Any]:
    """Distribution-free confidence interval for the q-quantile (order-statistic / binomial method).

    lower rank l = the largest r with P(B <= r - 1) <= alpha/2;
    upper rank u = the smallest r with P(B <= r - 1) >= 1 - alpha/2.
    Either bound is null, with its reason, when no rank in 1..n satisfies it.
    """
    if not 0.0 < level < 1.0:
        raise ValueError(f"confidence level {level} outside (0, 1)")
    if not 0.0 < q < 1.0:
        raise ValueError(f"quantile {q} outside (0, 1)")
    n = len(ordered)
    alpha = 1.0 - level
    cdf = [binomial_cdf(r - 1, n, q) for r in range(1, n + 1)]  # P(B <= r - 1) for each rank r
    lower_rank = max((r for r in range(1, n + 1) if cdf[r - 1] <= alpha / 2), default=None)
    upper_rank = min((r for r in range(1, n + 1) if cdf[r - 1] >= 1 - alpha / 2), default=None)
    achieved = None
    if lower_rank is not None and upper_rank is not None:
        achieved = round(binomial_cdf(upper_rank - 1, n, q) - binomial_cdf(lower_rank - 1, n, q), 6)
    return {
        "level": level,
        "lower": None if lower_rank is None else float(ordered[lower_rank - 1]),
        "upper": None if upper_rank is None else float(ordered[upper_rank - 1]),
        "lower_rank": lower_rank,
        "upper_rank": upper_rank,
        "achieved_level": achieved,
        "insufficient": [
            f"{side}: too few samples for a {side} bound at this level"
            for side, rank in (("lower", lower_rank), ("upper", upper_rank))
            if rank is None
        ],
    }


def summarize(values: Sequence[float], level: float) -> dict[str, Any]:
    """n, min, max, mean and nearest-rank p50/p95/p99 with their confidence intervals."""
    if not values:
        raise SetupError("a measured path produced no samples")
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    summary: dict[str, Any] = {"n": n, "min": ordered[0], "max": ordered[-1], "mean": math.fsum(ordered) / n}
    for name, q in PERCENTILES:
        summary[name] = nearest_rank(ordered, q)
    summary["ci"] = {name: quantile_ci(ordered, q, level) for name, q in PERCENTILES}
    return summary


def depot_rows(prefix: str, count: int) -> list[dict[str, Any]]:
    """Deterministic OrbitalDepot rows, every one passing the pack's gates (hazmat, ports >= 2)."""
    return [
        {
            "depot_id": f"{prefix}-{i:06d}",
            "accepts_hazmat": True,
            "docking_ports": 2 + i % 6,
            "reliability": round(0.5 + (i % 50) / 100, 2),
            "lat": round(34.0 + (i % 100) * 0.001, 6),
            "lon": round(-118.0 + (i % 100) * 0.001, 6),
        }
        for i in range(count)
    ]


def pack_digest(pack_dir: Path) -> str:
    """sha256 over the pack's files (relative path + bytes), in sorted order."""
    if not pack_dir.is_dir():
        raise SetupError(f"domain pack not found: {pack_dir}")
    digest = hashlib.sha256()
    for path in sorted(p for p in pack_dir.rglob("*") if p.is_file()):
        digest.update(path.relative_to(pack_dir).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def build_dataset(candidates: int, sync_batch_size: int, pack_dir: Path = PACK_ROOT / DOMAIN_ID) -> dict[str, Any]:
    """The controlled dataset: rows for both scenarios and its content revision."""
    match_rows = depot_rows("relbench-match", candidates)
    sync_rows = depot_rows("relbench-sync", sync_batch_size)
    pack_sha = pack_digest(pack_dir)
    content = {"generator": GENERATOR_VERSION, "pack_sha256": pack_sha, "match": match_rows, "sync": sync_rows}
    revision = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    meta: dict[str, Any] = {"generator": GENERATOR_VERSION, "domain_pack": DOMAIN_ID, "domain_pack_sha256": pack_sha}
    meta |= {"match_candidates": candidates, "sync_batch_size": sync_batch_size, "revision": revision}
    return {"match_rows": match_rows, "sync_rows": sync_rows, "meta": meta}


def _cpu_model() -> str | None:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key.strip() in {"model name", "Hardware", "Processor"} and value.strip():
                return value.strip()
    return platform.processor() or None


def _memory_bytes() -> int | None:
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, OSError, ValueError):
        return None


def collect_hardware() -> dict[str, Any]:
    """CPU model, logical cores, physical memory and platform; fails closed on any unknown."""
    hardware = {
        "cpu_model": _cpu_model(),
        "logical_cores": os.cpu_count(),
        "memory_bytes": _memory_bytes(),
        "machine": platform.machine() or None,
        "os": platform.platform(),
    }
    missing = sorted(k for k, v in hardware.items() if v is None)
    if missing:
        raise SetupError(f"hardware could not be determined: {', '.join(missing)}")
    return hardware


def engine_revision(repo: Path = REPO_ROOT) -> dict[str, Any]:
    """The engine commit and whether the tree differs from it."""

    def git(*argv: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *argv], check=True, capture_output=True, text=True).stdout

    try:
        commit = git("rev-parse", "HEAD").strip()
        status = git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SetupError(f"engine commit could not be determined: {exc}") from exc
    if not commit:
        raise SetupError("engine commit could not be determined: empty rev-parse")
    return {"commit": commit, "dirty": bool(status.strip())}


def ci_context(environ: dict[str, str] | None = None) -> dict[str, Any] | None:
    """The CI run this receipt came from, when run under GitHub Actions."""
    env = os.environ if environ is None else environ
    if not env.get("GITHUB_RUN_ID"):
        return None
    keys = ("repository", "workflow", "run_id", "run_attempt", "sha")
    return {"provider": "github-actions", **{key: env.get(f"GITHUB_{key.upper()}") for key in keys}}


def neo4j_settings(environ: dict[str, str] | None = None) -> dict[str, str]:
    """NEO4J_URI and NEO4J_PASSWORD are required; NEO4J_USERNAME defaults to neo4j."""
    env = os.environ if environ is None else environ
    missing = [name for name in ("NEO4J_URI", "NEO4J_PASSWORD") if not env.get(name)]
    if missing:
        raise SetupError(f"required environment variable(s) unset: {', '.join(missing)}")
    username = env.get("NEO4J_USERNAME") or "neo4j"
    return {"uri": env["NEO4J_URI"], "username": username, "password": env["NEO4J_PASSWORD"]}


def load_thresholds(path: Path) -> dict[str, Any]:
    """Read and validate ``{"schema", "signed_by", "limits": [{scenario, path, metric, max|min}]}``.

    ``metric`` is dotted into the path's summaries, e.g. ``latency_ms.p95``.
    """
    try:
        raw = path.read_bytes()
        doc = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise ThresholdError(f"thresholds file unreadable: {path}: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("schema") != THRESHOLDS_SCHEMA:
        raise ThresholdError(f"thresholds file must be an object with schema {THRESHOLDS_SCHEMA!r}")
    if not isinstance(doc.get("signed_by"), str) or not doc["signed_by"].strip():
        raise ThresholdError("thresholds file must name its signing owner in 'signed_by'")
    limits = doc.get("limits")
    if not isinstance(limits, list) or not limits:
        raise ThresholdError("thresholds file must declare a non-empty 'limits' list")
    for index, limit in enumerate(limits):
        _validate_limit(f"limits[{index}]", limit)
    sha256 = hashlib.sha256(raw).hexdigest()
    return {"path": str(path), "sha256": sha256, "signed_by": doc["signed_by"], "limits": limits}


def _validate_limit(where: str, limit: Any) -> None:
    if not isinstance(limit, dict):
        raise ThresholdError(f"{where} is not an object")
    for key in ("scenario", "path", "metric"):
        if not isinstance(limit.get(key), str) or not limit[key]:
            raise ThresholdError(f"{where}.{key} must be a non-empty string")
    if limit["path"] not in PATHS:
        raise ThresholdError(f"{where}.path must be one of {PATHS}")
    bounds = [b for b in ("max", "min") if b in limit]
    if not bounds:
        raise ThresholdError(f"{where} declares neither 'max' nor 'min'")
    for bound in bounds:
        value = limit[bound]
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise ThresholdError(f"{where}.{bound} must be a finite number")


def _metric_value(scenarios: dict[str, Any], limit: dict[str, Any]) -> float:
    node: Any = scenarios.get(limit["scenario"])
    if node is None:
        raise ThresholdError(f"limit names unknown scenario {limit['scenario']!r}")
    node = node.get("paths", {}).get(limit["path"])
    if node is None:
        raise ThresholdError(f"scenario {limit['scenario']!r} has no path {limit['path']!r}")
    for part in limit["metric"].split("."):
        if not isinstance(node, dict) or part not in node:
            raise ThresholdError(
                f"limit names unknown metric {limit['metric']!r} on {limit['scenario']}/{limit['path']}"
            )
        node = node[part]
    if isinstance(node, bool) or not isinstance(node, int | float):
        raise ThresholdError(f"metric {limit['metric']!r} on {limit['scenario']}/{limit['path']} is not a number")
    return float(node)


def evaluate_thresholds(scenarios: dict[str, Any], limits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every breached bound. A limit the receipt cannot resolve raises ThresholdError (fail closed)."""
    breaches: list[dict[str, Any]] = []
    for limit in limits:
        observed = _metric_value(scenarios, limit)
        for bound, breached in (("max", lambda o, b: o > b), ("min", lambda o, b: o < b)):
            if bound in limit and breached(observed, float(limit[bound])):
                where = {key: limit[key] for key in ("scenario", "path", "metric")}
                breaches.append({**where, "bound": bound, "limit": float(limit[bound]), "observed": observed})
    return breaches


def build_receipt(
    measurement: dict[str, Any],
    thresholds: dict[str, Any] | None,
    breaches: list[dict[str, Any]],
    generated_at: str,
) -> dict[str, Any]:
    """The JSON receipt. ``thresholds`` is null and ``mode`` is measure unless a thresholds file was given."""
    if thresholds is None:
        mode, verdict = "measure", "measured"
    else:
        mode, verdict = "enforce", "breach" if breaches else "pass"
    return {
        "schema": RECEIPT_SCHEMA,
        "contract_id": CONTRACT_ID,
        "generated_at": generated_at,
        "mode": mode,
        "thresholds": thresholds,
        "verdict": verdict,
        "breaches": breaches,
        "environment": measurement["environment"],
        "dataset": measurement["dataset"],
        "method": measurement["method"],
        "scenarios": measurement["scenarios"],
        "ci": ci_context(),
    }


async def _clock_ms(call: Callable[[], Awaitable[Any]]) -> tuple[float, Any]:
    start = time.perf_counter_ns()
    result = await call()
    return (time.perf_counter_ns() - start) / 1e6, result


async def _probe_neo4j(driver: Any, uri: str, run_id: str) -> dict[str, Any]:
    """Neo4j version, edition and resources; then the lease on an empty per-domain database."""
    components = await driver.execute_query(
        "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition", database="system"
    )
    kernel = next((c for c in components if c.get("name") == "Neo4j Kernel"), None)
    if kernel is None or not kernel.get("versions"):
        raise SetupError(f"Neo4j version could not be determined: {components!r}")
    info = {"version": kernel["versions"][0], "edition": kernel.get("edition"), "uri_scheme": uri.split("://", 1)[0]}
    if info["edition"] != "enterprise":
        raise SetupError(f"Neo4j edition {info['edition']!r}: the engine's per-domain database needs enterprise")
    jmx = await driver.execute_query(
        "CALL dbms.queryJmx('java.lang:type=OperatingSystem') YIELD attributes "
        "RETURN attributes.AvailableProcessors.value AS cpus, attributes.TotalMemorySize.value AS memory",
        database="system",
    )
    settings = await driver.execute_query(
        "SHOW SETTINGS YIELD name, value WHERE name STARTS WITH 'server.memory.' RETURN name, value", database="system"
    )
    info["server"] = {
        "available_processors": jmx[0]["cpus"] if jmx else None,
        "memory_bytes": jmx[0]["memory"] if jmx else None,  # the JVM's view: a container limit, not the host's
        "memory_settings": {row["name"]: row["value"] for row in settings},
    }
    if info["server"]["available_processors"] is None or info["server"]["memory_bytes"] is None:
        raise SetupError(f"Neo4j server resources could not be determined: {jmx!r}")
    await _acquire_lease(driver, run_id)
    return info


async def _acquire_lease(driver: Any, run_id: str) -> None:
    """One run at a time: a uniquely constrained lease node, taken before the empty check, released at teardown."""
    await driver.execute_query(f"CREATE DATABASE `{DOMAIN_ID}` IF NOT EXISTS WAIT", database="system")
    await driver.execute_query(
        "CREATE CONSTRAINT relbench_lease IF NOT EXISTS FOR (l:ReleaseBenchmarkLease) REQUIRE l.key IS UNIQUE",
        database=DOMAIN_ID,
    )
    release = {"parameters": {"run_id": run_id}, "database": DOMAIN_ID}
    try:
        await driver.execute_query(LEASE_CREATE, **release)
    except Exception as exc:  # the server may have committed our lease before the client failed: drop only ours
        with contextlib.suppress(Exception):
            await driver.execute_query(LEASE_RELEASE, **release)
        msg = f"another run holds the benchmark lease in {DOMAIN_ID!r} (a killed run leaves it; delete it by hand)"
        raise SetupError(msg) from exc
    try:  # the lease is ours from here: a failed check releases it before refusing
        rows = await driver.execute_query(
            "MATCH (n) WHERE NOT n:ReleaseBenchmarkLease RETURN count(n) AS n", database=DOMAIN_ID
        )
    except BaseException:
        await driver.execute_query(LEASE_RELEASE, **release)
        raise
    if rows[0]["n"] != 0:
        await driver.execute_query(LEASE_RELEASE, **release)
        raise SetupError(f"database {DOMAIN_ID!r} holds {rows[0]['n']} nodes; the controlled dataset needs it empty")


async def _measure_live(args: argparse.Namespace, dataset: dict[str, Any]) -> dict[str, Any]:
    from engine.config.loader import DomainPackLoader
    from engine.graph.driver import GraphDriver
    from engine.handlers import handle_match, handle_sync, init_dependencies
    from engine.state import get_state

    settings = neo4j_settings()
    driver = GraphDriver(uri=settings["uri"], username=settings["username"], password=settings["password"])
    try:
        await driver.connect()
    except Exception as exc:
        raise SetupError(f"Neo4j unreachable: {type(exc).__name__}: {exc}") from exc

    owned, run_id = False, uuid.uuid4().hex

    async def delete(prefix: str) -> None:  # bound before setup so teardown can always call it
        cypher = "MATCH (d:OrbitalDepot) WHERE d.depot_id STARTS WITH $prefix DETACH DELETE d"
        await driver.execute_query(cypher, parameters={"prefix": prefix}, database=DOMAIN_ID)

    try:
        neo4j_info = await _probe_neo4j(driver, settings["uri"], run_id)
        owned = True  # the lease is held and the database was empty: relbench- nodes are this run's

        loader = DomainPackLoader(config_path=str(PACK_ROOT))

        def wire() -> None:
            get_state().reset()
            init_dependencies(driver, loader)

        wire()

        async def count(prefix: str) -> int:
            rows = await driver.execute_query(
                "MATCH (d:OrbitalDepot) WHERE d.depot_id STARTS WITH $prefix RETURN count(d) AS n",
                parameters={"prefix": prefix},
                database=DOMAIN_ID,
            )
            return int(rows[0]["n"])

        # ── sync_unwind_merge ──
        sync_rows = dataset["sync_rows"]

        async def sync_once(rows: list[dict[str, Any]] = sync_rows) -> float:
            elapsed, result = await _clock_ms(
                lambda: handle_sync(DOMAIN_ID, {"entity_type": SYNC_ENTITY, "batch": rows})
            )
            if result.get("status") != "success":
                raise SetupError(f"handle_sync did not succeed: {result!r}")
            return elapsed

        sync_cold: list[float] = []
        for _ in range(args.sync_cold_samples):
            await delete("relbench-sync-")
            sync_cold.append(await sync_once())
        for _ in range(args.sync_warmup):
            await sync_once()
        sync_warm = [await sync_once() for _ in range(args.sync_samples)]
        landed = await count("relbench-sync-")
        if landed != len(sync_rows):
            raise SetupError(f"sync landed {landed} of {len(sync_rows)} rows")
        await delete("relbench-sync-")

        # ── match_declared ──
        await sync_once(dataset["match_rows"])
        seeded = await count("relbench-match-")
        if seeded != len(dataset["match_rows"]):
            raise SetupError(f"match seed landed {seeded} of {len(dataset['match_rows'])} rows")
        match_payload = {"query": {"min_ports": 2}, "match_direction": DIRECTION, "top_n": args.top_n}

        async def match_once() -> float:
            elapsed, result = await _clock_ms(lambda: handle_match(DOMAIN_ID, match_payload))
            if (got := len(result.get("candidates", []))) != args.top_n:
                raise SetupError(f"handle_match returned {got} candidates, not a full page of {args.top_n}")
            return elapsed

        match_cold: list[float] = []
        for _ in range(args.match_cold_samples):
            wire()
            await driver.execute_query("CALL db.clearQueryCaches()", database=DOMAIN_ID)
            match_cold.append(await match_once())
        for _ in range(args.match_warmup):
            await match_once()
        match_warm = [await match_once() for _ in range(args.match_samples)]
    finally:
        try:
            if owned:  # only this run's nodes, then its lease, even when the delete fails
                try:
                    await delete("relbench-")
                finally:
                    await driver.execute_query(LEASE_RELEASE, parameters={"run_id": run_id}, database=DOMAIN_ID)
        finally:
            get_state().reset()
            await driver.close()

    level, batch = args.confidence, len(sync_rows)
    return {
        "environment": {
            "client_hardware": collect_hardware(),  # the runner; Neo4j's own resources are under neo4j.server
            "python": {"version": platform.python_version(), "implementation": platform.python_implementation()},
            "neo4j": neo4j_info,
            "engine": engine_revision(),
        },
        "dataset": dataset["meta"],
        "method": _method(args),
        "scenarios": {
            "match_declared": {
                "action": "engine.handlers.handle_match",
                "payload": match_payload,
                "paths": {
                    "cold": _path(0, match_cold, level, "EngineState reset + db.clearQueryCaches() before each sample"),
                    "warm": _path(args.match_warmup, match_warm, level, "after an untimed warm-up"),
                },
            },
            "sync_unwind_merge": {
                "action": "engine.handlers.handle_sync",
                "entity_type": SYNC_ENTITY,
                "batch_size": batch,
                "paths": {
                    "cold": _path(0, sync_cold, level, "batch nodes deleted (untimed) first: every row creates", batch),
                    "warm": _path(args.sync_warmup, sync_warm, level, "batch nodes exist: every row merges", batch),
                },
            },
        },
    }


def _path(
    warmup: int, latencies: list[float], level: float, preparation: str, batch: int | None = None
) -> dict[str, Any]:
    """One measured path; with ``batch``, also entities per second per sample."""
    entry: dict[str, Any] = {"warmup": warmup, "samples": len(latencies), "preparation": preparation}
    entry["latency_ms"] = summarize(latencies, level)
    if batch is not None:
        entry["throughput_eps"] = summarize([batch / (ms / 1000.0) for ms in latencies if ms > 0], level)
    return entry


def _method(args: argparse.Namespace) -> dict[str, Any]:
    ci = "distribution-free order-statistic interval (binomial): P(l <= B <= u-1) >= level, B ~ Binomial(n, q)"
    return {
        "clock": "time.perf_counter_ns, wall time around one awaited handler call",
        "percentile": "nearest-rank (rank ceil(q*n)); a CI bound too few samples support is null, with its reason",
        "confidence": {"method": ci, "level": args.confidence},
        "throughput": "batch_size / sample seconds, per sample",
    }


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    parser.add_argument("--output", type=Path, required=True, help="where to write the JSON receipt")
    parser.add_argument("--thresholds", type=Path, help="owner-signed limits; without it the run only measures")
    for flag, default in SIZE_DEFAULTS.items():
        parser.add_argument(f"--{flag}", type=_positive_int, default=default)
    parser.add_argument("--confidence", type=float, default=0.95)
    args = parser.parse_args(argv)
    if args.top_n > args.candidates:
        parser.error("--top-n cannot exceed --candidates: a full page is how a sample proves it did the work")
    if not 0.0 < args.confidence < 1.0:
        parser.error(f"--confidence must be in (0, 1), got {args.confidence}")
    if args.top_n > MATCH_TOP_N_MAX:
        parser.error(f"--top-n cannot exceed {MATCH_TOP_N_MAX}: handle_match clamps the page to it")
    return args


Measure = Callable[[argparse.Namespace, dict[str, Any]], Coroutine[Any, Any, dict[str, Any]]]


def _confined(path: Path, flag: str) -> Path:
    """``path`` resolved under the working directory; anything resolving outside it fails closed."""
    base = Path.cwd().resolve()
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise SetupError(f"{flag} {path} resolves outside the working directory {base}")
    return resolved


def main(argv: Sequence[str] | None = None, measure: Measure | None = None) -> int:
    args = parse_args(argv)
    try:
        output = _confined(args.output, "--output")
        thresholds = load_thresholds(_confined(args.thresholds, "--thresholds")) if args.thresholds else None
        dataset = build_dataset(args.candidates, args.sync_batch_size)
        measurement = asyncio.run((measure or _measure_live)(args, dataset))
        breaches = evaluate_thresholds(measurement["scenarios"], thresholds["limits"]) if thresholds else []
    except SetupError as exc:
        sys.stderr.write(f"release_benchmark: setup error: {exc}\n")
        return EXIT_SETUP
    except Exception as exc:  # any other failure while measuring is a setup error, never a breach (exit 1)
        sys.stderr.write(f"release_benchmark: measurement failed: {type(exc).__name__}: {exc}\n")
        return EXIT_SETUP

    receipt = build_receipt(measurement, thresholds, breaches, dt.datetime.now(dt.UTC).isoformat())
    partial: Path | None = None
    try:  # exclusive mkstemp file (0600: owner-only), renamed whole; a failed write leaves no receipt, exits 2
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=output.parent, prefix=f".{output.name}.", suffix=".partial")
        partial = Path(name)
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        partial.replace(output)
    except OSError as exc:
        with contextlib.suppress(OSError):
            if partial is not None:
                partial.unlink(missing_ok=True)
        sys.stderr.write(f"release_benchmark: setup error: receipt not written: {exc}\n")
        return EXIT_SETUP
    sys.stdout.write(
        json.dumps({"receipt": str(output), "mode": receipt["mode"], "verdict": receipt["verdict"]}) + "\n"
    )
    for breach in breaches:
        sys.stderr.write(
            f"release_benchmark: breach {breach['scenario']}/{breach['path']} {breach['metric']} "
            f"{breach['observed']:.3f} violates {breach['bound']} {breach['limit']:.3f}\n"
        )
    return EXIT_BREACH if breaches else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
