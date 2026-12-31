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


def _provider_load(root: Path, repository: str, seed: str, capabilities: list[str]) -> list[dict[str, Any]]:
    """One load of one repository whose packet states exactly these capabilities."""
    root.mkdir()
    edges = [_edge(n, "EXPOSES", repository, cap, ["evidence:manifest"]) for n, cap in enumerate(capabilities, 1)]
    return _lower(root, [make_bundle(root, repository.removeprefix("repo:"), {repository: REV_A}, edges, seed=seed)])[0]


async def _providers(kind: str) -> list[str]:
    return sorted(row[0] for row in (await _match_all([kind]))[kind])


async def test_a_provider_that_ended_is_not_named(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """A repository whose newest packet no longer states the capability is no provider of it.

    ``beta`` provides the same capability and has no newer packet: it stays, so the packet of the edge is
    compared and not the one of the shared Capability. Pack 0.8.0 named ``app`` in both answers.
    """
    from engine.handlers import handle_match

    await _sync(_provider_load(tmp_path / "a", APP, "0", [CAP_CMD, CAP_UNRECORDED]))
    await _sync(_provider_load(tmp_path / "b", BETA, "0", [CAP_CMD]))
    assert await _providers("command") == [APP, BETA]
    assert await _providers("library-export") == [APP]

    await _sync(_provider_load(tmp_path / "c", APP, "1", [CAP_UNRECORDED]))
    assert await _providers("command") == [BETA]
    assert await _providers("library-export") == [APP]
    query = {"query": {"capability_kind": "command"}, "match_direction": "capability_providers", "top_n": 50}
    weighed = await handle_match("l9-ops", {**query, "weights": {"w_breadth": 0.0, "w_dependents": 1.0}})
    assert [row["candidate"]["repository_id"] for row in weighed["candidates"]] == [BETA]  # no weight readmits it
    kept = "MATCH (:Repository {repository_id: $app})-[r:PROVIDES]->(:Capability {capability_id: $cap}) RETURN count(r) AS n"
    rows = await driver.execute_query(cypher=kept, parameters={"app": APP, "cap": CAP_CMD}, database="l9-ops")
    assert rows[0]["n"] == 1  # the edge is held: only the answer changed

    # Stated again by a later packet: a provider again.
    await _sync(_provider_load(tmp_path / "d", APP, "2", [CAP_CMD]))
    assert await _providers("command") == [APP, BETA]
    assert await _providers("library-export") == []


async def test_a_repository_with_no_packet_is_still_named(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """Nothing to compare is not shown to have ended."""
    await _sync(_provider_load(tmp_path / "a", APP, "0", [CAP_CMD]))
    forget = "MATCH (r:Repository {repository_id: $app}) REMOVE r.packet_id"
    await driver.execute_query(cypher=forget, parameters={"app": APP}, database="l9-ops")
    assert await _providers("command") == [APP]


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
