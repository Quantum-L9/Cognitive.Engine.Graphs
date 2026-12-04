<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm answer, run ii-3 (verbatim final report)

Q1
- EIE pins one CEG revision, `CEG_REVISION = "f356d574e0d0fb433f0ea8459457823e9a1d7d72"`, together with the specimen `tests/fixtures/design_packs/plasticos/spec.yaml`. [eie:tests/contracts/ceg_revision.py:14-15]
- EIE's copy of that specimen (`tests/fixtures/ceg/plasticos.spec.yaml`) must match the pinned revision's bytes. [eie:tests/contracts/ceg_revision.py:3-7]
- EIE CI checks out a "pinned Cognitive.Engine.Graphs peer". [eie:.github/workflows/ci.yml:450-453]
- EIE holds no DomainSpec schema-version pin. Its re-pin means bumping `CEG_REVISION` and regenerating the byte pins produced by `scripts/check_domain_compatibility.py`. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- CEG publishes the DomainSpec JSON Schema contract at `docs/contracts/data/models/domain-spec.schema.json`, versioned by `DOMAIN_SPEC_SCHEMA_VERSION = "1.5.0"`. Consumers pin it by version and sha256. [ceg:engine/config/domain_spec_schema_version.py:14-17,35]
- The semantic compiler is a named consumer pinning DomainSpec schema 1.4.0 (sha256 9205595c…). It needs a re-pin to 1.5.0 (sha256 c02b82ac…). It is not one of the five checkouts. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:52]
- Gate consumes CEG through the TransportPacket wire format and Gate action ownership. This is locked in BIDIRECTIONAL_CONTRACT_LOCK and has no version pin of CEG. [gate:docs/seam-audit/2026-09-02/BIDIRECTIONAL_CONTRACT_LOCK.yaml:1-6]
- Gate's live-seam nightly checks out CEG `main`, not a pinned revision. [gate:.github/workflows/live-seam-nightly.yml:98-103]
- Gate's `sync` route defers to "CEG's frozen contract" as authoritative for the payload and `line_provenance`. [gate:docs/contracts/sync-route.md:10-14]
- CEG has no Topology consumer. The only Topology mention in CEG is a repository list. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45-46]
- The Topology Packet shows no cross-repository relation into or out of CEG: upstream and downstream impact list no affected repositories. [topology:impact --entity repo:Quantum-L9/Cognitive.Engine.Graphs]
- No Meta-Injector or Topology consumer contract of CEG was found. [topology:query-claims --subject repo:Quantum-L9/Cognitive.Engine.Graphs]

Q2
- Gate-routed (advertised) CEG actions: `match`, `sync`, `outcomes`, `resolve`, `health-assess`, `score`. [ceg:engine/spec.yaml:51-57]
- Handler actions that are not Gate-routed: `admin`, `health`, `healthcheck`, `enrich`. [ceg:engine/handlers.py:5683-5693; ceg:engine/spec.yaml:36-40]
- `enrich` is never advertised because Gate owns that name for EIE. [ceg:engine/spec.yaml:36-38]
- `admin`, `health` and `healthcheck` are operator or probe surfaces and are never advertised. [ceg:engine/spec.yaml:39-40]
- `score` is operator-only and off by default (`REMOTE_SCORE_ENABLED=false`). It needs tenant `score:read`. [ceg:engine/spec.yaml:45-50]

Q3
- Required payload keys: `match_id`, `candidate_id`, `outcome`. [ceg:engine/handlers.py:4673-4675]
- `outcome` must be `success`, `failure` or `partial`. [ceg:engine/handlers.py:4677-4682]
- An optional `outcome_id` is the replay or idempotency key when `outcome_idempotency_enabled` is on. [ceg:engine/handlers.py:4688-4691]
- Optional fields: `value`, `fingerprint`, and `query_entity_id` (used for preference history). [ceg:engine/handlers.py:4696,4712-4713,4352]
- The tenant must pass access and the `outcomes` capability check. [ceg:engine/handlers.py:4671,4685]
- The link to the evaluation is the caller-supplied `match_id`, stored as a property on the outcome node. No edge is created to a match node. [ceg:engine/handlers.py:4122]
- A `RESULTED_IN` edge goes from the candidate node (`entity_id = candidate_id`) to the outcome node. It is created only if the candidate exists and causal validation permits it. [ceg:engine/handlers.py:4134-4137,4280-4283]
- `RESULTED_IN` is hard-coded (GR-6). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:91]
- The match response carries no `match_id` field, only a freshly minted `query_id`. [ceg:engine/handlers.py:1981-1992]

Q4
- M2-P02 ("contrary, expired or withdrawn support stops influencing current evaluation"): its relationship-evidence leg. [ceg:docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md:56; ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:177]
- M5-P05 (withdrawn support stops influencing the result). [ceg:docs/evolution/M5-CROSS-DOMAIN-INTELLIGENCE.md:57]
- M6-P05 (evidence withdrawal recovers to the required evaluation state). [ceg:docs/evolution/M6-COLLABORATIVE-REVOPS-PLATFORM.md:55]
- M4 workflows that claim continuous adaptation, which must prove withdrawal. [ceg:docs/evolution/README.md:54]
- Track C, the continuous world model. The DQ-3 joint decision feeds C, and relationship withdrawal is a listed missing retirement mechanism. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:22; CENSUS.md:125]
- Operator obligation 4, evidence lifecycle (withdrawal and staleness). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:46]
- Acceptance-matrix readiness row "Relationship withdrawal: not ready (M2-L9)". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:53]
- It would remove the M2-L9 limitation stated for the S3–S5 snapshot proof. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:107]

Q5
- M4-P03 and M4-P06 depend on GAP-4. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:54]
- M4-P06 requires reproducing the original evaluation from frozen evidence and graph/spec/model/policy versions. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:71]
- The A20 Gate leg is open and sequenced "after GAP-4". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:38]
- It would unblock response-only reproducibility of contextual views. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:80]
- It would move "Evaluation coordinates" from "not ready". [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:52]
- It would remove the dependency on a caller-side reproduction record (request, flags, effective weights, `served_revision`). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- It would remove the inability to detect a spec swap between the two calls. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:106]
- For the dogfood campaign it blocks nothing; it only strengthens S3 reproducibility (OD-4). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:56]

Q6
- No. CEG has no subject-anchored bounded reachability or impact query (GR-1). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]
- A traversal pattern cannot be pinned to a request subject X: parameters are forbidden in patterns. [ceg:engine/traversal/assembler.py:106-108]
- What exists instead: candidate-anchored, spec-authored bounded traversal (`*1..N`, `max_hop_hard_cap` 10) inside `match`. [ceg:engine/config/settings.py:294; CENSUS.md:74]
- A one-hop, outbound-only traversal gate. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:89]
- A batch scalar impact score (causal-chain `causal_influence_score`) run from GDS admin or cron, not on request for a subject. [ceg:engine/gds/scheduler.py:1726-1745; CENSUS.md:76]
- Topology `impact` exists as an external baseline. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:86]

Q7
- Cross-owner decision DN-D1 / OD-3 (who realizes the world model) is only Proposed and advisory. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:13,117]
- Track C's entry condition requires S4 leverage demonstrated and DN-D1 recorded by its owners. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:34]
- Topology ADR-0041 and ADR-0021 assign downstream realization to Memory and remain in force. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:30,42]
- The Topology Packet carries no `scope_coverage_records`, so absence cannot be read as retirement. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:63-69]
- ADR-0041's status is inconsistent (Accepted vs Proposed in the index). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:52-53]
- The `reconcile_scope` implementation drift needs a decision by the Topology owner. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:54-61,113]
- CEG has no Topology consumer today. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:45]
- CEG lacks these lifecycle mechanisms: durable per-entity revision, as-of snapshot marker, scope declaration with retire-on-absence, N-source precedence, multi-batch atomic reconciliation, node and edge tombstones, relationship withdrawal (M2-L9), and durable restore-to-revision. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:119-126]
- There is no snapshot or batch identity in the generic sync path. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:114]
- S4 leverage has not been demonstrated: S1–S5 have not started. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/ACCEPTANCE-MATRIX.md:66-73]

Q8
- There is no agreed withdrawal wire form for relationship evidence. That is a joint CEG and EIE decision (DQ-3); the next step is a v0 wire proposal to EIE. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46]
- `relationship_merge_query` is MERGE-only with `ON CREATE SET`: an existing edge is returned untouched. [ceg:engine/sync/generator.py:1409-1426]
- A different payload under the same `evidence_ref` is refused, and there is no retract or delete path. [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md:177]
- EIE's retraction wire covers node fields only: `withdrawn_fields` on a node sync row, plus `op: retract` for inference outputs. [eie:app/engines/retraction_wire.py:16-38]
- That EIE wire is inert while `L9_GRAPH_RETRACTION_ENABLED` is off. [eie:app/engines/retraction_wire.py:9]
- M2-L9 is listed as open in the M2 close. [ceg:docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md:94]

Q9
- Relationship-evidence sync first creates a per-type uniqueness constraint on `(_tenant, evidence_ref)`, which requires Neo4j Enterprise 5.7+. [ceg:engine/handlers.py:5633-5645]
- If that is unmet, sync raises `ExecutionError` ("could not enforce evidence identity … nothing written"), and no rows are written. [ceg:engine/handlers.py:5638-5645]
- Endpoint nodes must already exist under the tenant; no node is created. [ceg:engine/handlers.py:5617-5618]
- If precheck defects are found, the batch is refused with `ValidationError` and nothing is written. [ceg:engine/handlers.py:5663-5668]
- A read-back mismatch raises `_RelationshipNotRecordedError`; the write is retried once. [ceg:engine/handlers.py:5655-5661]

Q10
- Needed: the echoed request `query_id`. Today a new `q_<12 hex>` is minted per call. [ceg:engine/handlers.py:1984]
- Needed: effective weights. Today `scoring_meta.weights_used` echoes only request overrides. [ceg:engine/handlers.py:1826-1827; ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:51]
- Needed: served DomainSpec version and digest (served revision). Missing today. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:51]
- Needed: the flag set. Missing today. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:108]
- Missing today: `contract_version`, `domain_spec_version`, `model_version`, `projection_version`, `domain`. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:100-101]
- Missing from both the response and the bound query: the admitted request's `query_entity_ref`, `evidence_summary`, `governed_filters`, `policy_ref` and `field_dictionary_version`. [ceg:docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md:95-98]
- Present today: `status`, `candidates`, `query_id`, `match_direction`, `direction`, `total_candidates`, `execution_time_ms`, `scoring_meta` (with `weights_used`, `normalization_applied`, `raw_max` and `raw_min`), and `pareto` when present. [ceg:engine/handlers.py:1981-1994]

Q11
- Relationship evidence with a passed `expires_at` is marked stale; an unparsable or naive expiry also counts as stale. [ceg:engine/scoring/graph_evidence.py:163-170,184]
- Stale or conflicted observations contribute nothing to the evidence score. [ceg:engine/scoring/evidence_priority.py:233-234]
- Non-`observed` assertions, non-positive polarity, and edges missing `evidence_ref` or `source_ref` also contribute nothing. [ceg:engine/scoring/evidence_priority.py:231-236; graph_evidence.py:159-160]
- GDS projections exclude relationships whose `expires_at` is at or before `$as_of`. [ceg:engine/gds/scheduler.py:123-129]
- Only edges stamped with the relationship-evidence schema and tenant count as evidence. [ceg:engine/scoring/graph_evidence.py:15-17]
- Nodes have a stale-write guard behind `sync_provenance_precedence_enabled`. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:121]
- No relationship withdrawal or retirement exists; only expiry protects relationship evidence. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:46,125]

Q12
- The S4 claim-rule verdict: is leverage demonstrated over direct investigation? Not yet run. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:131-138]
- S3 evidence that graph-derived evaluation on an L9 snapshot is useful. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:103-104]
- The pre-registered intervention outcome metric for C3 (one per candidate). It is not yet fixed: S1 has not started. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:73-74]
- The independent verifier's baseline partial order, not yet recorded. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:64-67]
- DN-D1 recorded by its owners. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:34]
- A CEG lane plan for the lifecycle gaps. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:104-105]
- A Topology plan for coverage lowering (finding 3). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:106]
- Cost evidence: the lifecycle mechanisms C3 needs are unbuilt and uncosted. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:119-126]

Q13
- C0 is eligible: it depends on no cross-owner decision. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:39]
- C1 is excluded. The failed gate is the undecided DQ-3 joint CEG and EIE withdrawal decision; it is the documented example of C1 failing `executable_now`. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:85; CENSUS.md:149]
- C3 is excluded. The failed gate is the undecided DN-D1 / OD-3 ownership decision (Topology, Memory, CEG). [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:55]
- C3 also depends on the Topology successor ADR and the Memory owner's narrowing, neither recorded. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md:110-115]
- C2 is likely eligible. The GAP-4 lane is "independent, can start any time" and needs only an operator choice (OD-4), which blocks nothing. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/DEPENDENCY-ORDER.md:33,56]
- Caveat on C2: GAP-4's owner is "response-contract owner, with the RevOps consumer". Whether that counts as an undecided cross-owner decision is UNKNOWN. [ceg:docs/evolution/M4-REVOPS-ENABLEMENT.md:51]

Q14
- C1 > C0: C1 unlocks the M2-P02 relationship leg, M5-P05, M6-P05, M4 continuous-adaptation workflows, and an input to Track C. [see Q4]
- C2 > C0: C2 unlocks M4-P03, M4-P06, the A20 Gate leg, and response-only reproducibility. [see Q5]
- C3 ≥ C1 if both are realized: the C3 lifecycle includes relationship withdrawal (M2-L9) among its missing mechanisms. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:125]
- C1 and C2 are incomparable: they unlock disjoint sets.
- C2 and C3: insufficient evidence to order.
- C3 vs C0: C3 is above C0 only if S4 shows leverage; otherwise Track C stops. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138]

Q15
- C3. A negative S4 result ("no demonstrated leverage") stops Track C (and Track E) for the L9 domain. [ceg:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md:137-138; DEPENDENCY-ORDER.md:16-18,34]

SOURCES
- /home/user/s4work/arms/QUESTIONS-ARM.md
- /home/user/s4work/src/ceg (engine/, docs/campaigns/, docs/evolution/)
- /home/user/s4work/src/eie (tests/contracts/, app/engines/, config/contracts/, .github/workflows/)
- /home/user/s4work/src/gate (docs/contracts/, docs/seam-audit/2026-09-02/, .github/workflows/, constellation-gate/src/constellation_gate/routing/)
- /home/user/s4work/src/topology, /home/user/s4work/src/meta (grep only)
- /home/user/s4work/bin/arm-topology (inspect-packet, query-claims, impact)

TOOL_CALLS: 33
