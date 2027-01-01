"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-ops, withdrawal, staleness, gds, qualification]
owner: engine-team
status: active
--- /L9_META ---

The four currentness settings given to ``l9-ops`` alone (``DOMAIN_SETTING_OVERRIDES``) beside PlasticOS, which keeps the
process values: each setting for itself, all four together, and switched off again. With the 0.12.0 pack, which declares
what two of them need, and with the deployed 0.8.0 pack, which does not.
Evidence: docs/campaigns/l9-domain-operationalization-01-12-26-26/DOMAIN-QUALIFICATION.md.
"""

from __future__ import annotations

import copy
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.two_tenants import (
    ALL_ON,
    GAMMA,
    L9_OPS,
    PLASTICOS,
    deployed,
    reviewed_0_12,
    running,
    stored,
    two_loads,
)
from tests.integration.test_l9_ops_currentness import _lower
from tests.unit.test_lower_topology_packets import ALPHA, BETA, CAP_CMD, CAP_UNRECORDED

pytestmark = pytest.mark.integration

WITHDRAWAL, EXCLUDED, GUARD, STATUS = ALL_ON
NEW, OLD = "0.12.0-reviewed", "0.8.0"
SIMILARITY = "gds_node_similarity_enabled"


def _packs(version: str = NEW) -> dict[str, bytes]:
    return {L9_OPS: reviewed_0_12() if version == NEW else deployed(L9_OPS), PLASTICOS: deployed(PLASTICOS)}


def _own(*names: str) -> dict[str, Any]:
    return {"domain_setting_overrides": {L9_OPS: dict.fromkeys(names, True)} if names else {}}


def _without_versions(batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The batches a CEG without withdrawal accepts."""
    kept = copy.deepcopy(batches)
    for payload in kept:
        for row in payload["batch"]:
            row.pop("evidence_version", None)
    return kept


async def _send(batches: list[dict[str, Any]]) -> Counter[str]:
    """Load them; how many relations had which outcome, and how many node rows were ``stale``."""
    from engine.handlers import handle_sync

    seen: Counter[str] = Counter()
    for payload in copy.deepcopy(batches):
        ack = await handle_sync(L9_OPS, payload)
        seen.update(row["outcome"] for row in ack.get("relationship_rows", []))
        seen["stale"] += ack.get("stale_count", 0)
    return +seen


async def _ask(direction: str, query: dict[str, Any]) -> dict[str, Any]:
    from engine.handlers import handle_match

    answer: dict[str, Any] = await handle_match(L9_OPS, {"query": query, "match_direction": direction, "top_n": 50})
    return answer


async def _references() -> dict[str, Any]:
    return await _ask("repository_references", {"repository_id": BETA})


async def _providers() -> dict[str, Any]:
    return await _ask("capability_providers", {"capability_kind": "command"})


def _words(answer: dict[str, Any]) -> list[str | None]:
    return sorted((row.get("fact_status") or {}).get("status", "") for row in answer["candidates"])


def _dependents(answer: dict[str, Any], repository: str = BETA) -> float:
    (row,) = [row for row in answer["candidates"] if row["candidate"]["repository_id"] == repository]
    return float(round(row["dimension_scores"]["observed_dependents"], 3))


async def _ended(graph_driver: Any) -> int:
    cypher = "MATCH ()-[r]->() WHERE r._withdrawn RETURN count(r) AS n"
    return int((await graph_driver.execute_query(cypher, parameters={}, database=L9_OPS))[0]["n"])


# ── Each setting for itself ──────────────────────────────────────────────────


@pytest.mark.parametrize("version", [NEW, OLD])
@pytest.mark.parametrize(
    ("names", "references", "late_relations", "late_nodes", "words"),
    [
        ((), 4, False, False, False),
        ((WITHDRAWAL,), 4, True, False, False),  # ended relations are marked and still counted
        ((WITHDRAWAL, EXCLUDED), 1, True, False, False),
        ((GUARD,), 4, False, True, False),
        ((STATUS,), 4, False, False, True),
        (tuple(ALL_ON), 1, True, True, True),
    ],
    ids=["none", "withdrawal", "withdrawal+excluded", "guard", "status", "all"],
)
async def test_each_setting_does_what_the_feature_list_says(
    graph_driver: Any,
    neo4j_container: dict[str, str],
    tmp_path: Path,
    *,
    version: str,
    names: tuple[str, ...],
    references: int,
    late_relations: bool,
    late_nodes: bool,
    words: bool,
) -> None:
    from engine.handlers import ValidationError

    first, second = two_loads(tmp_path / "loads")
    versioned = WITHDRAWAL in names
    earlier, later = (b.batches if versioned else _without_versions(b.batches) for b in (first, second))
    async with running(graph_driver, neo4j_container, tmp_path / "packs", _packs(version), switches=_own(*names)):
        await _send(earlier)
        before = await stored(graph_driver, L9_OPS)
        again = await _send(earlier)
        assert set(again) <= {"replayed"}
        assert await stored(graph_driver, L9_OPS) == before  # the same load again changes nothing

        await _send(later)
        if versioned:
            assert await _send(second.withdrawals) == {"withdrawn": 16}
        else:
            with pytest.raises(ValidationError, match="unsupported keys"):
                await _send(second.withdrawals)
        answer = await _references()
        assert len(answer["candidates"]) == references
        # The 0.8.0 pack declares neither the guard nor the status words, so the two settings do nothing with it.
        declares = version == NEW
        assert all(_words(answer)) == (words and declares)
        assert ("retired_candidates" in answer) == (words and declares)

        before = await stored(graph_driver, L9_OPS, without=["_withdrawn_at"])
        late = await _send(earlier)
        assert late.get("stale_evidence_version", 0) == (16 if late_relations else 0)
        assert late.get("stale", 0) == (9 if late_nodes and declares else 0)
        unchanged = await stored(graph_driver, L9_OPS, without=["_withdrawn_at"]) == before
        assert unchanged == (late_nodes and declares)


def test_excluding_ended_relations_without_withdrawal_is_refused_at_start() -> None:
    from engine.config.settings import Settings

    alone = _own(EXCLUDED)
    with pytest.raises(ValueError, match=f"{L9_OPS}: {EXCLUDED} requires {WITHDRAWAL}"):
        Settings(**alone)


# ── All four ─────────────────────────────────────────────────────────────────


async def test_the_same_loads_into_an_empty_graph_give_the_same_graph(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    first, second = two_loads(tmp_path / "loads")
    graphs, answers = [], []
    for name in ("one", "two"):
        async with running(graph_driver, neo4j_container, tmp_path / name, _packs(), switches=_own(*ALL_ON)):
            for batches in (first.batches, second.batches, second.withdrawals):
                await _send(batches)
            if name == "two":  # and everything once more, the old load included
                for batches in (first.batches, second.batches, second.withdrawals):
                    await _send(batches)
            graphs.append(await stored(graph_driver, L9_OPS, without=["_withdrawn_at"]))
            answers.append([(_words(a), len(a["candidates"])) for a in (await _references(), await _providers())])
    assert graphs[0] == graphs[1]
    assert answers[0] == answers[1] == [(["confirmed"], 1), (["confirmed"] * 2, 2)]


@pytest.mark.parametrize(("version", "after"), [(NEW, 1 / 3), (OLD, 0.5)])
async def test_dependents_over_ended_relations(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, version: str, after: float
) -> None:
    """Two repositories depend on BETA, then one. 0.12.0 counts one; 0.8.0 counts the ended one too, settings or not."""
    first, second = two_loads(tmp_path / "loads")
    async with running(graph_driver, neo4j_container, tmp_path / "packs", _packs(version), switches=_own(*ALL_ON)):
        await _send(first.batches)
        assert _dependents(await _providers()) == 0.5
        await _send(second.batches)
        await _send(second.withdrawals)
        assert _dependents(await _providers()) == round(after, 3)


async def test_jobs_of_the_domain_leave_ended_relations_out(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    """The pack has no job, so these two are invented. GAMMA no longer depends on BETA and no longer shares a command."""
    from engine.config.schema import GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec
    from engine.gds.scheduler import GDSScheduler
    from engine.handlers import _require_deps

    manual = GDSJobScheduleSpec(type="manual")
    groups = GDSJobSpec(
        name="qualify_louvain",
        algorithm="louvain",
        schedule=manual,
        projection=GDSProjectionSpec(nodelabels=["Repository"], edgetypes=["DEPENDS_ON"]),
        writeproperty="qualify_group",
    )
    alike = GDSJobSpec(
        name="qualify_similarity",
        algorithm="node_similarity",
        schedule=manual,
        projection=GDSProjectionSpec(nodelabels=["Repository", "Capability"], edgetypes=["PROVIDES"]),
        writeproperty="similarity",
        writeedge="QUALIFY_SIMILAR",
    )

    async def run() -> tuple[bool, set[str]]:
        """Is GAMMA in BETA's community, and which repositories is it similar to?"""
        driver, loader = _require_deps()
        spec = loader.load_domain(L9_OPS).model_copy(update={"gdsjobs": [groups, alike]})
        for job in (groups, alike):
            result = await GDSScheduler(spec, driver).execute_job(job)
            assert result["status"] == "success", result
        rows = await driver.execute_query(
            "MATCH (a:Repository {repository_id: $a}), (b:Repository {repository_id: $b}) "
            "OPTIONAL MATCH (a)-[:QUALIFY_SIMILAR]-(c) "
            "RETURN a.qualify_group = b.qualify_group AS same, collect(DISTINCT c.repository_id) AS alike",
            parameters={"a": GAMMA, "b": BETA},
            database=L9_OPS,
        )
        return rows[0]["same"], set(rows[0]["alike"])

    first, second = two_loads(tmp_path / "loads")
    root = tmp_path / "packs"
    on = _own(*ALL_ON) | {SIMILARITY: True}
    async with running(graph_driver, neo4j_container, root, _packs(), switches=on):
        await _send(first.batches)
        assert await run() == (True, {ALPHA, BETA})
        await _send(second.batches)
        await _send(second.withdrawals)
        assert await run() == (False, set())
    async with running(graph_driver, neo4j_container, root, _packs(), switches={SIMILARITY: True}, fresh=False):
        assert await run() == (True, {ALPHA, BETA})  # switched off: counted again


# ── Switched off again ───────────────────────────────────────────────────────


async def test_switched_off_the_marks_stay_and_readers_count_ended_relations_again(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    first, second = two_loads(tmp_path / "loads")
    offered = {"provides": [CAP_CMD, CAP_UNRECORDED]}
    third = _lower(
        tmp_path / "loads",
        12,
        {name: offered | {"refers_to_beta_at": () if name == BETA else (3, 9)} for name in (ALPHA, BETA, GAMMA)},
        second,
    )
    root = tmp_path / "packs"

    def ceg(*names: str) -> Any:
        return running(graph_driver, neo4j_container, root, _packs(), switches=_own(*names), fresh=False)

    async with running(graph_driver, neo4j_container, root, _packs(), switches=_own(*ALL_ON)):
        for batches in (first.batches, second.batches, second.withdrawals):
            await _send(batches)
        kept = await stored(graph_driver, L9_OPS)
        on = await _references()
        assert (_words(on), len(on["retired_candidates"]["rows"])) == (["confirmed"], 3)

    async with ceg(WITHDRAWAL, EXCLUDED):  # the last step at which an ended relation is still left out
        assert len((await _references())["candidates"]) == 1

    async with ceg():
        assert await stored(graph_driver, L9_OPS) == kept  # the restart removes and changes nothing
        off = await _references()
        assert (_words(off), "retired_candidates" in off) == ([""] * 4, False)
        # A load with versions, as the lowering writes it: its nodes are stored and every batch of relations is refused.
        relations = [p for p in third.batches if "evidence_version" in p["batch"][0]]
        assert relations
        for payload in relations:
            with pytest.raises(ValidationError, match="unsupported keys"):
                await _send([payload])
        # Without them, a relation stored with a version is refused as well; only one not seen before is stored.
        stated = [p for p in second.batches if "evidence_version" in p["batch"][0]]
        for payload in _without_versions(stated):
            with pytest.raises(ValidationError, match="already recorded with different"):
                await _send([payload])
        await _send(_without_versions(third.batches))
        assert await _ended(graph_driver) == 16

    async with ceg(*ALL_ON):  # on again: nothing was lost, and the relations loaded meanwhile take their version
        assert len((await _references())["candidates"]) == 4
        assert set(await _send(third.batches)) == {"version_advanced"}
        assert set(await _send(third.withdrawals)) == {"withdrawn"}
        assert await _ended(graph_driver) == 22
        assert _words(await _references()) == ["confirmed"] * 4
