#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [evaluation, release, quality, neo4j]
owner: engine-team
status: active
--- /L9_META ---

Release evaluation runner (CEG #440, Phase A of docs/contracts/eval/eval-pipeline.yaml).

Seeds a versioned, non-sensitive dataset into Neo4j, runs the admin ``evaluate``
subaction through the engine handler path (``engine.handlers.handle_admin``)
once per K, and writes a JSON receipt.

Modes:

* measure (default): ``thresholds`` is null and metric values never fail the run.
* enforce (``--thresholds <file>``): the file's minimum metrics, bound to the
  dataset revision, are compared and any breach exits 1. The tool validates the
  file's shape only; its authority comes from owner review of the file in the
  repository (owner sign-off after a measured run). It never invents thresholds.

Fail-closed (exit 2, explicit reason): a missing or tampered dataset, an unset
NEO4J_TEST_URI, a seed failure, a handler error, or a case the handler skipped
or could not evaluate. Seeding writes into the database named after the
dataset's domain id (Neo4j Enterprise) and refuses one holding other nodes
unless --reset is passed. Runs are not serialised: one database per run.

Exit codes: 0 measured / thresholds met, 1 threshold breach, 2 failed closed.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.path_policy import (
    PathPolicyError,
    resolve_root,
    resolve_under_root,
)

RECEIPT_SCHEMA = "l9.ceg.release_eval.receipt/v1"
DATASET_SCHEMA = "l9.ceg.eval.dataset/v1"
REVISION_SCHEMA = "l9.ceg.eval.dataset_revision/v1"
THRESHOLDS_SCHEMA = "l9.ceg.eval.thresholds/v1"
DIGEST_METHOD = "sha256 over canonical JSON (sort_keys, separators=(',', ':'), ensure_ascii)"
METRICS = ("precision_at_k", "recall_at_k", "f1_at_k", "ndcg_at_k")
DEFAULT_DATASET = "tests/fixtures/eval/orbital-logistics/dataset.json"
REVISION_FILENAME = "REVISION.json"
HANDLER_PATH = "engine.handlers.handle_admin(subaction=evaluate)"

EXIT_OK = 0
EXIT_BREACH = 1
EXIT_FAILED = 2


class EvalFailedError(Exception):
    """A fail-closed condition: the run cannot produce trustworthy metrics."""

    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(f"{stage}: {reason}")
        self.stage = stage
        self.reason = reason


class Driver(Protocol):
    """The GraphDriver surface this runner uses."""

    async def connect(self) -> None:
        """Open the connection."""

    async def close(self) -> None:
        """Close the connection."""

    async def ensure_database(self, name: str) -> bool:
        """Create ``name`` if absent; False when this account cannot provision it."""

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> list[Any]:
        """Run ``cypher`` against ``database``."""


AdminHandler = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Dataset:
    path: Path
    document: dict[str, Any]
    content_sha256: str

    @property
    def domain_id(self) -> str:
        return str(self.document["domain_id"])

    @property
    def version(self) -> str:
        return str(self.document["version"])

    @property
    def revision(self) -> str:
        return f"{self.version}+sha256:{self.content_sha256}"

    @property
    def k_values(self) -> list[int]:
        return [int(k) for k in self.document["k_values"]]

    @property
    def cases(self) -> list[dict[str, Any]]:
        return list(self.document["cases"])

    @property
    def seed(self) -> dict[str, Any]:
        return dict(self.document["seed"])


def canonical_digest(document: Any) -> str:
    """The dataset revision digest: sha256 of the canonical JSON form."""
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read_json(path: Path, stage: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EvalFailedError(stage, f"{path} does not exist") from exc
    except (OSError, ValueError) as exc:  # ValueError: invalid JSON or invalid UTF-8
        raise EvalFailedError(stage, f"{path} is unreadable: {exc}") from exc


def load_dataset(path: Path) -> Dataset:
    """Load the dataset and verify it against its recorded revision digest."""
    document = _read_json(path, "dataset")
    if not isinstance(document, dict) or document.get("schema") != DATASET_SCHEMA:
        raise EvalFailedError("dataset", f"{path} is not a {DATASET_SCHEMA} document")
    for key in ("dataset_id", "version", "domain_id", "domains_root", "k_values", "seed", "cases"):
        if key not in document:
            raise EvalFailedError("dataset", f"{path} lacks required key {key!r}")
    k_values = document["k_values"]
    if not isinstance(k_values, list) or not k_values or not all(isinstance(k, int) and k > 0 for k in k_values):
        raise EvalFailedError("dataset", "k_values must be a non-empty list of positive integers")
    cases = document["cases"]
    if not isinstance(cases, list) or not cases:
        raise EvalFailedError("dataset", "cases must be a non-empty list")
    for index, case in enumerate(cases):
        if not isinstance(case, dict) or not case.get("expected_ids") or not case.get("match_direction"):
            raise EvalFailedError("dataset", f"case {index} needs match_direction and a non-empty expected_ids")
    seed = document["seed"] if isinstance(document["seed"], dict) else {}
    nodes, id_property = seed.get("nodes"), seed.get("id_property")
    if not seed.get("node_label") or not id_property or not isinstance(nodes, list) or not nodes:
        raise EvalFailedError("dataset", "seed needs node_label, id_property and a non-empty nodes list")
    if not all(isinstance(node, dict) and node.get(id_property) for node in nodes):
        raise EvalFailedError("dataset", f"every seed node needs a {id_property!r} value")

    digest = canonical_digest(document)
    revision_path = path.parent / REVISION_FILENAME
    recorded = _read_json(revision_path, "dataset")
    if not isinstance(recorded, dict) or recorded.get("schema") != REVISION_SCHEMA:
        raise EvalFailedError("dataset", f"{revision_path} is not a {REVISION_SCHEMA} document")
    if recorded.get("dataset") != path.name or recorded.get("version") != document["version"]:
        raise EvalFailedError("dataset", f"{revision_path} records a different dataset file or version")
    if recorded.get("content_sha256") != digest:
        raise EvalFailedError(
            "dataset",
            f"content digest {digest} does not match the recorded revision {recorded.get('content_sha256')}",
        )
    return Dataset(path=path, document=document, content_sha256=digest)


def load_thresholds(path: Path, dataset: Dataset) -> dict[str, Any]:
    """Load owner-signed minimum metrics; any malformation fails closed."""
    document = _read_json(path, "thresholds")
    if not isinstance(document, dict) or document.get("schema") != THRESHOLDS_SCHEMA:
        raise EvalFailedError("thresholds", f"{path} is not a {THRESHOLDS_SCHEMA} document")
    if document.get("dataset_revision") != dataset.revision:
        raise EvalFailedError(
            "thresholds",
            f"thresholds are bound to dataset revision {document.get('dataset_revision')!r}, "
            f"not the evaluated {dataset.revision!r}",
        )
    minimums = document.get("min")
    if not isinstance(minimums, dict) or not minimums:
        raise EvalFailedError("thresholds", "'min' must be a non-empty mapping of K to metric minimums")
    for k, metrics in minimums.items():
        _validate_threshold_k(k, metrics, dataset)
    return {
        "path": str(path),
        "content_sha256": canonical_digest(document),
        "approved_by": document.get("approved_by"),
        "min": {str(k): dict(v) for k, v in minimums.items()},
    }


def _validate_threshold_k(k: object, metrics: object, dataset: Dataset) -> None:
    if not str(k).isdigit() or str(int(k)) != str(k) or int(k) not in dataset.k_values:
        raise EvalFailedError("thresholds", f"K {k!r} is not one of the dataset k_values {dataset.k_values}")
    if not isinstance(metrics, dict) or not metrics:
        raise EvalFailedError("thresholds", f"K {k}: minimums must be a non-empty mapping")
    for name, value in metrics.items():
        _validate_threshold_metric(k, name, value)


def _validate_threshold_metric(k: object, name: object, value: object) -> None:
    if name not in METRICS:
        raise EvalFailedError("thresholds", f"K {k}: unknown metric {name!r}; expected one of {METRICS}")
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0.0 <= float(value) <= 1.0:
        raise EvalFailedError("thresholds", f"K {k}: {name} minimum must be a number in [0, 1]")


def find_breaches(metrics: dict[str, dict[str, Any]], thresholds: dict[str, Any]) -> list[dict[str, Any]]:
    breaches: list[dict[str, Any]] = []
    for k, minimums in sorted(thresholds["min"].items(), key=lambda item: int(item[0])):
        for name, minimum in sorted(minimums.items()):
            observed = metrics[k][name]
            if observed < float(minimum):
                breaches.append({"k": int(k), "metric": name, "observed": observed, "minimum": float(minimum)})
    return breaches


def engine_commit(root: Path = ROOT) -> tuple[str, bool]:
    """HEAD of the evaluated checkout and whether tracked files differ from it."""
    try:
        head = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise EvalFailedError("engine_commit", f"cannot resolve the engine commit: {exc}") from exc
    if not head:
        raise EvalFailedError("engine_commit", "git rev-parse HEAD returned nothing")
    return head, bool(status.strip())


async def neo4j_version(driver: Driver) -> dict[str, str]:
    try:
        rows = await driver.execute_query(
            "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition",
            parameters={},
            database="system",
        )
    except Exception as exc:
        raise EvalFailedError("neo4j", f"cannot read the Neo4j version: {exc}") from exc
    for row in rows or []:
        if row.get("name") == "Neo4j Kernel":
            versions = row.get("versions") or []
            return {"version": str(versions[0]) if versions else "unknown", "edition": str(row.get("edition"))}
    raise EvalFailedError("neo4j", "dbms.components() returned no Neo4j Kernel row")


async def seed_dataset(driver: Driver, dataset: Dataset, candidate_labels: list[str], *, reset: bool) -> int:
    """Write the dataset's seed nodes into the domain database; returns nodes written."""
    from engine.utils.security import sanitize_label

    seed = dataset.seed
    if seed["node_label"] not in candidate_labels:
        raise EvalFailedError("seed", f"seed label {seed['node_label']!r} is not a candidate of {dataset.domain_id}")
    label = sanitize_label(seed["node_label"])
    id_property = sanitize_label(seed["id_property"])
    database = dataset.domain_id

    # False means this account could not CREATE the database (Community Edition or no
    # admin privilege). A pre-provisioned database is still usable by a least-privilege
    # account, so continue and let the first query report an absent one.
    try:
        provisioned = await driver.ensure_database(database)
    except Exception as exc:
        raise EvalFailedError("seed", f"provisioning {database!r} failed: {exc}") from exc
    hint = "" if provisioned else " (it could not be provisioned here; it must already exist, Neo4j Enterprise)"

    async def query(cypher: str, parameters: dict[str, Any]) -> list[Any]:
        try:
            return await driver.execute_query(cypher, parameters=parameters, database=database)
        except Exception as exc:
            raise EvalFailedError("seed", f"seeding {database!r} failed{hint}: {exc}") from exc

    # Only this dataset's own seed nodes may already be present (a re-run); anything
    # else means the database is not an evaluation database, and is never deleted
    # without an explicit --reset.
    seed_ids = [node[seed["id_property"]] for node in seed["nodes"]]
    foreign = await query(
        "MATCH (n) WHERE NOT coalesce($label IN labels(n) AND n[$id_property] IN $ids, false) RETURN count(n) AS n",
        {"label": label, "id_property": id_property, "ids": seed_ids},
    )
    count = int(foreign[0]["n"]) if foreign else 0
    if count and not reset:
        raise EvalFailedError(
            "seed", f"database {database!r} holds {count} non-dataset nodes; pass --reset to clear it before seeding"
        )
    if reset:  # an explicit reset always clears, whatever is there
        await query("MATCH (n) DETACH DELETE n", {})
    rows = await query(
        f"UNWIND $rows AS row MERGE (n:{label} {{{id_property}: row.{id_property}}}) "
        "SET n = row RETURN count(n) AS written",
        {"rows": seed["nodes"]},
    )
    written = int(rows[0]["written"]) if rows else 0
    if written != len(seed["nodes"]):
        raise EvalFailedError("seed", f"wrote {written} of {len(seed['nodes'])} seed nodes")
    return written


async def evaluate(handler: AdminHandler, dataset: Dataset) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Run the admin evaluate subaction once per K; any skipped or failed case fails closed."""
    test_set = [
        {
            "query": case.get("query", {}),
            "match_direction": case["match_direction"],
            "expected_ids": case["expected_ids"],
        }
        for case in dataset.cases
    ]
    metrics: dict[str, dict[str, Any]] = {}
    per_case: dict[str, Any] = {}
    for k in dataset.k_values:
        metrics[str(k)], per_case[str(k)] = await _evaluate_k(handler, dataset, test_set, k)
    return metrics, per_case


async def _evaluate_k(
    handler: AdminHandler, dataset: Dataset, test_set: list[dict[str, Any]], k: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = {"subaction": "evaluate", "domain_id": dataset.domain_id, "test_set": test_set, "k": k}
    try:
        result = await handler(dataset.domain_id, payload)
    except Exception as exc:
        raise EvalFailedError("evaluate", f"K={k}: handler raised {type(exc).__name__}: {exc}") from exc
    if result.get("status") != "evaluation_complete":
        raise EvalFailedError("evaluate", f"K={k}: handler status {result.get('status')!r}")
    cases = result.get("per_case", [])
    broken = [c for c in cases if "error" in c or c.get("skipped")]
    if broken or result.get("evaluated") != len(test_set):
        raise EvalFailedError(
            "evaluate",
            f"K={k}: {result.get('evaluated')} of {len(test_set)} cases evaluated; failed or skipped: {broken}",
        )
    aggregate = result.get("aggregate", {})
    missing = [name for name in METRICS if not isinstance(aggregate.get(name), int | float)]
    if missing:
        raise EvalFailedError("evaluate", f"K={k}: aggregate lacks {missing}")
    metrics = {name: float(aggregate[name]) for name in METRICS} | {"evaluated": result["evaluated"]}
    per_case = [
        {"case_id": dataset.cases[c["case_index"]].get("case_id"), **c}
        for c in cases
        if isinstance(c.get("case_index"), int) and 0 <= c["case_index"] < len(dataset.cases)
    ]
    return metrics, per_case


def _base_receipt(mode: str) -> dict[str, Any]:
    unset = ("dataset", "engine_commit", "engine_tree_dirty", "neo4j", "k_values", "metrics", "per_case")
    return dict.fromkeys((*unset, "thresholds", "failure")) | {
        "schema": RECEIPT_SCHEMA,
        "tool": "tools/release_eval.py",
        "mode": mode,
        "verdict": "failed",
        "generated_at": datetime.now(UTC).isoformat(),
        "handler": HANDLER_PATH,
        "breaches": [],
    }


def _default_driver_factory() -> Driver:
    uri = os.getenv("NEO4J_TEST_URI")
    if not uri:
        raise EvalFailedError("neo4j", "NEO4J_TEST_URI is not set")
    from engine.graph.driver import GraphDriver

    return GraphDriver(
        uri=uri,
        username=os.getenv("NEO4J_TEST_USER", "neo4j"),
        password=os.getenv("NEO4J_TEST_PASSWORD", "l9-test-password"),
    )


def _default_handler() -> AdminHandler:
    from engine.handlers import handle_admin

    return handle_admin


async def run(
    receipt: dict[str, Any],
    dataset: Dataset,
    *,
    reset: bool,
    driver_factory: Callable[[], Driver],
    handler_factory: Callable[[], AdminHandler],
) -> None:
    """Fill ``receipt`` in place; raises EvalFailedError on any fail-closed condition."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    receipt["engine_commit"], receipt["engine_tree_dirty"] = engine_commit()
    domains_root = ROOT / str(dataset.document["domains_root"])
    loader = DomainPackLoader(config_path=str(domains_root))
    try:
        spec = loader.load_domain(dataset.domain_id)
    except Exception as exc:
        raise EvalFailedError("domain", f"cannot load domain {dataset.domain_id!r}: {exc}") from exc
    candidate_labels = [c.label for c in spec.matchentities.candidate]

    driver = driver_factory()
    try:
        try:
            await driver.connect()
        except Exception as exc:
            raise EvalFailedError("neo4j", f"cannot connect: {exc}") from exc
        receipt["neo4j"] = await neo4j_version(driver)
        receipt["dataset"]["seed_nodes"] = await seed_dataset(driver, dataset, candidate_labels, reset=reset)
        get_state().reset()
        init_dependencies(driver, loader)  # type: ignore[arg-type]  # GraphDriver or a test double
        try:
            receipt["metrics"], receipt["per_case"] = await evaluate(handler_factory(), dataset)
        finally:
            get_state().reset()
    finally:
        await driver.close()


def main(
    argv: list[str] | None = None,
    *,
    driver_factory: Callable[[], Driver] = _default_driver_factory,
    handler_factory: Callable[[], AdminHandler] = _default_handler,
) -> int:
    parser = argparse.ArgumentParser(description="CEG release evaluation runner (measure mode unless --thresholds)")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="Versioned eval dataset JSON")
    parser.add_argument("--out", required=True, help="Receipt JSON path")
    parser.add_argument("--thresholds", help="Owner-signed minimum metrics; enables enforce mode")
    parser.add_argument("--reset", action="store_true", help="Clear the domain database before seeding")
    parser.add_argument("--root", default=str(ROOT), help="Allowed root for every path argument")
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root)
        out = resolve_under_root(args.out, root, option="--out")
    except PathPolicyError as exc:
        parser.error(str(exc))

    receipt = _base_receipt("enforce" if args.thresholds else "measure")
    try:
        exit_code = _evaluate_and_score(
            receipt,
            args,
            root,
            driver_factory=driver_factory,
            handler_factory=handler_factory,
        )
    except EvalFailedError as exc:
        receipt["verdict"] = "failed"
        receipt["failure"] = {"stage": exc.stage, "reason": exc.reason}
        exit_code = EXIT_FAILED
    except Exception as exc:  # any other error still yields a failed receipt
        receipt["verdict"] = "failed"
        receipt["failure"] = {"stage": "internal", "reason": f"{type(exc).__name__}: {exc}"}
        exit_code = EXIT_FAILED

    _write_receipt(out, receipt)
    _print_receipt_summary(out, receipt)
    return exit_code


def _evaluate_and_score(
    receipt: dict[str, Any],
    args: argparse.Namespace,
    root: Path,
    *,
    driver_factory: Callable[[], Driver],
    handler_factory: Callable[[], AdminHandler],
) -> int:
    try:
        dataset_path = resolve_under_root(args.dataset, root, option="--dataset")
    except PathPolicyError as exc:
        raise EvalFailedError("dataset", str(exc)) from exc
    dataset = load_dataset(dataset_path)
    receipt["dataset"] = _dataset_receipt(dataset, dataset_path, root)
    receipt["k_values"] = dataset.k_values
    thresholds = None
    if args.thresholds:
        try:
            thresholds_path = resolve_under_root(args.thresholds, root, option="--thresholds")
        except PathPolicyError as exc:
            raise EvalFailedError("thresholds", str(exc)) from exc
        thresholds = load_thresholds(thresholds_path, dataset)
        receipt["thresholds"] = thresholds
    asyncio.run(run(receipt, dataset, reset=args.reset, driver_factory=driver_factory, handler_factory=handler_factory))
    if thresholds is None:
        receipt["verdict"] = "measured"
        return EXIT_OK
    receipt["breaches"] = find_breaches(receipt["metrics"], thresholds)
    receipt["verdict"] = "breach" if receipt["breaches"] else "pass"
    return EXIT_BREACH if receipt["breaches"] else EXIT_OK


def _write_receipt(out: Path, receipt: dict[str, Any]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(f".{out.name}.{os.getpid()}.partial")  # atomic: never a half-written receipt
    partial.write_text(json.dumps(receipt, sort_keys=True, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    partial.replace(out)


def _print_receipt_summary(out: Path, receipt: dict[str, Any]) -> None:
    summary = {"receipt": str(out), "verdict": receipt["verdict"], "mode": receipt["mode"]}
    if receipt["failure"]:
        summary["failure"] = receipt["failure"]
        print(json.dumps(summary), file=sys.stderr)
        return
    print(json.dumps(summary))


def _dataset_receipt(dataset: Dataset, dataset_path: Path, root: Path) -> dict[str, Any]:
    return {
        "id": dataset.document["dataset_id"],
        "version": dataset.version,
        "path": str(dataset_path.relative_to(root)) if dataset_path.is_relative_to(root) else str(dataset_path),
        "revision": dataset.revision,
        "content_sha256": dataset.content_sha256,
        "domain_id": dataset.domain_id,
        "cases": len(dataset.cases),
        "seed_nodes": None,
    }


if __name__ == "__main__":
    raise SystemExit(main())
