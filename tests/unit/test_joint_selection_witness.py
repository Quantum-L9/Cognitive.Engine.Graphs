"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, handlers, match, joint-selection, witness]
owner: engine-team
status: active
--- /L9_META ---

MATH-BUILD PR-2 consumer witness: one match request through ``handle_match``,
default against provider-enabled, on identical inputs.

The repository's synthetic fixtures carry no cost property, so the pool here is
a sanitized in-test fixture whose candidate nodes carry ``cost_credits`` and a
``lane`` exclusion property. The fake driver behaves like the match Cypher for
the RETURN read here (``ORDER BY score DESC``, ``LIMIT $top_n``); no Neo4j runs.
Each test records the selected ids, objective, resource use, latency and the
decision delta in the joint-selection log record and asserts them.
"""

from __future__ import annotations

import ast
import importlib.util
import logging
import os
import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.config.settings import settings
from engine.handlers import handle_match, init_dependencies
from tests.fixtures.domain_contracts import synthetic_loader

if os.environ.get("CI") and importlib.util.find_spec("scipy") is None:
    pytest.fail("`solver` extra missing under CI: the witness must run, not skip", pytrace=False)
pytest.importorskip("scipy.optimize", reason="optional `solver` extra not installed")

pytestmark = pytest.mark.unit

DOMAIN = "orbital-logistics"
DIRECTION = "window_to_depot"
# score, cost_credits, lane. Budget 10, top_n 3: the default cut {a,b,c} costs 15.
POOL = [
    ("a", 0.90, 6, "L1"),
    ("b", 0.80, 5, "L2"),
    ("c", 0.70, 4, "L2"),
    ("d", 0.50, 1, None),
    ("e", 0.40, 1, None),
    ("f", 0.30, 1, None),
]


def _rows(overrides: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = []
    for cid, score, cost, lane in POOL:
        node: dict[str, Any] = {"depot_id": cid, "cost_credits": cost, "lane": lane}
        node.update((overrides or {}).get(cid, {}))
        rows.append({"candidate": node, "score": score})
    return rows


class Driver:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows, self.calls = rows, []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append(dict(parameters))
        ordered = sorted(self.rows, key=lambda r: -r["score"])[: parameters["top_n"]]
        return [{"candidate": dict(r["candidate"]), "score": r["score"]} for r in ordered]


async def _match(rows: list[dict[str, Any]], top_n: int = 3) -> tuple[list[str], float]:
    loader = MagicMock()
    loader.load_domain.return_value = synthetic_loader().load_domain(DOMAIN)
    loader.list_domains.return_value = [DOMAIN]
    init_dependencies(Driver(rows), loader)  # type: ignore[arg-type]
    t0 = time.perf_counter()
    response = await handle_match(DOMAIN, {"query": {}, "match_direction": DIRECTION, "top_n": top_n})
    return [c["candidate"]["depot_id"] for c in response["candidates"]], time.perf_counter() - t0


def _record(caplog: pytest.LogCaptureFixture) -> dict[str, Any]:
    (msg,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("joint_selection ")]
    return ast.literal_eval(msg.removeprefix("joint_selection "))


@pytest.fixture
def budgeted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "joint_selection_budgets", {"cost_credits": 10.0})


async def test_witness_budget_changes_the_decision(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, budgeted: None
) -> None:
    default_ids, default_s = await _match(_rows())
    assert default_ids == ["a", "b", "c"]  # flag off: the query's own cut, cost 15 > 10
    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        joint_ids, joint_s = await _match(_rows())
    rec = _record(caplog)
    assert joint_ids == ["b", "c", "d"]
    assert rec["method"] == "milp"
    assert rec["objective"] == pytest.approx(2.0)
    assert rec["resource_use"] == {"cost_credits": 10.0}
    assert rec["default_ids"] == ["a", "b", "c"]
    assert rec["default_feasible"] is False
    assert rec["default_resource_use"] == {"cost_credits": 15.0}
    assert rec["decision_delta"] == {"added": ["d"], "removed": ["a"]}
    assert rec["latency_s"] > 0
    assert default_s > 0
    assert joint_s > 0


async def test_witness_exclusion_property(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, budgeted: None
) -> None:
    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    monkeypatch.setattr(settings, "joint_selection_exclusion_property", "lane")
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        ids, _ = await _match(_rows())
    rec = _record(caplog)
    assert ids == ["a", "d", "e"]  # b and c share lane L2: at most one
    assert rec["objective"] == pytest.approx(1.8)


async def test_witness_missing_cost_is_unknown_not_zero(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, budgeted: None
) -> None:
    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        ids, _ = await _match(_rows({"d": {"cost_credits": None}, "e": {"cost_credits": float("nan")}}))
    rec = _record(caplog)
    # d and e have no known cost: held out, never priced as free
    assert "d" not in ids
    assert "e" not in ids
    assert {"id": "d", "property": "cost_credits", "reason": "missing"} in rec["unknown_evidence"]
    assert {"id": "e", "property": "cost_credits", "reason": "non_finite"} in rec["unknown_evidence"]
    assert ids == ["b", "c", "f"]


async def test_witness_prerequisite_outside_pool_is_unknown(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, budgeted: None
) -> None:
    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    monkeypatch.setattr(settings, "joint_selection_prerequisite_property", "needs")
    rows = _rows({"b": {"needs": "zz"}, "d": {"needs": "c"}})
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        ids, _ = await _match(rows)
    rec = _record(caplog)
    assert {"id": "b", "property": "needs", "reason": "prerequisite_outside_pool"} in rec["unknown_evidence"]
    assert "b" not in ids
    assert "d" not in ids or "c" in ids  # d requires c
    assert rec["method"] == "milp"
