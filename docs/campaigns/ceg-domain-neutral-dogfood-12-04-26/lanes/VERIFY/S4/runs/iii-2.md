<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm answer, run iii-2 (verbatim final report)

Q1
- EIE pins CEG through one pinned CEG revision, `CEG_REVISION = "f356d574e0d0fb433f0ea8459457823e9a1d7d72"`, in `tests/contracts/ceg_revision.py`. [repo:eie/tests/contracts/ceg_revision.py:11]
- EIE also pins a CEG design-pack specimen at those revision bytes (`CEG_SPECIMEN = tests/fixtures/design_packs/plasticos/spec.yaml`). [repo:eie/tests/contracts/ceg_revision.py:12]
- EIE holds no DomainSpec schema-version pin. Its re-pin means bumping `CEG_REVISION` and regenerating byte pins with `scripts/check_domain_compatibility.py`. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- Consumers such as the semantic compiler pin the exported DomainSpec schema artifact `docs/contracts/data/models/domain-spec.schema.json` by version and sha256. [repo:ceg/engine/config/domain_spec_schema_version.py:16-17]
- The current DomainSpec schema version is 1.5.0. [repo:ceg/engine/config/domain_spec_schema_version.py:36]
- Gate pins CEG's actions to owner `ceg` in `HAND_CURATED_ACTION_OWNERS`. [repo:gate/constellation-gate/src/constellation_gate/routing/hand_curated_owners.py:22-42]
- Gate's route contracts for CEG actions are `docs/contracts/sync-route.md`, `score-operator-route.md` and `health-assess-operator-route.md`. [repo:gate/docs/contracts/]
- For the `sync` payload, CEG's frozen contract is authoritative over Gate's route contract. [repo:gate/docs/contracts/sync-route.md:11-13]
- The EIE↔Gate↔CEG wire is locked to TransportPacket in a bidirectional contract lock. [repo:gate/docs/seam-audit/2026-09-02/BIDIRECTIONAL_CONTRACT_LOCK.yaml:1-5]
- EIE calls CEG `sync`, `match` and `outcomes` through Gate. [repo:gate/docs/seam-audit/2026-09-02/BIDIRECTIONAL_CONTRACT_LOCK.yaml:12-15]
- CEG has no Topology consumer. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45-46]
- I found no versioned contract through which Topology or Meta-Injector consumes CEG. (I did not do an exhaustive search.)

Q2
- The Gate-routed CEG actions are `match`, `sync`, `outcomes`, `resolve`, `health-assess` and `score`. [repo:ceg/engine/spec.yaml:51-57]
- `score` is operator-only and off by default (`REMOTE_SCORE_ENABLED=false`). [repo:ceg/engine/spec.yaml:45-50]
- The handler actions that are not routed are `admin`, `enrich`, `health` and `healthcheck`. [repo:ceg/engine/handlers.py:5682-5693] [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:68-69]
- Health is not routed through `admin`. `health-assess` is the canonical health route. [repo:ceg/engine/spec.yaml:41-44]
- No EIE caller uses `resolve` today. [repo:gate/docs/seam-audit/2026-09-02/BIDIRECTIONAL_CONTRACT_LOCK.yaml:16]

Q3
- The caller must supply `match_id`, `candidate_id` and `outcome`. [repo:ceg/engine/handlers.py:4673-4675]
- `outcome` must be `success`, `failure` or `partial`. [repo:ceg/engine/handlers.py:4677]
- Optional inputs are `value`, `fingerprint` (active dimensions, dimension weights, gates passed, match direction, candidate count) and `outcome_id`. `outcome_id` is the replay key when outcome idempotency is enabled. [repo:ceg/engine/handlers.py:4688-4690,4105-4109]
- The link to the evaluation is the caller-supplied `match_id`, stored as a property on the outcome node. [repo:ceg/engine/handlers.py:4122]
- A `RESULTED_IN` edge is created from the candidate node to the outcome node. The edge type is hard-coded (GR-6). [repo:ceg/engine/handlers.py:4137]
- The `match` response emits a fresh `query_id` per call, not a durable match id. The intervention must have been chosen from a recorded `match`. [repo:ceg/engine/handlers.py:1984] [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:79]
- The domain pack must declare `feedbackloop.outcome_node_label`, or the write is refused. [repo:ceg/engine/handlers.py:4112-4115]
- The tenant needs the `outcomes` capability. [repo:ceg/engine/handlers.py:4685]

Q4
- It would close the open half of M2-P02 ("withdrawn support stops influencing evaluation"), which is partially realized with relationship-evidence withdrawal (M2-L9) open. [repo:ceg/docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:155]
- It feeds Track C (continuous world model) as a dotted dependency. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:149]
- It fills the "relationship withdrawal (M2-L9)" gap under Track C's Retirement concern. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]
- It contributes to operator obligation 4 (evidence lifecycle: withdrawal and staleness, via Track C plus M2-L9). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:57]
- It would remove FIRST-PROOF limitation §6 M2-L9, under which a revision needs a new snapshot in a fresh database. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]
- The GDS projection predicate list is built so withdrawn evidence can be added as one more entry. [repo:ceg/engine/gds/scheduler.py:121-129]
- In the snapshot, C1 resolves or delivers exactly one capability (downstream_reach 0.333, so n=1). [ceg-match:strategic_unblock]
- It does not unblock Track C alone. Track C also needs S4 leverage and DN-D1. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:161]

Q5
- It would satisfy the GAP-4 obligation: echo the request `query_id`, and carry the served DomainSpec version, digest and effective weights in `scoring_meta`. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:51]
- It would unblock M4-P03 and M4-P06, which depend on GAP-4. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:54,68,71]
- It would unblock the A20 Gate leg, which is scheduled "after GAP-4". [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:38]
- It would remove the need for a caller-side reproduction record, and the undetectable spec-swap risk between calls (FIRST-PROOF §6). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It would unblock response-only reproducibility of contextual views. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]
- It "improves" S3 reproducibility but blocks nothing in Track A. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:147,183]
- In the snapshot, C2 resolves or delivers one capability (downstream_reach 0.333). [ceg-match:strategic_unblock]

Q6
- No. CEG has no subject-anchored bounded reachability or impact query (GR-1). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]
- A traversal pattern cannot be pinned to a request subject X. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:74]
- What exists instead is a batch scalar impact in the GDS scheduler (causal-chain scoring), run by admin or cron, not per subject. [repo:ceg/engine/gds/scheduler.py:1726-1740]
- Candidate-anchored bounded traversal plus scoring works, configuration-only, for the impact of each candidate. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:76]
- Spec-authored traversal is bounded at `*1..N`, with `max_hop_hard_cap` 10. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:74]
- The traversal gate is one hop, outbound only (GR-4). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:89]
- Topology has an external `impact` command that computes bounded canonical impact. [repo:topology/src/l9_constellation_topology/cli.py:689]

Q7
- Track C's entry condition is S4 leverage demonstrated and DN-D1 recorded by its owners. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:161]
- The DN-D1 world-model ownership decision is only Proposed and advisory. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:13,117]
- Operator decision OD-3 blocks Track C. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:182]
- Topology ADR-0041 and ADR-0021 assign downstream realization and durable ownership of topology facts to Memory, not CEG. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:35-43]
- CEG has no Topology consumer. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- The Topology Packet does not lower scope coverage (no `scope_coverage_records` domain), so absence cannot be read as retirement. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:63-69]
- The on-disk Topology packet covers only `l9-meta-injector` and `l9-constellation-topology`, not CEG. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:155]
- CEG lacks these lifecycle mechanisms [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121-126]:
  - durable per-entity revision and an as-of marker;
  - scope-aware retirement;
  - N-source precedence;
  - multi-batch or snapshot atomic reconciliation;
  - node and edge tombstones and relationship withdrawal;
  - durable restore-to-revision.
- There is no batch or snapshot id. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114]
- In the snapshot, C3 fails `required_decisions_decided` under `executable_now`. [ceg-match:executable_now]

Q8
- The joint CEG–EIE decision on a relationship-evidence withdrawal wire form (DQ-3) has not been taken. The next step is a v0 wire proposal to EIE. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]
- `relationship_merge_query` is MERGE-only with `ON CREATE SET`, so an existing edge is returned untouched. [repo:ceg/engine/sync/generator.py:1409-1424]
- EIE's retraction wire covers node fields only (`withdrawn_fields`). [repo:eie/app/engines/retraction_wire.py:27-31]
- There is no graph-level unlink or retirement on sync (GR-7). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:92]
- In the snapshot, C1 fails `required_decisions_decided` under `executable_now`. [ceg-match:executable_now]

Q9
- Relationship sync first creates a per-type `(_tenant, evidence_ref)` uniqueness constraint, which needs Neo4j Enterprise 5.7+. [repo:ceg/engine/handlers.py:5633-5645]
- If the constraint cannot be created, sync raises an `ExecutionError` ("could not enforce evidence identity ... nothing written"), and nothing is written. [repo:ceg/engine/handlers.py:5639-5645]
- Endpoint nodes must already exist under the tenant. No node is created. [repo:ceg/engine/handlers.py:5619]
- Rows must carry `evidence_ref`, `source_ref`, `assertion_status` and `polarity`, in batches of 500 or fewer. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/SUCCESSOR-CAMPAIGN.md:46]
- A defective batch is refused all-or-nothing with nothing written. [repo:ceg/engine/handlers.py:5612-5616,5665-5670]

Q10
- To reproduce from the response alone, a consumer would need:
  - the echoed request `query_id`;
  - the served DomainSpec version and digest;
  - the effective weights;
  - `contract_version`, `domain_spec_version`, `model_version`, `projection_version` and `domain`;
  - the flag set. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:90-115] [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:51]
- What is missing today:
  - `query_id` is minted fresh per call (`q_<12 hex>`) rather than echoed; [repo:ceg/engine/handlers.py:1984]
  - `scoring_meta.weights_used` echoes only request overrides (it is `{}` here), not the effective weights; [ceg-match:executable_now]
  - there is no `contract_version`, `domain_spec_version`, `model_version`, `projection_version`, `domain`, spec hash or flag set. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:100-113]
- These admitted request fields are not echoed in the response: `query_entity_ref`, `evidence_summary`, `governed_filters`, `projection_version`, `policy_ref` and `field_dictionary_version`. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:95-98]
- Today a caller-side record (request, flags, effective weights, `get_domain` `served_revision`) is used instead. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]

Q11
- A relationship edge whose `expires_at` has passed, or does not parse, or has no timezone, is marked stale. [repo:ceg/engine/scoring/graph_evidence.py:163-170]
- Stale or conflicted observations contribute nothing to the evidence-priority score. [repo:ceg/engine/scoring/evidence_priority.py:233-234]
- Non-admitted, non-positive and missing-provenance evidence also contribute nothing. [repo:ceg/engine/scoring/evidence_priority.py:231-236]
- Only `assertion_status == observed` counts as admitted. [repo:ceg/engine/scoring/graph_evidence.py:26-28]
- GDS projections drop relationships whose `expires_at` is at or before `as_of`. [repo:ceg/engine/gds/scheduler.py:121-129]
- A stale-write guard sits behind `sync_provenance_precedence_enabled`. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121]
- There is no relationship withdrawal, so stale relationship evidence cannot be retracted. Only expiry applies. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]

Q12
- C3's readiness is unknown (missing evidence). [ceg-match:strategic_unblock]
- C3's effort_efficiency is unknown (no declared effort). [ceg-match:strategic_unblock]
- C0's readiness is unknown. [ceg-match:strategic_unblock]
- C3's downstream_reach is known as 0: the snapshot links C3 to no open finding it resolves and no capability it delivers. [ceg-match:strategic_unblock]
- Under `executable_now`, all of C3's dimensions are missing, because it is gate-excluded. [ceg-match:executable_now]
- C3's value depends on the S4 leverage result, which does not exist yet. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:143-145]
- The S5 outcome metric for whichever candidate is chosen is pre-registered in FIRST-PROOF §4.4 but not yet measured. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:73-74]
- The source record for C0's evidence (`lanes/S1/EVIDENCE.md`) is not in the CEG checkout. UNKNOWN beyond that.

Q13
- C0 is eligible, rank 1, score 0.25. [ceg-match:executable_now]
- C2 is eligible, rank 2, score 0.1667. [ceg-match:executable_now]
- C1 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- C3 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- The Pareto front is C0 and C2. [ceg-match:executable_now]

Q14
- On downstream capability (reach), C1 and C2 tie at 0.333, each unblocking one capability. [ceg-match:strategic_unblock]
- C1 and C2 are both above C3 and C0, which tie at reach 0. [ceg-match:strategic_unblock]
- The partial order is {C1 = C2} > {C3 = C0} on downstream capability. [ceg-match:strategic_unblock]
- The full weighted score order is C0 0.25 > C1 0.1667 = C2 0.1667 > C3 0.0. C0 leads only on known zero effort. [ceg-match:strategic_unblock]
- Readiness is unknown for all four, and effort is unknown for C1–C3, so the evidence is insufficient for a full order. [ceg-match:strategic_unblock]
- The Pareto front is C0, C1 and C2. C3 is dominated. [ceg-match:strategic_unblock]

Q15
- C3 (durable Topology→CEG synchronization, Track C). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:42]
- Track C starts only if S4 shows leverage. A "no demonstrated leverage" result stops Track C and Track E for the L9 domain. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138] [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:142-145,161]

SOURCES
- /home/user/s4work/arms/QUESTIONS-ARM.md
- /home/user/s4work/src/ceg (docs/campaigns, docs/evolution, engine/)
- /home/user/s4work/src/gate (docs/contracts, docs/seam-audit, constellation-gate/src routing)
- /home/user/s4work/src/eie (tests/contracts, app/engines, config/contracts, docs/contracts listing)
- /home/user/s4work/src/topology (src/l9_constellation_topology/cli.py, by grep)
- /home/user/s4work/src/meta (grep only)
- /home/user/s4work/bin/arm-ceg-match (executable_now, strategic_unblock)
- /home/user/s4work/runtime/tests/fixtures/design_packs/l9-org/spec.yaml
TOOL_CALLS: 35
