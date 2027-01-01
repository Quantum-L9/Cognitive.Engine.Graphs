"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-deploy, staging]
owner: engine-team
status: active
--- /L9_META ---

One deployment contract serves staging and production on one host, and neither reaches the other's.

The probes and backup commands run here are the contract's own text, rendered the way l9-deploy
renders it: ``{container}`` is replaced in a probe, ``str.format_map`` runs on a backup command.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.settings import Settings
from tools.declare_domain_pack import PACK_ROOTS

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PROFILE: dict[str, Any] = yaml.safe_load((ROOT / ".l9" / "deployment.yaml").read_text(encoding="utf-8"))
WORKFLOW: dict[Any, Any] = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "l9-release.yml").read_text(encoding="utf-8")
)

ENVIRONMENTS = ("production", "staging")
CONTAINER = {
    "production": "cognitive-engine-graphs-app-1",
    "staging": "cognitive-engine-graphs-staging-app-1",
}
# Each target declares its graph, then its PacketStore; a renamed one must be renamed everywhere.
DATABASE, PACKET_STORE = (
    {env: PROFILE["targets"][env]["host"]["prerequisites"]["containers"][place]["name"] for env in ENVIRONMENTS}
    for place in (0, 1)
)
GATE = {"production": "constellation-gate-app-1", "staging": "constellation-gate-staging-app-1"}
ADDRESSES = {
    env: {"NEO4J_URI": f"bolt://{DATABASE[env]}:7687", "GATE_URL": f"http://{GATE[env]}:9000"} for env in ENVIRONMENTS
}

LIVENESS = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/v1/health', timeout=5)"
# What a production container was given when the contract itself held the two addresses.
PRODUCTION_SETTINGS = {
    "L9_CHASSIS": "sdk",
    "L9_NODE_NAME": "graph",
    "L9_GATE_NODE_NAME": "gate",
    "GATE_URL": "http://constellation-gate-app-1:9000",
    "GATE_REGISTRATION_ENABLED": "false",
    "L9_REQUIRE_SIGNATURE": "true",
    "L9_ENFORCE_GATE_ONLY_INGRESS": "true",
    "HOST": "0.0.0.0",
    "API_PORT": "8000",
    "NEO4J_URI": "bolt://cognitive-engine-graphs-neo4j:7687",
    "NEO4J_USERNAME": "neo4j",
    "NEO4J_DATABASE": "neo4j",
    "L9_WAIT_FOR_NEO4J": "true",
    "DOMAINS_ROOT": "/app/domains",
    "DOMAIN_PACK_RECEIPTS_ENABLED": "true",
    "TENANT_ALLOWLIST": "plasticos,l9-ops",
    "AUTO_CREATE_DOMAIN_DATABASE": "true",
    "MATCH_PARAMETER_GROUPS_ENABLED": "true",
    "MATCH_FACT_STATUS_ENABLED": "false",
    "MATCH_FACT_STATUS_LIMIT": "50",
    "SYNC_STALE_ROW_GUARD_ENABLED": "false",
    "RELATIONSHIP_WITHDRAWAL_ENABLED": "false",
    "WITHDRAWN_EDGES_EXCLUDED_ENABLED": "false",
    "MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED": "false",
    "MATCH_KNOWNNESS_ABSTAIN_ENABLED": "false",
    "DOMAIN_SETTING_OVERRIDES": '{"l9-ops": {"RELATIONSHIP_WITHDRAWAL_ENABLED": true,'
    ' "WITHDRAWN_EDGES_EXCLUDED_ENABLED": true, "SYNC_STALE_ROW_GUARD_ENABLED": true,'
    ' "MATCH_FACT_STATUS_ENABLED": true, "SYNC_LINE_PROVENANCE_MARKER_ENABLED": false}}',
    # l9-ops feed-verification loop: match answers carry match_id/evaluation
    # coordinates so verify verdicts bind to the match (CG #2542 producer).
    "OUTCOME_EVALUATION_BINDING_ENABLED": "true",
    "MATCH_EVALUATION_COORDINATES_ENABLED": "true",
}


def _probe(probe: dict[str, Any], env: str) -> list[str]:
    return [part.replace("{container}", CONTAINER[env]) for part in probe["command"]]


def _backup(name: str, env: str) -> list[str]:
    values = {"project": PROFILE["project"]["id"], "environment": env, "request_id": "req-1"}
    return [part.format_map(values) for part in PROFILE["backup"][name]]


# --- targets and settings -------------------------------------------------------------------------


def test_staging_is_production_with_its_own_secrets_and_databases() -> None:
    """Same server, host key, image and settings; the containers, volumes, packs and password file are its own.

    Both declare the same two packs, byte for byte: what staging qualified is what production gets.
    """
    targets = PROFILE["targets"]
    packs = {}
    for env, root in PACK_ROOTS.items():
        prerequisites = targets[env]["host"]["prerequisites"]
        packs[env] = {
            item["path"].removeprefix(f"{root}/"): (item["sha256"], item["content_base64"])
            for item in prerequisites["files"]
            if item["path"].startswith(f"{root}/")
        }
    assert packs["production"] == packs["staging"]
    # l9-ops 0.12.0-reviewed (CEG #979 pack, Gate A approval on PR #979):
    # the served revision's directory is its own sha256.
    signed = "55b6369d1f1e72ab61d592e13d2da8b57329c4f0ee25258f791ac4467bc52835"
    assert packs["production"][f"l9-ops/revisions/{signed}/spec.yaml"][0] == signed
    assert {path.split("/")[0] for path in packs["production"]} == {"plasticos", "l9-ops"}
    assert set(targets) == set(ENVIRONMENTS)
    own = {"secrets_environment": "staging", "runtime": targets["staging"]["runtime"]}
    production = json.dumps({**targets["production"], **own})
    production = production.replace(PACK_ROOTS["production"], PACK_ROOTS["staging"])
    for names in (DATABASE, PACKET_STORE):
        assert names["staging"] != names["production"]
        production = production.replace(names["production"], names["staging"])
    assert targets["staging"] == json.loads(production)
    (shared,), (mounted,) = PROFILE["runtime"]["volumes"], targets["staging"]["runtime"]["volumes"]
    assert "runtime" not in targets["production"]
    assert shared["source"] == PACK_ROOTS["production"]
    assert mounted == {**shared, "source": PACK_ROOTS["staging"]}
    assert targets["production"]["secrets_environment"] == "prod"
    assert targets["production"]["allowed_source_refs"] == ["refs/tags/v*"]
    assert targets["production"]["ingress"] == {"mode": "none", "hostnames": []}


def test_production_container_gets_exactly_these_settings() -> None:
    """The contract's values outrank the secret store, so the two addresses must be absent here."""
    pinned = PROFILE["runtime"]["environment"]
    assert not set(pinned) & set(ADDRESSES["production"])
    assert {**ADDRESSES["production"], **pinned} == PRODUCTION_SETTINGS


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_the_secret_store_cannot_decide_whether_old_or_withdrawn_facts_count(
    env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A store that sets all five the other way, then the contract over it, as l9-deploy renders them."""
    approved = {
        "MATCH_FACT_STATUS_ENABLED": False,
        "MATCH_FACT_STATUS_LIMIT": 50,
        "SYNC_STALE_ROW_GUARD_ENABLED": False,
        "RELATIONSHIP_WITHDRAWAL_ENABLED": False,
        "WITHDRAWN_EDGES_EXCLUDED_ENABLED": False,
    }
    store = {name: "7" if name.endswith("_LIMIT") else "true" for name in approved}
    assert "environment" not in PROFILE["targets"][env].get("runtime", {})
    for name, value in {**store, **PROFILE["runtime"]["environment"]}.items():
        if name in approved:
            monkeypatch.setenv(name, value)
    settings = Settings(_env_file=None)
    assert {name: getattr(settings, name.lower()) for name in approved} == approved


def test_staging_text_names_no_production_container_or_folder() -> None:
    rendered = json.dumps(
        [
            PROFILE["runtime"],
            PROFILE["targets"]["staging"],
            *(_probe(probe, "staging") for probe in (PROFILE["health"]["startup"], PROFILE["health"]["post_deploy"])),
            _probe(PROFILE["services"]["neo4j"]["probe"], "staging"),
            *(_backup(name, "staging") for name in ("command", "verify_command", "restore_test_command")),
        ]
    )
    assert "constellation-gate" not in rendered.replace("constellation-gate-staging", "")
    # The project-wide volume names production's folder; staging's own entry takes its place (l9-deploy ADR 0033).
    assert rendered.count(PACK_ROOTS["production"] + '"') == 1
    assert PACK_ROOTS["production"] + "/" not in rendered
    assert DATABASE["production"] not in rendered
    assert PACKET_STORE["production"] not in rendered
    assert CONTAINER["production"] not in rendered
    assert "/production" not in rendered


# --- probes ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("env", ENVIRONMENTS)
@pytest.mark.parametrize("name", ["startup", "post_deploy"])
def test_liveness_probe_asks_the_container_being_deployed(name: str, env: str) -> None:
    assert _probe(PROFILE["health"][name], env) == ["docker", "exec", CONTAINER[env], "python", "-c", LIVENESS]


def _run_database_probe(env: str, settings: dict[str, str], *, listening: bool = True) -> tuple[int, str, str]:
    """Run the probe's own text in a Python that records the connection instead of making it."""
    docker, verb, container, python, flag, text = _probe(PROFILE["services"]["neo4j"]["probe"], env)
    assert (docker, verb, container, python, flag) == ("docker", "exec", CONTAINER[env], "python", "-c")
    connect = "sys.stdout.write(f'connect {address[0]} {address[1]}')" if listening else "raise ConnectionRefusedError"
    network = (
        "import socket, sys\n"
        "def _connect(address, timeout):\n"
        f"    {connect}\n"
        "    return socket.socket()\n"
        "socket.create_connection = _connect\n"
    )
    clean = {key: value for key, value in os.environ.items() if key not in ADDRESSES["production"]}
    result = subprocess.run(  # noqa: S603 -- the contract's own probe under this interpreter
        [sys.executable, "-c", network + text],
        env={**clean, **settings},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_database_probe_passes_with_this_environments_addresses(env: str) -> None:
    assert _run_database_probe(env, ADDRESSES[env]) == (0, f"connect {DATABASE[env]} 7687", "")


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_database_probe_fails_when_the_database_does_not_answer(env: str) -> None:
    code, _, error = _run_database_probe(env, ADDRESSES[env], listening=False)
    assert code != 0
    assert "ConnectionRefusedError" in error


@pytest.mark.parametrize("env", ENVIRONMENTS)
@pytest.mark.parametrize("name", ["NEO4J_URI", "GATE_URL"])
@pytest.mark.parametrize("fault", ["missing", "empty", "other environment"])
def test_database_probe_refuses_an_address_that_is_not_this_environments(name: str, env: str, fault: str) -> None:
    other = next(candidate for candidate in ENVIRONMENTS if candidate != env)
    settings = dict(ADDRESSES[env])
    if fault == "missing":
        del settings[name]
    else:
        settings[name] = "" if fault == "empty" else ADDRESSES[other][name]
    hosts = DATABASE if name == "NEO4J_URI" else GATE
    found = hosts[other] if fault == "other environment" else "None"
    assert _run_database_probe(env, settings) == (1, "", f"{name} must name the host {hosts[env]}, found {found}")


@pytest.mark.parametrize(
    "address",
    ["bolt://neo4j:hunter2@elsewhere:7687", "bolt://neo4j:hunter2@[broken", "bolt://elsewhere:hunter2"],
)
def test_database_probe_never_prints_an_address(address: str) -> None:
    code, output, error = _run_database_probe("staging", {**ADDRESSES["staging"], "NEO4J_URI": address})
    assert (code, output) == (1, "")
    assert error.startswith(f"NEO4J_URI must name the host {DATABASE['staging']}, found ")
    assert "hunter2" not in error


# --- backup ---------------------------------------------------------------------------------------

_FAKE_DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "$DOCKER_LOG"
[ "$1" != cp ] || tar -c -C "$ARTIFACTS" l9-backup
"""


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_backup_addresses_only_this_environments_databases(tmp_path: Path, env: str) -> None:
    """Run the contract's backup and verify scripts with a docker that records what it is asked."""
    tools, artifacts, calls = tmp_path / "bin", tmp_path / "artifacts", tmp_path / "docker.log"
    (artifacts / "l9-backup").mkdir(parents=True)
    for database in ("neo4j", "plasticos", "l9-ops"):
        (artifacts / "l9-backup" / f"{database}-2026-01-02T03-04-05.backup").write_text("x", encoding="utf-8")
    (artifacts / "l9-backup" / "packet_store.sql").write_text(
        "-- PostgreSQL database dump complete\n", encoding="utf-8"
    )
    tools.mkdir()
    (tools / "docker").write_text(_FAKE_DOCKER, encoding="utf-8")
    (tools / "l9-backup-verify").write_text('#!/bin/sh\nsha256sum -c "$1.sha256"\n', encoding="utf-8")
    for tool in tools.iterdir():
        tool.chmod(0o755)

    def run(name: str) -> str:
        command = [
            part.replace("/srv/l9/", f"{tmp_path}/").replace("/usr/local/sbin/", f"{tools}/")
            for part in _backup(name, env)
        ]
        return subprocess.run(  # noqa: S603 -- the contract's own script against a recording docker
            command,
            env={"PATH": f"{tools}:{os.environ['PATH']}", "DOCKER_LOG": str(calls), "ARTIFACTS": str(artifacts)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    archive = tmp_path / "backups" / "cognitive-engine-graphs" / env / "req-1.tar.gz"
    assert run("command") == f"{archive}\n"
    server = DATABASE[env]
    asked = calls.read_text(encoding="utf-8").splitlines()
    # The two ends of the dump's pipe start together, so either may be recorded first.
    asked[3:5] = sorted(asked[3:5])
    assert asked == [
        f"exec {server} rm -rf /tmp/l9-backup",
        f"exec {server} mkdir -p /tmp/l9-backup",
        f"exec {server} neo4j-admin database backup --to-path=/tmp/l9-backup neo4j plasticos l9-ops",
        f"exec -i {server} sh -c cat > /tmp/l9-backup/packet_store.sql",
        f"exec {PACKET_STORE[env]} pg_dump --no-owner --no-privileges -U postgres -d packet_store",
        f"cp {server}:/tmp/l9-backup -",
        f"exec {server} rm -rf /tmp/l9-backup",
    ]
    assert run("verify_command") == f"{archive}: OK\n"


# --- release workflow -----------------------------------------------------------------------------


def test_release_workflow_offers_every_target() -> None:
    dispatch = WORKFLOW[True]["workflow_dispatch"]  # YAML 1.1 reads the key `on` as true
    assert dispatch["inputs"]["environment"]["options"] == list(PROFILE["targets"])


@pytest.mark.parametrize("env", ENVIRONMENTS)
@pytest.mark.parametrize(
    ("ref", "accepted"),
    [
        ("refs/tags/v1.2.3", True),
        ("refs/heads/main", False),
        ("refs/heads/v1.2.3", False),
        ("refs/tags/v1.2.3-rc.1", False),
    ],
)
def test_release_needs_a_version_tag_for_every_target(env: str, ref: str, accepted: bool) -> None:
    (step,) = WORKFLOW["jobs"]["source"]["steps"]
    result = subprocess.run(  # noqa: S603
        ["bash", "-c", step["run"]],  # noqa: S607
        env={"PATH": os.environ["PATH"], "TARGET": env, "GITHUB_REF": ref},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is accepted
    assert accepted or f"a {env} release" in result.stderr
