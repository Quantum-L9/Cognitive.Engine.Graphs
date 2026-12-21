"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, synthetic, closed-loop, benchmark, feedback, evidence-gaps]
owner: engine-team
status: active
--- /L9_META ---

The planted world of the closed-loop proof (campaign closed-loop-intelligence, work package 6).

Everything here is test material on the synthetic ``orbital-logistics`` pack
(ADR-112): an overlay of the loaded pack, a seeded generator of depots whose
true relevance is known, the two ways of spending an enrichment budget, and
the ranking metrics. tests/integration/test_closed_loop_benchmark.py and
tests/integration/test_closed_loop_witness.py drive the real handlers with it.

The planted design. Written before any benchmark run; a later change to it is
recorded in docs/campaigns/closed-loop-intelligence-12-20-26/REPORT.md.

Pack overlay (``planted_spec``). The pack, plus the ``served_orbit_gate``
traversal gate and its ``orbit_class`` request field (so one request sees one
pool of depots), three more declared float properties on ``OrbitalDepot``, the
feedback loop switched on, and its scoring replaced by four
``candidateproperty`` dimensions of equal default weight 0.225 (sum 0.9):

==================  ==================  ===============
dimension           stored property     planted role
==================  ==================  ===============
depot_reliability   reliability         predictive
crew_proficiency    crew_rating         predictive
beacon_brightness   beacon_index        noise
berth_congestion    congestion_index    anti-predictive
==================  ==================  ===============

Equal weights are the pack author's position before any outcome exists: the
spec does not know which dimension matters. A missing property scores 0.0
(``defaultwhennull``), as in the shipped pack.

Generative process (``planted_query``), per depot, from one seeded generator:

* latent quality ``q`` ~ Uniform(0, 1). It alone decides true relevance;
* ``reliability`` = clip(q + e), ``crew_rating`` = clip(q + e),
  ``congestion_index`` = clip(1 - q + e), each ``e`` ~ Normal(0, 0.15)
  independently, clipped to [0, 1];
* ``beacon_index`` ~ Uniform(0, 1), independent of ``q``;
* ``lat`` ~ Uniform(-60, 60) and ``lon`` ~ Uniform(-180, 180): declared on the
  node and read by no gate and no dimension;
* always stored: ``depot_id``, ``accepts_hazmat`` true, ``docking_ports`` 4
  (the pack's gates pass) and the pool's orbit class;
* each of the six fields above is withheld (not stored: missing evidence)
  independently with probability 0.35.

True relevance of a depot is its ``q`` (the gain in NDCG); it counts as
relevant for precision when ``q`` >= 0.6. A depot acted on in a learning match
ends in ``success`` with probability ``q``, else ``failure``.

Protocol constants: a pool is 20 depots, a match asks for ``top_n`` 10, the
metrics are at k = 5, the enrichment budget is 10 fields per evaluation match.
Per seed: 20 learning queries (every served row gets one outcome: 200
outcomes) and 10 evaluation queries; the two sets use different generators
(seed offsets ``LEARNING_SEED_OFFSET`` / ``EVALUATION_SEED_OFFSET``), different
orbit classes and different depots. Outcomes are drawn from a third generator
(``OUTCOME_SEED_OFFSET``) and the control's choices from a fourth
(``CONTROL_SEED_OFFSET``).

The two enrichment policies, at the same budget:

* ``named_fills``: only what the match response named. Every ``evidence_gaps``
  entry of a ranked row with owner ``candidate``, ``researchable`` true and a
  field name, ordered by ``priority_score`` (highest first), then by the row's
  rank, then in the order the row listed them; the first ``budget`` are filled.
* ``random_fills``: the control. Fields drawn uniformly without replacement
  from every withheld field of every depot of the pool (ranked or not, read by
  the match or not). It never reads the response. On each evaluation query it
  spends exactly as many fields as ``named_fills`` spent on that query (which
  is the budget, or fewer when the response named fewer), so the two arms are
  at equal spend query by query.

A fill is a ``sync`` of the planted true value. That sync stands in for
research by the enrichment engine (EIE): the benchmark measures what the
ranking gains when a named field becomes known, not whether research finds it.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

from engine.config.schema import DomainSpec, PropertySpec, ScoringDimensionSpec
from engine.config.settings import settings
from tests.fixtures.orbital_match import DIRECTION, ORBITAL, orbit_gated

DEPOT_LABEL = "OrbitalDepot"

PREDICTIVE = "predictive"
NOISE = "noise"
ANTI_PREDICTIVE = "anti_predictive"


@dataclass(frozen=True)
class PlantedDimension:
    """One scoring dimension of the overlay and what the planted process makes of it."""

    name: str
    field: str
    weightkey: str
    role: str


DIMENSIONS: tuple[PlantedDimension, ...] = (
    PlantedDimension("depot_reliability", "reliability", "w_reliability", PREDICTIVE),
    PlantedDimension("crew_proficiency", "crew_rating", "w_crew", PREDICTIVE),
    PlantedDimension("beacon_brightness", "beacon_index", "w_beacon", NOISE),
    PlantedDimension("berth_congestion", "congestion_index", "w_congestion", ANTI_PREDICTIVE),
)
DEFAULT_WEIGHT = 0.225
SPEC_WEIGHTS: dict[str, float] = {dim.name: DEFAULT_WEIGHT for dim in DIMENSIONS}
# Declared by the pack on the candidate node; no gate and no dimension of the overlay reads them.
UNREAD_FIELDS: tuple[str, ...] = ("lat", "lon")
SCORED_FIELDS: tuple[str, ...] = tuple(dim.field for dim in DIMENSIONS)
WITHHOLDABLE_FIELDS: tuple[str, ...] = (*SCORED_FIELDS, *UNREAD_FIELDS)
_ADDED_PROPERTIES: tuple[str, ...] = ("crew_rating", "beacon_index", "congestion_index")

POOL_SIZE = 20
TOP_N = 10
K = 5
BUDGET = 10
WITHHOLD_PROBABILITY = 0.35
SIGNAL_NOISE_SD = 0.15
RELEVANT_QUALITY = 0.6
LEARNING_QUERIES = 20
EVALUATION_QUERIES = 10
LEARNING_SEED_OFFSET = 10_000
EVALUATION_SEED_OFFSET = 20_000
CONTROL_SEED_OFFSET = 30_000
OUTCOME_SEED_OFFSET = 40_000

# The campaign's qualification flag set (isolated test services only). The two
# that must stay off everywhere are listed so a test asserts them, not assumes them.
QUALIFICATION_FLAGS: dict[str, bool] = {
    "feedback_enabled": True,
    "signal_weight_dimension_scores_enabled": True,
    "signal_weight_value_lift_enabled": True,
    "outcome_idempotency_enabled": True,
    "learned_weight_change_record_enabled": True,
    "match_evaluation_coordinates_enabled": True,
    "outcome_evaluation_binding_enabled": True,
    "packet_store_enabled": True,
    "outcome_persistence_enabled": True,
    "outcome_fingerprint_from_recorded_match_enabled": True,
    "match_evidence_gap_fields_enabled": True,
    "match_consumer_contract_enabled": True,
    "learned_weight_admission_enabled": True,
    "learned_weight_auto_apply_enabled": False,
    "feedback_boost_propagation_enabled": False,
}
# The same set for a run that has Neo4j and no PostgreSQL: nothing is read from the PacketStore.
GRAPH_ONLY_FLAGS: dict[str, bool] = {
    **QUALIFICATION_FLAGS,
    "packet_store_enabled": False,
    "outcome_persistence_enabled": False,
    "outcome_fingerprint_from_recorded_match_enabled": False,
}
NEVER_ON: tuple[str, ...] = ("learned_weight_auto_apply_enabled", "feedback_boost_propagation_enabled")


@contextmanager
def flags(values: Mapping[str, Any]) -> Iterator[None]:
    """Set ``values`` on the real settings object for the block, and put the old values back after it."""
    with ExitStack() as stack:
        for name, value in values.items():
            stack.enter_context(patch.object(settings, name, value))
        yield


def planted_spec(spec: DomainSpec, *, min_outcomes: int) -> DomainSpec:
    """The overlay described in the module docstring, validated again as a whole pack.

    ``min_outcomes`` is the pack's ``min_outcomes_for_recalculation``: the
    outcome handler's own loop recalculates once that many outcomes are new.
    """
    gated = orbit_gated(spec)
    nodes = [
        node.model_copy(
            update={"properties": [*node.properties, *(PropertySpec(name=n, type="float") for n in _ADDED_PROPERTIES)]}
        )
        if node.label == DEPOT_LABEL
        else node
        for node in gated.ontology.nodes
    ]
    dimensions = [
        ScoringDimensionSpec(
            name=dim.name,
            source="candidateproperty",
            candidateprop=dim.field,
            computation="candidateproperty",
            weightkey=dim.weightkey,
            defaultweight=DEFAULT_WEIGHT,
        )
        for dim in DIMENSIONS
    ]
    loop = gated.feedbackloop
    signal_weights = loop.signal_weights.model_copy(
        update={"enabled": True, "min_outcomes_for_recalculation": min_outcomes}
    )
    overlay = gated.model_copy(
        update={
            "ontology": gated.ontology.model_copy(update={"nodes": nodes}),
            "scoring": gated.scoring.model_copy(update={"dimensions": dimensions}),
            "feedbackloop": loop.model_copy(update={"enabled": True, "signal_weights": signal_weights}),
        }
    )
    # model_copy validates nothing: read the overlay back through the model, so it is a pack the loader would admit.
    return DomainSpec.model_validate(overlay.model_dump(by_alias=True))


def learning_spec(spec: DomainSpec, *, min_outcomes: int) -> DomainSpec:
    """The pack as shipped with the feedback loop on and ``min_outcomes_for_recalculation`` set."""
    loop = spec.feedbackloop
    signal_weights = loop.signal_weights.model_copy(
        update={"enabled": True, "min_outcomes_for_recalculation": min_outcomes}
    )
    return spec.model_copy(
        update={"feedbackloop": loop.model_copy(update={"enabled": True, "signal_weights": signal_weights})}
    )


class RevisionLoader:
    """The real loader's admitted revision, serving ``spec`` in place of the pack it was admitted from."""

    def __init__(self, loader: Any, spec: DomainSpec) -> None:
        self._loader = loader
        self._spec = spec

    def load_domain(self, tenant: str) -> DomainSpec:
        return self._spec

    def load_domain_revision(self, tenant: str) -> tuple[DomainSpec, Any]:
        _, revision = self._loader.load_domain_revision(tenant)
        return self._spec, revision


@dataclass(frozen=True)
class PlantedDepot:
    """One depot: its latent quality, the true value of every withholdable field, and which are withheld."""

    depot_id: str
    orbit: str
    quality: float
    truth: Mapping[str, float]
    withheld: frozenset[str]

    def row(self) -> dict[str, Any]:
        """The sync row of the depot as first stored: withheld fields are absent."""
        stored = {name: value for name, value in self.truth.items() if name not in self.withheld}
        return {
            "depot_id": self.depot_id,
            "accepts_hazmat": True,
            "docking_ports": 4,
            "served_orbits": [self.orbit],
            **stored,
        }


@dataclass(frozen=True)
class PlantedQuery:
    """One request and the pool of depots it can see (they serve its orbit class and no other)."""

    orbit: str
    depots: tuple[PlantedDepot, ...]

    def request(self, top_n: int = TOP_N) -> dict[str, Any]:
        return {"query": {"min_ports": 1, "orbit_class": self.orbit}, "match_direction": DIRECTION, "top_n": top_n}

    def depot(self, depot_id: str) -> PlantedDepot:
        return next(d for d in self.depots if d.depot_id == depot_id)

    def copy(self, tag: str) -> PlantedQuery:
        """The same planted pool under other ids: one copy per arm, so no arm sees another arm's fills."""
        orbit = f"{self.orbit}{tag}"
        depots = tuple(PlantedDepot(f"{d.depot_id}-{tag}", orbit, d.quality, d.truth, d.withheld) for d in self.depots)
        return PlantedQuery(orbit, depots)


def _clip(value: float) -> float:
    return min(1.0, max(0.0, value))


def planted_depot(rng: random.Random, depot_id: str, orbit: str) -> PlantedDepot:
    """One draw of the generative process. The order of the draws is part of the design: do not reorder."""
    quality = rng.random()
    truth = {
        "reliability": _clip(quality + rng.gauss(0.0, SIGNAL_NOISE_SD)),
        "crew_rating": _clip(quality + rng.gauss(0.0, SIGNAL_NOISE_SD)),
        "beacon_index": rng.random(),
        "congestion_index": _clip(1.0 - quality + rng.gauss(0.0, SIGNAL_NOISE_SD)),
        "lat": rng.uniform(-60.0, 60.0),
        "lon": rng.uniform(-180.0, 180.0),
    }
    withheld = frozenset(name for name in WITHHOLDABLE_FIELDS if rng.random() < WITHHOLD_PROBABILITY)
    return PlantedDepot(depot_id, orbit, quality, truth, withheld)


def planted_query(rng: random.Random, orbit: str, *, size: int = POOL_SIZE) -> PlantedQuery:
    """A pool of ``size`` depots serving ``orbit``; depot ids are ``<orbit>-d<n>``."""
    return PlantedQuery(orbit, tuple(planted_depot(rng, f"{orbit}-d{n}", orbit) for n in range(size)))


def planted_queries(seed: int, prefix: str, count: int) -> tuple[PlantedQuery, ...]:
    """``count`` queries from one generator seeded with ``seed``; orbit classes are ``<prefix><n>``."""
    rng = random.Random(seed)
    return tuple(planted_query(rng, f"{prefix}{n}") for n in range(count))


def planted_outcome(rng: random.Random, depot: PlantedDepot) -> str:
    """The outcome of acting on ``depot``: success with probability equal to its quality."""
    return "success" if rng.random() < depot.quality else "failure"


@dataclass(frozen=True)
class Fill:
    """One field of one depot to make known."""

    depot_id: str
    field: str


def ranked_rows(response: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The rows the match ranked, in served order."""
    return [row for row in response["candidates"] if isinstance(row, dict) and row.get("rank") is not None]


def named_fills(response: Mapping[str, Any], budget: int = BUDGET) -> list[Fill]:
    """At most ``budget`` fields, taken only from the ``evidence_gaps`` the match response named."""
    named: list[tuple[float, int, int, Fill]] = []
    for row in ranked_rows(response):
        for position, gap in enumerate(row.get("evidence_gaps") or []):
            if gap.get("owner") != "candidate" or gap.get("researchable") is not True or not gap.get("field"):
                continue
            fill = Fill(row["candidate"]["depot_id"], gap["field"])
            named.append((-float(gap["priority_score"]), int(row["rank"]), position, fill))
    return [fill for *_, fill in sorted(named, key=lambda entry: entry[:3])[:budget]]


def random_fills(query: PlantedQuery, rng: random.Random, budget: int = BUDGET) -> list[Fill]:
    """At most ``budget`` withheld fields of the pool, uniformly at random; the response is never read."""
    missing = [Fill(depot.depot_id, name) for depot in query.depots for name in sorted(depot.withheld)]
    return rng.sample(missing, min(budget, len(missing)))


def fill_rows(query: PlantedQuery, fills: Sequence[Fill]) -> list[dict[str, Any]]:
    """Partial sync rows carrying the planted true value of each fill, one row per depot."""
    rows: dict[str, dict[str, Any]] = {}
    for fill in fills:
        depot = query.depot(fill.depot_id)
        if fill.field not in depot.withheld:
            msg = f"{fill.depot_id}.{fill.field} was never withheld: not a missing field"
            raise ValueError(msg)
        rows.setdefault(fill.depot_id, {"depot_id": fill.depot_id})[fill.field] = depot.truth[fill.field]
    return list(rows.values())


def dcg(gains: Sequence[float]) -> float:
    """Discounted cumulative gain with linear gains and a log2 discount."""
    return sum(gain / math.log2(position + 2) for position, gain in enumerate(gains))


def ndcg_at_k(ranked_gains: Sequence[float], pool_gains: Sequence[float], k: int = K) -> float:
    """DCG of the first ``k`` ranked gains over the DCG of the ``k`` largest gains of the whole pool."""
    ideal = dcg(sorted(pool_gains, reverse=True)[:k])
    return dcg(list(ranked_gains)[:k]) / ideal if ideal > 0 else 0.0


def precision_at_k(ranked_gains: Sequence[float], k: int = K, threshold: float = RELEVANT_QUALITY) -> float:
    """The share of the first ``k`` positions holding a relevant depot (an unfilled position holds none)."""
    return sum(1 for gain in list(ranked_gains)[:k] if gain >= threshold) / k


def evaluate(response: Mapping[str, Any], query: PlantedQuery, k: int = K) -> dict[str, float]:
    """NDCG@k and precision@k against the planted quality, and the engine's own knownness figure.

    ``known_weight_fraction`` is read off the response rows (it needs
    ``match_knownness_coverage_enabled``) and averaged over the first ``k``
    ranked rows; nothing here recomputes it.
    """
    top = ranked_rows(response)[:k]
    gains = [query.depot(row["candidate"]["depot_id"]).quality for row in top]
    known = [float(row["known_weight_fraction"]) for row in top]
    return {
        "ndcg": ndcg_at_k(gains, [depot.quality for depot in query.depots], k),
        "precision": precision_at_k(gains, k),
        "known_weight_fraction": sum(known) / len(known) if known else 0.0,
    }


async def sync(entity_type: str, rows: Sequence[Mapping[str, Any]], *, chunk: int = 250) -> int:
    """Write ``rows`` through the real ``sync`` handler; returns how many it reported synced."""
    from engine.handlers import handle_sync

    synced = 0
    for start in range(0, len(rows), chunk):
        batch = [dict(row) for row in rows[start : start + chunk]]
        result = await handle_sync(ORBITAL, {"entity_type": entity_type, "batch": batch})
        assert result["status"] == "success", result
        synced += int(result["synced_count"])
    return synced


async def sync_queries(queries: Sequence[PlantedQuery]) -> None:
    """Store every pool: the orbit classes first (a taxonomy edge links only to a class that exists)."""
    await sync("orbit-classes", [{"class_code": query.orbit} for query in queries])
    depots = [depot.row() for query in queries for depot in query.depots]
    assert await sync("orbital-depots", depots) == len(depots)


async def match(query: PlantedQuery, top_n: int = TOP_N) -> dict[str, Any]:
    """One real match for the query's orbit class."""
    from engine.handlers import handle_match

    return await handle_match(ORBITAL, query.request(top_n))
