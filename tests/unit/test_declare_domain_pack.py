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
from tools.declare_domain_pack import PACK_ROOTS, declare, main, markers
from tools.publish_domain_pack import publish_pack

pytestmark = pytest.mark.unit

CONTRACT = Path(__file__).resolve().parents[2] / ".l9" / "deployment.yaml"
TARGETS = ("production", "staging")


def _prerequisites(contract: Path, target: str = "production") -> dict[str, Any]:
    """The target's prerequisites, of whose files only the packs' (the contract declares others too)."""
    prerequisites = yaml.safe_load(contract.read_text())["targets"][target]["host"]["prerequisites"]
    files = [item for item in prerequisites["files"] if item["path"].startswith(f"{PACK_ROOTS[target]}/")]
    return {**prerequisites, "files": files}


def _place(files: list[dict[str, Any]], root: Path, target: str = "production") -> None:
    """Write the declared files the way l9-deploy does: decode, check the digest, place."""
    for item in files:
        data = base64.b64decode(item["content_base64"], validate=True)
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
        path = root / Path(item["path"]).relative_to(PACK_ROOTS[target])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture(autouse=True)
def _working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tool writes only below the directory it is run from."""
    monkeypatch.chdir(tmp_path)


def _arguments(store: Path, tenant_id: str, contract: Path, target: str) -> list[str]:
    return ["--root", str(store), "--tenant-id", tenant_id, "--target", target, "--contract", str(contract)]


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
    for target in TARGETS:
        assert main(_arguments(store, "plasticos", contract, target)) == 0
    return contract, store


@pytest.mark.parametrize("target", TARGETS)
def test_the_contract_carries_the_store_byte_for_byte(target: str, declared: tuple[Path, Path], tmp_path: Path) -> None:
    contract, store = declared
    prerequisites = _prerequisites(contract, target)
    # The store holds one tenant; the contract may carry others beside it.
    files = [item for item in prerequisites["files"] if "/plasticos/" in item["path"]]
    _place(files, tmp_path / "host", target)
    placed = {path.relative_to(tmp_path / "host") for path in (tmp_path / "host").rglob("*") if path.is_file()}
    assert len(placed) == 3
    for name in placed:
        assert (tmp_path / "host" / name).read_bytes() == (store / name).read_bytes()
    folders = {item["path"] for item in prerequisites["directories"]}
    assert all(str(Path(item["path"]).parent) in folders for item in files)
    # The pointer is written after the revision it names.
    assert files[-1]["path"].endswith("/plasticos/current.json")


def test_ceg_loads_what_the_contract_places(
    declared: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _place(_prerequisites(declared[0])["files"], tmp_path / "host")
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    spec = DomainPackLoader(str(tmp_path / "host")).load_domain("plasticos")
    assert spec.domain.version.endswith("-reviewed")


@pytest.mark.parametrize("target", TARGETS)
def test_the_committed_contract_carries_a_pack_ceg_admits(
    target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the next release places on the host: every receipt check passes and no test receipt slipped in."""
    _place(_prerequisites(CONTRACT, target)["files"], tmp_path / "host", target)
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    spec = DomainPackLoader(str(tmp_path / "host")).load_domain("plasticos")
    assert spec.domain.version.endswith(("-reviewed", "-production"))
    [receipt] = (tmp_path / "host" / "plasticos" / "revisions").glob("*/receipt.json")
    assert json.loads(receipt.read_text())["approval_ref"].startswith("https://github.com/Quantum-L9/")


@pytest.mark.parametrize("target", TARGETS)
def test_declaring_changes_only_the_targets_marked_block_and_can_be_repeated(
    target: str, declared: tuple[Path, Path], tmp_path: Path
) -> None:
    _, store = declared
    contract, before = tmp_path / "one.yaml", CONTRACT.read_text()
    contract.write_text(before)
    assert main(_arguments(store, "plasticos", contract, target)) == 0
    once = contract.read_text()
    begin, end = markers(target)
    assert once != before
    assert once.split(begin)[0] == before.split(begin)[0]
    assert once.split(end)[1] == before.split(end)[1]
    assert main(_arguments(store, "plasticos", contract, target)) == 0
    assert contract.read_text() == once


def test_a_contract_without_the_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="exactly once"):
        declare("targets: {}\n", "plasticos", ([], []), "production")


def _publish(store: Path, tenant_id: str, spec: Path) -> None:
    """A second tenant's reviewed test pack in the same store."""
    data = (DESIGN_PACKS_ROOT / tenant_id / "spec.yaml").read_bytes()
    version = yaml.safe_load(data)["domain"]["version"]
    reviewed = data.replace(version.encode(), f"{version.removesuffix('-proposed')}-reviewed".encode())
    spec.write_bytes(reviewed)
    publish_pack(
        spec,
        store,
        tenant_id=tenant_id,
        reviewed_by="Test Reviewer",
        approval_ref="test-only:approval",
        reviewed_input_sha256=hashlib.sha256(reviewed).hexdigest(),
    )


@pytest.mark.parametrize("target", TARGETS)
def test_a_second_tenant_joins_one_target_and_the_other_does_not_get_it(
    target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pack is qualified in staging while production's folder keeps exactly what it had."""
    store, contract = tmp_path / "store", tmp_path / "deployment.yaml"
    _publish(store, "l9-ops", tmp_path / "l9-ops.yaml")
    contract.write_text(CONTRACT.read_text())
    arguments = _arguments(store, "l9-ops", contract, target)
    assert main(arguments) == 0
    before, after = _prerequisites(CONTRACT, target), _prerequisites(contract, target)
    for key in ("directories", "files"):
        # The contract already carries the reviewed pack; declaring the tenant again replaces it.
        others = [item for item in before[key] if "/l9-ops" not in item["path"]]
        assert [item for item in after[key] if "/l9-ops" not in item["path"]] == others
        assert len([item for item in after[key] if "/l9-ops" in item["path"]]) == 3
    (other,) = {*TARGETS} - {target}
    was, now = (yaml.safe_load(path.read_text())["targets"][other] for path in (CONTRACT, contract))
    assert now == was
    once = contract.read_text()
    assert main(arguments) == 0
    assert contract.read_text() == once
    _place(after["files"], tmp_path / "host", target)
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    assert sorted(DomainPackLoader(str(tmp_path / "host")).list_domains()) == ["l9-ops", "plasticos"]


@pytest.mark.parametrize("through_a_link", [False, True])
def test_a_contract_outside_the_working_directory_is_refused_and_untouched(
    through_a_link: bool, declared: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    contract, store = declared
    before = contract.read_bytes()
    inside = tmp_path / "checkout"
    inside.mkdir()
    monkeypatch.chdir(inside)
    named = contract
    if through_a_link:
        named = inside / "deployment.yaml"
        named.symlink_to(contract)
    with pytest.raises(SystemExit) as refused:
        main(_arguments(store, "plasticos", named, "staging"))
    assert refused.value.code == 2
    assert contract.read_bytes() == before


@pytest.mark.parametrize("target", TARGETS)
def test_a_tenant_never_claims_the_pack_of_one_whose_name_it_begins(target: str) -> None:
    contract = CONTRACT.read_text()
    assert declare(contract, "plastic", ([], []), target) == contract
    begin, end = markers(target)
    assert "/plasticos" not in declare(contract, "plasticos", ([], []), target).split(begin)[1].split(end)[0]


def test_both_targets_serve_the_same_plasticos_pack() -> None:
    """The digest of the served PlasticOS pack, in both folders. A new PlasticOS pack changes this line knowingly. (1.11.1: founder D4/D5 decision 2026-12-31 - counterfactual + decision_arbitration sections; approval_ref is PR #977; supersedes the #880 approval.)"""
    approved = "7928e0c4a850565685cc1f07c072402cc8691256d02701ba61a6294cd7e3c4b9"
    served = {}
    for target in TARGETS:
        root = PACK_ROOTS[target]
        files = {item["path"].removeprefix(root): item["sha256"] for item in _prerequisites(CONTRACT, target)["files"]}
        served[target] = {path: digest for path, digest in files.items() if path.startswith("/plasticos/")}
    assert served["staging"] == served["production"]
    assert served["production"][f"/plasticos/revisions/{approved}/spec.yaml"] == approved


@pytest.mark.parametrize("target", TARGETS)
def test_the_deployed_ceg_can_start_with_a_pack_whose_database_does_not_exist_yet(target: str) -> None:
    """Boot fails for a served pack with no database unless CEG creates the database of an allowed tenant."""
    environment = yaml.safe_load(CONTRACT.read_text())["runtime"]["environment"]
    assert environment["AUTO_CREATE_DOMAIN_DATABASE"] == "true"
    allowed = set(environment["TENANT_ALLOWLIST"].split(","))
    root, files = PACK_ROOTS[target], _prerequisites(CONTRACT, target)["files"]
    assert {Path(item["path"]).relative_to(root).parts[0] for item in files} <= allowed
