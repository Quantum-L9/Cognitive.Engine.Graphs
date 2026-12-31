"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, fact-status, stale-row-guard, match, sync]
owner: engine-team
status: active
--- /L9_META ---

FACT-STATUS and STALE-ROW-GUARD without a graph: what a pack may declare, that both are off unless flag and
declaration are on, and how rows are shaped. The behaviour on Neo4j is in
``tests/integration/test_l9_ops_currentness.py`` and ``test_l9_ops_currentness_isolation.py``.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import replace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from engine.config.schema import DomainSpec
from engine.config.settings import Settings, settings
from engine.gates.compiler import GateCompiler
from engine.handlers import _fact_plan
from engine.sync.generator import SyncGenerator
from engine.utils import fact_status as facts
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

DIRECTION = "capability_providers"
RAW: dict[str, Any] = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml").read_text(encoding="utf-8"))


def _pack(change: Any = None) -> DomainSpec:
    raw = copy.deepcopy(RAW)
    if change is not None:
        change(raw)
    return DomainSpec(**raw)


def _plan(spec: DomainSpec, direction: str = DIRECTION, label: str = "Repository") -> tuple[Any, GateCompiler]:
    compiler = GateCompiler(spec)
    return _fact_plan(spec, compiler, direction, label), compiler


# ── The pack: status outside the score, one meaning everywhere ───────────────


def test_the_pack_carries_currentness_in_no_threshold_and_no_dimension() -> None:
    spec = _pack()
    assert "decision_arbitration" not in RAW
    assert not spec.decision_arbitration.enabled
    assert spec.decision_arbitration.constraints == []
    providers = [d.name for d in spec.scoring.dimensions if DIRECTION in (d.matchdirections or [])]
    assert providers == ["capability_breadth", "observed_dependents"]
    assert all(d.defaultweight > 0 for d in spec.scoring.dimensions)


def test_the_scores_and_the_status_read_the_same_evidence_prefix() -> None:
    spec = _pack()
    assert {entry.evidencerefprefix for entry in spec.factstatus} == {"topology:{observer}/"}
    for name, holder in (("capability_breadth", "candidate"), ("current_statement", "declaring")):
        (dimension,) = [d for d in spec.scoring.dimensions if d.name == name]
        assert f"= 'topology:' + {holder}.packet_id + '/'" in str(dimension.expression)


def test_every_expression_over_observed_edges_skips_a_withdrawn_one() -> None:
    observed = {"PROVIDES", "DEPENDS_ON", "DECLARED_IN"}
    for dimension in _pack().scoring.dimensions:
        for edge_type in observed:
            found = str(dimension.expression)
            assert f"-[:{edge_type}]-" not in found, dimension.name  # an unnamed edge cannot be tested


# ── Off unless both the setting and the declaration are there ────────────────


def test_no_plan_without_the_flag_or_without_the_block(monkeypatch: pytest.MonkeyPatch) -> None:
    spec, silent = _pack(), _pack(lambda raw: raw.pop("factstatus"))
    assert _plan(spec)[0] is None
    monkeypatch.setattr(settings, "match_fact_status_enabled", True)
    assert _plan(silent)[0] is None
    assert _plan(spec, "strategic_frontier", "StrategicNode")[0] is None  # a direction with no declared fact
    plan, _ = _plan(spec)
    assert (plan.edge_type, plan.target_label, plan.observer_edge) == ("PROVIDES", "Capability", None)
    for text in (facts.facts_expression(plan), facts.retired_query(plan)):
        assert "topology" not in text  # every value is a parameter
        assert "$capability_kind" in text
    assert plan.parameters == {"fs_head": "topology:", "fs_tail": "/", "fs_cap": settings.match_fact_status_limit + 1}


def _statement(spec: DomainSpec, name: str) -> str:
    assert spec.sync is not None
    (endpoint,) = [e for e in spec.sync.endpoints if e.path.endswith(f"/{name}")]
    return SyncGenerator(spec).generate_sync_query(endpoint, [])


@pytest.mark.parametrize("strategy", ["UNWINDMERGE", "UNWINDMATCHSET"])
def test_the_stale_guard_is_the_endpoints_own(monkeypatch: pytest.MonkeyPatch, strategy: str) -> None:
    def declare(raw: dict[str, Any], guard: bool) -> None:
        raw["sync"]["endpoints"][0] |= {"batchstrategy": strategy, "staleguard": guard}

    guarded, plain = _pack(lambda raw: declare(raw, True)), _pack(lambda raw: declare(raw, False))
    before = _statement(guarded, "repositories")
    assert before == _statement(plain, "repositories")
    assert "stale_write" not in before
    monkeypatch.setattr(settings, "sync_stale_row_guard_enabled", True)
    assert _statement(plain, "repositories") == before
    after = _statement(guarded, "repositories")
    assert "coalesce(row.node.sync_version < n.sync_version, false) AS stale_write" in after
    assert "AS stale_count" in after
    assert "$provenance_" not in after  # the comparison only: no provenance precedence
    assert _statement(guarded, "strategic-nodes") == _statement(plain, "strategic-nodes")


def test_the_guard_needs_the_declared_projection() -> None:
    with pytest.raises(ValidationError, match="requires sync_declared_projection_enabled"):
        Settings(sync_stale_row_guard_enabled=True, sync_declared_projection_enabled=False)


# ── What a pack may not declare ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda raw: raw["factstatus"][0].update(gate="no_such_gate"), "no traversal gate"),
        (lambda raw: raw["factstatus"].append(dict(raw["factstatus"][0])), "more than one fact"),
        (lambda raw: raw["factstatus"][0].update(observerproperty="absent"), "declares no property"),
        (lambda raw: raw["factstatus"][1]["observeredge"].update(type="PROVIDES"), "undeclared edge"),
        (lambda raw: raw["factstatus"][0].update(evidencerefprefix="topology:"), "one {observer}"),
        (lambda raw: raw["factstatus"][0].update(evidencerefprefix="topology:{observer}"), "one {observer}"),
        (lambda raw: raw["factstatus"][0].update(observerproperty="x) DETACH DELETE n //"), "pattern"),
        (lambda raw: raw["factstatus"][0].update(status="retired"), "Extra inputs"),
        (lambda raw: raw["queryschema"]["fields"].append({"name": "fs_cap", "type": "int"}), "reserves the parameter"),
        (lambda raw: raw["sync"]["endpoints"][2].update(staleguard=True), "staleguard needs a node endpoint"),
        (lambda raw: raw["sync"]["endpoints"][7].update(staleguard=True), "staleguard needs a node endpoint"),
    ],
)
def test_a_declaration_the_engine_cannot_read_back_is_refused(change: Any, reason: str) -> None:
    with pytest.raises(ValidationError, match=reason):
        _pack(change)


# ── Rows ─────────────────────────────────────────────────────────────────────

PLAN = facts.FactPlan("C", "id", "HAS", "T", "key", "", "seen", None, "a:", "/", 5)
TWO_EDGES = replace(PLAN, observer_edge=("FROM", "O", "key"))


def _fact(level: int, name: str, version: int | None = None) -> dict[str, Any]:
    return {"level": level, "id": name, "evidence_ref": f"e:{name}", "version": version, "reason": None, "at": None}


def test_a_cut_never_changes_the_rows_own_status() -> None:
    whole = facts.fact_status([_fact(2, "a"), _fact(1, "b"), _fact(0, "c", 7)], replace(PLAN, limit=3))
    cut = facts.fact_status([_fact(2, "a"), _fact(1, "b"), _fact(0, "c", 7)], replace(PLAN, limit=1))
    assert whole is not None
    assert cut is not None
    assert [f["status"] for f in whole["facts"]] == ["confirmed", "unconfirmed", "retired"]
    assert whole["facts"][2]["withdrawn"]["version"] == 7
    assert (cut["status"], len(cut["facts"]), cut["truncated"]) == ("confirmed", 1, True)
    assert not whole["truncated"]


@pytest.mark.parametrize(("target", "hop"), list(itertools.product((0, 1, 2), repeat=2)))
def test_a_fact_on_two_edges_has_one_status_the_weaker(target: int, hop: int) -> None:
    raw = _fact(target, "t", 5 if target == 0 else None) | {"hop": _fact(hop, "o", 9 if hop == 0 else None)}
    row = facts.fact_status([raw], TWO_EDGES)
    assert row is not None
    worst = ("retired", "unconfirmed", "confirmed")[min(target, hop)]
    assert [(f["type"], f["object"]["id"], f["status"]) for f in row["facts"]] == [
        ("FROM", "o", worst),
        ("HAS", "t", worst),
    ]
    assert row["status"] == worst
    # A retired fact names the observation it rests on, whichever edge that one took first.
    named = {f["withdrawn"]["version"] for f in row["facts"] if "withdrawn" in f}
    assert named == ({9 if hop == 0 else 5} if worst == "retired" else set())


def test_no_row_ever_contradicts_its_own_whole_list() -> None:
    """Contract v1: with ``truncated`` false a row's status is that of its best fact. Readers refuse any other."""
    order = ("confirmed", "unconfirmed", "retired")
    for levels in itertools.product((2, 1, 0), repeat=3):
        raw = [_fact(level, str(n), n) for n, level in enumerate(sorted(levels, reverse=True))]
        row = facts.fact_status(raw, PLAN)
        assert row is not None
        assert not row["truncated"]
        assert row["status"] == min((f["status"] for f in row["facts"]), key=order.index)


@pytest.mark.parametrize("raw", [None, [], "x"])
def test_a_row_whose_facts_were_not_read_says_nothing_and_is_named(raw: Any) -> None:
    rows: list[Any] = [{"candidate": {"id": "a"}, facts.RAW_KEY: raw}]
    added, gaps = facts.attach(rows, [], PLAN)
    assert rows == [{"candidate": {"id": "a"}}]
    assert gaps == ["a"]
    assert added == {"retired_candidates": {"rows": [], "truncated": False}}


def test_a_ranked_row_whose_only_facts_are_withdrawn_is_named_retired_once() -> None:
    """With the readers' exclusion off the gate still admits it: the row says so and is not listed twice."""
    rows: list[Any] = [{"candidate": {"id": "a"}, facts.RAW_KEY: [_fact(0, "x", 3)]}]
    added, gaps = facts.attach(rows, [{"candidate_id": "a", facts.RAW_KEY: [_fact(0, "x", 3)]}], PLAN)
    assert rows[0]["fact_status"]["status"] == "retired"
    assert added["retired_candidates"]["rows"] == []
    assert gaps == []
