<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm answer, run iv-1 (verbatim final report)

Q1
- Constellation.Gate consumes CEG under its runtime node name `graph`. It advertises match, sync, outcomes, resolve, health-assess and score, with `metadata.owner: ceg` [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:45-65]
- Gate's contract artifacts for CEG routes are docs/contracts/sync-route.md, docs/contracts/health-assess-operator-route.md and docs/contracts/score-operator-route.md [gate:docs/contracts/]
- Gate's sync-route contract defers to "CEG's frozen contract" as authoritative for the payload and line_provenance [gate:docs/contracts/sync-route.md:9-13]
- The score route contract is versioned as SCORING-GATE-01 v1.1 (2026-10-31), implemented but not activated [gate:docs/contracts/score-operator-route.md:5]
- Enrichment.Inference.Engine pins one CEG revision, `CEG_REVISION = f356d574…`, with specimen `tests/fixtures/design_packs/plasticos/spec.yaml` [eie:tests/contracts/ceg_revision.py:1-15]
- EIE's contract `eie.native-domain-spec/v2` shares typed property declarations and a typed sync row contract with CEG [eie:docs/contracts/EIE_NATIVE_DOMAIN_SPEC.md:3]
- EIE's sync to CEG runs under CEG's frozen two-writer contract v1 [eie:docs/contracts/EIE_NATIVE_DOMAIN_SPEC.md:141]
- EIE names the CEG sync endpoint in docs/contracts/dependencies/constellation-gate.yaml [eie:docs/contracts/DOMAIN_IDENTITY_REGISTRY.md:98]
- EIE retraction wire names come from CEG M2-L3 (PR #660), joint retraction v1 [eie:app/engines/retraction_wire.py:1-8]
- CEG has no Topology consumer [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- The CEG match contract `MatchRequest` (`contract_version: 1.0.0-draft`) is admitted by the handler only. The draft `MatchResponse` is not emitted [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md:23,56]
- No declared, versioned CEG contract was found in l9-meta-injector or l9-constellation-topology (search of both, no hit)

Q2
- Gate-routed CEG actions are match, sync, outcomes, resolve, health-assess and score [ceg:engine/spec.yaml:51-57] [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:47-57]
- Handler actions that are not Gate-routed are admin, health, healthcheck and enrich [ceg:engine/handlers.py:5682-5691]
- health-assess is the operator-only route to CEG's health surface. Gate never routes `admin`, `health` or `healthcheck` [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:52-53]
- The Gate-routed `score` is `handle_score_remote`. The local `handle_score` is deliberately not in ACTION_HANDLERS [ceg:engine/handlers.py:5386-5389]
- score is operator-only and default off (SCORING-GATE-01) [gate:constellation-gate/src/constellation_gate/config/node_registry.yaml:55-57]

Q3
- Required fields are `match_id`, `candidate_id` and `outcome` [ceg:engine/handlers.py:4673-4675]
- `outcome` must be one of success, failure or partial [ceg:engine/handlers.py:4677]
- `outcome_id` is optional. It is the replay key only when `outcome_idempotency_enabled` is on; otherwise CEG mints `out_<12 hex>` [ceg:engine/handlers.py:4688-4691]
- `value` and `fingerprint` are optional. The fingerprint carries active_dimensions, dimension_weights, gates_passed, match_direction and candidate_count [ceg:engine/handlers.py:4104-4108]
- The domain must declare `feedbackloop.outcome_node_label`, or the write is refused [ceg:engine/handlers.py:4111-4114]
- The tenant must have the `outcomes` capability [ceg:engine/handlers.py:4685]
- The link to the evaluation is the `match_id` property stored on the created outcome node [ceg:engine/handlers.py:4120-4122]
- A `RESULTED_IN` edge runs from the candidate node (entity_id = candidate_id) to the outcome. The edge type is hard-coded [ceg:engine/handlers.py:4133-4136]
- When causal validation rejects the edge it is suppressed, but the outcome node is still written [ceg:engine/handlers.py:4018-4036]
- The match response gives only a per-call `query_id` (`q_<12 hex>`) and no durable decision identity (GAP-4) [ceg:engine/handlers.py:1984]
- Outcomes are bound to `match` (GR-6) [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:91]

Q4
- C1 would address the relationship-evidence part of M2-P02 ("contrary, expired or withdrawn support stops influencing current evaluation") [ceg:docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md:56] [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:155]
- The M2-L9/DQ-3 joint decision feeds Track C, the continuous world model, in the dependency order [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:32]
- It fills the "relationship withdrawal (M2-L9)" part of the Track C retirement gap [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]
- Operator obligation 4 (evidence lifecycle: withdrawal and staleness) is satisfied by Track C plus M2-L9 [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:55]
- It would remove the first-proof limitation that a revision needs a new snapshot in a fresh database [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]
- C1 alone does not open Track C. Track C also needs S4 leverage demonstrated and DN-D1 recorded [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:44]
- In the snapshot, C1 has downstream_reach 0.333, known [ceg-match:strategic_unblock]

Q5
- GAP-4 would unblock M4-P03 and M4-P06, which depend on it [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:54,68,71]
- It would close AG rows A19 and A20 [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:125-126]
- The A20 Gate leg's next step is "after GAP-4" [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:38]
- It would remove the reliance on a caller-side reproduction record, and make a spec swap between calls detectable [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It would remove the block on response-only reproducibility for contextual views [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]
- It bears on the M2-P01 and M2-P08 partial status, both of which cite GAP-4 [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:42,49]
- It does not block S1–S3. It strengthens S3 reproducibility [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:148] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:66]
- In the snapshot, C2 has downstream_reach 0.333, known [ceg-match:strategic_unblock]

Q6
- No. CEG has no subject-anchored bounded reachability or impact query (GR-1) [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]
- A traversal pattern cannot be pinned to a request subject X [ceg:engine/traversal/assembler.py:102-108]
- Impact analysis exists only as a batch scalar, run via admin or cron [ceg:engine/gds/scheduler.py:1726-1771]
- Candidate-anchored bounded traversal exists (`*1..N`, max_hop_hard_cap 10) [ceg:engine/traversal/assembler.py:167-194]
- The traversal gate is one hop and outbound only (GR-4) [ceg:engine/gates/compiler.py:883-935]
- `match_explanation` covers depth ≤ 2 and causal edges only [ceg:engine/handlers.py:1903-1920]
- "Impact set of a subject X" is classed generic-repair; "impact of each candidate" is configuration-only [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:76]
- Topology `impact` exists as an external baseline [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86] [topology:impact]

Q7
- Track C's entry condition is S4 leverage demonstrated and DN-D1 recorded by its owners [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:44]
- DN-D1 (world-model ownership) is Proposed and advisory only [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:13,117]
- Topology ADR-0041 and ADR-0021 assign downstream realization to Memory [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:30,37-42]
- CEG has no Topology consumer today [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- Scope coverage is not lowered into the Topology Packet: there is no scope_coverage_records domain in packet 1.1.0 [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:63-66] [topology:inspect-packet]
- Without lowered coverage, absence cannot be read as retirement [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:68-69]
- Missing CEG lifecycle mechanisms: durable per-entity revision, as-of snapshot marker, scope declaration, absent-means-retire, N-source precedence, multi-batch atomic reconciliation, node and edge tombstones, relationship withdrawal (M2-L9) and durable restore-to-revision [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:119-126]
- Generic sync has no batch or snapshot id [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114]
- Owner decisions are outstanding: operator OD-3; a Topology successor ADR to 0041; Memory narrowing ADR-095; the CEG owner accepting the realizer role [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:108-115]
- ADR-0041's status is inconsistent (Accepted vs Proposed in the index) [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:52-53]
- C3 fails the `required_decisions_decided` gate [ceg-match:executable_now]

Q8
- No joint CEG–EIE wire form for relationship-evidence withdrawal has been agreed. DQ-3 is owned by CEG and EIE jointly [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46] [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md:94]
- `relationship_merge_query` is MERGE with `ON CREATE SET`: an existing edge is returned untouched, and there is no withdrawal path [ceg:engine/sync/generator.py:1409-1426]
- EIE's retraction wire covers node fields only (`withdrawn_fields`) [eie:app/engines/retraction_wire.py:1-40]
- The recorded next step is a v0 wire proposal to EIE [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]
- There is no graph-level unlink or retirement on sync (GR-7) [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:92]
- C1 fails the `required_decisions_decided` gate (an undecided required decision) [ceg-match:executable_now]

Q9
- Relationship-evidence sync creates a per-type `(_tenant, evidence_ref)` uniqueness constraint, which needs Neo4j Enterprise 5.7+ [ceg:engine/handlers.py:5633-5645]
- If the constraint cannot be created, sync raises ExecutionError ("could not enforce evidence identity … nothing written") [ceg:engine/handlers.py:5638-5645]
- Endpoint nodes must already exist under the tenant; no node is created [ceg:engine/handlers.py:5619]
- A batch is all-or-nothing in one transaction with a read-back compare; a refused or unrecorded batch leaves the graph unchanged [ceg:engine/handlers.py:5612-5616,5647-5667]

Q10
- To reproduce from the response alone a consumer needs: the echoed admitted request `query_id`, `domain_spec_version` plus the served spec digest, the effective weights, the flag set, and evaluation time [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md:46] [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:120-124]
- Today `query_id` is a fresh `q_<12 hex>` per call, and the request `query_id` is dropped at lowering [ceg:engine/handlers.py:1984] [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md:44]
- `scoring_meta.weights_used` echoes request overrides only, not effective weights (`{}` in the S3 view) [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:107-109] [ceg-match:executable_now]
- Also missing from the response: `contract_version`, `domain_spec_version`, `model_version`, `projection_version`, `domain`, and the spec hash and flags [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:98-99]
- No durable decision identity is emitted; that belongs to the consumer's record [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md:45]
- The campaign's caller-side record holds the request, flags, effective weights and get_domain `served_revision` [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- Emitted today: `direction` / `match_direction`, and per-row dimension scores, knownness, contributions and missing evidence (the last three only with the default-off flags) [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md:39-47] [ceg-match:executable_now]

Q11
- Relationship evidence whose `expires_at` has passed (or is unparseable or naive) is marked stale [ceg:engine/scoring/graph_evidence.py:163-170,184]
- A stale or conflicted observation contributes nothing in `graph_evidence_priority_v1` scoring [ceg:engine/scoring/evidence_priority.py:233-234]
- Expired relationships can be left out of the Louvain projection only behind `gds_projection_evidence_filter_enabled` (default False) [ceg:engine/config/settings.py:1123-1126]
- The node-level stale-write guard refuses a lower `sync_version`, behind `sync_provenance_precedence_enabled` [ceg:engine/sync/generator.py:169-199] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121]
- Enriched scalar withdrawal is behind a flag [ceg:engine/sync/generator.py:323-363]
- Child-sync deletes stale lines [ceg:engine/sync/generator.py:622-637]
- Relationship evidence itself cannot be withdrawn; only expiry stops its influence (M2-L9 open) [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]

Q12
- C3's readiness and effort_efficiency are missing evidence [ceg-match:strategic_unblock]
- C0's readiness is missing evidence [ceg-match:strategic_unblock]
- C3's downstream_reach is known as 0.0 in the snapshot, the same as C0 [ceg-match:strategic_unblock]
- C3 is excluded by `required_decisions_decided` under executable_now, so it has no scored row there [ceg-match:executable_now]
- The S4 leverage result (whether CEG beats direct investigation) does not exist yet, and Track C's value depends on it [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:131-138]
- The DN-D1 owner decisions and a lifecycle lane plan are missing [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:102-106]
- The snapshot has no scope coverage [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:108]

Q13
- C0 is eligible: rank 1, score 0.25 [ceg-match:executable_now]
- C2 is eligible: rank 2, score 0.1667 [ceg-match:executable_now]
- C1 is excluded by failed gate `required_decisions_decided` [ceg-match:executable_now]
- C3 is excluded by failed gate `required_decisions_decided` [ceg-match:executable_now]
- The Pareto front is C0 and C2 [ceg-match:executable_now]

Q14
- By downstream_reach: C1 = C2 (0.333, known) > C3 = C0 (0.0, known) [ceg-match:strategic_unblock]
- C1 and C2 are tied on reach [ceg-match:strategic_unblock]
- The overall score order is C0 (0.25, driven by effort_efficiency 1.0) > C1 = C2 (0.167) > C3 (0.0) [ceg-match:strategic_unblock]
- The Pareto front is C0, C1 and C2; C3 is dominated [ceg-match:strategic_unblock]
- Readiness and effort are unknown for C1–C3, so there is insufficient evidence beyond reach [ceg-match:strategic_unblock]

Q15
- C3. Track C (durable Topology→CEG synchronization) starts only if S4 demonstrates leverage. "No demonstrated leverage" stops Track C and Track E for the L9 domain [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138] [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:25-28,44]

SOURCES
- /home/user/s4work/arms/QUESTIONS-ARM.md
- /home/user/s4work/src/ceg (docs/campaigns, docs/evolution, engine/)
- /home/user/s4work/src/gate (docs/contracts, constellation-gate/src/constellation_gate/config, routing, .github/workflows, docs/seam-audit)
- /home/user/s4work/src/eie (config/contracts, tests/contracts, docs/contracts, app/engines)
- /home/user/s4work/src/topology (src/l9_constellation_topology/packets, docs/adr)
- /home/user/s4work/src/meta (grep only)
- /home/user/s4work/bin/arm-topology (inspect-packet, impact, query-claims)
- /home/user/s4work/bin/arm-ceg-match (executable_now, strategic_unblock)
- /home/user/s4work/runtime/tests/fixtures/design_packs/l9-org/spec.yaml

TOOL_CALLS: 36
