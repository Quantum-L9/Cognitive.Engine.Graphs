"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, config, domain-settings, two-writer]
owner: engine-team
status: active
--- /L9_META ---

DOMAIN-SETTINGS: with ``SYNC_LINE_PROVENANCE_MARKER_ENABLED`` off for ``l9-ops``, its pack's ``line_provenance``
is an ordinary optional field. Whatever the two-writer settings are for the process, the pack is served, its
feed's rows (which carry no label) are admitted, and PlasticOS keeps the two-writer contract exactly as before.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from engine.config import loader as loader_module
from engine.config.loader import DomainNotFoundError, DomainPackLoader
from engine.config.schema import DomainSpec
from engine.config.settings import Settings, domain_declares_line_provenance, settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import SyncRowContract, writer_admission
from engine.sync.writer_context import writer_node

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "design_packs"
MARKER = "SYNC_LINE_PROVENANCE_MARKER_ENABLED"
PRECEDENCE, SCOPED = "sync_provenance_precedence_enabled", "sync_writer_scoped_line_delete_enabled"
CAPTURE, WITHDRAW = "sync_enriched_extension_capture_enabled", "sync_enriched_withdrawal_enabled"
CONFLICT, MAP = "sync_conflict_marker_enabled", "sync_writer_node_provenance"
WRITERS = {"odoo-plasticos-sync": "observed", "enrichment-engine": "enriched"}
STATES: dict[str, dict[str, Any]] = {
    "none": {},
    "first only": {PRECEDENCE: True},
    "both": {PRECEDENCE: True, SCOPED: True},
    "both, map": {PRECEDENCE: True, SCOPED: True, MAP: WRITERS},
    "both, map, dependents": {PRECEDENCE: True, SCOPED: True, MAP: WRITERS, CAPTURE: True, WITHDRAW: True}
    | {CONFLICT: True},
}
NEEDS = ("sync_declared_projection_enabled", "buyer_line_identity_enabled", "ingress_packet_audit_enabled")


@pytest.fixture
def packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DomainPackLoader:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    for domain_id in ("l9-ops", "plasticos"):
        shutil.copytree(PACKS / domain_id, tmp_path / domain_id)
    return DomainPackLoader(str(tmp_path))


def _state(monkeypatch: pytest.MonkeyPatch, name: str, *, off_for: str | None) -> None:
    off = dict.fromkeys((PRECEDENCE, SCOPED, CAPTURE, WITHDRAW, CONFLICT), False)
    values = off | {MAP: {}} | STATES[name] | dict.fromkeys(NEEDS, True)
    overrides = {off_for: {MARKER: False}} if off_for else {}
    Settings(**values, domain_setting_overrides=overrides)  # the process starts with them
    for field, value in values.items():
        monkeypatch.setattr(settings, field, value)
    monkeypatch.setattr(settings, "domain_setting_overrides", overrides)


def _endpoint(spec: DomainSpec, label: str) -> Any:
    assert spec.sync is not None
    return next(e for e in spec.sync.endpoints if e.targetnode == label)


@pytest.mark.parametrize("state", STATES)
def test_the_named_domain_is_served_and_its_feed_admitted_in_every_state(
    packs: DomainPackLoader, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    _state(monkeypatch, state, off_for="l9-ops")
    spec = packs.load_domain("l9-ops")
    endpoint = _endpoint(spec, "Repository")
    rows = [{"repository_id": "o/r", "sync_version": 7}]
    with writer_node("l9-ops-topology"):
        admission = writer_admission(spec, endpoint, rows)
    assert (admission.applies, admission.admitted, admission.refusals) == (False, rows, [])
    assert domain_declares_line_provenance(spec) is False  # nor does it stop the start
    contract = SyncRowContract.from_spec(spec, endpoint)
    assert (contract.writer_scoped, contract.captures_extensions, contract._carries_markers()) == (False, False, False)
    assert contract.governed == frozenset()  # one writer: nothing is ranked or labelled
    assert contract.version_defects([{"repository_id": "o/r"}]) == []  # a feed without versions loads too
    assert "line_provenance" in contract.stored  # still a declared field, kept when a row names it
    assert "_withdrawn" not in SyncGenerator(spec).generate_sync_query(endpoint, [])


@pytest.mark.parametrize("state", ["both", "both, map", "both, map, dependents"])
def test_the_dependent_settings_change_nothing_for_the_named_domain(
    packs: DomainPackLoader, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """They act on two-writer rows only: every node statement is the one precedence alone gives."""

    def statements() -> list[str]:
        spec = packs.load_domain("l9-ops")
        assert spec.sync is not None
        return [SyncGenerator(spec).generate_sync_query(e, []) for e in spec.sync.endpoints if not e.targetedge]

    _state(monkeypatch, "first only", off_for="l9-ops")
    alone = statements()
    _state(monkeypatch, state, off_for="l9-ops")
    assert statements() == alone


def test_without_it_the_marker_does_what_it_did(packs: DomainPackLoader, monkeypatch: pytest.MonkeyPatch) -> None:
    """The control: what the setting is for, and proof the tests above can fail."""
    _state(monkeypatch, "both, map", off_for=None)
    spec = packs.load_domain("l9-ops")
    with writer_node("l9-ops-topology"):
        refused = writer_admission(spec, _endpoint(spec, "Repository"), [{"repository_id": "o/r", "sync_version": 7}])
    assert [r.reason for r in refused.refusals] == ["writer_node_unmapped"]
    assert domain_declares_line_provenance(spec) is True
    _state(monkeypatch, "first only", off_for=None)
    fresh = DomainPackLoader(str(packs._base_path))
    with pytest.raises(DomainNotFoundError, match="withheld"):
        fresh.load_domain("l9-ops")


@pytest.mark.parametrize("state", ["none", "both", "both, map", "both, map, dependents"])
def test_plasticos_keeps_the_contract_beside_it(
    packs: DomainPackLoader, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    def seen() -> tuple[Any, ...]:
        spec = packs.load_domain("plasticos")
        assert spec.sync is not None
        endpoint = _endpoint(spec, "Facility")
        row = {"facility_id": "f", "sync_version": 1, "line_provenance": "observed"}
        with writer_node("odoo-plasticos-sync"):
            admission = writer_admission(spec, endpoint, [row, {"facility_id": "g", "sync_version": 1}])
        statements = [SyncGenerator(spec).generate_sync_query(e, []) for e in spec.sync.endpoints if not e.targetedge]
        return statements, admission.applies, admission.admitted, admission.refusals

    _state(monkeypatch, state, off_for=None)
    before = seen()
    _state(monkeypatch, state, off_for="l9-ops")
    assert seen() == before


def test_a_labelled_row_is_refused_as_with_the_contract_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import TwoWriterContractNotLiveError, _refuse_unlive_two_writer_batch

    _state(monkeypatch, "both, map", off_for="l9-ops")
    rows = [{"repository_id": "o/r", "line_provenance": "enriched"}]
    with pytest.raises(TwoWriterContractNotLiveError):
        _refuse_unlive_two_writer_batch(rows, tenant="l9-ops", domain_id="l9-ops")
    _refuse_unlive_two_writer_batch(rows, tenant="plasticos", domain_id="plasticos")


def test_only_a_domain_can_switch_it_off() -> None:
    with pytest.raises(ValidationError, match="only for a domain"):
        Settings(sync_line_provenance_marker_enabled=False)
