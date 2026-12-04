"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, m2-l3, withdrawal, sync-version, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit (M2-L3, PR #660 @ 146a9b59 / 8aa16f90): the version bound of a contract v1 Half B withdrawal.

SPEC "Half B": a row with ``line_provenance: enriched``, ``sync_version`` **above the stored one**, and
``withdrawn_fields`` removes the stored enriched value. The writer-scoped stale guard treats only a lower
version as stale (``incoming < stored``), so a row at an *equal* version is applied.

* (a) an equal-version replay of a withdrawal of an already withdrawn value changes nothing (idempotent).
* (b) a withdrawal at the *same* version as the enriched row that wrote the value must not remove it: that
  value is not older than the withdrawal, and the spec only lets a row above the stored version withdraw.
  Today it is removed (the finding).
* (c) the key is scoped: off the two-writer line contract, or with the flag off, ``withdrawn_fields`` is an
  undeclared key that the declared projection drops, and nothing is withdrawn.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.sync.generator import SyncGenerator
from engine.sync.writer_context import writer_node
from tests.integration.m2_first_proof import test_first_proof_real_graph as m2_l1
from tests.integration.m2_first_proof.test_first_proof_real_graph import (
    ENRICHED,
    LIGHT,
    REQUEST_REGION,
    World,
    base_rows,
    enriched,
)
from tests.integration.m2_retraction.test_retraction_real_graph import WITHDRAWAL_FLAG, set_flag, withdrawal

pytestmark = pytest.mark.integration

proof_flags = m2_l1.proof_flags
world = m2_l1.world


@pytest.mark.asyncio
async def test_audit_an_equal_version_replay_of_a_withdrawal_changes_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(monkeypatch, WITHDRAWAL_FLAG, True)
    await world.sync(*base_rows())
    await world.sync(enriched(LIGHT, 2, region=REQUEST_REGION))
    first = await world.sync(withdrawal(LIGHT, 3, "region"))
    assert first["withdrawals"]["withdrawn"] == [{"id": LIGHT, "field": "region"}], first
    before = await world.graph()

    replay = await world.sync(withdrawal(LIGHT, 3, "region"))
    assert replay["withdrawals"] == {"withdrawn": [], "not_applicable_observed": []}, replay
    assert await world.graph() == before


@pytest.mark.asyncio
async def test_audit_a_withdrawal_at_the_same_version_as_the_enriched_value_does_not_remove_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC Half B: only a row *above* the stored version withdraws. Equal is not above."""
    set_flag(monkeypatch, WITHDRAWAL_FLAG, True)
    await world.sync(*base_rows())
    await world.sync(enriched(LIGHT, 3, region=REQUEST_REGION))  # a different row wrote West at v3
    before = await world.station(LIGHT)
    assert (before["region"], before["region_provenance"]) == (REQUEST_REGION, ENRICHED), before

    result = await world.sync(withdrawal(LIGHT, 3, "region"))  # equal version, not above the stored one
    stored = await world.station(LIGHT)
    assert (stored.get("region"), stored.get("region_provenance")) == (REQUEST_REGION, ENRICHED), (
        "a withdrawal at the same sync_version as the enriched value removed it; the spec requires a version "
        f"above the stored one: {result}"
    )
    assert (result.get("withdrawals") or {}).get("withdrawn") == [], result


def _project(pack: str, monkeypatch: pytest.MonkeyPatch, *, withdrawal_on: bool) -> tuple[list[Any], dict[str, int]]:
    from engine.config.settings import settings as live

    monkeypatch.setattr(live, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(live, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(live, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(live, "sync_writer_node_provenance", {"eie": ENRICHED})
    set_flag(monkeypatch, WITHDRAWAL_FLAG, withdrawal_on)
    root = m2_l1.PACKS if pack == "synthneutral" else m2_l1.PACKS.parents[0] / "action_graph"
    spec = DomainPackLoader(config_path=str(root)).load_domain(pack)
    endpoint = spec.sync.endpoints[0]
    row: dict[str, Any] = {endpoint.idproperty: "x1", "line_provenance": ENRICHED, "withdrawn_fields": ["region"]}
    if pack == "synthneutral":
        row["sync_version"] = 2
    with writer_node("eie"):
        return SyncGenerator(spec).project_batch(endpoint, [row])


def test_audit_with_the_flag_off_withdrawn_fields_is_an_undeclared_key(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, dropped = _project("synthneutral", monkeypatch, withdrawal_on=False)
    assert dropped.get("withdrawn_fields") == 1, dropped
    assert "withdrawn" not in rows[0], rows
    assert "withdraw" not in rows[0], rows


def test_audit_off_the_two_writer_line_contract_withdrawn_fields_is_an_undeclared_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows, dropped = _project("action-proof", monkeypatch, withdrawal_on=True)
    assert dropped.get("withdrawn_fields") == 1, dropped
    assert "withdrawn" not in rows[0], rows
    assert "withdraw" not in rows[0], rows
    assert settings.sync_writer_scoped_line_delete_enabled  # the contract flag is on; the target simply has no lines
