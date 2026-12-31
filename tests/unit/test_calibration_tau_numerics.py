"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, calibration, numerics]
owner: engine-team
status: active
--- /L9_META ---

NUM-N4: Kendall-tau and misranked-pair enumeration equivalence.

The O(n log n) kernels in ``engine/scoring/calibration.py`` must reproduce
the O(n^2) pairwise definitions exactly: tau from integer concordant /
discordant counts, misranked pairs as a prefix of the unlimited enumeration
in abstract order. Reference implementations below are the pre-NUM-N4
scalar loops, kept here as the specification.
"""

from __future__ import annotations

import random

import pytest

from engine.scoring.calibration import (
    ScoreCalibrator,
    _inversion_count,
    _kendall_tau,
    _misranked_pairs,
)

pytestmark = pytest.mark.unit


def _ref_kendall_tau(concrete_ranking: list[str], abstract_pos: dict[str, int]) -> float:
    common = [cid for cid in concrete_ranking if cid in abstract_pos]
    concordant = discordant = 0
    for i in range(len(common)):
        for j in range(i + 1, len(common)):
            if abstract_pos[common[i]] < abstract_pos[common[j]]:
                concordant += 1
            elif abstract_pos[common[i]] > abstract_pos[common[j]]:
                discordant += 1
    total_pairs = concordant + discordant
    return (concordant - discordant) / total_pairs if total_pairs > 0 else 0.0


def _ref_misranked(abstract_ranking: list[str], concrete_ranking: list[str]) -> list[tuple[str, str]]:
    concrete_pos: dict[str, int] = {cid: i for i, cid in enumerate(concrete_ranking)}
    misranked: list[tuple[str, str]] = []
    for i, a in enumerate(abstract_ranking):
        for b in abstract_ranking[i + 1 :]:
            if a in concrete_pos and b in concrete_pos and concrete_pos[a] > concrete_pos[b]:
                misranked.append((a, b))
    return misranked


def _ref_inversions(values: list[int]) -> int:
    return sum(1 for i in range(len(values)) for j in range(i + 1, len(values)) if values[i] > values[j])


@pytest.mark.parametrize(
    "values",
    [
        [],
        [1],
        [1, 2, 3],
        [3, 2, 1],
        [2, 2, 1, 1],  # ties are never inversions
        [5, 1, 5, 1, 3],
    ],
)
def test_inversion_count_matches_pairwise_definition(values: list[int]) -> None:
    assert _inversion_count(values) == _ref_inversions(values)


@pytest.mark.parametrize("seed", range(20))
@pytest.mark.parametrize("n", [0, 1, 2, 5, 17, 64])
def test_kendall_tau_matches_pairwise_definition(seed: int, n: int) -> None:
    rng = random.Random(seed * 1000 + n)
    abstract = [f"c{i}" for i in range(n)]
    abstract_pos = {cid: i for i, cid in enumerate(abstract)}
    # Concrete ranking: a shuffled subset plus foreign ids, as callers allow.
    concrete = [cid for cid in abstract if rng.random() < 0.8]
    rng.shuffle(concrete)
    concrete += [f"x{i}" for i in range(rng.randrange(3))]
    rng.shuffle(concrete)
    assert _kendall_tau(concrete, abstract_pos) == _ref_kendall_tau(concrete, abstract_pos)


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("n", [0, 1, 2, 9, 40])
def test_misranked_pairs_match_and_limit_is_a_prefix(seed: int, n: int) -> None:
    rng = random.Random(seed * 77 + n)
    abstract = [f"c{i}" for i in range(n)]
    concrete = [cid for cid in abstract if rng.random() < 0.85]
    rng.shuffle(concrete)
    expected = _ref_misranked(abstract, concrete)
    assert _misranked_pairs(abstract, concrete) == expected
    for limit in (0, 1, 3, 20):
        got = _misranked_pairs(abstract, concrete, limit=limit)
        assert got == expected[:limit]


def test_forward_simulate_reports_at_most_twenty_misranked() -> None:
    # A fully reversed ranking of 50 elements misranks every pair (1225);
    # the report carries the first 20 in abstract order, as before NUM-N4.
    from engine.config.schema import DomainSpec

    calibrator = ScoreCalibrator.__new__(ScoreCalibrator)
    calibrator.domain_spec = DomainSpec.model_construct(domain=object())
    abstract = [f"c{i}" for i in range(50)]
    report = calibrator.forward_simulate(abstract, list(reversed(abstract)))
    assert report.misranked_pairs == _ref_misranked(abstract, list(reversed(abstract)))[:20]
    assert report.kendall_tau == -1.0


def test_identical_rankings_have_tau_one_and_no_misranked() -> None:
    abstract = [f"c{i}" for i in range(30)]
    abstract_pos = {cid: i for i, cid in enumerate(abstract)}
    assert _kendall_tau(abstract, abstract_pos) == 1.0
    assert _misranked_pairs(abstract, abstract) == []
