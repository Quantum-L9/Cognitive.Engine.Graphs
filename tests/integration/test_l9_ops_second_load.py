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

What a later load of Topology Packets leaves in the answers: a line, a file, a dependency and a provided
capability that the newest packet no longer states, and a repository that a load does not carry. Packets are synthetic and
pass through the real lowering.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.integration.test_l9_ops_repository_references import _references
from tests.integration.test_l9_ops_strategic_projection import _sync
from tests.integration.test_l9_ops_topology_sync import (  # noqa: F401
    EVIDENCE,
    KINDS,
    _jsonl,
    _match_all,
    _materialize,
    driver,
)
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

ROOT = Path(__file__).resolve().parents[2]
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
    """Confirmed references to ``beta``: the places by declaring repository."""
    current: dict[str, list[tuple[str, int]]] = {}
    for row in await _references(BETA):
        if row["fact_status"]["status"] == "confirmed":
            record = row["candidate"]
            current.setdefault(record["declaring_repository_id"], []).append(
                (record["source_path"], record["source_line"])
            )
    return {name: sorted(places) for name, places in current.items()}


async def test_what_the_newest_packet_no_longer_states_is_not_current(
    driver: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_fact_status_enabled", True)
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
    assert len(await _references(BETA)) == 5  # what is not stated is still held and answered

    # The dependency itself is gone.
    await _sync(_load(tmp_path / "c", None, "2"))
    assert await _named() == {SITE: [(CI, 12)]}


def _provider_load(root: Path, repository: str, seed: str, capabilities: list[str]) -> list[dict[str, Any]]:
    """One load of one repository whose packet states exactly these capabilities."""
    root.mkdir()
    edges = [_edge(n, "EXPOSES", repository, cap, ["evidence:manifest"]) for n, cap in enumerate(capabilities, 1)]
    return _lower(root, [make_bundle(root, repository.removeprefix("repo:"), {repository: REV_A}, edges, seed=seed)])[0]


async def _providers(kind: str) -> list[str]:
    return sorted(row[0] for row in (await _match_all([kind]))[kind])


async def test_a_provider_the_newest_packet_omits_is_still_named(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """These packets state no coverage and default settings withdraw nothing: an omission removes no provider.

    What its status is, and what does retire it, is in ``test_l9_ops_currentness.py``.
    """
    await _sync(_provider_load(tmp_path / "a", APP, "0", [CAP_CMD, CAP_UNRECORDED]))
    await _sync(_provider_load(tmp_path / "b", BETA, "0", [CAP_CMD]))
    await _sync(_provider_load(tmp_path / "c", APP, "1", [CAP_UNRECORDED]))
    assert await _providers("command") == [APP, BETA]
    assert await _providers("library-export") == [APP]


async def test_a_repository_with_no_packet_is_named_with_an_unknown_breadth(
    driver: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Nothing says which packet is its newest, so nothing is confirmed, and that is not shown to have ended."""
    from engine.handlers import handle_match

    await _sync(_provider_load(tmp_path / "a", APP, "0", [CAP_CMD]))
    forget = "MATCH (r:Repository {repository_id: $app}) REMOVE r.packet_id"
    await driver.execute_query(cypher=forget, parameters={"app": APP}, database="l9-ops")
    query = {"query": {"capability_kind": "command"}, "match_direction": "capability_providers", "top_n": 50}
    (row,) = (await handle_match("l9-ops", query))["candidates"]
    assert row["candidate"]["repository_id"] == APP
    assert row["eligible"]
    assert row["dimension_known"]["capability_breadth"] is False


def _deployed_pack() -> bytes:
    """The ``l9-ops`` pack production declares: the approved bytes in the deployment contract."""
    profile = yaml.safe_load((ROOT / ".l9/deployment.yaml").read_text(encoding="utf-8"))
    files = profile["targets"]["production"]["host"]["prerequisites"]["files"]
    (pack,) = [f for f in files if "/domains/l9-ops/revisions/" in f["path"] and f["path"].endswith("/spec.yaml")]
    data = base64.b64decode(pack["content_base64"])
    assert hashlib.sha256(data).hexdigest() == pack["sha256"]
    return data


async def test_a_provider_that_still_provides_is_answered_as_the_deployed_pack_answers(
    driver: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two real-shaped loads in which no capability ended: repositories, order, scores and dimensions are equal."""
    from engine.config.loader import DomainPackLoader, validate_native_bytes

    for name in ("slice-1", "slice-3"):
        await _materialize(_jsonl(EVIDENCE.parent / name / "batches.jsonl"))
    proposed = await _match_all(KINDS)
    assert all(proposed.values())
    deployed = validate_native_bytes(_deployed_pack(), "l9-ops", complete=True)
    served: list[str] = []

    def _serve(_loader: Any, domain_id: str) -> Any:
        served.append(domain_id)
        return deployed

    monkeypatch.setattr(DomainPackLoader, "load_domain", _serve)
    assert await _match_all(KINDS) == proposed
    assert served  # the second answer came from the deployed bytes
