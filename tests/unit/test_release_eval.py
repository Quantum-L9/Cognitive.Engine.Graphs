"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, evaluation, release, tools]
owner: engine-team
status: active
--- /L9_META ---

Unit tests for tools/release_eval.py (CEG #440, measure-mode release evaluation).

No Neo4j: the graph driver is a recording double. The evaluation itself runs
through the real ``engine.handlers.handle_admin`` -> ``_handle_evaluate`` path;
only ``handle_match`` is replaced by a deterministic ranking over the dataset's
seed rows, so the receipt's metrics come from the engine's own metric code.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tools import release_eval

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = ROOT / "tests" / "fixtures" / "eval" / "orbital-logistics"


class FakeDriver:
    """Records every call; answers the four queries the runner issues."""

    def __init__(self, *, existing_nodes: int = 0, provisioned: bool = True, fail_on: str | None = None) -> None:
        self.existing_nodes = existing_nodes
        self.provisioned = provisioned
        self.fail_on = fail_on
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []
        self.closed = False

    async def connect(self) -> None:
        """No connection to open."""

    async def close(self) -> None:
        self.closed = True

    async def ensure_database(self, name: str) -> bool:
        return self.provisioned

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> list[Any]:
        self.calls.append((cypher, parameters or {}, database))
        if self.fail_on and self.fail_on in cypher:
            msg = "simulated driver failure"
            raise RuntimeError(msg)
        if "dbms.components" in cypher:
            return [{"name": "Neo4j Kernel", "versions": ["5.18.1"], "edition": "enterprise"}]
        if "count(n) AS n" in cypher:
            return [{"n": self.existing_nodes}]
        if "UNWIND $rows" in cypher:
            return [{"written": len((parameters or {})["rows"])}]
        return []


def _seed_rows() -> list[dict[str, Any]]:
    document = json.loads((DATASET_DIR / "dataset.json").read_text(encoding="utf-8"))
    return list(document["seed"]["nodes"])


def _ranking_match(fail_min_ports: int | None = None) -> Any:
    """A deterministic stand-in for handle_match: the pack's gates, then reliability descending."""
    rows = _seed_rows()

    async def handle_match(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        min_ports = int(payload["query"].get("min_ports", 1))
        if fail_min_ports is not None and min_ports == fail_min_ports:
            msg = "simulated match failure"
            raise RuntimeError(msg)
        eligible = [r for r in rows if r["accepts_hazmat"] and r["docking_ports"] >= min_ports]
        eligible.sort(key=lambda r: r["reliability"], reverse=True)
        return {
            "candidates": [
                {"candidate": {"depot_id": r["depot_id"], "entity_id": r["depot_id"]}}
                for r in eligible[: payload["top_n"]]
            ]
        }

    return handle_match


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A root holding a copy of the dataset, so tests can tamper with it safely."""
    target = tmp_path / "eval"
    shutil.copytree(DATASET_DIR, target)
    return tmp_path


@pytest.fixture
def ranked_match(monkeypatch: pytest.MonkeyPatch) -> None:
    import engine.handlers

    monkeypatch.setattr(engine.handlers, "handle_match", _ranking_match())


def _run(workspace: Path, *extra: str, driver: FakeDriver | None = None, **kwargs: Any) -> tuple[int, dict[str, Any]]:
    out = workspace / "receipt.json"
    fake = driver or FakeDriver()
    code = release_eval.main(
        ["--root", str(workspace), "--dataset", "eval/dataset.json", "--out", "receipt.json", *extra],
        driver_factory=kwargs.pop("driver_factory", lambda: fake),
        **kwargs,
    )
    return code, json.loads(out.read_text(encoding="utf-8"))


def _write_thresholds(workspace: Path, minimums: dict[str, Any], revision: str | None = None) -> str:
    recorded = json.loads((DATASET_DIR / "REVISION.json").read_text(encoding="utf-8"))
    document = {
        "schema": release_eval.THRESHOLDS_SCHEMA,
        "dataset_revision": revision or f"{recorded['version']}+sha256:{recorded['content_sha256']}",
        "approved_by": "engine-team (test)",
        "min": minimums,
    }
    (workspace / "thresholds.json").write_text(json.dumps(document), encoding="utf-8")
    return "thresholds.json"


# ── dataset revision ────────────────────────────────────────────────────────


def test_committed_dataset_matches_its_recorded_revision() -> None:
    dataset = release_eval.load_dataset(DATASET_DIR / "dataset.json")
    recorded = json.loads((DATASET_DIR / "REVISION.json").read_text(encoding="utf-8"))
    assert dataset.content_sha256 == recorded["content_sha256"]
    assert dataset.revision == f"1.0.0+sha256:{recorded['content_sha256']}"
    assert dataset.document["sensitivity"] == "synthetic-non-sensitive"


def test_digest_ignores_formatting_but_not_content() -> None:
    digest, doc = release_eval.canonical_digest, {"b": [1, 2], "a": {"x": 0.5}}
    assert digest(doc) == digest(json.loads(json.dumps(doc, indent=4)))
    assert digest(doc) != digest({"b": [2, 1], "a": {"x": 0.5}})


# ── measure mode ────────────────────────────────────────────────────────────


def test_measure_receipt_shape(workspace: Path, ranked_match: None) -> None:
    driver = FakeDriver()
    code, receipt = _run(workspace, driver=driver)

    assert code == release_eval.EXIT_OK
    assert receipt["schema"] == release_eval.RECEIPT_SCHEMA
    assert receipt["mode"] == "measure"
    assert receipt["verdict"] == "measured"
    assert receipt["thresholds"] is None
    assert receipt["breaches"] == []
    assert receipt["failure"] is None
    assert receipt["handler"] == release_eval.HANDLER_PATH
    assert receipt["neo4j"] == {"version": "5.18.1", "edition": "enterprise"}
    assert len(receipt["engine_commit"]) == 40
    assert isinstance(receipt["engine_tree_dirty"], bool)

    dataset = receipt["dataset"]
    assert dataset["revision"].startswith("1.0.0+sha256:")
    assert dataset["domain_id"] == "orbital-logistics"
    assert dataset["cases"] == 4
    assert dataset["seed_nodes"] == 9

    assert receipt["k_values"] == [1, 3, 5, 10]
    assert set(receipt["metrics"]) == {"1", "3", "5", "10"}
    for metrics in receipt["metrics"].values():
        assert set(metrics) == {*release_eval.METRICS, "evaluated"}
        assert metrics["evaluated"] == 4
        assert all(0.0 <= metrics[name] <= 1.0 for name in release_eval.METRICS)
    # The stand-in ranks every relevant depot first, so the top hit is always relevant
    # and K=10 recovers every labelled depot.
    assert receipt["metrics"]["1"]["precision_at_k"] == 1.0
    assert receipt["metrics"]["10"]["recall_at_k"] == 1.0
    assert receipt["per_case"]["3"][0]["case_id"] == "min-ports-1"

    # Seeding wrote into the domain database, not the shared one, and the driver was closed.
    seed_calls = [c for c in driver.calls if "UNWIND $rows" in c[0]]
    assert len(seed_calls) == 1
    assert seed_calls[0][2] == "orbital-logistics"
    assert driver.closed


def test_measure_mode_never_fails_on_metric_values(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import engine.handlers

    async def worst_ranking(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"candidates": [{"candidate": {"depot_id": "eval-d06", "entity_id": "eval-d06"}}]}

    monkeypatch.setattr(engine.handlers, "handle_match", worst_ranking)
    code, receipt = _run(workspace)
    assert code == release_eval.EXIT_OK
    assert receipt["verdict"] == "measured"
    assert receipt["metrics"]["10"]["precision_at_k"] == 0.0


# ── enforce mode ────────────────────────────────────────────────────────────


def test_thresholds_met_exit_zero(workspace: Path, ranked_match: None) -> None:
    thresholds = _write_thresholds(workspace, {"1": {"precision_at_k": 1.0}, "10": {"recall_at_k": 1.0}})
    code, receipt = _run(workspace, "--thresholds", thresholds)
    assert code == release_eval.EXIT_OK
    assert receipt["mode"] == "enforce"
    assert receipt["verdict"] == "pass"
    assert receipt["thresholds"]["min"] == {"1": {"precision_at_k": 1.0}, "10": {"recall_at_k": 1.0}}
    assert receipt["thresholds"]["approved_by"] == "engine-team (test)"


def test_threshold_breach_exits_one(workspace: Path, ranked_match: None) -> None:
    thresholds = _write_thresholds(workspace, {"10": {"precision_at_k": 0.99, "recall_at_k": 1.0}})
    code, receipt = _run(workspace, "--thresholds", thresholds)
    assert code == release_eval.EXIT_BREACH
    assert receipt["verdict"] == "breach"
    assert [(b["k"], b["metric"]) for b in receipt["breaches"]] == [(10, "precision_at_k")]
    assert receipt["breaches"][0]["minimum"] == 0.99
    assert receipt["breaches"][0]["observed"] < 0.99


@pytest.mark.parametrize(
    ("minimums", "revision"),
    [
        ({"10": {"precision_at_k": 0.5}}, "0.9.0+sha256:" + "0" * 64),
        ({"7": {"precision_at_k": 0.5}}, None),
        ({"10": {"accuracy": 0.5}}, None),
        ({"10": {"precision_at_k": 1.5}}, None),
        ({"10": {"precision_at_k": True}}, None),
        ({}, None),
        ({"01": {"precision_at_k": 0.5}}, None),
    ],
    ids=["other-revision", "unknown-k", "unknown-metric", "out-of-range", "bool", "empty", "non-canonical-k"],
)
def test_malformed_or_unbound_thresholds_fail_closed(
    workspace: Path, ranked_match: None, minimums: dict[str, Any], revision: str | None
) -> None:
    driver = FakeDriver()
    thresholds = _write_thresholds(workspace, minimums, revision)
    code, receipt = _run(workspace, "--thresholds", thresholds, driver=driver)
    assert code == release_eval.EXIT_FAILED
    assert receipt["verdict"] == "failed"
    assert receipt["failure"]["stage"] == "thresholds"
    assert driver.calls == []  # refused before touching Neo4j


# ── fail-closed paths ───────────────────────────────────────────────────────


def test_missing_dataset_fails_closed(workspace: Path) -> None:
    (workspace / "eval" / "dataset.json").unlink()
    code, receipt = _run(workspace)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "dataset"
    assert receipt["metrics"] is None


def test_invalid_utf8_dataset_fails_closed(workspace: Path) -> None:
    (workspace / "eval" / "dataset.json").write_bytes(b'{"schema": "\xff"}')
    code, receipt = _run(workspace)
    assert (code, receipt["failure"]["stage"]) == (release_eval.EXIT_FAILED, "dataset")


def test_unexpected_error_still_writes_a_failed_receipt(workspace: Path) -> None:
    def broken_factory() -> FakeDriver:
        msg = "boom"
        raise KeyError(msg)

    code, receipt = _run(workspace, driver_factory=broken_factory)
    assert (code, receipt["failure"]["stage"]) == (release_eval.EXIT_FAILED, "internal")
    assert not list(workspace.glob(".receipt.json.*.partial"))


def test_missing_revision_record_fails_closed(workspace: Path) -> None:
    (workspace / "eval" / "REVISION.json").unlink()
    code, receipt = _run(workspace)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "dataset"


def test_tampered_dataset_fails_closed(workspace: Path) -> None:
    path = workspace / "eval" / "dataset.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["cases"][0]["expected_ids"].append("eval-d09")
    path.write_text(json.dumps(document), encoding="utf-8")
    code, receipt = _run(workspace)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "dataset"
    assert "does not match the recorded revision" in receipt["failure"]["reason"]


def test_unset_neo4j_uri_fails_closed(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEO4J_TEST_URI", raising=False)
    code, receipt = _run(workspace, driver_factory=release_eval._default_driver_factory)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"] == {"stage": "neo4j", "reason": "NEO4J_TEST_URI is not set"}


def test_seed_failure_fails_closed(workspace: Path, ranked_match: None) -> None:
    driver = FakeDriver(fail_on="UNWIND $rows")
    code, receipt = _run(workspace, driver=driver)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "seed"
    assert receipt["metrics"] is None
    assert driver.closed


def test_pre_provisioned_database_runs_without_create_privilege(workspace: Path, ranked_match: None) -> None:
    code, receipt = _run(workspace, driver=FakeDriver(provisioned=False))
    assert code == release_eval.EXIT_OK
    assert receipt["dataset"]["seed_nodes"] == 9


def test_absent_unprovisionable_database_fails_closed(workspace: Path, ranked_match: None) -> None:
    code, receipt = _run(workspace, driver=FakeDriver(provisioned=False, fail_on="count(n)"))
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "seed"
    assert "could not be provisioned" in receipt["failure"]["reason"]


def test_foreign_nodes_without_reset_fail_closed(workspace: Path, ranked_match: None) -> None:
    driver = FakeDriver(existing_nodes=3)  # nodes that are not this dataset's seed nodes
    code, receipt = _run(workspace, driver=driver)
    assert code == release_eval.EXIT_FAILED
    assert "3 non-dataset nodes" in receipt["failure"]["reason"]
    assert "--reset" in receipt["failure"]["reason"]
    assert not any("DETACH DELETE" in c[0] for c in driver.calls)


def test_reset_clears_only_the_domain_database(workspace: Path, ranked_match: None) -> None:
    driver = FakeDriver(existing_nodes=0)  # only seed nodes present: --reset still clears
    code, _ = _run(workspace, "--reset", driver=driver)
    assert code == release_eval.EXIT_OK
    deletes = [c for c in driver.calls if "DETACH DELETE" in c[0]]
    assert [c[2] for c in deletes] == ["orbital-logistics"]


def test_handler_error_fails_closed(workspace: Path) -> None:
    async def broken_handler(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        msg = "handler exploded"
        raise RuntimeError(msg)

    code, receipt = _run(workspace, handler_factory=lambda: broken_handler)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "evaluate"
    assert "handler exploded" in receipt["failure"]["reason"]


def test_case_error_swallowed_by_handler_still_fails_closed(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """_handle_evaluate records a failing case and continues; the runner must not average around it."""
    import engine.handlers

    monkeypatch.setattr(engine.handlers, "handle_match", _ranking_match(fail_min_ports=6))
    code, receipt = _run(workspace)
    assert code == release_eval.EXIT_FAILED
    assert receipt["failure"]["stage"] == "evaluate"
    assert "3 of 4 cases evaluated" in receipt["failure"]["reason"]
    assert receipt["metrics"] is None


def test_receipt_records_a_failure_even_without_thresholds_breach(workspace: Path, ranked_match: None) -> None:
    code, receipt = _run(workspace, driver=FakeDriver(fail_on="dbms.components"))
    assert code == release_eval.EXIT_FAILED
    assert receipt["verdict"] == "failed"
    assert receipt["failure"]["stage"] == "neo4j"
    assert receipt["thresholds"] is None
