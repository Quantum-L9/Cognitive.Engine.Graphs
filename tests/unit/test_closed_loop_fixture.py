"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, fixtures, closed-loop, benchmark]
owner: engine-team
status: active
--- /L9_META ---

Unit — the planted world of the closed-loop proof does what its design says.

The benchmark's conclusions rest on tests/fixtures/closed_loop.py: the
generator, the two enrichment policies and the metrics. These tests pin them
without a graph, so a change to any of them is a visible change to the design.
"""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

from engine.config.settings import settings
from tests.fixtures import closed_loop as cl
from tests.fixtures.domain_contracts import synthetic_loader

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def pack() -> Any:
    return synthetic_loader().load_domain(cl.ORBITAL)


def _gap(field: str | None, priority: float, **overrides: Any) -> dict[str, Any]:
    return {"field": field, "owner": "candidate", "researchable": True, "priority_score": priority, **overrides}


def _served(depot_id: str, rank: int | None, gaps: list[dict[str, Any]], known: float = 1.0) -> dict[str, Any]:
    return {"candidate": {"depot_id": depot_id}, "rank": rank, "evidence_gaps": gaps, "known_weight_fraction": known}


def test_the_generator_is_a_function_of_its_seed() -> None:
    first = cl.planted_queries(7, "q", 3)
    again = cl.planted_queries(7, "q", 3)
    other = cl.planted_queries(8, "q", 3)

    assert first == again
    assert [d.quality for q in first for d in q.depots] != [d.quality for q in other for d in q.depots]
    assert [q.orbit for q in first] == ["q0", "q1", "q2"]
    assert all(len(q.depots) == cl.POOL_SIZE for q in first)
    assert len({d.depot_id for q in first for d in q.depots}) == 3 * cl.POOL_SIZE


def test_a_planted_depot_follows_the_generative_process() -> None:
    depots = [d for q in cl.planted_queries(11, "q", 100) for d in q.depots]

    for depot in depots:
        assert 0.0 <= depot.quality <= 1.0
        assert set(depot.truth) == set(cl.WITHHOLDABLE_FIELDS)
        assert all(0.0 <= depot.truth[name] <= 1.0 for name in cl.SCORED_FIELDS)
        assert depot.withheld <= set(cl.WITHHOLDABLE_FIELDS)
        row = depot.row()
        # Gate operands, the id and the orbit are always stored; a withheld field never is.
        assert (row["depot_id"], row["accepts_hazmat"], row["docking_ports"]) == (depot.depot_id, True, 4)
        assert row["served_orbits"] == [depot.orbit]
        assert set(row) & set(cl.WITHHOLDABLE_FIELDS) == set(cl.WITHHOLDABLE_FIELDS) - depot.withheld
    # 2000 depots: the planted correlations and the withholding rate are what the design states.
    qualities = [d.quality for d in depots]

    def correlation(name: str) -> float:
        values = [d.truth[name] for d in depots]
        mean_q, mean_v = sum(qualities) / len(depots), sum(values) / len(depots)
        covariance = sum((q - mean_q) * (v - mean_v) for q, v in zip(qualities, values, strict=True))
        spread = math.sqrt(sum((q - mean_q) ** 2 for q in qualities) * sum((v - mean_v) ** 2 for v in values))
        return covariance / spread

    assert correlation("reliability") > 0.8
    assert correlation("crew_rating") > 0.8
    assert correlation("congestion_index") < -0.8
    assert abs(correlation("beacon_index")) < 0.1
    withheld = sum(len(d.withheld) for d in depots) / (len(depots) * len(cl.WITHHOLDABLE_FIELDS))
    assert withheld == pytest.approx(cl.WITHHOLD_PROBABILITY, abs=0.02)


def test_an_arm_copy_is_the_same_pool_under_other_ids() -> None:
    (query,) = cl.planted_queries(3, "ev", 1)
    copy = query.copy("a2")

    assert copy.orbit == "ev0a2"
    assert [(d.quality, d.truth, d.withheld) for d in copy.depots] == [
        (d.quality, d.truth, d.withheld) for d in query.depots
    ]
    assert not {d.depot_id for d in copy.depots} & {d.depot_id for d in query.depots}
    assert all(d.orbit == copy.orbit for d in copy.depots)
    assert copy.request()["query"] == {"min_ports": 1, "orbit_class": "ev0a2"}
    assert copy.request()["top_n"] == cl.TOP_N


def test_the_planted_outcome_follows_quality() -> None:
    sure = cl.PlantedDepot("d", "o", 1.0, {}, frozenset())
    never = cl.PlantedDepot("d", "o", 0.0, {}, frozenset())
    rng = random.Random(5)

    assert {cl.planted_outcome(rng, sure) for _ in range(50)} == {"success"}
    assert {cl.planted_outcome(rng, never) for _ in range(50)} == {"failure"}


def test_named_fills_take_only_what_the_response_named_in_priority_then_rank_order() -> None:
    response = {
        "candidates": [
            _served("top", 1, [_gap("crew_rating", 21.25), _gap("beacon_index", 21.25)]),
            _served(
                "second",
                2,
                [
                    _gap("reliability", 40.0),
                    _gap(None, 30.0),  # a source that is no stored field
                    _gap("congestion_index", 25.0, researchable=False),
                    _gap("min_ports", 1010.0, owner="query"),
                ],
            ),
            _served("excluded", None, [_gap("reliability", 1010.0)]),  # reported, never ranked
        ]
    }

    assert cl.named_fills(response, 10) == [
        cl.Fill("second", "reliability"),
        cl.Fill("top", "crew_rating"),
        cl.Fill("top", "beacon_index"),
    ]
    assert cl.named_fills(response, 2) == [cl.Fill("second", "reliability"), cl.Fill("top", "crew_rating")]
    assert cl.named_fills({"candidates": []}, 10) == []


def test_random_fills_draw_from_every_withheld_field_and_never_more_than_the_budget() -> None:
    (query,) = cl.planted_queries(13, "q", 1)
    missing = {(d.depot_id, name) for d in query.depots for name in d.withheld}

    drawn = cl.random_fills(query, random.Random(1), 10)

    assert len(drawn) == len(set(drawn)) == 10
    assert {(fill.depot_id, fill.field) for fill in drawn} <= missing
    assert cl.random_fills(query, random.Random(1), 10) == drawn
    assert cl.random_fills(query, random.Random(2), 10) != drawn
    everything = cl.random_fills(query, random.Random(1), 10_000)
    assert {(fill.depot_id, fill.field) for fill in everything} == missing
    # Over many draws the control reaches the unread fields too: it is not told what the match reads.
    assert {fill.field for fill in everything} & set(cl.UNREAD_FIELDS)
    assert cl.random_fills(query, random.Random(1), 0) == []


def test_fill_rows_carry_the_planted_truth_one_row_per_depot() -> None:
    truth = {
        "reliability": 0.7,
        "crew_rating": 0.6,
        "beacon_index": 0.5,
        "congestion_index": 0.4,
        "lat": 1.0,
        "lon": 2.0,
    }
    depot = cl.PlantedDepot("d1", "o", 0.7, truth, frozenset({"reliability", "lat"}))
    query = cl.PlantedQuery("o", (depot,))

    rows = cl.fill_rows(query, [cl.Fill("d1", "reliability"), cl.Fill("d1", "lat")])

    assert rows == [{"depot_id": "d1", "reliability": 0.7, "lat": 1.0}]
    assert cl.fill_rows(query, []) == []
    with pytest.raises(ValueError, match="was never withheld"):
        cl.fill_rows(query, [cl.Fill("d1", "crew_rating")])


def test_the_ranking_metrics() -> None:
    assert cl.dcg([1.0, 1.0, 1.0]) == pytest.approx(1.0 + 1.0 / math.log2(3) + 0.5)
    assert cl.dcg([]) == 0.0
    pool = [0.9, 0.8, 0.1, 0.5]
    assert cl.ndcg_at_k([0.9, 0.8], pool, 2) == pytest.approx(1.0)
    assert cl.ndcg_at_k([0.8, 0.9], pool, 2) < 1.0
    assert cl.ndcg_at_k([0.1, 0.5], pool, 2) < cl.ndcg_at_k([0.5, 0.1], pool, 2)
    # Fewer rows than k: the missing positions gain nothing.
    assert cl.ndcg_at_k([0.9], pool, 2) == pytest.approx(0.9 / (0.9 + 0.8 / math.log2(3)))
    assert cl.ndcg_at_k([], [0.0, 0.0], 2) == 0.0
    assert cl.precision_at_k([0.9, 0.6, 0.59, 0.1], 4) == pytest.approx(0.5)
    assert cl.precision_at_k([0.9], 5) == pytest.approx(0.2)


def test_evaluate_reads_the_ranked_rows_and_the_engines_knownness() -> None:
    depots = tuple(cl.PlantedDepot(f"d{i}", "o", quality, {}, frozenset()) for i, quality in enumerate([0.9, 0.2, 0.7]))
    query = cl.PlantedQuery("o", depots)
    response = {
        "candidates": [
            _served("d1", 1, [], known=0.5),
            _served("d0", 2, [], known=1.0),
            _served("d2", None, [], known=0.0),  # not ranked: counts for nothing
        ]
    }

    metrics = cl.evaluate(response, query, k=2)

    assert metrics["ndcg"] == pytest.approx(cl.dcg([0.2, 0.9]) / cl.dcg([0.9, 0.7]))
    assert metrics["precision"] == pytest.approx(0.5)
    assert metrics["known_weight_fraction"] == pytest.approx(0.75)


def test_the_overlay_is_a_valid_pack_with_four_equal_dimensions(pack: Any) -> None:
    overlay = cl.planted_spec(pack, min_outcomes=200)

    assert [(d.name, d.candidateprop, d.defaultweight) for d in overlay.scoring.dimensions] == [
        (dim.name, dim.field, cl.DEFAULT_WEIGHT) for dim in cl.DIMENSIONS
    ]
    assert sum(d.defaultweight for d in overlay.scoring.dimensions) == pytest.approx(0.9)
    assert {d.role for d in cl.DIMENSIONS} == {cl.PREDICTIVE, cl.NOISE, cl.ANTI_PREDICTIVE}
    declared = {p.name for node in overlay.ontology.nodes if node.label == cl.DEPOT_LABEL for p in node.properties}
    assert set(cl.WITHHOLDABLE_FIELDS) <= declared
    assert "served_orbit_gate" in {gate.name for gate in overlay.gates}
    assert "orbit_class" in {f.name for f in overlay.queryschema.fields}
    loop = overlay.feedbackloop
    assert (loop.enabled, loop.signal_weights.enabled, loop.signal_weights.min_outcomes_for_recalculation) == (
        True,
        True,
        200,
    )
    assert overlay.domain.id == pack.domain.id
    # The loaded pack is untouched.
    assert [d.name for d in pack.scoring.dimensions] == ["depot_reliability", "port_capacity"]
    assert pack.feedbackloop.enabled is False


def test_the_learning_spec_only_switches_the_loop_on(pack: Any) -> None:
    learning = cl.learning_spec(pack, min_outcomes=24)

    assert learning.scoring == pack.scoring
    assert learning.gates == pack.gates
    assert learning.feedbackloop.enabled is True
    assert learning.feedbackloop.signal_weights.enabled is True
    assert learning.feedbackloop.signal_weights.min_outcomes_for_recalculation == 24
    assert learning.feedbackloop.outcome_node_label == pack.feedbackloop.outcome_node_label


def test_the_flag_sets_keep_the_two_forbidden_switches_off() -> None:
    for name in cl.NEVER_ON:
        assert cl.QUALIFICATION_FLAGS[name] is False
        assert cl.GRAPH_ONLY_FLAGS[name] is False
    assert all(hasattr(settings, name) for name in cl.QUALIFICATION_FLAGS)
    differing = {name for name in cl.QUALIFICATION_FLAGS if cl.GRAPH_ONLY_FLAGS[name] != cl.QUALIFICATION_FLAGS[name]}
    assert differing == {
        "packet_store_enabled",
        "outcome_persistence_enabled",
        "outcome_fingerprint_from_recorded_match_enabled",
    }


def test_flags_are_set_on_the_real_settings_object_and_put_back() -> None:
    before = {name: getattr(settings, name) for name in cl.QUALIFICATION_FLAGS}
    identity = id(settings)

    with cl.flags(cl.QUALIFICATION_FLAGS):
        from engine.config.settings import settings as inside

        assert id(inside) == identity
        assert {name: getattr(inside, name) for name in cl.QUALIFICATION_FLAGS} == cl.QUALIFICATION_FLAGS

    assert {name: getattr(settings, name) for name in cl.QUALIFICATION_FLAGS} == before

    with pytest.raises(RuntimeError, match="boom"), cl.flags({"feedback_enabled": not before["feedback_enabled"]}):
        raise RuntimeError("boom")
    assert settings.feedback_enabled is before["feedback_enabled"]
