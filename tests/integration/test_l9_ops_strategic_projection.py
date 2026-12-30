"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, strategic-plan, strategic-planner-activation-01]
owner: engine-team
status: active
--- /L9_META ---

STRATEGIC-PLANNER-ACTIVATION-01: the Strategic Plan read model of the ``l9-ops`` pack on Neo4j
Enterprise, through the engine handlers. The Plan is synthetic. Proven here: a projected revision is
returned by ``strategic_frontier`` and only for its own ref, a replay creates nothing, a later
revision leaves the earlier one byte-identical, one reused relation identity with other content is
refused, a repository the graph does not hold is refused rather than created, and the PlasticOS
tenant served beside it accepts none of it.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from tests.integration.test_l9_ops_topology_sync import OTHER, TENANT, _count, driver  # noqa: F401

pytestmark = pytest.mark.integration

REV1, REV2 = "plan-revision/synthetic@1", "plan-revision/synthetic@2"
REPO, BARE_REPO = "repo:synthetic-org/alpha", "repo:synthetic-org/beta"
KINDS = {
    "goal/g": "strategic_goal",
    "target/a": "strategic_target",
    "target/b": "strategic_target",
    "target/c": "strategic_target",
    "hypothesis/h": "strategic_hypothesis",
}
RELATIONS = [
    ("advances", "target/a", "goal/g"),
    ("enables", "target/a", "target/b"),
    ("enables-under", "target/a", "hypothesis/h"),
    ("plan-depends-on", "target/b", "target/a"),
    ("plan-depends-on", "target/c", "target/a"),
    ("conflicts-with", "target/b", "target/c"),
    ("supersedes", "target/c", "target/b"),
]


def _digest(statement: str) -> str:
    return "sha256:" + hashlib.sha256(statement.encode()).hexdigest()


def _key(rev: str, ref: str) -> str:
    """An opaque key over revision, ref, kind and full statement, as the Planner derives one."""
    return _digest("|".join([rev, ref, KINDS[ref], f"the statement of {ref}"]))


def _node(rev: str, ref: str) -> str:
    return f"{rev}#{_key(rev, ref)}"


def _edge(rev: str, name: str, from_id: str, to_id: str) -> dict[str, Any]:
    return {
        "from_id": from_id,
        "to_id": to_id,
        "evidence_ref": f"{rev}/{_digest(name)}",
        "source_ref": f"memory:record-of-{rev}#{_digest(name)}",
        "confidence": 1.0,
        "assertion_status": "reported",
        "polarity": "positive",
    }


def _relies(rev: str, node: str, repository: str) -> dict[str, Any]:
    return _edge(rev, f"relies:{node}->{repository}", _node(rev, node), repository)


def _plan(rev: str) -> list[dict[str, Any]]:
    record = f"memory:record-of-{rev}"
    revision = {"plan_revision_ref": rev, "plan_ref": "plan/synthetic", "graph_digest": f"sha256:{rev}"}
    nodes = [
        {
            "strategic_node_id": _node(rev, ref),
            "node_key": _key(rev, ref),
            "node_kind": kind,
            "epistemic_class": "hypothesis" if kind == "strategic_hypothesis" else "strategic_intent",
            "plan_revision_ref": rev,
            "record_ref": record,
            "source_class": "curated",
        }
        for ref, kind in KINDS.items()
    ]
    batches = {
        "strategic-plan-revisions": [{**revision, "record_ref": record, "source_class": "curated"}],
        "strategic-nodes": nodes,
        "in-revision": [_edge(rev, f"in:{ref}", _node(rev, ref), rev) for ref in KINDS],
    }
    for entity, source, target in RELATIONS:
        row = _edge(rev, f"{entity}:{source}->{target}", _node(rev, source), _node(rev, target))
        batches.setdefault(entity, []).append(row)
    batches["relies-on"] = [
        _relies(rev, "target/a", REPO),
        _relies(rev, "target/b", REPO),
        _relies(rev, "target/c", BARE_REPO),
    ]
    return [{"entity_type": entity, "batch": rows} for entity, rows in batches.items()]


async def _sync(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    results = [await handle_sync(TENANT, payload) for payload in payloads]
    assert all(result["status"] == "success" for result in results), results
    return results


async def _observed_graph() -> None:
    row = {"assertion_status": "observed"}
    provides = {**_edge("topology", "provides", REPO, "capability:synthetic"), **row}
    await _sync(
        [
            {"entity_type": "repositories", "batch": [{"repository_id": REPO}, {"repository_id": BARE_REPO}]},
            {
                "entity_type": "capabilities",
                "batch": [{"capability_id": "capability:synthetic", "capability_kind": "command"}],
            },
            {"entity_type": "provides", "batch": [provides]},
        ]
    )


async def _frontier(rev: str) -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match

    request = {"query": {"plan_revision_ref": rev}, "match_direction": "strategic_frontier", "top_n": 100}
    rows = (await handle_match(TENANT, request))["candidates"]
    refs = {_key(rev, ref): ref for ref in KINDS}
    found = {refs[row["candidate"]["node_key"]]: row for row in rows}
    assert len(found) == len(rows), "a node was returned twice"
    return found


async def _snapshot(graph: Any, rev: str) -> list[Any]:
    rows = await graph.execute_query(
        cypher="MATCH (n) WHERE n.plan_revision_ref = $rev OPTIONAL MATCH (n)-[r]->(m) "
        "RETURN properties(n) AS n, type(r) AS t, properties(r) AS r, properties(m) AS m",
        parameters={"rev": rev},
        database=TENANT,
    )
    return sorted(repr(sorted(row.items())) for row in rows)


async def test_a_revision_projects_is_returned_and_replays_without_a_write(driver: Any) -> None:  # noqa: F811
    await _observed_graph()
    payloads = _plan(REV1)
    first = await _sync(payloads)
    edges = sum(len(p["batch"]) for p in payloads[2:])
    assert sum(r.get("created_count", 0) for r in first) == edges
    before = await _snapshot(driver, REV1)
    replay = await _sync(payloads)
    assert sum(r.get("created_count", 0) for r in replay) == 0
    assert sum(r.get("replayed_count", 0) for r in replay) == edges
    assert await _snapshot(driver, REV1) == before

    found = await _frontier(REV1)
    assert set(found) == set(KINDS)
    assert {row["candidate"]["plan_revision_ref"] for row in found.values()} == {REV1}
    assert found["hypothesis/h"]["candidate"]["epistemic_class"] == "hypothesis"
    # target/a: enables b, b and c depend on it (two distinct nodes), its repository provides one
    # capability and target/b relies on the same repository.
    scores = found["target/a"]["dimension_scores"]
    assert scores["plan_leverage"] == pytest.approx(0.5)
    assert scores["capability_support"] == pytest.approx(1 / 3)
    assert scores["shared_reliance"] == pytest.approx(1 / 3)
    # Nothing recorded is unknown, not a measured zero.
    assert not found["target/c"]["dimension_scores"].get("capability_support")
    assert max(found, key=lambda ref: found[ref]["score"]) == "target/a"


async def test_a_later_revision_leaves_the_earlier_one_untouched(driver: Any) -> None:  # noqa: F811
    await _observed_graph()
    await _sync(_plan(REV1))
    before = await _snapshot(driver, REV1)
    await _sync(_plan(REV2))
    assert await _snapshot(driver, REV1) == before
    assert set(await _frontier(REV1)) == set(KINDS)
    second = await _frontier(REV2)
    assert set(second) == set(KINDS)
    # Another revision relying on the same repository is not a peer of this one.
    assert second["target/a"]["dimension_scores"]["shared_reliance"] == pytest.approx(1 / 3)
    assert await _frontier("plan-revision/never-projected@1") == {}


async def test_the_plans_words_and_names_cannot_be_stored_or_returned(
    driver: Any,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A sender that still sends them gets them dropped or refused; nothing stored, answered or logged has them."""
    from engine.handlers import ValidationError, handle_sync

    caplog.set_level("DEBUG")
    words, name = "MARKED-WORDS-OF-THE-PLAN", "target/MARKED-NAME-OF-THE-PLAN"
    await _observed_graph()
    revision, nodes, *_ = _plan(REV1)
    await _sync([revision])
    answer = ""
    try:
        spoken = [{**row, "statement": words, "node_ref": name} for row in nodes["batch"]]
        answer = repr(await handle_sync(TENANT, {**nodes, "batch": spoken}))
    except ValidationError as refused:
        answer = str(refused)
    seen = " ".join([answer, repr(await _snapshot(driver, REV1)), repr(await _frontier(REV1)), caplog.text])
    assert words not in seen
    assert name not in seen


async def test_changed_content_and_an_unknown_repository_are_refused(driver: Any) -> None:  # noqa: F811
    from engine.handlers import ValidationError, handle_sync

    await _observed_graph()
    await _sync(_plan(REV1))
    before, count = await _snapshot(driver, REV1), await _count(driver, TENANT)
    moved = _edge(REV1, "advances:target/a->goal/g", _node(REV1, "target/b"), _node(REV1, "goal/g"))
    with pytest.raises(ValidationError, match="nothing written"):
        await handle_sync(TENANT, {"entity_type": "advances", "batch": [moved]})
    absent = _relies(REV1, "target/a", "repo:synthetic-org/not-in-the-graph")
    with pytest.raises(ValidationError, match="nothing written"):
        await handle_sync(TENANT, {"entity_type": "relies-on", "batch": [absent]})
    assert await _snapshot(driver, REV1) == before
    assert await _count(driver, TENANT) == count


async def test_the_plasticos_tenant_accepts_no_plan_row(driver: Any) -> None:  # noqa: F811
    from engine.handlers import ValidationError, handle_sync

    for payload in _plan(REV1):
        with pytest.raises(ValidationError, match="No sync endpoint for entity type"):
            await handle_sync(OTHER, payload)
    assert await _count(driver, OTHER) == 0
