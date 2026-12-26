"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, boot, schema]
owner: engine-team
status: active
--- /L9_META ---

Integration witnesses — init_schema runs at boot (lane l-schema, operator decision D8).

Real Neo4j (the session testcontainer: neo4j:5.18-enterprise, as every other
integration test here). The engine is booted through ``GraphLifecycle.startup``
exactly as the chassis does it, with no ``admin init_schema`` call:

* the graph-inference obligation constraint exists and the trigger writes
  (before D8 it logged ``obligation constraint missing; run admin init_schema``
  and wrote nothing);
* the spec-required ``Station.title`` of the synthneutral TEST_ONLY pack is
  enforced by a property-existence constraint (Enterprise);
* two engines booting against one database at once both succeed and leave one
  constraint each.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

pytestmark = pytest.mark.integration

TENANT = "synthneutral"
SYNTHNEUTRAL_SPEC = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs" / TENANT / "spec.yaml"
OBLIGATION_CONSTRAINT = "ceg_inference_obligation_key"


async def _constraints(graph_driver: Any) -> list[dict[str, Any]]:
    rows = await graph_driver.execute_query(
        cypher="SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties "
        "RETURN name, type, labelsOrTypes, properties",
        parameters={},
        database=TENANT,
    )
    return [dict(r) for r in rows]


async def _drop_all_constraints(graph_driver: Any) -> None:
    for row in await _constraints(graph_driver):
        await graph_driver.execute_query(
            cypher=f"DROP CONSTRAINT `{row['name']}` IF EXISTS", parameters={}, database=TENANT
        )


@pytest_asyncio.fixture
async def boot_env(neo4j_container, graph_driver, tmp_path, monkeypatch) -> AsyncGenerator[Any, None]:
    """A domains root holding only synthneutral, its database empty of constraints and nodes."""
    from engine.config.settings import settings
    from engine.state import get_state

    await graph_driver.execute_query(
        cypher=f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", parameters={}, database="system"
    )
    await graph_driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    await _drop_all_constraints(graph_driver)

    root = tmp_path / "domains"
    (root / TENANT).mkdir(parents=True)
    shutil.copy(SYNTHNEUTRAL_SPEC, root / TENANT / "spec.yaml")

    monkeypatch.setattr(settings, "neo4j_uri", neo4j_container["uri"])
    monkeypatch.setattr(settings, "neo4j_username", neo4j_container["user"])
    monkeypatch.setattr(settings, "neo4j_password", neo4j_container["password"])
    monkeypatch.setattr(settings, "domains_root", root)
    monkeypatch.setattr(settings, "gds_enabled", False)
    monkeypatch.setattr(settings, "sdk_participation_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", True)
    monkeypatch.setattr(settings, "graph_inference_feedback_enabled", True)
    get_state().reset()
    yield graph_driver
    get_state().reset()
    await graph_driver.execute_query(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)
    await _drop_all_constraints(graph_driver)


async def _boot() -> Any:
    from engine.boot import GraphLifecycle

    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    return lifecycle


@pytest.mark.asyncio
async def test_boot_creates_obligation_constraint_and_inference_writes(boot_env):
    """D8 witness: a normal boot, no admin call, and graph inference writes."""
    from engine.config.loader import DomainPackLoader
    from engine.config.settings import settings
    from engine.feedback.graph_inference_trigger import DECISION_NO_CONSTRAINT, evaluate_and_record

    graph_driver = boot_env
    lifecycle = await _boot()
    try:
        names = {row["name"] for row in await _constraints(graph_driver)}
        assert OBLIGATION_CONSTRAINT in names

        await graph_driver.execute_query(
            cypher="CREATE (:Station {station_id: 's-1', title: 'Alpha', postal_code: '10001', _tenant: $t})",
            parameters={"t": TENANT},
            database=TENANT,
        )
        spec = DomainPackLoader(config_path=str(settings.domains_root)).load_domain(TENANT)
        report = await evaluate_and_record(
            graph_driver, spec, tenant=TENANT, label="Station", id_property="station_id", ids=["s-1"]
        )
        assert DECISION_NO_CONSTRAINT not in report.decisions, report.decisions
        rows = await graph_driver.execute_query(
            cypher="MATCH (o:CegInferenceObligation {tenant: $t, entity_id: 's-1'}) RETURN count(o) AS c",
            parameters={"t": TENANT},
            database=TENANT,
        )
        assert rows[0]["c"] == 1
    finally:
        await lifecycle.shutdown()


@pytest.mark.asyncio
async def test_boot_enforces_required_station_title(boot_env):
    """Spec-required synthneutral Station.title is a property-existence constraint (Enterprise)."""
    from neo4j.exceptions import ConstraintError

    graph_driver = boot_env
    lifecycle = await _boot()
    try:
        existence = [
            row
            for row in await _constraints(graph_driver)
            if row["type"] == "NODE_PROPERTY_EXISTENCE"
            and row["labelsOrTypes"] == ["Station"]
            and row["properties"] == ["title"]
        ]
        assert len(existence) == 1
        with pytest.raises(ConstraintError):
            await graph_driver.execute_write(
                cypher="CREATE (:Station {station_id: 's-untitled', _tenant: $t})",
                parameters={"t": TENANT},
                database=TENANT,
            )
    finally:
        await lifecycle.shutdown()


@pytest.mark.asyncio
async def test_boot_flag_off_creates_nothing(boot_env, monkeypatch):
    """init_schema_at_boot_enabled=False restores the pre-D8 boot: no constraint."""
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "init_schema_at_boot_enabled", False)
    lifecycle = await _boot()
    try:
        assert await _constraints(boot_env) == []
    finally:
        await lifecycle.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("round_no", range(3))
async def test_two_engines_booting_at_once_both_succeed_with_one_constraint_each(boot_env, round_no):
    """Concurrent witness: idempotent schema init, no duplicate-constraint error.

    Concurrent schema DDL deadlocks in Neo4j (DeadlockDetected); before the
    retry in ``_init_schema`` this failed 4 of 5 runs. Three rounds, each from an
    empty schema.
    """
    graph_driver = boot_env
    lifecycles = await asyncio.gather(_boot(), _boot())
    try:
        rows = await _constraints(graph_driver)
        keys = [(row["type"], tuple(row["labelsOrTypes"]), tuple(row["properties"])) for row in rows]
        assert len(keys) == len(set(keys)), keys
        assert sum(1 for row in rows if row["name"] == OBLIGATION_CONSTRAINT) == 1
        assert ("NODE_PROPERTY_EXISTENCE", ("Station",), ("title",)) in keys
        assert ("UNIQUENESS", ("Station",), ("station_id",)) in keys
    finally:
        for lifecycle in lifecycles:
            await lifecycle.shutdown()


@pytest.mark.asyncio
async def test_boot_fails_when_a_domain_database_is_missing_with_the_trigger_off(boot_env, tmp_path, monkeypatch):
    """Codex P1 on #603: a reachable Neo4j without the tenant database fails startup.

    With the trigger off nothing propagated before ``strict``: every constraint
    failure was logged and boot served without a schema.
    """
    from engine.boot import SchemaInitAtBootError
    from engine.config.settings import settings

    absent = "synthneutral-absent"
    await boot_env.execute_query(cypher=f"DROP DATABASE `{absent}` IF EXISTS WAIT", parameters={}, database="system")
    root = tmp_path / "absent-domains"
    (root / absent).mkdir(parents=True)
    text = SYNTHNEUTRAL_SPEC.read_text(encoding="utf-8").replace("id: synthneutral\n", f"id: {absent}\n", 1)
    (root / absent / "spec.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(settings, "domains_root", root)
    monkeypatch.setattr(settings, "graph_inference_trigger_enabled", False)
    monkeypatch.setattr(settings, "auto_create_domain_database", False)

    from engine.boot import GraphLifecycle

    lifecycle = GraphLifecycle()
    try:
        with pytest.raises(SchemaInitAtBootError, match=absent):
            await lifecycle.startup()
    finally:
        await lifecycle.shutdown()


@pytest.mark.asyncio
async def test_neo4j_down_at_boot_then_up_is_ready_only_with_constraints(boot_env, neo4j_container, monkeypatch):
    """The whole app: 503 while Neo4j is down, constraints created on recovery, then 200; no restart."""
    import socket
    from urllib.parse import urlsplit

    import httpx
    from constellation_node_sdk.runtime.config import get_runtime_config

    from chassis.node_app import create_app
    from engine import boot
    from engine.config.settings import settings

    upstream = urlsplit(neo4j_container["uri"])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    async def _forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_reader, up_writer = await asyncio.open_connection(upstream.hostname, upstream.port)

        async def _pump(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
            while data := await source.read(65536):
                sink.write(data)
                await sink.drain()
            sink.close()

        await asyncio.gather(_pump(reader, up_writer), _pump(up_reader, writer), return_exceptions=True)

    monkeypatch.setattr(settings, "neo4j_uri", f"bolt://127.0.0.1:{port}")
    monkeypatch.setattr(boot, "_SCHEMA_RETRY_INTERVAL_SECONDS", 1.0)
    monkeypatch.delenv("GATE_URL", raising=False)
    monkeypatch.setenv("L9_ENVIRONMENT", "test")
    monkeypatch.setenv("L9_ENFORCE_GATE_ONLY_INGRESS", "false")
    get_runtime_config.cache_clear()
    app = create_app()
    server = None
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ceg") as client,
        ):
            assert (await client.get("/v1/ready")).status_code == 503
            assert await _constraints(boot_env) == []
            server = await asyncio.start_server(_forward, "127.0.0.1", port)
            for _ in range(60):
                ready = await client.get("/v1/ready")
                if ready.status_code == 200:
                    break
                await asyncio.sleep(0.5)
            assert ready.status_code == 200, ready.text
            unique = [row["properties"] for row in await _constraints(boot_env) if row["type"] == "UNIQUENESS"]
            assert ["station_id"] in unique
    finally:
        get_runtime_config.cache_clear()
        if server is not None:
            server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("create", [False, True])
async def test_a_second_pack_without_a_database_stops_boot_unless_ceg_creates_it(boot_env, monkeypatch, create):
    """A pack published beside a served one, whose database nobody made (docs/runbooks/domain-pack-publish.md)."""
    from engine.boot import SchemaInitAtBootError
    from engine.config.settings import settings

    second = "l9-ops"
    await boot_env.execute_query(cypher=f"DROP DATABASE `{second}` IF EXISTS", parameters={}, database="system")
    pack = SYNTHNEUTRAL_SPEC.parents[2] / "design_packs" / second / "spec.yaml"
    (settings.domains_root / second).mkdir()
    shutil.copy(pack, settings.domains_root / second / "spec.yaml")
    monkeypatch.setattr(settings, "auto_create_domain_database", create)
    if not create:
        with pytest.raises(SchemaInitAtBootError, match=second):
            await _boot()
        return
    lifecycle = await _boot()
    try:
        rows = await boot_env.execute_query(cypher="SHOW CONSTRAINTS", parameters={}, database=second)
        assert rows, "boot created the database and the pack's schema in it"
        assert await _constraints(boot_env), "the first tenant's schema is there too"
    finally:
        await lifecycle.shutdown()
