"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, subgraph, gr-1, feature-gates, security]
owner: engine-team
status: active
--- /L9_META ---

GR-1 ``subgraph`` (FEATURE_GATES "Subgraph read"), without Neo4j: the flag gate, request
validation before any Cypher, injection, the explicit ``subgraph:read`` grant (never the public-read
default), the payload contracts and the per-hop merge. Real-graph behaviour (hops, direction,
truncation, tenant isolation, withdrawn edges, evidence refs, GR-2, latency) is
``tests/integration/test_subgraph_read.py``. Fixture: the neutral ``orbital-logistics`` pack.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from engine.config.schema import CapabilitySpec, DomainSpec
from engine.config.settings import settings
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

TENANT = "orbital-logistics"
PAYLOADS = Path(__file__).resolve().parents[2] / "contracts" / "payloads"
REQUEST = {"subject_label": "OrbitalDepot", "subject_id": "D1", "edge_types": ["RESUPPLIED_BY"], "max_hops": 2}


def _spec(**changes: Any) -> DomainSpec:
    return synthetic_loader().load_domain(TENANT).model_copy(update=changes)


def _bind(spec: DomainSpec, rows: list[list[dict[str, Any]]] | None = None) -> tuple[list[dict[str, Any]], MagicMock]:
    """Wire a recording driver; each call returns the next programmed result (default: nothing)."""
    from engine.handlers import init_dependencies
    from engine.state import get_state

    sent: list[dict[str, Any]] = []
    results = list(rows or [])

    async def _record(*, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        sent.append({"cypher": cypher, "parameters": parameters, "database": database})
        return results.pop(0) if results else []

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=_record)
    loader = MagicMock()
    loader.load_domain.return_value = spec
    get_state().reset()
    init_dependencies(driver, loader)
    return sent, loader


@pytest.fixture(autouse=True)
def _state(monkeypatch: pytest.MonkeyPatch) -> Any:
    from engine.state import _reset_singleton

    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    yield
    _reset_singleton()


# ── Flag ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_flag_off_refuses_before_any_spec_load_or_query(monkeypatch: pytest.MonkeyPatch) -> None:
    from chassis.errors import FeatureNotEnabled
    from engine.handlers import handle_subgraph

    monkeypatch.setattr(settings, "subgraph_read_enabled", False)
    sent, loader = _bind(_spec())
    with pytest.raises(FeatureNotEnabled):
        await handle_subgraph(TENANT, dict(REQUEST))
    assert loader.load_domain.call_count == 0
    assert sent == []


def test_settings_default_off_and_bounded() -> None:
    from engine.config.settings import Settings

    defaults = Settings.model_fields
    assert defaults["subgraph_read_enabled"].default is False
    assert defaults["subgraph_max_hops"].default == 3
    assert defaults["subgraph_result_cap"].default == 200


# ── Validation: every defect is refused before any Cypher ───────────────────

_DEFECTS = [
    {"subject_label": "Nope"},
    {"subject_label": "LaunchWindow"},  # declared, but no sync idproperty
    {"subject_id": True},
    {"subject_id": ""},
    {"subject_id": "x" * 257},
    {"subject_id": ["D1"]},
    {"edge_types": []},
    {"edge_types": ["UNDECLARED"]},
    {"edge_types": ["RESUPPLIED_BY", "RESUPPLIED_BY"]},
    {"edge_types": "RESUPPLIED_BY"},
    {"direction": "sideways"},
    {"direction": ["out"]},
    {"direction": {"out": 1}},
    {"max_hops": 0},
    {"max_hops": 4},  # above SUBGRAPH_MAX_HOPS (3)
    {"max_hops": 2.0},
    {"max_hops": True},
    {"limit": 0},
    {"limit": 201},  # above SUBGRAPH_RESULT_CAP (200)
    {"extra": 1},
]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", _DEFECTS, ids=[str(sorted(d.items())) for d in _DEFECTS])
async def test_a_defective_request_is_refused_before_any_cypher(change: dict[str, Any]) -> None:
    from engine.handlers import ValidationError, handle_subgraph

    sent, _ = _bind(_spec())
    with pytest.raises(ValidationError):
        await handle_subgraph(TENANT, {**REQUEST, **change})
    assert sent == []


@pytest.mark.asyncio
async def test_max_hops_never_exceeds_the_hard_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import ValidationError, handle_subgraph

    monkeypatch.setattr(settings, "subgraph_max_hops", 10)
    monkeypatch.setattr(settings, "max_hop_hard_cap", 2)
    sent, _ = _bind(_spec())
    with pytest.raises(ValidationError, match="from 1 to 2"):
        await handle_subgraph(TENANT, {**REQUEST, "max_hops": 3})
    assert sent == []


_INJECTIONS = [
    "X`]-(n) DETACH DELETE n //",
    "RESUPPLIED_BY|STOCKS",
    "a:b",
    "OrbitalDepot` {depot_id: 1}) DETACH DELETE s //",
    "".join(chr(ord(c) + 0xFEE0) for c in "RESUPPLIED") + "_BY",  # full-width look-alike
]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", _INJECTIONS)
async def test_injection_in_a_label_or_edge_type_is_refused(payload: str) -> None:
    from engine.handlers import ValidationError, handle_subgraph

    for change in ({"subject_label": payload}, {"edge_types": [payload]}):
        sent, _ = _bind(_spec())
        with pytest.raises(ValidationError):
            await handle_subgraph(TENANT, {**REQUEST, **change})
        assert sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", _INJECTIONS)
async def test_an_injected_subject_id_is_only_ever_a_parameter(payload: str) -> None:
    from engine.handlers import handle_subgraph

    sent, _ = _bind(_spec())
    result = await handle_subgraph(TENANT, {**REQUEST, "subject_id": payload})
    assert result["subject"] == {"label": "OrbitalDepot", "id": payload, "found": False}
    (anchor,) = sent
    assert payload not in anchor["cypher"]
    assert anchor["parameters"]["subject_id"] == payload
    assert anchor["database"] == TENANT


@pytest.mark.asyncio
async def test_only_sanitized_ontology_identifiers_reach_the_cypher() -> None:
    from engine.handlers import handle_subgraph

    anchor = [{"eid": "e-subject"}]
    sent, _ = _bind(_spec(), [anchor])
    request = {**REQUEST, "edge_types": ["STOCKS", "RESUPPLIED_BY"], "direction": "both", "max_hops": 1}
    await handle_subgraph(TENANT, request)
    _anchor_query, count_query, hop_query = sent
    assert "MATCH (s:OrbitalDepot {depot_id: $subject_id}) WHERE s._tenant = $tenant" in _anchor_query["cypher"]
    assert "-[r:RESUPPLIED_BY|STOCKS]-(b)" in hop_query["cypher"]  # sorted, sanitized, no variable length
    assert "*" not in hop_query["cypher"]
    assert hop_query["cypher"].endswith("forward DESC, rid LIMIT $row_cap")  # reciprocal edges order the same
    assert "coalesce(r._withdrawn, false) = false" in hop_query["cypher"]
    assert "r._withdrawn = true" in count_query["cypher"]
    for query in (count_query, hop_query):
        assert "b._tenant = $tenant AND coalesce(r._tenant, $tenant) = $tenant" in query["cypher"]
        assert query["parameters"]["frontier"] == ["e-subject"]
        assert query["parameters"]["tenant"] == TENANT
        assert query["database"] == TENANT
    assert hop_query["parameters"]["row_cap"] == 2 * 200 + 1


# ── Authorization: subgraph:read is an explicit grant ───────────────────────


def test_subgraph_read_is_never_a_public_read() -> None:
    from engine.auth.capabilities import ACTION_PERMISSION_MAP, CapabilitySet, check_action_permission

    assert ACTION_PERMISSION_MAP["subgraph"] == "subgraph:read"
    # No capabilities declared: other reads stay public, subgraph does not.
    assert check_action_permission(TENANT, "match", None) is True
    assert check_action_permission(TENANT, "subgraph", None) is False
    # Capabilities declared without a subgraph entry: still refused.
    declared = CapabilitySet([{"actions": ["match:read"], "allowed_subjects": [TENANT]}])
    assert check_action_permission(TENANT, "health", declared) is True  # unconfigured read: public, as before
    assert check_action_permission(TENANT, "subgraph", declared) is False
    granted = CapabilitySet([{"actions": ["subgraph:read"], "allowed_subjects": [TENANT]}])
    assert check_action_permission(TENANT, "subgraph", granted) is True
    assert check_action_permission("other", "subgraph", granted) is False


@pytest.mark.asyncio
async def test_outside_dev_a_pack_without_a_grant_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.handlers import ValidationError, handle_subgraph

    monkeypatch.setattr(settings, "l9_env", "staging")
    sent, _ = _bind(_spec())  # orbital declares no capabilities
    with pytest.raises(ValidationError, match="lacks capability 'subgraph:read'"):
        await handle_subgraph(TENANT, dict(REQUEST))
    assert sent == []

    grant = CapabilitySpec(name="orbital_subgraph", actions=["subgraph:read"], allowed_subjects=[TENANT])
    sent, _ = _bind(_spec(capabilities=[grant]))
    result = await handle_subgraph(TENANT, dict(REQUEST))
    assert result["subject"]["found"] is False
    assert len(sent) == 1


def test_subgraph_is_registered_and_not_advertised_to_gate() -> None:
    from engine.handlers import ACTION_HANDLERS, handle_subgraph

    assert ACTION_HANDLERS["subgraph"] is handle_subgraph
    spec = yaml.safe_load((Path(__file__).resolve().parents[2] / "engine" / "spec.yaml").read_text(encoding="utf-8"))
    assert "subgraph" not in spec["node"]["actions"]


# ── Merge: caps, dedupe, direction and ordering of one hop ──────────────────


def _row(rid: str, bid: str, *, forward: bool = True, ref: str | None = None, props: Any = None) -> dict[str, Any]:
    return {
        "rid": rid,
        "type": "RESUPPLIED_BY",
        "forward": forward,
        "evidence_ref": ref,
        "bid_element": f"e-{bid}",
        "aid": ["OrbitalDepot", "D1"],
        "bid": ["OrbitalDepot", bid],
        "props": props or {"depot_id": bid, "_tenant": TENANT, "undeclared": 1},
    }


@pytest.mark.asyncio
async def test_a_hop_is_capped_deduped_and_reports_truncation() -> None:
    from engine.handlers import handle_subgraph

    rows = [_row("r1", "D2", ref="ev-1"), _row("r2", "D3", forward=False), _row("r2", "D3"), _row("r3", "D4")]
    sent, _ = _bind(_spec(), [[{"eid": "e-D1"}], [{"withdrawn": ["w1", "w2"]}], rows])
    result = await handle_subgraph(TENANT, {**REQUEST, "max_hops": 1, "limit": 2})
    assert sent[-1]["parameters"]["row_cap"] == 5
    assert [n["id"] for n in result["nodes"]] == ["D2", "D3"]
    assert result["nodes"][0] == {"label": "OrbitalDepot", "id": "D2", "hop": 1, "properties": {"depot_id": "D2"}}
    assert result["edges"] == [
        {"type": "RESUPPLIED_BY", "from": {"label": "OrbitalDepot", "id": "D1"},
         "to": {"label": "OrbitalDepot", "id": "D2"}, "hop": 1, "evidence_ref": "ev-1"},
        {"type": "RESUPPLIED_BY", "from": {"label": "OrbitalDepot", "id": "D3"},
         "to": {"label": "OrbitalDepot", "id": "D1"}, "hop": 1, "evidence_ref": None},
    ]  # fmt: skip
    assert result["truncated"] == {"nodes": True, "edges": False, "frontier": False}
    assert result["withdrawn_skipped"] == 2
    assert result["hops_reached"] == 1


@pytest.mark.asyncio
async def test_a_hop_that_fills_its_row_cap_reports_a_cut_frontier() -> None:
    from engine.handlers import handle_subgraph

    rows = [_row(f"r{i}", f"D{i}") for i in range(2, 6)]  # limit 1 -> row_cap 3: three rows mean "more exist"
    _bind(_spec(), [[{"eid": "e-D1"}], [{"withdrawn": []}], rows[:3]])
    result = await handle_subgraph(TENANT, {**REQUEST, "max_hops": 1, "limit": 1})
    assert result["truncated"]["frontier"] is True
    assert [n["id"] for n in result["nodes"]] == ["D2"]


# ── Contracts ───────────────────────────────────────────────────────────────


def _validator(name: str) -> Any:
    jsonschema = pytest.importorskip("jsonschema", reason="optional requirements-dev extra")
    return jsonschema.Draft202012Validator(yaml.safe_load((PAYLOADS / name).read_text(encoding="utf-8")))


@pytest.mark.asyncio
async def test_request_and_response_match_their_contracts() -> None:
    from engine.handlers import handle_subgraph

    request = _validator("subgraph-request.schema.yaml")
    assert not list(request.iter_errors(REQUEST))
    assert list(request.iter_errors({**REQUEST, "extra": 1}))
    rows = [_row("r1", "D2", ref="ev-1")]
    _bind(_spec(), [[{"eid": "e-D1"}], [{"withdrawn": []}], rows])
    result = await handle_subgraph(TENANT, {**REQUEST, "max_hops": 1})
    response = _validator("subgraph-response.schema.yaml")
    assert not list(response.iter_errors(result))
    assert list(response.iter_errors({**result, "extra": 1}))
