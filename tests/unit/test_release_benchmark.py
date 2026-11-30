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

tools/release_benchmark.py without Neo4j: the percentile and confidence-interval
math, the controlled dataset's revision, the receipt shape in measure and
enforce modes, the breach exit code, and every fail-closed path (missing
environment, unreadable or malformed thresholds, a limit the receipt cannot
resolve, a measurement that raises). The live measurement is exercised by the
runner itself against a real Neo4j, not here.
"""

from __future__ import annotations

import argparse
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


# ── Statistics ────────────────────────────────────────────────────────────────


def test_nearest_rank_uses_rank_ceil_q_n() -> None:
    ordered = [float(i) for i in range(1, 101)]
    assert rb.nearest_rank(ordered, 0.50) == 50.0
    assert rb.nearest_rank(ordered, 0.95) == 95.0
    assert rb.nearest_rank(ordered, 0.99) == 99.0
    assert rb.nearest_rank([7.0], 0.99) == 7.0
    assert rb.nearest_rank([1.0, 2.0, 3.0], 0.5) == 2.0  # ceil(1.5) = 2


def test_nearest_rank_rejects_empty_and_out_of_range() -> None:
    with pytest.raises(ValueError):
        rb.nearest_rank([], 0.5)
    with pytest.raises(ValueError):
        rb.nearest_rank([1.0], 0.0)


def test_binomial_cdf_matches_exact_sum() -> None:
    n, q = 30, 0.3
    for k in range(-1, n + 1):
        exact = sum(math.comb(n, i) * q**i * (1 - q) ** (n - i) for i in range(k + 1)) if k >= 0 else 0.0
        assert rb.binomial_cdf(k, n, q) == pytest.approx(min(exact, 1.0), abs=1e-12)


def test_binomial_cdf_is_stable_for_large_n() -> None:
    value = rb.binomial_cdf(500, 1000, 0.5)
    assert 0.5 < value < 0.55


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


def test_ci_rejects_invalid_level() -> None:
    with pytest.raises(ValueError):
        rb.quantile_ci([1.0, 2.0], 0.5, 1.0)


def test_summarize_shape() -> None:
    summary = rb.summarize([3.0, 1.0, 2.0, 4.0], 0.95)
    assert set(summary) == {"n", "min", "max", "mean", "p50", "p95", "p99", "ci"}
    assert (summary["n"], summary["min"], summary["max"], summary["mean"]) == (4, 1.0, 4.0, 2.5)
    assert summary["p50"] == 2.0
    assert set(summary["ci"]) == {"p50", "p95", "p99"}


def test_summarize_of_nothing_fails_closed() -> None:
    with pytest.raises(rb.SetupError):
        rb.summarize([], 0.95)


# ── Dataset ───────────────────────────────────────────────────────────────────


def test_dataset_is_deterministic_and_rows_pass_the_pack_gates() -> None:
    first = rb.build_dataset(10, 5)
    second = rb.build_dataset(10, 5)
    assert first == second
    assert len(first["match_rows"]) == 10
    assert len(first["sync_rows"]) == 5
    assert all(row["accepts_hazmat"] and row["docking_ports"] >= 2 for row in first["match_rows"])
    assert not {r["depot_id"] for r in first["match_rows"]} & {r["depot_id"] for r in first["sync_rows"]}
    meta = first["meta"]
    assert meta["domain_pack"] == rb.DOMAIN_ID
    assert len(meta["revision"]) == 64


def test_dataset_revision_tracks_rows_and_pack(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "spec.yaml").write_text("a: 1\n")
    base = rb.build_dataset(10, 5, pack)["meta"]["revision"]
    assert rb.build_dataset(11, 5, pack)["meta"]["revision"] != base
    (pack / "spec.yaml").write_text("a: 2\n")
    assert rb.build_dataset(10, 5, pack)["meta"]["revision"] != base


def test_missing_pack_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(rb.SetupError):
        rb.build_dataset(1, 1, tmp_path / "absent")


# ── Environment ───────────────────────────────────────────────────────────────


def test_neo4j_settings_require_uri_and_password() -> None:
    with pytest.raises(rb.SetupError, match="NEO4J_URI"):
        rb.neo4j_settings({"NEO4J_PASSWORD": "x"})
    with pytest.raises(rb.SetupError, match="NEO4J_PASSWORD"):
        rb.neo4j_settings({"NEO4J_URI": "bolt://h:7687"})
    assert rb.neo4j_settings({"NEO4J_URI": "bolt://h:7687", "NEO4J_PASSWORD": "x"})["username"] == "neo4j"


def test_hardware_unknown_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rb.os, "cpu_count", lambda: None)
    with pytest.raises(rb.SetupError, match="logical_cores"):
        rb.collect_hardware()


def test_engine_revision_outside_git_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(rb.SetupError):
        rb.engine_revision(tmp_path)


def test_ci_context() -> None:
    assert rb.ci_context({}) is None
    ci = rb.ci_context({"GITHUB_RUN_ID": "42", "GITHUB_SHA": "abc"})
    assert ci is not None
    assert (ci["run_id"], ci["sha"]) == ("42", "abc")


# ── Thresholds ────────────────────────────────────────────────────────────────


def _thresholds(tmp_path: Path, limits: Any, **extra: Any) -> Path:
    doc = {"schema": rb.THRESHOLDS_SCHEMA, "signed_by": "ceg-eval-owner", "limits": limits, **extra}
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps(doc))
    return path


P95_MAX = {"scenario": "match_declared", "path": "warm", "metric": "latency_ms.p95", "max": 100.0}


def test_load_thresholds_records_digest_and_signer(tmp_path: Path) -> None:
    loaded = rb.load_thresholds(_thresholds(tmp_path, [P95_MAX]))
    assert loaded["signed_by"] == "ceg-eval-owner"
    assert len(loaded["sha256"]) == 64
    assert loaded["limits"] == [P95_MAX]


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


def test_non_finite_bound_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "t.json"
    limit = '{"scenario": "s", "path": "warm", "metric": "m", "max": NaN}'
    path.write_text(f'{{"schema": "{rb.THRESHOLDS_SCHEMA}", "signed_by": "o", "limits": [{limit}]}}')
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(path)


def test_unreadable_thresholds_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(rb.ThresholdError):
        rb.load_thresholds(bad)


def _scenarios(warm_ms: float = 10.0, eps: float = 3000.0) -> dict[str, Any]:
    level = 0.95
    return {
        "match_declared": {
            "paths": {
                "cold": {"latency_ms": rb.summarize([warm_ms * 20] * 5, level)},
                "warm": {"latency_ms": rb.summarize([warm_ms] * 5, level)},
            }
        },
        "sync_unwind_merge": {
            "paths": {
                "cold": {"throughput_eps": rb.summarize([eps] * 5, level)},
                "warm": {"throughput_eps": rb.summarize([eps] * 5, level)},
            }
        },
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
    with pytest.raises(rb.ThresholdError):
        rb.evaluate_thresholds(_scenarios(), [limit])


# ── main: receipt shape and exit codes ────────────────────────────────────────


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
    assert receipt["schema"] == rb.RECEIPT_SCHEMA
    assert receipt["contract_id"] == rb.CONTRACT_ID
    assert receipt["mode"] == "measure"
    assert receipt["thresholds"] is None
    assert receipt["verdict"] == "measured"
    assert receipt["breaches"] == []
    assert set(receipt) >= {"environment", "dataset", "method", "scenarios", "generated_at", "ci"}
    assert receipt["dataset"]["match_candidates"] == 30
    assert "binomial" in receipt["method"]["confidence"]["method"]


def test_enforce_mode_breach_exits_one_and_records_it(tmp_path: Path) -> None:
    code = rb.main(_argv(tmp_path, "--thresholds", str(_thresholds(tmp_path, [P95_MAX]))), measure=_fake_measure(500.0))
    assert code == rb.EXIT_BREACH
    receipt = json.loads((tmp_path / "out" / "receipt.json").read_text())
    assert receipt["mode"] == "enforce"
    assert receipt["verdict"] == "breach"
    assert receipt["thresholds"]["signed_by"] == "ceg-eval-owner"
    assert receipt["breaches"][0]["observed"] == 500.0


def test_enforce_mode_pass_exits_zero(tmp_path: Path) -> None:
    code = rb.main(_argv(tmp_path, "--thresholds", str(_thresholds(tmp_path, [P95_MAX]))), measure=_fake_measure(5.0))
    assert code == rb.EXIT_OK
    assert json.loads((tmp_path / "out" / "receipt.json").read_text())["verdict"] == "pass"


def test_bad_thresholds_fail_before_measuring_and_write_no_receipt(tmp_path: Path) -> None:
    calls: list[int] = []
    bad = _thresholds(tmp_path, [{**P95_MAX, "path": "x"}])
    assert rb.main(_argv(tmp_path, "--thresholds", str(bad)), measure=_fake_measure(5.0, calls)) == rb.EXIT_SETUP
    assert calls == []
    assert not (tmp_path / "out" / "receipt.json").exists()


def test_unresolvable_limit_after_measuring_writes_no_receipt(tmp_path: Path) -> None:
    limits = [{**P95_MAX, "scenario": "absent"}]
    code = rb.main(_argv(tmp_path, "--thresholds", str(_thresholds(tmp_path, limits))), measure=_fake_measure(5.0))
    assert code == rb.EXIT_SETUP
    assert not (tmp_path / "out" / "receipt.json").exists()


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


def test_top_n_beyond_candidates_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        rb.parse_args(["--output", str(tmp_path / "r.json"), "--candidates", "10", "--top-n", "25"])
