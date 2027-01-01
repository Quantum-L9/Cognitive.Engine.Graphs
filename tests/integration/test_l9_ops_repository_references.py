"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, topology-packet, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

``repository_references`` on a real graph: what refers to a named repository, by what and where, and
whether the declaring repository's newest packet still says so. The rows are synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.integration.test_l9_ops_strategic_projection import _observed_graph, _plan, _sync
from tests.integration.test_l9_ops_topology_sync import TENANT, driver  # noqa: F401
from tests.unit.test_lower_topology_packets import SDK_HOME, SDK_PACKETS, SDK_USERS, stated_packets, write_index
from tools import lower_topology_packets as lowering

pytestmark = pytest.mark.integration

LIB, APP, SITE = (f"repo:synthetic-org/{name}" for name in ("lib", "app", "site"))
FIRST, LATER = "2026-12-29T00:00:00Z", "2026-12-30T00:00:00Z"


def _packet(n: int) -> str:
    return "packet:" + str(n) * 64


def _repository(rid: str, packet: int, at: str = FIRST) -> dict[str, Any]:
    row = {"repository_id": rid, "revision": "git:" + "a" * 40, "packet_id": _packet(packet), "observed_at": at}
    return row | {"publication_run_id": "1", "source_class": "compiled", "record_ref": f"topology:{_packet(packet)}:r"}


def _edge(entity: str, from_id: str, to_id: str, packet: int) -> dict[str, Any]:
    row = {"from_id": from_id, "to_id": to_id, "evidence_ref": f"topology:{_packet(packet)}/{entity}:{from_id}:{to_id}"}
    row |= {"source_ref": f"topology:{_packet(packet)}:ci.yml:3", "source_revision": "git:" + "a" * 40}
    return row | {"confidence": 0.9, "assertion_status": "observed", "polarity": "positive"}


def _reference(dependent: str, kind: str, packet: int) -> list[dict[str, Any]]:
    rid = f"reference:{dependent}:{kind}"
    record = _repository(LIB, packet) | {"reference_id": rid, "declaring_repository_id": dependent}
    record |= {"reference_kind": kind, "source_path": ".github/workflows/ci.yml", "source_line": 3}
    stated = [{"entity_type": "depends-on", "batch": [_edge("d", dependent, LIB, packet)]}]
    return (stated if kind != "checkout_only" else []) + [
        {"entity_type": "references", "batch": [record]},
        {"entity_type": "reference-declared-in", "batch": [_edge("in", rid, dependent, packet)]},
        {"entity_type": "reference-to", "batch": [_edge("on", rid, LIB, packet)]},
    ]


async def _references(repository: str) -> list[dict[str, Any]]:
    from engine.handlers import handle_match

    request = {"query": {"repository_id": repository}, "match_direction": "repository_references", "top_n": 50}
    return list((await handle_match(TENANT, request))["candidates"])


async def test_references_are_named_with_their_evidence_and_an_ended_one_shows(
    driver: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.config.settings import settings

    repositories = [_repository(LIB, 1), _repository(APP, 2), _repository(SITE, 3)]
    loaded = [{"entity_type": "repositories", "batch": repositories}]
    loaded += _reference(APP, "package", 2) + _reference(SITE, "checkout_only", 3)
    await _sync(loaded)
    first = await _references(LIB)
    assert {r["candidate"]["declaring_repository_id"]: r["candidate"]["reference_kind"] for r in first} == {
        APP: "package",
        SITE: "checkout_only",
    }
    row = first[0]["candidate"]
    assert (row["source_path"], row["source_line"], row["observed_at"]) == (".github/workflows/ci.yml", 3, FIRST)
    states = {r["candidate"]["reference_kind"]: r["dimension_scores"]["states_dependency"] for r in first}
    assert states == {"package": 1.0, "checkout_only": 0.0}
    assert first[0]["candidate"]["reference_kind"] == "package"  # a stated dependency comes first
    assert await _references(APP) == []

    await _sync(loaded)  # the same packets again
    assert await _references(LIB) == first

    # A later packet of `site` that no longer states the checkout. Nothing is withdrawn.
    await _sync([{"entity_type": "repositories", "batch": [_repository(SITE, 4, LATER)]}])
    monkeypatch.setattr(settings, "match_fact_status_enabled", True)
    later = await _references(LIB)
    current = {r["candidate"]["declaring_repository_id"]: r.pop("fact_status")["status"] for r in later}
    assert current == {APP: "confirmed", SITE: "unconfirmed"}
    assert later == first  # the status moves no score and no place


async def test_no_plan_node_and_no_plan_property_is_ever_a_reference(driver: Any) -> None:  # noqa: F811
    """A Plan that relies on the same repository is beside it in the graph and stays out of the answer."""
    await _observed_graph()
    plan = _plan("strategic-plan:synthetic@1")
    await _sync(plan)
    relied_on = sorted({r["to_id"] for p in plan if p["entity_type"] == "relies-on" for r in p["batch"]})
    assert relied_on
    await _sync([{"entity_type": "repositories", "batch": [_repository(LIB, 1), _repository(APP, 2)]}])
    await _sync(_reference(APP, "package", 2))
    for repository in (*relied_on, LIB):
        answer = await _references(repository)
        assert all(r["candidate"]["reference_id"].startswith("reference:") for r in answer)
        text = json.dumps(answer, default=str)
        assert not [word for word in ("strategic", "node_key", "plan_revision") if word in text]
    assert len(await _references(LIB)) == 1


async def test_who_uses_the_sdk_is_answered_in_full(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """The question the real graph answered with three of nine users and a wrong one, in the same forms."""
    index = write_index(tmp_path, stated_packets(tmp_path, SDK_PACKETS))
    await _sync(lowering.lower(lowering.read_index(index, tmp_path))[0])
    answer = [row["candidate"] for row in await _references(SDK_HOME)]
    assert {row["declaring_repository_id"] for row in answer} == SDK_USERS
    assert {row["reference_kind"] for row in answer} == {"package"}
    assert all(row["source_path"].endswith((".toml", ".lock")) and row["source_line"] for row in answer)


def test_the_lowering_sends_the_entity_types_used_here() -> None:
    assert "references" in lowering.NODE_TYPES
    assert {"reference-declared-in", "reference-to", "depends-on"} <= set(lowering.EDGE_TYPES)
