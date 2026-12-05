"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-org-r, ceg-domain-neutral-dogfood, s2r]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2R (S4R-PREREG repairs R2 and R3), on Neo4j Enterprise through the
engine handlers.

1. Read-back by content: the S2R lowering (``lanes/S2R/batches.jsonl``) materializes into the
   ``l9-org-r`` pack revision, every node and edge reads back equal to ``lanes/S2R/manifest.jsonl``,
   and a replay changes nothing and creates no edge (as S2 did).
2. Reach knownness: C3, whose reach facts no record fixes, has downstream_reach unknown (null and
   listed in ``missing_evidence``) instead of S2's known 0.0. C0, C1 and C2 are unchanged from the
   frozen S2 evaluation (``l9-org`` pack, S2 snapshot) in both directions, apart from the two curated
   properties S2R adds to the candidate.
3. Edge evidence (R3, S2R-ADVANCES): with ``match_edge_evidence_refs_enabled`` on, every returned
   S2R row carries the ``evidence_ref`` of the ADVANCES edge that admitted it, and that ref resolves
   to a lowered manifest record. Under the frozen S2 snapshot the same rows carry none (the
   ADVANCES taxonomy edge has no evidence_ref).

The AG-04R flags are on in the test process only (FIRST-PROOF section 5), as in S3.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
S2R = REPO / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2R"


def _module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lower = _module("l9_org_s2r_lower", S2R / "lower.py")
w = _module("l9_org_s2r_witness", DESIGN_PACKS_ROOT / "l9-org" / "s3-witnesses" / "witness.py")
ID_PROPS = dict(lower.NODE_TYPES.values())
S2R_ONLY = ("reach_modelled", "reach_modelled_ref", "reach_modelled_evidence_ref", "record_evidence_ref")
UNMODELLED = "C3"


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


@pytest.fixture
async def engine(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """Boot over a root holding the frozen l9-org pack and the l9-org-r revision (D8 strict init_schema)."""
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.state import get_state

    for tenant in (w.TENANT, lower.TENANT):
        (tmp_path / tenant).mkdir()
        shutil.copy(DESIGN_PACKS_ROOT / tenant / "spec.yaml", tmp_path / tenant / "spec.yaml")
        cypher = f"CREATE OR REPLACE DATABASE `{tenant}` WAIT"
        await graph_driver.execute_query(cypher=cypher, parameters={}, database="system")
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": tmp_path,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        **dict.fromkeys(w.FLAGS, True),
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    yield graph_driver
    await lifecycle.shutdown()
    get_state().reset()


async def _materialize(tenant: str, payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from engine.handlers import handle_sync

    results = []
    for payload in payloads:
        result = await handle_sync(tenant, payload)
        assert result.get("status") == "success", result
        results.append(result)
    return results


async def _read_back(graph: Any) -> dict[str, dict[str, str]]:
    """Content of the l9-org-r graph, keyed like ``lower.expected_content``."""
    nodes: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (n) RETURN labels(n) AS l, properties(n) AS p", parameters={}, database=lower.TENANT
    ):
        (label,) = rec["l"]
        key = f"{label}|{rec['p'][ID_PROPS[label]]}"
        assert key not in nodes, f"duplicate node {key}"
        nodes[key] = lower.sha256(lower.canonical(rec["p"]))
    edges: dict[str, str] = {}
    for rec in await graph.execute_query(
        cypher="MATCH (a)-[r]->(b) RETURN type(r) AS t, properties(r) AS p, labels(a) AS al, "
        "properties(a) AS ap, labels(b) AS bl, properties(b) AS bp",
        parameters={},
        database=lower.TENANT,
    ):
        (from_label,), (to_label,) = rec["al"], rec["bl"]
        from_id, to_id = rec["ap"][ID_PROPS[from_label]], rec["bp"][ID_PROPS[to_label]]
        key = f"{rec['t']}|{from_id}|{to_id}|{rec['p'].get('evidence_ref')}"
        assert key not in edges, f"duplicate edge {key}"
        edges[key] = lower.sha256(lower.canonical(rec["p"]))
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}


async def _evaluate(tenant: str) -> dict[str, dict[str, dict[str, Any]]]:
    """Candidate rows by intervention id, per direction (volatile fields excluded, PREREG section 2.2)."""
    from engine.handlers import handle_match

    out: dict[str, dict[str, dict[str, Any]]] = {}
    for direction in w.DIRECTIONS:
        request = {"query": {"objective_id": w.OBJECTIVE}, "match_direction": direction, "top_n": 10}
        response = w.normalized(await handle_match(tenant, request))
        out[direction] = {row["candidate"]["intervention_id"]: row for row in response["candidates"]}
    return out


KNOWNNESS = ("dimension_known", "missing_evidence", "feature_contributions")


def _without(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in keys}


def _comparable(row: dict[str, Any], tenant: str) -> dict[str, Any]:
    """The row with S2R's curated facts (reach and the R3 part 3 record refs) removed and its tenant stamp checked and removed.

    ``_tenant`` differs by construction: the revision is served as its own tenant.
    """
    candidate = dict(row["candidate"])
    stamped = candidate.pop("_tenant", tenant)
    assert stamped == tenant, (stamped, candidate)
    return {**row, "candidate": {k: v for k, v in candidate.items() if k not in S2R_ONLY}}


async def test_s2r_snapshot_materializes_and_reads_back_by_content(engine: Any) -> None:
    payloads = _jsonl(S2R / "batches.jsonl")
    manifest = _jsonl(S2R / "manifest.jsonl")
    assert payloads == lower.lower()[0], "batches.jsonl is stale: rerun lanes/S2R/lower.py"
    for entry, payload in zip(manifest[1:-1], payloads, strict=True):
        assert entry["sha256"] == lower.sha256(lower.canonical(payload))
    expected = manifest[-1]["content"]
    assert expected == lower.expected_content(payloads)

    await _materialize(lower.TENANT, payloads)
    assert await _read_back(engine) == expected

    edge_payloads = [p for p in payloads if p["entity_type"] in lower.EDGE_TYPES]
    replay = await _materialize(lower.TENANT, payloads)
    assert sum(r.get("created_count", 0) for r in replay) == 0
    assert sum(r.get("replayed_count", 0) for r in replay) == sum(len(p["batch"]) for p in edge_payloads)
    assert await _read_back(engine) == expected


async def test_unmodelled_reach_is_unknown_and_modelled_candidates_are_unchanged(engine: Any) -> None:
    await _materialize(w.TENANT, w.base())
    await _materialize(lower.TENANT, _jsonl(S2R / "batches.jsonl"))
    s2 = await _evaluate(w.TENANT)
    s2r = await _evaluate(lower.TENANT)

    scored = [d for d in w.DIRECTIONS if s2[d][UNMODELLED]["eligible"]]
    assert scored == ["strategic_unblock"], "C3 must be scored somewhere, or this test proves nothing"
    for direction in w.DIRECTIONS:
        before, after = s2[direction][UNMODELLED], s2r[direction][UNMODELLED]
        assert not set(S2R_ONLY) & set(after["candidate"]), (direction, after["candidate"])
        if direction not in scored:
            # Excluded by its undecided DN-D1 gate in both packs: no dimension is evaluated.
            assert after == before, direction
            continue
        # S2: a known 0.0 computed over edges that were never modelled (S4-RESULT F-S4-3).
        assert before["dimension_known"]["downstream_reach"] is True, direction
        assert "downstream_reach" not in before["missing_evidence"], direction
        # S2R: unknown, never a known 0. It is missing evidence and contributes nothing.
        assert after["dimension_known"]["downstream_reach"] is False, direction
        assert "downstream_reach" in after["missing_evidence"], direction
        assert "downstream_reach" not in {c["feature_id"] for c in after["feature_contributions"]}, direction
        # Nothing else about C3 moves: the other dimensions, score, rank and gates are S2's.
        assert _without(_comparable(after, lower.TENANT), KNOWNNESS) == _without(
            _comparable(before, w.TENANT), KNOWNNESS
        ), direction

    for direction in w.DIRECTIONS:
        assert set(s2r[direction]) == set(s2[direction]), direction
        for cid in sorted(set(s2[direction]) - {UNMODELLED}):
            row = s2r[direction][cid]
            if row["eligible"]:  # an excluded diagnostic row projects the candidate id only
                assert row["candidate"]["reach_modelled"] is True, (direction, cid)
            assert _comparable(s2r[direction][cid], lower.TENANT) == _comparable(s2[direction][cid], w.TENANT), (
                direction,
                cid,
            )


async def test_admitting_advances_edge_carries_a_lowered_evidence_ref(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    await _materialize(w.TENANT, w.base())
    await _materialize(lower.TENANT, _jsonl(S2R / "batches.jsonl"))
    s2 = await _evaluate(w.TENANT)
    s2r = await _evaluate(lower.TENANT)
    lowered = {key.rsplit("|", 1)[-1] for key in _jsonl(S2R / "manifest.jsonl")[-1]["content"]["edges"]}

    for direction in w.DIRECTIONS:
        assert set(s2r[direction]) == set(s2[direction]), direction
        for cid, row in s2r[direction].items():
            if not row["eligible"]:
                continue  # an excluded diagnostic row is not a returned match row
            ref = f"curated:ADVANCES:{cid}->{w.OBJECTIVE}"
            assert ref in row["evidence_refs"], (direction, cid, row["evidence_refs"])
            assert set(row["evidence_refs"]) <= lowered, (direction, cid, row["evidence_refs"])
            assert row["evidence_refs_dropped"] == 0, (direction, cid)
            # The audit gap this closes: the frozen taxonomy edge carries no ref to cite.
            assert s2[direction][cid]["evidence_refs"] == [], (direction, cid, s2[direction][cid])
