"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, l9-ops, plasticos, isolation, qualification]
owner: engine-team
status: active
--- /L9_META ---

One CEG over the two domains production serves, on a real Neo4j: the packs it loads, the settings it starts with and
what its databases hold. Used by the domain qualification (lane CEG-DOMAIN-QUALIFY). Reads packs; changes none.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
from collections.abc import AsyncIterator, Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT, REPO_ROOT

L9_OPS, PLASTICOS = "l9-ops", "plasticos"
CURRENTNESS = (
    "relationship_withdrawal_enabled",
    "withdrawn_edges_excluded_enabled",
    "sync_stale_row_guard_enabled",
    "match_fact_status_enabled",
)
ALL_ON = {name.upper(): True for name in CURRENTNESS}  # one domain's entry in DOMAIN_SETTING_OVERRIDES
REVIEWED_0_12 = "55b6369d1f1e72ab61d592e13d2da8b57329c4f0ee25258f791ac4467bc52835"  # PACK-REVIEW-0.12.0.md
GAMMA = "repo:synthetic-org/gamma"
PER_CALL = {"query_id", "execution_time_ms", "match_id", "evaluation"}  # new in every answer


def reviewed_0_12() -> bytes:
    """The bytes PACK-REVIEW-0.12.0.md asks a reviewer to approve, built as it says."""
    data = (DESIGN_PACKS_ROOT / L9_OPS / "spec.yaml").read_bytes()
    for old, new in {
        b"\n  version: 0.12.0-proposed\n": b"\n  version: 0.12.0-reviewed\n",
        b'\n# "-proposed" is deliberate and must not be relabelled reviewed/production.\n': (
            b'\n# "-reviewed" means a named reviewer approved these exact bytes; see its receipt.\n'
        ),
    }.items():
        assert data.count(old) == 1
        data = data.replace(old, new)
    assert hashlib.sha256(data).hexdigest() == REVIEWED_0_12
    return data


def two_loads(folder: Path) -> tuple[Any, Any]:
    """Two lowered loads of three invented repositories; the second states fewer relations and ends the first's."""
    from tests.integration.test_l9_ops_currentness import _lower
    from tests.unit.test_lower_topology_packets import ALPHA, BETA, CAP_CMD, CAP_UNRECORDED

    folder.mkdir()
    offered = [CAP_CMD, CAP_UNRECORDED]
    first: dict[str, dict[str, Any]] = {
        name: {"provides": offered, "refers_to_beta_at": (3, 9)} for name in (ALPHA, GAMMA)
    }
    second: dict[str, dict[str, Any]] = {
        ALPHA: {"provides": [CAP_CMD], "refers_to_beta_at": (3,)},
        BETA: {"provides": [CAP_CMD]},
        GAMMA: {"provides": [CAP_UNRECORDED]},
    }
    earlier = _lower(folder, 10, {**first, BETA: {"provides": offered}})
    return earlier, _lower(folder, 11, second, earlier)


def design(domain: str) -> bytes:
    return (DESIGN_PACKS_ROOT / domain / "spec.yaml").read_bytes()


def _profile() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((REPO_ROOT / ".l9/deployment.yaml").read_text(encoding="utf-8"))
    return loaded


def deployed(domain: str) -> bytes:
    """The pack production declares for *domain*: the approved bytes in the deployment contract."""
    files = _profile()["targets"]["production"]["host"]["prerequisites"]["files"]
    (pack,) = [f for f in files if f"/domains/{domain}/revisions/" in f["path"] and f["path"].endswith("/spec.yaml")]
    data = base64.b64decode(pack["content_base64"])
    assert hashlib.sha256(data).hexdigest() == pack["sha256"]
    return data


def deployed_switches() -> dict[str, bool]:
    """The on/off settings the deployment contract gives the running CEG, by their name in ``Settings``."""
    from engine.config.settings import Settings

    given = _profile()["runtime"]["environment"]
    # Receipts and database creation belong to the host; here the packs lie in a plain directory.
    left_out = ("domain_pack_receipts_enabled", "auto_create_domain_database")
    return {
        name.lower(): value == "true"
        for name, value in given.items()
        if value in ("true", "false") and name.lower() in Settings.model_fields and name.lower() not in left_out
    }


@contextlib.asynccontextmanager
async def running(
    graph_driver: Any,
    container: Mapping[str, str],
    root: Path,
    packs: Mapping[str, bytes],
    *,
    switches: Mapping[str, Any] | None = None,
    fresh: bool = True,
) -> AsyncIterator[Any]:
    """CEG started the way the process starts it, over *packs*, with the deployed settings and *switches* on top."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    for domain, data in packs.items():
        (root / domain).mkdir(parents=True, exist_ok=True)
        (root / domain / "spec.yaml").write_bytes(data)
        if fresh:
            await empty(graph_driver, domain)
    values: dict[str, Any] = {
        "neo4j_uri": container["uri"],
        "neo4j_username": container["user"],
        "neo4j_password": container["password"],
        "domains_root": root,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
    }
    with pytest.MonkeyPatch.context() as patch:
        for name, value in (values | deployed_switches() | dict(switches or {})).items():
            patch.setattr(settings, name, value)
        get_state().reset()
        lifecycle = GraphLifecycle()
        try:
            await lifecycle.startup()
            yield lifecycle
        finally:
            await lifecycle.shutdown()
            get_state().reset()


async def empty(graph_driver: Any, domain: str) -> None:
    cypher = f"CREATE OR REPLACE DATABASE `{domain}` WAIT"
    await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")


async def stored(graph_driver: Any, domain: str, *, without: Iterable[str] = ()) -> list[str]:
    """Every node and relationship of *domain* by content, each relationship with its two ends, in one order."""
    dropped = set(without)
    rows = await graph_driver.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS k, properties(n) AS p, null AS a, null AS b UNION ALL "
        "MATCH (a)-[r]->(b) RETURN [type(r)] AS k, properties(r) AS p, properties(a) AS a, properties(b) AS b",
        parameters={},
        database=domain,
    )

    def plain(value: Any) -> Any:
        return {k: v for k, v in value.items() if k not in dropped} if isinstance(value, dict) else value

    return sorted(json.dumps([row["k"], *(plain(row[x]) for x in "pab")], sort_keys=True, default=str) for row in rows)


async def last_write(graph_driver: Any, domain: str) -> int:
    """The id of the newest transaction committed to *domain*. Equal before and after: nothing was written."""
    cypher = "SHOW DATABASE $name YIELD name, lastCommittedTxn"
    rows = await graph_driver.execute_query(cypher=cypher, parameters={"name": domain}, database="system")
    return int(rows[0]["lastCommittedTxn"])


def comparable(answer: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in answer.items() if k not in PER_CALL}
