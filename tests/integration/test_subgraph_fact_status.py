"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, subgraph, fact-status, currentness, l9-ops, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

The ``subgraph`` action says of a declared fact what ``match`` says of it, returns no retired one, and says when the hop
bound cut the answer. The packets are invented and pass through the real lowering and ``sync``.
Lane spec: docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-SUBGRAPH-STATUS.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.integration.test_l9_ops_currentness import GAMMA, _apply, _lower, _match, _send, _three_states, graph
from tests.integration.test_l9_ops_topology_sync import OTHER, _materialize, driver
from tests.integration.test_subgraph_l9_ops_impact import (
    APP,
    CORE,
    FACILITIES,
    HUB,
    LIB,
    VIEWER,
    WHOLE,
    ZULU,
    _facts,
    _impact,
    _payloads,
    _walk,
)
from tests.unit.test_lower_topology_packets import ALPHA, BETA, CAP_CMD, _rows
from tests.unit.test_subgraph_read import _validator

__all__ = ["driver", "graph"]  # fixtures
pytestmark = pytest.mark.integration

REFERENCE = ["DECLARED_IN", "REFERS_TO"]
NEW_KEYS = {"retired_skipped", "hop_bound_cut"}


@pytest.fixture(autouse=True)
def _subgraph_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "subgraph_read_enabled", True)


async def _read(subject: str, label: str = "Repository", **request: Any) -> dict[str, Any]:
    answer = await _impact(subject, **{"subject_label": label, "direction": "both", "max_hops": 1} | request)
    assert list(_validator("subgraph-response.schema.yaml").iter_errors(answer)) == []
    assert answer.keys() >= NEW_KEYS
    return answer


def _ids(answer: dict[str, Any]) -> set[str]:
    return {node["id"] for node in answer["nodes"]}


# ── One meaning in both actions ──────────────────────────────────────────────


async def test_an_edge_says_what_match_says_of_the_same_fact(graph: Any, tmp_path: Path) -> None:
    await _three_states(tmp_path)
    matched = await _match()
    said = {r["candidate"]["repository_id"]: r["fact_status"]["status"] for r in matched["candidates"]}
    assert said == {ALPHA: "confirmed", BETA: "unconfirmed"}
    assert [r["candidate"]["repository_id"] for r in matched["retired_candidates"]["rows"]] == [GAMMA]
    inward = await _read(CAP_CMD, "Capability", edge_types=["PROVIDES"], direction="in")
    assert {edge["from"]["id"]: edge["status"] for edge in inward["edges"]} == said
    for repository, status in {**said, GAMMA: None}.items():  # from the subject's own side too
        own = await _read(repository, edge_types=["PROVIDES"], direction="out")
        assert {e["status"] for e in own["edges"] if e["to"]["id"] == CAP_CMD} == ({status} if status else set())


async def test_two_pieces_of_evidence_for_one_fact_have_its_one_status(graph: Any, tmp_path: Path) -> None:
    """The newest packet states it again and the old edge is not withdrawn yet: the fact is confirmed, on both edges."""
    load: dict[str, Any] = {ALPHA: {"provides": [CAP_CMD]}}
    first = _lower(tmp_path, 10, load)
    second = _lower(tmp_path, 11, load, first)
    await _apply(first)
    await _send(*second.batches)
    answer = await _read(ALPHA, edge_types=["PROVIDES"], direction="out")
    assert [edge["status"] for edge in answer["edges"]] == ["confirmed", "confirmed"]


async def test_a_dependency_is_said_to_be_not_known(graph: Any, tmp_path: Path) -> None:
    """The pack declares no fact for ``DEPENDS_ON``. ``app``'s newest packet no longer states its dependency."""
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))
    for subject, direction in ((APP, "out"), (CORE, "in")):
        answer = await _read(subject, direction=direction, edge_types=["DEPENDS_ON"], max_hops=2)
        assert answer["edges"]
        assert {edge["status"] for edge in answer["edges"]} == {None}


# ── A retired reference is not returned ──────────────────────────────────────


@pytest.mark.parametrize("first_edge", ["DECLARED_IN", "REFERS_TO"])
async def test_a_reference_is_gone_with_the_first_of_its_two_withdrawals(
    graph: Any, tmp_path: Path, first_edge: str
) -> None:
    """The reported case: ``lib``'s DECLARED_IN edge is withdrawn and its REFERS_TO edge is not; and the other order."""
    await _materialize(_payloads(tmp_path, "first"))
    before = await _read(CORE, edge_types=REFERENCE, max_hops=2)
    assert {edge["status"] for edge in before["edges"]} == {"confirmed"}
    assert (_ids(before) >= {LIB, VIEWER}, before["retired_skipped"]) == (True, 0)
    (declared,) = [e for e in before["edges"] if e["type"] == "DECLARED_IN" and e["to"]["id"] == LIB]
    reference = declared["from"]["id"]
    (refers,) = [e for e in before["edges"] if e["type"] == "REFERS_TO" and e["from"]["id"] == reference]
    for edge in (declared, refers) if first_edge == "DECLARED_IN" else (refers, declared):
        row = {"relationship_type": edge["type"], "evidence_ref": edge["evidence_ref"], "from_id": reference}
        row |= {"to_id": edge["to"]["id"], "evidence_version": 1, "op": "withdraw", "reason": "source_invalidated"}
        entity = "reference-to" if edge["type"] == "REFERS_TO" else "reference-declared-in"
        await _materialize([{"entity_type": entity, "batch": [row]}])
        for subject, other in ((CORE, VIEWER), (LIB, None)):  # from the repository it names, and from its own
            answer = await _read(subject, edge_types=REFERENCE, max_hops=2)
            assert reference not in _ids(answer)
            assert reference not in {end["id"] for e in answer["edges"] for end in (e["from"], e["to"])}
            assert _ids(answer) & {CORE, LIB, VIEWER} == ({other} if other else set())  # nothing is reached through it
    assert (answer["withdrawn_skipped"], answer["retired_skipped"]) == (1, 0)


async def test_a_live_edge_of_a_retired_fact_is_counted_and_takes_no_place(graph: Any, tmp_path: Path) -> None:
    beta: dict[str, Any] = {BETA: {"provides": []}}
    first = _lower(tmp_path, 10, {ALPHA: {"provides": [], "refers_to_beta_at": (3, 9)}} | beta)
    second = _lower(tmp_path, 11, {ALPHA: {"provides": [], "refers_to_beta_at": (3,)}} | beta, first)
    await _apply(first)
    await _send(*second.batches, *(p for p in second.withdrawals if p["entity_type"] == "reference-declared-in"))
    kept, ended = [
        r["reference_id"] for r in sorted(_rows(first.batches, "references"), key=lambda r: r["source_line"])
    ]
    answer = await _read(BETA, edge_types=["REFERS_TO"], direction="in", limit=2)
    assert _ids(answer) == {kept}
    assert {edge["status"] for edge in answer["edges"]} == {"confirmed"}
    assert answer["retired_skipped"] == 1
    assert answer["truncated"] == WHOLE  # the retired edge did not use up the limit
    gone = await _read(ended, "RepositoryReference", edge_types=REFERENCE, direction="out", max_hops=2)
    assert (gone["subject"]["found"], gone["edges"], gone["hop_bound_cut"]) == (True, [], False)


async def test_a_reference_with_one_edge_only_is_not_known(graph: Any, tmp_path: Path) -> None:
    """A first load that stopped between the two edges: nothing says that it ended, and nothing confirms it."""
    beta: dict[str, Any] = {BETA: {"provides": []}}
    load = _lower(tmp_path, 10, {ALPHA: {"provides": [], "refers_to_beta_at": (3,)}} | beta)
    await _send(*(p for p in load.batches if p["entity_type"] != "reference-declared-in"))
    answer = await _read(BETA, edge_types=REFERENCE, direction="in")
    assert [(edge["type"], edge["status"]) for edge in answer["edges"]] == [("REFERS_TO", None)]


# ── The hop bound ────────────────────────────────────────────────────────────


async def test_the_answer_says_when_the_hop_bound_cut_it(graph: Any, tmp_path: Path) -> None:
    """Against the second reading of the fixture, for every subject, direction and bound."""
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))
    facts = _facts("first", "second")
    said = set()
    for subject in (CORE, APP, HUB, ZULU):
        for direction in ("in", "out", "both"):
            for hops in (1, 2, 3):
                answer = await _read(subject, edge_types=["DEPENDS_ON"], direction=direction, max_hops=hops)
                more = (
                    _walk(facts, subject, direction, hops + 1)[1].keys()
                    > _walk(facts, subject, direction, hops)[1].keys()
                )
                assert answer["hop_bound_cut"] is more, (subject, direction, hops)
                assert answer["truncated"] == WHOLE  # the bound is not reported there
                said.add(more)
    assert said == {True, False}


async def test_a_retired_fact_beyond_the_bound_is_no_cut(graph: Any, tmp_path: Path) -> None:
    beta: dict[str, Any] = {BETA: {"provides": []}}
    first = _lower(tmp_path, 10, {ALPHA: {"provides": [], "refers_to_beta_at": (3,)}} | beta)
    second = _lower(tmp_path, 11, {ALPHA: {"provides": []}} | beta, first)
    await _apply(first)
    hops: dict[str, Any] = {"edge_types": ["DEPENDS_ON", "REFERS_TO"], "direction": "both", "max_hops": 1}
    assert (await _read(ALPHA, **hops))["hop_bound_cut"] is True  # the reference to beta, behind beta
    await _send(*second.batches, *(p for p in second.withdrawals if p["entity_type"] == "reference-declared-in"))
    assert (await _read(ALPHA, **hops))["hop_bound_cut"] is False


# ── Where nothing is declared, nothing changes ───────────────────────────────


async def _statements(graph: Any, monkeypatch: pytest.MonkeyPatch, on: bool, tenant: str, request: Any) -> Any:
    from engine.config.settings import settings
    from engine.handlers import handle_subgraph

    sent: list[tuple[str, Any]] = []
    plain = type(graph).execute_query

    async def noted(self: Any, cypher: str, parameters: Any = None, **kwargs: Any) -> Any:
        sent.append((cypher, parameters))
        return await plain(self, cypher=cypher, parameters=parameters, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(settings, "match_fact_status_enabled", on)
        patch.setattr(type(graph), "execute_query", noted)
        return await handle_subgraph(tenant, request), sent


async def test_a_pack_without_a_declared_fact_gets_the_same_statements_and_answer(
    graph: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_sync

    await handle_sync(OTHER, {"entity_type": "facilities", "batch": FACILITIES})
    spec = yaml.safe_load((settings.domains_root / OTHER / "spec.yaml").read_text(encoding="utf-8"))
    assert "factstatus" not in spec
    request: dict[str, Any] = {"subject_label": "Facility", "subject_id": "res.partner:9001", "direction": "both"}
    request |= {"max_hops": 2, "edge_types": sorted({edge["type"] for edge in spec["ontology"]["edges"]})[:16]}
    off = await _statements(graph, monkeypatch, False, OTHER, request)
    assert off[0]["edges"]
    assert await _statements(graph, monkeypatch, True, OTHER, request) == off
    assert "fs_" not in str(off[1])

    # The pack that declares facts, with the setting off: no new key and no new word in a statement.
    await _materialize(_payloads(tmp_path, "first"))
    asked = {
        "subject_label": "Repository",
        "subject_id": CORE,
        "edge_types": REFERENCE,
        "direction": "both",
        "max_hops": 2,
    }
    answer, sent = await _statements(graph, monkeypatch, False, "l9-ops", asked)
    assert answer["edges"]
    assert not NEW_KEYS & answer.keys()
    assert not [edge for edge in answer["edges"] if "status" in edge]
    assert "fs_" not in str(sent)
