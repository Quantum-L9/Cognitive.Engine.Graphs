"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, action-graph, neo4j, fixtures]
owner: engine-team
status: active
--- /L9_META ---

Real-Neo4j harness for the AG-SLICE-1 Action Graph witnesses.

Disposable graph only: the session's testcontainers Neo4j (``tests/conftest.py``
``neo4j_container``), in two per-tenant databases this harness creates,
``action-proof`` and ``action-proof-b``. Every test ends with ``DETACH DELETE``
of both. Never set ``NEO4J_TEST_URI`` to a database holding business data;
``claim_database`` refuses (and deletes nothing) when either database already exists
and holds any node. The claim is a guard against data left in a database, not a
lease: two concurrent runs against one shared Neo4j are out of contract (each run
needs its own disposable instance, as the default testcontainer gives it).

The pack for ``action-proof`` is served from a temporary root holding the
*exact bytes* of ``tests/fixtures/action_graph/action-proof/spec.yaml``. Variants
(the second tenant, an optional traversal) are derived in memory and are named
where a test uses them.

``RecordingDriver`` delegates every call to the real ``GraphDriver`` and keeps
the Cypher, bound parameters and database of each ``execute_query``, so each
witness can assert on — and, with ``AG_EVIDENCE_DIR`` set, write out — the
compiled match it actually ran.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import platform
import re
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest_asyncio
import yaml

from tests.fixtures.action_graph.producer import DIRECTION, DOMAIN_ID, SPEC_PATH

if TYPE_CHECKING:
    import pytest

TENANT_A = DOMAIN_ID
TENANT_B = "action-proof-b"
TENANTS = (TENANT_A, TENANT_B)


class RecordingDriver:
    """Transparent proxy over ``GraphDriver`` that records ``execute_query`` calls."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.calls: list[dict[str, Any]] = []

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> list[Any]:
        self.calls.append({"cypher": cypher, "parameters": dict(parameters or {}), "database": database})
        return await self._inner.execute_query(cypher=cypher, parameters=parameters, database=database)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def pack_variant(domain_id: str = TENANT_A, mutate: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """The fixture pack as a mapping, re-identified for ``domain_id`` and optionally mutated."""
    raw = copy.deepcopy(yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8")))
    raw["domain"]["id"] = domain_id
    for capability in raw.get("capabilities") or []:
        capability["allowed_subjects"] = [domain_id]
    if mutate is not None:
        mutate(raw)
    return raw


class ActionWorld:
    """Handler-level access to the served action-proof tenants."""

    def __init__(self, root: Path, driver: Any) -> None:
        self.root = root
        self.driver = driver
        self.recorder = RecordingDriver(driver)
        self.evidence: list[dict[str, Any]] = []

    def serve(self, mutate_a: Callable[[dict[str, Any]], None] | None = None) -> None:
        """Serve tenant A (exact fixture bytes unless ``mutate_a``) and tenant B (re-identified copy)."""
        from engine.config.loader import DomainPackLoader
        from engine.handlers import init_dependencies
        from engine.state import get_state

        a_dir = self.root / TENANT_A
        a_dir.mkdir(exist_ok=True)
        if mutate_a is None:
            (a_dir / "spec.yaml").write_bytes(SPEC_PATH.read_bytes())
        else:
            (a_dir / "spec.yaml").write_text(yaml.safe_dump(pack_variant(TENANT_A, mutate_a), sort_keys=False))
        b_dir = self.root / TENANT_B
        b_dir.mkdir(exist_ok=True)
        (b_dir / "spec.yaml").write_text(yaml.safe_dump(pack_variant(TENANT_B), sort_keys=False))
        get_state().reset()
        init_dependencies(self.recorder, DomainPackLoader(config_path=str(self.root)))

    async def sync(self, entity_type: str, batch: list[dict[str, Any]], tenant: str = TENANT_A) -> dict[str, Any]:
        from engine.handlers import handle_sync

        result = await handle_sync(tenant, {"entity_type": entity_type, "batch": batch})
        assert result.get("status") in ("ok", "success"), result
        return result

    async def match(
        self, context_id: str, account_id: str, *, tenant: str = TENANT_A, top_n: int = 20, label: str = ""
    ) -> list[dict[str, Any]]:
        """Rows in returned order. The executed match Cypher is recorded as evidence."""
        payload = {
            "query": {"context_id": context_id, "account_id": account_id},
            "match_direction": DIRECTION,
            "top_n": top_n,
        }
        result = await self.match_payload(payload, tenant=tenant, label=label)
        return list(result["candidates"])

    async def match_payload(
        self, payload: dict[str, Any], *, tenant: str = TENANT_A, label: str = ""
    ) -> dict[str, Any]:
        """The whole ``handle_match`` response for ``payload`` (legacy or contract-versioned).

        The executed match Cypher, its parameters and the observed rows are kept as
        evidence; ``last_match`` and ``last_response`` hold the latest call.
        """
        from engine.handlers import handle_match

        before = len(self.recorder.calls)
        result = await handle_match(tenant, copy.deepcopy(payload))
        executed = [c for c in self.recorder.calls[before:] if "MATCH (candidate:" in c["cypher"]]
        # AG-04R GAP-3: with its flag on, one gate-exclusion diagnostic follows the match.
        diagnostics = [c for c in executed if "AS per_row" in c["cypher"]]
        matches = [c for c in executed if c not in diagnostics]
        assert len(matches) == 1, executed
        assert len(diagnostics) <= 1, diagnostics
        self.last_match = matches[0]
        self.last_diagnostic = diagnostics[0] if diagnostics else None
        self.last_response = result
        rows = list(result["candidates"])
        self.evidence.append(
            {
                "label": label,
                "tenant": tenant,
                # The bytes actually served for this tenant at this match (a variant when ``serve(mutate_a=...)``).
                "served_spec_sha256": hashlib.sha256((self.root / tenant / "spec.yaml").read_bytes()).hexdigest(),
                "request": payload,
                "database": matches[0]["database"],
                "cypher": matches[0]["cypher"],
                "parameters": matches[0]["parameters"],
                "observed": [
                    {
                        "action_id": row["candidate"].get("action_id"),
                        "score": row.get("score"),
                        "dimension_scores": row.get("dimension_scores"),
                        "dimension_known": row.get("dimension_known"),
                    }
                    for row in rows
                ],
            }
        )
        if self.last_diagnostic is not None:
            # AG-04R GAP-3: the gate-exclusion diagnostic, so the excluded rows replay on their own.
            self.evidence[-1]["diagnostic"] = {
                "database": self.last_diagnostic["database"],
                "cypher": self.last_diagnostic["cypher"],
                "parameters": self.last_diagnostic["parameters"],
                "observed": [
                    {
                        "action_id": row["candidate"].get("action_id"),
                        "failed_gates": [gate["gate_id"] for gate in row.get("failed_gates", [])],
                    }
                    for row in rows
                    if row.get("eligible") is False and row.get("failed_gates")
                ],
            }
        return result

    async def read(self, cypher: str, params: dict[str, Any] | None = None, tenant: str = TENANT_A) -> list[Any]:
        """Observation query (never a write)."""
        return await self.driver.execute_query(cypher=cypher, parameters=params or {}, database=tenant)

    async def seed(self, cypher: str, params: dict[str, Any] | None = None, tenant: str = TENANT_A) -> None:
        """DIRECT SEEDING — focused evaluation tests only, never materialization evidence."""
        await self.driver.execute_write(cypher=cypher, parameters=params or {}, database=tenant)


class ForeignDatabaseError(RuntimeError):
    """A database this harness would wipe already exists and holds data it did not write."""


async def claim_database(graph_driver: Any, name: str) -> None:
    """Create ``name`` for this run, or refuse when it already exists with any node in it.

    The harness wipes its databases before and after every test. ``CREATE DATABASE
    IF NOT EXISTS`` alone cannot tell a database made for this run from one that
    already holds data (an external ``NEO4J_TEST_URI``, another run), so a
    pre-existing database must be empty before it is claimed; otherwise the run
    fails and nothing is deleted.
    """
    existing = await graph_driver.execute_query(
        cypher="SHOW DATABASES YIELD name WHERE name = $name RETURN name", parameters={"name": name}, database="system"
    )
    if existing:
        rows = await graph_driver.execute_query(cypher="MATCH (n) RETURN count(n) AS n", parameters={}, database=name)
        if rows and rows[0]["n"]:
            msg = (
                f"refusing to claim pre-existing database {name!r}: it holds {rows[0]['n']} node(s) this run did not "
                "write; point the action-graph witnesses at a disposable Neo4j"
            )
            raise ForeignDatabaseError(msg)
        return
    await graph_driver.execute_query(
        cypher=f"CREATE DATABASE `{name}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )


@pytest_asyncio.fixture(scope="session")
async def action_databases(graph_driver: Any) -> AsyncGenerator[tuple[str, ...], None]:
    for name in TENANTS:
        await claim_database(graph_driver, name)
    yield TENANTS


@pytest_asyncio.fixture
async def world(
    tmp_path: Path, graph_driver: Any, action_databases: tuple[str, ...], request: pytest.FixtureRequest
) -> AsyncGenerator[ActionWorld, None]:
    from engine.state import get_state

    for name in action_databases:
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=name)
    current = ActionWorld(tmp_path, graph_driver)
    current.serve()
    yield current
    get_state().reset()
    for name in action_databases:
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=name)
    if os.getenv("AG_EVIDENCE_DIR") and current.evidence:
        _write_evidence(request.node.nodeid, current.evidence, await _environment(graph_driver))


async def _environment(graph_driver: Any) -> dict[str, Any]:
    """Run coordinates of a witness: server, driver, interpreter and the served fixture bytes."""
    import neo4j

    rows = await graph_driver.execute_query(
        cypher="CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition",
        parameters={},
        database="system",
    )
    return {
        "neo4j": [{"name": r["name"], "versions": list(r["versions"]), "edition": r["edition"]} for r in rows],
        "neo4j_driver": neo4j.__version__,
        "python": platform.python_version(),
        "fixture_spec_sha256": hashlib.sha256(SPEC_PATH.read_bytes()).hexdigest(),
        "tenants": list(TENANTS),
    }


_EVIDENCE_META = {
    "l9_schema": 1,
    "origin": "engine-specific",
    "engine": "graph",
    "layer": ["docs"],
    "tags": ["campaign", "ceg-action-graph-realization", "evidence", "action-graph"],
    "owner": "engine-team",
    "status": "active",
}


def _write_evidence(nodeid: str, evidence: list[dict[str, Any]], environment: dict[str, Any]) -> None:
    """With ``AG_EVIDENCE_DIR`` set, keep each test's executed match Cypher, parameters and rows."""
    out = os.getenv("AG_EVIDENCE_DIR")
    if not out or not evidence:
        return
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", nodeid.rsplit("::", 1)[-1]).strip("_")
    document = {"_l9_meta": _EVIDENCE_META, "test": nodeid, "environment": environment, "matches": evidence}
    (target / f"{name}.json").write_text(json.dumps(document, indent=2, default=str) + "\n", encoding="utf-8")
