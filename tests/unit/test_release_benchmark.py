"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, benchmark, evaluation]
owner: engine-team
status: active
--- /L9_META ---

tools/release_benchmark.py without Neo4j: statistics, dataset revision, receipt shape,
exit codes, the run lease and every fail-closed path. Live measurement needs Neo4j.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import release_benchmark as rb  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def test_nearest_rank_uses_rank_ceil_q_n() -> None:
    ordered = [float(i) for i in range(1, 101)]
    assert rb.nearest_rank(ordered, 0.50) == 50.0
    assert rb.nearest_rank(ordered, 0.95) == 95.0
    assert rb.nearest_rank(ordered, 0.99) == 99.0
    assert rb.nearest_rank([7.0], 0.99) == 7.0
    assert rb.nearest_rank([1.0, 2.0, 3.0], 0.5) == 2.0  # ceil(1.5) = 2
    with pytest.raises(ValueError):
        rb.nearest_rank([], 0.5)
    with pytest.raises(ValueError):
        rb.nearest_rank([1.0], 0.0)


def test_binomial_cdf_matches_exact_sum() -> None:
    n, q = 30, 0.3
    for k in range(-1, n + 1):
        exact = sum(math.comb(n, i) * q**i * (1 - q) ** (n - i) for i in range(k + 1)) if k >= 0 else 0.0
        assert rb.binomial_cdf(k, n, q) == pytest.approx(min(exact, 1.0), abs=1e-12)
    assert 0.5 < rb.binomial_cdf(500, 1000, 0.5) < 0.55  # log-space: no overflow at large n


def test_median_ci_matches_the_published_order_statistic_ranks() -> None:
    # Distribution-free 95% interval for the median of n = 100: X(40) .. X(61).
    ordered = [float(i) for i in range(1, 101)]
    ci = rb.quantile_ci(ordered, 0.5, 0.95)
    assert (ci["lower_rank"], ci["upper_rank"]) == (40, 61)
    assert (ci["lower"], ci["upper"]) == (40.0, 61.0)
    assert ci["achieved_level"] >= 0.95
    assert ci["insufficient"] == []


@pytest.mark.parametrize(("n", "q"), [(80, 0.95), (400, 0.99), (37, 0.5), (200, 0.95)])
def test_ci_coverage_is_at_least_the_level(n: int, q: float) -> None:
    ordered = [float(i) for i in range(n)]
    ci = rb.quantile_ci(ordered, q, 0.95)
    l, u = ci["lower_rank"], ci["upper_rank"]
    exact = sum(math.comb(n, k) * q**k * (1 - q) ** (n - k) for k in range(l, u))
    assert ci["achieved_level"] == pytest.approx(exact, abs=1e-6)
    assert exact >= 0.95
    assert ci["lower"] <= rb.nearest_rank(ordered, q) <= ci["upper"]


def test_ci_bound_is_null_with_a_reason_when_samples_are_too_few() -> None:
    # p99 from 50 samples: P(B <= 49) = 1 - 0.99**50 < 0.975, so no upper rank exists.
    ci = rb.quantile_ci([float(i) for i in range(50)], 0.99, 0.95)
    assert ci["upper"] is None
    assert ci["upper_rank"] is None
    assert ci["lower"] is not None
    assert ci["achieved_level"] is None
    assert any(reason.startswith("upper:") for reason in ci["insufficient"])
    with pytest.raises(ValueError):
        rb.quantile_ci([1.0, 2.0], 0.5, 1.0)


def test_summarize_shape() -> None:
    summary = rb.summarize([3.0, 1.0, 2.0, 4.0], 0.95)
    assert set(summary) == {"n", "min", "max", "mean", "p50", "p95", "p99", "ci"}
    assert (summary["n"], summary["min"], summary["max"], summary["mean"]) == (4, 1.0, 4.0, 2.5)
    assert summary["p50"] == 2.0
    assert set(summary["ci"]) == {"p50", "p95", "p99"}
    with pytest.raises(rb.SetupError):
        rb.summarize([], 0.95)


def test_dataset_is_deterministic_and_rows_pass_the_pack_gates() -> None:
    first = rb.build_dataset(10, 5)
    assert first == rb.build_dataset(10, 5)
    assert (len(first["match_rows"]), len(first["sync_rows"])) == (10, 5)
    assert all(row["accepts_hazmat"] and row["docking_ports"] >= 2 for row in first["match_rows"])
    assert not {r["depot_id"] for r in first["match_rows"]} & {r["depot_id"] for r in first["sync_rows"]}
    assert (first["meta"]["domain_pack"], len(first["meta"]["revision"])) == (rb.DOMAIN_ID, 64)


def test_dataset_revision_tracks_rows_and_pack(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "spec.yaml").write_text("a: 1\n")
    base = rb.build_dataset(10, 5, pack)["meta"]["revision"]
    assert rb.build_dataset(11, 5, pack)["meta"]["revision"] != base
    (pack / "spec.yaml").write_text("a: 2\n")
    assert rb.build_dataset(10, 5, pack)["meta"]["revision"] != base
    absent = tmp_path / "absent"
    with pytest.raises(rb.SetupError):
        rb.build_dataset(1, 1, absent)


def test_neo4j_settings_require_uri_and_password() -> None:
    with pytest.raises(rb.SetupError, match="NEO4J_URI"):
        rb.neo4j_settings({"NEO4J_PASSWORD": "x"})
    with pytest.raises(rb.SetupError, match="NEO4J_PASSWORD"):
        rb.neo4j_settings({"NEO4J_URI": "bolt://h:7687"})
    assert rb.neo4j_settings({"NEO4J_URI": "bolt://h:7687", "NEO4J_PASSWORD": "x"})["username"] == "neo4j"
    assert rb.ci_context({}) is None
    ci = rb.ci_context({"GITHUB_RUN_ID": "42", "GITHUB_SHA": "abc"}) or {}
    assert (ci["provider"], ci["run_id"], ci["sha"], ci["workflow"]) == ("github-actions", "42", "abc", None)


def test_unknown_hardware_or_engine_commit_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rb.os, "cpu_count", lambda: None)
    with pytest.raises(rb.SetupError, match="logical_cores"):
        rb.collect_hardware()
    with pytest.raises(rb.SetupError):
        rb.engine_revision(tmp_path)


def _thresholds(tmp_path: Path, limits: Any, **extra: Any) -> Path:
    doc = {"schema": rb.THRESHOLDS_SCHEMA, "signed_by": "ceg-eval-owner", "limits": limits, **extra}
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps(doc))
    return path


P95_MAX = {"scenario": "match_declared", "path": "warm", "metric": "latency_ms.p95", "max": 100.0}


def test_load_thresholds_records_digest_and_signer(tmp_path: Path) -> None:
    loaded = rb.load_thresholds(_thresholds(tmp_path, [P95_MAX]))
    assert (loaded["signed_by"], len(loaded["sha256"]), loaded["limits"]) == ("ceg-eval-owner", 64, [P95_MAX])


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("schema"),
        lambda d: d.update(signed_by=""),
        lambda d: d.update(limits=[]),
        lambda d: d.update(limits=[{**P95_MAX, "path": "lukewarm"}]),
        lambda d: d.update(limits=[{k: v for k, v in P95_MAX.items() if k != "max"}]),
        lambda d: d.update(limits=[{**P95_MAX, "max": True}]),
        lambda d: d.update(limits=[{**P95_MAX, "max": "100"}]),
        lambda d: d.update(limits=[{**P95_MAX, "metric": ""}]),
        lambda d: d.update(limits=["p95<100"]),
    ],
)
def test_malformed_thresholds_fail_closed(tmp_path: Path, mutate: Any) -> None:
    doc: dict[str, Any] = {"schema": rb.THRESHOLDS_SCHEMA, "signed_by": "owner", "limits": [P95_MAX]}
    mutate(doc)
    path = tmp_path / "t.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(path)


def test_non_finite_or_unreadable_thresholds_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "t.json"
    limit = '{"scenario": "s", "path": "warm", "metric": "m", "max": NaN}'
    path.write_text(f'{{"schema": "{rb.THRESHOLDS_SCHEMA}", "signed_by": "o", "limits": [{limit}]}}')
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(path)
    absent = tmp_path / "absent.json"
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(absent)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(bad)


def _scenarios(warm_ms: float = 10.0, eps: float = 3000.0) -> dict[str, Any]:
    level = 0.95
    match = {"cold": [warm_ms * 20] * 5, "warm": [warm_ms] * 5}
    return {
        "match_declared": {"paths": {p: {"latency_ms": rb.summarize(v, level)} for p, v in match.items()}},
        "sync_unwind_merge": {"paths": {p: {"throughput_eps": rb.summarize([eps] * 5, level)} for p in rb.PATHS}},
    }


def test_evaluate_thresholds_reports_max_and_min_breaches() -> None:
    limits = [
        P95_MAX,
        {"scenario": "sync_unwind_merge", "path": "warm", "metric": "throughput_eps.p50", "min": 5000.0},
    ]
    assert rb.evaluate_thresholds(_scenarios(warm_ms=10.0, eps=6000.0), limits) == []
    breaches = rb.evaluate_thresholds(_scenarios(warm_ms=150.0, eps=1000.0), limits)
    assert [(b["metric"], b["bound"], b["observed"]) for b in breaches] == [
        ("latency_ms.p95", "max", 150.0),
        ("throughput_eps.p50", "min", 1000.0),
    ]


@pytest.mark.parametrize(
    "limit",
    [
        {**P95_MAX, "scenario": "nope"},
        {**P95_MAX, "metric": "latency_ms.p999"},
        {**P95_MAX, "metric": "latency_ms.ci"},
        {"scenario": "match_declared", "path": "cold", "metric": "throughput_eps.p50", "min": 1.0},
    ],
)
def test_unresolvable_limit_fails_closed(limit: dict[str, Any]) -> None:
    scenarios = _scenarios()
    with pytest.raises(rb.ThresholdError):
        rb.evaluate_thresholds(scenarios, [limit])


def _fake_measure(warm_ms: float, calls: list[int] | None = None) -> Any:
    async def measure(args: argparse.Namespace, dataset: dict[str, Any]) -> dict[str, Any]:
        if calls is not None:
            calls.append(1)
        return {
            "environment": {"hardware": {"cpu_model": "fake"}, "neo4j": {"version": "5.18.1", "edition": "enterprise"}},
            "dataset": dataset["meta"],
            "method": rb._method(args),
            "scenarios": _scenarios(warm_ms=warm_ms),
        }

    return measure


def _argv(tmp_path: Path, *extra: str) -> list[str]:
    return ["--output", str(tmp_path / "out" / "receipt.json"), "--candidates", "30", "--sync-batch-size", "5", *extra]


def test_measure_mode_never_fails_on_values_and_records_null_thresholds(tmp_path: Path) -> None:
    code = rb.main(_argv(tmp_path), measure=_fake_measure(warm_ms=1e9))
    assert code == rb.EXIT_OK
    receipt = json.loads((tmp_path / "out" / "receipt.json").read_text())
    head = tuple(receipt[k] for k in ("schema", "contract_id", "mode", "thresholds", "verdict", "breaches"))
    assert head == (rb.RECEIPT_SCHEMA, rb.CONTRACT_ID, "measure", None, "measured", [])
    assert set(receipt) >= {"environment", "dataset", "method", "scenarios", "generated_at", "ci"}
    assert receipt["dataset"]["match_candidates"] == 30
    assert "binomial" in receipt["method"]["confidence"]["method"]


@pytest.mark.parametrize(("warm_ms", "code", "verdict"), [(500.0, rb.EXIT_BREACH, "breach"), (5.0, rb.EXIT_OK, "pass")])
def test_enforce_mode_exit_code_and_verdict(tmp_path: Path, warm_ms: float, code: int, verdict: str) -> None:
    argv = _argv(tmp_path, "--thresholds", str(_thresholds(tmp_path, [P95_MAX])))
    assert rb.main(argv, measure=_fake_measure(warm_ms)) == code
    receipt = json.loads((tmp_path / "out" / "receipt.json").read_text())
    assert (receipt["mode"], receipt["verdict"]) == ("enforce", verdict)
    assert receipt["thresholds"]["signed_by"] == "ceg-eval-owner"
    assert [b["observed"] for b in receipt["breaches"]] == ([500.0] if verdict == "breach" else [])


@pytest.mark.parametrize(("bad", "measured"), [({"path": "x"}, []), ({"scenario": "absent"}, [1])])
def test_bad_or_unresolvable_limits_exit_two_with_no_receipt(
    tmp_path: Path, bad: dict[str, str], measured: list[int]
) -> None:
    calls: list[int] = []  # malformed: refused before measuring; unresolvable: refused after
    argv = _argv(tmp_path, "--thresholds", str(_thresholds(tmp_path, [{**P95_MAX, **bad}])))
    assert rb.main(argv, measure=_fake_measure(5.0, calls)) == rb.EXIT_SETUP
    assert (calls, (tmp_path / "out" / "receipt.json").exists()) == (measured, False)


@pytest.mark.parametrize("error", [rb.SetupError("database not empty"), RuntimeError("bolt reset")])
def test_measurement_failure_is_a_setup_error_not_a_breach(tmp_path: Path, error: Exception) -> None:
    async def measure(args: argparse.Namespace, dataset: dict[str, Any]) -> dict[str, Any]:
        raise error

    assert rb.main(_argv(tmp_path), measure=measure) == rb.EXIT_SETUP
    assert not (tmp_path / "out" / "receipt.json").exists()


def test_live_path_without_neo4j_environment_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    assert rb.main(_argv(tmp_path)) == rb.EXIT_SETUP
    assert not (tmp_path / "out" / "receipt.json").exists()


@pytest.mark.parametrize(
    ("candidates", "top_n", "level"), [("10", "25", "0.95"), ("2000", "1001", "0.95"), ("30", "5", "1")]
)
def test_bad_sizes_or_confidence_are_rejected(tmp_path: Path, candidates: str, top_n: str, level: str) -> None:
    argv = ["--output", str(tmp_path / "r.json"), "--candidates", candidates, "--top-n", top_n, "--confidence", level]
    with pytest.raises(SystemExit):
        rb.parse_args(argv)


@pytest.mark.parametrize("flag", ["--output", "--thresholds"])
def test_paths_outside_the_working_directory_fail_closed(tmp_path: Path, flag: str) -> None:
    calls: list[int] = []
    argv = [*_argv(tmp_path), flag, str(tmp_path.parent / "outside.json")]
    assert rb.main(argv, measure=_fake_measure(5.0, calls)) == rb.EXIT_SETUP
    assert calls == []


def test_unwritable_receipt_is_a_setup_error_not_a_breach(tmp_path: Path) -> None:
    (tmp_path / "out").write_text("a file where the receipt directory should be")
    assert rb.main(_argv(tmp_path), measure=_fake_measure(5.0)) == rb.EXIT_SETUP


class _LeaseDriver:
    # Lease nodes by run_id; mode: held | commit_then_fail | dirty (3 nodes) | check_fails | ok

    def __init__(self, mode: str) -> None:
        self.mode, self.leases = mode, {"other-run"} if mode == "held" else set()

    async def execute_query(self, cypher: str, parameters: Any = None, database: Any = None) -> list[dict[str, int]]:
        run_id = (parameters or {}).get("run_id")
        if cypher == rb.LEASE_CREATE:
            if self.leases:
                raise RuntimeError("ConstraintValidationFailed")
            self.leases.add(run_id)
            if self.mode == "commit_then_fail":
                raise ConnectionError("connection reset after commit")
        elif cypher == rb.LEASE_RELEASE:
            self.leases.discard(run_id)
        elif "count(n)" in cypher:
            if self.mode == "check_fails":
                raise ConnectionError("bolt reset")
            return [{"n": 3 if self.mode == "dirty" else 0}]
        return []


@pytest.mark.parametrize(
    ("mode", "error", "leases_after"),
    [
        ("held", rb.SetupError, {"other-run"}),  # a competing run's lease survives our refusal
        ("commit_then_fail", rb.SetupError, set()),  # our committed lease is dropped before refusing
        ("dirty", rb.SetupError, set()),
        ("check_fails", ConnectionError, set()),
        ("ok", None, {"run-1"}),  # acquired and held
    ],
)
def test_lease_is_exclusive_and_refusals_release_only_their_own(
    mode: str, error: type[Exception] | None, leases_after: set[str]
) -> None:
    driver = _LeaseDriver(mode)
    with pytest.raises(error) if error else contextlib.nullcontext():
        asyncio.run(rb._acquire_lease(driver, "run-1"))
    assert driver.leases == leases_after
