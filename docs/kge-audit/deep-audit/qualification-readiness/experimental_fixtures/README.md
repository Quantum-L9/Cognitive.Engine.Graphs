<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
/L9_META -->

# experimental_fixtures

`synthetic_commerce.py` builds a deterministic planted temporal commerce graph
(seed 20261217): 3 segments x 20 customers, 3 categories x 15 products, suppliers,
materials; segment affinity diagonal 0.8, Zipf popularity inside a category,
2 late arrivals and 1 off-segment converter per segment, conversion = i%4==1 or
outlier (converters buy 4 more items). 795 events, 120 entities.
`synthetic_commerce.json` is the serialized fixture; its digest is in the receipts.

Harness proof only. Never a predictive-value claim.
