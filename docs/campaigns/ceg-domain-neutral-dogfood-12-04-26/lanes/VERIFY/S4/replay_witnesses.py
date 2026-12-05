"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, replay, witnesses]
owner: engine-team
status: active
--- /L9_META ---

VERIFY independent replay of the S3 witness variants W1-W7 (lanes/VERIFY/REPLAY.md section 3 step 3).

Each variant is rebuilt by the verifier from the base batches plus the delta the S3 fixture
(s3-witnesses/witness.py) defines; that fixture is loaded only to compare payload and evaluation
digests per variant (CTO directive #674 V2). Every variant runs on
a fresh database, and its result is judged against the pre-registered consequences in
lanes/VERIFY/PREREG.md section 2.2. A delta-free rebuild of the base is the control.

Usage (CEG checkout root, Neo4j Enterprise reachable):
  L9_VERIFY_NEO4J_URI=bolt://localhost:17687 L9_VERIFY_NEO4J_PASSWORD=... \
    uv run python <this file> <out.json>
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_replay_s3", HERE / "replay_s3.py")
if _spec is None or _spec.loader is None:
    raise ImportError("replay_s3.py not found beside this file")
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)

AP_ROOT = rs.ROOT / "tests/fixtures/action_graph"
AP_TENANT = "action-proof"
AP_DIRECTION = "prioritize_action"
DIRECTIONS = ("executable_now", "strategic_unblock")
W3_TARGET = "ceg:relationship-evidence-withdrawal"
W3_DEPENDENTS = ("ceg:outcome-evaluation", "ceg:impact-analysis", "ceg:adaptive-inference")
W3_EDGE = {"source_ref": "controlled:s3-w3", "confidence": 1.0, "assertion_status": "reported", "polarity": "positive"}
FIXTURE_VARIANTS = ("base", "w1", "w2", "w3", "w6", "w7")


def base() -> list[dict[str, Any]]:
    return rs.jsonl(rs.SNAP / "batches.jsonl")


def _batch(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for p in payloads if p["entity_type"] == entity_type for row in p["batch"]]


def variant(name: str) -> list[dict[str, Any]]:
    """The base plus the delta s3-witnesses/witness.py defines; main() compares the digests."""
    payloads = copy.deepcopy(base())
    if name == "w1":  # DQ-3 decided
        for row in _batch(payloads, "decisions"):
            if row["decision_id"] == "DQ-3":
                row["decided"] = True
    elif name == "w2":  # an irrelevant Repository revision
        for row in _batch(payloads, "repositories"):
            if row["repository_id"] == "Quantum-L9/l9-meta-injector":
                row["revision"] = "git:w2-irrelevant"
    elif name == "w3":  # controlled: three capabilities depend on the capability C1 unblocks
        ref = "controlled:W3:DEPENDS_ON:{}->" + W3_TARGET
        rows = [{"from_id": c, "to_id": W3_TARGET, "evidence_ref": ref.format(c), **W3_EDGE} for c in W3_DEPENDENTS]
        payloads.append({"entity_type": "depends-on", "batch": rows})
    elif name == "w6":  # rows reversed in every batch, edge batches reversed, nodes still first
        nodes = [p for p in payloads if "evidence_ref" not in p["batch"][0]]
        edges = [p for p in payloads if "evidence_ref" in p["batch"][0]]
        payloads = [dict(p, batch=list(reversed(p["batch"]))) for p in nodes + list(reversed(edges))]
    elif name == "w7":  # controlled: no resolves or delivers edges
        payloads = [p for p in payloads if p["entity_type"] not in ("resolves", "delivers")]
    elif name != "base":
        raise ValueError(name)
    return payloads


def fixture_variant(name: str) -> list[dict[str, Any]]:
    """The S3 fixture's own variant, loaded only to compare digests against the rebuild."""
    spec = importlib.util.spec_from_file_location("s3_witness", rs.PACK / "s3-witnesses/witness.py")
    if spec is None or spec.loader is None:
        raise ImportError("s3-witnesses/witness.py not found")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.variant(name)


def norm(resp: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in resp.items() if k not in ("query_id", "execution_time_ms")}


def rows(ev: dict[str, Any], direction: str) -> dict[str, dict[str, Any]]:
    return {r["candidate"]["intervention_id"]: r for r in ev[direction]["candidates"]}


def order(ev: dict[str, Any], direction: str) -> list[str]:
    eligible = [r for r in ev[direction]["candidates"] if r["eligible"]]
    return [r["candidate"]["intervention_id"] for r in sorted(eligible, key=lambda r: r["rank"])]


def drop(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in keys}


class Engine:
    """One engine lifecycle per run, on fresh tenant databases (l9-org, and action-proof for W5)."""

    def __init__(self) -> None:
        from engine.config.settings import settings

        rs.configure(settings)
        root = Path(settings.domains_root)
        (root / AP_TENANT).mkdir(exist_ok=True)
        shutil.copy(AP_ROOT / AP_TENANT / "spec.yaml", root / AP_TENANT / "spec.yaml")

    async def run(self, payloads: list[dict[str, Any]], *, commercial: bool = False) -> dict[str, Any]:
        from neo4j import AsyncGraphDatabase

        from engine.boot import GraphLifecycle
        from engine.handlers import handle_match, handle_sync
        from engine.state import get_state

        env = os.environ
        drv = AsyncGraphDatabase.driver(env["L9_VERIFY_NEO4J_URI"], auth=("neo4j", env["L9_VERIFY_NEO4J_PASSWORD"]))
        for db in (rs.TENANT, AP_TENANT):
            await drv.execute_query(f"CREATE OR REPLACE DATABASE `{db}` WAIT", database_="system")
        get_state().reset()
        life = GraphLifecycle()
        await life.startup()
        out: dict[str, Any] = {}
        try:
            if commercial:
                for p in commercial_payloads():
                    await handle_sync(AP_TENANT, p)
                out["commercial_alone"] = await commercial_view(handle_match)
            for p in payloads:
                result = await handle_sync(rs.TENANT, p)
                if result.get("status") != "success":
                    raise RuntimeError(f"sync failed: {result}")
            for d in DIRECTIONS:
                req = {"query": {"objective_id": "OBJ-1"}, "match_direction": d, "top_n": 10}
                out[d] = norm(await handle_match(rs.TENANT, req))
            if commercial:
                out["commercial_beside"] = await commercial_view(handle_match)
        finally:
            await life.shutdown()
            await drv.close()
        return out


def commercial_payloads() -> list[dict[str, Any]]:
    sys.path.insert(0, str(rs.ROOT))
    from tests.fixtures.action_graph.producer import abstain, offer

    return [
        {"entity_type": "accounts", "batch": [{"account_id": "acc-1"}]},
        {"entity_type": "commercial-contexts", "batch": [{"context_id": "ctx-1", "value_at_stake": 100.0}]},
        {"entity_type": "actions", "batch": [offer("acc-1", "ctx-1", dp=0.3, cost=0.0), abstain("acc-1", "ctx-1")]},
    ]


async def commercial_view(handle_match: Any) -> list[dict[str, Any]]:
    req = {"query": {"context_id": "ctx-1", "account_id": "acc-1"}, "match_direction": AP_DIRECTION, "top_n": 10}
    return list((await handle_match(AP_TENANT, req))["candidates"])


def judge(ev: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Each witness against its pre-registered consequence (PREREG section 2.2)."""
    b, w1, w2, w3, w7 = ev["base"], ev["w1"], ev["w2"], ev["w3"], ev["w7"]
    out: dict[str, Any] = {}
    b_ex, w1_ex = rows(b, "executable_now"), rows(w1, "executable_now")
    out["W1"] = {
        "a_c1_eligible_and_gate_gone": w1_ex["C1"]["eligible"] and not w1_ex["C1"]["failed_gates"],
        "b_c1_readiness_known": rows(w1, "strategic_unblock")["C1"]["dimension_known"]["readiness"],
        "c_c3_still_excluded": not w1_ex["C3"]["eligible"],
        "d_c0_c2_identical_but_rank": all(drop(w1_ex[c], "rank") == drop(b_ex[c], "rank") for c in ("C0", "C2")),
        "d_c0_c2_relative_order_kept": [c for c in order(w1, "executable_now") if c in ("C0", "C2")]
        == [c for c in order(b, "executable_now") if c in ("C0", "C2")],
        "e_strategic_unblock_unchanged": w1["strategic_unblock"] == b["strategic_unblock"],
    }
    out["W2"] = {"identical_both_directions": all(w2[d] == b[d] for d in DIRECTIONS)}
    b_su, w3_su = rows(b, "strategic_unblock"), rows(w3, "strategic_unblock")
    others_same = all(w3_su[c]["dimension_scores"] == b_su[c]["dimension_scores"] for c in ("C0", "C2", "C3")) and all(
        w3_su[c]["dimension_known"] == b_su[c]["dimension_known"] for c in b_su
    )
    own_scalars_same = all(
        w3_su[c]["dimension_scores"][k] == b_su[c]["dimension_scores"][k]
        for c in b_su
        for k in ("readiness", "effort_efficiency")
    )
    out["W3"] = {
        "c1_reach_before_after": [
            b_su["C1"]["dimension_scores"]["downstream_reach"],
            w3_su["C1"]["dimension_scores"]["downstream_reach"],
        ],
        "c0_c1_reversed": order(b, "strategic_unblock").index("C0") < order(b, "strategic_unblock").index("C1")
        and order(w3, "strategic_unblock").index("C1") < order(w3, "strategic_unblock").index("C0"),
        "other_candidates_and_knownness_unchanged": others_same,
        "own_scalars_unchanged": own_scalars_same,
        "executable_now_identical": w3["executable_now"] == b["executable_now"],
        "no_reversal_in_base": order(b, "strategic_unblock")[0] == "C0",
    }
    c0, c3 = b_su["C0"], b_su["C3"]
    out["W4"] = {
        "c0_effort_known_zero_cost": c0["dimension_known"]["effort_efficiency"]
        and c0["dimension_scores"]["effort_efficiency"] == 1.0
        and "effort_efficiency" not in c0["missing_evidence"],
        "c3_effort_unknown_listed_missing_not_contributed": not c3["dimension_known"]["effort_efficiency"]
        and "effort_efficiency" in c3["missing_evidence"]
        and all(f["feature_id"] != "effort_efficiency" for f in c3["feature_contributions"]),
    }
    w5 = ev["w5"]
    out["W5"] = {
        "commercial_unchanged_by_l9": w5["commercial_alone"] == w5["commercial_beside"],
        "l9_unchanged_by_commercial": all(w5[d] == b[d] for d in DIRECTIONS),
        "no_cross_tenant_rows": all(
            r["candidate"].get("_tenant", rs.TENANT) == rs.TENANT for d in DIRECTIONS for r in w5[d]["candidates"]
        )
        and all(r["candidate"].get("_tenant") == AP_TENANT for r in w5["commercial_beside"]),
    }
    out["W6"] = {
        "s3_permutation_identical": all(ev["w6"][d] == b[d] for d in DIRECTIONS),
        "batches_reversed_identical": all(ev["w6_batches_reversed"][d] == b[d] for d in DIRECTIONS),
        "batches_reversed_candidate_count": {d: len(ev["w6_batches_reversed"][d]["candidates"]) for d in DIRECTIONS},
    }
    out["W7"] = {
        d: {
            "c0_first": order(w7, d)[:1] == ["C0"],
            "no_unknown_utility_above_c0": all(
                r["score"] <= rows(w7, d)["C0"]["score"] for r in w7[d]["candidates"] if r["eligible"]
            ),
        }
        for d in DIRECTIONS
    }
    return out


async def main() -> dict[str, Any]:
    eng = Engine()
    ev: dict[str, Any] = {"base": await eng.run(variant("base")), "control": await eng.run(variant("base"))}
    for name in ("w1", "w2", "w3", "w6", "w7"):
        ev[name] = await eng.run(variant(name))
    ev["w4"] = ev["base"]  # W4 is read from the base snapshot (no delta)
    ev["w5"] = await eng.run(variant("base"), commercial=True)
    # A stronger permutation the pre-registration also covers ("different insertion order"): node
    # batch order reversed too (F-S4-6).
    rev = [dict(p, batch=list(reversed(p["batch"]))) for p in reversed(variant("base"))]
    rev_nodes = [p for p in rev if "from_id" not in (p["batch"] or [{}])[0]]
    ev["w6_batches_reversed"] = await eng.run(rev_nodes + [p for p in rev if p not in rev_nodes])
    digests = {k: {d: rs.sha(v[d]) for d in DIRECTIONS} for k, v in ev.items()}
    fixture: dict[str, Any] = {}
    for name in FIXTURE_VARIANTS:  # the S3 fixture's variant, through the same engine
        fx = fixture_variant(name)
        fx_digest = {d: rs.sha(v) for d, v in (await eng.run(fx)).items()}
        fixture[name] = {
            "payload_match": rs.sha(fx) == rs.sha(variant(name)),
            "payload_sha256": rs.sha(fx),
            "evaluation_match": fx_digest == digests[name],
        }
    for name, ref in (("w4", "base"), ("w5", "base")):  # no payload delta in the S3 fixture
        fixture[name] = {"payload_match": True, "evaluation_match": digests[name] == digests[ref], "same_as": ref}
    return {
        "control_equals_base": ev["control"] == ev["base"],
        "base_digests_match_record": {d: digests["base"][d] == rs.RECORD["result_sha256"][d] for d in DIRECTIONS},
        "judgement": judge(ev),
        "digests": digests,
        "fixture_comparison": fixture,
    }


if __name__ == "__main__":
    result = asyncio.run(main())
    Path(sys.argv[1]).write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
