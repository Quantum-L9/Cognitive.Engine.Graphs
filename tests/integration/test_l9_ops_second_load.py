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

What a later load of Topology Packets leaves in the answers: a line, a file and a dependency that the
newest packet no longer states, and a repository that a load does not carry. Packets are synthetic and
pass through the real lowering.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.integration.test_l9_ops_repository_references import _references
from tests.integration.test_l9_ops_strategic_projection import _sync
from tests.integration.test_l9_ops_topology_sync import _match_all, driver  # noqa: F401
from tests.unit.test_lower_topology_packets import (
    ACTION,
    BETA,
    CAP_CMD,
    CAP_UNRECORDED,
    REV_A,
    REV_B,
    RUN,
    _claim,
    _edge,
    _lower,
    make_bundle,
)

pytestmark = pytest.mark.integration

CI, RELEASE = ".github/workflows/ci.yml", ".github/workflows/release.yml"
APP, SITE = "repo:synthetic-org/app", "repo:synthetic-org/site"


def _load(root: Path, app_lines: list[str] | None, seed: str) -> list[dict[str, Any]]:
    """One load: ``beta``, ``site`` when it is the first load, and ``app`` with these lines of evidence."""
    root.mkdir()
    published = {**RUN, "run_id": 7001 + int(seed), "published_at": f"2026-12-2{6 + int(seed)}T00:00:00Z"}
    entries = [make_bundle(root, "synthetic-org/beta", {BETA: REV_B}, [], seed=seed, publication=published)]
    claims = [_claim(1, "workflow.uses_action", ACTION.format("x"), APP, evidence_refs=app_lines or [])]
    if app_lines is None:
        claims = [_claim(1, "workflow.checkout_ref", "unrelated", APP)]
    entries.append(
        make_bundle(root, "synthetic-org/app", {APP: REV_A}, [], claims=claims, seed=seed, publication=published)
    )
    if seed == "0":
        site = [_claim(1, "workflow.uses_action", ACTION.format("x"), SITE)]
        entries.append(
            make_bundle(root, "synthetic-org/site", {SITE: REV_A}, [], claims=site, seed=seed, publication=published)
        )
    return _lower(root, entries)[0]


async def _named() -> dict[str, list[tuple[str, int]]]:
    """Current references to ``beta``: the places by declaring repository."""
    current: dict[str, list[tuple[str, int]]] = {}
    for row in await _references(BETA):
        if row["dimension_scores"]["current_statement"]:
            record = row["candidate"]
            current.setdefault(record["declaring_repository_id"], []).append(
                (record["source_path"], record["source_line"])
            )
    return {name: sorted(places) for name, places in current.items()}


async def test_what_the_newest_packet_no_longer_states_is_not_current(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    everywhere = ["evidence:workflow", "evidence:workflow_30", "evidence:workflow_41", "evidence:other_workflow"]
    await _sync(_load(tmp_path / "a", everywhere, "0"))
    assert await _named() == {APP: [(CI, 12), (CI, 30), (CI, 41), (RELEASE, 5)], SITE: [(CI, 12)]}

    # One line and one file less. `site` is missing from this load: missing is not deleted.
    await _sync(_load(tmp_path / "b", everywhere[:2], "1"))
    assert await _named() == {APP: [(CI, 12), (CI, 30)], SITE: [(CI, 12)]}
    read_at = {
        r["candidate"]["declaring_repository_id"]: r["candidate"]["observed_at"] for r in await _references(BETA)
    }
    assert read_at[SITE] == "2026-12-26T00:00:00Z"  # and its facts say how old they are
    assert len(await _references(BETA)) == 5  # what ended is still held, and scored as ended

    # The dependency itself is gone.
    await _sync(_load(tmp_path / "c", None, "2"))
    assert await _named() == {SITE: [(CI, 12)]}


async def test_a_provider_that_ended_is_still_named(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """The limit of ``capability_providers`` in pack 0.8.0: it reads edges and compares no packet.

    A repository that stopped providing a capability stays in the answer. Nothing withdraws the edge:
    ``superseded_withdrawals`` covers only a fact that the newer packet states again. Readers must say so.
    """
    for name, seed, capabilities in (("a", "0", [CAP_CMD, CAP_UNRECORDED]), ("b", "1", [CAP_UNRECORDED])):
        root = tmp_path / name
        root.mkdir()
        edges = [_edge(n, "EXPOSES", APP, cap, ["evidence:manifest"]) for n, cap in enumerate(capabilities, 1)]
        await _sync(_lower(root, [make_bundle(root, "synthetic-org/app", {APP: REV_A}, edges, seed=seed)])[0])
        providers = await _match_all(["command", "library-export"])
        assert [len(rows) for rows in providers.values()] == [1, 1]
