"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, evidence]
owner: engine-team
status: active
--- /L9_META ---

S4-R arm iii/iv tool: the S4 tool (S4/arms.jsonl) with the repaired engine's flags added (S4R-PREREG §2).
CEG `match` over the re-materialized snapshot (tenant l9-org); the runtime is CEG at the GO sha.
Usage: arm-ceg-match <executable_now|strategic_unblock> ['{"objective_id": "OBJ-1"}'] [top_n]"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

RT = Path("/home/user/s4work/runtime")
FLAGS = [
    "match_consumer_knownness_missing_evidence_enabled",
    "match_consumer_evidence_refs_enabled",
    "match_gate_exclusion_diagnostics_enabled",
    "match_consumer_weighted_contribution_enabled",
    "match_gate_blocking_nodes_enabled",  # R1, #685
    "match_evaluation_coordinates_enabled",  # R4, #684
    # R2 / R3 flags, if any, are added here when those repairs merge (before GO, never after a run)
]


async def main():
    import logging

    logging.disable(logging.WARNING)
    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.handlers import handle_match
    from engine.state import get_state

    direction = sys.argv[1]
    query = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {"objective_id": "OBJ-1"}
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    root = Path(tempfile.mkdtemp())
    (root / "l9-org").mkdir()
    shutil.copy(RT / "tests/fixtures/design_packs/l9-org/spec.yaml", root / "l9-org/spec.yaml")
    for k, v in {
        "neo4j_uri": os.environ.get("L9_VERIFY_NEO4J_URI", "bolt://localhost:17687"),
        "neo4j_username": "neo4j",
        "neo4j_password": os.environ["L9_VERIFY_NEO4J_PASSWORD"],
        "domains_root": root,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": False,
        **dict.fromkeys(FLAGS, True),
    }.items():
        setattr(settings, k, v)
    get_state().reset()
    life = GraphLifecycle()
    await life.startup()
    try:
        resp = await handle_match("l9-org", {"query": query, "match_direction": direction, "top_n": top_n})
    finally:
        await life.shutdown()
    sys.stdout.write(
        json.dumps(
            {k: v for k, v in resp.items() if k not in ("query_id", "execution_time_ms")},
            indent=1,
            sort_keys=True,
            default=str,
        )
        + "\n"
    )


asyncio.run(main())
