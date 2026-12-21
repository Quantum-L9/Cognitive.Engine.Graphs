"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, provenance, two-writer]
owner: engine-team
status: active
--- /L9_META ---

FROZEN two-writer contract v1 (L5, operator D14), without a database.

Covers the generated Cypher of ``sync_writer_scoped_line_delete_enabled``
(writer-scoped stale-line delete, per-writer ``sync_version``, F-L5-1 fill),
its byte-identical flag-off output, the row admission and every refusal
reason, the ``l9.ceg.sync-ack/v1`` shape (truncation included) and the
start-up refusal. The witnesses on Neo4j are
``tests/integration/test_two_writer_lines.py``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec, SyncEndpointSpec, SyncStrategy
from engine.config.settings import Settings, settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import (
    REFUSAL_ITEM_PROVENANCE_ABSENT,
    REFUSAL_LINE_ID_ABSENT,
    REFUSAL_LINE_PROVENANCE_ABSENT,
    REFUSAL_LINE_PROVENANCE_INVALID,
    REFUSAL_LINE_PROVENANCE_MISMATCH,
    REFUSAL_NODE_PROVENANCE_NOT_OBSERVED,
    REFUSAL_NOT_PERMITTED_FOR_NODE,
    REFUSAL_WRITER_NODE_UNMAPPED,
    STALE_SYNC_VERSION,
    SYNC_ACK_MAX_ROWS,
    SYNC_ACK_SCHEMA,
    SyncRowContract,
    WriterAdmission,
    WriterRefusal,
    endpoint_shape_defects,
    sync_ack,
    writer_admission,
)
from engine.sync.writer_context import current_writer_node, writer_node

pytestmark = pytest.mark.unit

ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"
PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"

# sha256 of the Cypher main (d10d88b) generates for the twowriter sites endpoint,
# keyed by sync_provenance_precedence_enabled. Captured from main's generator
# over this pack without its line_provenance declaration (main's admission
# refuses that declaration; the Cypher never reads it). Flag off must match.
MAIN_CYPHER_SHA256 = {
    False: "9fa65aa16d27e20c6312d04839ff8e14f0d7d2c9687d45ebd3afa59f4e960b44",
    True: "e3e65a9417382a7e720d613bbb90097ba3526ad2f2655533a9a986b639742b6b",
}


@pytest.fixture(autouse=True)
def _no_deployment_writer_map(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings() reads SYNC_WRITER_NODE_PROVENANCE and merges it into a passed map: clear it."""
    monkeypatch.delenv("SYNC_WRITER_NODE_PROVENANCE", raising=False)


@pytest.fixture
def spec() -> DomainSpec:
    return DomainPackLoader(config_path=str(PACKS)).load_domain("twowriter")


@pytest.fixture
def unmarked_spec() -> DomainSpec:
    """The twowriter pack without its ``line_provenance`` declaration: the shape main admits."""
    text = (PACKS / "twowriter" / "spec.yaml").read_text()
    kept = "\n".join(line for line in text.splitlines() if "name: line_provenance" not in line)
    return DomainSpec(**yaml.safe_load(kept))


@pytest.fixture
def endpoint(spec: DomainSpec) -> SyncEndpointSpec:
    return spec.sync.endpoints[0]


@pytest.fixture
def precedence_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)


@pytest.fixture
def two_writer_on(monkeypatch: pytest.MonkeyPatch, precedence_on: None) -> None:
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    # The deployment's writer map (empty in code).
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: "observed", EIE_NODE: "enriched"})


def _admit(spec: DomainSpec, endpoint: SyncEndpointSpec, batch: list[Any], node: str | None = "") -> WriterAdmission:
    """``writer_admission`` as a verified writer node; by default the node of the first row's writer."""
    if node == "":
        first = batch[0] if batch and isinstance(batch[0], dict) else {}
        node = EIE_NODE if first.get("line_provenance") == "enriched" else ODOO_NODE
    with writer_node(node):
        return writer_admission(spec, endpoint, batch)


def _cypher(spec: DomainSpec, endpoint: SyncEndpointSpec) -> str:
    return SyncGenerator(spec).generate_sync_query(endpoint, [])


def _line(line_id: str | None = "1", provenance: str | None = "observed", **extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"code": "K1", **extra}
    if line_id is not None:
        item["line_id"] = line_id
    if provenance is not None:
        item["provenance"] = provenance
    return item


def _row(site: str = "s-1", writer: str | None = "observed", **fields: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": 1, **fields}
    if writer is not None:
        row["line_provenance"] = writer
    return row


# ── flag off: today's Cypher ──────────────────────────────────────────────────


@pytest.mark.parametrize("precedence", [False, True])
def test_flag_off_reproduces_mains_cypher_exactly(
    unmarked_spec: DomainSpec, monkeypatch: pytest.MonkeyPatch, precedence: bool
) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", precedence)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    cypher = _cypher(unmarked_spec, unmarked_spec.sync.endpoints[0])
    assert hashlib.sha256(cypher.encode()).hexdigest() == MAIN_CYPHER_SHA256[precedence]


def test_flag_off_refuses_the_marker_as_main_does(
    spec: DomainSpec, endpoint: SyncEndpointSpec, precedence_on: None
) -> None:
    defects = endpoint_shape_defects(spec, endpoint)
    assert any("'line_provenance': provenance companion of no storable property" in d for d in defects)
    assert _admit(spec, endpoint, [_row(writer=None)]).applies is False


def test_the_marker_is_no_companion_under_the_contract(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    assert endpoint_shape_defects(spec, endpoint) == []
    assert "line" not in SyncRowContract.from_spec(spec, endpoint).governed


# ── flag on: generated Cypher ─────────────────────────────────────────────────


def test_versions_are_per_writer(spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None) -> None:
    cypher = _cypher(spec, endpoint)
    assert (
        "CASE row.line_provenance WHEN $provenance_observed THEN coalesce(n.sync_version_observed, n.sync_version) "
        "ELSE n.sync_version_enriched END AS stored_version"
    ) in cypher
    assert "coalesce(row.node.sync_version < stored_version, false) AS stale_write" in cypher
    # An absent observed version is seeded from the legacy shared one; the enriched one is not.
    assert (
        "n.sync_version_observed = CASE WHEN row.line_provenance = $provenance_observed "
        "THEN coalesce(node_row.sync_version, coalesce(n.sync_version_observed, n.sync_version)) "
        "ELSE coalesce(n.sync_version_observed, n.sync_version) END"
    ) in cypher
    assert (
        "n.sync_version_enriched = CASE WHEN row.line_provenance = $provenance_enriched "
        "THEN coalesce(node_row.sync_version, n.sync_version_enriched) ELSE n.sync_version_enriched END"
    ) in cypher
    # The shared version is left as stored; the shared guard is gone.
    assert "sync_version: n.sync_version}" in cypher
    assert "n.sync_version, false" not in cypher


def test_the_stale_line_delete_is_scoped_to_the_writer(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    cypher = _cypher(spec, endpoint)
    assert (
        "[e IN absent WHERE coalesce(e.provenance, $provenance_observed) = row.line_provenance] AS removable" in cypher
    )
    assert "FOREACH (e IN removable | DELETE e)" in cypher
    assert "DELETE stale" not in cypher
    assert "size([e IN absent WHERE e.provenance IS NOT NULL AND e.provenance <> row.line_provenance])" in cypher
    assert "size([e IN absent WHERE e.provenance IS NULL AND row.line_provenance <> $provenance_observed])" in cypher
    # Unkeyed relationships are counted, never deleted.
    assert "WHERE row.children.lines IS NOT NULL AND unkeyed.line_id IS NULL" in cypher
    assert "DELETE unkeyed" not in cypher


def test_stale_lines_are_matched_on_the_child_label_only(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    cypher = _cypher(spec, endpoint)
    # A sibling block on the same edge type to another label is never a stale line here.
    assert "OPTIONAL MATCH (n)-[stale:HANDLES]->(stale_target:Kind)" in cypher
    assert "(stale_target)" not in cypher


def test_rows_apply_in_batch_position(spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None) -> None:
    head = _cypher(spec, endpoint).splitlines()[:8]
    assert head == [
        "UNWIND range(0, size($batch) - 1) AS row_index",
        "WITH row_index, $batch[row_index] AS row",
        "ORDER BY row_index",
        "MERGE (n:Site {site_id: row.node.site_id})",
        "SET n._tenant = $tenant",
        # An ORDER BY binds only the next clause, so the per-row CALL is ordered directly.
        "WITH n, row, row_index",
        "ORDER BY row_index",
        "CALL {",
    ]


def test_enriched_fills_a_null_on_an_observed_line(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    cypher = _cypher(spec, endpoint)
    demoted = (
        "(coalesce(child_row.provenance, $provenance_enriched) = $provenance_enriched "
        "AND coalesce(rel.provenance, $provenance_observed) = $provenance_observed)"
    )
    assert (
        f"rel.form = CASE WHEN child_row.form IS NULL OR ({demoted} AND rel.form IS NOT NULL) "
        "THEN rel.form ELSE child_row.form END"
    ) in cypher
    # The provenance stays observed when an enriched item only filled a null.
    assert (
        f"rel.provenance = CASE WHEN (child_row.direction IS NULL AND child_row.form IS NULL) OR {demoted} "
        "THEN rel.provenance ELSE coalesce(child_row.provenance, $provenance_enriched) END"
    ) in cypher
    # A line the MERGE creates carries the incoming provenance, so it is never legacy.
    assert "ON CREATE SET rel.provenance = child_row.provenance" in cypher


def test_node_values_fill_a_null_under_an_observed_companion(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    cypher = _cypher(spec, endpoint)
    assert (
        "title: CASE WHEN (node_row.title IS NULL OR (coalesce(node_row.title_provenance, $provenance_enriched) = "
        "$provenance_enriched AND n.title_provenance = $provenance_observed AND n.title IS NOT NULL)) "
        "THEN n.title ELSE node_row.title END"
    ) in cypher


def test_one_result_row_per_batch_row(spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None) -> None:
    last = _cypher(spec, endpoint).splitlines()[-1]
    assert last == (
        "RETURN row.node.site_id AS id, row.node.sync_version AS incoming_version, stale_write, stored_version, "
        "lines_upserted, lines_removed_stale, lines_retained_foreign, lines_retained_legacy, lines_unkeyed_skipped"
    )


def test_the_projection_carries_the_writer_beside_the_node(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    rows, _ = SyncGenerator(spec).project_batch(
        endpoint, [_row(writer="enriched", lines=[_line(provenance="enriched")])]
    )
    assert rows[0]["line_provenance"] == "enriched"
    assert "line_provenance" not in rows[0]["node"]


@pytest.mark.parametrize(
    "missing",
    [
        "sync_provenance_precedence_enabled",
        "sync_declared_projection_enabled",
        "buyer_line_identity_enabled",
        "ingress_packet_audit_enabled",
    ],
)
def test_the_generator_refuses_without_its_prerequisites(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    contract = SyncRowContract.from_spec(spec, endpoint)
    monkeypatch.setattr(settings, missing, False)
    _s5778_arg1 = SyncGenerator(spec)
    with pytest.raises(ValueError, match=missing):
        _s5778_arg1._generate_writer_scoped_merge(endpoint, contract)


def test_a_non_merge_endpoint_declaring_the_marker_is_an_admission_defect(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    patch = endpoint.model_copy(update={"batchstrategy": SyncStrategy.UNWINDMATCHSET, "childsync": None})
    defects = endpoint_shape_defects(spec, patch)
    assert any("UNWINDMERGE only" in defect for defect in defects)


# ── start-up refusal ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "missing",
    [
        "sync_provenance_precedence_enabled",
        "sync_declared_projection_enabled",
        "buyer_line_identity_enabled",
        "ingress_packet_audit_enabled",
    ],
)
def test_settings_refuse_to_start_without_a_prerequisite(missing: str) -> None:
    flags = {
        "sync_writer_scoped_line_delete_enabled": True,
        "sync_provenance_precedence_enabled": True,
        "sync_declared_projection_enabled": True,
        "buyer_line_identity_enabled": True,
        "ingress_packet_audit_enabled": True,
        missing: False,
    }
    with pytest.raises(ValidationError, match=missing):
        Settings(**flags)


def test_settings_start_with_every_prerequisite() -> None:
    config = Settings(sync_writer_scoped_line_delete_enabled=True, sync_provenance_precedence_enabled=True)
    assert config.sync_writer_scoped_line_delete_enabled is True
    assert Settings().sync_writer_scoped_line_delete_enabled is False


# ── admission ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (_row(writer=None, lines=[_line()]), REFUSAL_LINE_PROVENANCE_ABSENT),
        (_row(writer=None, line_provenance=None), REFUSAL_LINE_PROVENANCE_ABSENT),
        (_row(writer="consumer"), REFUSAL_LINE_PROVENANCE_INVALID),
        (_row(writer=["observed"]), REFUSAL_LINE_PROVENANCE_INVALID),
        (_row(lines=[_line(provenance="enriched")]), REFUSAL_LINE_PROVENANCE_MISMATCH),
        (_row(writer="enriched", lines=[_line(provenance="observed")]), REFUSAL_LINE_PROVENANCE_MISMATCH),
        (_row(lines=[_line(provenance=None)]), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(lines=[_line(line_id=None)]), REFUSAL_LINE_ID_ABSENT),
        (_row(lines=[_line(line_id="")]), REFUSAL_LINE_ID_ABSENT),
        (_row(lines=[_line(line_id=" ")]), REFUSAL_LINE_ID_ABSENT),
        (_row(lines=[None]), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(lines=["1"]), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(lines="1"), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(lines={"code": "K1"}), REFUSAL_ITEM_PROVENANCE_ABSENT),
        (_row(title="Odoo"), REFUSAL_NODE_PROVENANCE_NOT_OBSERVED),
        (_row(title="Odoo", title_provenance="enriched"), REFUSAL_NODE_PROVENANCE_NOT_OBSERVED),
        (_row(writer="enriched", title="EIE", title_provenance="observed"), REFUSAL_LINE_PROVENANCE_MISMATCH),
        (_row(writer="enriched", capacity_provenance="observed"), REFUSAL_LINE_PROVENANCE_MISMATCH),
        (_row(title=None), REFUSAL_NODE_PROVENANCE_NOT_OBSERVED),
    ],
)
def test_every_refusal_reason(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, row: dict[str, Any], reason: str
) -> None:
    admission = _admit(spec, endpoint, [row])
    assert admission.applies is True
    assert admission.admitted == []
    assert [(refusal.index, refusal.reason) for refusal in admission.refusals] == [(0, reason)]


@pytest.mark.parametrize(
    "row",
    [
        _row(title="Odoo", title_provenance="observed", lines=[_line()]),
        _row(writer="enriched", title="EIE", lines=[_line(provenance="enriched")]),
        _row(),  # lines omitted: no line is touched
        _row(lines=None),
        _row(lines=[]),
    ],
)
def test_well_formed_rows_are_admitted(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, row: dict[str, Any]
) -> None:
    admission = _admit(spec, endpoint, [row])
    assert admission.refusals == []
    assert admission.admitted == [row]


def test_refusal_is_whole_row_and_the_other_rows_proceed(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    good = _row("s-1", lines=[_line()])
    bad = _row("s-2", lines=[_line(provenance="enriched")])
    admission = _admit(spec, endpoint, [bad, good, "not a row"])
    assert admission.admitted == [good, "not a row"]  # a non-mapping row is the type check's to refuse
    assert admission.refusals == [WriterRefusal(0, "s-2", REFUSAL_LINE_PROVENANCE_MISMATCH, 1)]


def test_admission_does_not_apply_with_the_flag_off(
    spec: DomainSpec, endpoint: SyncEndpointSpec, precedence_on: None
) -> None:
    batch = [_row(writer=None)]
    admission = _admit(spec, endpoint, batch)
    assert (admission.applies, admission.admitted, admission.refusals) == (False, batch, [])


# ── ack ───────────────────────────────────────────────────────────────────────


def test_ack_shape() -> None:
    refusals = [
        WriterRefusal(3, "s-3", REFUSAL_LINE_ID_ABSENT, 7),
        WriterRefusal(1, 42, REFUSAL_LINE_PROVENANCE_ABSENT, None),
    ]
    write_rows = [
        {"id": "s-1", "incoming_version": 2, "stale_write": False, "stored_version": 1, "lines_upserted": 2,
         "lines_removed_stale": 1, "lines_retained_foreign": 3, "lines_retained_legacy": 0, "lines_unkeyed_skipped": 1},
        {"id": "s-2", "incoming_version": 1, "stale_write": True, "stored_version": 5, "lines_upserted": 0,
         "lines_removed_stale": 0, "lines_retained_foreign": 0, "lines_retained_legacy": 0, "lines_unkeyed_skipped": 0},
    ]  # fmt: skip
    ack, stale = sync_ack(refusals, write_rows)
    assert stale == 1
    assert ack == {
        "ack_schema": SYNC_ACK_SCHEMA,
        "rows": [
            {"id": "42", "outcome": "refused", "reason": REFUSAL_LINE_PROVENANCE_ABSENT, "stored_version": None,
             "incoming_version": None},
            {"id": "s-3", "outcome": "refused", "reason": REFUSAL_LINE_ID_ABSENT, "stored_version": None,
             "incoming_version": 7},
            {"id": "s-2", "outcome": "stale", "reason": STALE_SYNC_VERSION, "stored_version": 5,
             "incoming_version": 1},
        ],
        "rows_truncated": False,
        "lines": {"upserted": 2, "removed_stale": 1, "retained_foreign": 3, "retained_legacy": 0,
                  "unkeyed_skipped": 1},
    }  # fmt: skip
    assert SYNC_ACK_SCHEMA == "l9.ceg.sync-ack/v1"


def test_ack_rows_are_truncated_at_100() -> None:
    refusals = [WriterRefusal(index, f"s-{index}", REFUSAL_LINE_ID_ABSENT, 1) for index in range(SYNC_ACK_MAX_ROWS)]
    stale_row = {"id": "late", "incoming_version": 1, "stale_write": True, "stored_version": 2}
    ack, stale = sync_ack(refusals, [stale_row])
    assert SYNC_ACK_MAX_ROWS == 100
    assert stale == 1
    assert len(ack["rows"]) == 100
    assert ack["rows_truncated"] is True
    assert ack["rows"][-1]["id"] == "s-99"
    exact, _ = sync_ack(refusals, [])
    assert exact["rows_truncated"] is False


def test_ack_versions_are_int_or_null() -> None:
    ack, _ = sync_ack([WriterRefusal(0, "s", REFUSAL_LINE_ID_ABSENT, True)], [])
    assert ack["rows"][0]["incoming_version"] is None


def test_an_explicit_null_list_is_omitted_under_the_contract(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    rows, _ = SyncGenerator(spec).project_batch(endpoint, [_row(lines=None), _row(lines=[]), _row()])
    assert [row["children"]["lines"] for row in rows] == [None, [], None]


def test_an_explicit_null_list_keeps_todays_projection_with_the_flag_off(
    unmarked_spec: DomainSpec, precedence_on: None
) -> None:
    rows, _ = SyncGenerator(unmarked_spec).project_batch(unmarked_spec.sync.endpoints[0], [_row(lines=None)])
    assert rows[0]["children"]["lines"] == []


# ── A1 writer attestation ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("node", "row", "reason"),
    [
        (EIE_NODE, _row(lines=[_line()]), REFUSAL_NOT_PERMITTED_FOR_NODE),
        (ODOO_NODE, _row(writer="enriched", lines=[_line(provenance="enriched")]), REFUSAL_NOT_PERMITTED_FOR_NODE),
        ("some-other-node", _row(lines=[_line()]), REFUSAL_WRITER_NODE_UNMAPPED),
        (None, _row(lines=[_line()]), REFUSAL_WRITER_NODE_UNMAPPED),
        (None, _row(writer=None), REFUSAL_WRITER_NODE_UNMAPPED),
    ],
)
@pytest.mark.usefixtures("two_writer_on")
def test_a1_the_writer_node_bounds_the_declared_provenance(
    spec: DomainSpec,
    endpoint: SyncEndpointSpec,
    node: str | None,
    row: dict[str, Any],
    reason: str,
) -> None:
    admission = _admit(spec, endpoint, [row, row], node=node)
    assert admission.admitted == []
    assert [refusal.reason for refusal in admission.refusals] == [reason, reason]


def test_a1_the_map_is_read_from_settings(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {"erp-a": "observed"})
    assert _admit(spec, endpoint, [_row()], node="erp-a").refusals == []
    refused = _admit(spec, endpoint, [_row()], node=ODOO_NODE).refusals
    assert [refusal.reason for refusal in refused] == [REFUSAL_WRITER_NODE_UNMAPPED]


def test_a1_default_map_and_startup_validation() -> None:
    # Deployment identity: empty in code, so an unset map fails closed (writer_node_unmapped).
    # The autouse fixture clears the deployment variable, whatever the runner sets.
    assert Settings().sync_writer_node_provenance == {}
    with pytest.raises(ValidationError, match="sync_writer_node_provenance"):
        Settings(sync_writer_node_provenance={"erp-a": "consumer"})


def test_a1_the_map_parses_from_its_json_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNC_WRITER_NODE_PROVENANCE", '{"erp-a": "observed", "enricher": "enriched"}')
    assert Settings().sync_writer_node_provenance == {"erp-a": "observed", "enricher": "enriched"}


def test_a1_the_writer_context_is_scoped_to_one_call() -> None:
    assert current_writer_node() is None
    with writer_node(" enrichment-engine "):
        assert current_writer_node() == "enrichment-engine"
        with writer_node(""):
            assert current_writer_node() is None
        assert current_writer_node() == "enrichment-engine"
    assert current_writer_node() is None


@pytest.mark.asyncio
async def test_a1_the_chassis_binds_the_verified_packets_source_node(monkeypatch: pytest.MonkeyPatch) -> None:
    from chassis import handler_registration
    from engine.packet.chassis_contract import inflate_ingress

    seen: list[str | None] = []

    async def handler(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append(current_writer_node())
        return {}

    async def no_persist(request: Any, response: Any) -> None:
        return None

    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", True)
    monkeypatch.setattr(handler_registration, "_persist", no_persist)
    wrapped = handler_registration._with_packet_audit("sync", handler)
    packet = inflate_ingress(action="sync", payload={}, tenant="t", trace_id="trace", source_node=EIE_NODE)
    assert packet.provenance.original_source_node == EIE_NODE
    await wrapped("t", {}, packet)
    assert seen == [EIE_NODE]
    assert current_writer_node() is None


# ── review findings (#604) ────────────────────────────────────────────────────
# Finding ids are lane-scoped (L5-604-NN), one per review finding on #604:
# 01 keyed line without a stored item provenance; 02 a line governing no value keeps
# its owner; 03 writer-map keys are canonical; 04 `line` beside the marker is
# ambiguous; 05 an unset writer map refuses every row (A1.1); 06 a marked target
# declares an int sync_version.


@pytest.mark.finding("L5-604-01")
def test_a_keyed_line_without_a_stored_item_provenance_is_refused_at_admission(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    child = endpoint.childsync[0]
    unlabelled = endpoint.model_copy(
        update={"childsync": [child.model_copy(update={"edgeproperties": ["line_id", "direction", "form"]})]}
    )
    defects = endpoint_shape_defects(spec, unlabelled)
    assert any("is a keyed line under 'line_provenance'" in defect for defect in defects)
    assert endpoint_shape_defects(spec, endpoint) == []


@pytest.mark.finding("L5-604-02")
def test_a_line_governing_no_value_still_keeps_its_owner(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    child = endpoint.childsync[0]
    bare = endpoint.model_copy(
        update={"childsync": [child.model_copy(update={"edgeproperties": ["line_id", "provenance"]})]}
    )
    contract = SyncRowContract.from_spec(spec, bare)
    assert contract.children[0].governed_edge == frozenset()
    cypher = SyncGenerator(spec)._generate_writer_scoped_merge(bare, contract)
    assert "SET rel.line_id = child_row.line_id, rel.provenance = child_row.provenance" not in cypher
    assert (
        "rel.provenance = CASE WHEN coalesce(child_row.provenance, $provenance_enriched) = $provenance_enriched "
        "AND coalesce(rel.provenance, $provenance_observed) = $provenance_observed THEN rel.provenance "
        "ELSE coalesce(child_row.provenance, $provenance_enriched) END"
    ) in cypher


@pytest.mark.finding("L5-604-03")
def test_a1_writer_map_keys_must_be_canonical() -> None:
    with pytest.raises(ValidationError, match="sync_writer_node_provenance"):
        Settings(sync_writer_node_provenance={" erp-a ": "observed"})
    assert Settings(sync_writer_node_provenance={"erp-a": "observed"}).sync_writer_node_provenance == {
        "erp-a": "observed"
    }


@pytest.mark.finding("L5-604-04")
def test_a_target_declaring_line_beside_the_marker_is_refused(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    site = next(node for node in spec.ontology.nodes if node.label == "Site")
    title = next(prop for prop in site.properties if prop.name == "title")
    ambiguous_site = site.model_copy(
        update={"properties": [*site.properties, title.model_copy(update={"name": "line"})]}
    )
    ambiguous = spec.model_copy(
        update={
            "ontology": spec.ontology.model_copy(
                update={"nodes": [ambiguous_site if node.label == "Site" else node for node in spec.ontology.nodes]}
            )
        }
    )
    defects = endpoint_shape_defects(ambiguous, endpoint)
    assert any("declares both 'line' and 'line_provenance'" in defect for defect in defects)


@pytest.mark.finding("L5-604-05")
def test_an_unset_writer_map_refuses_every_row(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {})
    refusals = _admit(spec, endpoint, [_row(), _row(writer="enriched")], node=ODOO_NODE).refusals
    assert [refusal.reason for refusal in refusals] == [REFUSAL_WRITER_NODE_UNMAPPED, REFUSAL_WRITER_NODE_UNMAPPED]


@pytest.mark.finding("L5-604-06")
def test_a_marked_target_without_a_sync_version_is_refused(
    spec: DomainSpec, endpoint: SyncEndpointSpec, two_writer_on: None
) -> None:
    site = next(node for node in spec.ontology.nodes if node.label == "Site")
    unversioned_site = site.model_copy(
        update={"properties": [prop for prop in site.properties if prop.name != "sync_version"]}
    )
    unversioned = spec.model_copy(
        update={
            "ontology": spec.ontology.model_copy(
                update={"nodes": [unversioned_site if node.label == "Site" else node for node in spec.ontology.nodes]}
            )
        }
    )
    defects = endpoint_shape_defects(unversioned, endpoint)
    assert any("contract requires an int 'sync_version'" in defect for defect in defects)
    # The versioned pack is not refused for it.
    assert not any("requires an int 'sync_version'" in defect for defect in endpoint_shape_defects(spec, endpoint))
