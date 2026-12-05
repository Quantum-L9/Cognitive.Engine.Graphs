"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, knownness, gr-known]
owner: engine-team
status: active
--- /L9_META ---

GR-KNOWN (F-S4-2) on real Neo4j, over the frozen S2 l9-org snapshot. S3 ranks C0 first only because
it is the one candidate with a known effort; C1-C3's readiness and effort are unknown, so their utility
is unknown, not lower. Pack default weights: reach 0.5, readiness 0.25, effort 0.25.

* ``match_knownness_coverage_enabled``: each row reports ``known_weight_fraction`` (C0 0.75, C1-C3 0.5).
* ``match_knownness_abstain_enabled`` with ``match_knownness_max_unknown_weight`` 0.4: a row whose
  unknown weight exceeds 0.4 is not ranked; it keeps its partial score, ``eligible: false``,
  ``rank: null``, ``abstained: "insufficient_evidence"``, after every ranked row, and is not counted in
  ``total_candidates``.
* Both flags off: byte-identical to the S3 reproduction record.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.integration.test_l9_org_s3_evaluation import RECORD, _rows, _run, engine, w

pytestmark = pytest.mark.integration
__all__ = ["engine"]  # the fixture, imported for use here


async def test_coverage_reports_the_known_weight_fraction(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_knownness_coverage_enabled", True)
    evaluation = await _run("base")
    rows = _rows(evaluation, "strategic_unblock")
    assert rows["C0"]["known_weight_fraction"] == pytest.approx(0.75)
    for cid in ("C1", "C2", "C3"):
        assert rows[cid]["known_weight_fraction"] == pytest.approx(0.5), cid
        assert "abstained" not in rows[cid]
    order = [r["candidate"]["intervention_id"] for r in evaluation["strategic_unblock"]["candidates"]]
    assert order[0] == "C0"  # coverage alone changes no order


async def test_abstention_keeps_unknown_utility_out_of_the_ranking(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_knownness_abstain_enabled", True)
    monkeypatch.setattr(settings, "match_knownness_max_unknown_weight", 0.4)
    evaluation = await _run("base")
    result = evaluation["strategic_unblock"]
    rows = result["candidates"]
    assert [r["candidate"]["intervention_id"] for r in rows if r["eligible"]] == ["C0"]
    assert rows[0]["candidate"]["intervention_id"] == "C0"
    assert rows[0]["rank"] == 1
    assert "abstained" not in rows[0]
    abstained = {r["candidate"]["intervention_id"]: r for r in rows[1:]}
    assert set(abstained) == {"C1", "C2", "C3"}
    for cid, row in abstained.items():
        assert row["eligible"] is False, cid
        assert row["rank"] is None, cid
        assert row["abstained"] == "insufficient_evidence", cid
        assert row["score"] is not None, cid  # the partial score is kept
    assert result["total_candidates"] == 1
    assert "known_weight_fraction" not in rows[0]  # coverage flag off: no key


async def test_flags_off_are_byte_identical_to_the_reproduction_record(engine: Any) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction


async def test_an_unknown_weight_equal_to_the_bound_does_not_abstain(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding on #687: with weights 0.7 / 0.3, 1.0 - 0.7 is 0.30000000000000004, not above 0.3."""
    from engine.config.settings import settings
    from engine.handlers import handle_match
    from tests.integration.test_l9_org_s3_evaluation import _materialize

    monkeypatch.setattr(settings, "match_knownness_coverage_enabled", True)
    monkeypatch.setattr(settings, "match_knownness_abstain_enabled", True)
    monkeypatch.setattr(settings, "match_knownness_max_unknown_weight", 0.3)
    await _materialize(w.variant("base"))
    request = {
        "query": {"objective_id": w.OBJECTIVE},
        "match_direction": "strategic_unblock",
        "top_n": 10,
        "weights": {"w_reach": 0.7, "w_readiness": 0.3, "w_effort": 0.0},
    }
    rows = {r["candidate"]["intervention_id"]: r for r in (await handle_match(w.TENANT, request))["candidates"]}
    for cid in ("C1", "C2", "C3"):  # reach known (0.7), readiness unknown (0.3): exactly the bound
        assert rows[cid]["known_weight_fraction"] == pytest.approx(0.7), cid
        assert "abstained" not in rows[cid], cid
        assert rows[cid]["eligible"] is True, cid
