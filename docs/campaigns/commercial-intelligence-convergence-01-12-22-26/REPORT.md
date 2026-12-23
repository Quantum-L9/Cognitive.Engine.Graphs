<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, commercial-intelligence-convergence, report, interoperability, qualification, evidence]
owner: engine-team
status: active
/L9_META -->

# Commercial intelligence convergence 01 — Phase 1 closure report

Campaign COMMERCIAL-INTELLIGENCE-CONVERGENCE-01, Phase 1 (interoperability hardening and defect
elimination), ordered by the founder on 2026-12-22 and run the same day. Scope: the existing
Odoo ⇄ Gate ⇄ CEG / EIE integration across five repositories. This phase added no capability and
published no release, tag or deployment; it read no production data and changed no production
system.

**Evidence classes used below.** *Running service*: real processes of two or more repositories
exchanging signed packets. *Contract*: one repository's tests run against another repository's
files or schema. *Fixture*: one repository's tests with stand-ins. A pass in one class is never
reported as a pass in another. *Held*: an IB-Odoo_19 pull request that is green and waits for the
founder's merge. On 2026-12-22 the founder had the held pull requests audited, had the findings
fixed, and then authorized the merge of the eleven that were audited; one is still held.

## 1. The qualified integration set

| Repository | Revision | Version |
|---|---|---|
| Constellation.Gate | main `2a6b9e5d5d300d7703aecbcec2cebabbbe4e4d54` | 1.3.2 |
| Cognitive.Engine.Graphs | main `7d8a01fad665bce884bdda4edcd2d8807efe62b7` | 2.5.2, PlasticOS pack 1.7.0 |
| Enrichment.Inference.Engine | main `15afb3cbe41ec435e7b003aac732fe6a53375986` | 3.1.0, cartridge 0.6.5 |
| Gate_SDK | locked at `5c1cfc2049b7d8d762d6a08289b465929d6f732e` in all four consumers | 1.3.4 |
| IB-Odoo_19 | Staging `6b6542c091f33519bb11722d5d82486f0952e128`, tree `63984ed4b53ec4c06a3cb4482e6b19fec98f2371` | gate 19.0.1.16.3, matching 19.0.3.9.5, enrichment 19.0.2.13.3, relationship publisher 19.0.1.0.4 |
| odoo-enterprise | `3225e0e80692b77e49e0bfe021aab0ee6f757b96` | the revision Odoo's nightly pins |

Gate_SDK's own main (`8cbbf01`, 1.4.0 prepared and untagged) is **not** part of the set. The pull
request that repaired the consumer rail (#861, main `4c50afd1`) and the one that carries this report
change documents and test harness only.

**What the Odoo results below ran on.** The Enterprise run is on exactly the tree in the table. The
consumer rail ran on tree `b4d11680dcaf4efaba4a9248840b1c712b28287a`, which differs from it in five
files: one addon file, `plasticos_relationship_publisher/models/association_outbox.py`, which the
rail does not reach, and documents and tests.

**Merged into Staging on 2026-12-22 after the audit:** #839, #842, #843, #844, #845, #846, #847,
#848, #849, #850 and #851. **Still held:** #852, the recovery of a sweep whose start was accepted but
never confirmed. It was opened after the audit began and was not audited.

Only this combination was qualified together. Tests that pass in one repository say nothing about
its compatibility with another revision of a peer.

## 2. Compatibility matrix

Every call goes through Gate with `constellation_node_sdk`; no repository holds a second client or
a peer URL (checked in all five; POS-INV-17).

| # | Caller → owner | Action | Identity and version rule | State in the set |
|---|---|---|---|---|
| 1 | Odoo → CEG | `match` | intake and facility ids are graph refs `res.partner:<id>` | Compatible, proven with a real Odoo server. A worker failure packet now raises with its class instead of being read as a reply (Odoo #843, #846). |
| 2 | Odoo → CEG | `sync` (graph-sync outbox) | Facility ids must be in the pack's `refnamespace` (`res.partner`, pack 1.7.0) | Compatible after Odoo #843/#846: the acknowledgement parser accepts the shapes CEG documents (`undeclared_properties` map, `taxonomy_unlinked*`, `withdrawals`). |
| 3 | Odoo → CEG | `outcomes` | `outcome_id` is the replay key; Gate header key per attempt | Compatible. The drain records each row before the next call (Odoo #847). Ships off (`plasticos.gate.outcome_mode`). |
| 4 | Odoo → EIE | `converge` v1 / v2 | exact cartridge pin; EIE serves 0.6.5 | Compatible after Odoo #843 reviews cartridge 0.6.5. The operator pins `plasticos.gate.converge_cartridge_version` in Phase 2. |
| 5 | Odoo → EIE | `enrichment-sweep`, `enrichment-sweep-results` | payload-level `idempotency_key`; EIE returns the same sweep for a repeated key | Compatible; refusals are now classified (Odoo #843). A start whose answer was lost is sent again under its own key (Odoo #852). Ships off. |
| 6 | Odoo → EIE | `observed-association-ingest` | key = request body + attempt; new key after a `retryable` or `refused` answer | Compatible after Odoo #844 and #849; EIE's and Gate's contract texts corrected (EIE #621, Gate #168). Ships off. |
| 7 | EIE → CEG | `sync` (entity rows, two-writer) | node id checked against the cartridge's `refnamespace` before sending | Compatible. EIE refuses an id outside the namespace itself (EIE #621). |
| 8 | EIE → CEG | `sync` `/v1/sync/transacted-with` and withdrawal rows | `evidence_ref` is the replay key | Compatible; exercised by the live seam, two-writer configuration. |
| 9 | CEG → EIE | `graph-inference-result` | CEG's only egress | Compatible; exercised by the live seam. Gate's documented production grant for CEG still names retired `enrich` (owner question, section 7). |
| 10 | Operator → CEG | `health-assess`, `score` | operator-only, Gate-routed | Not changed. `admin` (weight admission) has no Gate route (section 7). |

Cross-cutting rules verified in the set: tenant and actor come from the Gate-attested packet, never
from the payload; a caller names only the node and tenant its key proves (R8), which Odoo now obeys
(#851); Gate's idempotency cache is keyed on tenant, actor, action and the header key,
ignores the payload, holds every non-failure answer for 24 h and is process-local (documented in
Gate #165), so a caller must change the key to be evaluated again and Gate must run as one replica
until that cache is shared; a node at its concurrency limit now answers 429 `node_saturated`
instead of 500 (Gate #165); all three nodes lock SDK 1.3.4 at `5c1cfc2`.

## 3. Findings and dispositions

Disposition is one of: **Fixed** (verified), **Satisfied** (already true), **Invalidated** (by
evidence), **Blocked** (named owner).

**Seam and test signals**

| ID | Finding | Disposition | Where |
|---|---|---|---|
| F-01 | Gate's live seam nightly red: fixtures sent `fac-…` ids outside `res.partner` | Fixed | Gate #166 |
| F-02 | Same run: harness pinned cartridge 0.6.3 against EIE's 0.6.5 | Fixed: read from the EIE checkout | Gate #166 |
| F-03 | CEG deep plan red: 9 stale integration tests | Fixed | CEG #855 |
| F-04 | CEG's node-seam proof had never run (90 of 90 runs failed at startup) | Fixed: green on the pull request and on main | Gate #167, CEG #858 |
| F-05 | Gate's Docker rail used an id outside the namespace | Fixed | Gate #166 |
| F-23 | "Enterprise role-validator failure" in Odoo | Invalidated: expected output of a passing negative test | — |
| F-24 | Odoo Enterprise nightly red: 18 tests outside the intelligence modules | Fixed: all 18 pass in the combined run. The next nightly on Staging is the independent confirmation | Odoo #840, #841 |
| F-28 | EIE's gate-loop rail sent ids its own namespace check refuses | Fixed | EIE #623 |
| F-29 | CEG's Odoo consumer rail could not run: it assumed shared-secret signing, an older caller-record shape and an unauthenticated registry read | Fixed | CEG #861 |

**Producer and consumer contracts**

| ID | Finding | Disposition | Where |
|---|---|---|---|
| **F-30** | **Every call from a real Odoo server was refused 403 by a Gate that enforces its caller policy.** Odoo named the acting `res.users` id in `tenant.user_id`; since 2026-12-15 Gate binds every principal to the signing key (R8), and its documented record for Odoo grants none. | Fixed | Odoo #851 |
| F-31 | Odoo's wiring runbook named `L9_SIGNING_KEY` for ed25519 (Gate_SDK 1.3.4 refuses it and reads `L9_SIGNING_PRIVATE_KEY`) and omitted `L9_VERIFYING_KEY_ALGORITHMS_JSON` | Fixed. Same names in `docker-compose.yml` and `.env.example`: Blocked, protected files (founder) | Odoo #851 |
| F-06 | Odoo read a worker's failure packet as an ordinary reply | Fixed | Odoo #843, #846 |
| F-07 | Odoo had not reviewed cartridge 0.6.5, the only one EIE serves | Fixed | Odoo #843 |
| F-08 | Odoo refused acknowledgement shapes CEG documents, marking a committed write failed | Fixed | Odoo #843, #846 |
| F-10 | EIE sent ids outside the declared namespace and learned of it only from CEG's refusal | Fixed. The proposed reclassification of CEG's row refusals was withdrawn: auditor-owned tests pin the current behaviour | EIE #621 |
| F-11 | EIE's two peer pins were stale and owned by no binding | Fixed by the documented procedure. Automatic management: Blocked (l9-ci-core) | EIE #624 |
| F-12 | Gate's runbook policy lacked actions Odoo sends | Fixed | Gate #165 |
| F-13 | Node concurrency overflow answered HTTP 500 | Fixed: 429 `node_saturated` | Gate #165 |
| F-14 | Gate's idempotency key ignores the payload | Satisfied by design; documented with its consequence for callers | Gate #165, #168 |
| F-27 | Odoo re-sent an answered association under the same key, so Gate replayed the first answer for 24 h | Fixed | Odoo #844, #849; EIE #621, Gate #168 |

**Lifecycle correctness**

| ID | Finding | Disposition | Where |
|---|---|---|---|
| F-09 | A failed enrichment retry lost its attempt number, so later retries were answered from Gate's cache | Fixed | Odoo #842 |
| F-15 | EIE: v2 request answered v1-shaped; durable duplicate recomputes; `enrich-and-sync` skips the graph leg | First invalidated; second and third intended and documented. Consequence of the second: a duplicate converge can spend twice after a Gate restart | — |
| F-16 | CEG weight admission has no production route: Gate never routes `admin`, and no handler returns `recalculation_id` | Blocked (founder: choose the operator route) | — |
| F-17a | The match-outcome and association drains held one transaction across all their Gate calls: an error late in a run lost every recorded answer | Fixed | Odoo #847, #849 |
| F-17b | The graph-sync drain has the same shape | Blocked: ADR-017 states it as design (its owner) | — |
| F-17c | The shadow outcome drain rebuilt the same 50 rows for ever | Fixed | Odoo #847 |
| F-17d | Two retries of one failed match could both reach CEG | Fixed | Odoo #850 |
| F-17e | A sweep whose start timed out was stranded: a second sweep was paid for and the first one's results expired unread | Fixed, held | Odoo #852 |
| F-17f | A row that raises an unexpected error on every run blocks the rows behind it | Blocked: needs a new state rule (Odoo module owner) | — |
| F-26 | An enrichment run's failure record was not fully server-owned | Fixed | Odoo #845 |
| F-32 | An enrichment run's state, proposal and provenance were not fully server-owned | Fixed | Odoo #848 |
| F-33 | Concurrent first weight admissions on Neo4j 5.18.1 can leave an orphaned index that blocks every later admission (a server fault) | Fixed as detection: the refusal names the repair. Prevention needs a design change | CEG #860 |

**Efficiency and documents**

| ID | Finding | Disposition | Where |
|---|---|---|---|
| F-19, F-20, F-21 | Repeated cartridge validation, pack parsing and constraint creation | Fixed and measured (section 6) | EIE #622, CEG #856, #857, #859 |
| F-22 | EIE sends one Gate call per synced row | Measured and left as it is (section 6) | — |
| F-18 | Stale statements across the repositories | Fixed where the owner allows. Odoo ADR-138 is amended in #844. Blocked: EIE's frozen converge v2 contracts and Odoo ADR-008 (their owners amend them) | — |
| F-25 | #839 and #823 had no Enterprise runtime evidence | #839: Satisfied, run as part of its stack. #823: Invalidated, it changes documents, scripts and tests only | Odoo #842 stack |

## 4. Root causes of the earlier integration failures

- **Gate nightly live seam red (run 50983641895, 3 + 11 failures).** CEG's PlasticOS pack 1.7.0
  (#821) declared `refnamespace: res.partner`; Gate's seam fixtures still sent `fac-…` ids and
  pinned cartridge 0.6.3 while EIE served 0.6.5. Stale fixtures and a wrong pinned version in the
  harness. No validator, producer or consumer was wrong. Fixed in Gate #166 by sending graph refs
  and reading the cartridge version from the EIE checkout under test.
- **Why pack 1.7.0 merged unchecked.** CEG's `node-seam-acceptance` workflow had never started a
  job: 90 of 90 runs failed at startup because a public repository cannot call a reusable workflow
  in a private one. Fixed by Gate #167 (one entry script for the seam steps) and CEG #858 (check
  out Gate and run that script). The proof ran green on the pull request and on main.
- **CEG deep plan red (run 50999009564, 9 failures).** Nine integration tests still used ids and a
  refusal text from before pack 1.7.0. Stale tests, fixed in CEG #855.
- **"Enterprise runtime role-validator failure" in Odoo.** Not a failure: `VALIDATOR FAILED
  (roles)` is printed on purpose by the passing negative test `test_rejected_stage_is_not_success`.
  The nightly was red for 18 other tests outside the intelligence modules: 12 image tests broken by
  an upstream Odoo security fix that ignores `?mimetype=` (founder decision: accept the stored
  label, Odoo #840) and 6 logistics tests with test defects (Odoo #841).

## 5. Qualification evidence

**Running services.** The first three rows ran on the set in section 1; the fourth says where it differs.

| Rail | What ran | Result |
|---|---|---|
| CEG's Odoo consumer rail (`tests/e2e/constellation_odoo`) | A real Odoo 19 server, Gate enforcing its caller policy, EIE, CEG, Neo4j Enterprise, Postgres, Redis | **PASS**, all 20 mandatory checks, both match checks and the write-back proposal, first run at these commits. Odoo tree: see section 1 |
| EIE's gate-loop rail (ed25519) | EIE, Gate, CEG with pack 1.7.0 | **33 PASS, 0 FAIL**, 1 mitigated, 1 witnessed, 7 not run, first run. Not run: P09 (inconclusive race), P12 and owner-collision (not exercisable with static registration and one SDK), and four cases the rail runs only at one older CEG commit |
| Gate's live seam, in CEG's Actions (run 51175884075) | Gate `2a6b9e5d`, EIE `15afb3cb`, CEG `4c50afd1`, which is `7d8a01fa` plus the rail repair of #861 (test harness only) | **PASS** in both configurations: default 136 tests, two-writer 134 |
| Gate's Docker rail, default and two-writer | Gate `8fc4e218`, EIE `72a394a7`, CEG `7f157a88` | **PASS** in both. Not repeated on the last commits: they add one Gate sentence, EIE tests, and a CEG path only `admin` reaches |

**Odoo Enterprise runtime (real ORM and database, Gate stood in)**

| Run on the combined tree | Result |
|---|---|
| Install of the full module roster on the Enterprise fixture (`make install-smoke`) | PASS |
| `make runtime-test` for the five changed addons | **1,172 tests, 0 failed, 0 errors**: logistics 553, matching 237, web leads 170, enrichment 165, relationship publisher 47 |
| Changed Odoo-free test modules, on the set's tree | 969 passed, 82 skipped for want of the SDK or the peer checkouts; the two runs under Contract cover those |

**Contract**

- EIE's contract tests against the CEG checkout at `7d8a01fa`: 2,035 passed, none skipped. EIE's CI integration job against Gate `2a6b9e5d`: passed.
- Odoo's owner-schema and cartridge parity tests, against the CEG `7d8a01fa` and EIE `15afb3cb` checkouts: 10 passed, none skipped (they skip where those checkouts are absent, as in Odoo's CI).
- Odoo's Gate-client tests drive the real Gate_SDK 1.3.4, with a stand-in Gate that now applies Gate's caller rule: 156 passed on the set's tree.

**Negative paths, and where each is exercised with running services**

| Path | Exercised by |
|---|---|
| Unsigned, unknown or forged caller; self-registration; direct access to a worker | Odoo rail N1 to N5; live seam F2, F4a, F4b |
| Action outside the caller's grant; another node's or tenant's identity | Odoo rail G1 to G3; live seam F3 |
| Malformed request; expired deadline | Live seam F1, F5 |
| A row the graph refuses, with its reason carried back | Live seam F8; EIE rail P17 |
| Repeated idempotency key; replayed packet | Live seam F6, F7; Odoo rail B4; EIE rail P13 |
| Two writers, conflicting and unmapped | Live seam and Docker rail, two-writer |
| Worker or Gate down, then recovery; Gate restart | Live seam O1, O2; Docker rail; Odoo rail (restart) |
| An answer that is not a completed enrichment fails closed in Odoo | Odoo rail T2 |
| Identifier outside the namespace; wrong cartridge pin | Refused by running services when the stale fixtures sent them (section 4). As deliberate cases: contract and fixture tests only |
| Malformed worker reply; partial result; retry after a lost answer | Fixture and Enterprise runtime tests only |
| Live provider, real data, production load | Not covered: Phase 2 |

Repository-wide test suites were not run locally; each merged pull request passed its own
repository's CI.

## 6. Measured efficiency

Measured on this machine before and after each change; correctness tests unchanged.

| Change | Before | After | Activation |
|---|---|---|---|
| EIE #622: reuse the parse and validation of a published cartridge revision per identity (revision sha256, receipt and pointer digests) | warm load 24.4 ms; three loads per converge 71.6 ms | 0.68 ms; 2.2 ms. First load unchanged. | On (no flag: same bytes, same result) |
| CEG #856: confirm a request-path constraint once per database (30 s memo, 1024 entries) | 2 driver calls per relationship sync; keyed outcome 5.64 ms | 1 call; 3.51 ms | `constraint_ensure_memo_enabled`, default off |
| CEG #857: reuse the YAML parse of unchanged verified pack bytes; `handle_sync` loads the domain once | pack load 40–82 ms | 2.6–3.8 ms | `domain_pack_revision_parse_reuse_enabled`, default off (single load is unconditional) |

**One Gate call per synced row (F-22) was measured and left as it is.** On the EIE rail one converge
made two graph writes, the buyer row and one enriched child row, and took 0.51 s end to end. CEG
refuses a batch whole when one row is wrong, so sending rows singly is what keeps one bad row from
discarding the others. The cost at production volume is not known.

## 7. Blockers and decisions that are the owner's

| Item | Owner | What is needed |
|---|---|---|
| `docker-compose.yml` and `.env.example` in IB-Odoo_19 pass through only `L9_SIGNING_KEY`. An ed25519 Odoo needs `L9_SIGNING_ALGORITHM`, `L9_SIGNING_PRIVATE_KEY` and `L9_VERIFYING_KEY_ALGORITHMS_JSON` | Founder (protected files) | Approve the edit |
| Weight admission: Gate never routes CEG's `admin`, so no production route exists, and the id an operator must name is readable only by Cypher | Founder | Choose the route. Recommended: a Gate-owned operator action, after Phase 2 |
| Gate's documented grant for CEG names the retired `enrich` action, not `graph-inference-result`, CEG's only call | Founder / Gate | Correct the grant when the production policy is written |
| Same-second dispatch key in `plasticos_logistics` | Founder | Review thread on Odoo #841 (merged). Recommended: leave it recorded |
| The graph-sync outbox has no screen; the drain logs what CEG left out of each batch | Founder | Decide whether operators need a read-only list |
| The graph-sync drain keeps one transaction across its Gate calls | ADR-017's owner | Amend the ADR, then apply the fix the other two drains have |
| A row that raises an unexpected error on every run blocks the rows behind it (three drains) | Odoo module owner | A new state rule |
| Automatic management of a pin on private Gate (EIE's two peer pins) | `Quantum-L9/l9-ci-core` | A producer read token in the `workflow-env` binding class |
| A session hook writes links into the vendor Enterprise checkout, which invalidates Odoo's publish evidence | `Quantum-L9/Cursor-Governance` | Exclude vendor checkouts |
| Contract texts that only their owners may amend: EIE converge v2 (frozen) and Odoo ADR-008 | Their owners | Amend the stale lines |

## 8. Phase 2 prerequisites

Phase 2 is a release and deployment operation. It needs, in order:

1. **Decide Odoo #852**, the one pull request still held.
2. **Releases.** Tag Gate_SDK 1.4.0 and re-lock its consumers, or stay on 1.3.4 (none of the 145 SDK imports in the three nodes breaks on 1.4.0). Release Gate, CEG and EIE from the commits in section 1.
3. **Gate.** Caller policy and ed25519 key ids for Odoo, EIE and CEG, with no `principals` for Odoo. One replica: the idempotency cache is process-local.
4. **CEG.** Neo4j Enterprise 5.7 or later (the profile says 5.15; every run here used 5.18). PostgreSQL for the packet store. Publish pack 1.7.0. Check the live graph for Facility ids outside `res.partner:<id>`: CEG refuses them.
5. **Odoo.** The settings of `docs/GATE_ODOO_WIRING.md` section 2c, once the Odoo.sh carrier probe (gate-integration ADR-017) passes. Pin `plasticos.gate.converge_cartridge_version` to 0.6.5.
6. **Activation, one switch at a time, staging first.** Every new or existing switch is still at its default: match and converge, then outcomes, associations and sweeps; the two CEG performance flags; the closed-loop steps. Make the first weight admission on a database singly.
7. **Live-data qualification** on C2. Nothing here ran on production data, and no result here is a statement about it.

## 9. What the audit changed

The audit of the held Odoo pull requests found nothing that blocked a merge. What its fixes change:

- A withdrawal the graph already applied, whose answer was lost, is sent again one version higher instead of ending refused for good; a new operation or version is kept before its Gate call.
- CEG's frozen `SyncRowRejectedError` fails its rows at once instead of after five sends. CEG's report on a batch is kept whole, or says it was shortened, and is logged.
- An approved enrichment run that wrote nothing leaves review as `degraded` with its reason. A user error raised after Gate answered keeps its attempt number.
- The setup guide names the key algorithm Gate needs for Odoo's key; without it Gate does not start in staging or production.

## 10. Housekeeping

- **Merged by this campaign in the Quantum-L9 repositories (16, and this update).** Gate #165, #166, #167, #168. EIE #621, #622, #623, #624. CEG #855, #856, #857, #858, #859, #860, #861, #862.
- **Audited, fixed and merged on the founder's word.** Odoo #839 (which predates the campaign) and #842 to #851: 18 audit findings and the review comments that followed are fixed, decided or answered on their threads. **Held:** #852.
- **Merged by the founder during the final run.** Odoo #823 (not this campaign's), #840, #841.
- **Closed unmerged, on the founder's word.** CEG #839, #849, #851, #853: bot pin advances of the reference #858 removed.
- **Published past the overlap gate once.** CEG #858, over those four pull requests; the reason is stated in it.
- **Leftover remote branches.** `agent/claude-code/cic01-*` of the merged pull requests in Gate and EIE. Branch deletion is refused through this session's proxy. Safe to delete.
- **Reported to the founder directly, not here.** This repository is public: details of unmerged fixes in private
  repositories and one credential matter are left out of this report.
