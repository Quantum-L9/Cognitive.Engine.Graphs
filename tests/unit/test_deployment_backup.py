"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-deploy, backup]
owner: engine-team
status: active
--- /L9_META ---

The deployment contract backs up, verifies and restore-tests every graph database and the PacketStore.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from tools.declare_packet_store import FOLDER

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DATABASES = "neo4j plasticos l9-ops"
_SUBSTITUTIONS = {"project": "cognitive-engine-graphs", "environment": "production", "request_id": "req-1"}


def _script(name: str) -> str:
    """The shell text l9-deploy runs, after its own ``str.format_map``."""
    profile = yaml.safe_load((ROOT / ".l9" / "deployment.yaml").read_text(encoding="utf-8"))
    shell, flag, script = (part.format_map(_SUBSTITUTIONS) for part in profile["backup"][name])
    assert (shell, flag) == ("sh", "-c")
    return script


@pytest.mark.parametrize("name", ["command", "verify_command", "restore_test_command"])
def test_backup_step_covers_every_database_and_stops_on_a_failure(name: str) -> None:
    script = _script(name)
    assert f"for db in {DATABASES}; do" in script
    assert script.lstrip().startswith("set -eu")
    subprocess.run(["sh", "-n", "-c", script], check=True)  # noqa: S603, S607 -- parse only, runs nothing


def test_backup_names_every_database_to_neo4j_admin() -> None:
    assert f"neo4j-admin database backup --to-path=/tmp/l9-backup {DATABASES}\n" in _script("command")


def test_restore_names_one_artifact_file_per_database() -> None:
    script = _script("restore_test_command")
    assert '--from-path="$(ls /tmp/$db-*.backup)" "$db"' in script
    assert 'neo4j-admin database check "$db"' in script


def test_restore_can_read_the_artifacts_and_unpack_beside_them() -> None:
    """The image runs as uid 7474 and neo4j-admin unpacks into the artifact's own folder."""
    script = _script("restore_test_command")
    steps = [
        'chmod -R a+rX "$t/l9-backup"',  # the artifact folder only: "$t" itself stays private
        '-v "$t/l9-backup":/backups:ro',
        "cp /backups/$db-*.backup /tmp/",
        "neo4j-admin database restore",
    ]
    positions = [script.find(step) for step in steps]
    assert -1 not in positions, dict(zip(steps, positions, strict=True))
    assert positions == sorted(positions)


@pytest.mark.parametrize(
    ("artifacts", "accepted"),
    [
        (["neo4j", "plasticos", "l9-ops"], True),
        (["neo4j", "plasticos"], False),
        (["neo4j", "l9-ops"], False),
        (["plasticos", "l9-ops"], False),
    ],
)
def test_archive_check_refuses_a_missing_database(tmp_path: Path, artifacts: list[str], accepted: bool) -> None:
    """Run the contract's own archive check over a real archive."""
    folder = tmp_path / "l9-backup"
    folder.mkdir()
    for artifact in artifacts:
        (folder / f"{artifact}-2026-01-02T03-04-05.backup").write_text("x", encoding="utf-8")
    archive = tmp_path / "backup.tar.gz"
    subprocess.run(["tar", "-czf", str(archive), "-C", str(tmp_path), "l9-backup"], check=True)  # noqa: S603, S607
    check = re.search(r"for db in .*?; done", _script("verify_command"), flags=re.DOTALL)
    assert check is not None
    result = subprocess.run(  # noqa: S603
        ["sh", "-c", f'set -eu; f="$1"; {check.group(0)}', "sh", str(archive)],  # noqa: S607
        check=False,
    )
    assert (result.returncode == 0) is accepted


@pytest.mark.parametrize(
    ("dump", "accepted"),
    [("--\n-- PostgreSQL database dump complete\n--\n\n", True), ("CREATE TABLE packet_store (", False), (None, False)],
)
def test_archive_check_refuses_an_unfinished_packet_store_dump(
    tmp_path: Path, dump: str | None, accepted: bool
) -> None:
    folder = tmp_path / "l9-backup"
    folder.mkdir()
    if dump is not None:
        (folder / "packet_store.sql").write_text(dump, encoding="utf-8")
    archive = tmp_path / "backup.tar.gz"
    subprocess.run(["tar", "-czf", str(archive), "-C", str(tmp_path), "l9-backup"], check=True)  # noqa: S603, S607
    (check,) = [line for line in _script("verify_command").splitlines()[-1].split("; ") if "packet_store.sql" in line]
    result = subprocess.run(  # noqa: S603
        ["sh", "-c", f'set -eu; f="$1"; {check}', "sh", str(archive)],  # noqa: S607
        check=False,
        stderr=subprocess.DEVNULL,
    )
    assert (result.returncode == 0) is accepted
    assert check.strip().removeprefix('gzip -dc "$f"') in _script("command")


@pytest.mark.parametrize("target", ["production", "staging"])
def test_the_deployment_brings_the_graph_a_target_needs(target: str) -> None:
    """C2 starts empty and nobody sets it up by hand (l9-deploy ADR 0014, 0022, 0024).

    test_deployment_staging.py runs the probe and the backup against the container named here.
    """
    profile = yaml.safe_load((ROOT / ".l9" / "deployment.yaml").read_text(encoding="utf-8"))
    prerequisites = profile["targets"][target]["host"]["prerequisites"]
    graph, _ = prerequisites["containers"]
    environment = profile["runtime"]["environment"]
    data, password = graph["mounts"]
    assert {"name": data["source"]} in prerequisites["volumes"]
    assert [password["source"]] == [secret["path"] for secret in prerequisites["secret_files"]]
    assert graph["image"].split("@")[1] in _script("restore_test_command")
    assert graph["bootstrap"]["password_env"] == "NEO4J_PASSWORD"
    assert DATABASES.split() == [environment["NEO4J_DATABASE"], *graph["bootstrap"]["databases"]]
    packs, *others = prerequisites["directories"]
    published = [folder for folder in others if not folder["path"].startswith(FOLDER)]
    (mounted,) = profile["targets"][target].get("runtime", profile["runtime"])["volumes"]
    assert (mounted["source"], mounted["target"]) == (packs["path"], environment["DOMAINS_ROOT"])
    # Any other folder belongs to the pack the contract carries, inside the mounted root.
    assert all(folder["path"].startswith(packs["path"] + "/") for folder in published)
