"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, l9-ops, isolation, baseline, gds, qualification]
owner: engine-team
status: active
--- /L9_META ---

PlasticOS beside ``l9-ops`` in one CEG, against what PlasticOS did in v2.9.0: acknowledgements, stored graph, jobs,
communities, answers and the text of every statement. ``l9-ops`` has the four currentness settings on, by its own entry
in ``DOMAIN_SETTING_OVERRIDES``, and works before, after and during each step: loads, withdrawals, questions, a job over
ended relations. A statement or a job that picks up the other domain's settings shows only then. The expected digests were taken by running
``tests/fixtures/plasticos_record.py`` in a checkout of v2.9.0 (``bc904183``) with the evaluation settings on that the
deployment contract has had since; the same settings in v2.9.0 add ``match_id``, ``evaluation`` and
``scoring_meta.weights_used`` to an answer and change nothing else.
"""

from __future__ import annotations

import asyncio
import copy
import itertools
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.plasticos_record import digests, record
from tests.fixtures.two_tenants import (
    ALL_ON,
    CURRENTNESS,
    L9_OPS,
    PLASTICOS,
    deployed,
    last_write,
    reviewed_0_12,
    running,
    two_loads,
)

pytestmark = pytest.mark.integration

SIMILARITY = "gds_node_similarity_enabled"  # off in production, so that job is skipped there
GOLDEN = {
    False: {
        "acks": "ad879e3ba301c4beb24a44acd2925ba6499c405238c38df0eb677c5caf7b7c0c",
        "answers": "e2cf40abdd664e314d1604afa783c119c3902b39c3c4b73a20ec491113bf4204",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "59e3366f86dbe73d43349b1ec3466b6160857f12155cb12745bacfbd219fae1e",
        "statements": "affeba38b74a6c9180dc7dfc560a206de1c8d61f7488d1b5db0854b17dcedecd",
        "stored": "f89cd9d8f055b1300dcf1b3a63c25fa68c209356c3c5027104a0c1c48263e851",
    },
    True: {
        "acks": "ad879e3ba301c4beb24a44acd2925ba6499c405238c38df0eb677c5caf7b7c0c",
        "answers": "e2cf40abdd664e314d1604afa783c119c3902b39c3c4b73a20ec491113bf4204",
        "communities": "bf0d19e6e09b1a594b5d62389b442270295e410f70a4681a0bef50e220bf24b0",
        "jobs": "3a5a278ed8cba214d847367d7c2aac2b8dc7b4f2ff1a4187fda4a9d864cd32dd",
        "statements": "f91370ae2fc916058d74d131d07c6cc9174eff012a13980ba27f4ae4aab21eff",
        "stored": "2a9edcab3f053a1cb107f8c01c53787dc22dcd9e54db69d39f4a478e9045d54a",
    },
}


def _l9_ops_work(driver: Any, folder: Path) -> Callable[[str], Awaitable[None]]:
    """What ``l9-ops`` does before a step of PlasticOS: the same kind of step, over its own graph."""
    from engine.config.schema import GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec
    from engine.gds.scheduler import GDSScheduler
    from engine.handlers import _require_deps, handle_match, handle_sync

    first, second = two_loads(folder)
    loads = itertools.cycle([*first.batches, *second.batches, *second.withdrawals])
    # The pack has no job. This one is the community job of PlasticOS, over the repositories.
    job = GDSJobSpec(
        name="qualify_louvain",
        algorithm="louvain",
        schedule=GDSJobScheduleSpec(type="manual"),
        projection=GDSProjectionSpec(nodelabels=["Repository"], edgetypes=["DEPENDS_ON"]),
        writeproperty="qualify_community",
    )

    async def work(step: str) -> None:
        if step == "sync":
            for _ in range(12):
                assert (await handle_sync(L9_OPS, copy.deepcopy(next(loads))))["status"] == "success"
        elif step == "match":
            query = {"capability_kind": "command"}
            await handle_match(L9_OPS, {"query": query, "match_direction": "capability_providers", "top_n": 50})
        else:
            graph_driver, loader = _require_deps()
            spec = loader.load_domain(L9_OPS).model_copy(update={"gdsjobs": [job]})
            assert (await GDSScheduler(spec, graph_driver).execute_job(job))["status"] == "success"

    return work


@pytest.mark.parametrize("pack", ["0.12.0-reviewed", "0.8.0"])
@pytest.mark.parametrize("similarity", [False, True])
@pytest.mark.parametrize("order", ["alone", "l9-ops first", "l9-ops after", "at the same time"])
async def test_plasticos_is_what_it_was_in_v2_9_0(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path, *, order: str, similarity: bool, pack: str
) -> None:
    packs = {L9_OPS: reviewed_0_12() if pack == "0.12.0-reviewed" else deployed(L9_OPS), PLASTICOS: deployed(PLASTICOS)}
    switches = {SIMILARITY: similarity, "domain_setting_overrides": {L9_OPS: ALL_ON}}
    async with running(graph_driver, neo4j_container, tmp_path / "packs", packs, switches=switches):
        work, running_still, steps = _l9_ops_work(graph_driver, tmp_path / "loads"), [], 0  # type: ignore[var-annotated]

        async def between(step: str) -> None:
            nonlocal steps
            steps += 1
            if order == "alone" or (order == "l9-ops after" and steps == 1):
                return
            if order == "at the same time":
                if running_still:
                    await running_still.pop()
                running_still.append(asyncio.ensure_future(work(step)))
                await asyncio.sleep(0)
            else:
                await work(step)

        before = await last_write(graph_driver, L9_OPS)
        got = digests(await record(graph_driver, between=between))
        for task in running_still:
            await task
        assert steps > 15
        assert (await last_write(graph_driver, L9_OPS) > before) == (order != "alone")
        ended = "MATCH ()-[r]->() WHERE r._withdrawn RETURN count(r) AS n"
        counted = await graph_driver.execute_query(ended, parameters={}, database=L9_OPS)
        assert (counted[0]["n"] > 0) == (order != "alone")
    assert got == GOLDEN[similarity]


async def test_a_setting_that_reached_plasticos_would_show(
    graph_driver: Any, neo4j_container: dict[str, str], tmp_path: Path
) -> None:
    """The comparison bites: with the same four settings on for the whole process, PlasticOS is not what it was."""
    switches = dict.fromkeys(CURRENTNESS, True)
    async with running(graph_driver, neo4j_container, tmp_path, {PLASTICOS: deployed(PLASTICOS)}, switches=switches):

        async def between(step: str) -> None:
            pass

        got = digests(await record(graph_driver, between=between))
    assert {part for part in got if got[part] != GOLDEN[False][part]} == {"acks", "statements"}
