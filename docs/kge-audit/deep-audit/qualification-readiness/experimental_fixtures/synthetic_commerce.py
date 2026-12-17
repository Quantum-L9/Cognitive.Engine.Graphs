"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
--- /L9_META ---

Deterministic synthetic temporal commerce graph (scratch fixture, no tenant data).

Purpose: exercise the KGE qualification harness end to end before authorized
Odoo history exists. It is NOT evidence of commercial value: every structure is
planted, so a model that recovers it demonstrates only that the harness can tell
a learner from a baseline.

Planted structure
  Customer(segment s in 0..S-1)   --buys-->        Product(category c)
      P(buy c | s) = affinity[s, c]  (segment-specific, not popularity-aligned)
  Product(category c)             --supplied_by--> Supplier(pool of c)
  Product                         --made_of-->     Material(family of c)
  Popularity skew: a few products in each category are globally popular, so the
  popularity baseline is strong but segment-blind.
  Time: events on ordinal days 0..T; affinities stable, so later buys are
  predictable from earlier ones. Late-arriving customers form a cold-start slice.
  ICP: per segment, "converted" accounts = those whose later buys exceed a
  threshold; a few outlier accounts are converted but buy off-segment.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass

import numpy as np

sys.path.insert(0, __file__.rsplit("/experimental_fixtures/", 1)[0] + "/acceptance_witnesses")
from qual_lib import RelationDomain, TimedTriple, canonical_digest  # noqa: E402

FIXTURE_VERSION = "synthetic-commerce/1"


@dataclass(frozen=True)
class CommerceFixture:
    version: str
    seed: int
    events: tuple[TimedTriple, ...]
    entity_type: dict[str, str]
    segment: dict[str, int]
    late_customers: tuple[str, ...]
    converted: tuple[str, ...]
    outliers: tuple[str, ...]
    domains: dict[str, RelationDomain]
    train_cutoff: int
    valid_cutoff: int
    digest: str


def build(
    seed: int = 20261217,
    n_segments: int = 3,
    customers_per_segment: int = 20,
    products_per_category: int = 15,
    suppliers_per_category: int = 4,
    horizon: int = 365,
    buys_per_customer: int = 10,
) -> CommerceFixture:
    rng = np.random.default_rng(seed)
    s_count = c_count = n_segments
    affinity = np.full((s_count, c_count), 0.1)
    np.fill_diagonal(affinity, 0.8)
    affinity = affinity / affinity.sum(axis=1, keepdims=True)

    entity_type: dict[str, str] = {}
    segment: dict[str, int] = {}
    products: dict[int, list[str]] = {}
    for c in range(c_count):
        products[c] = [f"P{c}_{i:02d}" for i in range(products_per_category)]
        for p in products[c]:
            entity_type[p] = "Product"
    suppliers = {c: [f"S{c}_{i}" for i in range(suppliers_per_category)] for c in range(c_count)}
    materials = {c: f"M{c}" for c in range(c_count)}
    for c in range(c_count):
        for s in suppliers[c]:
            entity_type[s] = "Supplier"
        entity_type[materials[c]] = "Material"

    # popularity skew inside a category (Zipf-like), segment-blind
    pop = 1.0 / np.arange(1, products_per_category + 1) ** 1.1
    pop = pop / pop.sum()

    events: list[TimedTriple] = []
    for c in range(c_count):
        for p in products[c]:
            for s in rng.choice(suppliers[c], size=2, replace=False):
                events.append(TimedTriple(p, "supplied_by", str(s), int(rng.integers(0, 60))))
            events.append(TimedTriple(p, "made_of", materials[c], int(rng.integers(0, 60))))

    customers: list[str] = []
    late: list[str] = []
    converted: list[str] = []
    outliers: list[str] = []
    for s in range(s_count):
        for i in range(customers_per_segment):
            cid = f"C{s}_{i:02d}"
            customers.append(cid)
            entity_type[cid] = "Customer"
            segment[cid] = s
            is_late = i >= customers_per_segment - 2  # 2 late arrivals per segment
            is_outlier = i == 0  # one off-segment converter per segment
            start = int(rng.integers(250, 330)) if is_late else int(rng.integers(0, 120))
            row = affinity[(s + 1) % s_count] if is_outlier else affinity[s]
            n_buys = buys_per_customer + (4 if i % 4 == 1 else 0)
            for _ in range(n_buys):
                c = int(rng.choice(c_count, p=row))
                p = str(rng.choice(products[c], p=pop))
                t = int(rng.integers(start, horizon + 1))
                events.append(TimedTriple(cid, "buys", p, t))
            if is_late:
                late.append(cid)
            if i % 4 == 1 or is_outlier:
                converted.append(cid)
            if is_outlier:
                outliers.append(cid)

    domains = {
        "buys": RelationDomain("Customer", "Product"),
        "supplied_by": RelationDomain("Product", "Supplier"),
        "made_of": RelationDomain("Product", "Material"),
    }
    events.sort(key=lambda e: (e.t, e.head, e.relation, e.tail))
    body = {
        "version": FIXTURE_VERSION,
        "seed": seed,
        "events": [asdict(e) for e in events],
        "entity_type": entity_type,
        "segment": segment,
    }
    return CommerceFixture(
        version=FIXTURE_VERSION,
        seed=seed,
        events=tuple(events),
        entity_type=entity_type,
        segment=segment,
        late_customers=tuple(late),
        converted=tuple(sorted(converted)),
        outliers=tuple(sorted(outliers)),
        domains=domains,
        train_cutoff=240,
        valid_cutoff=300,
        digest=canonical_digest(body),
    )


if __name__ == "__main__":
    fx = build()
    out = {
        "version": fx.version,
        "seed": fx.seed,
        "digest": fx.digest,
        "n_events": len(fx.events),
        "n_entities": len(fx.entity_type),
        "late_customers": list(fx.late_customers),
        "converted": list(fx.converted),
        "outliers": list(fx.outliers),
    }
    print(json.dumps(out, indent=2))
