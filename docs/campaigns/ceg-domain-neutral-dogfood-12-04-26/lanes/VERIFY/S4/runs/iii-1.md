<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm answer, run iii-1 (verbatim final report)

Q1
- EIE consumes CEG through a pinned revision: `CEG_REVISION = "f356d574e0d0fb433f0ea8459457823e9a1d7d72"`. [repo:eie/tests/contracts/ceg_revision.py:14]
- EIE's pin also binds the specimen bytes of a design pack (`CEG_SPECIMEN = tests/fixtures/design_packs/plasticos/spec.yaml`). [repo:eie/tests/contracts/ceg_revision.py:3-15]
- `scripts/check_domain_compatibility.py` regenerates EIE's byte pins. EIE holds no DomainSpec schema-version pin. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- EIE's contract-pair config limits the GraphSyncClient packet action to CEG-owned Gate actions: sync, match and outcomes. [repo:eie/config/contracts/repository_contract_pairs.yaml:82-91]
- Gate consumes CEG's node registration contract, `engine/spec.yaml` (node `graph`, version "1.1.0", owner `ceg`), through Gate `/v1/admin/register`. [repo:ceg/engine/spec.yaml:10-24]
- Gate's route contracts for CEG are `docs/contracts/sync-route.md` and `docs/contracts/score-operator-route.md`. [repo:gate/docs/contracts/sync-route.md:1-14; repo:gate/docs/contracts/score-operator-route.md:12-38]
- Gate's sync-route contract defers to "CEG's frozen contract", which is authoritative for the payload and for `line_provenance`. [repo:gate/docs/contracts/sync-route.md:11-14]
- CEG publishes the DomainSpec contract as `docs/contracts/data/models/domain-spec.schema.json` at version 1.5.0. [repo:ceg/engine/config/domain_spec_schema_version.py]
- Consumers pin that schema by version and sha256. The 1.5.0 sha256 is `c02b82ac…`. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- The semantic compiler is a named consumer of that schema. Which repository holds it is UNKNOWN. [repo:ceg/engine/config/domain_spec_schema_version.py]
- Topology has no CEG consumer, and CEG has no Topology consumer. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45-46]
- Meta-Injector reads CEG only as a scan or qualification subject. I found no declared CEG contract consumer there. [repo:meta/docs/decisions/081-versioned-universal-tracked-metadata.md:57]

Q2
- Gate routes these CEG actions: match, sync, outcomes, resolve, health-assess and score. [repo:ceg/engine/spec.yaml:51-57]
- CEG also has handlers for admin, health, healthcheck and enrich, and none of them is advertised or routed. [repo:ceg/engine/handlers.py:5682-5693; repo:ceg/engine/spec.yaml:35-40]
- `enrich` is never advertised because Gate owns that action name for EIE. [repo:ceg/engine/spec.yaml:36-38]
- Gate treats health-assess and score as operator-only actions, not seam actions. [repo:gate/constellation-gate/src/constellation_gate/routing/action_ownership.py:57-66]
- Gate's seam actions toward CEG are match, sync, outcomes and resolve. [repo:gate/constellation-gate/src/constellation_gate/routing/action_ownership.py:35-46]

Q3
- The `outcomes` action requires `match_id`, `candidate_id` and `outcome`. [repo:ceg/engine/handlers.py:4673-4675]
- `outcome` must be one of success, failure or partial. [repo:ceg/engine/handlers.py:4677]
- Optional fields are `outcome_id` (the replay key when outcome idempotency is enabled), `value` and `fingerprint`. [repo:ceg/engine/handlers.py:4686-4713]
- When preference history applies, the caller must also supply `query_entity_id`. [repo:ceg/engine/handlers.py:4749]
- The outcome node stores `match_id` and `candidate_id` as properties. [repo:ceg/engine/handlers.py:4120-4124]
- A hard-coded `RESULTED_IN` edge links the candidate node, found by `candidate_id`, to the outcome. [repo:ceg/engine/handlers.py:4135-4138; ceg-campaign CENSUS GR-6]
- An outcome can be written only if the intervention was chosen from a recorded `match`. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:79]

Q4
- It would remove one blocker of Track C, the continuous world model, which depends on the M2-L9 / DQ-3 joint decision. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:149]
- It would address operator obligation 4 (evidence lifecycle: withdrawal and staleness). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:172]
- It would close the "relationship withdrawal (M2-L9)" gap under Retirement in the Track C lifecycle table. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]
- It would move the "Relationship withdrawal: not ready (M2-L9)" acceptance row. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:53]
- It would remove the S3 limitation that relationship evidence cannot be retracted within a snapshot. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]
- It bears on the M4 failure witness "unsupported inferred evidence persisting after withdrawal". [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:79]
- It would not unblock Track C alone. Track C also needs S4 leverage and the DN-D1 decision. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:161]
- The graph models C1's downstream reach as one capability (score 0.333). [ceg-match:strategic_unblock]

Q5
- It would unblock M4-P03 and M4-P06, both of which depend on GAP-4. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:54]
- It would let the A20 Gate leg proceed, which is sequenced after GAP-4. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:38]
- It would make an evaluation reproducible from the response alone. That capability is blocked by GAP-4 today. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]
- It would remove the need for a caller-side reproduction record. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It would remove the blind spot where a spec swap between two calls cannot be detected. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It strengthens S3 reproducibility but blocks nothing in Track A. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:183]
- It addresses A19: CEG emits no evaluation coordinates. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:124]
- The graph models C2's downstream reach as one capability (score 0.333). [ceg-match:strategic_unblock]

Q6
- No. CEG has no subject-anchored bounded reachability or impact query (GR-1). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]
- A traversal pattern cannot be pinned to a request subject X. [repo:ceg/engine/traversal/assembler.py:102-108]
- What exists is a batch scalar impact computation in the GDS scheduler, run by admin or cron, with no subject route. [repo:ceg/engine/gds/scheduler.py:1726-1771]
- Candidate-anchored bounded traversal plus scoring can compute the impact of each candidate. That is configuration-only. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:76]
- Subject-anchored impact would need a generic repair. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:76]
- Topology's `impact` command exists outside CEG as an external baseline. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]

Q7
- S4 has not demonstrated leverage, and that is an entry condition for Track C. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:161]
- The DN-D1 world-model ownership decision has not been recorded by its owners. It is Proposed and advisory. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:13,117]
- Operator decision OD-3 (the target ownership split) is open, and it blocks Track C. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:182]
- Topology ADR-0041 and ADR-0021 still assign downstream realization to Memory. A successor ADR is needed. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:37-42,113]
- Topology does not lower scope coverage into the Topology Packet: there is no `scope_coverage_records` domain. Without it, absence cannot be read as retirement. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:63-69]
- CEG has no Topology consumer today. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- CEG lacks these lifecycle mechanisms: snapshot identity, a durable per-entity revision, scope-aware retire-on-absence, N-source precedence, multi-batch atomic reconciliation, node and edge tombstones, relationship withdrawal (M2-L9) and durable restore. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:119-126]
- The on-disk Topology Packet covers only l9-meta-injector and l9-constellation-topology. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:155]
- Under `executable_now`, C3 fails the `required_decisions_decided` gate. [ceg-match:executable_now]

Q8
- CEG and EIE have not agreed a joint withdrawal wire form for relationship evidence (DQ-3). [repo:ceg/docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md:94]
- `relationship_merge_query` uses MERGE with `ON CREATE SET` only, so an existing edge comes back untouched and there is no withdrawal path. [repo:ceg/engine/sync/generator.py:1409-1426]
- EIE's retraction wire covers node fields only (`withdrawn_fields`), not relationships. [repo:eie/app/engines/retraction_wire.py:33-37]
- CEG and EIE own it jointly. The next step is a v0 wire proposal to EIE. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]
- Under `executable_now`, C1 fails the `required_decisions_decided` gate. [ceg-match:executable_now]

Q9
- CEG creates a per-type uniqueness constraint on `(_tenant, evidence_ref)`, which requires Neo4j Enterprise 5.7 or later. [repo:ceg/engine/handlers.py:5636-5642]
- If the constraint cannot be created, sync raises an ExecutionError ("could not enforce evidence identity … nothing written") and writes nothing. [repo:ceg/engine/handlers.py:5638-5645]
- The endpoint nodes must already exist under the tenant, because relationship sync creates no nodes. [repo:ceg/engine/handlers.py:5619]
- Each batch is all-or-nothing in one transaction. A batch with defects is refused with nothing written. [repo:ceg/engine/handlers.py:5612-5666]

Q10
- To reproduce an evaluation from the response alone, a consumer would need the echoed request `query_id`, the served DomainSpec version and digest, and the effective weights. [repo:ceg/docs/evolution/M4-REVOPS-ENABLEMENT.md:51]
- A19 also lists frozen graph or fixture identity, query parameters, effective flags, relevant time and source references. [repo:ceg/docs/evolution/M3-CONTEXTUAL-ACTION-INTELLIGENCE.md:96]
- The response mints a fresh `query_id` (`q_<12 hex>`) on every call instead of echoing the request's. [repo:ceg/engine/handlers.py:1984]
- `scoring_meta.weights_used` echoes request overrides only, not the effective weights. [repo:ceg/engine/handlers.py:1827]
- The response omits `contract_version`, `domain_spec_version`, `model_version`, `projection_version` and `domain`. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:94-101]
- The response omits any spec hash and the flag set. [repo:ceg/docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:113]
- There is no batch or snapshot id for graph identity. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114]

Q11
- Scoring marks relationship evidence stale when its `expires_at` has passed, is unparseable or has no timezone. [repo:ceg/engine/scoring/graph_evidence.py:162-184]
- A stale-write guard exists behind `sync_provenance_precedence_enabled`. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121]
- CEG cannot withdraw or retract relationship evidence today. [repo:ceg/engine/sync/generator.py:1409-1426]
- There is no graph-level unlink or retirement on sync (GR-7). [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:92]
- For the snapshot, a revision requires a new snapshot in a fresh database. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]

Q12
- C3's readiness is missing evidence. [ceg-match:strategic_unblock]
- C3's effort_efficiency is missing evidence. [ceg-match:strategic_unblock]
- C0's readiness is also missing evidence. [ceg-match:strategic_unblock]
- C3's downstream_reach is known but 0, so the graph records nothing C3 delivers or unblocks. [ceg-match:strategic_unblock]
- C3's readiness stays unknown while a required decision is undecided. [repo:ceg/runtime-pack-spec readiness expression]
- The S4 leverage result is missing evidence. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:161]
- The DN-D1 decision is not recorded. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:117]

Q13
- C0 is eligible: rank 1, score 0.25. [ceg-match:executable_now]
- C2 is eligible: rank 2, score 0.167. [ceg-match:executable_now]
- C1 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- C3 is excluded by the failed gate `required_decisions_decided`. [ceg-match:executable_now]
- The Pareto front is C0 and C2. [ceg-match:executable_now]

Q14
- By downstream_reach, C1 and C2 tie at 0.333 (one capability each). [ceg-match:strategic_unblock]
- C0 and C3 tie at downstream_reach 0. [ceg-match:strategic_unblock]
- Partial order by downstream capability: {C1, C2} above {C0, C3}. [ceg-match:strategic_unblock]
- The weighted score ranks C0 first (0.25) only because its declared effort of 0 gives effort_efficiency 1.0. [ceg-match:strategic_unblock]
- The weighted ranks are C1 2, C2 3 and C3 4, with C1 and C2 tied at 0.167. [ceg-match:strategic_unblock]
- The Pareto front is C0, C1 and C2. [ceg-match:strategic_unblock]
- C3 has insufficient evidence: readiness and effort are unknown, and its value is conditional on S4 and DN-D1. [ceg-match:strategic_unblock]

Q15
- C3's value is conditional on the S4 measurement. If S4 shows no demonstrated leverage, Track C (and Track E) stop for the L9 domain. [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138]
- The dependency order shows S4 "no" leading to "no Track C/E for L9". [repo:ceg/docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:142-145]

SOURCES
- /home/user/s4work/arms/QUESTIONS-ARM.md
- /home/user/s4work/src/ceg (docs/campaigns, docs/evolution, engine)
- /home/user/s4work/src/gate (docs/contracts, constellation-gate/src/constellation_gate/routing)
- /home/user/s4work/src/eie (tests/contracts, config/contracts, app/engines)
- /home/user/s4work/src/topology (grep only)
- /home/user/s4work/src/meta (grep only)
- /home/user/s4work/bin/arm-ceg-match (executable_now, strategic_unblock)
- /home/user/s4work/runtime/tests/fixtures/design_packs/l9-org/spec.yaml

TOOL_CALLS: 32
