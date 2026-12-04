"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2, gds, louvain, tenant-isolation]
owner: engine-team
status: active
--- /L9_META ---

M2-L8 shared helpers: a two-tenant facility domain in one database and readers.

Every tenant's nodes live in the synthetic tenant database
(``tests/conftest.py`` ``domain_database``), separated only by ``_tenant``,
the stamp sync writes on every node and relationship (``engine/sync/generator.py``).
"""

from __future__ import annotations

from typing import Any

from engine.config.schema import DomainSpec, GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec

DB = "orbital-logistics"  # tests/conftest.py SYNTHETIC_DOMAIN_ID; domain_database creates it, clean_db wipes it
COMMUNITY = "cluster"
JOB = "facility_communities"


def louvain_job(**fields: Any) -> GDSJobSpec:
    return GDSJobSpec(
        name=JOB,
        algorithm="louvain",
        schedule=GDSJobScheduleSpec(type="manual"),
        projection=GDSProjectionSpec(nodelabels=["Facility"], edgetypes=["TRANSACTED_WITH"]),
        writeproperty=COMMUNITY,
        **fields,
    )


def facility_spec(jobs: list[GDSJobSpec], scoring: list[dict[str, Any]] | None = None) -> DomainSpec:
    node = {"managedby": "sync", "matchdirection": "d1"}
    raw: dict[str, Any] = {
        "domain": {"id": DB, "name": "M2-L8 tenant isolation", "version": "0.0.1"},
        "ontology": {
            "nodes": [
                {
                    **node,
                    "label": "Facility",
                    "candidate": True,
                    "properties": [{"name": "fid", "type": "string"}],
                },
                {**node, "label": "Query", "queryentity": True, "properties": [{"name": "qid", "type": "string"}]},
            ],
            "edges": [
                {
                    "type": "TRANSACTED_WITH",
                    "from": "Facility",
                    "to": "Facility",
                    "direction": "DIRECTED",
                    "category": "transaction",
                    "managedby": "sync",
                }
            ],
        },
        "matchentities": {
            "candidate": [{"label": "Facility", "matchdirection": "d1"}],
            "queryentity": [{"label": "Query", "matchdirection": "d1"}],
        },
        "queryschema": {"matchdirections": ["d1"], "fields": []},
        "traversal": {"steps": []},
        "gates": [],
        "scoring": {"dimensions": scoring or []},
        "gdsjobs": [j.model_dump() for j in jobs],
    }
    return DomainSpec(**raw)


async def write(driver: Any, cypher: str, params: dict[str, Any] | None = None) -> None:
    await driver.execute_write(cypher=cypher, parameters=params or {}, database=DB)


async def rows(driver: Any, cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return await driver.execute_query(cypher, parameters=params or {}, database=DB)


async def seed_facilities(driver: Any, facilities: list[tuple[str, str]]) -> None:
    """Create ``(fid, tenant)`` facilities, each stamped ``_tenant`` as sync does."""
    await write(
        driver,
        "UNWIND $rows AS row CREATE (:Facility {fid: row[0], _tenant: row[1]})",
        {"rows": [list(f) for f in facilities]},
    )


async def link(driver: Any, edges: list[tuple[str, str, str | None]], props: dict[str, Any] | None = None) -> None:
    """Create TRANSACTED_WITH ``(from fid, to fid, relationship _tenant or None)``."""
    await write(
        driver,
        """
        UNWIND $rows AS row
        MATCH (a:Facility {fid: row[0]}), (b:Facility {fid: row[1]})
        CREATE (a)-[r:TRANSACTED_WITH]->(b)
        SET r += $props, r._tenant = row[2]
        """,
        {"rows": [list(e) for e in edges], "props": props or {}},
    )


async def communities(driver: Any) -> dict[str, tuple[str, Any]]:
    """fid → (tenant, community value)."""
    found = await rows(driver, f"MATCH (f:Facility) RETURN f.fid AS fid, f._tenant AS t, f.{COMMUNITY} AS c")
    return {row["fid"]: (row["t"], row["c"]) for row in found}


def groups(found: dict[str, tuple[str, Any]]) -> dict[Any, set[str]]:
    """Community value → member fids (unwritten nodes excluded)."""
    out: dict[Any, set[str]] = {}
    for fid, (_tenant, community) in found.items():
        if community is not None:
            out.setdefault(community, set()).add(fid)
    return out


async def projections(driver: Any) -> list[str]:
    listed = await rows(driver, "CALL gds.graph.list() YIELD graphName RETURN graphName")
    return [row["graphName"] for row in listed]
