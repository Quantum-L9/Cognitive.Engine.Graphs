"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, handlers, match, arbitration, scoring]
owner: engine-team
status: active
--- /L9_META ---

CEG-13 (re-audit 2026-11-28) on a real Neo4j: a hard or soft arbitration
constraint on an alias-sourced dimension compiles to valid Cypher and accepts /
rejects on the projected ``<dim>__known``.

The traversal alias ``grade`` is in scope only in the first scoring ``WITH``;
reconstructing ``grade.purity IS NULL`` in the arbitration ``WHERE`` referenced
a variable the scoring ``WITH`` had already projected out. The pack is the
synthetic ``orbital-logistics`` pack plus an optional
``(candidate:OrbitalDepot)-[:STOCKS]->(grade:PropellantGrade)`` step and a
``traversalalias`` dimension ``grade_purity`` (``grade.purity``, weight 0.1,
``defaultwhennull`` 0.0), served from a temporary root. Depots and their grades
are written by ``handle_sync`` (childsync) and matched by ``handle_match``.

===========  ================  ===========  ============================
depot        purity            known        ``grade_purity >= 0.5`` hard
===========  ================  ===========  ============================
pure         0.9               true         passes
dilute       0.2               true         fails (below threshold)
unrated      (stocked, none)   false        fails (unknown, scored 0.0)
bare         (no grade)        false        fails (unknown, scored 0.0)
===========  ================  ===========  ============================
"""

from __future__ import annotations

import copy
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_DOMAIN = "orbital-logistics"
_DIRECTION = "window_to_depot"
_PURITY = {
    "name": "grade_purity",
    "source": "traversalalias",
    "computation": "traversalalias",
    "alias": "grade",
    "candidateprop": "purity",
    "weightkey": "w_purity",
    "defaultweight": 0.1,
    "defaultwhennull": 0.0,
}


def _pack(constraint: dict[str, Any]) -> dict[str, Any]:
    raw = copy.deepcopy(yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / _DOMAIN / "spec.yaml").read_text(encoding="utf-8")))
    raw["traversal"] = {
        **(raw.get("traversal") or {}),
        "steps": [
            {
                "name": "stocked_grade",
                "pattern": "(candidate:OrbitalDepot)-[:STOCKS]->(grade:PropellantGrade)",
                "required": False,
            }
        ],
    }
    raw["scoring"]["dimensions"].append(copy.deepcopy(_PURITY))
    raw["decision_arbitration"] = {"enabled": True, "constraints": [constraint]}
    return raw


@pytest_asyncio.fixture
async def serve(
    tmp_path: Path, graph_driver, domain_database
) -> AsyncGenerator[Callable[[dict[str, Any]], None], None]:
    """Serve the variant pack from a temporary root; wipe its database afterwards."""
    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    def _serve(constraint: dict[str, Any]) -> None:
        pack_dir = tmp_path / _DOMAIN
        pack_dir.mkdir(exist_ok=True)
        (pack_dir / "spec.yaml").write_text(yaml.safe_dump(_pack(constraint), sort_keys=False), encoding="utf-8")
        get_state().reset()
        init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))

    yield _serve
    get_state().reset()
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=domain_database)


def _depot(depot_id: str, **props: Any) -> dict[str, Any]:
    return {"depot_id": depot_id, "accepts_hazmat": True, "docking_ports": 10, "reliability": 0.8, **props}


_DEPOTS = [
    _depot("pure", stocked_grades=[{"grade_code": "LOX-A", "purity": 0.9}]),
    _depot("dilute", stocked_grades=[{"grade_code": "LOX-D", "purity": 0.2}]),
    _depot("unrated", stocked_grades=[{"grade_code": "LOX-U"}]),
    _depot("bare"),
]


async def _sync_and_match() -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match, handle_sync

    synced = await handle_sync(_DOMAIN, {"entity_type": "orbital-depots", "batch": _DEPOTS})
    assert synced.get("status") in ("ok", "success"), synced
    result = await handle_match(_DOMAIN, {"query": {}, "match_direction": _DIRECTION, "top_n": 20})
    return {row["candidate"]["depot_id"]: row for row in result["candidates"]}


async def test_hard_constraint_on_alias_sourced_dimension(serve) -> None:
    serve({"dimension": "grade_purity", "threshold": 0.5, "hard": True})
    rows = await _sync_and_match()
    assert sorted(rows) == ["pure"]
    assert rows["pure"]["dimension_known"]["grade_purity"] is True


async def test_unknown_fails_a_zero_threshold_where_a_known_zero_would_pass(serve) -> None:
    serve({"dimension": "grade_purity", "threshold": 0.0, "hard": True})
    rows = await _sync_and_match()
    # dilute (0.2) and pure are known and >= 0; unrated / bare score 0.0 but are unknown.
    assert sorted(rows) == ["dilute", "pure"]


async def test_soft_constraint_on_alias_sourced_dimension(serve) -> None:
    serve({"dimension": "grade_purity", "threshold": 0.5, "hard": False, "penalty": 0.5})
    rows = await _sync_and_match()
    assert sorted(rows) == ["bare", "dilute", "pure", "unrated"]
    pure = rows["pure"]["score"]
    # Same reliability and ports; pure adds 0.1 * 0.9 and is not penalised.
    base = pure - 0.1 * 0.9
    assert rows["dilute"]["score"] == pytest.approx((base + 0.1 * 0.2) * 0.5, abs=1e-6)
    assert rows["unrated"]["score"] == pytest.approx(base * 0.5, abs=1e-6)
    assert rows["bare"]["score"] == pytest.approx(base * 0.5, abs=1e-6)
    # The penalty WITH carried the knownness columns through to the collapse.
    assert rows["unrated"]["dimension_known"]["grade_purity"] is False
