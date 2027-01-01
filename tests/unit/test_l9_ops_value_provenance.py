"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-ops, sync, provenance, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-OPERATIONALIZATION-01, ``l9-ops`` since 0.5.0: Repository ``revision`` and ``packet_id`` declare
their ``<name>_provenance`` companion (``engine/sync/row_contract.py`` "value provenance"), so a peer
writer (an EIE ``l9-ops`` cartridge under ``eie-ceg-sync/v2``) can label the value it sends. Nothing
else is governed, and the lowering tool's committed Repository rows are admitted unchanged.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.config.schema import DomainSpec, PropertyType, SyncEndpointSpec
from engine.config.settings import settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import (
    LINE_PROVENANCE,
    PROVENANCE_SUFFIX,
    PROVENANCE_VALUES,
    SYNC_VERSION,
    SyncRowContract,
    endpoint_shape_defects,
    provenance_defects,
    provenance_governed,
)
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACK = DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml"
BATCHES = ROOT / "tests/fixtures/l9_ops_topology/slice-1/batches.jsonl"
GOVERNED = frozenset({"revision", "packet_id"})


def _spec() -> DomainSpec:
    return validate_native_bytes(PACK.read_bytes(), "l9-ops", complete=True)


def _endpoint(spec: DomainSpec, name: str) -> SyncEndpointSpec:
    assert spec.sync is not None
    (endpoint,) = [e for e in spec.sync.endpoints if e.path == f"/v1/sync/{name}"]
    return endpoint


def _committed(entity_type: str) -> list[dict[str, Any]]:
    payloads = [json.loads(line) for line in BATCHES.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [row for p in payloads if p.get("entity_type") == entity_type for row in p["batch"]]
    assert rows
    return rows


def test_pack_is_the_proposed_0_12_0() -> None:
    assert _spec().domain.version == "0.12.0-proposed"


def test_the_0_12_review_packet_names_the_exact_bytes_to_approve() -> None:
    """The digest in the review packet is that of this source with its two lines relabelled, and those bytes load."""
    source = PACK.read_bytes()
    relabel = {
        b"\n  version: 0.12.0-proposed\n": b"\n  version: 0.12.0-reviewed\n",
        b'\n# "-proposed" is deliberate and must not be relabelled reviewed/production.\n': (
            b'\n# "-reviewed" means a named reviewer approved these exact bytes; see its receipt.\n'
        ),
    }
    reviewed = source
    for old, new in relabel.items():
        assert reviewed.count(old) == 1
        reviewed = reviewed.replace(old, new)
    campaign = ROOT / "docs/campaigns/l9-domain-operationalization-01-12-26-26"
    packet = (campaign / "PACK-REVIEW-0.12.0.md").read_text(encoding="utf-8")
    assert packet.count(hashlib.sha256(source).hexdigest()) == 1
    assert packet.count(hashlib.sha256(reviewed).hexdigest()) == 2
    assert (
        validate_native_bytes(reviewed, "l9-ops", complete=True, require_reviewed=True).domain.version
        == "0.12.0-reviewed"
    )


def test_the_pack_carries_currentness_in_no_threshold_and_no_dimension() -> None:
    spec = _spec()
    assert b"\ndecision_arbitration:" not in PACK.read_bytes()
    assert not spec.decision_arbitration.enabled
    assert spec.decision_arbitration.constraints == []
    providers = [d.name for d in spec.scoring.dimensions if "capability_providers" in (d.matchdirections or [])]
    assert providers == ["capability_breadth", "observed_dependents"]
    assert all(d.defaultweight > 0 for d in spec.scoring.dimensions)


def test_the_breadth_and_the_status_read_the_same_evidence_prefix() -> None:
    spec = _spec()
    assert {entry.evidencerefprefix for entry in spec.factstatus} == {"topology:{observer}/"}
    stated = [d.name for d in spec.scoring.dimensions if "'topology:' + " in str(d.expression)]
    assert stated == ["capability_breadth"]  # the one score that reads what the newest packet states
    (breadth,) = [d for d in spec.scoring.dimensions if d.name == "capability_breadth"]
    assert "= 'topology:' + candidate.packet_id + '/'" in str(breadth.expression)


def test_every_expression_over_observed_edges_skips_a_withdrawn_one() -> None:
    observed = {"PROVIDES", "DEPENDS_ON", "DECLARED_IN"}
    for dimension in _spec().scoring.dimensions:
        for edge_type in observed:
            found = str(dimension.expression)
            assert f"-[:{edge_type}]-" not in found, dimension.name  # an unnamed edge cannot be tested


def test_repository_governs_exactly_revision_and_packet_id() -> None:
    by_label = {n.label: n for n in _spec().ontology.nodes}
    repository = by_label["Repository"].properties
    by_name = {p.name: p for p in repository}
    assert provenance_governed(repository) == GOVERNED
    # Under the shipped defaults the marker alone is the one flagged declaration
    # (frozen contract v1 gates its exemption on writer-scoped being on); the
    # companions themselves are clean.
    assert provenance_defects("Repository", repository, marker_counts=True) == [
        "Repository property 'line_provenance': provenance companion of no storable property declared beside it"
    ]
    for name in GOVERNED:
        companion = by_name[f"{name}{PROVENANCE_SUFFIX}"]
        assert companion.type is PropertyType.ENUM
        assert set(companion.values or []) == PROVENANCE_VALUES == {"observed", "enriched"}
        assert not companion.required
        assert not companion.wire_only
    # Two-writer row marker (0.11.0): declared so a peer writer may label rows enriched and,
    # with the withdrawal flags on in both engines, withdraw by name. Under the shipped
    # defaults (both flags off) the pack validates and serves unchanged; the row contract
    # admits the marker only once writer-scoped line delete is on (frozen contract v1),
    # and precedence alone refuses the marked endpoint at construction — the boot check
    # forbids that half-configuration for a served marker domain.
    marker = by_name[LINE_PROVENANCE]
    assert marker.type is PropertyType.ENUM
    assert set(marker.values or []) == PROVENANCE_VALUES == {"observed", "enriched"}
    assert not marker.required
    assert not marker.wire_only
    assert by_name[SYNC_VERSION].type is PropertyType.INT
    assert _endpoint(_spec(), "repositories").staleguard
    # The companions and the row marker are the only provenance declarations in the pack.
    for label, node in by_label.items():
        if label != "Repository":
            assert [p.name for p in node.properties if p.name.endswith(PROVENANCE_SUFFIX)] == [], label
            assert LINE_PROVENANCE not in {p.name for p in node.properties}, label
            assert provenance_governed(node.properties) == frozenset(), label


def test_declarations_are_admitted_with_provenance_precedence_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Precedence alone refuses the marked endpoint; the two-writer chain admits it.

    Frozen contract v1: the marker exemption in ``provenance_defects`` is gated on
    ``sync_writer_scoped_line_delete_enabled``. With precedence on but writer-scoped
    off, contract construction raises the companion defect (the same refusal the
    twowriter/plasticos packs pin). With both on, the companions are governed.
    """
    spec = _spec()
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    endpoint = _endpoint(spec, "repositories")
    with pytest.raises(ValueError, match="provenance companion of no storable property"):
        SyncRowContract.from_spec(spec, endpoint)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    assert endpoint_shape_defects(spec, endpoint) == []
    assert SyncRowContract.from_spec(spec, endpoint).governed == GOVERNED


@pytest.mark.parametrize("precedence", [False, True], ids=["default-flags", "precedence-on"])
def test_committed_lowering_rows_are_still_admitted(monkeypatch: pytest.MonkeyPatch, precedence: bool) -> None:
    """The slice-1 rows carry no companion and pass the row contract unchanged.

    Default flags: admitted unchanged (the marker is inert). Precedence-on alone
    refuses the marked endpoint at construction, as above; the versioned-row
    behaviour is then pinned under the full two-writer chain.
    """
    spec = _spec()
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", precedence)
    if precedence:
        monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    for name in ("repositories", "capabilities"):
        rows = _committed(name)
        assert not any(key.endswith(PROVENANCE_SUFFIX) for row in rows for key in row)
        contract = SyncRowContract.from_spec(spec, _endpoint(spec, name))
        if precedence:
            assert all("sync_version" in defect for defect in contract.defects(rows, refuse_undeclared=True))
            assert contract.defects(rows, refuse_undeclared=True)
            rows = [{**row, "sync_version": 1} for row in rows]
        assert contract.defects(rows, refuse_undeclared=True) == [], name


def test_lowering_rows_project_byte_for_byte() -> None:
    """With default flags the declared projection keeps every key of a lowered Repository row."""
    spec = _spec()
    endpoint = _endpoint(spec, "repositories")
    rows = _committed("repositories")
    projected, dropped = SyncGenerator(spec).project_batch(endpoint, rows)
    assert dropped == {}
    assert [row["node"] for row in projected] == rows


def test_a_labelled_observed_row_is_admitted() -> None:
    """What a full-mode peer sends: the value beside its companion."""
    spec = _spec()
    endpoint = _endpoint(spec, "repositories")
    row = dict(_committed("repositories")[0]) | {"revision_provenance": "observed", "packet_id_provenance": "observed"}
    contract = SyncRowContract.from_spec(spec, endpoint)
    assert contract.defects([row], refuse_undeclared=True) == []
    assert contract.defects([row | {"revision_provenance": "guessed"}], refuse_undeclared=True) != []


def _review_packet() -> str:
    path = ROOT / "docs/campaigns/l9-domain-operationalization-01-12-26-26/PACK-REVIEW-0.10.0.md"
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_review_packet_does_not_say_that_an_older_engine_accepts_the_pack() -> None:
    """F-938-2: complete native admission refuses an unknown top-level key, so CEG 2.8.0 does not load these bytes."""
    source = (ROOT / "engine/config/loader.py").read_text(encoding="utf-8")
    assert "Complete native admission refuses unknown top-level keys" in source
    assert "An engine older than this change ignores the new parts" not in _review_packet()


def test_the_review_packet_does_not_deny_a_status_that_a_score_carries() -> None:
    """F-938-3: ``current_statement`` is 1 for a stated reference and 0 for an unconfirmed one, at weight 0.4."""
    carriers = {
        dimension.name
        for dimension in _spec().scoring.dimensions
        if "packet_id" in str(dimension.expression) and dimension.name != "capability_breadth"  # authorized
    }
    assert not carriers or "no score carries the status" not in _review_packet(), carriers
