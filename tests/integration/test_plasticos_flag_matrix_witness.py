"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, two-writer, provenance, witness]
owner: engine-team
status: active
--- /L9_META ---

l-flagsoff-witness: what an EIE full-mode row does to an Odoo row on the plasticos
domain TODAY, per flag configuration, on Neo4j.

Tests only. Every test witnesses today's behaviour; none states what the behaviour
should be. A witness that fails is a PRODUCT finding to report, never a test to adjust.

The plasticos design pack (``tests/fixtures/design_packs``) declares ``Facility``
with ``line_provenance``, ``sync_version``, ``F_provenance`` companions and the
keyed ``processed_polymers`` childsync (``line_id`` identity, item ``provenance``).
Each case first syncs an Odoo observed row (writer node ``odoo-plasticos-sync``)
with its own keyed lines, then an EIE full-mode row (writer node
``enrichment-engine``): ``line_provenance`` enriched, ``F_provenance`` enriched
companions, ``F_confidence`` keys, and a keyed ``processed_polymers`` list.

* (a) every flag at its shipped default: the row is accepted, EIE's values
  overwrite Odoo's (last write wins), ``F_provenance`` and the node's
  ``line_provenance`` become enriched, the ``F_confidence`` keys are not stored
  and are counted in ``undeclared_properties``, and Odoo's keyed lines absent from
  EIE's list are deleted (generator.py:399-426, 546-562; row_contract.py:850-856,
  1622, 1630, 1720-1742).
* (b) the four two-writer flags on with the writer map: accepted, Odoo's observed
  values and lines survive.
* (c) precedence on, writer-scoped delete off: refused, nothing written.
* (p1) an identity-only row, flags at default: a bare Facility when absent, only
  ``_tenant`` re-set on an existing one, no PROCESSES line touched.
* (p2) a row without ``facility_id``, flags at default: refused by the row
  contract, nothing written; with writer-scoped delete on and the writer map,
  one ``l9.ceg.sync-ack/v1`` row refused (``line_provenance_absent``, or
  ``writer_node_unmapped`` for an unmapped node), nothing written.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.settings import settings

pytestmark = pytest.mark.integration

PLASTICOS = "plasticos"
OBSERVED = "observed"
ENRICHED = "enriched"
ODOO_NODE = "odoo-plasticos-sync"
EIE_NODE = "enrichment-engine"
GOVERNED = ("tier", "credit_score")
ODOO_VALUES = {"tier": "premium", "credit_score": 81.0}
EIE_VALUES = {"tier": "economy", "credit_score": 42.0}
ODOO_LINES = {"o-1": ("HDPE", "in"), "o-2": ("PP", "in")}
EIE_LINES = {"e-1": ("PET", "out")}


def odoo_row(facility_id: str) -> dict[str, Any]:
    """The Odoo observed row: observed values with observed companions and its own keyed lines."""
    row: dict[str, Any] = {
        "facility_id": facility_id,
        "name": "Odoo name",
        "name_provenance": OBSERVED,
        "sync_version": 1,
        "line_provenance": OBSERVED,
        "processed_polymers": [
            {"code": code, "line_id": line_id, "direction": direction, "provenance": OBSERVED}
            for line_id, (code, direction) in ODOO_LINES.items()
        ],
    }
    for name, value in ODOO_VALUES.items():
        row[name] = value
        row[f"{name}_provenance"] = OBSERVED
    return row


def eie_row(facility_id: str) -> dict[str, Any]:
    """An EIE full-mode row: enriched companions, X_confidence keys, a keyed processed_polymers list."""
    row: dict[str, Any] = {
        "facility_id": facility_id,
        "sync_version": 2,
        "line_provenance": ENRICHED,
        "processed_polymers": [
            {
                "code": code,
                "line_id": line_id,
                "direction": direction,
                "direction_confidence": 0.7,
                "provenance": ENRICHED,
            }
            for line_id, (code, direction) in EIE_LINES.items()
        ],
    }
    for name, value in EIE_VALUES.items():
        row[name] = value
        row[f"{name}_provenance"] = ENRICHED
        row[f"{name}_confidence"] = 0.6
    return row


async def sync(row: dict[str, Any], node: str) -> dict[str, Any]:
    from engine.handlers import handle_sync
    from engine.sync.writer_context import writer_node

    with writer_node(node):
        return await handle_sync(PLASTICOS, {"entity_type": "facilities", "batch": [row]})


async def facility(graph_driver: Any, facility_id: str) -> dict[str, Any] | None:
    rows = await graph_driver.execute_query(
        "MATCH (f:Facility {facility_id: $id}) RETURN properties(f) AS props",
        parameters={"id": facility_id},
        database=PLASTICOS,
    )
    return dict(rows[0]["props"]) if rows else None


async def lines(graph_driver: Any, facility_id: str) -> dict[str, dict[str, Any]]:
    rows = await graph_driver.execute_query(
        "MATCH (:Facility {facility_id: $id})-[r:PROCESSES]->(p:PolymerFamily) "
        "WHERE r.line_id IS NOT NULL RETURN r.line_id AS line_id, p.code AS code, properties(r) AS props",
        parameters={"id": facility_id},
        database=PLASTICOS,
    )
    return {row["line_id"]: {"code": row["code"], **dict(row["props"])} for row in rows}


async def wipe(graph_driver: Any, facility_id: str) -> None:
    await graph_driver.execute_write(
        cypher="MATCH (f:Facility {facility_id: $id}) DETACH DELETE f",
        parameters={"id": facility_id},
        database=PLASTICOS,
    )


async def seed_odoo(graph_driver: Any, facility_id: str) -> None:
    """The Odoo observed row lands with its values and both keyed lines."""
    await wipe(graph_driver, facility_id)
    result = await sync(odoo_row(facility_id), ODOO_NODE)
    assert result["status"] == "success", result
    stored = await facility(graph_driver, facility_id)
    assert stored is not None
    for name, value in ODOO_VALUES.items():
        assert (stored[name], stored[f"{name}_provenance"]) == (value, OBSERVED)
    assert set(await lines(graph_driver, facility_id)) == set(ODOO_LINES)


def _defaults_hold() -> None:
    """The (a) premise: the four two-writer flags really are off by default."""
    assert settings.sync_provenance_precedence_enabled is False
    assert settings.sync_writer_scoped_line_delete_enabled is False
    assert settings.sync_enriched_extension_capture_enabled is False
    assert settings.sync_undeclared_property_refusal_enabled is False
    assert settings.sync_declared_projection_enabled is True
    assert settings.sync_extension_promotion_enabled is True


# ── (a) shipped defaults ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_flags_off_enriched_row_is_refused_and_writes_nothing(design_pack_deps: None, graph_driver: Any) -> None:
    """Shipped defaults (M16, #639): the two-writer contract is not live, so EIE's enriched row is refused whole.

    ``sync_unlive_contract_refusal_enabled`` (default on) raises
    ``TwoWriterContractNotLiveError`` before any write: Odoo's observed values,
    its companions and its keyed lines o-1 and o-2 stay exactly as seeded.
    """
    from engine.handlers import TwoWriterContractNotLiveError

    _defaults_hold()
    assert settings.sync_unlive_contract_refusal_enabled is True
    await seed_odoo(graph_driver, "res.partner:fm-r")
    before_node = await facility(graph_driver, "res.partner:fm-r")
    before_lines = await lines(graph_driver, "res.partner:fm-r")

    _s5778_arg1 = eie_row("res.partner:fm-r")
    with pytest.raises(TwoWriterContractNotLiveError, match="two_writer_contract_not_live: row 0"):
        await sync(_s5778_arg1, EIE_NODE)

    assert await facility(graph_driver, "res.partner:fm-r") == before_node
    assert await lines(graph_driver, "res.partner:fm-r") == before_lines
    assert set(before_lines) == set(ODOO_LINES)
    assert before_node is not None
    for name, value in ODOO_VALUES.items():
        assert (before_node[name], before_node[f"{name}_provenance"]) == (value, OBSERVED)


@pytest.mark.asyncio
async def test_flags_off_enriched_row_overwrites_observed_values_and_deletes_observed_lines_today(
    design_pack_deps: None, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Flag-off witness: with ``sync_unlive_contract_refusal_enabled`` off as well, today's last write wins."""
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", False)
    _defaults_hold()
    await seed_odoo(graph_driver, "res.partner:fm-a")

    result = await sync(eie_row("res.partner:fm-a"), EIE_NODE)
    # The row is accepted.
    assert result["status"] == "success", result
    assert result["synced_count"] == 1

    stored = await facility(graph_driver, "res.partner:fm-a")
    assert stored is not None
    # Last write wins: EIE's values replace Odoo's, the companions and node line_provenance become enriched.
    for name, value in EIE_VALUES.items():
        assert (stored[name], stored[f"{name}_provenance"]) == (value, ENRICHED)
    assert stored["line_provenance"] == ENRICHED
    # The X_confidence keys are not stored, and are counted as undeclared.
    for name in GOVERNED:
        assert f"{name}_confidence" not in stored
        assert result["undeclared_properties"][f"{name}_confidence"] == 1
    assert result["undeclared_properties"]["processed_polymers[].direction_confidence"] == 1

    # Odoo's keyed lines absent from EIE's list are deleted; only EIE's line remains.
    found = await lines(graph_driver, "res.partner:fm-a")
    assert set(found) == set(EIE_LINES)
    assert (found["e-1"]["code"], found["e-1"]["direction"], found["e-1"]["provenance"]) == ("PET", "out", ENRICHED)
    assert "direction_confidence" not in found["e-1"]


# ── (b) the four flags on, with the writer map ──────────────────────────────


@pytest.fixture
def two_writer_flags_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)
    monkeypatch.setattr(settings, "sync_extension_promotion_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})


@pytest.mark.asyncio
async def test_flags_on_enriched_row_keeps_observed_values_and_lines_today(
    design_pack_deps: None, graph_driver: Any, two_writer_flags_on: None
) -> None:
    await seed_odoo(graph_driver, "res.partner:fm-b")

    result = await sync(eie_row("res.partner:fm-b"), EIE_NODE)
    # The row is accepted.
    assert result["status"] == "success", result
    assert result["rows"] == [], result
    assert result["synced_count"] == 1, result

    stored = await facility(graph_driver, "res.partner:fm-b")
    assert stored is not None
    # Odoo's observed values survive.
    for name, value in ODOO_VALUES.items():
        assert (stored[name], stored[f"{name}_provenance"]) == (value, OBSERVED)
    # Odoo's observed lines survive, as Odoo wrote them.
    found = await lines(graph_driver, "res.partner:fm-b")
    for line_id, (code, direction) in ODOO_LINES.items():
        assert (found[line_id]["code"], found[line_id]["direction"], found[line_id]["provenance"]) == (
            code,
            direction,
            OBSERVED,
        )
    # EIE's own line was written beside them, enriched.
    assert (found["e-1"]["code"], found["e-1"]["direction"], found["e-1"]["provenance"]) == ("PET", "out", ENRICHED)


# ── (c) precedence on, writer-scoped delete off ─────────────────────────────


@pytest.mark.asyncio
async def test_precedence_on_writer_scoped_off_refuses_enriched_row_and_writes_nothing_today(
    design_pack_deps: None, graph_driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.handlers import ValidationError

    await seed_odoo(graph_driver, "res.partner:fm-c")
    before_node = await facility(graph_driver, "res.partner:fm-c")
    before_lines = await lines(graph_driver, "res.partner:fm-c")

    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})

    row = eie_row("res.partner:fm-c")
    with pytest.raises(ValidationError, match="line_provenance"):
        await sync(row, EIE_NODE)

    # Nothing written: the node and its lines are exactly as Odoo left them.
    assert await facility(graph_driver, "res.partner:fm-c") == before_node
    assert await lines(graph_driver, "res.partner:fm-c") == before_lines


# ── probes ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_flags_off_identity_only_row_creates_a_bare_facility_today(
    design_pack_deps: None, graph_driver: Any
) -> None:
    """(p1) An absent facility: the identity-only row creates it with facility_id and _tenant only."""
    _defaults_hold()
    await wipe(graph_driver, "res.partner:fm-p1-new")

    result = await sync({"facility_id": "res.partner:fm-p1-new"}, ODOO_NODE)
    assert result["status"] == "success", result

    assert await facility(graph_driver, "res.partner:fm-p1-new") == {
        "facility_id": "res.partner:fm-p1-new",
        "_tenant": PLASTICOS,
    }
    assert await lines(graph_driver, "res.partner:fm-p1-new") == {}


@pytest.mark.asyncio
async def test_flags_off_identity_only_row_changes_nothing_on_an_existing_facility_today(
    design_pack_deps: None, graph_driver: Any
) -> None:
    """(p1) An existing facility: only _tenant is set again; no other property and no PROCESSES line changes."""
    _defaults_hold()
    await seed_odoo(graph_driver, "res.partner:fm-p1-old")
    before_node = await facility(graph_driver, "res.partner:fm-p1-old")
    before_lines = await lines(graph_driver, "res.partner:fm-p1-old")
    assert before_node is not None
    assert before_node["_tenant"] == PLASTICOS

    result = await sync({"facility_id": "res.partner:fm-p1-old"}, ODOO_NODE)
    assert result["status"] == "success", result

    assert await facility(graph_driver, "res.partner:fm-p1-old") == before_node
    assert await lines(graph_driver, "res.partner:fm-p1-old") == before_lines


async def facility_count(graph_driver: Any) -> int:
    rows = await graph_driver.execute_query(
        "MATCH (f:Facility) RETURN count(f) AS n", parameters={}, database=PLASTICOS
    )
    return int(rows[0]["n"])


@pytest.mark.asyncio
async def test_flags_off_row_without_facility_id_is_refused_and_writes_nothing_today(
    design_pack_deps: None, graph_driver: Any
) -> None:
    """(p2) batch [{}] with the flags off: refused by the row contract, nothing written.

    The typed-row check (``sync_row_type_validation_enabled``, default on) names the missing id
    and raises ``SyncRowRejectedError``. The pack's Facility endpoint declares
    ``refnamespace: res.partner`` (1.7.0); while the typed-row check runs, the D-13 namespace
    check leaves a missing node id to it (#846).
    """
    from engine.handlers import SyncRowRejectedError

    _defaults_hold()
    assert settings.sync_row_type_validation_enabled is True
    before = await facility_count(graph_driver)

    with pytest.raises(SyncRowRejectedError) as refused:
        await sync({}, ODOO_NODE)
    assert type(refused.value) is SyncRowRejectedError
    assert refused.value.defects == ["row 0 facility_id: expected string (required id), got missing"]
    assert str(refused.value) == (
        "Sync refused, nothing written: 1 defect(s): row 0 facility_id: expected string (required id), got missing"
    )

    assert await facility_count(graph_driver) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("node", "reason"),
    [(EIE_NODE, "line_provenance_absent"), ("unmapped-writer-node", "writer_node_unmapped")],
)
async def test_writer_scoped_on_row_without_facility_id_is_acked_refused_and_writes_nothing_today(
    design_pack_deps: None, graph_driver: Any, monkeypatch: pytest.MonkeyPatch, node: str, reason: str
) -> None:
    """(p2) batch [{}] with writer-scoped delete on and the writer map: one refused ack row, nothing written."""
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {ODOO_NODE: OBSERVED, EIE_NODE: ENRICHED})
    before = await facility_count(graph_driver)

    result = await sync({}, node)

    assert result["ack_schema"] == "l9.ceg.sync-ack/v1", result
    (row,) = result["rows"]
    assert (row["id"], row["outcome"], row["reason"]) == ("", "refused", reason), result
    assert await facility_count(graph_driver) == before
