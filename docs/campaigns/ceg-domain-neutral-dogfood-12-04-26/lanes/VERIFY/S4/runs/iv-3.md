<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm answer, run iv-3 (verbatim final report)

Q1
- EIE consumes CEG through a declared pin: `CEG_REVISION = "f356d574e0d0fb433f0ea8459457823e9a1d7d72"`, plus `CEG_SPECIMEN = tests/fixtures/design_packs/plasticos/spec.yaml`. [eie:tests/contracts/ceg_revision.py:1-15]
- EIE holds no DomainSpec schema-version pin. It re-pins by bumping `CEG_REVISION` and regenerating byte pins with `scripts/check_domain_compatibility.py`. This is relayed by the EIE CTO, not read independently. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- Constellation.Gate consumes CEG through its static node registry. Node `graph` (owner `ceg`) advertises `match`, `sync`, `outcomes`, `resolve`, `health-assess` and `score`. [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:45-65]
- Gate locks those actions to the owner `ceg` in `CANONICAL_ACTION_OWNERS`. [gate:constellation-gate/src/constellation_gate/routing/hand_curated_owners.py:21-42]
- Gate has route contracts for CEG actions. `docs/contracts/score-operator-route.md` is SCORING-GATE-01 v1.1. `docs/contracts/health-assess-operator-route.md` also exists, and the registry references both. [gate:docs/contracts/score-operator-route.md:1-6]
- CEG's own versioned contract artifact is `docs/contracts/data/models/domain-spec.schema.json`, at `DOMAIN_SPEC_SCHEMA_VERSION = "1.5.0"`. Consumers pin it by version and sha256. [ceg:engine/config/domain_spec_schema_version.py:14-35]
- The named pinning consumer of that artifact is "the semantic compiler". Which repository holds it was not established. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- l9-constellation-topology has no CEG consumer, and CEG has no Topology consumer. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45-46]
- No CEG contract consumption was found in l9-meta-injector.
- The topology impact query on the CEG repository returned no affected repositories in either direction. [topology:impact --entity repo:Quantum-L9/Cognitive.Engine.Graphs]

Q2
- Gate-routed CEG actions: `match`, `sync`, `outcomes`, `resolve`, `health-assess`, `score`. [ceg:engine/spec.yaml:51-57] [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:47-57]
- Handler actions that are not Gate-routed: `admin`, `enrich`, `health`, `healthcheck`. [ceg:engine/handlers.py:5683-5691] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:68-69]
- `health-assess` and `score` are operator-only routes. [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:52-57]
- CEG keeps `score` off by default (`REMOTE_SCORE_ENABLED=false`) and requires an explicit tenant `score:read`. [ceg:engine/spec.yaml:45-50]
- Gate's ownership lock deliberately does not route `enrich` to CEG, because `enrich` is EIE's. [gate:constellation-gate/src/constellation_gate/routing/hand_curated_owners.py:46-48]

Q3
- Required fields: `match_id`, `candidate_id` and `outcome`. [ceg:engine/handlers.py:4673-4675]
- `outcome` must be `success`, `failure` or `partial`. [ceg:engine/handlers.py:4677]
- The tenant must have access, and the domain must enable the `outcomes` capability. [ceg:engine/handlers.py:4670,4687]
- Optional fields: `outcome_id`, `value` and `fingerprint`. `fingerprint` carries `active_dimensions`, `dimension_weights`, `gates_passed`, `match_direction` and `candidate_count`. [ceg:engine/handlers.py:4689-4698,4098-4103]
- `outcome_id` is the replay key only when `outcome_idempotency_enabled` is on. Otherwise CEG mints `out_<12 hex>`. [ceg:engine/handlers.py:4689-4692]
- When a preference-history plan applies, `query_entity_id` is also read. [ceg:engine/handlers.py:4749]
- The domain must declare `feedbackloop.outcome_node_label`. Otherwise the write is refused. [ceg:engine/handlers.py:4113-4116]
- Link to the evaluation: `match_id` is stored as a property on the outcome node. [ceg:engine/handlers.py:4120-4122]
- A `RESULTED_IN` edge runs from the candidate node with `entity_id = candidate_id` to the outcome node. It is created only if the candidate exists and causal validation permits it. [ceg:engine/handlers.py:4131-4135,4696]
- `RESULTED_IN` is hard-coded (GR-6). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:91]
- CEG does not check `match_id` against a recorded match. The match response mints a fresh `query_id` on every call. [ceg:engine/handlers.py:1984]
- Outcomes are only configuration-only if the intervention was chosen from a recorded `match` with its `match_id` kept. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:79] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:144-147]

Q4
- It would unblock the relationship-evidence half of exit row M2-P02 ("withdrawn support stops influencing current evaluation"). M2-P02 is partially realized and still open on M2-L9. [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:155] [ceg:docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md:56]
- It feeds Track C (continuous world model). The dependency graph has `DQ3 -.-> C`. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:32]
- Track C lists relationship withdrawal (M2-L9) under "Retirement → Missing". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]
- It covers the withdrawal part of operator obligation 4 (evidence lifecycle), which maps to "Track C plus M2-L9". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:55]
- It would let the acceptance-matrix row "Relationship withdrawal: not ready (M2-L9)" change status. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:53]
- It would remove the M2-L9 limitation: today relationship evidence cannot be retracted within a snapshot, and a revision needs a fresh database. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]
- M4 workflows that claim continuous adaptation must prove withdrawal. [ceg:docs/evolution/README.md:54]
- Related withdrawal exit rows that C1 would contribute to but not by itself close: M5-P05 and M6-P05. [ceg:docs/evolution/M5-CROSS-DOMAIN-INTELLIGENCE.md:57] [ceg:docs/evolution/M6-COLLABORATIVE-REVOPS-PLATFORM.md:55]
- It is not on the S1–S3 path. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:149]
- In the CEG model, C1 reaches one capability (downstream_reach 0.333 = n/(n+2) with n=1). [ceg-match:strategic_unblock]

Q5
- M4-P03 and M4-P06 depend on GAP-4. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:54]
- The A20 Gate leg is scheduled "after GAP-4". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:38]
- It would remove the reliance on a caller-side reproduction record (A19). Results could then be proven from the response alone. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106] [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:114-117]
- It would make a spec swap between two calls detectable. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It would unblock "response-only reproducibility" for contextual views. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]
- It would let the acceptance-matrix row "Evaluation coordinates: not ready (GAP-4)" change status. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:52]
- It only improves S3 reproducibility and blocks nothing in Track A. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:30,66]
- In the CEG model, C2 reaches one capability (downstream_reach 0.333). [ceg-match:strategic_unblock]

Q6
- No. CEG has no subject-anchored bounded reachability or impact query (GR-1). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]
- Traversal patterns cannot be pinned to a request subject X, because `$param` injection in a pattern is refused. [ceg:engine/traversal/assembler.py:106-108]
- The traversal gate is one hop and outbound only (GR-4). [ceg:engine/gates/compiler.py:918-926]
- What exists instead: candidate-anchored, spec-authored bounded traversal (`*1..N`, `max_hop_hard_cap` 10) plus scoring through `match`. This covers "impact of each candidate" (configuration-only). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:74,76]
- There is a batch scalar impact score via GDS (`_run_causal_chain_scoring`, admin or cron). It is not available per subject. [ceg:engine/gds/scheduler.py:1726-1740]
- Topology `impact` is the external alternative. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86] [topology:impact]
- Subject-anchored views beyond one hop need a generic engine change. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]

Q7
- Track C requires S4 to demonstrate leverage and DN-D1 to be recorded by its owners. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:44]
- DN-D1 (world-model ownership) is only Proposed and advisory. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:13,117]
- The operator decision OD-3 is pending. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:65]
- Topology ADR-0041 and ADR-0021 assign downstream realization, as durable owner, to Memory, not CEG. A successor ADR is needed. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:37-42,113]
- The Topology Packet carries no scope coverage (no `scope_coverage_records` domain), so absence cannot be read as retirement. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:63-69] [topology:inspect-packet]
- CEG has no Topology consumer today. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- CEG lacks the lifecycle mechanisms: snapshot or batch identity, multi-batch atomic reconciliation, durable per-entity revision and as-of marker, scope declaration with "absent means retire", node and edge tombstones, relationship withdrawal (M2-L9), durable restore, and N-source precedence. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114,119-126]
- There is no graph-level unlink or retirement on sync (GR-7). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:92]
- Executing C3 is excluded under the decision gate. [ceg-match:executable_now]

Q8
- No joint CEG and EIE withdrawal wire form for relationship evidence has been agreed (DQ-3). The next step is a v0 wire proposal to EIE. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46] [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md:94]
- `relationship_merge_query` is MERGE with `ON CREATE SET`, and an existing edge is returned untouched. There is no withdrawal path. [ceg:engine/sync/generator.py:1409-1426]
- EIE's retraction wire covers only node-field withdrawal (`withdrawn_fields`) and inference-result retraction. It has no relationship member. [eie:app/engines/retraction_wire.py:1-40]
- C1 requires an undecided cross-owner decision, so the `required_decisions_decided` gate excludes it. [ceg-match:executable_now]

Q9
- Precondition: Neo4j Enterprise 5.7+, which the per-type `(_tenant, evidence_ref)` uniqueness constraint requires. [ceg:engine/handlers.py:5634-5644]
- If unmet, the sync raises `ExecutionError` ("could not enforce evidence identity … nothing written"). Nothing is written. [ceg:engine/handlers.py:5638-5645]
- A second precondition: both endpoint nodes must already exist under the tenant, because no node is created. [ceg:engine/handlers.py:5619]
- With a missing endpoint, the MATCH yields no edge. The written count then mismatches, the batch is reported unrecorded, and the transaction rolls back. [ceg:engine/sync/generator.py:1418-1419] [ceg:engine/handlers.py:5654-5660]

Q10
- Fields needed: the echoed admitted request `query_id`. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:120-121]
- Fields needed: the served `domain_spec_version` and spec digest. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:122-123]
- Fields needed: the effective weights in `scoring_meta`. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:122-123]
- Fields needed: the effective flag set. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:113]
- Also needed, per the A19 record: frozen graph identity, query and parameters, and time context. [ceg:docs/evolution/M3-CONTEXTUAL-ACTION-INTELLIGENCE.md:99]
- Missing today: `query_id` is freshly minted per call (`q_<12 hex>`), so two identical requests differ. [ceg:engine/handlers.py:1984]
- Missing today: `scoring_meta.weights_used` echoes only request overrides, for example `{}` (also shown by the match output). [ceg-match:executable_now] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- Missing today: `contract_version`, `domain_spec_version`, `model_version`, `projection_version`, `domain`, spec hash and flag set. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:100-113]
- Missing today: the request's `query_entity_ref`, `evidence_summary`, `governed_filters`, `policy_ref` and `field_dictionary_version` are dropped in lowering. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:95-98]
- There is no snapshot or batch id. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114]

Q11
- `expires_at` is honoured at evaluation time. An expired or unparsable edge is marked stale. [ceg:engine/scoring/graph_evidence.py:163-170,184]
- Stale or conflicting observations contribute nothing to the evidence-priority score. [ceg:engine/scoring/evidence_priority.py:233-234]
- GDS projections filter out relationships whose `expires_at` has passed as of `$as_of`. [ceg:engine/gds/scheduler.py:123-129]
- Only `assertion_status == "observed"` is admitted. [ceg:engine/scoring/graph_evidence.py:26-29,159-160]
- A stale-write guard sits behind `sync_provenance_precedence_enabled`. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121]
- Relationship evidence cannot be withdrawn. A revision requires a new snapshot in a fresh database. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]
- Enriched scalar withdrawal exists behind a flag for node fields only (`sync_enriched_withdrawal_enabled`). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]

Q12
- C3's `readiness` is unknown (missing evidence). [ceg-match:strategic_unblock]
- C3's `effort_efficiency` is unknown (missing evidence). [ceg-match:strategic_unblock]
- C3's downstream_reach is a known 0.0, because the snapshot links C3 to no capability it delivers or unblocks. [ceg-match:strategic_unblock]
- C0's `readiness` is also unknown. [ceg-match:strategic_unblock]
- Under the decision gate, C3 has all three dimensions missing, because required decisions are undecided. [ceg-match:executable_now]
- The S4 leverage result is not yet available, and Track C is conditional on it. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138]
- The DN-D1 ownership decision is not recorded. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:117]
- A CEG lifecycle lane plan does not exist yet. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:103-106]
- A Topology coverage-lowering plan does not exist yet. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:106]
- The pre-registered intervention outcome metric was not found.
- The snapshot carries no scope coverage. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:108]

Q13
- Eligible: C0 (rank 1, score 0.25) and C2 (rank 2, score 0.167). [ceg-match:executable_now]
- C1 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- C3 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- The gate excludes an Intervention that has a `REQUIRES_DECISION` edge to a Decision with `decided = false`. [pack-spec:runtime/tests/fixtures/design_packs/l9-org/spec.yaml:129-136]
- The Pareto front among eligible candidates is {C0, C2}. [ceg-match:executable_now]

Q14
- By downstream capability unlocked: C1 = C2 (tie, reach 0.333 each, one capability) > C0 = C3 (tie, reach 0.0, known). [ceg-match:strategic_unblock]
- C1 and C2 are flagged monoculture, with readiness and effort unknown. They have insufficient evidence for anything beyond reach. [ceg-match:strategic_unblock]
- Overall match score order is C0 (0.25) > C1 (0.167) ≥ C2 (0.167) > C3 (0.0). The C1/C2 split is a tie-break at equal score. C0 leads only on effort_efficiency (declared zero effort) and carries the flag `low_dimensional_agreement`. [ceg-match:strategic_unblock]
- The Pareto front is {C0, C1, C2}. C3 is dominated. [ceg-match:strategic_unblock]
- A graph-derived order is evidence, not a strategic value rating. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:56-57]

Q15
- C3 (durable Topology→CEG synchronization, Track C) is conditional on this measurement. Track C's entry condition is "S4 leverage demonstrated". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:44]
- If S4 shows "no demonstrated leverage", Track C and Track E stop for the L9 domain. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:26]

SOURCES
- /home/user/s4work/arms/QUESTIONS-ARM.md
- /home/user/s4work/src/ceg (docs/campaigns, docs/evolution, engine/)
- /home/user/s4work/src/gate (constellation-gate/src/constellation_gate/config, routing; docs/contracts)
- /home/user/s4work/src/eie (tests/contracts, app/engines)
- /home/user/s4work/src/topology, /home/user/s4work/src/meta (grep only, no hits)
- /home/user/s4work/bin/arm-topology (inspect-packet, impact, query-claims --help)
- /home/user/s4work/bin/arm-ceg-match (executable_now, strategic_unblock)
- /home/user/s4work/runtime/tests/fixtures/design_packs/l9-org/spec.yaml

TOOL_CALLS: 34
