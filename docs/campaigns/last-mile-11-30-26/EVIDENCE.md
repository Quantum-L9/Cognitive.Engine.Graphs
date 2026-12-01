<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, campaign-pack, evidence]
owner: engine-team
status: active
/L9_META -->

# Evidence

- Integration candidate c1: PR #601 head 9e1ac017c81261774712951e9ef62e95f650bb09 tree 48d385465926dc4b5c5c56a9f7559eafbed18838, Analyze (central Core) run 46527024109 (heads #594 fa89d63c, #598 e88c9a26, #599 d6a9c1fe, #595 04fb84e5, #596 2ec30602).
- Integration candidate c2: PR #605 head 93cc6c5ffde8dac63a4aebd0840c1ae63b4f8592 tree 39aa09c62f35f5b66bb16b6939706985c1a7477b, run 46530535757; its pre-#596 tree 1962ede1 equals main baf28593's tree.
- #597 proof run 46537999158 (tree b0929972); #602 proof run 46540739176 (tree 4d6b526c).
- Gate#38 head 1d495d6d, merged 1de18c4b; Gate lint-type-test run 46529344504 (tests/boundary).
- L-P22 witnesses: failing on main d10d88b (digest diff `{'sync_version': (1, 2)}`; concurrent ×20 fails round 0); 5/5 pass after fix (Neo4j 5.18-enterprise, local).
- L-EVAL local measured receipt (Neo4j 5.18.1 enterprise, head 062849f): K=1 P=1.0 R=0.5208 NDCG=1.0; K=3 P=0.7917 R=0.9375; K=5 P=0.6 R=1.0; K=10 P=0.5 R=1.0. Thresholds null.
- Deep-plan baseline run 46373646146 (d10d88b, 6 xfail = the six gaps).
