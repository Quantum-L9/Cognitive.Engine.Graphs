"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-ops, sync, provenance, eie-consumer, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-OPERATIONALIZATION-01 increment 3 (2026-12-31): CEG qualifies as the
first operational consumer of EIE ``l9-ops`` intelligence. The EIE sender side
(``sync_field_set.select``/``label`` + ``packet_router.project_graph_sync_row``
in Enrichment.Inference.Engine) projects Repository rows carrying exactly
``revision`` + ``packet_id`` with their ``<name>_provenance`` companions and,
since pack 0.10.0, a durable ``sync_version``. This suite proves CEG's row
contract admits those exact shapes -- observed and enriched -- refuses
derived/evidence-only fields and bad companion values, and that the joint
retraction Half B vocabulary (``withdrawn_fields``, conflict markers) does
not apply to this endpoint: Repository declares per-field companions but no
``line_provenance``, so it stays a one-row-shape endpoint and EIE's sender
refuses withdrawals for ``l9-ops`` rather than emitting them.

Offline: no graph, no network. The live two-writer admission path (flags on,
writer attestation) is covered by ``tests/integration/test_unlive_contract_refusal.py``
and remains an operator-run surface; nothing here flips a flag in settings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.config.schema import DomainSpec, SyncEndpointSpec
from engine.config.settings import settings
from engine.sync.row_contract import (
    LINE_PROVENANCE,
    WITHDRAWN_FIELDS,
    SyncRowContract,
)
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACK = DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml"
BATCHES = ROOT / "tests/fixtures/l9_ops_topology/slice-1/batches.jsonl"
REVISION = "git:" + "0" * 40
PACKET = "packet:" + "0" * 64
# EIE evidence-only terms (cartridge aggregates/computed fields): CEG's pack
# declares none of them on Repository, so a row carrying one is refused.
DERIVED_FIELDS = (
    "provided_capability_count",
    "provided_capability_kinds",
    "repository_dependency_count",
    "repository_dependent_count",
    "provides_capabilities",
    "has_observed_dependents",
    "is_dependency_integration_point",
)


def _spec() -> DomainSpec:
    return validate_native_bytes(PACK.read_bytes(), "l9-ops", complete=True)


def _endpoint(spec: DomainSpec) -> SyncEndpointSpec:
    assert spec.sync is not None
    (endpoint,) = [e for e in spec.sync.endpoints if e.path == "/v1/sync/repositories"]
    return endpoint


def _committed_repository() -> dict[str, Any]:
    payloads = [json.loads(line) for line in BATCHES.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [row for p in payloads if p.get("entity_type") == "repositories" for row in p["batch"]]
    assert rows
    return dict(rows[0])


def _eie_row(**overrides: Any) -> dict[str, Any]:
    """The row EIE's sender projects for one observed Repository (full mode)."""
    row: dict[str, Any] = {
        "repository_id": "repo:x/y",
        "revision": REVISION,
        "revision_provenance": "observed",
        "packet_id": PACKET,
        "packet_id_provenance": "observed",
    }
    row.update(overrides)
    return row


def _contract(spec: DomainSpec) -> SyncRowContract:
    return SyncRowContract.from_spec(spec, _endpoint(spec))


# ── The EIE sender's exact row shapes are admitted ───────────────────────────


def test_the_eie_observed_row_is_admitted() -> None:
    spec = _spec()
    contract = _contract(spec)
    assert contract.governed == frozenset({"revision", "packet_id"})
    assert contract.defects([_eie_row()], refuse_undeclared=True) == []


def test_the_eie_enriched_row_is_admitted_with_precedence_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """An admitted derived value travels labelled ``enriched``; CEG admits it as such."""
    spec = _spec()
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    contract = _contract(spec)
    enriched = _eie_row(revision_provenance="enriched")
    # With precedence on, a sync_version-declaring endpoint takes versioned rows.
    assert contract.defects([enriched], refuse_undeclared=True) != []
    versioned = {**enriched, "sync_version": 3}
    assert contract.defects([versioned], refuse_undeclared=True) == []


def test_a_lowering_row_gains_the_eie_companions_unchanged() -> None:
    """The Topology lowering row plus EIE's companions: admitted, nothing dropped."""
    spec = _spec()
    contract = _contract(spec)
    row = _committed_repository() | {
        "revision_provenance": "observed",
        "packet_id_provenance": "observed",
    }
    assert contract.defects([row], refuse_undeclared=True) == []


# ── Derived intelligence stays out of CEG ────────────────────────────────────


@pytest.mark.parametrize("field", DERIVED_FIELDS)
def test_a_derived_field_row_is_refused(field: str) -> None:
    """No EIE aggregate/computed field is declared on Repository: refuse, never store."""
    spec = _spec()
    contract = _contract(spec)
    row = _eie_row(**{field: 1})
    assert contract.defects([row], refuse_undeclared=True) != []


def test_a_bad_companion_value_is_refused() -> None:
    spec = _spec()
    contract = _contract(spec)
    row = _eie_row(revision_provenance="guessed")
    assert contract.defects([row], refuse_undeclared=True) != []


def test_an_unlabelled_value_row_is_admitted_as_today() -> None:
    """Backwards compatibility: companions are optional labels, not requirements."""
    spec = _spec()
    contract = _contract(spec)
    row = {"repository_id": "repo:x/y", "revision": REVISION, "packet_id": PACKET}
    assert contract.defects([row], refuse_undeclared=True) == []


# ── sync_version staleguard: the sender's durable version is the row's ──────


def test_sync_version_is_declared_and_typed_int() -> None:
    spec = _spec()
    by_label = {n.label: n for n in spec.ontology.nodes}
    by_name = {p.name: p for p in by_label["Repository"].properties}
    assert by_name["sync_version"].type.value == "int"
    assert _endpoint(spec).staleguard


# ── Withdrawal / conflict markers do not apply to this endpoint ─────────────


def test_repository_declares_no_line_provenance_so_half_b_cannot_apply() -> None:
    """Joint retraction Half B rides ``line_provenance: enriched`` rows only.

    Repository declares per-field companions and no row marker, so an EIE
    withdrawal for ``l9-ops`` is refused at the sender and, if ever sent,
    ``withdrawn_fields`` is not a declared row key here.
    """
    spec = _spec()
    by_label = {n.label: n for n in spec.ontology.nodes}
    names = {p.name for p in by_label["Repository"].properties}
    assert LINE_PROVENANCE not in names
    assert WITHDRAWN_FIELDS not in names
    contract = _contract(spec)
    assert not contract.writer_scoped
    row = _eie_row(**{WITHDRAWN_FIELDS: ["revision"]})
    assert contract.defects([row], refuse_undeclared=True) != []


def test_conflict_marker_companions_are_not_declared_on_repository() -> None:
    """``F_state``/``F_conflict`` markers require a writer-scoped endpoint; none here."""
    spec = _spec()
    contract = _contract(spec)
    assert not contract.writer_scoped
    row = _eie_row(revision_state="conflicting")
    assert contract.defects([row], refuse_undeclared=True) != []
