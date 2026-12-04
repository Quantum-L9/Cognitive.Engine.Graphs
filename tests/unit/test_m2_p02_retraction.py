"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, m2, retraction, withdrawal, inference, sync]
owner: engine-team
status: active
--- /L9_META ---

M2-L3 (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE, census row M2-P02, joint retraction contract v1), unit witnesses.

* L3-4: with both flags off every statement M2-L3 touches, the withdrawal row's projection and an assert
  element are byte-identical to ``main``. ``MAIN_DIGESTS`` are the sha256 of what ``main`` (``e1504b9``)
  generates for the same inputs, computed from that tree's own code; turning a flag on changes them.
* ``sync_enriched_withdrawal_enabled`` without the two-writer contract refuses start-up (``Settings``).
* Half A: which accepted findings are retracted, and why; the retract element passes egress in its
  admitted shape only. Half B: who may withdraw, and what.
* L3-7: both flags are bools, default off, documented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from engine.config.loader import DomainPackLoader
from engine.config.settings import WRITER_SCOPED_LINE_DELETE_REQUIRES, Settings, settings
from engine.feedback import graph_inference_trigger as trigger
from engine.gate_egress import build_inference_outputs
from engine.inference_rule_registry import InferenceResult
from engine.sync.generator import SyncGenerator
from engine.sync.writer_context import writer_node

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "tests" / "fixtures" / "test_only_packs"
FLAGS = ("graph_inference_retraction_enabled", "sync_enriched_withdrawal_enabled")
GEO = "infer_geography_from_postal_code"

# sha256 of what main (e1504b9) generates for the inputs below (computed from that tree's code).
MAIN_DIGESTS = {
    "assert_outputs": "860e229d45ee147c919cb616146981be3189f8fb1fcafdc295dc87cba6777fe5",
    "record_delivery": "fa6595e192e351840c4f6563a3231f84390777746906b3f0612972a317ac5742",
    "record_delivery_ordered": "ad4ee322658bf1ae53b1c0d8a85159bdedd2053857fe4a801efc125ab60700bf",
    "record_evaluations[ordering=False]": "a71a9cdd85aa66cad99905d96f6324cd29089038dc5f7bb54878a63bdc6f9ee8",
    "record_evaluations[ordering=True]": "a7b65a3165fe6d15ebb933d6dd1371209cdaa4a9ff2a8ae5c767853ba58a6856",
    "withdrawal_row_projection": "90914b513e94f9a13e78c6a8a4a78cdf12421aedc1ebeea4bfe534b76bde4a23",
    "writer_scoped_sync": "7b9a4c18544f200faebe3f2ef8de529ce3d82ddd79cea030d4615ce5c833c473",
}


class RecordingDriver:
    def __init__(self) -> None:
        self.cypher: list[str] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[Any]:
        self.cypher.append(cypher)
        return []


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spec() -> Any:
    return DomainPackLoader(config_path=str(PACKS)).load_domain("synthneutral")


def _two_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_declared_projection_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {"odoo": "observed", "eie": "enriched"})


async def _digests(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The same inputs main's digests were computed from."""
    spec = _spec()
    out: dict[str, str] = {}
    for ordering in (False, True):
        monkeypatch.setattr(settings, "graph_inference_delivery_ordering_enabled", ordering)
        driver = RecordingDriver()
        await trigger.record_evaluations(driver, spec, tenant="t", label="Station", rows=[{"entity_id": "x"}])
        out[f"record_evaluations[ordering={ordering}]"] = _digest(driver.cypher[0])
    driver = RecordingDriver()
    await trigger.record_delivery(
        driver, spec, tenant="t", label="Station", entity_id="x", pending_key="k", status="accepted", detail=""
    )
    out["record_delivery"] = _digest(driver.cypher[0])
    driver = RecordingDriver()
    await trigger._record_delivery_ordered(
        driver,
        spec,
        tenant="t",
        label="Station",
        entity_id="x",
        pending_key="k",
        status="accepted",
        detail="",
        wire_key=None,
        sent_outputs_digest=None,
        seq=1,
        claim_id="c",
    )
    out["record_delivery_ordered"] = _digest(driver.cypher[0])
    _two_writer(monkeypatch)
    endpoint = spec.sync.endpoints[0]
    generator = SyncGenerator(spec)
    out["writer_scoped_sync"] = _digest(generator.generate_sync_query(endpoint, []))
    with writer_node("eie"):
        rows, dropped = generator.project_batch(
            endpoint,
            [{"station_id": "s", "sync_version": 2, "line_provenance": "enriched", "withdrawn_fields": ["region"]}],
        )
    out["withdrawal_row_projection"] = _digest(json.dumps([rows, dropped], sort_keys=True, default=str))
    out["assert_outputs"] = _digest(
        json.dumps(
            build_inference_outputs("x", [{"field": "region", "value": "West", "confidence": 0.9, "rule": "r"}]),
            sort_keys=True,
        )
    )
    return out


# ── L3-4 / L3-7: flags, start-up, byte identity ──────────────────────────────────


@pytest.mark.parametrize("name", FLAGS)
def test_each_lane_flag_is_a_bool_that_defaults_off_and_is_documented(name: str) -> None:
    field = Settings.model_fields[name]
    assert (field.annotation, field.default) == (bool, False)
    assert name in (ROOT / "docs" / "FEATURE_GATES.md").read_text(encoding="utf-8")


def test_withdrawal_without_the_two_writer_contract_refuses_start_up() -> None:
    with pytest.raises(ValidationError, match="sync_enriched_withdrawal_enabled requires sync_provenance_precedence"):
        Settings(sync_enriched_withdrawal_enabled=True, sync_provenance_precedence_enabled=False)
    with pytest.raises(ValidationError, match="sync_writer_scoped_line_delete_enabled"):
        Settings(sync_enriched_withdrawal_enabled=True, sync_provenance_precedence_enabled=True)
    on = dict.fromkeys(WRITER_SCOPED_LINE_DELETE_REQUIRES, True)
    live = Settings(sync_enriched_withdrawal_enabled=True, sync_writer_scoped_line_delete_enabled=True, **on)
    assert live.sync_enriched_withdrawal_enabled


@pytest.mark.asyncio
async def test_with_both_flags_off_every_touched_statement_is_mains(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FLAGS:
        monkeypatch.setattr(settings, name, False)
    assert await _digests(monkeypatch) == MAIN_DIGESTS


@pytest.mark.asyncio
async def test_each_flag_changes_what_it_governs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The byte-identity pin is not a tautology: turning a flag on moves exactly its statements."""
    monkeypatch.setattr(settings, "graph_inference_retraction_enabled", True)
    retraction = await _digests(monkeypatch)
    changed = {k for k in MAIN_DIGESTS if retraction[k] != MAIN_DIGESTS[k]}
    assert changed == {k for k in MAIN_DIGESTS if k.startswith("record_")}, changed
    monkeypatch.setattr(settings, "graph_inference_retraction_enabled", False)
    monkeypatch.setattr(settings, "sync_enriched_withdrawal_enabled", True)
    withdrawal = await _digests(monkeypatch)
    changed = {k for k in MAIN_DIGESTS if withdrawal[k] != MAIN_DIGESTS[k]}
    assert changed == {"writer_scoped_sync", "withdrawal_row_projection"}, changed


# ── Half A: what is retracted, and why ─────────────────────────────────────────


def _accepted(**extra: Any) -> dict[str, Any]:
    outputs = [{"entity_id": "e", "field": "region", "value": "West", "confidence": 0.8, "rule": GEO}]
    return {
        "accepted_key": "k-accepted",
        "accepted_wire_key": "k-wire",
        "accepted_outputs_json": json.dumps(outputs),
        "rule_revision": "r1",
        **extra,
    }


def _evaluation(
    *, findings: list[InferenceResult] | None = None, skipped: list[dict[str, Any]] | None = None, rules: str = "r1"
) -> trigger.Evaluation:
    return trigger.Evaluation(
        entity_id="e", evidence_revision="ev2", rule_revision=rules, findings=findings or [], skipped=skipped or []
    )


def test_a_finding_whose_rule_finds_nothing_is_retracted_as_premise_superseded() -> None:
    [element] = trigger.retractions(
        _accepted(), _evaluation(skipped=[{"rule": GEO, "reason": "no_confident_inference"}]), {}, [GEO]
    )
    assert (element["op"], element["retracts_key"], element["reason"]) == ("retract", "k-wire", "premise_superseded")


def test_a_rule_no_longer_run_or_changed_retracts_as_rule_revision_changed() -> None:
    [removed] = trigger.retractions(_accepted(), _evaluation(rules="r2"), {}, [])
    assert removed["reason"] == "rule_revision_changed"
    [changed] = trigger.retractions(
        _accepted(), _evaluation(skipped=[{"rule": GEO, "reason": "no_confident_inference"}], rules="r2"), {}, [GEO]
    )
    assert changed["reason"] == "rule_revision_changed"


def test_a_supported_echoed_observed_or_never_accepted_finding_is_not_retracted() -> None:
    again = InferenceResult("region", "East", 0.8, GEO)  # a new value is an assertion, not a retraction
    assert trigger.retractions(_accepted(), _evaluation(findings=[again]), {}, [GEO]) == []
    echoed = [{"rule": GEO, "reason": "already_in_graph"}]
    assert trigger.retractions(_accepted(), _evaluation(skipped=echoed), {}, [GEO]) == []
    lost = [{"rule": GEO, "reason": "no_confident_inference"}]
    assert trigger.retractions(_accepted(), _evaluation(skipped=lost), {"region_provenance": "observed"}, [GEO]) == []
    assert trigger.retractions(_accepted(accepted_key=None), _evaluation(skipped=lost), {}, [GEO]) == []
    assert trigger.retractions({}, _evaluation(skipped=lost), {}, [GEO]) == []


def test_the_retract_element_passes_egress_in_its_admitted_shape_only() -> None:
    element = {
        "entity_id": "e",
        "field": "region",
        "rule": GEO,
        "op": "retract",
        "value": None,
        "retracts_key": "k-wire",
        "reason": "premise_superseded",
        "confidence": 1.0,
        "provenance": "inference",
    }
    assert build_inference_outputs("e", [element]) == [element]
    assert build_inference_outputs("e", [{**element, "reason": "because"}]) == []
    assert build_inference_outputs("e", [{**element, "retracts_key": ""}]) == []


# ── Half B: who may withdraw, and what ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("node", "row", "reason"),
    [
        ("odoo", {"line_provenance": "observed", "withdrawn_fields": ["region"]}, "withdrawal_requires_enriched_row"),
        ("eie", {"line_provenance": "enriched", "withdrawn_fields": ["station_id"]}, "withdrawal_field_not_governed"),
        ("eie", {"line_provenance": "enriched", "withdrawn_fields": "region"}, "withdrawal_field_not_governed"),
        ("eie", {"line_provenance": "enriched", "withdrawn_fields": [7]}, "withdrawal_field_not_governed"),
    ],
)
def test_the_admission_refuses_a_withdrawal_it_cannot_apply(
    monkeypatch: pytest.MonkeyPatch, node: str, row: dict[str, Any], reason: str
) -> None:
    from engine.sync.row_contract import writer_admission

    _two_writer(monkeypatch)
    monkeypatch.setattr(settings, "sync_enriched_withdrawal_enabled", True)
    spec = _spec()
    with writer_node(node):
        admission = writer_admission(spec, spec.sync.endpoints[0], [{"station_id": "s", "sync_version": 2, **row}])
    assert [r.reason for r in admission.refusals] == [reason]


def test_the_ack_carries_withdrawals_only_when_the_write_returns_them() -> None:
    from engine.sync.row_contract import sync_ack

    plain, _ = sync_ack([], [{"id": "s", "stale_write": False}])
    assert "withdrawals" not in plain
    ack, _ = sync_ack(
        [],
        [
            {"id": "s", "stale_write": False, "withdrawn": ["region"], "withdrawal_observed": []},
            {"id": "t", "stale_write": False, "withdrawn": [], "withdrawal_observed": ["region"]},
            {"id": "u", "stale_write": True, "withdrawn": ["region"], "withdrawal_observed": ["region"]},
        ],
    )
    assert ack["withdrawals"] == {
        "withdrawn": [{"id": "s", "field": "region"}],
        "not_applicable_observed": [{"id": "t", "field": "region"}],
    }
    assert [(r["id"], r["outcome"], r["reason"]) for r in ack["rows"]] == [
        ("t", "not_applicable", "withdrawal_not_applicable_observed"),
        ("u", "stale", "stale_sync_version"),  # rows follow the write's records; a stale row reports no withdrawal
    ]


def test_a_withdrawal_not_above_the_stored_version_is_a_reported_no_op() -> None:
    """Review of #660 (contract v1: strictly above): an equal version withdraws nothing and says so."""
    from engine.sync.row_contract import sync_ack

    ack, stale = sync_ack(
        [],
        [
            {
                "id": "s",
                "stale_write": False,
                "withdrawn": [],
                "withdrawal_observed": [],
                "withdrawal_not_newer": ["region"],
            }
        ],
    )
    assert stale == 0
    assert ack["withdrawals"] == {"withdrawn": [], "not_applicable_observed": []}
    assert [(r["id"], r["outcome"], r["reason"], r["field"]) for r in ack["rows"]] == [
        ("s", "no_op", "withdrawal_not_newer", "region")
    ]
