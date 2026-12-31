"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, qualification, parked]
owner: engine-team
status: active
--- /L9_META ---

The qualification runs refuse while KGE is parked, and produce a receipt when
the process is explicitly un-parked (the operator's offline override).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from engine.config.settings import settings
from tests.fixtures.kge_qualification import synthetic_commerce
from tools.kge_qualification import adapter, icp, link_prediction

pytestmark = pytest.mark.unit


@pytest.fixture
def dataset_path(tmp_path: Path) -> Path:
    path = tmp_path / "dataset.json"
    synthetic_commerce.write(path)
    return path


@pytest.fixture
def offline_unparked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "kge_enabled", True)
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)


class TestParkingIsNeverBypassed:
    def test_require_offline_unpark_refuses_by_default(self) -> None:
        assert settings.kge_enabled is False
        assert settings.parked_subsystems_enabled is False
        with pytest.raises(adapter.ParkedForQualificationError, match="CEG-KGE-PARK"):
            adapter.require_offline_unpark()

    def test_one_flag_is_not_enough(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "kge_enabled", True)
        with pytest.raises(adapter.ParkedForQualificationError):
            adapter.require_offline_unpark()

    @pytest.mark.parametrize("cli", [link_prediction, icp])
    def test_cli_exits_2_while_parked_and_writes_nothing(self, cli, dataset_path: Path, tmp_path: Path) -> None:
        out = tmp_path / "receipt.json"
        assert (
            cli.main(["--dataset", str(dataset_path), "--root", str(tmp_path), "--out", str(out), "--epochs", "1"]) == 2
        )
        assert not out.exists()
        assert settings.kge_enabled is False

    def test_cli_refuses_an_invalid_dataset(self, offline_unparked: None, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
        assert (
            link_prediction.main(["--dataset", str(bad), "--root", str(tmp_path), "--out", str(tmp_path / "r.json")])
            == 2
        )


class TestReceipts:
    def test_link_prediction_receipt(self, offline_unparked: None, dataset_path: Path, tmp_path: Path) -> None:
        out = tmp_path / "e1.json"
        rc = link_prediction.main(
            [
                "--dataset",
                str(dataset_path),
                "--root",
                str(tmp_path),
                "--out",
                str(out),
                "--seeds",
                "1",
                "--epochs",
                "2",
            ]
        )
        assert rc == 0
        rec = json.loads(out.read_text(encoding="utf-8"))
        assert rec["schema"] == "l9.kge-qualification-receipt.v1"
        assert rec["split"]["leakage_check"] == "pass"
        assert rec["best_baseline_on_valid"] in rec["baseline_valid_mrr"]
        assert {"transe@seed1", "compound_e3d@seed1"} <= set(rec["results"])
        assert "compound_e3d@seed1_vs_transe@seed1" in rec["comparisons"]
        for kind in adapter.MODEL_KINDS:
            block = rec["calibration"][kind]
            assert block["status"] in {"ran"} or block["status"].startswith("refused")
            if block["status"] == "ran":
                assert block["test_metrics_source"] in {"ceg_calibrate_platt", "reference_fit"}
        assert rec["receipt_digest"].startswith("sha256:")

    def test_icp_receipt_records_cold_start(self, offline_unparked: None, dataset_path: Path, tmp_path: Path) -> None:
        out = tmp_path / "e3.json"
        assert (
            icp.main(["--dataset", str(dataset_path), "--root", str(tmp_path), "--out", str(out), "--epochs", "2"]) == 0
        )
        rec = json.loads(out.read_text(encoding="utf-8"))
        assert "I1_global" in rec["results"]
        assert {"kge_icp", "activity", "profile_cos"} <= set(rec["results"]["I1_global"]["scorers"])
        cold = rec["results"]["I5_cold_start"]
        assert cold["absent_from_train"]
        assert set(cold["results"]) == set(cold["absent_from_train"])


@pytest.mark.parametrize("cli", [link_prediction, icp])
class TestPathsStayUnderTheRoot:
    def test_output_outside_the_root_is_refused(
        self, cli, offline_unparked: None, dataset_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        escaped = tmp_path.parent / f"{tmp_path.name}-escaped.json"
        argv = ["--dataset", str(dataset_path), "--root", str(tmp_path), "--out", str(escaped), "--epochs", "1"]
        assert cli.main(argv) == 2
        assert "--out must stay under --root" in capsys.readouterr().err
        assert not escaped.exists()

    def test_dataset_outside_the_root_is_refused(
        self, cli, offline_unparked: None, dataset_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = tmp_path / "allowed"
        root.mkdir()
        assert cli.main(["--dataset", str(dataset_path), "--root", str(root), "--out", "r.json", "--epochs", "1"]) == 2
        assert "--dataset must stay under --root" in capsys.readouterr().err


def test_seeded_rng_pins_an_explicit_none_seed_too() -> None:
    with adapter.seeded_default_rng(7):
        pinned = np.random.default_rng(7).random()
        assert np.random.default_rng().random() == pinned
        assert np.random.default_rng(None).random() == pinned
        assert np.random.default_rng(seed=None).random() == pinned
        assert np.random.default_rng(8).random() != pinned
