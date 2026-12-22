
# System State

Update this file when merging PRs.

## Open PRs
Live state from `gh api repos/Quantum-L9/Cognitive.Engine.Graphs/pulls?state=open` on 2026-12-05 14:45 UTC (main d5493ec).

| PR | Title | Status |
|----|-------|--------|
| #703 | test(campaign): l9-org-s5 overlay so S5 can record a bound outcome on the L9 domain (S5-OUT) | OPEN — **PARKED** |

#695 merged: CEG-DOMAIN-NEUTRAL-DOGFOOD S4-R closed as **"no demonstrated leverage"** on the L9
dogfood. Merged since the 2026-12-05 reconcile (#699): #700 (OUTCOME-BIND), #701 (S4-R blind scores),
#702 (profile: outcome binding), #704 (CONTRACT-EVALUATION), #705 (OUTCOME-UNATTACHED), #706
(`subgraph`, GR-1/GR-2), #707 (CONTRACT-ENVELOPE), #708 (DIAG-BENCH) and #709 (activation plan).
Earlier: #666 (M2-L9, `2760b2fb`), #686, #690, #692 (evidence refs), #693 and #694 (explanation
catalog), #696 (GR-4 close), #697 (gate-exclusion refactor) and #698 (match intelligence profile).
The dependabot PRs #589 and #590 were closed unmerged on 2026-12-02.

Merged since #709, all on 2026-12-05:

| Area | PRs |
|---|---|
| State reconcile | #710 |
| DomainSpec schema ledger (#400 B2) | #711, #714 |
| Withdrawn-edge readers | #712, #713 |
| DIAG-BOUND | #715 |
| Activation docs | #716, #717, #720 |
| Spec lifecycle docs (#400 A8) | #718 |
| SERVED-SPEC-ID (#400 F4) | #719 |
| Eval contract docs (#440) | #721 |
| #642 hygiene | #722–#734 |

- **#642 hygiene** covers:
  - broad excepts narrowed or retained, with the retained ones listed in `docs/contracts/BROAD_EXCEPT_BOUNDARIES.md`. Only `engine/graph/circuit_breaker.py:255` is still undecided;
  - the secrets-scan classifier;
  - auth log redaction;
  - owner-only tool outputs;
  - contract-example placeholders.
- **Issues closed as completed** on 2026-12-05, with evidence comments: #462, #503, #504, #513, #536, #537, #550 and #624. #624 was fixed by #631.
- **Campaign handoff:** `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/HANDOFF.md`.

**2026-12-22 update (main 4c50afd1).** The table above is the 2026-12-05 state; #703 was closed
unmerged, and no pull request was open before the report's own. Commercial intelligence
convergence 01, Phase 1, merged #855 to #861: stale integration tests, constraint memo, pack parse
reuse, the node seam proof (Gate's harness run from a checkout), orphaned-index detection for weight
admission, and the Odoo consumer rail. Bot pin pull requests #839, #849, #851 and #853 were closed
unmerged. Report and qualified five-repository set:
`docs/campaigns/commercial-intelligence-convergence-01-12-22-26/REPORT.md`.

The seL4 upgrade PRs #57, #58, #59, #60, #64 (Waves 1-5), #63 (Wave 6), #65 and #66 were all merged on 2026-03-23 to 2026-03-25 (GitHub `merged: true`).

## Dormant Subsystems
| System | Blocker | Activation |
|--------|---------|------------|
| KGE (CompoundE3D) | **PARKED**; un-park approved 2026-12-17 (`CEG-KGE-UNPARK`, not yet in effect: closure conditions in `docs/PARKED_SUBSYSTEMS.md`). Originally parked by CEG-KGE-PARK, operator decision 2026-11-14: `CompoundE3D`, KGE beam search, KGE Pareto and cross-dimensional ensembles refuse with `ParkedSubsystemError`; `trigger_kge` refuses. Code in `engine/kge/`, kept | New operator decision recorded in `docs/PARKED_SUBSYSTEMS.md` → `PARKED_SUBSYSTEMS_ENABLED=True`, then `KGE_ENABLED` → trigger_kge |
| HopRAG | **PARKED** (CEG-KGE-PARK, operator decision 2026-11-14): `GraphIndexBuilder` refuses with `ParkedSubsystemError`; no caller in engine/chassis. Code in `engine/hoprag/`, kept | New operator decision recorded in `docs/PARKED_SUBSYSTEMS.md` → `PARKED_SUBSYSTEMS_ENABLED=True` plus a wired caller |
| GDPR erasure | Wired as admin subaction `erase_subject` (`engine/handlers.py`); off by default (`GDPR_ERASURE_ENABLED=false`) and dry-run by default (`GDPR_DRY_RUN=true`) | Operator sets `GDPR_ERASURE_ENABLED=true`; live erasure also needs `GDPR_DRY_RUN=false` (docs/FEATURE_GATES.md §2) |
| PostgreSQL persistence | Engine default `POSTGRES_DSN` unset (no audit-flush pool) and PacketStore off (`PACKET_STORE_ENABLED=false`); both docker-compose files provision `postgres` and set `POSTGRES_DSN` | Set `POSTGRES_DSN` (pool created in `engine/boot.py`); for PacketStore also `PACKET_STORE_ENABLED=true` + `PACKET_STORE_DSN` |
| LLM security | FeatureNotEnabled: the helpers in `engine/security/llm.py` are called only by `ValidatedLLMClient` (`engine/security/P2_9_llm_schemas.py`), which no engine or chassis code instantiates (tests only); without `OPENAI_API_KEY` its `_call()` raises `FeatureNotEnabled` | Wire `ValidatedLLMClient` into an engine or chassis entrypoint and set `OPENAI_API_KEY` (`LLM_PROVIDER` defaults to `openai`) |
| `l9-harness` (Quantum-L9 constellation) | Not adopted — only `l9-ci-core` (`Analyze (central Core)`) and `l9-ci-sdk` (PacketEnvelope ledger) are wired; see `docs/CI_CONSTELLATION_BOUNDARY.md` | Explicit human decision; must layer above `audit.yml`, never replace it |
| Match intelligence profile (CEG-DOMAIN-NEUTRAL-DOGFOOD) | Default off: `MATCH_EVALUATION_COORDINATES_ENABLED`, `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED` (#707), `MATCH_KNOWNNESS_COVERAGE_ENABLED`, `MATCH_KNOWNNESS_ABSTAIN_ENABLED`, `MATCH_EDGE_EVIDENCE_REFS_ENABLED`, `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED`, `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`, `MATCH_GATE_BLOCKING_NODES_ENABLED`, `MATCH_EXPLANATION_CATALOG_ENABLED`, `OUTCOME_EVALUATION_BINDING_ENABLED` (#700), `OUTCOME_UNATTACHED_SIGNAL_ENABLED` (#705) (`SYNC_TAXONOMY_UNLINKED_REPORT_ENABLED` ships on). Gate exclusion diagnostics and `blocking_nodes` are **conditional** (Set 2 step 4) since DIAG-BOUND (#715): bounded by the returned rows when most candidates fail the gates (p95 1.02× of baseline at 50k, 56.6 ms, down from 6.18×), but still a whole-tenant walk (about +27 % db hits) when fewer candidates are excluded than the diagnostics limit; enable per tenant after the runbook's pass-ratio check (pass ratio ≤ 0.9, at least 20 excluded, id constraints present) | Operator, per the activation plan in `docs/runbooks/match-intelligence-profile.md` (#709): Set 1 ready now, Set 2 conditional, Hold |
| `subgraph` read (GR-1, GR-2; #706) | Registered, not deployed: `SUBGRAPH_READ_ENABLED` default off; needs an explicit `subgraph:read` grant outside dev/local/test, and is unreachable through a deployed SDK | `L9_ALLOWED_ACTIONS` includes `subgraph` and Gate advertisement is approved, then the flag per the runbook's Hold table |
| Closed-load relationship intelligence (Lane D; EIE G3 / UP-9) | Default off: `GDS_PROJECTION_QUALIFIED_EVIDENCE_ENABLED`, with the M2-L8 flags (`GDS_TENANT_SCOPED_PROJECTION_ENABLED`, `GDS_PROJECTION_EVIDENCE_FILTER_ENABLED`, `COMMUNITYMATCH_SINGLETON_AS_UNKNOWN_ENABLED`). The PlasticOS design pack file carries the relationship mapping since 1.7.0 (#821): `refnamespace: res.partner` on the Facility endpoint, so it refuses any facility id that is not `res.partner:<id>`, `/v1/sync/transacted-with` and the Odoo `observedfrom` key. `tests/fixtures/plasticos_relationship_mapping.py` declares only what a pack lacks and returns 1.7.0 unchanged. Measured on a real graph: `docs/evidence/lane-d-relationship-intelligence.md` | Operator: staging first (mapping in the published pack, the four flags, `OBSERVED_ASSOCIATION_REQUIRED`, Neo4j Enterprise 5.7+), then the combined A+B+D qualification decides production |
| `l9-assurance` (Quantum-L9 constellation) | Not adopted — verdict/fan-in role currently played by `ci.yml` CI Gate + `ci-quality.yml` quality-gate | Explicit human decision; see `docs/CI_CONSTELLATION_BOUNDARY.md` |

## Pending Operator Actions
| Action | Why | Blocks | Logged |
|--------|-----|--------|--------|
| Upgrade the production Neo4j account to Enterprise Edition 5.7+ | Relationship evidence sync creates a per-type `(_tenant, evidence_ref)` relationship uniqueness constraint, which only Enterprise supports; it is what stops two concurrent writers both committing one `evidence_ref` | Relationship evidence sync in production (`relationship_sync_enabled`, default on): fails closed with `ExecutionError`, nothing written, until upgraded. Node sync unaffected | 2026-10-30, QM.POC0 close-out (#343); see `docs/FEATURE_GATES.md` §28 |
| Move Gate to ed25519 signing and set CEG `L9_GATE_SIGNING_KEY_IDS` in staging/prod | GATE-KEY-01: CEG now accepts a Gate-claiming packet only under a Gate key id and refuses hmac-sha256 there, closing tenant injection by any verified peer | CEG startup in staging/prod until set; Gate's Docker e2e rail (`tests/e2e/docker/compose.yml`) until it signs ed25519 | 2026-10-31, SCORING-GATE-01; see `docs/FEATURE_GATES.md` §29 |
| Enable remote score for a specific approved tenant | `REMOTE_SCORE_ENABLED` is off everywhere; needs a reviewed spec with `score:read`, a Gate consumer policy naming `score` and the tenant, Neo4j Enterprise | Gate-routed `score` | 2026-10-31, SCORING-GATE-01 |
| Two-writer production go-live (M16) | Option A: deploy EIE #455 + L5-GUARD on a CEG already running l-unlive-contract-refusal (#639), then set CEG's four two-writer flags + `SYNC_WRITER_NODE_PROVENANCE`, then run the Odoo sync in shadow, then live. Option B (CEG flags first) costs the enrichments dropped before #455 and needs re-convergence. Residual until done: unmarked pre-#455 EIE rows on a flags-off CEG are still last-write-wins. Steps and exact refusal texts: `docs/campaigns/last-mile-11-30-26/deploy-checklist-two-writer.md` | Two-writer production go-live | 2026-12-01, M16 (#639) |
| Activate relationship-evidence withdrawal contract v1: CEG #666 (`2760b2fb`, `RELATIONSHIP_WITHDRAWAL_ENABLED`, default off) paired with EIE #548 (`9e6562f3`) | M2-L9 CEG side merged; EIE ACCEPT-WITH-CHANGES recorded (EIE #558, EIE main `eae69ce6`). A withdrawal marks one edge `_withdrawn` (nothing deleted) and scoring skips it | Relationship withdrawal end to end. **Activation order: CEG's flag before EIE's**, so CEG accepts withdrawal rows before EIE sends any; with CEG's flag off they are unknown keys and refuse the batch | 2026-12-05, M2-L9 (#666); see `docs/FEATURE_GATES.md` "Relationship-evidence withdrawal" |
| Approve a first real weight candidate | WP5: admission is built and off (`LEARNED_WEIGHT_ADMISSION_ENABLED=false`). It needs the feedback loop on for the tenant (`FEEDBACK_ENABLED`, pack `feedbackloop.enabled` and `signal_weights.enabled`), `SIGNAL_WEIGHT_VALUE_LIFT_ENABLED` so a recalculation records evidence (only `evidence_status: value_lift` is admissible), and a recorded recalculation to review. Then, with the flag on, admin `apply_weight_proposal {recalculation_id, dimensions, approver, reason}` admits it and `{revert_recalculation_id, approver, reason}` writes the prior back. `approver` is a recorded statement, not an authenticated identity. `LEARNED_WEIGHT_AUTO_APPLY_ENABLED` stays off (operator decision 2026-11-30) | Any learned weight reaching ranking under `candidate_only`: until a candidate is approved, `DimensionWeight.weight` does not move | 2026-12-20, WP5 (closed-loop campaign, founder decision of 2026-12-20); see `docs/FEATURE_GATES.md` §34 "Approved admission" |
| Enable gate exclusion diagnostics and `blocking_nodes` per tenant | DIAG-BOUND (#715, `dd752ce`) bounds the diagnostic query by the returned rows: p95 1.26× / 1.32× / 1.02× at 1k / 10k / 50k in the typical graph (from 1.47× / 4.70× / 6.18×). A tenant where fewer candidates are excluded than the limit still walks every candidate (about +27 % db hits, wall time unchanged) | Turning on `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`, then `MATCH_GATE_BLOCKING_NODES_ENABLED`, on a tenant that passes the runbook's pass-ratio check (Set 2 step 4) | 2026-12-05, released from hold by DIAG-BOUND (#715) and its re-measurement; conditional per tenant |
