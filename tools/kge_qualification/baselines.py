"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, baselines]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification: deterministic link-prediction baselines and the evaluation loop.

Baselines read the train graph only. They are the comparators a KGE arm must
beat before any value is claimed (mathematical_qualification_plan.yaml).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence

from tools.kge_qualification.metrics import RankingReport, ranking_report, realistic_rank
from tools.kge_qualification.splits import RelationDomain, Triple, candidate_tails

Scorer = Callable[[str, str, str], float]
BASELINE_NAMES = ("popularity", "relation_popularity", "common_neighbours", "adamic_adar")


class GraphBaselines:
    """Popularity, relation popularity, common neighbours and Adamic-Adar over train triples."""

    def __init__(self, train: Sequence[Triple]) -> None:
        self.tail_pop: Counter[str] = Counter(t for _, _, t in train)
        self.rel_tail_pop: dict[str, Counter[str]] = defaultdict(Counter)
        self.nbrs: dict[str, set[str]] = defaultdict(set)
        for h, r, t in train:
            self.rel_tail_pop[r][t] += 1
            self.nbrs[h].add(t)
            self.nbrs[t].add(h)

    def scorer(self, name: str) -> Scorer:
        if name not in BASELINE_NAMES:
            msg = f"unknown baseline {name!r}"
            raise ValueError(msg)
        fn: Scorer = getattr(self, name)
        return fn

    def popularity(self, head: str, relation: str, tail: str) -> float:
        return float(self.tail_pop.get(tail, 0))

    def relation_popularity(self, head: str, relation: str, tail: str) -> float:
        return float(self.rel_tail_pop.get(relation, Counter()).get(tail, 0))

    def common_neighbours(self, head: str, relation: str, tail: str) -> float:
        hn = self.nbrs.get(head, set())
        two_hop: set[str] = set().union(*(self.nbrs.get(n, set()) for n in hn)) if hn else set()
        return float(len(self.nbrs.get(tail, set()) & (hn | two_hop)))

    def adamic_adar(self, head: str, relation: str, tail: str) -> float:
        """Sum of 1/log(deg+1) over paths head - n - m with m adjacent to tail."""
        total = 0.0
        for n in self.nbrs.get(head, set()):
            for m in self.nbrs.get(n, set()):
                if tail in self.nbrs.get(m, set()):
                    total += 1.0 / math.log(len(self.nbrs[m]) + 1.0)
        return total


def evaluate_scorer(
    score: Scorer,
    queries: Sequence[Triple],
    entities: Sequence[str],
    *,
    policy: str,
    known: set[Triple],
    entity_type: Mapping[str, str] | None = None,
    domains: Mapping[str, RelationDomain] | None = None,
    ks: Sequence[int] = (1, 3, 10),
) -> RankingReport:
    """Tail-prediction ranks of every query under one candidate policy."""
    ranks = []
    for h, r, t in queries:
        cands = candidate_tails(h, r, t, entities, policy=policy, known=known, entity_type=entity_type, domains=domains)
        scores = {c: float(score(h, r, c)) for c in cands}
        ranks.append(realistic_rank(scores, t))
    return ranking_report(ranks, ks)
