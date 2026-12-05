<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, census, evidence, reconciliation]
owner: engine-team
status: active
/L9_META -->

# Evidence census — CEG-DOMAIN-NEUTRAL-DOGFOOD (Phase 0)

**Baseline:** CEG `main` `7e7911e` (#665). Read-only discovery lanes D1–D6 ran on 2026-12-04.
Every claim is either `verified` (with a path:line, test id or PR) or marked *inferred*.
Nothing here re-runs or re-asserts a closed campaign's tests.

**Disposition vocabulary**

| Disposition | Meaning |
|---|---|
| `already-satisfied` | Works on `main` with shipped defaults |
| `configuration-only` | Works with a domain pack and/or flags turned on in tests; no engine change |
| `generic-repair` | Needs a domain-neutral engine change, routed separately |
| `external-dependency` | Needs another owner's decision or work |
| `deferred` | Not needed before demonstrated utility |

## A. Reconciliation of campaign records (D1)

The closed campaigns stay closed. This table corrects records only by citation; the closed
documents are not edited.

| Item | Source | Disposition | Owner | Next step |
|---|---|---|---|---|
| M3 A01–A17, A19, SYNTH-LP | AG-SLICE-1/EVIDENCE.md:54-69, AG-04/EVIDENCE.md:32,106, #649, #651, #652 | closed | — | — |
| M3 A18 (honest explanation) | M3-CONTEXTUAL-ACTION-INTELLIGENCE.md:69, #653 | partially-closed: holds only with the four AG-04R flags on | operator | activation decision |
| GAP-1, GAP-2, GAP-3, GAP-5 | AG-04R/EVIDENCE.md:59 | closed behind default-off flags | — | activation decision |
| **GAP-4** evaluation coordinates | AG-04/GAPS.md:90-108; M4-REVOPS-ENABLEMENT.md:49-54; `engine/handlers.py:1984` mints a fresh `query_id` | **open**, carried to M4 | match response-contract owner, with the consumer | see the dependency order |
| A20 Gate leg | M3:70 | open: handler-only | CEG plus the rail owner | after GAP-4 |
| A21 Odoo leg | M3:71 | open | nightly deep plan (#650) | — |
| A22 | AG-04/EVIDENCE.md:184 | no recorded ruling found | M3 campaign CTO | record the ruling |
| M2-L0..L7, L3-8 | CLOSE.md:36-42, :97-100 | closed | — | — |
| **M2-L5B** conflict carrier v1 | CLOSE.md:91 says open | **CEG side closed on `main` by #664 (`576b2df`)**: accepted by the CEG CTO, implementation verified (M2-L5B/EVIDENCE.md); joint CEG/EIE admission pending authoritative confirmation (operator D10 = B: EIE D16 was never ruled); EIE emitter #544 | operator (flags), joint rail | rail hand-off (M2-L5B/EVIDENCE.md:148-175) |
| **M2-L8** Louvain tenant isolation | CLOSE.md:92 says open | **closed on `main` by #665 (`7e7911e`)**; tests L8-1, L8-5 | — | — |
| **M2-L8** edgeless `communitymatch` delta | CLOSE.md:93 says open | **closed by #665**: measured, fixed behind `communitymatch_singleton_as_unknown_enabled` (M2-L8/EVIDENCE.md:60-95) | pack policy | activation decision |
| M2-L8 leftovers | M2-L8/EVIDENCE.md:208-223 | open: nodeSimilarity tenant crossing; production GDS version unknown; singleton knownness | CEG engine team | own lanes; not on this campaign's path |
| **M2-L9 / DQ-3** relationship-evidence withdrawal | CLOSE.md:94 | **open**. `relationship_merge_query` (now `engine/sync/generator.py:1409`; CLOSE.md cites the pre-#664 lines 1369-1386) is MERGE-only with `ON CREATE SET`. `expires_at` is honoured at `engine/scoring/graph_evidence.py:163-184`. EIE's retraction wire covers node fields only (EIE `app/engines/retraction_wire.py:1-40`). | CEG and EIE jointly | v0 wire proposal to EIE |
| G3-1..5 | CLOSE.md:95 | open; record outside the repository | M2 CTO with EIE | — |
| M2-P01..P08 exit rows | CENSUS (M2).md; CLOSE.md:74 | not claimed | — | — |

**Stale records (cited here, not edited):**

- CLOSE.md:91-94 (M2-L5B and M2-L8 merged after the close);
- M2 CENSUS.md:306 ("pending EIE D16");
- M2-ADAPTIVE-GRAPH-INTELLIGENCE.md:80;
- docs/evolution/README.md:15 and :113, which still name the closed M2 campaign as current.

Lanes #664 and #665 call themselves campaign "CEG-M2B-EVIDENCE-INTEGRITY"
(M2-L8/SPEC.md:11; FEATURE_GATES.md:221, :3351). That campaign has no START_HERE or CLOSE of
its own, so it was never formally set up (*inferred*). **Resolved by operator decision D3
(2026-12-04):** both lanes are folded into this campaign as closed lanes; the close record is
[M2B-CLOSE.md](M2B-CLOSE.md). The closed M2 folder is not edited.

**Sealed pack:** `pack/ceg-revops-cto-pack-v2.zip`. `sha256sum -c` from the pack directory
returned `OK`. It holds 17 entries, including the internal `MANIFEST.sha256` (14 files). It is
unchanged by this campaign.

## B. Capability census (D2, D4)

Gate-routed CEG actions are `match`, `sync`, `outcomes`, `resolve`, `health-assess` and
`score` (`engine/spec.yaml:51-57`). `admin`, `enrich` and `health` are not routed.

| # | Generic capability | Implementation (verified) | Route | Disposition for an organizational domain |
|---|---|---|---|---|
| 1 | Entity evaluation | `engine/gates/compiler.py`, `engine/scoring/assembler.py` (knownness `:293-330`), `handle_match` `engine/handlers.py:1430` | `match` | already-satisfied |
| 2 | Relationship reasoning | Spec-authored traversal patterns `engine/traversal/assembler.py:167-194` (bounded `*1..N`, `max_hop_hard_cap` 10); one-hop outbound traversal gate `engine/gates/compiler.py:883-935` | `match` | configuration-only, when candidate-anchored. A pattern cannot be pinned to a request subject X (`assembler.py:102-108`). |
| 3 | Contextual action evaluation | AG fixture `tests/fixtures/action_graph/action-proof/spec.yaml`; A01–A16 real-Neo4j | `sync` → `match` | already-satisfied (A01–A16); explanation rows need flags → configuration-only |
| 4 | Impact analysis | Batch scalar only, `engine/gds/scheduler.py:1726-1771` (admin/cron) | none for a subject | **configuration-only** for "impact of each candidate" (candidate-anchored bounded traversal + scoring). **generic-repair** for "impact set of a subject X". |
| 5 | Evidence-gap discovery | `engine/sync/row_contract.py:203-206`; `missing_evidence` `engine/handlers.py:1074-1133`, `:1237`; `engine/scoring/evidence_priority.py` | `match`, `score`, `health-assess` | configuration-only (`match_consumer_knownness_missing_evidence_enabled`, `match_consumer_evidence_refs_enabled`). `health-assess` analyzes caller-supplied data, not the graph (`engine/health/api.py:104`). |
| 6 | Adaptive inference | `engine/feedback/graph_inference_trigger.py:992`; registry has CRM rules only (`inference_rule_registry.py:206-506`); no pack-supplied rules (ADR-112) | inside `sync`, all flags off | generic-repair + external-dependency. **Deferred**: not needed for S1–S3. |
| 7 | Outcome evaluation | `handle_outcomes` `engine/handlers.py:4668`; requires `match_id` and `candidate_id` (`:4673-4674`); `RESULTED_IN` hard-coded (`:4137`, `:4280`); global per-tenant `DimensionWeight` (`engine/feedback/score_propagator.py:118`) | `outcomes` | configuration-only, **if** the intervention was chosen from a recorded `match`. Hard-coded edge type is a known ADR-112 deferral. |
| 8 | Contextual views | `match_explanation` via `engine/causal/serializer.py:47` (depth ≤ 2, causal edges only, `engine/handlers.py:1903-1920`) | side effect of `match` | V3/V4/V5-per-row: configuration-only. Subject-anchored V1/V2 beyond one hop: generic-repair (`engine/config/schema.py`, Ask First). Response-only reproducibility: blocked by GAP-4. |

**Generic-engine deficiencies, recorded, not yet justified for repair:**

| Id | Deficiency | Evidence | Needed for S1–S3? |
|---|---|---|---|
| GR-1 | No subject-anchored bounded reachability or impact query | `engine/gates/compiler.py:925`; `engine/traversal/assembler.py:102-108` | No: candidate-anchored traversal suffices; Topology `impact` exists as an external baseline |
| GR-2 | No objective-conditioned subgraph view action | `engine/handlers.py:1904-1920` | No |
| GR-3 | Explanation catalog never wired (`engine/config/explanations.py:35,50` has no runtime caller) | D2 | No |
| GR-4 | Traversal gate is one hop, outbound only; edge predicates gated by `buyer_line_identity_enabled` | `engine/gates/compiler.py:920-926`; `engine/config/settings.py:509` | Possibly. S1 must model edge direction so that required gates are outbound. |
| GR-5 | No pack-supplied inference rules | `inference_rule_registry.py:206-506`; ADR-112 | No (deferred) |
| GR-6 | Outcomes bound to `match`; `RESULTED_IN` hard-coded | `engine/handlers.py:4137`, `:4673-4677` | No for S1–S3; constrains S5 |
| GR-7 | No graph-level unlink or retirement on sync | AG-SLICE-1/EVIDENCE.md; `engine/sync/generator.py:1409-1426` | No: snapshot is frozen |

**ADR-112 vocabulary findings (not on this campaign's path; route to the domain-neutrality
owner):**

- `DecisionPolicy` hard-codes `revenue`, `margin`, `risk` and `capacity` (`engine/config/schema.py:1525-1533`). *Inferred* unreachable.
- CRM inference rules sit in tension with ADR-112 R02.
- `health` commercial mode exists but is off by default (`engine/health/api.py:139-155`).

## C. Projection lifecycle census (D3)

**Snapshot path (configuration-only, verified end to end in source; not yet executed):**

1. Pack validation: `tools/validate_domain.py --complete` (`docs/runbooks/domain-pack-publish.md:21-31`).
2. Active pack in a test pack root. Dormant packs are withheld (`engine/config/loader.py:981-1001`).
3. `init_schema` (`engine/handlers.py:3811`).
4. Node `sync` (`engine/sync/generator.py:458-503`).
5. Relationship-evidence `sync` (`engine/handlers.py:5601-5677`): per-type
   `(_tenant, evidence_ref)` constraint, one transaction per batch, read-back compare,
   Enterprise 5.7+.
6. Off-engine read-back query by label and type.

The only gap is snapshot identity: there is no batch or snapshot id. It is handled off-engine
with a digest manifest in the lane evidence.

**Continuous maintenance (Track C, not on the S1–S3 path):**

| Concern | Exists | Missing |
|---|---|---|
| Currentness | Stale-write guard behind `sync_provenance_precedence_enabled` (`engine/sync/generator.py:169-199`); `expires_at` in scoring and GDS; in-memory `ProjectionStore` revision check (`engine/sync/projection.py:73-76`), no handler caller | Durable per-entity revision; an as-of snapshot marker |
| Scope-aware completeness | Child-sync stale-line delete only (`engine/sync/generator.py:622-637`) | "Absent from scope means retire" for nodes and edges; scope declaration |
| Multi-source | Two-writer provenance (`engine/sync/generator.py:654-775`) | N-source precedence; per-source scope |
| Atomic reconciliation | One batch is one transaction | Multi-batch / snapshot transaction; parent-revision compare-and-set |
| Retirement | Enriched scalar withdrawal behind a flag (`engine/sync/generator.py:323-363`) | Node and edge tombstones; relationship withdrawal (M2-L9) |
| Restoration | Pack rollback; in-memory `ProjectionStore.rebuild_from` | Durable restore-to-revision |

**IdeaOS hydration (R05 BLOCKED, ADR-112:57-64): harvest analysis only.**

| Mechanic | Location | Reusable generically? |
|---|---|---|
| Canonical JSON digest | `engine/sync/idea_portfolio.py:251-256` | Yes |
| Revision chain | `engine/sync/idea_portfolio.py:336-348` | Mechanism yes; namespace and envelope are IdeaOS-specific |
| Lock-then-compare-and-set state node | `engine/sync/idea_portfolio.py:453-484` | Yes, once `STATE_LABEL` and `DOMAIN_ID` (`:28-31`) are parameterized |
| Idempotent replay | `engine/sync/idea_portfolio.py:479-480` | Yes |
| Whole delta in one transaction | `engine/sync/idea_portfolio.py:475-516` | Yes |
| Uniqueness precondition check | `engine/sync/idea_portfolio.py:439-450` | Yes |
| Snapshot provenance on the state node | `engine/sync/idea_portfolio.py:456-460` | Yes; this is exactly the snapshot identity the generic path lacks |
| Assertion, facet and lifecycle models; facet MERGE blocks | — | No: IdeaOS semantics |

These mechanics are the natural inputs to the Track C atomic-reconciliation lane. They are not
activated and not relocated by this campaign.

## D. Cross-owner census (D5, D6)

| Item | State | Owner | Blocks S1–S3? |
|---|---|---|---|
| GAP-4 | open (§A) | match response-contract owner | No. S3 uses a caller-side reproduction record, which A19 found sufficient (M3:99). It is recorded as a limitation. |
| M2-L9 / DQ-3 | open (§A) | CEG and EIE jointly | No. The snapshot asserts no relationship withdrawal. It is recorded as a limitation. |
| Conflict carrier | CEG side accepted and verified; joint admission pending authoritative confirmation (operator D10 = B); activation pending | operator | No |
| EIE knowledge-gap / specialist path | **does not exist.** EIE actions are `enrich`, `enrichbatch`, `converge`, `discover`, `writeback`, sweeps and `observed-association-ingest` (EIE `app/engines/handlers.py:2107-2114`). The only shipped spec is plasticos; the prompt is industry-framed (EIE `app/engines/field_classifier.py:387`). | EIE | No. Blocks obligation 5 only. |
| Gate transport for a new tenant | Configuration only: Gate `config/node_registry.yaml:21-65`, `L9_KEY_ALLOWED_ACTIONS_JSON`. GATE-KEY-01 blocks staging and prod (`.claude/rules/system-state.md`). | operator | No: S1–S3 are local and test only |
| A20 Gate leg | open | CEG plus the rail owner | No |
| World-model ownership (Topology ADR-0041 / ADR-0021) | Memory is the realizer today; CEG has no Topology consumer | Topology, Memory, CEG | No: S2 reads published artifacts under Option A. See [DECISION-WORLD-MODEL-OWNERSHIP.md](DECISION-WORLD-MODEL-OWNERSHIP.md). |
| Topology Packet coverage of CEG | The on-disk packet `l9-meta-injector/docs/evidence/11-20-26/l9-topology-packet/` covers only `l9-meta-injector` and `l9-constellation-topology` (verified: `payload/repository-records.json`) | S2 lane (read-only compile) | S2 must compile CEG first |
| Topology ADR-0041 index and code drift | `ADR_INDEX.md:49` says Proposed; `publication/scope_observation.py:51-66` reconciles prior state | Topology owner | No |

## Status at `925dff389`, 2026-12-05

Appended; the rows above are the Phase 0 record and are not edited. Each line cites the closing
PR, or the current-`main` code that still shows the deficiency.

| Id | Status | Evidence |
|---|---|---|
| GR-1 | Open. No finding pulls it. | Still no subject-anchored reachability or impact action: the handlers are `match`, `sync`, `admin`, `outcomes`, `resolve`, `health*`, `enrich`, `score*` (`engine/handlers.py`); the traversal gate is candidate-anchored (`engine/gates/compiler.py:883`). |
| GR-2 | Open. No finding pulls it. | Still no objective-conditioned subgraph view; contextual explanation is the `match` side effect `match_explanation` (`engine/handlers.py:2495-2511`). |
| GR-3 | **Closed** (#693, #694) | The catalog is rendered onto match rows behind `match_explanation_catalog_enabled` (#693), with one action semantics, `engine.config.explanations.recommended_actions` (#694). |
| GR-4 | **Closed: not needed** (#696) | The traversal gate stays one hop. No pack or finding is blocked; the reopen design is recorded in [lanes/GR4/CLOSE.md](lanes/GR4/CLOSE.md). |
| GR-5 | Open. No finding pulls it. | Inference rules are still in-code only, registered by `@register_inference_rule` (`engine/inference_rule_registry.py:86-105`); ADR-112 deferral unchanged. |
| GR-6 | Open. No finding pulls it. | `RESULTED_IN` is still hard-coded in outcome recording (`engine/handlers.py:4705`). |
| GR-7 | **Edge half closed** (#666); node half open, waiting on Track C | Relationship withdrawal marks one `(_tenant, type, evidence_ref)` edge `_withdrawn`, nothing deleted (`engine/sync/generator.py:1153-1156`, `:1525`), behind `relationship_withdrawal_enabled`. Node retirement is a Track C lifecycle mechanism ([DEPENDENCY-ORDER.md](DEPENDENCY-ORDER.md), Track C). |
| M2-L9 (§D) | **Closed CEG-side** (#666, `2760b2fb`) | EIE ACCEPT-WITH-CHANGES recorded (EIE #558, EIE main `eae69ce6`). The EIE side is EIE #548 (`9e6562f3`). Activation order: CEG's flag before EIE's (`.claude/rules/system-state.md`, Pending Operator Actions). |

The campaign's match capabilities are default-off flags; [`docs/runbooks/match-intelligence-profile.md`](../../runbooks/match-intelligence-profile.md)
enables them together (#698).

## Status at `2b69f9a68`, 2026-12-05 (later)

Appended; earlier rows and sections are not edited.

| Id | Status | Evidence |
|---|---|---|
| GR-1 | **Closed** (#706) | The `subgraph` action: a subject-anchored, bounded breadth-first read over ontology-declared edge types, tenant-scoped, skipping withdrawn edges; behind `subgraph_read_enabled` (default off). Registered, not deployed (allowlist and Gate approval pending). |
| GR-2 | **Closed** (#706) | The objective-conditioned view is the same `subgraph` action with an Objective subject (`docs/FEATURE_GATES.md`, "Subgraph read"). |

