"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, handlers, match, joint-selection]
owner: engine-team
status: active
--- /L9_META ---

MATH-BUILD: ``handle_match`` with the optional joint-selection seam.

Flag off (default) the response is byte-identical to main: the stable response
digest below was recorded by running this module's scenario against origin/main
c2093da0 (before the seam existed). Flag on, the match returns a
checker-verified joint selection or, on any failure, the query's own cut with a
logged reason. The fake driver orders by ``score DESC`` and applies ``LIMIT $top_n``
as the match Cypher does. Module-level imports predate the seam so the scenario
replays on the base revision.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.config.settings import settings
from engine.handlers import handle_match, init_dependencies
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit

DOMAIN = "orbital-logistics"
DIRECTION = "window_to_depot"
ROWS: list[dict[str, Any]] = [
    {"candidate": {"depot_id": i}, "score": s}
    for i, s in (("a", 0.90), ("b", 0.80), ("c", 0.70), ("d", 0.50), ("e", 0.40), ("f", 0.30))
]
# sha256 of the canonical JSON of the stable flag-off response for top_n=2,
# recorded on origin/main c2093da0 with this module's ROWS and driver.
MAIN_FLAG_OFF_SHA256 = "b978c8508d23f823ec02e06abe608999b29a928879348bd63c254c99cfb49523"


class Driver:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append({"cypher": cypher, "parameters": dict(parameters)})
        ordered = sorted(ROWS, key=lambda r: -r["score"])[: parameters["top_n"]]
        return [{"candidate": dict(r["candidate"]), "score": r["score"]} for r in ordered]


def _wire() -> Driver:
    driver = Driver()
    loader = MagicMock()
    loader.load_domain.return_value = synthetic_loader().load_domain(DOMAIN)
    loader.list_domains.return_value = [DOMAIN]
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    return driver


async def _match(top_n: int = 2) -> dict[str, Any]:
    return await handle_match(DOMAIN, {"query": {}, "match_direction": DIRECTION, "top_n": top_n})


def _stable(response: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(response)
    out.pop("query_id")
    out.pop("execution_time_ms")
    return out


def _digest(response: dict[str, Any]) -> str:
    blob = json.dumps(_stable(response), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _ids(response: dict[str, Any]) -> list[str]:
    return [c["candidate"]["depot_id"] for c in response["candidates"]]


async def test_flag_off_response_byte_identical_to_main() -> None:
    assert settings.joint_selection_enabled is False  # shipped default
    driver = _wire()
    response = await _match()
    assert _digest(response) == MAIN_FLAG_OFF_SHA256
    assert driver.calls[0]["parameters"]["top_n"] == 2  # no pool expansion


async def test_flag_on_without_scipy_is_the_default_cut(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from engine.scoring import joint_selection as js

    _wire()
    off = _stable(await _match())  # flag off: the reference response

    def absent() -> Any:
        raise ImportError("No module named 'scipy'")

    monkeypatch.setattr(js, "_load_milp", absent)
    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    driver = _wire()
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        on = _stable(await _match())
    assert driver.calls[0]["parameters"]["top_n"] > 2  # the bounded pool was bound
    assert on == off  # the fallback is the query's own cut, response unchanged
    assert "'fallback_reason': 'scipy_absent'" in caplog.text


async def test_flag_on_returns_checker_verified_selection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    if not os.environ.get("CI"):  # under CI (full profile installs the extra) this must run, not skip
        pytest.importorskip("scipy.optimize", reason="optional `solver` extra not installed")
    from engine.scoring import joint_selection as js

    monkeypatch.setattr(settings, "joint_selection_enabled", True)
    _wire()
    with caplog.at_level(logging.INFO, logger="engine.scoring.joint_selection"):
        response = await _match(top_n=3)
    assert _ids(response) == ["a", "b", "c"]  # score-only utility: the joint optimum is the top 3
    assert "'method': 'milp'" in caplog.text
    assert "'fallback_reason': None" in caplog.text
    pool = js.Problem(candidates=[js.Candidate(id=r["candidate"]["depot_id"], utility=r["score"]) for r in ROWS])
    assert js.check(pool, _ids(response))["objective"] == pytest.approx(0.9 + 0.8 + 0.7)
