"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, kge, qualification]
owner: engine-team
status: active
--- /L9_META ---

Deterministic synthetic temporal commerce graph for the KGE qualification tools.

No tenant data. Every structure is planted, so a model that recovers it shows
only that the harness can tell a learner from a baseline; it is never evidence
of commercial value.

Planted structure (seed 20261217 by default):

* Customer (segment s) --buys--> Product (category c), P(c | s) = affinity[s, c],
  diagonal 0.8, Zipf popularity inside a category (segment-blind);
* Product --supplied_by--> Supplier (pool of c), Product --made_of--> Material;
* 2 late-arriving customers per segment (cold-start slice);
* one off-segment converter per segment (outlier); converted = i % 4 == 1 or
  outlier, and converters buy 4 more items, so conversion is partly activity.

Write the dataset JSON the tools read::

    python -m tests.fixtures.kge_qualification.synthetic_commerce <out.json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from tools.kge_qualification.dataset import Dataset, Labels
from tools.kge_qualification.splits import RelationDomain, TimedTriple

NAME = "synthetic-commerce/1"


def build(
    *,
    seed: int = 20261217,
    n_segments: int = 3,
    customers_per_segment: int = 20,
    products_per_category: int = 15,
    suppliers_per_category: int = 4,
    horizon: int = 365,
    buys_per_customer: int = 10,
) -> Dataset:
    rng = np.random.default_rng(seed)
    count = n_segments
    affinity = np.full((count, count), 0.1)
    np.fill_diagonal(affinity, 0.8)
    affinity = affinity / affinity.sum(axis=1, keepdims=True)

    entity_type: dict[str, str] = {}
    products = {c: [f"P{c}_{i:02d}" for i in range(products_per_category)] for c in range(count)}
    suppliers = {c: [f"S{c}_{i}" for i in range(suppliers_per_category)] for c in range(count)}
    materials = {c: f"M{c}" for c in range(count)}
    for c in range(count):
        entity_type.update(dict.fromkeys(products[c], "Product"))
        entity_type.update(dict.fromkeys(suppliers[c], "Supplier"))
        entity_type[materials[c]] = "Material"

    pop = 1.0 / np.arange(1, products_per_category + 1) ** 1.1
    pop = pop / pop.sum()

    events: list[TimedTriple] = []
    for c in range(count):
        for p in products[c]:
            for s in rng.choice(suppliers[c], size=2, replace=False):
                events.append(TimedTriple(p, "supplied_by", str(s), int(rng.integers(0, 60))))
            events.append(TimedTriple(p, "made_of", materials[c], int(rng.integers(0, 60))))

    segment: dict[str, int] = {}
    late: list[str] = []
    converted: list[str] = []
    outliers: list[str] = []
    for s in range(count):
        for i in range(customers_per_segment):
            cid = f"C{s}_{i:02d}"
            entity_type[cid] = "Customer"
            segment[cid] = s
            is_late = i >= customers_per_segment - 2
            is_outlier = i == 0
            start = int(rng.integers(250, 330)) if is_late else int(rng.integers(0, 120))
            row = affinity[(s + 1) % count] if is_outlier else affinity[s]
            for _ in range(buys_per_customer + (4 if i % 4 == 1 else 0)):
                c = int(rng.choice(count, p=row))
                p = str(rng.choice(products[c], p=pop))
                events.append(TimedTriple(cid, "buys", p, int(rng.integers(start, horizon + 1))))
            if is_late:
                late.append(cid)
            if i % 4 == 1 or is_outlier:
                converted.append(cid)
            if is_outlier:
                outliers.append(cid)

    events.sort(key=lambda e: (e.t, e.head, e.relation, e.tail))
    return Dataset(
        name=NAME,
        events=tuple(events),
        entity_type=entity_type,
        domains={
            "buys": RelationDomain("Customer", "Product"),
            "supplied_by": RelationDomain("Product", "Supplier"),
            "made_of": RelationDomain("Product", "Material"),
        },
        train_cutoff=240,
        valid_cutoff=300,
        target_relation="buys",
        labels=Labels(
            converted=tuple(sorted(converted)),
            outliers=tuple(sorted(outliers)),
            late=tuple(late),
            segment=segment,
        ),
    )


def write(path: Path, **kwargs: int) -> Dataset:
    ds = build(**kwargs)
    path.write_text(json.dumps(ds.to_json(), sort_keys=True), encoding="utf-8")
    return ds


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.stderr.write("usage: python -m tests.fixtures.kge_qualification.synthetic_commerce <out.json>\n")
        raise SystemExit(2)
    sys.stdout.write(write(Path(sys.argv[1])).digest + "\n")
