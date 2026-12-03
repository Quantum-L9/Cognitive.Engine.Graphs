"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, provenance, stale-write]
owner: engine-team
status: active
--- /L9_META ---

Stale-write guard (#351 guardrail, EIE #419 rule 6).

A node sync target that declares ``sync_version: int`` carries a per-subject,
strictly increasing version on each row. With
``sync_provenance_precedence_enabled`` the sync Cypher locks the node, compares
the row's version with the stored one and writes the row (node, taxonomy and
childsync) only when it is not lower, all in one statement. The behaviour on
Neo4j is in ``tests/integration/test_sync_version_guard.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import LINE_PROVENANCE, endpoint_shape_defects

pytestmark = pytest.mark.unit

SYNTHNEUTRAL = Path(__file__).resolve().parents[1] / "fixtures" / "test_only_packs" / "synthneutral" / "spec.yaml"
STALE = "WITH n, row, coalesce(row.node.sync_version < n.sync_version, false) AS stale_write"


@pytest.fixture
def precedence_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Precedence on, with the two-writer flags paired as the deployment pairs them.

    The shipped synthneutral ``Station`` declares the row marker ``line_provenance``
    (SYNTH-LP, r7), and precedence on with the two-writer flag off is a refused
    configuration for such a pack. The flags and writer map are exactly those of
    ``tests/unit/test_pack_provenance.py::_pair_two_writer_flags``.
    """
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(
        settings,
        "sync_writer_node_provenance",
        {"odoo-plasticos-sync": "observed", "enrichment-engine": "enriched"},
    )


def _raw(version_type: str | None = "int") -> dict[str, Any]:
    raw = yaml.safe_load(SYNTHNEUTRAL.read_text())
    station = next(node for node in raw["ontology"]["nodes"] if node["label"] == "Station")
    station["properties"] = [prop for prop in station["properties"] if prop["name"] != "sync_version"]
    if version_type is not None:
        station["properties"].append({"name": "sync_version", "type": version_type})
    return raw


def _single_writer_raw(version_type: str | None = "int") -> dict[str, Any]:
    """The shipped synthneutral pack as an unmarked tenant pack: no ``line_provenance``.

    The single-writer stale-write guard applies only to a pack that does not declare
    the two-writer row marker; with the marker declared the generator compiles the
    two-writer statement instead (``engine/sync/row_contract.py``). The shipped pack
    declares it since SYNTH-LP (r7), so the single-writer pins run on this explicitly
    unmarked variant, a shape the engine still supports for any tenant pack (precedent:
    ``tests/unit/test_pack_provenance.py`` single-writer precedence on the unmarked
    plasticos pack).
    """
    raw = _raw(version_type)
    station = next(node for node in raw["ontology"]["nodes"] if node["label"] == "Station")
    station["properties"] = [prop for prop in station["properties"] if prop["name"] != LINE_PROVENANCE]
    return raw


def _cypher(raw: dict[str, Any], path: str = "/v1/sync/stations") -> str:
    spec = DomainSpec(**raw)
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == path)
    return SyncGenerator(spec).generate_sync_query(endpoint, [])


def test_a_versioned_merge_locks_compares_and_writes_in_one_statement(precedence_on: None) -> None:
    lines = _cypher(_single_writer_raw()).splitlines()
    assert lines[:10] == [
        "UNWIND $batch AS row",
        "MERGE (n:Station {station_id: row.node.station_id})",
        "SET n._tenant = $tenant",
        "WITH n, row",
        "CALL {",
        "  WITH n, row",
        f"  {STALE}",
        "  CALL {",
        "    WITH n, row, stale_write",
        "    WITH n, row, stale_write WHERE NOT stale_write",
    ]
    assert lines[-4:] == [
        "  }",
        "  RETURN stale_write",
        "}",
        "RETURN count(CASE WHEN stale_write THEN 1 END) AS stale_count",
    ]
    body = lines[10:-4]
    assert body[0] == "    WITH n, row, row.node AS node_row"
    assert body[1].startswith("    SET n += node_row{.*, ")
    # An absent or null version never clears the stored one.
    assert "sync_version: coalesce(node_row.sync_version, n.sync_version)" in body[1]
    # The childsync line write sits inside the guarded subquery: a stale row writes no item.
    assert any(line.strip().startswith("MERGE (n)-[rel:HANDLES") for line in body)


def test_an_unversioned_pack_keeps_todays_statement(precedence_on: None) -> None:
    cypher = _cypher(_single_writer_raw(version_type=None))
    assert "stale_write" not in cypher
    assert "CALL {" not in cypher


def test_the_shipped_pack_compiles_the_two_writer_statement_with_paired_flags(precedence_on: None) -> None:
    """SYNTH-LP: the marked path is pinned too; the unmodified shipped pack takes the two-writer guard."""
    raw = yaml.safe_load(SYNTHNEUTRAL.read_text())
    assert any(prop["name"] == LINE_PROVENANCE for node in raw["ontology"]["nodes"] for prop in node["properties"])
    lines = _cypher(raw).splitlines()
    assert lines[0] == "UNWIND range(0, size($batch) - 1) AS row_index"
    assert lines[3] == "MERGE (n:Station {station_id: row.node.station_id})"
    # Each writer's version is compared against its own stored version, then the write is guarded.
    assert (
        "  WITH n, row, CASE row.line_provenance WHEN $provenance_observed THEN "
        "coalesce(n.sync_version_observed, n.sync_version) ELSE n.sync_version_enriched END AS stored_version"
    ) in lines
    assert (
        "  WITH n, row, stored_version, coalesce(row.node.sync_version < stored_version, false) AS stale_write" in lines
    )
    assert "    WITH n, row, stale_write WHERE NOT stale_write" in lines
    assert f"  {STALE}" not in lines  # not the single-writer comparison
    assert lines[-1].startswith(
        "RETURN row.node.station_id AS id, row.node.sync_version AS incoming_version, stale_write"
    )


def test_the_guard_is_off_with_precedence_off() -> None:
    cypher = _cypher(_raw())
    assert "stale_write" not in cypher
    assert cypher.splitlines()[2] == "SET n += row.node, n._tenant = $tenant"


def test_a_non_int_sync_version_is_refused_at_admission(precedence_on: None) -> None:
    spec = DomainSpec(**_raw(version_type="string"))
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/stations")
    assert endpoint_shape_defects(spec, endpoint) == [
        "sync /v1/sync/stations: Station property 'sync_version' must be declared int, found string"
    ]


def test_a_versioned_match_set_counts_synced_and_stale(precedence_on: None) -> None:
    raw = _single_writer_raw()
    raw["sync"]["endpoints"].append(
        {
            "path": "/v1/sync/station-bands",
            "targetnode": "Station",
            "idproperty": "station_id",
            "batchstrategy": "UNWINDMATCHSET",
            "fieldsupdated": ["band"],
        }
    )
    lines = _cypher(raw, "/v1/sync/station-bands").splitlines()
    assert lines[1] == "MATCH (n:Station {station_id: row.node.station_id})"
    assert lines[2:4] == ["SET n._tenant = $tenant", "WITH n, row"]
    assert f"  {STALE}" in lines
    assert "n.sync_version = coalesce(row.node.sync_version, n.sync_version)" in "\n".join(lines)
    assert lines[-1] == (
        "RETURN count(CASE WHEN NOT stale_write THEN 1 END) AS synced_count, "
        "count(CASE WHEN stale_write THEN 1 END) AS stale_count"
    )


def test_a_listed_sync_version_is_still_kept_not_nulled(precedence_on: None) -> None:
    raw = _single_writer_raw()
    raw["sync"]["endpoints"].append(
        {
            "path": "/v1/sync/station-bands",
            "targetnode": "Station",
            "idproperty": "station_id",
            "batchstrategy": "UNWINDMATCHSET",
            "fieldsupdated": ["band", "sync_version"],
        }
    )
    cypher = _cypher(raw, "/v1/sync/station-bands")
    assert "n.sync_version = row.node.sync_version" not in cypher
    assert cypher.count("n.sync_version = coalesce(row.node.sync_version, n.sync_version)") == 1


def test_a_versioned_patch_without_fieldsupdated_keeps_the_version(precedence_on: None) -> None:
    raw = _single_writer_raw()
    raw["sync"]["endpoints"].append(
        {
            "path": "/v1/sync/station-patch",
            "targetnode": "Station",
            "idproperty": "station_id",
            "batchstrategy": "UNWINDMATCHSET",
        }
    )
    cypher = _cypher(raw, "/v1/sync/station-patch")
    assert "sync_version: coalesce(node_row.sync_version, n.sync_version)" in cypher


def test_ingress_refuses_a_versioned_row_without_a_version(precedence_on: None) -> None:
    from engine.sync.row_contract import SyncRowContract

    spec = DomainSpec(**_raw())
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/stations")
    contract = SyncRowContract.from_spec(spec, endpoint)
    rows = [
        {"station_id": "a", "title": "a", "sync_version": 3},
        {"station_id": "b", "title": "b"},
        {"station_id": "c", "title": "c", "sync_version": None},
    ]
    defects = contract.defects(rows, refuse_undeclared=False)
    assert [defect for defect in defects if "sync_version" in defect] == [
        "row 1 sync_version: expected int (required by the stale-write guard), got missing",
        "row 2 sync_version: expected int (required by the stale-write guard), got null",
    ]


def test_ingress_accepts_an_unversioned_row_with_the_guard_off() -> None:
    from engine.sync.row_contract import SyncRowContract

    spec = DomainSpec(**_raw())
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/stations")
    contract = SyncRowContract.from_spec(spec, endpoint)
    assert contract.defects([{"station_id": "b", "title": "b"}], refuse_undeclared=False) == []


def test_the_version_check_stands_alone_for_validation_off(precedence_on: None) -> None:
    """#560 review: the guard's version requirement does not depend on row type validation."""
    from engine.sync.row_contract import SyncRowContract

    spec = DomainSpec(**_raw())
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/stations")
    contract = SyncRowContract.from_spec(spec, endpoint)
    rows = [
        {"station_id": "a", "sync_version": 3},
        {"station_id": "b"},
        {"station_id": "c", "sync_version": None},
        {"station_id": "d", "sync_version": "4"},
        {"station_id": "e", "sync_version": True},
    ]
    assert contract.version_defects(rows) == [
        "row 1 sync_version: expected int (required by the stale-write guard), got missing",
        "row 2 sync_version: expected int (required by the stale-write guard), got null",
        "row 3 sync_version: expected int (required by the stale-write guard), got string",
        "row 4 sync_version: expected int (required by the stale-write guard), got bool",
    ]


def test_the_standalone_version_check_is_off_with_the_guard() -> None:
    from engine.sync.row_contract import SyncRowContract

    spec = DomainSpec(**_raw())
    endpoint = next(endpoint for endpoint in spec.sync.endpoints if endpoint.path == "/v1/sync/stations")
    assert SyncRowContract.from_spec(spec, endpoint).version_defects([{"station_id": "b"}]) == []
