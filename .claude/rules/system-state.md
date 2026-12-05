
# System State

Update this file when merging PRs.

## Open PRs
Live state from `gh api repos/Quantum-L9/Cognitive.Engine.Graphs/pulls?state=open` on 2026-12-05 (main 925dff389).

| PR | Title | Status |
|----|-------|--------|
| #695 | docs(campaign): VERIFY S4-R run (GO d1a08fb8) — entry checks, contamination, harness; arms pending CTO answers | OPEN — CEG-DOMAIN-NEUTRAL-DOGFOOD S4-R run, in progress |

The dependabot PRs #589 and #590 listed here on 2026-12-01 were closed unmerged on 2026-12-02. The
campaign PRs since then are merged, among them #666 (M2-L9, `2760b2fb`), #686, #690, #692 (evidence
refs), #693 and #694 (explanation catalog), #696 (GR-4 close), #697 (gate-exclusion refactor) and #698 (match intelligence profile).

The seL4 upgrade PRs #57, #58, #59, #60, #64 (Waves 1-5), #63 (Wave 6), #65 and #66 were all merged on 2026-03-23 to 2026-03-25 (GitHub `merged: true`).

## Dormant Subsystems
| System | Blocker | Activation |
|--------|---------|------------|
| KGE (CompoundE3D) | **PARKED** (CEG-KGE-PARK, operator decision 2026-11-14): `CompoundE3D`, KGE beam search, KGE Pareto and cross-dimensional ensembles refuse with `ParkedSubsystemError`; `trigger_kge` refuses. Code in `engine/kge/`, kept | New operator decision recorded in `docs/PARKED_SUBSYSTEMS.md` → `PARKED_SUBSYSTEMS_ENABLED=True`, then `KGE_ENABLED` → trigger_kge |
| HopRAG | **PARKED** (CEG-KGE-PARK, operator decision 2026-11-14): `GraphIndexBuilder` refuses with `ParkedSubsystemError`; no caller in engine/chassis. Code in `engine/hoprag/`, kept | New operator decision recorded in `docs/PARKED_SUBSYSTEMS.md` → `PARKED_SUBSYSTEMS_ENABLED=True` plus a wired caller |
| GDPR erasure | Wired as admin subaction `erase_subject` (`engine/handlers.py`); off by default (`GDPR_ERASURE_ENABLED=false`) and dry-run by default (`GDPR_DRY_RUN=true`) | Operator sets `GDPR_ERASURE_ENABLED=true`; live erasure also needs `GDPR_DRY_RUN=false` (docs/FEATURE_GATES.md §2) |
| PostgreSQL persistence | Engine default `POSTGRES_DSN` unset (no audit-flush pool) and PacketStore off (`PACKET_STORE_ENABLED=false`); both docker-compose files provision `postgres` and set `POSTGRES_DSN` | Set `POSTGRES_DSN` (pool created in `engine/boot.py`); for PacketStore also `PACKET_STORE_ENABLED=true` + `PACKET_STORE_DSN` |
| LLM security | FeatureNotEnabled: the helpers in `engine/security/llm.py` are called only by `ValidatedLLMClient` (`engine/security/P2_9_llm_schemas.py`), which no engine or chassis code instantiates (tests only); without `OPENAI_API_KEY` its `_call()` raises `FeatureNotEnabled` | Wire `ValidatedLLMClient` into an engine or chassis entrypoint and set `OPENAI_API_KEY` (`LLM_PROVIDER` defaults to `openai`) |
| `l9-harness` (Quantum-L9 constellation) | Not adopted — only `l9-ci-core` (`Analyze (central Core)`) and `l9-ci-sdk` (PacketEnvelope ledger) are wired; see `docs/CI_CONSTELLATION_BOUNDARY.md` | Explicit human decision; must layer above `audit.yml`, never replace it |
| Match intelligence profile (CEG-DOMAIN-NEUTRAL-DOGFOOD) | Default off: `MATCH_EVALUATION_COORDINATES_ENABLED`, `MATCH_KNOWNNESS_COVERAGE_ENABLED`, `MATCH_KNOWNNESS_ABSTAIN_ENABLED`, `MATCH_EDGE_EVIDENCE_REFS_ENABLED`, `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED`, `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`, `MATCH_GATE_BLOCKING_NODES_ENABLED`, `MATCH_EXPLANATION_CATALOG_ENABLED` (`SYNC_TAXONOMY_UNLINKED_REPORT_ENABLED` ships on) | Operator, in the order, with the dependencies and the byte-identical rollback in `docs/runbooks/match-intelligence-profile.md` |
| `l9-assurance` (Quantum-L9 constellation) | Not adopted — verdict/fan-in role currently played by `ci.yml` CI Gate + `ci-quality.yml` quality-gate | Explicit human decision; see `docs/CI_CONSTELLATION_BOUNDARY.md` |

## Pending Operator Actions
| Action | Why | Blocks | Logged |
|--------|-----|--------|--------|
| Upgrade the production Neo4j account to Enterprise Edition 5.7+ | Relationship evidence sync creates a per-type `(_tenant, evidence_ref)` relationship uniqueness constraint, which only Enterprise supports; it is what stops two concurrent writers both committing one `evidence_ref` | Relationship evidence sync in production (`relationship_sync_enabled`, default on): fails closed with `ExecutionError`, nothing written, until upgraded. Node sync unaffected | 2026-10-30, QM.POC0 close-out (#343); see `docs/FEATURE_GATES.md` §28 |
| Move Gate to ed25519 signing and set CEG `L9_GATE_SIGNING_KEY_IDS` in staging/prod | GATE-KEY-01: CEG now accepts a Gate-claiming packet only under a Gate key id and refuses hmac-sha256 there, closing tenant injection by any verified peer | CEG startup in staging/prod until set; Gate's Docker e2e rail (`tests/e2e/docker/compose.yml`) until it signs ed25519 | 2026-10-31, SCORING-GATE-01; see `docs/FEATURE_GATES.md` §29 |
| Enable remote score for a specific approved tenant | `REMOTE_SCORE_ENABLED` is off everywhere; needs a reviewed spec with `score:read`, a Gate consumer policy naming `score` and the tenant, Neo4j Enterprise | Gate-routed `score` | 2026-10-31, SCORING-GATE-01 |
| Two-writer production go-live (M16) | Option A: deploy EIE #455 + L5-GUARD on a CEG already running l-unlive-contract-refusal (#639), then set CEG's four two-writer flags + `SYNC_WRITER_NODE_PROVENANCE`, then run the Odoo sync in shadow, then live. Option B (CEG flags first) costs the enrichments dropped before #455 and needs re-convergence. Residual until done: unmarked pre-#455 EIE rows on a flags-off CEG are still last-write-wins. Steps and exact refusal texts: `docs/campaigns/last-mile-11-30-26/deploy-checklist-two-writer.md` | Two-writer production go-live | 2026-12-01, M16 (#639) |
| Activate relationship-evidence withdrawal contract v1: CEG #666 (`2760b2fb`, `RELATIONSHIP_WITHDRAWAL_ENABLED`, default off) paired with EIE #548 (`9e6562f3`) | M2-L9 CEG side merged; EIE ACCEPT-WITH-CHANGES recorded (EIE #558, EIE main `eae69ce6`). A withdrawal marks one edge `_withdrawn` (nothing deleted) and scoring skips it | Relationship withdrawal end to end. **Activation order: CEG's flag before EIE's**, so CEG accepts withdrawal rows before EIE sends any; with CEG's flag off they are unknown keys and refuse the batch | 2026-12-05, M2-L9 (#666); see `docs/FEATURE_GATES.md` "Relationship-evidence withdrawal" |
