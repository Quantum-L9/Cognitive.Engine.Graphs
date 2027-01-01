"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-deploy, packet-store, postgres]
owner: engine-team
status: active
--- /L9_META ---

Each target of the deployment contract brings a PostgreSQL for the PacketStore, in which CEG's
login owns nothing, and which changes nothing while the closed-loop flags are off.
"""

from __future__ import annotations

import base64
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.declare_packet_store import CONTRACT, FOLDER, ROOT, SOURCES, declare

pytestmark = pytest.mark.unit

TEXT = CONTRACT.read_text(encoding="utf-8")
PROFILE: dict[str, Any] = yaml.safe_load(TEXT)
SCRIPT = (ROOT / "scripts" / "postgres-init" / "start_packet_store.sh").read_text(encoding="utf-8")
FILES = {Path(source).name: (ROOT / source).read_bytes() for source in SOURCES}


def _store(target: str) -> tuple[dict[str, Any], dict[str, Any]]:
    prerequisites = PROFILE["targets"][target]["host"]["prerequisites"]
    return prerequisites, prerequisites["containers"][1]


def test_the_contract_carries_this_repositorys_schema_and_scripts() -> None:
    """On a failure run ``python tools/declare_packet_store.py``: the host would get older files."""
    assert declare(TEXT, FILES) == TEXT


def test_a_changed_schema_gives_the_container_another_mount() -> None:
    """l9-deploy recreates a container whose mounts changed, and its start applies the schema."""
    changed = yaml.safe_load(declare(TEXT, {**FILES, "packet_store.sql": b"-- changed\n"}))
    for target in ("production", "staging"):
        before, after = (
            contract["targets"][target]["host"]["prerequisites"]["containers"][1]["mounts"][2]["source"]
            for contract in (PROFILE, changed)
        )
        assert before != after
    placed = {
        file["path"]: base64.b64decode(file["content_base64"])
        for file in changed["targets"]["staging"]["host"]["prerequisites"]["files"]
    }
    assert placed[f"{after}/packet_store.sql"] == b"-- changed\n"
    assert set(FILES) == {path.rpartition("/")[2] for path in placed if path.startswith(after)}


def test_a_contract_without_the_files_is_refused() -> None:
    with pytest.raises(ValueError, match="exactly once, found 0"):
        declare("targets: {}\n", FILES)


@pytest.mark.parametrize("target", ["production", "staging"])
def test_the_container_reads_its_own_volumes_and_the_declared_files(target: str) -> None:
    prerequisites, store = _store(target)
    data, settings, files = store["mounts"]
    name = store["name"]
    assert store["command"] == ["bash", f"{files['target']}/start_packet_store.sh", name]
    assert (data["source"], settings["source"]) == (f"{name}-data", f"{name}-settings")
    assert {data["source"], settings["source"]} <= {volume["name"] for volume in prerequisites["volumes"]}
    assert files["read_only"] is True
    assert files["source"].startswith(f"{FOLDER}/")
    assert files["source"] in {folder["path"] for folder in prerequisites["directories"]}
    assert store["memory_mb"] == 512
    image = re.search(r"image: postgres:16[\w.-]*(@sha256:\w+)", (ROOT / "docker-compose.prod.yml").read_text())
    assert image is not None
    assert store["image"] == f"postgres{image.group(1)}"


@pytest.mark.parametrize("target", ["production", "staging"])
def test_the_connection_string_goes_to_the_script_and_makes_no_owner(target: str) -> None:
    """l9-deploy's ``postgresql-database`` bootstrap would make CEG's login own the database."""
    bootstrap = _store(target)[1]["bootstrap"]
    assert bootstrap == {
        "kind": "runtime-environment",
        "file": "/run/l9/settings/environment",
        "keys": ["PACKET_STORE_DSN"],
    }
    assert f"settings={bootstrap['file']}\n" in SCRIPT
    assert "OWNER TO" not in SCRIPT + FILES["02_ceg_app_role.sh"].decode()


def test_the_database_changes_nothing_until_an_operator_turns_it_on() -> None:
    """No flag and no address in the contract, and no release refused because this server is down."""
    pinned = PROFILE["runtime"]["environment"]
    # Names the evaluation an outcome answers, in the graph. It stores nothing in this database (#986).
    others = set(pinned) - {"OUTCOME_EVALUATION_BINDING_ENABLED"}
    assert not {name for name in others if name.startswith(("PACKET_STORE", "POSTGRES", "OUTCOME", "FEEDBACK"))}
    assert set(PROFILE["services"]) == {"neo4j"}


@pytest.mark.parametrize(
    ("dsn", "fault"),
    [
        ("postgresql://ceg_app:{p}@ceg-postgres:5432/packet_store", None),
        ("postgresql://ceg_app:{p}@ceg-staging-postgres:5432/packet_store", "must be"),
        ("postgresql://postgres:{p}@ceg-postgres:5432/packet_store", "must be"),
        ("postgresql://ceg_app:{p}@ceg-postgres:5432/postgres", "must be"),
        ("postgresql://ceg_app:short@ceg-postgres:5432/packet_store", "32 to 128"),
        ("postgresql://ceg_app:{p}'@ceg-postgres:5432/packet_store", "32 to 128"),
    ],
)
def test_the_start_script_accepts_only_its_own_connection_string(dsn: str, fault: str | None) -> None:
    """Run the script's own check. A refusal never repeats the password."""
    password = "p" * 40
    check = SCRIPT[SCRIPT.index('head="') : SCRIPT.index("unset PACKET_STORE_DSN")]
    result = subprocess.run(  # noqa: S603
        ["bash", "-c", f'give_up() {{ echo "$1"; exit 1; }}\n{check}', "bash", "ceg-postgres"],  # noqa: S607
        env={
            "PATH": "/usr/bin:/bin",
            "PACKET_STORE_DSN": dsn.format(p=password),
            "CEG_APP_DB_USER": "ceg_app",
            "POSTGRES_DB": "packet_store",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is (fault is None)
    assert (fault or "") in result.stdout
    assert password not in result.stdout + result.stderr
    assert "short" not in result.stdout + result.stderr
