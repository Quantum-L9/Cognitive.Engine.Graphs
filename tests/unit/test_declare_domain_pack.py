"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, domain-pack, l9-deploy]
owner: engine-team
status: active
--- /L9_META ---

The deployment contract carries a published pack byte for byte, and CEG can load what it carries.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tools.declare_domain_pack import BEGIN, END, PACK_ROOT, declare, main
from tools.publish_domain_pack import publish_pack

pytestmark = pytest.mark.unit

CONTRACT = Path(__file__).resolve().parents[2] / ".l9" / "deployment.yaml"


def _prerequisites(contract: Path, target: str = "production") -> dict[str, Any]:
    return yaml.safe_load(contract.read_text())["targets"][target]["host"]["prerequisites"]


def _place(files: list[dict[str, Any]], root: Path) -> None:
    """Write the declared files the way l9-deploy does: decode, check the digest, place."""
    for item in files:
        data = base64.b64decode(item["content_base64"], validate=True)
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
        path = root / Path(item["path"]).relative_to(PACK_ROOT)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def declared(tmp_path: Path) -> tuple[Path, Path]:
    """A copy of the real contract with a test-only pack declared in it, and the store it came from."""
    data = (DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml").read_bytes()
    version = yaml.safe_load(data)["domain"]["version"]
    reviewed = data.replace(f"\n  version: {version}\n".encode(), f"\n  version: {version}-reviewed\n".encode())
    assert reviewed != data
    spec = tmp_path / "spec.yaml"
    spec.write_bytes(reviewed)
    store = tmp_path / "store"
    publish_pack(
        spec,
        store,
        tenant_id="plasticos",
        reviewed_by="Test Reviewer",
        approval_ref="test-only:approval",
        reviewed_input_sha256=hashlib.sha256(reviewed).hexdigest(),
    )
    contract = tmp_path / "deployment.yaml"
    contract.write_text(CONTRACT.read_text())
    assert main(["--root", str(store), "--tenant-id", "plasticos", "--contract", str(contract)]) == 0
    return contract, store


def test_the_contract_carries_the_store_byte_for_byte(declared: tuple[Path, Path], tmp_path: Path) -> None:
    contract, store = declared
    prerequisites = _prerequisites(contract)
    files = prerequisites["files"]
    _place(files, tmp_path / "host")
    placed = {path.relative_to(tmp_path / "host") for path in (tmp_path / "host").rglob("*") if path.is_file()}
    assert len(placed) == 3
    for name in placed:
        assert (tmp_path / "host" / name).read_bytes() == (store / name).read_bytes()
    folders = {item["path"] for item in prerequisites["directories"]}
    assert all(str(Path(item["path"]).parent) in folders for item in files)
    # The pointer is written after the revision it names.
    assert files[-1]["path"].endswith("/plasticos/current.json")
    assert _prerequisites(contract, "staging")["files"] == files


def test_ceg_loads_what_the_contract_places(
    declared: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _place(_prerequisites(declared[0])["files"], tmp_path / "host")
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    spec = DomainPackLoader(str(tmp_path / "host")).load_domain("plasticos")
    assert spec.domain.version.endswith("-reviewed")


def test_the_committed_contract_carries_a_pack_ceg_admits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What the next release places on the host: every receipt check passes and no test receipt slipped in."""
    _place(_prerequisites(CONTRACT)["files"], tmp_path / "host")
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    spec = DomainPackLoader(str(tmp_path / "host")).load_domain("plasticos")
    assert spec.domain.version.endswith(("-reviewed", "-production"))
    [receipt] = (tmp_path / "host" / "plasticos" / "revisions").glob("*/receipt.json")
    assert json.loads(receipt.read_text())["approval_ref"].startswith("https://github.com/Quantum-L9/")


def test_declaring_changes_only_the_marked_block_and_can_be_repeated(declared: tuple[Path, Path]) -> None:
    contract, store = declared
    once, before = contract.read_text(), CONTRACT.read_text()
    assert once.split(BEGIN)[0] == before.split(BEGIN)[0]
    assert once.split(END)[1] == before.split(END)[1]
    assert main(["--root", str(store), "--tenant-id", "plasticos", "--contract", str(contract)]) == 0
    assert contract.read_text() == once


def test_a_contract_without_the_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="exactly once"):
        declare("targets: {}\n", "")
