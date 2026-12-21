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

Lane l-unlive-contract-refusal (operator decision M16 = BOTH, 2026-12-01).

While ``sync_provenance_precedence_enabled`` is off the two-writer contract is
not live: CEG would write an enriched value last-write-wins over an observed
one. With ``sync_unlive_contract_refusal_enabled`` on (the default), a node sync
batch in which any row carries enriched provenance (``line_provenance``, any
``X_provenance``, or any line item ``provenance``) is refused whole, before
anything is recorded or written, by ``TwoWriterContractNotLiveError``. Its class
name is the frozen contract with EIE: it reaches EIE as the SDK failure
packet's ``payload["error"]``.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.handlers import (
    ObservedAssociationRejectedError,
    SyncRowRejectedError,
    TwoWriterContractNotLiveError,
    ValidationError,
    handle_sync,
    init_dependencies,
)
from engine.state import get_state

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TWOWRITER = FIXTURES / "two_writer_packs" / "twowriter" / "spec.yaml"
PLASTICOS = FIXTURES / "test_only_packs" / "plasticos" / "spec.yaml"
SYNTHNEUTRAL = FIXTURES / "test_only_packs" / "synthneutral" / "spec.yaml"
REASON = "two_writer_contract_not_live"


def _spec(path: Path) -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def _odoo(site: str, *, version: int = 1) -> dict[str, Any]:
    """An Odoo-shaped observed row: every marker observed."""
    return {
        "site_id": site,
        "sync_version": version,
        "line_provenance": "observed",
        "title": f"title {site}",
        "title_provenance": "observed",
        "capacity": 10.0,
        "capacity_provenance": "observed",
        "lines": [
            {"code": "K1", "line_id": "A", "direction": "in", "provenance": "observed"},
            {"code": "K2", "line_id": "B", "direction": "out", "provenance": "observed"},
            {"code": "K3", "direction": "in", "provenance": "observed"},
        ],
    }


def _legacy(site: str) -> dict[str, Any]:
    """An unmarked legacy row: no provenance at all."""
    return {"site_id": site, "sync_version": 1, "title": "legacy", "lines": [{"code": "K1", "line_id": "A"}]}


def _marked(kind: str, site: str = "s-1") -> tuple[dict[str, Any], str]:
    """An otherwise observed row carrying one enriched marker of ``kind``, and the marker path."""
    row = _odoo(site)
    if kind == "line_provenance":
        row["line_provenance"] = "enriched"
        return row, "line_provenance"
    if kind == "field":
        row["capacity_provenance"] = "enriched"
        return row, "capacity_provenance"
    if kind == "keyed_line":
        row["lines"][1]["provenance"] = "enriched"
        return row, "lines[1].provenance"
    assert kind == "unkeyed_line"
    row["lines"][2]["provenance"] = "enriched"
    return row, "lines[2].provenance"


MARKERS = ["line_provenance", "field", "keyed_line", "unkeyed_line"]


@pytest.fixture
def precedence_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", False)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)


def _driver(spec: DomainSpec) -> MagicMock:
    get_state().reset()
    mock = MagicMock()
    mock.execute_query = AsyncMock(return_value=[{"synced_count": 1}])
    mock.execute_write = AsyncMock(return_value=[])
    loader = MagicMock()
    loader.load_domain.return_value = spec
    init_dependencies(mock, loader)
    return mock


@pytest.fixture
def driver(precedence_off: None) -> Iterator[MagicMock]:
    yield _driver(_spec(TWOWRITER))
    get_state().reset()


async def _sites(*rows: Any) -> dict[str, Any]:
    return await handle_sync("twowriter", {"entity_type": "sites", "batch": list(rows)})


def _message(row: int, where: str) -> str:
    return f"Sync refused, nothing written: {REASON}: row {row} carries enriched provenance ({where})"


# ── Item 24: the class and its frozen name ─────────────────────────────────────


def test_the_class_name_is_frozen_and_it_is_a_validation_error() -> None:
    assert TwoWriterContractNotLiveError.__name__ == "TwoWriterContractNotLiveError"
    assert issubclass(TwoWriterContractNotLiveError, ValidationError)
    doc = TwoWriterContractNotLiveError.__doc__ or ""
    assert "frozen" in doc.lower()
    assert "retry" in doc.lower()


def test_it_sits_beside_the_other_sync_refusals() -> None:
    from engine import handlers

    for sibling in (SyncRowRejectedError, ObservedAssociationRejectedError):
        assert sibling.__module__ == TwoWriterContractNotLiveError.__module__ == handlers.__name__


# ── Items 2, 3, 4: semantics, message, attributes ──────────────────────────────


@pytest.mark.parametrize("kind", MARKERS)
async def test_each_marker_alone_refuses_the_batch(driver: MagicMock, kind: str) -> None:
    row, where = _marked(kind)
    with pytest.raises(TwoWriterContractNotLiveError) as refused:
        await _sites(row)
    assert type(refused.value) is TwoWriterContractNotLiveError
    assert str(refused.value) == _message(0, where)
    assert refused.value.action == "sync"
    assert refused.value.tenant == "twowriter"
    driver.execute_query.assert_not_awaited()
    driver.execute_write.assert_not_awaited()


async def test_a_mixed_batch_is_refused_whole_naming_row_three(driver: MagicMock) -> None:
    rows = [_odoo("m-0"), _legacy("m-1"), _odoo("m-2"), _marked("field", "m-3")[0], _odoo("m-4")]
    with pytest.raises(TwoWriterContractNotLiveError) as refused:
        await _sites(*rows)
    assert str(refused.value) == _message(3, "capacity_provenance")
    driver.execute_query.assert_not_awaited()
    driver.execute_write.assert_not_awaited()


async def test_the_message_names_only_the_row_index_and_the_marker_path(driver: MagicMock) -> None:
    row, _ = _marked("keyed_line")
    row["title"] = "Jane Doe jane@example.com"
    row["lines"][1]["code"] = "SECRET-CODE"
    with pytest.raises(TwoWriterContractNotLiveError) as refused:
        await _sites(row)
    text = str(refused.value)
    for value in ("Jane", "jane@example.com", "SECRET-CODE", "s-1", "K2", "B"):
        assert value not in text.replace("lines[1].provenance", "").replace(REASON, "")


# ── Item 5: before every other step ────────────────────────────────────────────


@pytest.mark.parametrize("kind", MARKERS)
async def test_the_refusal_precedes_admission_namespace_compliance_and_any_driver_call(
    driver: MagicMock, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from engine import handlers
    from engine.sync import row_contract

    calls: list[str] = []

    def spy(name: str, original: Any) -> Any:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            return original(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(row_contract, "writer_admission", spy("writer_admission", row_contract.writer_admission))
    monkeypatch.setattr(handlers, "ref_namespace_defects", spy("namespace", handlers.ref_namespace_defects))
    monkeypatch.setattr(
        handlers, "observed_association_defects", spy("association", handlers.observed_association_defects)
    )
    monkeypatch.setattr(handlers, "_check_sync_rows", spy("row_types", handlers._check_sync_rows))
    monkeypatch.setattr(handlers, "_get_compliance_engine", spy("compliance", handlers._get_compliance_engine))
    monkeypatch.setattr(handlers, "_schedule_graph_inference", spy("obligation", handlers._schedule_graph_inference))
    row, _ = _marked(kind)
    with pytest.raises(TwoWriterContractNotLiveError):
        await handle_sync("twowriter", {"entity_type": "sites", "batch": [row], "edge_type": "CAUSED"})
    assert calls == []
    assert driver.mock_calls == []


# ── Item 6: exact equality only ────────────────────────────────────────────────


async def _outcome(spec: DomainSpec, entity_type: str, rows: list[Any], domain: str) -> tuple[Any, Any]:
    """(exception type and message, or the driver calls) of one handle_sync."""
    mock = _driver(spec)
    try:
        result = await handle_sync(domain, {"entity_type": entity_type, "batch": copy.deepcopy(rows)})
    except Exception as exc:
        return (type(exc), str(exc)), None
    return result, mock.execute_query.await_args_list


async def _today_and_now(
    monkeypatch: pytest.MonkeyPatch, rows: list[Any], spec_path: Path = TWOWRITER, entity_type: str = "sites"
) -> tuple[Any, Any]:
    spec = _spec(spec_path)
    domain = spec.domain.id
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", False)
    today = await _outcome(spec, entity_type, rows, domain)
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", True)
    now = await _outcome(spec, entity_type, rows, domain)
    get_state().reset()
    return today, now


@pytest.mark.parametrize("value", [None, 1, "ENRICHED", "Enriched", " enriched", ["enriched"], True])
@pytest.mark.parametrize("where", ["line_provenance", "capacity_provenance", "keyed_line", "unkeyed_line"])
async def test_a_value_that_is_not_exactly_enriched_is_left_to_todays_validation(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch, value: Any, where: str
) -> None:
    row = _odoo("w-1")
    if where == "keyed_line":
        row["lines"][0]["provenance"] = value
    elif where == "unkeyed_line":
        row["lines"][2]["provenance"] = value
    else:
        row[where] = value
    today, now = await _today_and_now(monkeypatch, [row])
    assert now == today
    if isinstance(now[0], tuple):
        assert now[0][0] is not TwoWriterContractNotLiveError
        assert REASON not in now[0][1]


async def test_wrong_typed_markers_are_refused_by_todays_type_validation(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _odoo("w-2")
    row["capacity_provenance"] = "ENRICHED"
    _, now = await _today_and_now(monkeypatch, [row])
    assert now[0][0] is SyncRowRejectedError


async def test_a_null_marker_is_accepted_by_todays_validation(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _odoo("w-3")
    row["capacity_provenance"] = None
    _, now = await _today_and_now(monkeypatch, [row])
    assert now[0]["status"] == "success"


@pytest.mark.parametrize("row", [_odoo("o-1"), _legacy("l-1")], ids=["observed", "legacy"])
async def test_observed_and_unmarked_rows_are_accepted(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch, row: dict[str, Any]
) -> None:
    today, now = await _today_and_now(monkeypatch, [row])
    assert now == today
    assert now[0]["status"] == "success"


# ── Item 7: a non-mapping row ──────────────────────────────────────────────────


@pytest.mark.parametrize("junk", ["enriched", 7, None, ["enriched"]])
async def test_a_non_mapping_row_falls_through_to_todays_validation(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch, junk: Any
) -> None:
    today, now = await _today_and_now(monkeypatch, [_odoo("n-1"), junk])
    assert now == today
    assert not (isinstance(now[0], tuple) and now[0][0] is TwoWriterContractNotLiveError)


# ── Item 10: precedence on changes nothing ─────────────────────────────────────


@pytest.mark.parametrize("kind", MARKERS)
async def test_with_precedence_on_nothing_changes(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    row, _ = _marked(kind)
    today, now = await _today_and_now(monkeypatch, [row])
    assert now == today
    assert not (isinstance(now[0], tuple) and now[0][0] is TwoWriterContractNotLiveError)


# ── Item 11: flag off is byte-identical ────────────────────────────────────────


async def test_an_unmarked_batch_writes_identical_cypher_and_result_flag_off_and_on(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    today, now = await _today_and_now(monkeypatch, [_odoo("i-1"), _legacy("i-2")])
    assert today[1], "the batch reached the driver"
    assert now == today


@pytest.mark.parametrize("kind", MARKERS)
async def test_with_the_flag_off_an_enriched_batch_is_written_as_today(
    precedence_off: None, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(settings, "sync_unlive_contract_refusal_enabled", False)
    row, _ = _marked(kind)
    result, calls = await _outcome(_spec(TWOWRITER), "sites", [row], "twowriter")
    get_state().reset()
    assert result["status"] == "success"
    assert calls


def test_the_flag_defaults_on() -> None:
    from engine.config.settings import Settings

    assert Settings.model_fields["sync_unlive_contract_refusal_enabled"].default is True


# ── Item 15: the test-only packs ───────────────────────────────────────────────


def _facility(**overrides: Any) -> dict[str, Any]:
    # The pack's Facility endpoint declares refnamespace res.partner, so the id is a graph ref.
    row: dict[str, Any] = {"facility_id": "res.partner:1", "name": "f-1", "sync_version": 1}
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    "case",
    [
        (
            PLASTICOS,
            "facilities",
            _facility(tier="premium", tier_provenance="observed"),
            _facility(tier="economy", tier_provenance="enriched"),
            "tier_provenance",
        ),
        (
            PLASTICOS,
            "facilities",
            _facility(processed_polymers=[{"code": "PP", "line_id": "L1", "provenance": "observed"}]),
            _facility(processed_polymers=[{"code": "PP", "line_id": "L1", "provenance": "enriched"}]),
            "processed_polymers[0].provenance",
        ),
        (
            SYNTHNEUTRAL,
            "stations",
            {"station_id": "st-1", "sync_version": 1, "title": "t", "title_provenance": "observed"},
            {"station_id": "st-1", "sync_version": 1, "title": "t", "title_provenance": "enriched"},
            "title_provenance",
        ),
        (TWOWRITER, "sites", _odoo("tw-1"), _marked("line_provenance", "tw-1")[0], "line_provenance"),
    ],
    ids=["plasticos-field", "plasticos-line", "synthneutral-field", "twowriter-line-provenance"],
)
async def test_each_pack_accepts_observed_and_refuses_enriched(
    precedence_off: None, case: tuple[Path, str, dict[str, Any], dict[str, Any], str]
) -> None:
    spec_path, entity_type, observed, enriched, where = case
    spec = _spec(spec_path)
    accepted, calls = await _outcome(spec, entity_type, [observed], spec.domain.id)
    assert accepted["status"] == "success", accepted
    assert calls
    refused, calls = await _outcome(spec, entity_type, [enriched], spec.domain.id)
    get_state().reset()
    assert refused == (TwoWriterContractNotLiveError, _message(0, where))
    assert calls is None


# ── Item 8: the chassis /v1/execute path ───────────────────────────────────────


async def test_the_chassis_error_carries_the_reason_code(driver: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    from chassis import actions

    actions._init_engine()
    monkeypatch.setitem(actions._engine_handlers, "sync", handle_sync)
    row, where = _marked("line_provenance")
    result = await actions.execute_action(
        action="sync", payload={"entity_type": "sites", "batch": [row]}, tenant="twowriter", trace_id="t-unlive"
    )
    assert result["status"] == "failed"
    assert REASON in result["data"]["error"]
    assert result["data"]["error"] == _message(0, where)


# ── Items 22-24: the SDK failure packet EIE reads ──────────────────────────────


def _request_packet() -> Any:
    from constellation_node_sdk.transport.packet import create_transport_packet
    from constellation_node_sdk.transport.provenance import RoutingProvenance

    return create_transport_packet(
        action="sync",
        payload={"entity_type": "sites", "batch": []},
        tenant="twowriter",
        source_node="gate",
        destination_node="graph-engine",
        reply_to="gate",
        provenance=RoutingProvenance(origin_kind="gate", requested_action="sync", resolved_by_gate=True),
    )


async def _raised(driver: MagicMock) -> TwoWriterContractNotLiveError:
    row, _ = _marked("field")
    with pytest.raises(TwoWriterContractNotLiveError) as refused:
        await _sites(row)
    return refused.value


async def test_the_sdk_failure_packet_names_the_frozen_class(driver: MagicMock) -> None:
    from constellation_node_sdk.runtime.execution import create_error_transport_packet

    exc = await _raised(driver)
    failure = create_error_transport_packet(_request_packet(), exc, node_name="graph-engine")
    assert failure.header.packet_type == "failure"
    assert failure.payload["error"] == "TwoWriterContractNotLiveError"
    assert REASON not in failure.payload["message"]
    exposed = create_error_transport_packet(
        _request_packet(), exc, node_name="graph-engine", expose_internal_errors=True
    )
    assert exposed.payload["error"] == "TwoWriterContractNotLiveError"
    assert REASON in exposed.payload["message"]


async def test_the_exception_carries_no_problem_through_its_mro(driver: MagicMock) -> None:
    from constellation_node_sdk.runtime.execution import _structured_problem

    exc = await _raised(driver)
    assert not hasattr(exc, "problem")
    for cls in type(exc).__mro__:
        assert "problem" not in vars(cls)
    assert _structured_problem(exc) is None
    assert type(exc) is TwoWriterContractNotLiveError
