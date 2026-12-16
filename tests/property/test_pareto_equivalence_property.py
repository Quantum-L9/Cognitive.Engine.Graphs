"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, property, pareto]
owner: engine-team
status: active
--- /L9_META ---

Property: the Pareto front and front ranks agree with the pairwise definition
built from the repository's own scalar ``_dominates``.

``_dominates`` is the canonical dominance rule (non-finite loses to finite, two
non-finite values tie, ``minimize`` compares negated values). The front is
every candidate no other candidate dominates; rank ``r`` is the front of what
remains once ranks below ``r`` are removed. The batched weight-vector NDCG
is bit-identical to the scalar ``_evaluate_weight_vector``.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.scoring.pareto import ParetoCandidate, _dominates, compute_pareto_front, non_dominated_ranks

pytestmark = pytest.mark.unit

_VALUE = st.one_of(
    st.sampled_from([0.0, 0.5, 1.0]),
    st.floats(min_value=-2.0, max_value=2.0, allow_nan=False),
    st.sampled_from([math.nan, math.inf, -math.inf, None]),
)
_DIMS = st.integers(min_value=1, max_value=4).map(lambda k: [f"d{i}" for i in range(k)])


@st.composite
def _problem(draw: Any, *, allow_missing: bool) -> tuple[list[dict[str, Any]], list[str], dict[str, str] | None]:
    dims = draw(_DIMS)
    n = draw(st.integers(min_value=0, max_value=25))
    rows = []
    for _ in range(n):
        row = {}
        for d in dims:
            if allow_missing and draw(st.booleans()) and draw(st.booleans()):
                continue
            row[d] = draw(_VALUE)
        rows.append(row)
    directions = draw(
        st.one_of(st.none(), st.fixed_dictionaries({d: st.sampled_from(["minimize", "maximize"]) for d in dims}))
    )
    return rows, dims, directions


def _reference_ranks(rows: list[dict[str, Any]], dims: list[str], directions: dict[str, str] | None) -> list[int]:
    ranks = [-1] * len(rows)
    remaining = set(range(len(rows)))
    rank = 0
    while remaining:
        front = {
            i for i in remaining if not any(_dominates(rows[j], rows[i], dims, directions) for j in remaining if j != i)
        }
        for i in front:
            ranks[i] = rank
        remaining -= front
        rank += 1
    return ranks


@settings(max_examples=150, deadline=None)
@given(_problem(allow_missing=True))
def test_front_is_the_set_nothing_dominates(problem: Any) -> None:
    rows, dims, directions = problem
    cands = [ParetoCandidate(f"c{i}", dict(r)) for i, r in enumerate(rows)]
    front = compute_pareto_front(cands, directions, dimension_names=dims)
    expected = [
        f"c{i}"
        for i in range(len(rows))
        if not any(_dominates(rows[j], rows[i], dims, directions) for j in range(len(rows)) if j != i)
    ]
    assert [c.candidate_id for c in front.non_dominated] == expected
    assert [c.candidate_id for c in front.dominated] == [
        c.candidate_id for c in cands if c.candidate_id not in expected
    ]
    assert [c.is_dominated for c in cands] == [c.candidate_id not in expected for c in cands]


@settings(max_examples=150, deadline=None)
@given(_problem(allow_missing=False))
def test_ranks_peel_successive_fronts(problem: Any) -> None:
    rows, dims, directions = problem
    assert non_dominated_ranks(rows, dims, directions) == _reference_ranks(rows, dims, directions)


@st.composite
def _weight_problem(draw: Any) -> tuple[list[str], list[dict[str, Any]], dict[str, str] | None, Any]:
    import numpy as np

    dims = draw(_DIMS)
    keys = st.sampled_from([*dims, "extra"])
    score = st.one_of(_VALUE, st.floats(min_value=-1e6, max_value=1e6, allow_nan=False), st.just("n/a"))
    history = draw(
        st.lists(
            st.fixed_dictionaries(
                {"dimension_scores": st.dictionaries(keys, score, max_size=len(dims) + 1)},
                optional={"was_selected": st.booleans()},
            ),
            min_size=1,
            max_size=40,
        )
    )
    directions = draw(
        st.one_of(st.none(), st.fixed_dictionaries({d: st.sampled_from(["minimize", "maximize"]) for d in dims}))
    )
    seed = draw(st.integers(min_value=0, max_value=2**32 - 1))
    samples = np.random.default_rng(seed).dirichlet(np.ones(len(dims)), size=draw(st.integers(1, 30)))
    return dims, history, directions, samples


@settings(max_examples=150, deadline=None)
@given(_weight_problem())
def test_batch_ndcg_equals_scalar_evaluation(problem: Any) -> None:
    """NUM-N3: the batched NDCG is bit-identical to ``_evaluate_weight_vector``."""
    from engine.scoring.pareto import _batch_ndcg, _evaluate_weight_vector

    dims, history, directions, samples = problem
    batched = _batch_ndcg(samples, dims, history, directions)
    scalar = [
        _evaluate_weight_vector({d: float(row[i]) for i, d in enumerate(dims)}, history, 0.1, directions)[0]
        for row in samples
    ]
    assert batched == scalar
