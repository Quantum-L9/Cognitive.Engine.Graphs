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
docs/contracts/eval/benchmarks.yaml).

It measures and records. It sets no thresholds: the owner signs those after the
first measured run. Without ``--thresholds`` the receipt carries
``"thresholds": null`` and ``"mode": "measure"`` and the run never fails on a
measured value. With ``--thresholds <file>`` every declared limit is enforced
and a breach exits 1.

What is measured, against a Neo4j given by the environment (``NEO4J_URI``,
``NEO4J_USERNAME``, ``NEO4J_PASSWORD``):

* ``match_declared`` — ``engine.handlers.handle_match`` on the synthetic
  orbital-logistics pack, over a graph written by ``handle_sync`` (the engine's
  own path: validation, gate/scoring compilation, the emitted Cypher, result
  shaping). Cold samples each follow an EngineState reset and
  ``db.clearQueryCaches()``; warm samples follow an untimed warm-up.
* ``sync_unwind_merge`` — ``engine.handlers.handle_sync`` of one batch of
  depots. Cold samples create every node (the batch's nodes are deleted,
  untimed, before each sample); warm samples MERGE onto nodes that already
  exist after an untimed warm-up. Throughput is entities per second per sample.

Statistics: percentiles are nearest-rank. Each percentile carries a
distribution-free confidence interval from order statistics (the binomial
method): ranks l < u are chosen so that P(l <= B <= u - 1) >= level for
B ~ Binomial(n, q), which bounds the true q-quantile between the l-th and u-th
smallest samples. When n is too small for a bound to exist at the requested
level (p99 needs roughly n >= 370 at 95%), that bound is null and the reason is
recorded, never estimated.

The dataset is generated here, deterministically; its revision is the sha256 of
the generator version, the pack files and every generated row.

Fail closed: a missing environment variable, an unreachable or non-enterprise
Neo4j, a non-empty target database, a sync that does not land every row, a match
that does not return a full page, an unreadable or malformed thresholds file, or
a limit naming a statistic the receipt does not hold, exits 2 and writes no
receipt.

Exit codes: 0 measured (or every limit held), 1 a limit breached, 2 setup error.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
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
DEPOT_LABEL = "OrbitalDepot"

PERCENTILES: tuple[tuple[str, float], ...] = (("p50", 0.50), ("p95", 0.95), ("p99", 0.99))
PATHS = ("cold", "warm")

EXIT_OK = 0
EXIT_BREACH = 1
EXIT_SETUP = 2


class SetupError(Exception):
    """The benchmark could not be set up or measured as declared; no receipt is written."""


class ThresholdError(SetupError):
    """The thresholds file is unreadable, malformed, or names a statistic the receipt lacks."""


# ── Statistics ────────────────────────────────────────────────────────────────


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
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    log_q, log_1q = math.log(q), math.log1p(-q)
    log_n = math.lgamma(n + 1)
    total = 0.0
    for i in range(k + 1):
        total += math.exp(log_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_q + (n - i) * log_1q)
    return min(total, 1.0)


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
    cdf = [binomial_cdf(r - 1, n, q) for r in range(1, n + 1)]  # cdf[r-1] = P(B <= r-1)
    lower_rank = max((r for r in range(1, n + 1) if cdf[r - 1] <= alpha / 2), default=None)
    upper_rank = min((r for r in range(1, n + 1) if cdf[r - 1] >= 1 - alpha / 2), default=None)
    result: dict[str, Any] = {
        "level": level,
        "lower": None if lower_rank is None else float(ordered[lower_rank - 1]),
        "upper": None if upper_rank is None else float(ordered[upper_rank - 1]),
        "lower_rank": lower_rank,
        "upper_rank": upper_rank,
        "achieved_level": None,
        "insufficient": [],
    }
    if lower_rank is None:
        result["insufficient"].append("lower: too few samples for a lower bound at this level")
    if upper_rank is None:
        result["insufficient"].append("upper: too few samples for an upper bound at this level")
    if lower_rank is not None and upper_rank is not None:
        result["achieved_level"] = round(binomial_cdf(upper_rank - 1, n, q) - binomial_cdf(lower_rank - 1, n, q), 6)
    return result


def summarize(values: Sequence[float], level: float) -> dict[str, Any]:
    """n, min, max, mean and nearest-rank p50/p95/p99 with their confidence intervals."""
    if not values:
        raise SetupError("a measured path produced no samples")
    ordered = sorted(float(v) for v in values)
    summary: dict[str, Any] = {
        "n": len(ordered),
        "min": ordered[0],
        "max": ordered[-1],
        "mean": math.fsum(ordered) / len(ordered),
    }
    for name, q in PERCENTILES:
        summary[name] = nearest_rank(ordered, q)
    summary["ci"] = {name: quantile_ci(ordered, q, level) for name, q in PERCENTILES}
    return summary


# ── Dataset ───────────────────────────────────────────────────────────────────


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
    canonical = json.dumps(
        {"generator": GENERATOR_VERSION, "pack_sha256": pack_sha, "match": match_rows, "sync": sync_rows},
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "match_rows": match_rows,
        "sync_rows": sync_rows,
        "meta": {
            "generator": GENERATOR_VERSION,
            "domain_pack": DOMAIN_ID,
            "domain_pack_sha256": pack_sha,
            "match_candidates": candidates,
            "sync_batch_size": sync_batch_size,
            "revision": hashlib.sha256(canonical.encode()).hexdigest(),
        },
    }


# ── Environment ───────────────────────────────────────────────────────────────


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
    try:
        commit = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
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
    return {
        "provider": "github-actions",
        "repository": env.get("GITHUB_REPOSITORY"),
        "workflow": env.get("GITHUB_WORKFLOW"),
        "run_id": env.get("GITHUB_RUN_ID"),
        "run_attempt": env.get("GITHUB_RUN_ATTEMPT"),
        "sha": env.get("GITHUB_SHA"),
    }


def neo4j_settings(environ: dict[str, str] | None = None) -> dict[str, str]:
    """NEO4J_URI and NEO4J_PASSWORD are required; NEO4J_USERNAME defaults to neo4j."""
    env = os.environ if environ is None else environ
    missing = [name for name in ("NEO4J_URI", "NEO4J_PASSWORD") if not env.get(name)]
    if missing:
        raise SetupError(f"required environment variable(s) unset: {', '.join(missing)}")
    return {
        "uri": env["NEO4J_URI"],
        "username": env.get("NEO4J_USERNAME") or "neo4j",
        "password": env["NEO4J_PASSWORD"],
    }


# ── Thresholds ────────────────────────────────────────────────────────────────


def load_thresholds(path: Path) -> dict[str, Any]:
    """Read and validate a thresholds file. Shape:

    {"schema": "l9.ceg.release-benchmark-thresholds/v1",
     "signed_by": "<owner>",
     "limits": [{"scenario": "match_declared", "path": "warm", "metric": "latency_ms.p95", "max": 200.0}, ...]}

    Each limit names a scenario, a path (cold|warm), a dotted metric in that
    path's summaries, and at least one numeric bound (``max`` and/or ``min``).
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
        where = f"limits[{index}]"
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
    return {
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "signed_by": doc["signed_by"],
        "limits": limits,
    }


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
                breaches.append(
                    {
                        "scenario": limit["scenario"],
                        "path": limit["path"],
                        "metric": limit["metric"],
                        "bound": bound,
                        "limit": float(limit[bound]),
                        "observed": observed,
                    }
                )
    return breaches


# ── Receipt ───────────────────────────────────────────────────────────────────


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


# ── Measurement (live Neo4j) ──────────────────────────────────────────────────


async def _clock_ms(call: Callable[[], Awaitable[Any]]) -> tuple[float, Any]:
    start = time.perf_counter_ns()
    result = await call()
    return (time.perf_counter_ns() - start) / 1e6, result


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

    owned = False
    try:
        components = await driver.execute_query(
            "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition", database="system"
        )
        kernel = next((c for c in components if c.get("name") == "Neo4j Kernel"), None)
        if kernel is None or not kernel.get("versions"):
            raise SetupError(f"Neo4j version could not be determined: {components!r}")
        neo4j_info = {
            "version": kernel["versions"][0],
            "edition": kernel.get("edition"),
            "uri_scheme": settings["uri"].split("://", 1)[0],
        }
        if neo4j_info["edition"] != "enterprise":
            raise SetupError(
                f"Neo4j edition {neo4j_info['edition']!r}: the engine routes to a per-domain database, which needs enterprise"
            )
        await driver.execute_query(f"CREATE DATABASE `{DOMAIN_ID}` IF NOT EXISTS WAIT", database="system")

        existing = await driver.execute_query("MATCH (n) RETURN count(n) AS n", database=DOMAIN_ID)
        if existing[0]["n"] != 0:
            raise SetupError(
                f"database {DOMAIN_ID!r} holds {existing[0]['n']} nodes; the controlled dataset needs it empty"
            )
        owned = True

        loader = DomainPackLoader(config_path=str(PACK_ROOT))

        def wire() -> None:
            get_state().reset()
            init_dependencies(driver, loader)

        wire()

        async def count(prefix: str) -> int:
            rows = await driver.execute_query(
                f"MATCH (d:{DEPOT_LABEL}) WHERE d.depot_id STARTS WITH $prefix RETURN count(d) AS n",
                parameters={"prefix": prefix},
                database=DOMAIN_ID,
            )
            return int(rows[0]["n"])

        async def delete(prefix: str) -> None:
            await driver.execute_query(
                f"MATCH (d:{DEPOT_LABEL}) WHERE d.depot_id STARTS WITH $prefix DETACH DELETE d",
                parameters={"prefix": prefix},
                database=DOMAIN_ID,
            )

        # ── sync_unwind_merge ──
        sync_rows = dataset["sync_rows"]
        sync_payload = {"entity_type": SYNC_ENTITY, "batch": sync_rows}

        async def sync_once() -> float:
            elapsed, result = await _clock_ms(lambda: handle_sync(DOMAIN_ID, sync_payload))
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
        seed = await handle_sync(DOMAIN_ID, {"entity_type": SYNC_ENTITY, "batch": dataset["match_rows"]})
        if seed.get("status") != "success":
            raise SetupError(f"match seed handle_sync did not succeed: {seed!r}")
        seeded = await count("relbench-match-")
        if seeded != len(dataset["match_rows"]):
            raise SetupError(f"match seed landed {seeded} of {len(dataset['match_rows'])} rows")
        match_payload = {"query": {"min_ports": 2}, "match_direction": DIRECTION, "top_n": args.top_n}

        async def match_once() -> float:
            elapsed, result = await _clock_ms(lambda: handle_match(DOMAIN_ID, match_payload))
            if len(result.get("candidates", [])) != args.top_n:
                raise SetupError(
                    f"handle_match returned {len(result.get('candidates', []))} candidates, expected a full page of {args.top_n}"
                )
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
            if owned:
                await driver.execute_query("MATCH (n) DETACH DELETE n", database=DOMAIN_ID)
        finally:
            get_state().reset()
            await driver.close()

    level = args.confidence
    batch = len(sync_rows)

    def throughput(latencies: list[float]) -> list[float]:
        return [batch / (ms / 1000.0) for ms in latencies if ms > 0]

    return {
        "environment": {
            "hardware": collect_hardware(),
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
                    "cold": {
                        "warmup": 0,
                        "samples": args.match_cold_samples,
                        "preparation": "EngineState reset + db.clearQueryCaches() before each sample",
                        "latency_ms": summarize(match_cold, level),
                    },
                    "warm": {
                        "warmup": args.match_warmup,
                        "samples": args.match_samples,
                        "latency_ms": summarize(match_warm, level),
                    },
                },
            },
            "sync_unwind_merge": {
                "action": "engine.handlers.handle_sync",
                "entity_type": SYNC_ENTITY,
                "batch_size": batch,
                "paths": {
                    "cold": {
                        "warmup": 0,
                        "samples": args.sync_cold_samples,
                        "preparation": "the batch's nodes deleted (untimed) before each sample: every row is a create",
                        "latency_ms": summarize(sync_cold, level),
                        "throughput_eps": summarize(throughput(sync_cold), level),
                    },
                    "warm": {
                        "warmup": args.sync_warmup,
                        "samples": args.sync_samples,
                        "preparation": "the batch's nodes already exist: every row merges onto an existing node",
                        "latency_ms": summarize(sync_warm, level),
                        "throughput_eps": summarize(throughput(sync_warm), level),
                    },
                },
            },
        },
    }


def _method(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "clock": "time.perf_counter_ns, wall time around one awaited handler call",
        "percentile": "nearest-rank (rank ceil(q*n))",
        "confidence": {
            "method": "distribution-free order-statistic interval (binomial): P(l <= B <= u-1) >= level, B ~ Binomial(n, q)",
            "level": args.confidence,
        },
        "throughput": "batch_size / sample seconds, per sample",
    }


# ── CLI ───────────────────────────────────────────────────────────────────────


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def _level(text: str) -> float:
    value = float(text)
    if not 0.0 < value < 1.0:
        raise argparse.ArgumentTypeError(f"must be in (0, 1), got {value}")
    return value


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    parser.add_argument("--output", type=Path, required=True, help="where to write the JSON receipt")
    parser.add_argument("--thresholds", type=Path, help="owner-signed limits; without it the run only measures")
    parser.add_argument("--candidates", type=_positive_int, default=200)
    parser.add_argument("--top-n", type=_positive_int, default=25)
    parser.add_argument("--sync-batch-size", type=_positive_int, default=1000)
    parser.add_argument("--match-warmup", type=_positive_int, default=20)
    parser.add_argument("--match-samples", type=_positive_int, default=400)
    parser.add_argument("--match-cold-samples", type=_positive_int, default=80)
    parser.add_argument("--sync-warmup", type=_positive_int, default=3)
    parser.add_argument("--sync-samples", type=_positive_int, default=80)
    parser.add_argument("--sync-cold-samples", type=_positive_int, default=80)
    parser.add_argument("--confidence", type=_level, default=0.95)
    args = parser.parse_args(argv)
    if args.top_n > args.candidates:
        parser.error("--top-n cannot exceed --candidates: a full page is how a sample proves it did the work")
    return args


Measure = Callable[[argparse.Namespace, dict[str, Any]], Coroutine[Any, Any, dict[str, Any]]]


def main(argv: Sequence[str] | None = None, measure: Measure | None = None) -> int:
    args = parse_args(argv)
    try:
        thresholds = load_thresholds(args.thresholds) if args.thresholds is not None else None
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
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    sys.stdout.write(
        json.dumps({"receipt": str(args.output), "mode": receipt["mode"], "verdict": receipt["verdict"]}) + "\n"
    )
    for breach in breaches:
        sys.stderr.write(
            f"release_benchmark: breach {breach['scenario']}/{breach['path']} {breach['metric']} "
            f"{breach['observed']:.3f} violates {breach['bound']} {breach['limit']:.3f}\n"
        )
    return EXIT_BREACH if breaches else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
