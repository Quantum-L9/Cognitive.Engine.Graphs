<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [feature-gates, activation, runbook]
owner: engine-team
status: active
/L9_META -->

# Feature Gates — Activation Runbook

<!--
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [feature-gates, activation, runbook]
owner: engine-team
status: active
--- /L9_META ---
-->

This document describes every gated feature in the Graph Cognitive Engine,
its current activation state, prerequisites, activation steps, validation,
and rollback procedure.

> **Principle**: seL4-inspired mechanism/policy separation. The *mechanism*
> (code) ships dormant. The *policy* (operator decision) activates it via
> environment variables. Nothing activates by default.

> **Enabling the match intelligence profile together** (evaluation coordinates, knownness
> coverage and abstention, edge and dimension evidence refs, gate exclusion diagnostics and
> blocking nodes, explanation catalog, sync taxonomy probe): see the operator runbook
> [`docs/runbooks/match-intelligence-profile.md`](runbooks/match-intelligence-profile.md) for the
> dependencies, pack declarations, response fields, enable order and rollback.

---

## Quick Reference

The **Default** column is the code-level default in `engine/config/settings.py`
(what ships if no environment variable is set — the seL4 "dormant mechanism"
baseline). The **Local `.env`** column reflects this repo's checked-in-locally,
gitignored `.env` (see `.env.template`), which the operator may activate
independently of the code default.

| Feature | Flag | Default | Local `.env` | State |
|---|---|---|---|---|
| KGE (CompoundE3D) | `KGE_ENABLED` | `False` | `False` (dim=256) | parked (§1a); un-park approved 2026-12-17, not yet in effect |
| KGE dimension admission gate | `KGE_DIMENSION_ADMISSION_GATE_ENABLED` | `True` | — | active (§1b) |
| GDPR Erasure | `GDPR_ERASURE_ENABLED` | `False` | `True` | active (dry-run) |
| GDPR Dry-Run | `GDPR_DRY_RUN` | `True` | `True` | active — keep `True` until an operator explicitly opts into live erasure |
| GDS Scheduler | `GDS_ENABLED` | `True` | `True` | active |
| GDS Staleness Probe | `GDS_MAX_STALENESS_HOURS` | `25` | `25` | active |
| Score Normalization | `SCORE_NORMALIZE` | `False` | `True` | active (opt-in) |
| Outcome Feedback | `FEEDBACK_ENABLED` | `True` | `True` | active (default on since founder decision D1, 2026-12-31; two-level gate — see §5) |
| Confidence Checking | `CONFIDENCE_CHECK_ENABLED` | `True` | `True` | active |
| Pareto Ensemble | `PARETO_ENABLED` | `True` | `True` | active |
| Pareto Weight Discovery | `PARETO_WEIGHT_DISCOVERY_ENABLED` | `True` | `True` | active (default on since founder decision D5, 2026-12-31; still requires pack decision_arbitration + ≥10 scored outcomes — see §36) |
| Weight Discovery Sample Bounds | `PARETO_N_SAMPLES_BOUNDS_ENABLED` (`pareto_n_samples_bounds_enabled`) | `True` | unset | active (hardening, NUM-N0); admin `discover_weights` defaults `n_samples` to `pareto_n_samples` (50) and refuses anything but an integer in `[1, pareto_n_samples_max]` (`PARETO_N_SAMPLES_MAX`, 1000) with a `ValidationError`; off restores `int(payload.get("n_samples", 50))` — see §36 |
| Weight Discovery Objective Direction | `PARETO_WEIGHT_DISCOVERY_DIRECTION_ENABLED` (`pareto_weight_discovery_direction_enabled`) | `True` | unset | active (correctness, NUM-DIR); `discover_weights` ranks outcomes with each `decision_arbitration` objective's `direction`, negating a `minimize` objective's score as `_dominates` does; off restores maximise-all — see §36 |
| Pareto Pre-cut Arbitration | `PARETO_PRECUT_ENABLED` (`pareto_precut_enabled`) | `False` | unset | dormant (opt-in, SI-06); with declared `decision_arbitration` objectives, match orders a bounded pool by Pareto front before the `top_n` cut; see §36 |
| Joint Selection (SciPy MILP) | `JOINT_SELECTION_ENABLED` (`joint_selection_enabled`), `JOINT_SELECTION_TIME_LIMIT_SECONDS` | `False`, `1.0` | unset | dormant (opt-in, MATH-BUILD); needs the optional `solver` extra; match selects `top_n` from the bounded pool jointly, else the default cut plus a logged fallback reason; see "Joint selection (MATH-BUILD)" |
| Arbitration Constraints in Cypher | `MATCH_ARBITRATION_IN_CYPHER_ENABLED` (`match_arbitration_in_cypher_enabled`) | `True` | unset | active (hardening, ND-ARB / D4); `decision_arbitration` hard constraints are a `WHERE` and soft penalties rescale `score` in the match Cypher, before `ORDER BY` / `LIMIT`; no Python post-cut pass — see §36a |
| Match Identity Tie-break | `MATCH_CANDIDATE_TIEBREAK_ENABLED` (`match_candidate_tiebreak_enabled`) | `True` | unset | active (hardening, ND-TIE / D4); final `ORDER BY` breaks score ties on the declared candidate identity, path collapse ordered by projected dimensions — see §36a |
| Arbitration Unknown Fails Constraint | `ARBITRATION_UNKNOWN_FAILS_CONSTRAINT_ENABLED` (`arbitration_unknown_fails_constraint_enabled`) | `True` | unset | active (hardening, SCR-03 / SCR-04, rule Q2); a missing / null / non-numeric / NaN constrained value fails the constraint (hard rejects, soft penalises) and a penalty never raises a score — see §36a |
| Pareto Declared Dimensions | `PARETO_FRONT_DECLARED_DIMENSIONS_ENABLED` (`pareto_front_declared_dimensions_enabled`) | `True` | unset | active (hardening, SC-004); `compute_pareto_front` compares declared dimensions (else the key union), so the front does not depend on row order — see §36a |
| Domain Strict Validation | `DOMAIN_STRICT_VALIDATION` | `True` | `True` | active |
| Native Domain Approval Receipts | `DOMAIN_PACK_RECEIPTS_ENABLED` | `False` | unchanged | dormant; immutable native revision/receipt admission, no warm-cache fallback; see the native publisher runbook, `docs/runbooks/domain-pack-publish.md` |
| Receipt-mode Revision Parse Reuse | `DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED` (`domain_pack_revision_parse_reuse_enabled`) | `False` | unset | dormant (performance only, CIC01-C2); in receipt mode the YAML parse of unchanged verified revision bytes is reused; pointer, bytes, receipt, `DomainSpec` validation and complete admission still run on every load, and no verdict is cached — see "Receipt-mode revision parse reuse" |
| Pack Root Required in Prod | `DOMAINS_ROOT_REQUIRED_IN_PROD` (`domains_root_required_in_prod`) | `True` | unset | active (hardening); under `L9_ENV=prod` the pack loader refuses an unset, relative, missing, non-directory or unreadable `DOMAINS_ROOT` — see §35 |
| Production Domain Stage | `DOMAIN_PRODUCTION_STAGE_REQUIRED` | `False` | unchanged | dormant; production legacy admission requires reviewed/production; publisher/receipt mode always enforce stage |
| Score Clamping | `SCORE_CLAMP_ENABLED` | `True` | `True` | active; a null dimension clamps to `0.0` as well (Stage 2, see §20) |
| Effective Null Strategy / Finite Learned Weights | `NULL_STRATEGY_EFFECTIVE_ENABLED` (`null_strategy_effective_enabled`); `LEARNED_WEIGHT_FINITE_READ_ENABLED` (`learned_weight_finite_read_enabled`) | `True`; `True` | unset | active (CEG scoring audit L2, operator decision D3a 2026-11-26): `null_strategy` `inherit_prior` / `population_mean` take effect when the source property is missing; with `SCORE_CLAMP_ENABLED` the composite score is clamped to [0, 1] too, and non-finite learned weights are ignored on read (D5). Off: the legacy wrapper — see "Scoring bounds and effective null strategies" before §37 |
| Temporalproximity Declared Signals | `TEMPORALPROXIMITY_DECLARED_SIGNALS_ENABLED` (`temporalproximity_declared_signals_enabled`) | `True` | unset | active (SC-001, audit L5, operator decision 2026-11-27): `temporalproximity` reads only the auxiliary signals a dimension declares in `metadata`; recency is pure decay over [0, 1], future dates floored to fresh. On the committed packs each value is the legacy value / 0.6 for a candidate dated today or earlier whose legacy auxiliary signals (`touch_count_30d`, `is_accelerating`) contribute nothing; the ratio does not hold for a future date (declared recency floors its age at 0 and scores 1.0, legacy does not) or where a legacy auxiliary value adds to the legacy score. `false` restores the legacy compiler byte for byte (rollback only) — see §37 |
| Strict Null Gates | `STRICT_NULL_GATES` | `True` | `True` | active |
| Param Strict Mode | `PARAM_STRICT_MODE` | `True` | `True` | active |
| Scoring Compiler Defaults (L7) | `ZERO_WEIGHT_DIMENSION_EXCLUDED_ENABLED`, `ABSENT_SOURCES_COMPILER_RESOLUTION_ENABLED`, `WEIGHTEDRATE_UNKNOWN_CONFIDENCE_ENABLED`, `SCORING_EXPLICIT_NUMERIC_DEFAULTS_ENABLED`, `DIMENSION_KNOWNNESS_PROJECTION_ENABLED` | `True` (each) | unset | active (correctness, CEG scoring audit L7 SCR-01/07/08/09); a 0 pre-learning weight excludes its dimension, `absent_sources` resolves the property each compiler reads, weightedrate with a missing confidence takes its null strategy, compilers read a declared numeric 0 as declared and a lognormalized value <= -1 as unknown; each flag off restores its legacy behaviour. See "Scoring compiler defaults" before §38 |
| LLM Security (ValidatedLLMClient) | `LLM_PROVIDER` | `openai` (implicit) | `openai` | active — fully implemented, requires `OPENAI_API_KEY` |
| PacketStore Persistence | `PACKET_STORE_ENABLED` (`packet_store_enabled`), `PACKET_STORE_DSN` (`packet_store_dsn`) | `True` | `True` | active (default on since founder decision D3, 2026-12-31; a live store still needs `PACKET_STORE_DSN` — without it persistence is a non-fatal no-op; read through `Settings` since PERSIST-01 — see §7) |
| Health Commercial Mode | `HEALTH_COMMERCIAL_MODE_ENABLED` (`health_commercial_mode_enabled`), `HEALTH_ENTITLED_TIER` | `False`, `seed` | unset | dormant; tier entitlements, upgrade prompts and conversion events — see §22 |
| Health Batch Ceilings | `HEALTH_BATCH_MAX_ENTITIES`, `HEALTH_BATCH_COST_CEILING_USD`, `HEALTH_BATCH_ENTITY_COST_USD` | `100`, `10.0`, `0.05` | unset | active; server-owned caps a request may lower but not raise, and the server-owned per-entity cost model — see §22 |
| Tenant Allowlist Required in Prod | `TENANT_ALLOWLIST_REQUIRED_IN_PROD` (`tenant_allowlist_required_in_prod`) | `True` | unset | active (hardening); an unset `TENANT_ALLOWLIST` denies every tenant under `L9_ENV=prod` — see §11 |
| Gate Declared Bounds | `GATE_DECLARED_BOUNDS_ENABLED` (`gate_declared_bounds_enabled`) | `True` | unset | active; range honours `queryparam_min`/`queryparam_max`, temporalrange honours `candidateprop_start`/`candidateprop_end` — see §21 |
| Strict Tenant Database | `STRICT_TENANT_DATABASE` (`strict_tenant_database`) | `True` | unset | active (hardening); an omitted `database=` on `GraphDriver` raises — see §23 |
| Outcome Persistence | `OUTCOME_PERSISTENCE_ENABLED` | `True` | `True` | active (default on since founder decision D3, 2026-12-31; requires a reachable PacketStore — see §5) |
| Tenant Auth (JWT allowed_tenants) | `TENANT_AUTH_ENABLED` | `True` | `True` | active in the chassis only — claim decoded, not enforced; `TENANT_ALLOWLIST` is the enforced control — see §11 |
| Capability Auth (domain-spec model) | `CAPABILITY_AUTH_ENABLED` | `True` | `True` | active |
| PostgreSQL Audit Pool | `POSTGRES_DSN` | unset (`None`) | set | active (opt-in, soft dependency — see §7) |
| Boot Cancellation Propagates | `BOOT_CANCELLATION_PROPAGATES` (`boot_cancellation_propagates`) | `True` | unset | active (hardening); the compliance flush task ends cancelled and a cancelled `shutdown()` is not swallowed (SonarCloud python:S7497). Both flag paths re-raise `CancelledError` after cleanup |
| Dormant Domain Packs | `DORMANT_DOMAIN_PACKS_ENABLED` (`dormant_domain_packs_enabled`) | `False` | unset | dormant; serve packs that declare `domain.activation: dormant` (replaces the per-domain `idea_portfolio_enabled`) — see §16 |
| Graph Inference Feedback | `GRAPH_INFERENCE_FEEDBACK_ENABLED` (`graph_inference_feedback_enabled`) | `False` | unset | dormant; CEG → Gate → EIE `graph-inference-result` — see §13 |
| Graph Inference Trigger | `GRAPH_INFERENCE_TRIGGER_ENABLED` (`graph_inference_trigger_enabled`) | `False` | unset | dormant; inference reads the node from the graph (not a caller `entity`), a committed node `sync` evaluates it, findings are recorded as `CegInferenceObligation` and delivered after the write; needs `graph_inference_feedback_enabled` and the tenant's `plugins.inference_rules` — see §13 |
| Graph Inference Evidence Excludes Sync Version | `GRAPH_INFERENCE_EVIDENCE_EXCLUDES_SYNC_VERSION_ENABLED` (`graph_inference_evidence_excludes_sync_version_enabled`) | `True` | unset | active (correctness, A8 P22); `sync_version` / `sync_version_observed` / `sync_version_enriched` are left out of the obligation's `evidence_revision`, so an identical resync keeps it; off restores the previous digest — see §13 |
| Graph Inference Content Key | `GRAPH_INFERENCE_CONTENT_KEY_ENABLED` (`graph_inference_content_key_enabled`) | `True` | unset | active (l-obl-key, D24, D25); the obligation's header `idempotency_key` reuses the stored pending key for byte-identical pending content, otherwise is sha256(canonical bytes sent \|\| previous sent key), and `provenance` drops the evidence revision; the first emission per obligation after deploy re-keys once; off: today's payload and key — see §13 |
| Graph Inference Delivery Ordering | `GRAPH_INFERENCE_DELIVERY_ORDERING_ENABLED` (`graph_inference_delivery_ordering_enabled`) | `True` | unset | active (l-obl-order, D29, D30, D33, D38; #624); per-obligation delivery ordering across processes, arbitrated by the stored obligation: an `emit_seq` per emission, a claim before each send (refused while another claim is open, taken over past a 30 s lease, same key), settle then schedule the newest; off: today's statements byte for byte — see §13 |
| Obligation Recovery Health | `OBLIGATION_RECOVERY_HEALTH_ENABLED` (`obligation_recovery_health_enabled`) | `False` | unset | dormant; the `health` action adds `obligation_recovery` with the recovery loop's `state` (`running`, `stopped` or `disabled`) and a `reason` — see §13 |
| Relationship Evidence Sync | `RELATIONSHIP_SYNC_ENABLED` (`relationship_sync_enabled`) | `True` | unset | active; `sync` to a `targetedge` endpoint writes typed evidence edges; requires Neo4j Enterprise 5.7+ — see §28 |
| Unlive Two-Writer Contract Refusal | `SYNC_UNLIVE_CONTRACT_REFUSAL_ENABLED` (`sync_unlive_contract_refusal_enabled`) | `True` | unset | active (safety, operator decision M16); while `sync_provenance_precedence_enabled` is off, `handle_sync` refuses a whole batch carrying any enriched provenance marker with `TwoWriterContractNotLiveError` before anything is recorded or written; off restores today's last-write-wins byte for byte — see §39c |
| Declared Temporal Value Types | `SYNC_TEMPORAL_NATIVE_VALUES_ENABLED` (`sync_temporal_native_values_enabled`), `EGRESS_VALUE_NORMALISATION_ENABLED` (`egress_value_normalisation_enabled`), `FRESHNESS_GATE_DECLARED_TEMPORAL_ENABLED` (`freshness_gate_declared_temporal_enabled`) | `True` | unset | active (hardening, D1); declared datetime/date/duration stored as native Neo4j temporals, timezone-naive datetimes refused at sync; egress temporals → ISO-8601, non-finite floats → `EgressValueError`; freshness on a date property compares against `date()` — see "Declared temporal value types" |
| ISO 8601 Duration Grammar | `ISO8601_DURATION_STRICT_ENABLED` (`iso8601_duration_strict_enabled`) | `True` | unset | active (hardening, L1-duration); a declared duration accepts exactly ISO 8601 `P[nY][nM][nW][nD][T[nH][nM][nS]]`, with a fraction only on the last component; off restores the legacy regex — see "ISO 8601 duration grammar" |
| Relationship Sync Audit On Commit | `RELATIONSHIP_SYNC_AUDIT_ON_COMMIT_ENABLED` (`relationship_sync_audit_on_commit_enabled`) | `True` | unset | active (hardening); refused/rolled-back batches leave no success audit record — see §28 |
| Constraint Ensure Memo | `CONSTRAINT_ENSURE_MEMO_ENABLED` (`constraint_ensure_memo_enabled`) | `False` | unset | dormant (efficiency, CIC01-C3); relationship sync and a keyed outcome write ensure their uniqueness constraint once per database and constraint per process within a 30 s bounded memo, instead of once per request; off = one ensure per request, statements and order unchanged — see §30 "Constraint ensure memo" |
| Observed Association Required | `OBSERVED_ASSOCIATION_REQUIRED` (`observed_association_required`) | `False` | unset | staged (D-9, #386); a present `observed_association` is always checked; on, an observed row on an `observedfrom` endpoint must carry one — see §28 |
| Evidence Identity Per Type | `EVIDENCE_IDENTITY_PER_TYPE_ENABLED` (`evidence_identity_per_type_enabled`) | `True` | unset | active; score dedupes on `(relationship_type, evidence_ref)`; `false` restores `evidence_ref` alone — see §28 |
| Domain Database Provisioning | `AUTO_CREATE_DOMAIN_DATABASE` (`auto_create_domain_database`) | `False` | unset | dormant; create the tenant domain database on first use — see §14 |
| Schema Init at Boot | `INIT_SCHEMA_AT_BOOT_ENABLED` (`init_schema_at_boot_enabled`) | `True` | unset | active (D8); boot runs `init_schema` for every loaded domain, idempotently; a schema failure with Neo4j reachable fails startup — see §14a |
| Health API (admin health_* subactions) | `HEALTH_API_ENABLED` (`health_api_enabled`) | `True` | unset | active (operator decision 2026-11-15); AI-readiness assess/report surface for EIE's enrichment trigger — see §15 |
| Unvalidated Domain Packs | `UNVALIDATED_DOMAIN_PACKS_ENABLED` (`unvalidated_domain_packs_enabled`) | `False` | unset | dormant; seven packs whose gates do not compile to executable, faithful Cypher — see §16 |
| SDK Participation | `SDK_PARTICIPATION_ENABLED` (`sdk_participation_enabled`) | `True` | unset | active; Gate_SDK owns registration and readiness; off restores CEG's loop — see §17 |
| Gate Re-registration | `GATE_REREGISTRATION_ENABLED` (`gate_reregistration_enabled`), `GATE_REREGISTRATION_INTERVAL_SECONDS` | `True`, `300` | unset | active only while SDK participation is off — see §17 |
| Causal Rejection Enforcement | `CAUSAL_REJECTION_ENFORCEMENT_ENABLED` (`causal_rejection_enforcement_enabled`) | `True` | unset | active; an R3-rejected RESULTED_IN edge is not written — see §18 |
| Ingress Packet Audit | `INGRESS_PACKET_AUDIT_ENABLED` (`ingress_packet_audit_enabled`) | `True` | unset | active; SDK audit pairs record Gate's ingress packet — see §19 |
| Trace-root Continuity | `TRACE_ROOT_CONTINUITY_ENABLED` (`trace_root_continuity_enabled`) | `True` | unset | active (CEG #441, D4); CEG never starts a second root trace on the SDK audit paths or `/v1/execute` — see "Trace-root continuity" |
| Enriched Extension Capture | `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` (`sync_enriched_extension_capture_enabled`), `SYNC_EXTENSION_PROMOTION_ENABLED` (`sync_extension_promotion_enabled`) | `False`, `True` | unset | staged (L10, two-writer addendum A2, D18-D22); undeclared enriched keys stored as `xenr_<name>`, never scored; requires the two-writer contract — see §39b |
| Constellation Orchestration | — | — | — | accepted architectural gap — see §9 |
| Gate Explicit Null Behavior | `GATE_EXPLICIT_NULLBEHAVIOR` (`gate_explicit_nullbehavior`) | `True` | unset | active; a gate's declared `nullbehavior` wins over the per-type default (C-14) — see §20 |
| Spec-declared Candidate Id | `SPEC_DECLARED_CANDIDATE_ID` (`spec_declared_candidate_id`) | `True` | unset | active; `handle_match` identifies candidates by the domain's declared id property, not `entity_id`; since RU-002 the outcome edges, legacy `resolve`, `enrich` by ids and admin `evaluate` do too — see §20 |
| Traversal Gate EXISTS Subquery | `TRAVERSAL_GATE_EXISTS_SUBQUERY` (`traversal_gate_exists_subquery`) | `True` | unset | active; traversal gates compile to an `EXISTS { … }` subquery Neo4j 5 accepts — see §20 |
| Childsync FOREACH Projection | `CHILDSYNC_FOREACH_PROJECTION` (`childsync_foreach_projection`) | `True` | unset | active; childsync writes children in `FOREACH` without copying them onto the parent — see §20 |
| Sync Declared Projection | `SYNC_DECLARED_PROJECTION_ENABLED` (`sync_declared_projection_enabled`) | `True` | unset | active (restores "the domain spec is the single source of truth"); node sync writes only the target node's declared, storable properties (`SET n += row.node`), each childsync child only what its item map and node declare (a `static` child on create only), a `list<scalar>` taxonomy field links one node per element; off restores `row{.*}` — see §31 |
| Buyer Line Identity | `BUYER_LINE_IDENTITY_ENABLED` (`buyer_line_identity_enabled`) | `True` | unset | active (correctness, G02); a declared `edgeidentity` MERGEs one relationship per line and a traversal `edgepredicates` list is AND-ed in that same EXISTS; off restores an unkeyed relationship and a target-only traversal gate — see §38 |
| Null Score Ineligible | `NULL_SCORE_INELIGIBLE_ENABLED` (`null_score_ineligible_enabled`) | `True` | unset | active; a null or non-finite match score stays null and ineligible. Off writes `0.0` after normalization so the rollback does not promote that missing score to `1.0` |
| Malformed Evidence Abstention | `SCORE_MALFORMED_EVIDENCE_ABSTENTION_ENABLED` (`score_malformed_evidence_abstention_enabled`) | `True` | unset | active; a malformed evidence edge is never absent evidence — see §38a |
| Feedback Per-Class Minimum | `FEEDBACK_PER_CLASS_MINIMUM_ENABLED` (`feedback_per_class_minimum_enabled`), `FEEDBACK_MIN_SAMPLES_PER_CLASS` (`feedback_min_samples_per_class`, `5`) | `True` | unset | active; score_feedback proposes only with the minimum in each class — see §38a |
| Uninformative Neutral Hop Trust | `HOP_TRUST_NEUTRAL_UNINFORMATIVE_ENABLED` (`hop_trust_neutral_uninformative_enabled`) | `True` | unset | dormant module (no engine caller); neutral hop trust 0.5 — see §38a |
| Importance Strict Inputs | `IMPORTANCE_STRICT_INPUTS_ENABLED` (`importance_strict_inputs_enabled`) | `True` | unset | dormant module (no engine caller); unknown vertex raises, `$total_visits` division guarded — see §38a |
| Match Consumer Contract | `MATCH_CONSUMER_CONTRACT_ENABLED` (`match_consumer_contract_enabled`) | `True` | unset | active; match attaches eligibility, scale, rank, and missing-evidence fields. Off returns the scored rows without those consumer fields |
| Match Consumer Knownness Missing Evidence (AG-04R GAP-1) | `MATCH_CONSUMER_KNOWNNESS_MISSING_EVIDENCE_ENABLED` (`match_consumer_knownness_missing_evidence_enabled`) | `False` | unset | inactive; on, a dimension whose `dimension_known` is `False` gets no `feature_contributions` entry and is listed in `missing_evidence`. Off: contributions and missing evidence come from `absent_sources` alone |
| Match Consumer Weighted Contribution (AG-04R GAP-5) | `MATCH_CONSUMER_WEIGHTED_CONTRIBUTION_ENABLED` (`match_consumer_weighted_contribution_enabled`) | `False` | unset | inactive; on, `feature_contributions[].contribution` is effective weight × dimension value (the amount that enters `score`); `dimension_scores` keeps the raw value. Off: the raw dimension value |
| Match Consumer Evidence Refs (AG-04R GAP-2) | `MATCH_CONSUMER_EVIDENCE_REFS_ENABLED` (`match_consumer_evidence_refs_enabled`) | `False` | unset | inactive; on, `feature_contributions[].evidence_refs` carry the candidate's reference from the property the feature catalog entry names (`evidence_ref_property`), validated against `ENTITY_REF_PATTERN`; a missing or invalid reference is never emitted, and a feature with `evidence_required` and no valid reference is listed in `missing_evidence`. Off, or no property declared: `evidence_refs` stay `[]` |
| Match Knownness Coverage (GR-KNOWN, F-S4-2) | `MATCH_KNOWNNESS_COVERAGE_ENABLED` (`match_knownness_coverage_enabled`) | `False` | unset | inactive; on, each match row reports `known_weight_fraction` in [0, 1]: the share of the effective score weight (sum of \|weight\| over known dimensions / over all weighted dimensions) whose dimensions are known for that row, computed in the match Cypher from the projected `dimension_known`. Order, scores and ranks are unchanged. Off: no such key — see "Knownness coverage and abstention" |
| Match Knownness Abstention (GR-KNOWN, F-S4-2) | `MATCH_KNOWNNESS_ABSTAIN_ENABLED` (`match_knownness_abstain_enabled`) | `False` | unset | inactive; on, a row whose unknown weight (1 - known weight fraction) exceeds `MATCH_KNOWNNESS_MAX_UNKNOWN_WEIGHT` (`match_knownness_max_unknown_weight`, default `0.4`, 0–1) is not ranked: the Cypher orders it after every ranked row, and it keeps its partial score with `eligible: false`, `rank: null`, `abstained: "insufficient_evidence"`; ranked rows keep their order and `total_candidates` counts them only. Off: unchanged — see "Knownness coverage and abstention" |
| Match Gate Exclusion Diagnostics (AG-04R GAP-3) | `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED` (`match_gate_exclusion_diagnostics_enabled`) | `False` | unset | inactive; on, one bounded diagnostic query reports candidates every traversal row of which fails a gate, appended to `candidates` after every ranked row with `eligible: false`, `rank: null`, `score: null`, `failed_gates` (`gate_id`, `reason`, `evidence_refs`) and only the candidate's identity (id, `entity_ref`), never its other properties; a candidate already ranked is never re-reported. Ranked rows, their order, rank, score, `top_n` and `total_candidates` are unchanged. Bounded by `MATCH_GATE_EXCLUSION_DIAGNOSTICS_LIMIT` (`match_gate_exclusion_diagnostics_limit`, default `20`, 1–1000; ordered by candidate id). Off: no diagnostic query runs |
| Match Gate Blocking Nodes (GR-GATEDIAG, F-S4-4) | `MATCH_GATE_BLOCKING_NODES_ENABLED` (`match_gate_blocking_nodes_enabled`) | `False` | unset | inactive; on, together with `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`, each failed **exclusion** gate on a diagnostic row also carries `blocking_nodes` (`node_id`, `label`, `edge_type` of each node the gate's own predicate found, ordered by `node_id`) and `blocking_nodes_truncated`, computed in the diagnostic Cypher. Bounded by `MATCH_GATE_BLOCKING_NODES_LIMIT` (`match_gate_blocking_nodes_limit`, default `10`, 1–100). A traversal-gate failure is a missing path, so it names no node. Off: failed-gate entries carry neither key — see "Gate blocking nodes" |
| Match Edge Evidence Refs (GR-EVREF, F-S4-5) | `MATCH_EDGE_EVIDENCE_REFS_ENABLED` (`match_edge_evidence_refs_enabled`) | `False` | unset | inactive; on, each returned match row carries `evidence_refs` (the `evidence_ref` of the traversal-step and traversal-gate edges that admitted the candidate, deduplicated, ordered by value) and `evidence_refs_dropped` (stored values that are not a namespaced ref, dropped and never rewritten), computed in the match Cypher after the ranking `LIMIT`. Bounded by `MATCH_EDGE_EVIDENCE_REFS_LIMIT` (`match_edge_evidence_refs_limit`, default `10`, 1–100). Scored-dimension refs are out of scope. Off: rows carry neither key and the query is unchanged — see "Edge evidence refs" |
| Match Fact Status (FACT-STATUS) | `MATCH_FACT_STATUS_ENABLED` (`match_fact_status_enabled`; + `MATCH_FACT_STATUS_LIMIT` default `50`, 1–200) | `False` | unset | inactive; on, and only for a pack that declares `factstatus`, each ranked match row carries `fact_status` (`confirmed`, `unconfirmed` or `retired`, per fact and for the row) and the response lists `retired_candidates`. No gate, score or order reads it. Off, or no block: queries and answers byte-identical — see "Fact status" |
| Stale Row Guard (STALE-ROW-GUARD) | `SYNC_STALE_ROW_GUARD_ENABLED` (`sync_stale_row_guard_enabled`) | `False` | unset | inactive; on, a node sync endpoint that declares `staleguard: true` skips a row whose `sync_version` is lower than the stored one and counts it in `stale_count`. Requires `SYNC_DECLARED_PROJECTION_ENABLED`. Off, or not declared: the endpoint's Cypher is byte-identical — see "Stale row guard" |
| Domain Settings (DOMAIN-SETTINGS) | `DOMAIN_SETTING_OVERRIDES` (`domain_setting_overrides`, JSON) | `{}` | unset | inactive; gives one domain its own values for a closed list of settings, every other domain keeps the process value — see "Domain settings" |
| Line Provenance Marker (DOMAIN-SETTINGS) | `SYNC_LINE_PROVENANCE_MARKER_ENABLED` (`sync_line_provenance_marker_enabled`) | `True` | unset | active; a declared `line_provenance` marks two-writer rows. `false` is accepted only for a domain, in `DOMAIN_SETTING_OVERRIDES` — see "Domain settings" |
| Match Explanation Catalog (GR-3) | `MATCH_EXPLANATION_CATALOG_ENABLED` (`match_explanation_catalog_enabled`) | `False` | unset | inactive; on, and only for a pack that declares `explanations`, every match row (ranked, abstained, gate-excluded) carries `recommended_actions`: the catalog actions whose trigger matches the row, in catalog order, once each, and its `feature_contributions` follow the catalog's `contribution_ordering`. Off, or no catalog: unchanged — see "Explanation catalog" |
| Subgraph Read (GR-1, GR-2) | `SUBGRAPH_READ_ENABLED` (`subgraph_read_enabled`; + `SUBGRAPH_MAX_HOPS` default `3`, 1–10, and `SUBGRAPH_RESULT_CAP` default `200`, 1–1000) | `False` | unset | inactive; on, the `subgraph` action reads the bounded neighbourhood of one declared node over ontology-declared edge types, tenant-scoped, skipping withdrawn edges. Needs an explicit `subgraph:read` grant outside dev/local/test. Not advertised to Gate. Off: refused before any spec load; nothing else changes — see "Subgraph read" |
| Sync Row Type Validation | `SYNC_ROW_TYPE_VALIDATION_ENABLED` (`sync_row_type_validation_enabled`) | `True` | unset | active; every node-sync row is validated against the spec's declared types before compliance logging or Cypher; any defect refuses the batch (`SyncRowRejectedError`, nothing written) listing every `row <i> <field>: expected <declared>, got <actual>` — see §31 |
| Sync Undeclared Property Refusal | `SYNC_UNDECLARED_PROPERTY_REFUSAL_ENABLED` (`sync_undeclared_property_refusal_enabled`) | `False` | unset | staged; off, undeclared row keys are dropped by the projection and counted in `undeclared_properties`; on, they are row defects that refuse the batch — see §31 |
| Match Dimension Projection | `MATCH_DIMENSION_PROJECTION` (`match_dimension_projection`) | `True` | unset | active (correctness, RU-001); match RETURNs the active dimension scores as `dimension_scores` so Pareto, arbitration and confidence checks see real values; off restores `RETURN candidate, score` |
| Match Dimension Evidence Edges (GR-EVREF B, F-S4-5, S4-R R3) | `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED` (`match_dimension_evidence_edges_enabled`) | `False` | unset | inactive; on, with the match consumer contract, a feature contribution of a dimension that declares `evidence_edges` also carries the `evidence_ref` of the edges on its declared paths from the candidate (steps in order, each a declared type and direction, optional target label and equality filter, so the dimension's own filters are re-stated), deduplicated, ordered and validated against `ENTITY_REF_PATTERN`, plus `evidence_refs_dropped` (non-namespaced values, dropped and never rewritten), read by one bounded Cypher query over the returned rows. Bounded by `MATCH_DIMENSION_EVIDENCE_EDGES_LIMIT` (`match_dimension_evidence_edges_limit`, default `10`, 1–100). Off, or no dimension declares `evidence_edges`: contributions are unchanged — see "Dimension evidence edges" |
| Gate WHERE Row Scope | `GATE_WHERE_ROW_SCOPE` (`gate_where_row_scope`) | `True` | unset | active (correctness, RU-011); match emits `WITH *` before the gate `WHERE` so gates remove candidate rows even after a trailing `OPTIONAL MATCH`; off restores `WHERE` directly after the traversal |
| Match Collapse Traversal Rows | `MATCH_COLLAPSE_TRAVERSAL_ROWS` (`match_collapse_traversal_rows`) | `True` | unset | active (correctness, RU-036); match keeps each candidate's best-scoring traversal row before `ORDER BY … LIMIT $top_n`, so `top_n` counts distinct candidates; off restores one row per path |
| Monoculture Weighted Contribution | `MONOCULTURE_WEIGHTED_CONTRIBUTION` (`monoculture_weighted_contribution`) | `True` | unset | active (correctness, RU-032); the monoculture confidence check measures `weight × value` per dimension; dimensional agreement and the returned `dimension_scores` stay raw; off restores raw-value monoculture |
| Confidence Flag List | `CONFIDENCE_FLAG_LIST_ENABLED` (`confidence_flag_list_enabled`) | `True` | unset | active (consumer contract, SCR-13 / L10); every candidate the W2-03 confidence checks annotate carries `confidence_flag` as `list[str]` (`[]` when no check fired), from both producers; off restores the pre-contract legacy shape (bare string for one flag, a list for two, absent for none), outside the published contract — see §39a |
| Query Defaults Before Derived | `QUERY_DEFAULTS_BEFORE_DERIVED` (`query_defaults_before_derived`) | `True` | unset | active (correctness, RU-016); match applies declared `queryschema` defaults before resolving derived parameters (caller values win); off restores resolve-then-backfill |
| Match Effective Weight Validation | `MATCH_EFFECTIVE_WEIGHT_VALIDATION` (`match_effective_weight_validation`) | `True` | unset | active (correctness, RU-009; runs when request weights are validated, that is when `MATCH_REQUEST_WEIGHT_STRICT_ENABLED` (default `true`) or `SCORE_CLAMP_ENABLED` is on); the ≤ 1.0 ceiling is checked on the merged per-dimension weights scoring will apply, and unknown weight keys are rejected; off restores the supplied-keys-only sum |
| Strict Request Weights | `MATCH_REQUEST_WEIGHT_STRICT_ENABLED` (`match_request_weight_strict_enabled`) | `True` | unset | active (hardening, SC-003 / D3); request `weights` must be a mapping of finite numbers in [0, 1], checked whatever `SCORE_CLAMP_ENABLED` says — see §36b |
| Resolve Requires Created Edge | `RESOLVE_REQUIRES_CREATED_EDGE` (`resolve_requires_created_edge`) | `True` | unset | active (correctness, RU-004); legacy `resolve` raises a ValidationError when no `RESOLVED_FROM` edge was created; off restores an unconditional `resolved` |
| Outcome Map JSON Encoding | `OUTCOME_MAP_JSON_ENCODING` (`outcome_map_json_encoding`) | `True` | unset | active (correctness, RU-005); `outcomes` stores `fingerprint.dimension_weights` as sorted-key JSON that counterfactual generation decodes (legacy repr strings read as empty, never eval'd); off restores the `str(dict)` writer |
| Outcome Preference History | `OUTCOME_PREFERENCE_HISTORY_ENABLED` (`outcome_preference_history_enabled`) | `True` | unset | active; an outcome naming `query_entity_id` is written where `preference_attention` reads — see §30a |
| Health Probe Domain Count Only | `HEALTH_PROBE_DOMAIN_COUNT_ONLY` (`health_probe_domain_count_only`) | `True` | unset | active (hardening, RU-013); `health` for a tenant without a pack reports `<N> domain packs`, not the loaded domain ids; off restores the id list |
| Sync Count From Write Result | `SYNC_COUNT_FROM_WRITE_RESULT` (`sync_count_from_write_result`) | `True` | unset | active (correctness, RU-060); `UNWINDMATCHSET` sync returns `count(n) AS synced_count` and the response adds `unmatched_count`; `UNWINDMERGE` unchanged; off restores `synced_count = len(batch)` |
| Admin Tenant-bound Domain | `ADMIN_TENANT_BOUND_DOMAIN` (`admin_tenant_bound_domain`) | `True` | unset | active (hardening, RU-003); every domain-bearing admin subaction rejects a `domain_id` other than the packet tenant before any load or query; `evaluate` matches as the tenant; off restores the caller-chosen `domain_id` |
| Admin Served Revision Schema Version | `ADMIN_SERVED_REVISION_SCHEMA_VERSION_ENABLED` (`admin_served_revision_schema_version_enabled`) | `False` | unset | opt-in (SERVED-SPEC-ID, #400 F4); admin `get_domain` / `list_domains` served revisions add `schema_version` (`DOMAIN_SPEC_SCHEMA_VERSION`); admin only, off is byte-identical — see "Served spec identity" |
| Pricealignment Float Division | `PRICEALIGNMENT_FLOAT_DIVISION` (`pricealignment_float_division`) | `True` | unset | active (correctness); both ratio operands are cast with `toFloat()` so INTEGER-stored prices are not truncated (450/500 scored 0.0); `false` restores the legacy expression (RU-017 / CEG-COR-006) |
| Arbitration Zero Score Present | `ARBITRATION_ZERO_SCORE_PRESENT` (`arbitration_zero_score_present`) | `True` | unset | active (correctness); a dimension value of 0.0 is evaluated by hard/soft constraints and Pareto dominance instead of being skipped or replaced by `<d>_score`; `false` restores legacy truthiness (RU-018 / CEG-COR-025) |
| Arbitration Objective Direction | `ARBITRATION_OBJECTIVE_DIRECTION` (`arbitration_objective_direction`) | `True` | unset | active (correctness); the arbitration front honours `direction: minimize` (unknown strings maximise with a warning) and keeps at most `front_size_limit` ids, highest composite `score` first, reporting the rest as `trimmed` (`pareto.arbitration.trimmed_ids` in the match response); a missing or non-numeric minimised value ranks as the worst cost (`inf`), not `0.0`; `false` restores maximise-all, unbounded (RU-019 / CEG-COR-026) |
| Learned Weights Tenant Keyed | `LEARNED_WEIGHTS_TENANT_KEYED` (`learned_weights_tenant_keyed`) | `True` | unset | active (correctness) for feedback-enabled domains only (`FEEDBACK_ENABLED` defaults `True` since founder decision D1, 2026-12-31); learned DimensionWeight multipliers are read by the writer's `{dimension, tenant}` keys; `false` restores the inert legacy reader (RU-022 / CEG-COR-030) |
| Learned Weight Renormalization | `LEARNED_WEIGHT_RENORMALIZATION` (`learned_weight_renormalization`) | `True` | unset | active (correctness) for feedback-enabled domains; learning redistributes weight among non-penalised dimensions without raising their sum above the pre-learning (C-22) value, and a learned `0.0` is honoured; `false` restores multiply-only (RU-023 / CEG-COR-083) |
| Signal Weight Proportion CI | `SIGNAL_WEIGHT_PROPORTION_CI` (`signal_weight_proportion_ci`) | `True` | unset | active (correctness) for feedback-enabled domains; stored DimensionWeight `ci_width`/`confidence` come from the win-rate proportion, so an early positive lift is dampened; `false` restores the lift-based formula (RU-027 / CEG-COR-116) |
| Propagation Single Application | `PROPAGATION_SINGLE_APPLICATION` (`propagation_single_application`) | `True` | unset | active (correctness); one outcome event updates each tenant DimensionWeight `boost_factor` once, bounded, and `candidates_affected` counts DimensionWeights; `false` restores the row-multiplying query (RU-028 / CEG-COR-117) |
| Feedback Boost Propagation | `FEEDBACK_BOOST_PROPAGATION_ENABLED` (`feedback_boost_propagation_enabled`) | `False` | unset | retired (CEG-462); the convergence loop writes no `DimensionWeight.boost_factor` and reports `propagation.reason = "boost_propagation_disabled"`; `true` restores the legacy stage for rollback. No engine code reads `boost_factor`, so ranking is identical either way — see §34 |
| Learned Weight Change Record | `LEARNED_WEIGHT_CHANGE_RECORD_ENABLED` (`learned_weight_change_record_enabled`) | `True` | unset | active (governance, CEG-462) for feedback-enabled domains only; every recalculation appends one `DimensionWeightChange` per dimension, never updated or deleted; `false` keeps no history and never moves a weight by itself (with auto-apply on it is the legacy overwrite) — see §34 |
| Learned Weight Auto Apply | `LEARNED_WEIGHT_AUTO_APPLY_ENABLED` (`learned_weight_auto_apply_enabled`) | `False` | unset | dormant (operator decision, issue #462 Decision 1); off: a recalculation is an unapplied candidate and `DimensionWeight.weight` is not written; on: approved automatic recalculation, each write recorded; the only switch under which a recalculation writes a weight — see §34 |
| Learned Weight Admission | `LEARNED_WEIGHT_ADMISSION_ENABLED` (`learned_weight_admission_enabled`) | `True` | unset | active (default on since founder decision D2, 2026-12-31; human admission per candidate); off: admin `apply_weight_proposal` persists nothing and its `{recalculation_id, ...}` / `{revert_recalculation_id, ...}` forms answer `disabled`; on: an approved, evidence-backed recorded candidate is admitted into `DimensionWeight.weight` as a new applied `DimensionWeightChange`, and an admission can be reverted; independent of auto-apply — see §34 "Approved admission" |
| Drift Requires Both Windows | `DRIFT_REQUIRES_BOTH_WINDOWS` (`drift_requires_both_windows`) | `True` | unset | active (correctness); outcomes `metadata.drift` raises no alert unless both a recent and a baseline distribution exist; `false` restores the one-sided divergence (RU-029 / CEG-COR-118) |
| Drift Canonical Signals | `DRIFT_CANONICAL_SIGNALS_ENABLED` (`drift_canonical_signals_enabled`) | `False` | unset | dormant (correctness, SI-29); score-distribution drift has one canonical signal (`calibration.score_distribution_drift`) that `ScoreCalibrator.detect_score_drift` and `hgkr_utils.check_score_drift` delegate to, and `DriftDetector` results are labelled `outcome_dimension_mix` — see §4 |
| Neo4j Driver Bounds | `NEO4J_QUERY_TIMEOUT_ENABLED` (`neo4j_query_timeout_enabled`), `NEO4J_QUERY_TIMEOUT_S` | `True`, `25` | unset | active (hardening, D8); every query, read and write carries a server-enforced transaction timeout in (0, 30) s, and the driver pool comes from `neo4j_pool_size` / `neo4j_max_connection_lifetime` / `neo4j_connection_acquisition_timeout` — see "Neo4j Driver Bounds" |
| Calibration NDCG Abstract Basis | `CALIBRATION_NDCG_ABSTRACT_BASIS_ENABLED` (`calibration_ndcg_abstract_basis_enabled`) | `True` | unset | active (hardening, D6); `run_calibration` with zero pairs is not a pass and `forward_simulate` NDCG uses the abstract ranking's top-k ideal; `false` restores both legacy behaviours exactly — see §4 |
| Drift Insufficient-Data Status | `DRIFT_INSUFFICIENT_DATA_STATUS_ENABLED` (`drift_insufficient_data_status_enabled`) | `True` | unset | active (hardening, SCR-12); `detect_score_drift` and `check_score_drift` report `status` `insufficient_data` (no drift, statistics 0.0) when either sample has no finite value, `computed` otherwise, measured on finite values only, in both SI-29 states; `false` restores main (status `None`) — see §4 |
| Scoring Admission Check | `SCORING_ADMISSION_CHECK_ENABLED` (`scoring_admission_check_enabled`) | `False` | unset | dormant (owner decision 2026-10-29: packs keep being served as on main until the operator enables withholding); when on, admission withholds a pack whose scoring refuses to compile, references an unbound `$parameter`, or declares an HGKR option with no producer — see §16 |
| Scoring Spec Strict Validation | `SCORING_SPEC_STRICT_VALIDATION_ENABLED` (`scoring_spec_strict_validation_enabled`) | `True` | unset | active (CEG scoring audit L2, operator decision D3 2026-11-26): the schema refuses structurally invalid scoring declarations at load. Off: legacy loading (rollback) — see §16 "Scoring spec strict validation" |
| Full-match Admission | `ADMISSION_CHECKS_FULL_MATCH` (`admission_checks_full_match`) | `False` | unset | dormant (owner decision 2026-10-29: packs keep being served as on main until the operator enables withholding); when on, admission requires every declared direction's traversal to assemble and every `$parameter` in gates, traversal and scoring to be bound — see §16 |
| Exclusion Endpoint Validation | `EXCLUSION_ENDPOINT_VALIDATION` (`exclusion_endpoint_validation`) | `False` | unset | dormant (owner decision 2026-10-29: packs keep being served as on main until the operator enables withholding); when on, an exclusion gate declaring `fromnode`/`tonode`, or whose edge does not start at a candidate label of its direction, is refused instead of compiling to an always-true `NOT EXISTS` — see §16 |
| Gate Null Operands From Predicate | `GATE_NULL_OPERANDS_FROM_PREDICATE` (`gate_null_operands_from_predicate`) | `True` | unset | active; a gate's `nullbehavior` applies to exactly the operands its predicate tests (range FAIL rejects NULL bounds; temporalrange null-handles its window per side) — see §21 |
| Composite Subgate Scoping | `COMPOSITE_SUBGATE_SCOPING` (`composite_subgate_scoping`) | `True` | unset | active; a composite's subgates contribute only through the composite (an OR composite is no longer AND-ed with its own subgates) and a subgate scoped to another direction is refused — see §21 |
| Freshness Max-age Validated | `FRESHNESS_MAXAGEDAYS_VALIDATED` (`freshness_maxagedays_validated`) | `True` | unset | active (hardening); a freshness gate defaults `maxagedays` to 1 only when absent and refuses a value < 1 (0 became 1 day, a negative age a future cutoff) — see §21 |
| Prohibited Factor Full Coverage | `PROHIBITED_FACTOR_FULL_COVERAGE` (`prohibited_factor_full_coverage`) | `True` | unset | active (hardening); every gate property field, scoring dimension and sync-row key at any depth is checked, casefolded — see lane D |
| PII Redaction Recursive | `PII_REDACTION_RECURSIVE` (`pii_redaction_recursive`) | `True` | unset | active (hardening); PII detection/redaction/masking reaches list elements (match `candidates`) without mutating the input — see lane D |
| Compliance Audit Soft Sink | `COMPLIANCE_AUDIT_SOFT_SINK` (`compliance_audit_soft_sink`) | `True` | unset | active (hardening); bounded audit buffer, JSON-encoded JSONB metadata, request never fails on audit persistence — see lane D |
| Prohibited Factor Violation Audit | `PROHIBITED_FACTOR_VIOLATION_AUDIT` (`prohibited_factor_violation_audit`) | `True` | unset | active; a blocked attempt leaves one `denied` audit entry before the error propagates (domain `auditonviolation`) — see lane D |
| PII Declared Fields Enforced | `PII_DECLARED_FIELDS_ENFORCED` (`pii_declared_fields_enforced`) | `True` | unset | active; the domain's declared `compliance.pii` fields and `handling` mode apply on the response path — see lane D |
| Causal Attribution Unique Touchpoints | `CAUSAL_ATTRIBUTION_UNIQUE_TOUCHPOINTS` (`causal_attribution_unique_touchpoints`) | `True` | unset | active; attribution weights are computed over unique touchpoints and sum to 1.0 — see lane D |
| Causal Attribution Time Ordered | `CAUSAL_ATTRIBUTION_TIME_ORDERED` (`causal_attribution_time_ordered`) | `False` | unset | dormant (correctness, SI-27); first_touch / last_touch / position_based order touchpoints by their source label's declared `CausalEdgeSpec.source_timestamp_property`, not path distance; untimestamped touchpoints are excluded and counted — see lane D |
| Causal Edge Declared Identity | `CAUSAL_EDGE_DECLARED_IDENTITY` (`causal_edge_declared_identity`) | `True` | unset | active; causal edges match declared node identities, anchor predicates in one WHERE with a bound threshold, MERGE on a stable key — see lane D |
| Causal Validator Batch Edge Type | `CAUSAL_VALIDATOR_BATCH_EDGE_TYPE` (`causal_validator_batch_edge_type`) | `True` | unset | active; declared per-edge temporal validation applies to sync batches — see lane D |
| safe_eval Rejects Keywords | `SAFE_EVAL_REJECT_KEYWORDS` (`safe_eval_reject_keywords`) | `True` | unset | active; keyword arguments in derived-parameter / unit expressions raise instead of being dropped — see lane D |
| Causal Serializer Variable Depth | `CAUSAL_SERIALIZER_VARIABLE_DEPTH` (`causal_serializer_variable_depth`) | `True` | unset | active; causal match explanations follow chains up to the requested depth — see lane D |
| Counterfactual Dedupe and Spec Label | `COUNTERFACTUAL_DEDUPE_AND_SPEC_LABEL` (`counterfactual_dedupe_and_spec_label`) | `True` | unset | active; no duplicate counterfactual scenarios, fingerprints read from the domain's outcome label — see lane D |
| Counterfactual Support Semantics | `COUNTERFACTUAL_SUPPORT_SEMANTICS_ENABLED` (`counterfactual_support_semantics_enabled`) | `True` | unset | active (correctness, SI-26; default on by operator decision 2026-11-24, F08); off restores the legacy `confidence` / `success` output; counterfactual scenarios report co-occurrence `support`, `claim: co_occurrence` and `counterfactual_outcome: untested` instead of a causal `confidence` and an asserted `success` — see lane D |
| Outcome Vocabulary Required | `OUTCOME_VOCABULARY_REQUIRED_ENABLED` (`outcome_vocabulary_required_enabled`) | `True` | unset | active (hardening, Stage 2 follow-up); `feedbackloop.outcome_node_label` has no engine default, and an outcome write or read on a pack that declares none raises `OutcomeVocabularyUndeclaredError`; every served pack declares its label — see §32 |
| Declared Structural Properties Required | `DECLARED_STRUCTURAL_PROPERTIES_REQUIRED_ENABLED` (`declared_structural_properties_required_enabled`) | `True` | unset | active (hardening, Stage 2 follow-up); the exclusion edge / target property, community property and geo coordinate / id properties are declarations; a pack whose gate, scoring dimension or GDS job uses one undeclared is withheld (`undeclared structural property: …`); every served pack declares what it uses — see §32 |
| Preference Attention Declared Community | `PREFERENCE_ATTENTION_DECLARED_COMMUNITY_ENABLED` (`preference_attention_declared_community_enabled`) | `True` | unset | active (correctness, Stage 2 follow-up); `preference_attention` compares the outcome nodes' `metadata.outcome_community_property` (default: the candidate's declared community property) instead of a hardcoded `community_id`; no served pack uses the dimension — see §32 |
| Communitymatch Membership Scoring | `COMMUNITYMATCH_MEMBERSHIP_SCORING_ENABLED` (`communitymatch_membership_scoring_enabled`) | `False` | unset | dormant (correctness, SI-19 / SI-20); `communitymatch` scores community membership equality only (`soft_match` no longer grades by numeric id distance) and an undeclared `bias` is 1.0 instead of 1.5 — see §32 |
| Preference Attention Metadata Required | `PREFERENCE_ATTENTION_METADATA_REQUIRED_ENABLED` (`preference_attention_metadata_required_enabled`) | `True` | unset | active (hardening); a pack whose `preference_attention` dimension declares no `metadata.success_value` is withheld at admission (`undeclared scoring metadata: …`) instead of failing every match in the scoring compiler; no served pack uses the dimension — see §32 |
| PacketStore Packet-Identity Dedup | `PACKET_STORE_PACKET_IDENTITY_DEDUP_ENABLED` (`packet_store_packet_identity_dedup_enabled`) | `True` | unset | active (hardening, RU-078); `packet_store.content_hash` is the SDK `transport_hash`, so distinct packets with equal payloads are both stored, and a packet whose INSERT is skipped as a duplicate writes no hop/delegation/lineage rows; off restores the `payload_hash` key and unconditional child rows — see §7 |
| PacketStore RLS Tenant Session | `PACKET_STORE_RLS_TENANT_SESSION_ENABLED` (`packet_store_rls_tenant_session_enabled`) | `True` | unset | active (hardening, RU-079); `persist` and `record_outcome` set the transaction-local `app.current_tenant` GUC to the packet's / call's tenant before writing, so an `l9_product` DSN satisfies the DDL's RLS policies; off issues no `set_config` — see §7 |
| Inference Geography USPS Zones | `INFERENCE_GEO_USPS_ZONES_ENABLED` (`inference_geo_usps_zones_enabled`) | `True` | unset | active (correctness, RU-084); `infer_geography_from_postal_code` maps the ZIP first digit to its USPS zone (0-1 Northeast, 2-3 Southeast, 4-6 Midwest, 7 South, 8-9 West) and emits nothing when the entity declares a non-US `country`; off restores the five-digit threshold ladder. The rule also needs `graph_inference_feedback_enabled` and domain authorization — see §13 |
| Inference Persona Token Match | `INFERENCE_PERSONA_TOKEN_MATCH_ENABLED` (`inference_persona_token_match_enabled`) | `True` | unset | active (correctness, RU-088); `infer_buyer_persona` matches a keyword only as a whole job-title token (split on `[^a-z0-9&]+`), so "Marketing Coordinator" no longer matches `coo`; the personas, keywords, precedence and confidences are the domain's declaration (`plugins.inference_rule_parameters.infer_buyer_persona`; Stage 2 follow-up — the engine carries no keyword list and an undeclared rule infers nothing, an authorized but undeclared one withholds the pack); off restores substring matching — see §13 |
| Inference Input Parsing Strict | `INFERENCE_INPUT_PARSING_STRICT_ENABLED` (`inference_input_parsing_strict_enabled`) | `True` | unset | active (correctness, RU-089); `infer_company_size_tier` falls back to `employees`/`revenue` only when the primary field is absent and parses each value separately (an unparseable employee count falls back to revenue), and `infer_email_domain_from_website` emits the URL hostname without port, userinfo or `www.`; off restores the legacy parsing — see §13 |
| Packet Audit on Cancel | `PACKET_AUDIT_ON_CANCEL_ENABLED` (`packet_audit_on_cancel_enabled`) | `True` | unset | active (correctness, RU-086); a handler the SDK cancels on timeout persists one failed request/response pair (`engine_data={"error": "handler_cancelled"}`) under `asyncio.shield` before the cancellation is re-raised; off records no pair for a cancelled handler — see §19 |
| Capability Record Binding | `CAPABILITY_RECORD_BINDING_ENABLED` (`capability_record_binding_enabled`) | `True` | unset | active (hardening, RU-090); `CapabilityValidator.validate_action` authorizes only an object equal to the registered record (incl. `proof_hash`) and reads revocation, expiry, tenant and actions from that record; `expires_at` is part of `proof_hash`, so the admin `delegate_capability` response carries a different `proof_hash` value; off restores the legacy checks and hash input — see §12 |
| Health Absent Confidence Counts | `HEALTH_ABSENT_CONFIDENCE_COUNTS_ENABLED` (`health_absent_confidence_counts_enabled`) | `True` | unset | active (hardening); an absent field confidence is "no signal", only an explicit confidence < 0.70 discounts a populated field; batch/report forward `field_confidences` (RU-108 / CEG-COR-044) — see §15 |
| Health Range Gate Fields | `HEALTH_RANGE_GATE_FIELDS_ENABLED` (`health_range_gate_fields_enabled`) | `True` | unset | active (hardening); range/window bound properties (`candidateprop_min/max/start/end`) are gate-critical in health readiness (RU-109 / CEG-COR-045) — see §15 |
| Health Blocked Score Scale | `HEALTH_BLOCKED_SCORE_SCALE_ENABLED` (`health_blocked_score_scale_enabled`) | `True` | unset | active (hardening); a blocked readiness reports the 60% gate component `round(gc*60, 2)` so the score is monotonic in gate completeness (RU-110 / CEG-COR-046) — see §15 |
| Health Priority Staleness | `HEALTH_PRIORITY_STALENESS_ENABLED` (`health_priority_staleness_enabled`) | — | — | **retired 2026-11-15** with the enrichment priority it tuned (the trigger moved to EIE) — see §15 |
| Legacy Chassis Auth | `LEGACY_CHASSIS_AUTH_ENABLED` (`legacy_chassis_auth_enabled`) | `True` | unset | active (hardening, dev/test-only legacy chassis); with `L9_API_KEY` set, `chassis_app.create_app` registers `BearerAuthMiddleware` (`/v1/health` public) and POST `/v1/execute` returns 403 for a tenant outside the token's `allowed_tenants` while `TENANT_AUTH_ENABLED`; the factory also refuses to build outside dev/local/test while `REQUIRE_SDK_CHASSIS_IN_PROD` (RU-082 / CEG-COR-039); off restores the unauthenticated factory — see §11 |
| Legacy Chassis Status Mapping | `LEGACY_CHASSIS_STATUS_MAPPING_ENABLED` (`legacy_chassis_status_mapping_enabled`) | `True` | unset | active (correctness, dev/test-only legacy chassis); `chassis.actions.execute_action` attaches an HTTP status hint that POST `/v1/execute` honours: circuit open → 503 + `Retry-After`, `ChassisError` (e.g. `FeatureNotEnabled`) → its `status_code`, engine `ValidationError` → 422, other `EngineError` → 500 with its message, anything else → 500 `Internal server error` (the exception text stays in logs and the persisted response packet) (RU-083 / CEG-COR-087 / CEG-COR-088); off restores 200 for circuit open and the keyword mapping with the raw exception text — see §11 |

### Knownness coverage and abstention (GR-KNOWN, default off)

Unknown dimensions contribute nothing to a score, so a candidate whose dimensions are mostly unknown
scores low and ranks below a candidate with one known dimension. Its utility is **unknown**, not
lower (finding F-S4-2: S3 ranked C0 first only because it was the one candidate with a known
effort).

- `match_knownness_coverage_enabled`: every match row carries `known_weight_fraction`, the sum of
  |effective weight| over the dimensions `dimension_known` marks known, divided by the sum over all
  weighted dimensions, in [0, 1]. It is computed in the match Cypher; the weights are a bound
  parameter. It is absent when the knownness projection is off or no dimension carries weight.
- `match_knownness_abstain_enabled`: a row whose unknown weight exceeds
  `match_knownness_max_unknown_weight` (default `0.4`, 0–1) is not ranked. The Cypher orders such
  rows after every ranked row before `LIMIT`, so they never displace a ranked row. Each keeps its
  partial score and is reported with `eligible: false`, `rank: null` and
  `abstained: "insufficient_evidence"`. Ranked rows keep their relative order and are numbered from
  1; `total_candidates` counts them only. Gate-exclusion diagnostic rows follow the abstained rows.
  Score normalization, when on, still spans every returned score.

With both flags off, the query and the response are byte-identical to before. The keys are optional
in `contracts/payloads/match-response.schema.yaml` and `engine/models/payloads.py::MatchCandidate`.
Witnesses: `tests/integration/test_knownness_abstention.py` (S2 l9-org snapshot: C0 0.75, C1–C3 0.5;
with a 0.4 bound C1–C3 abstain and C0 is the only ranked row) and
`tests/unit/test_knownness_abstention.py`.

### Subgraph read (GR-1, GR-2, `SUBGRAPH_READ_ENABLED`, default off)

The `subgraph` action reads the bounded neighbourhood of one node. Request
(`contracts/payloads/subgraph-request.schema.yaml`): `subject_label` (a declared ontology label with
a sync `idproperty`), `subject_id`, `edge_types` (1–16 declared ontology edge types), `direction`
(`out`, `in` or `both`; default `out`), `max_hops` (1 to the lower of `SUBGRAPH_MAX_HOPS` and
`MAX_HOP_HARD_CAP`) and `limit` (1 to `SUBGRAPH_RESULT_CAP`; default the cap). Any defect is a
`ValidationError` before any Cypher.

- Breadth-first, one query per hop over the frontier (never a variable-length path). Only sanitized,
  ontology-declared edge types are interpolated; every value is a parameter.
- The tenant's database only, and `_tenant` must match on every node and on every edge that carries it.
- Withdrawn edges (`_withdrawn`, #666) are never traversed; `withdrawn_skipped` counts them.
- At most `limit` nodes and `limit` edges. A node with no declared identity is not traversed.
  `truncated` reports a cut: `nodes`, `edges`, or `frontier` (a hop query hit its row cap). It does not
  speak of `max_hops`.
- **Fact status.** With `MATCH_FACT_STATUS_ENABLED` on and a pack that declares `factstatus`, each edge has a
  `status` (`confirmed`, `unconfirmed`, or null for not known), as `match` gives the same fact. An edge whose fact
  is retired by its other edge is left out and counted in `retired_skipped`. `hop_bound_cut` says whether
  `max_hops` left edges unread. Off, or no block: the statements and the answer are byte-identical
  (`tests/integration/test_subgraph_fact_status.py`).
- Nodes carry only their label's declared properties. Edges carry `evidence_ref` (null for taxonomy edges).
  Order: hop, then label, id and edge type, so equal requests return equal results.
- Authorization: `subgraph:read`, which never falls into the public-read default that other `*:read`
  capabilities have when a pack declares none (`engine/auth/capabilities.py` `EXPLICIT_GRANT_READS`).
- Not deployed: `subgraph` is absent from the checked-in `L9_ALLOWED_ACTIONS`, so the deployed SDK inbound
  policy refuses it until both that allowlist and Gate advertisement are approved (in-process callers only).

**GR-2** (objective-conditioned view) is this action with an Objective subject, for example
`{subject_label: Objective, subject_id: OBJ-1, edge_types: [ADVANCES], direction: in, max_hops: 1}`.
There is no second action. Per-row scoring context stays with `match` (`match_explanation`, GR-3).

Cost without fact status: at most `max_hops` round trips plus one withdrawn count each, each reading at most
`2 × limit + 1` rows. Measured p95 on the S2R snapshot (every declared edge type, `both`,
`max_hops` 3, `limit` 200, 20 calls): about 80 ms, recorded, not asserted
(`tests/integration/test_subgraph_read.py`). Witnesses: that file and `tests/unit/test_subgraph_read.py`.

### Explanation catalog (GR-3, `MATCH_EXPLANATION_CATALOG_ENABLED`, default off)

A pack may declare an explanation catalog (`explanations` in its spec: `contribution_ordering` and
`recommended_actions`, each `{action_id, when, message}`). With the flag on, the match handler renders
it onto every row of a pack that declares one:

- `recommended_actions` lists the catalog actions whose trigger matches the row, in catalog order and
  once per `action_id`: `missing_evidence` fires when the row's `missing_evidence` is non-empty,
  `failed_gate` when its `failed_gates` is non-empty, `ineligible` when `eligible` is `false`. A row
  with no matching trigger gets `[]`. `low_score` never fires: no score threshold is defined.
- `feature_contributions` is ordered by `contribution_ordering` (`deterministic_feature_id`, or
  `score_desc` with `feature_id` as the tie-break).

The `explanation` string, scores, ranks and order are unchanged. A pack without `explanations`, or
the flag off, returns byte-identical output (tests/integration/test_explanation_catalog_wiring.py).

### Gate blocking nodes (GR-GATEDIAG, `MATCH_GATE_BLOCKING_NODES_ENABLED`, default off)

`match_gate_blocking_nodes_enabled` is `False` by default. The gate-exclusion diagnostic
(AG-04R GAP-3, `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`) names the gate a candidate failed, but not which
node made it fail (finding F-S4-4: "which decision blocks C1" was answerable only from the
records).

With both flags on, every failed **exclusion** gate on a diagnostic row carries:
- `blocking_nodes`: `{node_id, label, edge_type}` for each node the gate's own predicate found:
  the same candidate-anchored edge, target property and operand as the compiled
  `NOT EXISTS { MATCH (candidate)-[:EDGE]->(excluded) WHERE excluded.<prop> = <operand> }`.
  `node_id` is the target label's declared id property, `label` the declared target label the
  node carries. Ordered by `node_id`.
- `blocking_nodes_truncated`: `true` when more nodes blocked than
  `match_gate_blocking_nodes_limit` (default `10`, 1–100) reports.

Both are computed in the diagnostic Cypher (a `COLLECT {}` subquery evaluated only for a failed
exclusion gate); every value is a parameter and every identifier passes `sanitize_label`.

A traversal gate fails because a required path is **missing**, so it has no blocking node; its
entry carries neither key, and neither does any other gate type. Ranked rows are untouched.
With the flag off, failed-gate entries are byte-identical to before. The keys are optional in
`contracts/payloads/match-response.schema.yaml` and `engine/models/payloads.py::FailedGate`.
Witnesses: `tests/integration/test_gate_blocking_nodes.py` (S2 l9-org snapshot: C1 is blocked by
`DQ-3`, C3 by `DN-D1`) and `tests/unit/test_gate_blocking_nodes.py`.

### Edge evidence refs (GR-EVREF, `MATCH_EDGE_EVIDENCE_REFS_ENABLED`, default off)

`match_edge_evidence_refs_enabled` is `False` by default. A ranked match row named no evidence an
agent could follow (finding F-S4-5: every `evidence_refs` was `[]`; ACCEPTANCE-MATRIX row 10,
PREREG B6), although relationship sync stores an `evidence_ref` on every edge it writes.

With the flag on, every returned (ranked) row carries:
- `evidence_refs`: the `evidence_ref` of the edges that admitted the candidate, deduplicated,
  ordered by value and capped at `match_edge_evidence_refs_limit` (default `10`, 1–100):
  - every traversal step, re-bound under a path variable and filtered by the very gate `WHERE`
    the match applies, so an edge counts when it lies on a traversal row of the candidate that
    passes every gate. An edge a traversal gate constrains (its type, leaving the candidate) counts
    only when it also satisfies that gate's target predicate, so a row cites only edges bound to
    the request: an `OBJ-1` request does not cite the candidate's `ADVANCES` edge to `OBJ-2`
    (audit E2 on #690). Other gate-admitted traversal rows of the candidate still count;
  - every top-level traversal gate of the direction, mirrored with a relationship variable and
    the gate's own bound operand, so an edge counts when it is one the gate's `EXISTS` found.
- `evidence_refs_dropped`: how many stored values of those edges are not a namespaced ref
  (`ENTITY_REF_PATTERN`). They are dropped, never rewritten. A capped valid ref is not counted.

Both are computed in the match Cypher (a `COLLECT {}` subquery over a `UNION`), after the
ranking `ORDER BY ... LIMIT $top_n`, so only kept rows pay for it; the pattern and the cap are
parameters and every identifier passes `sanitize_label`. No Python filter runs: the handler only
lifts the result onto the row. Gate-then-score is unchanged.

Out of scope: scored-dimension refs (`feature_contributions[].evidence_refs` stays as
`MATCH_CONSUMER_EVIDENCE_REFS_ENABLED` sets it), exclusion-gate and property-gate edges, and
gate-excluded diagnostic rows. An edge written by node sync as a taxonomy edge carries no
`evidence_ref`, so it contributes nothing: on the S2 l9-org snapshot, whose `ADVANCES` is a
taxonomy edge, every row reports `[]`. With the flag off, rows carry neither key and the query is
byte-identical to before. The keys are optional in
`contracts/payloads/match-response.schema.yaml` and `engine/models/payloads.py::MatchCandidate`.
Witnesses: `tests/integration/test_match_edge_evidence_refs.py` (l9-org pack shape with
`ADVANCES` by relationship sync; S2 snapshot byte-identity) and
`tests/unit/test_match_edge_evidence_refs.py`.

### Fact status (FACT-STATUS, `MATCH_FACT_STATUS_ENABLED`, default off)

`match_fact_status_enabled` is `False` by default. It reports the evidence behind the facts a traversal gate
read and decides nothing: withdrawal stays the relationship-evidence contract's, and no gate, score or
order reads the status. It applies only to a match direction that the pack's `factstatus` block covers:

```yaml
factstatus:
  - gate: <traversal gate>            # gives direction, edge type, target label and request filter
    observerproperty: <property>      # names the newest observation, on the candidate ...
    observeredge: {type: ..., to_label: ...}   # ... or, optional, on the node this edge leads to
    evidencerefprefix: '<text>{observer}<text>'
```

A fact is every edge of the gate's type from the candidate to one target. With `observeredge` it rests on that
edge too and has the weaker status of the two; both are then listed, `observeredge`'s first, with that one status.
Such a pack gives the edge a traversal gate of its own, so a candidate without it is retired and not ranked.

| Status | When |
|---|---|
| `confirmed` | a live edge's `evidence_ref` starts with the prefix of the newest observation |
| `unconfirmed` | a live edge exists and none does. That does not say the fact ended |
| `retired` | every edge is withdrawn |

- **Row.** `fact_status: {status, facts: [{type, object: {label, id}, status, evidence_ref}], truncated}`. A
  retired fact also has `withdrawn: {version, reason, at}`. The row's status is that of its best fact.
- **Response.** `retired_candidates: {rows: [{candidate: {<id>}, fact_status}], truncated}` lists the
  candidates whose asked facts are all retired. They are not ranked.
- **Not known.** A missing `fact_status` or `retired_candidates` means not known, never `confirmed`.
  `fact_status_gaps` then names it: `retired_candidates` when that read failed or may be incomplete, or the id of a
  candidate that a sync changed during the read. The key is absent when nothing is missing.
- **Consistency.** A ranked row's facts are read by the statement that scores it. The ids of retired candidates are read
  before it and the retired list after it. A row that ranked and is retired in the same or the next read, and a
  candidate that was retired before and is in neither list after, are named in the gaps and get no status.
- **Bound.** `match_fact_status_limit` facts per row and rows in the list. A cut sets `truncated` and
  never changes a row's own status, because the best facts come first. With `truncated: false` a row's status is
  the status of its best listed fact.
- **With `withdrawn_edges_excluded_enabled` off** the gate still admits a candidate over a withdrawn edge. Its
  row then says `retired`. Turn both on together.

Witnesses: `tests/unit/test_fact_status.py`, `tests/integration/test_l9_ops_currentness.py` and
`tests/integration/test_l9_ops_currentness_isolation.py` (a pack without the block: same statements, same answers).

### Null-pass gate marker (M2-L5A, `MATCH_NULL_PASS_GATE_MARKER_ENABLED`, default off)

`match_null_pass_gate_marker_enabled` is `False` by default. A gate with null behaviour PASS lets a
candidate through when a value it tests is null; the compiled clause is
`(candidate.x IS NULL OR …)`. With the flag off, nothing tells the caller which gates passed
that way.

With the flag on, every ranked match row carries `null_passed_gates`. It lists, in gate order,
each top-level PASS gate for which a candidate property the gate tests is absent or null on that
candidate:
- The properties come from `GateCompiler.last_null_pass_candidate_props`. That is the compiler's
  record of the exact operands its null wrap covers, taken from the predicate's own operand list
  (RU-042) or from the gate's `candidateprop`.
- A null **request** parameter is not listed; it is the caller's own input.
- A subgate compiles only through its composite (RU-043), so a PASS subgate is listed under
  its enclosing top-level composite, with the properties of all its PASS subgates. For an OR
  composite the name means a covered property was null; the candidate may also have passed
  through another subgate.
- Traversal and other FAIL gates never pass on a null and are never listed.
- Rows appended by the gate-exclusion diagnostic are not marked.

The flag only adds the key. Which candidates pass, their scores and their order are unchanged,
and with the flag off the response has no such key. Witnesses:
`tests/integration/m2_knownness/test_knownness_real_graph.py` and
`tests/unit/test_m2_p04_knownness.py`.

### Dimension evidence edges (GR-EVREF B, `MATCH_DIMENSION_EVIDENCE_EDGES_ENABLED`, default off)

`match_dimension_evidence_edges_enabled` is `False` by default. A feature contribution could cite
only a candidate property (`evidence_ref_property`, AG-04R GAP-2), so a graph-computed dimension
cited nothing, although relationship sync stores an `evidence_ref` on every edge (F-S4-5; S4-R R3).
A scoring dimension may optionally declare the paths its expression walks (`l9-org-r`'s reach):

```yaml
evidence_edges:
  paths:                          # one or more paths from the candidate, steps taken in order
    - - {type: RESOLVES, direction: out, to_label: Finding, where: {finding_state: open}}
      - {type: BLOCKS, direction: out, to_label: Capability}
      - {type: DEPENDS_ON, direction: in, to_label: Capability, min_hops: 0, max_hops: 3}
    - - {type: DELIVERS, direction: out, to_label: Capability}
      - {type: DEPENDS_ON, direction: in, to_label: Capability, min_hops: 0, max_hops: 3}
```

Each step is a declared edge type in a direction relative to the walk (`out` leaves the node
reached so far, `in` arrives at it), repeated `min_hops..max_hops` times (default `1..1`), ending
on an optional declared `to_label` with optional `where` equalities on its declared properties;
a path takes at most `max_hop_hard_cap` hops. The dimension's filters are thus re-stated: a closed
finding's edges are never cited (audit E3 on #690), nor is another candidate's `RESOLVES`.

With the flag and the match consumer contract on, such a dimension's contribution carries
`evidence_refs` (its property refs, then the `evidence_ref` of every edge on a declared path,
deduplicated, ordered, capped at `match_dimension_evidence_edges_limit`, default `10`, 1–100; an
edge ref counts as evidence for a required feature) and `evidence_refs_dropped` (stored values that
are not a namespaced ref, dropped and never rewritten). One bounded Cypher query over the returned
rows reads them, one `MATCH` per path; identifiers pass `sanitize_label`, every value is a
parameter, and no Python filter runs. A property-computed or declared value cites its record through `evidence_edges.properties` (R3 part 3): candidate string properties whose stored value, if a namespaced ref, is cited as-is through the same query; `paths` and `properties` are each optional, but one is required.

Flag off, or no active dimension declaring `evidence_edges` (the frozen `l9-org` declares none):
contributions are byte-identical. The keys are optional in `ScoringDimensionSpec`,
`match-response.schema.yaml` and `FeatureContribution`. Witnesses:
`tests/integration/test_dimension_evidence_edges.py`, `tests/unit/test_dimension_evidence_edges.py`
and the auditor's E1-E3 in `tests/unit/test_l9_org_pack_audit.py`.

### Outcome evaluation binding (OUTCOME-BIND, `OUTCOME_EVALUATION_BINDING_ENABLED`, default off)

`outcome_evaluation_binding_enabled` is `False` by default. Without it, `outcomes` takes a
caller-supplied `match_id` that the `match` response does not carry, and nothing ties a
recorded outcome to the evaluation it answers (campaign CEG-DOMAIN-NEUTRAL-DOGFOOD,
`lanes/VERIFY/PREREG.md` F4; needed for S5, `FIRST-PROOF.md` §8).

With the flag on:
- `match` adds `match_id`, equal to its per-call `query_id`.
- `outcomes` accepts `evaluation_id` and `spec_digest`, copied from the match response's
  `evaluation` block (turn on "Match evaluation coordinates" for it). They are a pair:
  - one without the other, a non-string, or a malformed value (`e_<64 hex>`, `sha256:<64 hex>`)
    raises `ValidationError`;
  - a `spec_digest` that is not the tenant's served revision raises
    `OutcomeEvaluationMismatchError` (detail `outcome_evaluation_spec_mismatch`).

  Both checks run before any write. The spec and the revision are taken from one load.
- An accepted pair is stored on the outcome node (`evaluation_id`, `spec_digest`) in the same
  write as the outcome, in both the new and the keyed (`outcome_id`) form, through `$`
  parameters. Both names are reserved outcome properties, so no preference-history write can
  set them.
- A keyed replay that supplies a pair must name the pair stored with the outcome. A different
  pair, or a pair for an outcome first recorded without one, raises `ValidationError`: a
  replay writes nothing, so it could never persist the new pair.
- No pair supplied: nothing is stored and nothing is checked. A binding is never invented.
- The sync `outcome` path does not take a binding.

Off, both handlers are byte-identical and the two keys are ignored. Witness:
`tests/unit/test_outcome_evaluation_binding.py` (goldens taken before the change) and
`tests/integration/test_outcome_evaluation_binding_real_graph.py`.

### Outcome fingerprint from the recorded match (WP3, `OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED`, default on since founder decision D3, 2026-12-31)

| Feature | Flag | Default | Compose | Status |
|---|---|---|---|---|
| Outcome fingerprint from the recorded match (WP3) | `OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED` (`outcome_fingerprint_from_recorded_match_enabled`) | `True` | unset | active (default on since founder decision D3, 2026-12-31); on, `outcomes` writes the outcome with the scores CEG itself recorded for the cited match and candidate. Off: byte-identical, no store read |

`outcome_fingerprint_from_recorded_match_enabled` is `False` by default. A consumer reports an
outcome with `match_id`, `candidate_id` and `outcome`, and no scores. The outcome node then holds
no `dimension_scores`, so weight learning has nothing to read. The packet id a consumer holds
(`match_packet_id`) is the id of the wire packet, which is never a `packet_store` row, so it cannot
find the match. `match_id` can: it is the `query_id` in the body of CEG's own stored response.

With the flag on, `handle_outcomes`:

1. Validates the caller's fingerprint as before. A request the writer refuses reads no store.
2. Reads `PacketStore.get_match_response(tenant, match_id)`.
3. Finds the cited candidate among the recommended rows, by the id property of each candidate
   label of the recorded `match_direction` (the property `handle_match` identified its rows by).
4. Resolved, writes the outcome with the record in place of the caller's claims:

   | Fingerprint key | Value written |
   |---|---|
   | `dimension_scores` | the recorded row's. A record without per-dimension scores removes the caller's |
   | `active_dimensions` | the recorded dimensions |
   | `candidate_count` | the recorded `total_candidates` (the number of recommended rows when the body holds no usable count) |
   | `dimension_weights` | the recorded `scoring_meta.weights_used`, only when the match recorded its effective weights (below). Otherwise the caller's value, normally absent, is left |
   | `gates_passed`, `match_direction`, `was_selected` | the caller's, unchanged. The recorded direction is not written to the node |

5. Takes nothing from the record, and writes the caller's fingerprint exactly as today, when:
   - the store has no usable record (store off, no row, two rows, a malformed body, a store error);
   - the recorded direction names no candidate label of the served spec;
   - the candidate was not recommended in that match (absent, gate-excluded, abstained, served twice);
   - the payload's `spec_digest` or `evaluation_id` differs from the recorded match's, or
     `fingerprint.match_direction` differs from the recorded direction. Scoring context from one
     spec revision, evaluation or direction is never mixed into an outcome that names another.
     The comparison reads the payload keys whether or not "Outcome evaluation binding" is on.
6. Stores where the scores came from, in both writer forms, through `$` parameters. All four are
   reserved outcome properties:

   | Node property | Value |
   |---|---|
   | `scoring_context_source` | `ceg_recorded_match`; `caller` when nothing resolved and the caller sent `dimension_scores`; `none` otherwise |
   | `scoring_context_weights_recorded` | whether the match recorded its effective weights. Null unless resolved |
   | `scoring_context_candidate_rank` | 1-based rank among the recommended rows served. Null unless resolved |
   | `scoring_context_match_packet_id` | the `packet_store` row of CEG's response. Null unless resolved |

7. Adds `scoring_context` to the reply: `recorded`, `caller` or `none`.
8. Under `OUTCOME_PERSISTENCE_ENABLED` (§10), links the outcome to the resolved row
   (`record_outcome`), so the update hits without a caller `match_packet_id`. Nothing resolved:
   the caller's `match_packet_id` is used as before.

A keyed replay (`outcome_id` already recorded) reads no store. One graph read by `outcome_id`
precedes the store read; a failure of that read raises `ExecutionError` and writes nothing. The
replay's reply reports the stored `scoring_context_source`. An outcome stored before the flag has
none: it reports `caller` when it holds `dimension_scores`, else `none`. The sync `outcome` path
does not take the record.

**Prerequisites.** Each one missing means nothing resolves, and the outcome is written as today.

- `PACKET_STORE_ENABLED=true` and `PACKET_STORE_DSN` at match time, so the match response is
  stored (§7), and at outcome time, so it can be read. With the store off, every outcome under this
  flag logs one `store_disabled` warning.
- `engine/packet/packet_store.sql` re-applied: it adds the `match_query_id` column, its insert
  trigger and `idx_ps_match_query`. A database without the column answers no record.
- Match responses stored before the DDL was re-applied have a null `match_query_id` and are not
  found, unless an operator runs the backfill documented beside the column in
  `packet_store.sql`.
- Effective weights are recorded only when `MATCH_EVALUATION_COORDINATES_ENABLED` was on at
  match time. Without it `scoring_meta.weights_used` is the request's weights, which are not
  taken; scores, dimensions and count still are.
- `MATCH_DIMENSION_PROJECTION` on at match time (ships `True`), or the record has no
  per-dimension scores.

**Residual assumptions.**

- The match row is stored under `actor_tenant` = the ingress packet's actor, while
  `handle_outcomes` receives the packet's `org_id`. For a Gate-routed packet the two differ when
  Gate names an actor other than the organization (reproduced 2026-12-21,
  `tests/integration/test_outcome_recorded_match_gate_actor.py`). Under this flag the chassis
  binds the verified packet's actor (`engine/packet/actor_context.py`), and the read and the
  outcome linkage key on `actor_tenant = actor AND org_id = tenant` with the RLS GUC set to the
  actor. With the flag off, or no actor bound (reconstructed request), the actor is the tenant.
  The organization is compared in every case, so another organization's row is never found, even
  under a shared actor or one named like the organization. A row without an `org_id` is found by
  nobody; CEG stores none, every packet names its organization.
- The stored response is the redacted one. A pack whose `compliance.pii` transforms the
  candidate's id property stores a value `candidate_id` does not equal, so nothing resolves.
- An outcome without an evaluation binding is not checked against the served revision: scores
  recorded under an earlier spec revision are attached, with that revision's dimension names.

Off, `outcomes` is byte-identical: the same Cypher, parameters and reply, and no store or graph
read is added. Outcomes written while the flag was on keep the four properties; no reader depends
on them with the flag off. `apply_weight_proposal`, `score_feedback` and the signal-weight learner
are unchanged. Witness: `tests/unit/test_outcome_recorded_match_fingerprint.py` (flag-off goldens
taken before OUTCOME-BIND), `tests/unit/test_match_scoring_context.py`, and
`tests/integration/test_outcome_recorded_match_fingerprint.py` (real Neo4j and PostgreSQL: a real
match stored through `PacketStore.persist`, then an outcome with no fingerprint).

### Outcome unattached signal (OUTCOME-UNATTACHED, `OUTCOME_UNATTACHED_SIGNAL_ENABLED`, default off)

`outcome_unattached_signal_enabled` is `False` by default. `outcomes` records the outcome node and
links it with `RESULTED_IN` from the candidate found by its declared id (RU-002). A `candidate_id`
that matches no node was recorded with no edge, and the response was the same as for an attached
outcome: the link was dropped silently.

With the flag on:
- Both outcome writes (the new and the keyed `outcome_id` form) also return `resulted_in_edges`:
  the number of candidate `RESULTED_IN` edges the write that created the outcome made. A query
  entity's preference-history `RESULTED_IN` edge into the same outcome is not counted.
- `outcomes` adds `outcome_not_attached: true` when the causal gate allowed the edge and the
  outcome has none. The outcome itself is still recorded.
- A causal rejection is unchanged: `rejected_count: 1`, no `outcome_not_attached`.
- A keyed write also stores that count and its causal decision on the outcome node
  (`resulted_in_candidate_edges`, `resulted_in_permitted`; both reserved outcome properties). A
  keyed replay creates nothing and returns the stored values, so it is judged by the first write,
  not by its own `confidence` / `source_ts` / `target_ts`, which are not part of the outcome's
  identity. It reports the same signal as the first write. An outcome first written with the flag
  off has neither, and its replay claims nothing.
- The sync `outcome` path shares the writer and returns the count, but its result does not report
  the signal.

Off, `outcomes` is byte-identical: the write stores and returns nothing new and the response has
no new key. Keyed outcomes written while the flag was on keep `resulted_in_permitted` and
`resulted_in_candidate_edges`; no reader depends on them with the flag off.
Witness: `tests/unit/test_outcome_unattached_signal.py` (goldens taken before the change) and
`tests/integration/test_outcome_unattached_signal_real_graph.py`.

### Match response contract envelope (CONTRACT-ENVELOPE, `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED`, default off)

`match_response_contract_envelope_enabled` is `False` by default. The draft
`contracts/payloads/match-response.schema.yaml` requires the envelope's identity fields
(`contract_version`, `domain`, `domain_spec_version`, `model_version`), which `handle_match` never
emitted. The request side already admits both forms (`match_request_contract_admission`): a request
carrying `contract_version` is admitted as `MatchRequest` and mapped onto the legacy keys.

With the flag on, the response to a **contract-form** request adds:
- `contract_version`: the admitted request's;
- `domain` and `domain_spec_version`: the served spec's `domain.id` and `domain.version`;
- `model_version`: `"ceg-" + engine.__version__`, the one versioned scoring source.

Such a response validates against the draft schema with no violation. A **legacy-form** request's
response is unchanged and keeps the documented gap (no envelope fields). With the flag off, every
response is byte-identical to before. A row's `entity_ref` is optional in the schema and in
`MatchCandidate`: present only when a namespaced ref is stored, never derived or invented.
Witness: `tests/integration/test_match_response_contract_flags.py` (real Neo4j, strict validator).

### Match evaluation coordinates (GAP-4, `MATCH_EVALUATION_COORDINATES_ENABLED`, default off)

`match_evaluation_coordinates_enabled` is `False` by default. Without it a match result cannot be
reproduced or proven from the response alone: `query_id` is minted per call and
`scoring_meta.weights_used` echoes the request weights (`{}` when none are sent), so a spec swap
between two calls is undetectable (campaign CEG-DOMAIN-NEUTRAL-DOGFOOD,
`lanes/VERIFY/S4-RESULT.md` "GAP-4 limitation").

With the flag on:
- The spec is loaded with `DomainPackLoader.load_domain_revision`, the same admission as
  `load_domain`, so the revision describes the spec the match evaluated.
- The response carries `evaluation`: `served_revision` (the `ServedRevision` that admin
  `get_domain` reports: `tenant_id`, `sha256`, `version`, `stage`, `source`), `spec_digest`
  (`sha256:<hex>` of that revision) and `evaluation_id` (`e_` + sha256 of the canonical JSON of
  tenant, spec digest and the normalized request: `match_direction`, the resolved query with
  declared defaults, the clamped `top_n` and the request `weights`).
- `scoring_meta.weights_used` is the coefficient per active dimension that the score expression
  uses (`ScoringAssembler.last_effective_weights`: request override or spec default, times any
  learned adjustment), keyed by dimension name.
- `query_id` is unchanged: one per call. Two identical calls against the same revision share
  `evaluation_id`; a different spec revision or request changes it.

Off, the response is byte-identical to the response before the flag existed: no `evaluation` key,
and `weights_used` is the request weights. Witness: `tests/unit/test_match_evaluation_coordinates.py`
(S1 l9-org design pack). `evaluation` and `scoring_meta` are optional in
`contracts/payloads/match-response.schema.yaml` and `engine/models/payloads.py::MatchResponse`
(CONTRACT-EVALUATION); `tests/integration/test_match_response_contract_flags.py` checks that the
flag adds no violation of the draft schema that a flag-off response does not already have.

### Conflict carrier v1 (M2-L5B, `SYNC_CONFLICT_MARKER_ENABLED` / `MATCH_CONSUMER_CONFLICTING_EVIDENCE_ENABLED`, default off)

The CEG side of conflict carrier contract v1 (CEG v0 plus EIE's three amendments; campaign
CEG-M2B-EVIDENCE-INTEGRITY, operator decisions D1 = GO and D5 = JOINT). The CEG side is accepted
and the CEG implementation is verified; joint CEG/EIE admission is pending authoritative
confirmation (operator D10 = B). Both flags are `False` by default.

**Store, `sync_conflict_marker_enabled` (EIE → CEG).** It requires the two-writer contract:
`sync_provenance_precedence_enabled` and `sync_writer_scoped_line_delete_enabled`. Start-up
(`Settings`) refuses otherwise.
- **The row.** For a provenance-governed field `F`, an enriched row (`line_provenance: "enriched"`)
  may carry `F_state`: `known`, `conflicting` or `unknown` (absent or null means `known`), and,
  with `conflicting` only, `F_conflict`:
  `{candidates: [{value, source, confidence}, …], evidence_ref}`. There are 2 to 8 candidates.
  Each `value` is a scalar of at most 256 characters, `source` is `observation`, `claim` or
  `inference`, and `confidence` is a finite number in [0, 1]. `evidence_ref` is an optional
  string. Both keys are row-level wire keys, not pack declarations.
- **The write.** `F_state` and `F_conflict` are stored beside `F`. `F_conflict` is stored as
  canonical JSON, because a node property holds no map. Only an enriched row whose `sync_version`
  is strictly above the enrichment writer's stored one writes them. Such a row without `F_state`
  resets the marker to `known`: both properties are removed.
  - An equal version leaves the marker as stored.
  - A lower version is `stale` (`stale_sync_version`), with nothing written.
  - An observed row never writes or clears a marker.
- **Observed `F`.** The marker never changes `F` or `F_provenance`. Precedence decides them
  exactly as before. On an observed `F` the marker is an annotation: observed, contested by
  enriched evidence. `unknown` never clears an observed `F`, and a null `F` never clears.
- **Refusals** (the whole row, nothing written):
  - `conflict_marker_field_not_governed`: `F` is not a provenance-governed field of the target.
  - `conflict_marker_invalid`: a bad state, candidate count, value, source or confidence;
    `F_conflict` without `conflicting`; `conflicting` without `F_conflict`; or a marker on a row
    that is not enriched.
  - `conflict_marker_pii_field`: `F` is declared in the pack's `compliance.pii.fields`.
- A field whose `F_state` or `F_conflict` name the pack already declares keeps that property's
  meaning and carries no marker. A marker key is never captured as an `xenr_` extension.

**Project, `match_consumer_conflicting_evidence_enabled`.** It requires
`match_consumer_contract_enabled`. Each ranked match row gains:
- `conflicting_evidence`: one `{field, state: "conflicting", candidates, evidence_ref}` per stored
  conflicting field, in field-name order. A stored conflict that cannot be read reports
  `candidates: null`; it is never guessed.
- in `missing_evidence`, one `{field, reason: "unknown_by_source"}` per stored `unknown` field,
  after the existing names;
- on each `feature_contributions` entry, `contested`:
  - `true` when the dimension's compiled score reads a conflicting candidate property (every
    `candidate.<property>` of the compiled expression, metadata and compiler defaults included);
  - `null` when the candidate has a conflict but the reads cannot be resolved (`customcypher`, an
    indirect read);
  - `false` otherwise.
- The fields read back are exactly those sync admits a marker for: never PII, and never a field
  whose `F_state` / `F_conflict` the pack itself declares.

Candidates, scores and order are identical with the flag on or off (no scoring change in M2).
Rows appended by the gate-exclusion diagnostic are not annotated.

**Off.** Every sync statement, projection and admission these touch is byte-identical to `main`
(pinned by digest in `tests/unit/test_m2_p04_conflict_marker.py`), marker keys are undeclared keys,
and match rows have no new key. Witnesses on Neo4j:
`tests/integration/m2_conflict/test_conflict_real_graph.py`.

### Retraction contract v1 (M2-L3, `GRAPH_INFERENCE_RETRACTION_ENABLED` / `SYNC_ENRICHED_WITHDRAWAL_ENABLED`, default off)

The CEG side of the joint retraction contract v1 (operator decision D3 = JOINT; admitted by the CEG CTO
and by the EIE operator, EIE D15 "Option A", 2026-12-03). Both flags are `False` by default.

**Half A, `graph_inference_retraction_enabled` (CEG → EIE).**
- **When.** A finding CEG had `accepted` can lose all support: its premise is superseded, or the
  rule no longer fires. The graph-read trigger then decides `retract` and sends one element in
  `inference_outputs`:
  `{entity_id, field, rule, op: "retract", value: null, retracts_key: <the accepted emission's wire key>,
  reason: "premise_superseded" | "rule_revision_changed", confidence: 1.0, provenance: "inference"}`.
- **Supported.** The finding keeps its support while its rule runs and finds it again (a new value
  is an assertion) or finds it already in the graph (EIE's write-back).
- **Never retracted.** A finding never accepted is never retracted. Neither is one whose field the
  system of record now holds (stored provenance `observed`).
- **Mixed evaluations.** When an evaluation asserts new findings and also retracts, both go in
  one emission. Its decision stays `emit`.
- **What the obligation stores.** Under the flag, an accepted assertion's outputs and wire key
  are stored (`accepted_outputs_json`, `accepted_wire_key`). A finding accepted before the flag
  was on has neither, so it is not retracted. The obligation marks a pure retraction
  (`pending_retraction`). Its `accepted_*` fields are cleared only when EIE's intake accepts the
  retraction.
- **Idempotency.** As today: the chained content key, a retry reusing its key, `partial` not
  resent. A replay or an identical resync sends nothing more.
- **Egress.** `build_inference_outputs` passes a retract element in exactly this shape and drops
  any other `op: retract` element.

**Half B, `sync_enriched_withdrawal_enabled` (EIE → CEG).** It requires the two-writer contract:
`sync_provenance_precedence_enabled` and `sync_writer_scoped_line_delete_enabled`. Start-up
(`Settings`) refuses otherwise.
- **The row.** An enriched row (`line_provenance: "enriched"`) may carry
  `withdrawn_fields: [<field>, ...]`. It is a row-level wire key, not a pack declaration.
- **The write.** Under the stale-write guard (a lower enriched `sync_version` is `stale`, with
  nothing written), each listed field's stored value is removed only where its stored provenance
  is `enriched` and the row's `sync_version` is strictly above the enrichment writer's stored one
  (no stored version counts as older). Its confidence companion is removed too when extension
  capture is on. A stored `observed` value is left untouched.
- **Equal version.** A row at the stored enriched version withdraws nothing. It is not refused, so
  an exact replay stays idempotent.
- **The ack.** It gains `withdrawals: {withdrawn: [{id, field}], not_applicable_observed: [{id, field}]}`.
  - Each not-applicable field also gets a row with outcome `not_applicable` and reason
    `withdrawal_not_applicable_observed`.
  - Each field not withdrawn because the version is not newer gets a row with outcome `no_op` and
    reason `withdrawal_not_newer`.
- **Refusals.** A listed name that is not a provenance-governed field refuses the row
  `withdrawal_field_not_governed`. So does a malformed list. A withdrawal on a row that is not
  enriched refuses it `withdrawal_requires_enriched_row`.
- **No null-means-clear.** Every unlisted field keeps it, and the enriched writer's version advances
  as for any row.

**Off.** Every statement, response, key and emission these touch is byte-identical to `main`
(pinned by digest in `tests/unit/test_m2_p02_retraction.py`), and `withdrawn_fields` is an
undeclared key, dropped. Witnesses on Neo4j: `tests/integration/m2_retraction/test_retraction_real_graph.py`.

---

## 1. KGE — CompoundE3D Embeddings

**State**: Dormant; the CompoundE3D model is **parked** (§1a) — `trigger_kge`
refuses while it is parked, whatever `KGE_ENABLED` says.
**Flag**: `KGE_ENABLED=True`
**Settings**: `kge_embedding_dim` (default 256), `kge_confidence_threshold` (default 0.3)

### Prerequisites
- Domain spec must include a `kge:` section with valid `embeddingdim` and `trainingrelations`.
- Neo4j vector index must exist (matching dimension and cosine similarity).
- Embedding dimension in domain spec must match `kge_embedding_dim` setting.

### Activation Steps
1. Set `KGE_ENABLED=True` in environment.
2. Ensure domain spec has `kge:` section.
3. Call admin subaction `trigger_kge` with `domain_id` to activate.
4. Verify with `kge_status` subaction.

### Validation
- `kge_status` returns `kge_enabled: true` with config details, and a `parked` block.
- `trigger_kge` reports `kge_activated` only after `SHOW INDEXES` returns an
  index of that name; a failed check or a missing index raises `ExecutionError`
  (SI-04). There is no `kge_activated_with_warnings` any more.
- `trigger_kge` then runs the lifecycle: extract triples, train, persist the
  model receipt, write scores, and verify the writeback. A failed verification
  removes the model-owned writes from that attempt. CompoundE3D stays parked
  until `PARKED_SUBSYSTEMS_ENABLED` is on, so the default still refuses training.

### Rollback
- Set `KGE_ENABLED=False`. A pack declaring a `kge`, `variantdiscovery` or
  `ensembleconfidence` dimension is then withheld at admission (§1b); it is never
  scored 0.0 silently.
- A failed lifecycle removes the writes from that attempt. A successful run
  leaves model-owned score properties; `cleanup_lifecycle_writes` removes those
  and the model node.

---

## 1a. Parked Subsystems — HopRAG and CompoundE3D (CEG-KGE-PARK)

**State**: Parked (operator decision 2026-11-14) — code kept, not deleted
**Flag**: `PARKED_SUBSYSTEMS_ENABLED` (`parked_subsystems_enabled`), default `False`
**Record**: `docs/PARKED_SUBSYSTEMS.md`

HopRAG (`engine/hoprag/`) and CompoundE3D with the KGE beam search, the KGE
Pareto ensemble and the cross-dimensional ensemble (`engine/kge/`) are parked.
Every entry point (`GraphIndexBuilder`, `CompoundE3D`, `BeamSearchEngine`,
`ParetoEnsembleController`, `CrossDimensionalEnsemble`,
`engine.kge.parked.construct_compound_e3d`) raises
`engine.kge.parked.ParkedSubsystemError`; admin `trigger_kge` turns it into
`FeatureNotEnabled` (`detail="parked"`, 422) naming the decision. Importing the
modules stays harmless. `kge_status` reports `parked` and per-domain
`model_parked`.

The flag is not an activation switch: it exists so the engine can prove the
parked mechanisms in tests, and so a recorded un-park decision can take effect
without a code change. Only a literal `True` un-parks. Leave it unset.

`KGESpec.model` still defaults to `"CompoundE3D"` and every pack validates as
before; the parked model is refused at use, not at admission.

Guard: `tests/architecture/test_parked_subsystems_guard.py` fails if
`engine/handlers.py`, `engine/boot.py`, `chassis/`, `engine/scoring/` or
`engine/gds/` imports parked code other than through `engine.kge.parked`.

---

## 1b. KGE Dimension Admission Gate (TRC-01)

**State**: Active
**Flag**: `KGE_DIMENSION_ADMISSION_GATE_ENABLED` (`kge_dimension_admission_gate_enabled`), default `True`
**Code**: `engine/config/loader.py` `_kge_dimension_withholding_reason`, called from `withholding_reason`

The `kge`, `variantdiscovery` and `ensembleconfidence` scoring compilers read a
stored node property. While `KGE_ENABLED` or `PARKED_SUBSYSTEMS_ENABLED` is off,
the engine writes no such property, so a declared dimension would rank on
whatever another writer left. A pack that declares one of these dimensions is
therefore withheld at admission unless both flags are on. The reason names the
dimensions and the flags that are off. No pack override serves it, including
`UNVALIDATED_DOMAIN_PACKS_ENABLED`.

Off restores the pre-gate behavior: the dimension reads its property whatever
the KGE flags say. No pack in this repository declares such a dimension.

Tests: `tests/unit/test_kge_dimension_admission.py`.

---

## 2. GDPR Erasure

**State**: Dormant
**Flag**: `GDPR_ERASURE_ENABLED=True`
**Settings**: `GDPR_DRY_RUN=True` (default — compute scope without executing)

### Prerequisites
- Domain spec must have `compliance.pii` section with field declarations.
- Caller must hold `admin:gdpr` capability (when capability auth is enabled).
- Recommend running dry-run first (`GDPR_DRY_RUN=True`).
- Live erasure requires the `POSTGRES_DSN` compliance audit pool: the pre-delete
  `PII_ERASURE` flush is strict, so without it nothing is deleted (RU-066 follow-up).

### Activation Steps
1. Set `GDPR_ERASURE_ENABLED=True` in environment.
2. Keep `GDPR_DRY_RUN=True` initially for safe validation.
3. Call `erase_subject` admin subaction with `data_subject_id`.
4. Review dry-run report: `would_affect.graph_nodes` and `would_affect.packets` (the
   requesting tenant's PacketStore rows; `null` while PacketStore is disabled).
5. Set `GDPR_DRY_RUN=False` and re-run for actual deletion.

### Validation
- Dry-run returns `{"dry_run": true, "would_affect": {...}}`.
- Real run returns `{"status": "erased", "summary": {...}, "remains": [...]}`. When no packet was
  deleted the status is `no_packets_erased`, whatever happened in the graph: see "What remains".
- Audit trail contains `PII_ERASURE` entry at CRITICAL severity.
- `packet_audit_log` holds one `GDPR_DELETE` row for each packet that was deleted, and no other.

### What remains after an erasure
An erasure is not complete by itself. Every answer lists this under `remains`:
- **Packets that name the person only in their content.** Only packets whose header carries
  `governance.data_subject_id` are found. The Gate SDK's `create_transport_packet` leaves that field
  empty, so an erasure can find nothing although packets speak of the person. **Open gap:** nothing in
  CEG finds them, and nobody should be told that their packets are erased on this answer alone.
- **Graph nodes that do not carry the id** in the pack's `compliance.gdpr_subject_id_field`.
- **Backups made before the erasure.** They still hold everything.
- **The person's id** in `packet_audit_log`, in the compliance audit trail, and in whatever the
  service's own log recorded.

### Rollback
- Set `GDPR_ERASURE_ENABLED=False`. Endpoint returns disabled status.
- Erasure is irreversible. A backup made before it brings the person back: after restoring one,
  run every erasure made since that backup again.

---

## 3. GDS Job Management

**State**: Active (scheduler runs automatically when `GDS_ENABLED=True`)
**Flag**: `GDS_ENABLED=True` (default)
**Settings**: `GDS_MAX_STALENESS_HOURS=25` (health probe threshold)

### Admin Subactions
- `gds_status` — returns per-algorithm run history, last status, next scheduled.
- `gds_trigger` — manually triggers a single algorithm run by name.
- `gds_health` — checks whether algorithms have run within staleness window.

### Prerequisites
- Domain spec must have `gdsjobs:` section with algorithm definitions.
- Neo4j must be reachable for GDS algorithm execution.

### Activation Steps
1. GDS is active by default. Use `gds_status` to inspect.
2. Use `gds_trigger` for initial population after deployment.
3. Adjust `GDS_MAX_STALENESS_HOURS` if algorithms run less frequently.

### Validation
- `gds_status` shows successful runs with timestamps.
- `gds_health` returns `healthy` when all algorithms are within staleness window.

---

## 4. Score Calibration (W2-01)

**State**: Active (spec echo)
**Admin Subaction**: `calibration_run`

`calibration_run` is a **spec echo** (D6, 2026-11-26): it returns the domain
spec's `calibration.pairs` — each pair's label, nodes and expected range — and
the `weight_set`, with status `calibration_spec_loaded` (or
`no_calibration_spec` when none is declared). It computes no score and
verifies nothing; the response message says so ("No scores were computed or
verified"). Payload keys and statuses are unchanged. No feature flag.

The checks themselves are library functions in `engine/scoring/calibration.py`
that no admin subaction calls:

- `ScoreCalibrator.run_calibration(pairs, actual_scores)` — pass/fail per pair
  against caller-supplied scores. Zero pairs is **not** a pass
  (`overall_pass` False): nothing checked is no evidence.
- `ScoreCalibrator.forward_simulate(abstract, concrete)` — NDCG@k
  (k = `len(concrete)`) with the ideal DCG taken from the abstract ranking's top
  k relevances, Kendall-tau on common items, and misranked pairs; `diverged`
  when NDCG < 0.95. Before D6 the ideal was the concrete list's own relevances
  re-sorted, so `[a,b,c,d]` vs `[d]` scored 1.0.

Both D6 corrections are behind one flag,
`calibration_ndcg_abstract_basis_enabled` (`CALIBRATION_NDCG_ABSTRACT_BASIS_ENABLED`),
default `True` (hardening that restores the documented invariant, CONTRACT-21).
Rollback: `false` restores both exactly as before (zero pairs is a pass; the
ideal DCG is the concrete list re-sorted). The flag does not touch
`calibration_run`, whose honest echo message carries no score either way.

Tests: `tests/unit/test_wave2_calibration.py`, `tests/unit/test_wave2_handlers.py`.

### Canonical drift signals (`drift_canonical_signals_enabled`, default `False`) — SI-29

Three detectors answered drift questions with different semantics and none was
named canonical: `ScoreCalibrator.detect_score_drift` (mean shift and a KS
statistic; an empty sample was reported as drift), `hgkr_utils.check_score_drift`
(mean shift only, around a GDS refresh; an empty sample was no drift) and
`engine/feedback/drift_detector.py` `DriftDetector` (chi-squared divergence of
the scoring-dimension mix of outcomes). One claim, one signal:

| Claim | Canonical signal | Other paths, flag on |
|---|---|---|
| Did the score **values** shift between two samples? (`score_distribution`) | `engine.scoring.calibration.score_distribution_drift` → `ScoreDriftSignal` (`status` `computed` / `insufficient_data`, `delta_mean`, two-sample KS statistic, both sample sizes and thresholds). Drift when `|Δmean| > mean_threshold` (0.05) or KS `> ks_threshold` (0.2) | `ScoreCalibrator.detect_score_drift` and `check_score_drift` delegate to it (`check_score_drift`'s `threshold` is the mean threshold), so a shape change with an unchanged mean is drift in both; an empty sample is `insufficient_data` and never reported as drift |
| Did the **mix of scoring dimensions** used by recent outcomes shift? (`outcome_dimension_mix`) | `DriftDetector.compute_drift` / `check_and_alert` (unchanged) | Every result carries `signal: "outcome_dimension_mix"` so it is not read as score drift |

`engine/diagnostics/dissimilarity.py` (persona fingerprint dissimilarity) is a
third claim outside this flag's scope and is unchanged. No detector is deleted.

Off (default): each detector returns its legacy verdict, byte for byte, when
`drift_insufficient_data_status_enabled` is also off
(`tests/unit/test_drift_canonical_signals.py`). With that flag on (its default,
SCR-12, below), a sample with no finite value is `insufficient_data` and not
drift in both SI-29 states, so the legacy `ScoreCalibrator` verdict for an empty
sample (drift, `ks_statistic` 1.0) returns only with both flags `false`.
Rollback: set this flag to `false`; to restore every legacy verdict, set
`DRIFT_INSUFFICIENT_DATA_STATUS_ENABLED=false` too.

### Insufficient data is not a verdict (`drift_insufficient_data_status_enabled`, default `True`) — SCR-12

`ScoreDriftSignal.status` (`computed` / `insufficient_data`) was dropped by
both conversions: `DriftReport` and `DriftCheckResult` carried a verdict only.
And on a sample with no finite value the two detectors disagreed. With
`drift_canonical_signals_enabled` off, `detect_score_drift` reported drift with
`ks_statistic` 1.0 for an empty sample and a NaN mean for an all-NaN one, while
`check_score_drift` reported no drift.

On (default; hardening): both results carry `status`. When either sample has
no finite value (empty, or only NaN / ±inf), both report `insufficient_data`
with `drift_detected` False and every statistic 0.0, whatever the SI-29 flag.
Any other result is `computed`. Samples with finite data keep each detector's
existing verdict and values: the SI-29 flag still decides whether the shape
(KS) or the mean alone counts, so this flag adds no new drift claim.

A sample that mixes finite values with NaN, ±inf or `None` is measured on its
finite values only, the filter `check_score_drift` and the SI-29 signal already
apply (CEG-A09): before this, the legacy `detect_score_drift` path returned NaN
statistics labelled `computed`, or raised `TypeError` on `None`.

Off: every pre-existing field is main's, the raw samples are measured as on
main, and `status` is `None`. Tests:
`tests/unit/test_drift_insufficient_data_status.py` (empty, all-NaN and mixed
finite/NaN/inf/`None` samples, drift, no drift, both functions, both SI-29 states, both states of this flag).

---

## 5. Outcome Feedback (W2-02)

**State**: Dormant
**Flag**: `FEEDBACK_ENABLED=True`

Enables the outcome feedback convergence loop. When active, outcome records
(positive/negative/neutral) influence scoring dimension weights over time.

---

## 6. Score Normalization (W2-04)

**State**: Dormant
**Flag**: `SCORE_NORMALIZE=True`

Post-query min-max normalization of match scores to [0, 1] range.

---

## 36. Pareto Pre-cut Arbitration (SI-06)

**State**: Dormant
**Flag**: `PARETO_PRECUT_ENABLED` (`pareto_precut_enabled`, default `False`)

`handle_match` ranks by composite `score` and cuts to `top_n` in Cypher. Before
SI-06, `decision_arbitration`'s Pareto filter then ran on the cut list and only
wrote `pareto.arbitration` metadata, so a candidate dominated on every declared
objective could hold a `top_n` slot that a non-dominated candidate lost.

With the flag on **and** the pack declaring `decision_arbitration.enabled: true`
with at least one `pareto_config.objectives` entry:

1. **Pool.** The match Cypher is unchanged; `$top_n` is bound to
   `precut_pool_limit(top_n) = max(top_n, min(4 * top_n, 1000))`
   (`PRECUT_POOL_MULTIPLIER = 4`, `PRECUT_POOL_CEILING = 1000`,
   `engine/scoring/pareto_integrator.py`). Gates and scoring stay in Cypher; the
   pool is the same score-ordered, LIMIT-bounded query, so memory and the
   O(n² · d) front sort are bounded by 1000 rows.
2. **Constraints.** `decision_arbitration.constraints` (hard reject / soft
   penalty) apply to the whole pool. Under `match_arbitration_in_cypher_enabled`
   (default on, §36a) they are part of the pool query itself, before its
   `LIMIT`, and are not re-applied in Python; with that flag off the Python pass
   applies them to the fetched pool, as it applied them to the cut list before.
3. **Order.** A fast non-dominated sort (`engine.scoring.pareto.non_dominated_ranks`)
   assigns each row a front rank over the declared objectives, honouring
   `direction: minimize` while `arbitration_objective_direction` is on. Rows are
   ordered by front rank ascending, then composite `score` descending, then
   candidate id ascending, then pool position — deterministic for a given pool.
4. **Missing objectives.** A row whose value for any declared objective is
   absent, `null`, non-numeric or NaN is **unranked**: it is never filled with
   `0.0` (or `inf`) and never compared; unranked rows follow every ranked row in
   score / id order. Under the flag, `build_pareto_candidates` likewise omits a
   missing value instead of filling `0.0`, and `apply_pareto_filter` reports such
   candidates as `unranked` instead of placing them on or off the front.
5. **Cut.** The ordered pool is cut to `top_n`. Normalization, confidence checks
   and causal explanations run on the returned rows, as before.
   `front_size_limit` is not applied: the `top_n` cut bounds the output.

`pareto.arbitration` then describes the pool: `frontsize`, `pruned_pct` and
`nondominated_ids` are front 0 of the pool, there is no `trimmed_ids`, and a
`precut` block reports `pool_limit`, `pool_size` (after hard constraints),
`returned`, `cut_count`, `front_ranks` (rank per returned candidate, `null` when
unranked) and `unranked_ids`.

**Pool-boundary note.** Membership of the pool itself is the Cypher score order.
Under `match_candidate_tiebreak_enabled` (default on, §36a) rows tied on score at
the pool boundary are ordered by the declared candidate identity, exactly as rows
tied at the `top_n` boundary are with the flag off; with it off they are subject
to Neo4j's tie order.

**Known exception to D4.** The pre-cut front reorder is a Python stage after the
pool query. It stays dormant (default off) and is recorded as the one exception
to "arbitration before `ORDER BY` / `LIMIT` in Cypher" (ceg-scoring-audit D4).

### Validation

- `tests/unit/test_pareto_precut.py`: flag off reproduces the base revision's
  response and Cypher byte for byte; flag on replaces a dominated candidate with a
  non-dominated one, is deterministic across replays and row order, bounds the
  pool, applies constraints to the pool, honours `minimize`, keeps a missing
  objective unranked.
- `tests/integration/test_pareto_precut.py`: on orbital-logistics against Neo4j,
  `top_n=2` is `[best, dominated]` with the flag off and `[best, wide]` with it on.

### Rollback

Set `PARETO_PRECUT_ENABLED=false` (the default). The query binds `$top_n = top_n`
and arbitration returns to metadata over the cut list.

### Numerical implementation (NUM-N0..N3)

All three dominance paths share one encoding (`engine/scoring/pareto.py`
`_encode_objectives`). Full ranks (`non_dominated_ranks`, the pre-cut) build the
`n x n` matrix (`_dominance_matrix`, row blocks of 256). The rank-0 fronts
(`compute_pareto_front` and the weight-vector front of `discover_pareto_weights`)
need one bit per row, so `_dominated_mask` keeps the pairwise loop's skip of
rows already known to be dominated and allocates `O(n * d)`. The encoding (a `minimize` dimension negated, a non-finite
or non-numeric value mapped to `-inf`) reproduces the scalar `_dominates`
exactly; the weight-vector NDCG is batched (`_batch_ndcg`) and adds each
outcome's terms in its own key order, so its result is bit-identical to
`_evaluate_weight_vector`. `tests/unit/test_numerical_equivalence.py` replays
every output of `main` at `8eaa484` exactly, and
`tests/property/test_pareto_equivalence_property.py` ties both to the scalar
definitions. No flag gates these: outputs are unchanged. Measured at n = 1000:
ranks 0.625 s → 0.066 s; 1000 weight samples × 1000 outcomes 1.416 s → 0.177 s.
Front only, n = 1000, against `main`: 2 random dimensions 8.7 ms → 3.3 ms; an
all-trade-off front (x, 1 − x) 587 ms → 99 ms; peak memory 40 to 77 KiB, where
the full matrix needed 2.2 to 2.8 MiB.

Two flags change `discover_weights` output and are listed in the table above:
`pareto_n_samples_bounds_enabled` (NUM-N0) and
`pareto_weight_discovery_direction_enabled` (NUM-DIR). The KS statistic in
`engine/scoring/calibration.py` has one implementation (`_ks_statistic`, sort
and binary search) behind both drift paths (NUM-N1); flags unchanged.

---

## 36a. Match Ordering (ceg-scoring-audit L3: ND-ARB, ND-TIE, SC-004)

**State**: Active (hardening; every flag defaults `True` and is a rollback switch)

Gate-then-score in Cypher (CLAUDE.md design principle 2) did not hold for
`decision_arbitration` constraints: `handle_match` cut to `top_n` in Cypher and
then applied hard / soft constraints in Python to the cut list. A hard-rejected
candidate took a `top_n` slot an admissible one lost (`top_n=1` could return
nothing), and a soft penalty re-scored rows without re-ranking them, so rank was
not monotone in the returned score. Score ties were broken by Neo4j's row order.

### `match_arbitration_in_cypher_enabled` (ND-ARB, D4)

The constraints compile into the match query right after the scoring `WITH`,
before every `ORDER BY` / `LIMIT` (`_arbitration_constraint_cypher`,
`engine/handlers.py`):

```cypher
WITH candidate, d1, d2, (w1 * d1) + (w2 * d2) AS score
WHERE NOT (d1 IS NULL OR isNaN(d1) OR d1 < $arb_hard_threshold_0)
WITH candidate, d1, d2,
     CASE WHEN score * F < score THEN score * F ELSE score END AS score
// F = (CASE WHEN d2 IS NULL OR isNaN(d2) OR d2 < $arb_soft_threshold_0
//           THEN $arb_soft_penalty_0 ELSE 1.0 END)
```

* A hard constraint removes the row when the dimension is below its threshold.
* **An unknown value fails** (`arbitration_unknown_fails_constraint_enabled`,
  default `True`; SCR-03, operator rule Q2). A missing, `null`, non-numeric or
  `NaN` value does not satisfy a constraint. Under a hard constraint the
  candidate is rejected; under a soft one the penalty applies. In Cypher a
  comparison with `null` is `null`, and `NaN < t` is `false`, so both cases are
  tested explicitly. The Python pass (`apply_constraint_penalties`, used with
  `match_arbitration_in_cypher_enabled` off and by the dormant pre-cut) applies
  the same rule.
  * `pareto.arbitration.unknown_rejected` reports how many hard rejections were
    caused by an unknown value.
  * The count is a number on the Python pass. In Cypher it is `null`: rows the
    `WHERE` removed never reach Python, and the count is not guessed.
  * Knownness is judged on the dimension's **stored source**, not on its score
    (CEG-A07). By the time arbitration runs, the scoring `WITH` has defaulted a
    missing source (`defaultwhennull`), and the clamp has turned null and NaN
    into `0.0`. Since CEG-13 (re-audit 2026-11-28) arbitration reads the
    scoring compiler's projected knownness column `<dim>__known` (#583,
    `dimension_knownness_projection_enabled`) and reconstructs no operand
    predicate: each constraint ORs in `NOT coalesce(<dim>__known, false)`.
    The column is computed in the first scoring `WITH`, while every operand is
    in scope — a traversal alias (`traversalalias`, an alias-sourced `kge`)
    included, which the arbitration `WHERE` can no longer see. Its semantics
    are the compiler's (CEG-01/02): a numeric source is known when not null and
    not NaN; a temporal (`temporalproximity`) or categorical (`communitymatch`,
    `preference_attention`) one when not null; an omitted `candidateprop` is
    judged on the compiler's default property.
    * The soft-penalty `WITH` passes the `__known` columns through, so the
      per-candidate collapse still projects `dimension_known`.
    * The result is the same whatever `score_clamp_enabled` says.
    * A stored `0.0` is known and passes a `0.0` threshold.
    * The Python pass reads the returned `dimension_known` map: a dimension it
      marks not known is unknown. Without the map (`match_dimension_projection`
      off) the score decides.
    * With `dimension_knownness_projection_enabled` off nothing is projected
      and the alias alone decides (null / NaN / below threshold).
    * Depends on #583 (`<dim>__known`), stacked on #579 ← #576 ← #569. Merge
      order: #569 → #576 → #579 → #583 → #566 → #573.
    * Tests: `tests/unit/test_arbitration_typed_sources.py`,
      `tests/integration/test_match_arbitration_typed_sources.py`,
      `tests/integration/test_match_arbitration_alias_known.py`.
  * Flag off restores the old behaviour: `coalesce(d < $t, false)`, where an
    unknown value passes.
* **A penalty never raises a score** (same flag; SCR-04). The penalised score is
  `min(score, score * penalty)`, which matters for a negative score (reachable
  only with the clamp off). A `null` score passes through unchanged. Flag off
  restores plain multiplication.
* Each failing soft constraint multiplies `score` by its `penalty`, in declared
  order. That is the Python multiplication, now ranked.
* A constraint on a dimension that is inactive for the direction is skipped in
  both passes. Every candidate lacks that value, so "unknown fails" would
  otherwise reject them all.
* Thresholds and penalties are `$params`. Dimension aliases pass `sanitize_label`.
* Python applies no post-cut constraint pass. The dormant SI-06 pre-cut (§36)
  does not re-apply constraints to its pool either. The Pareto filter still
  writes `pareto.arbitration` metadata over the returned rows.

### `match_candidate_tiebreak_enabled` (ND-TIE, D4)

* The final `ORDER BY` is `score DESC, candidate.<identity> ASC`. `<identity>`
  is the `idproperty` of the sync endpoint whose `targetnode` is the direction's
  candidate label (`_declared_candidate_identity`). It is never `elementId`,
  never a `required` property and never `entity_id`.
* **No declared identity, or conflicting endpoints.** If no sync endpoint for the
  candidate label declares an `idproperty`, or its endpoints declare different
  ones, the pack is still served (not withheld). The query keeps
  `ORDER BY score DESC` alone, so **score ties are unordered** (Neo4j row order).
  One warning is logged per pack revision and direction, naming the pack, the
  direction, the label and the conflicting values.
* The per-candidate path collapse (RU-036) orders a candidate's paths by
  `score DESC` and then each projected dimension `DESC`, in declared order,
  before `head(collect(...))`. The kept path then depends on the paths, not on
  the order in which they were traversed.
* With score ties, top-k is prefix-stable: top-1 is a prefix of top-3.

### `pareto_front_declared_dimensions_enabled` (SC-004)

`compute_pareto_front` used to compare only the first candidate's keys, so with
heterogeneous keys the front depended on row order. It now compares
`dimension_names` when given (`apply_pareto_filter` passes the declared
objectives), else the sorted union of every candidate's keys. A missing key keeps
the historical `0.0` fill.

### Validation

- `tests/unit/test_match_ordering_constraints.py`: the composition contract
  (WHERE and score rescale before `ORDER BY` / `LIMIT`, parameters, the identity
  tie-break, the ordered collapse, inactive-dimension scope, no Python
  re-arbitration, and flags off reproducing the legacy composition).
- `tests/unit/test_pareto.py::TestFrontIsIndependentOfInputOrder` and
  `tests/unit/test_pareto_precut.py`.
- `tests/integration/test_match_arbitration_order.py`, against Neo4j through
  `handle_sync` then `handle_match`: rank is monotone in returned score under
  soft penalties, `top_n=1` returns an admissible candidate when a higher-scored
  one is hard-rejected, and tied scores give prefix-stable top-k.

### Rollback

Set any flag to `false`. Arbitration then returns to the post-cut Python pass,
ordering to `ORDER BY score DESC`, and the Pareto front to the first row's keys.
Each flag is independent.

---

## 7. PostgreSQL Persistence

**State**: Active (opt-in, soft dependency)
**Flag**: `POSTGRES_DSN` (unset by default — `None` disables audit flush)
**Prerequisites**: PostgreSQL instance provisioned (docker-compose `postgres`
service, or managed instance).

Two independent, lazily-initialized `asyncpg` pools point at PostgreSQL —
by design they are not merged, even though they may target the same instance:

| Pool | Config | Consumer | Behavior when unset |
|---|---|---|---|
| ComplianceEngine audit-flush | `POSTGRES_DSN` (`settings.postgres_dsn`) | `engine/compliance/audit.py: AuditLogger.flush_to_store()` | `flush_audit()` no-ops with a warning log — never blocks startup |
| PacketStore | `PACKET_STORE_ENABLED` (`settings.packet_store_enabled`) + `PACKET_STORE_DSN` (`settings.packet_store_dsn`); pool size `PACKET_STORE_POOL_MIN` / `PACKET_STORE_POOL_MAX` (`settings.packet_store_pool_min` / `_max`, defaults 2 / 10) | `engine/packet/packet_store.py` | `PacketStore` disabled — persistence calls no-op |

### PacketStore configuration (PERSIST-01)

`engine/packet/packet_store.py` used to read its four variables with
`os.environ.get`, so the only module that persists packets was configured
outside the settings SSOT and invisible to `feature_status`, `.env` loading and
the production-secret validator. They are now `Settings` fields with the same
environment variable names (pydantic-settings matches field names to env vars
case-insensitively, so nothing an operator has set changes). `.env.template`
already carries `PACKET_STORE_ENABLED` and `PACKET_STORE_DSN`; the two pool-size
variables are documented here rather than added to that protected file.

### When the PacketStore does not answer

A request waits for the store, so an access on the request path (storing a pair, noting an outcome, reading a
recorded match) ends after 2 seconds in all: opening the pool, connecting, waiting for a connection and every
statement. The answer goes out without it. After a failure that says the server is unreachable, the next
accesses are given up at once for 10 seconds; then one tries again. A pair is stored whole or not at all.

A pair that is not stored is lost. Each is logged with a running number: `PacketStore: pair not stored,
request=… error_class=… pairs_lost_since_start=…`. GDPR erasure is outside this limit: it must fail aloud.

### Production activation prerequisites (PacketStore)

Enabling persistence in production requires, in this order:

1. A PostgreSQL instance reachable from the engine with
   `engine/packet/packet_store.sql` applied (the docker-compose `postgres`
   service applies it on first init only; a managed instance needs it run by
   hand). `record_outcome()` needs the `packet_store.outcome_jsonb` column,
   which the file declares (`ADD COLUMN IF NOT EXISTS`, RU-081); a database
   created from an older version of the file gets it by re-applying
   `packet_store.sql` (safe since RU-080, see Schema below). There is no
   separate migration: the `0001_outcome_jsonb` migration this step used to
   name never existed.
2. `PACKET_STORE_DSN` set to that instance with a role that can `INSERT` into
   `packet_store`, `lineage_graph`, `hop_trace`, `delegation_chain` and
   `UPDATE packet_store.outcome_jsonb`. A login role that is a member of
   `l9_product` has exactly that: the file grants `UPDATE (outcome_jsonb)` at
   column level, so the envelope and every other packet column stay
   non-updatable, and the `tenant_isolation_update_outcome` RLS policy limits
   the update to rows whose `actor_tenant` is the transaction's
   `app.current_tenant` (set by `PacketStore` since RU-079). Before RU-081 the
   column, the grant and the policy were all absent, so `record_outcome()`
   always returned `False`. The DSN is a secret: provide it from the
   deployment's secret store, never from a committed file.
3. `asyncpg` installed in the image (`PacketStore` raises `RuntimeError`
   naming the package otherwise).
4. `PACKET_STORE_ENABLED=true` (the default since founder decision D3, 2026-12-31). With it on and the DSN unset, the first persist
   raises `RuntimeError("PACKET_STORE_DSN ... is required")` — the store does
   not degrade silently to disabled.
5. `OUTCOME_PERSISTENCE_ENABLED=true` (§10; also default on since founder decision
   D3, 2026-12-31), which depends on this store.

Compose changes that provision or wire the store are infrastructure and belong
to a separately approved change (`CONTRACT-05`); this section documents the
contract they must satisfy.

**Production provisioning (approved 2026-11-08).** `docker-compose.prod.yml` now
runs a `postgres` service with `packet_store.sql` applied on first init, and sets
the API's `POSTGRES_DSN` to the `l9_product` app role created by
`scripts/postgres-init/02_ceg_app_role.sh`. That satisfies prerequisites 1 and 3
for the compliance audit flush, which is now on in production. PacketStore is
on as well (approved the same day): `PACKET_STORE_ENABLED=true` and
`PACKET_STORE_DSN` with the same `l9_product` app role (prerequisites 2 and 4),
and `OUTCOME_PERSISTENCE_ENABLED=true` (prerequisite 5, §10). Verified as that
role: a packet pair persisted with lineage, a re-delivery was deduplicated,
another tenant saw no rows, `record_outcome()` succeeded, and an envelope
`UPDATE` was refused. No TTL pruning is scheduled (`prune_expired_packets()` has
no caller). Guards: `tests/architecture/test_prod_postgres_audit_store.py`.

**Under l9-deploy (2026-12-26).** `.l9/deployment.yaml` declares a PostgreSQL per
environment. `scripts/postgres-init/start_packet_store.sh` applies `packet_store.sql`
and the app role at every start, which satisfies prerequisites 1 and 2. Both flags stay
off there; activation follows `docs/runbooks/closed-loop-activation.md`.

### Wiring

1. `engine/boot.py: GraphLifecycle.startup()` reads `settings.postgres_dsn`;
   if set, creates an `asyncpg.create_pool(...)` (min_size=1, max_size=5). If
   the DSN is unset, or the pool fails to connect, `db_pool` stays `None` and
   a warning is logged — the container starts regardless (same graceful-
   degrade pattern as the Neo4j connection above it).
2. `db_pool` is passed to `init_dependencies(graph_driver, domain_loader,
   db_pool)` in `engine/handlers.py`, which stores it on the `EngineState`
   singleton (`engine/state.py: EngineState.db_pool`).
3. `_get_compliance_engine()` reads `state.db_pool` when constructing each
   domain's `ComplianceEngine`, so the periodic compliance-flush loop
   (`engine/boot.py: _compliance_flush_loop`) writes to `packet_audit_log`
   instead of warning every interval.
4. `GraphLifecycle.shutdown()` → `EngineState.shutdown()` closes the pool.

### Schema

Single source of truth: `engine/packet/packet_store.sql` — defines
`packet_store`, `lineage_graph`, `hop_trace`, `delegation_chain`, and
`packet_audit_log` tables. Mounted into the `postgres` docker-compose
service at `/docker-entrypoint-initdb.d/01_packet_store.sql` (applied
automatically on first container init only).

The file is safe to re-apply (RU-080 / CEG-COR-096): it drops no table, every
`CREATE TABLE` / `CREATE INDEX` is `IF NOT EXISTS`, each policy is dropped and
re-created with the same definition, roles are created only when absent, and
functions are `CREATE OR REPLACE`. The whole script runs in one transaction,
so a failure leaves the database as it was. Re-apply it with
`psql -v ON_ERROR_STOP=1 -f engine/packet/packet_store.sql` to bring an existing
database up to the shipped schema; existing rows, including the append-only
`packet_audit_log`, are kept. Before RU-080 the file began with
`DROP TABLE ... CASCADE` of `packet_store`, `lineage_graph` and
`packet_audit_log`, so a re-apply deleted every packet and audit row and then
aborted on `CREATE TABLE hop_trace`, leaving `hop_trace` / `delegation_chain`
without their foreign keys and the `hop_tenant` policy. A database damaged that
way is not repaired by re-applying the file; it needs an operator-run repair.

### Validation
- `feature_status` / `EngineState.health_check()` reports `db_pool_present: true`.
- No `"No db_pool configured"` warning in logs after the flush interval elapses.

### Rollback
- Unset `POSTGRES_DSN` (or `PACKET_STORE_ENABLED=false`). Both pools are
  soft dependencies — the engine runs unaffected, audit flush/packet
  persistence simply no-op with a warning.

---

## 36b. Strict Request Weights (ceg-scoring-audit L3: SC-003 request part)

**State**: Active (hardening; rollback switch)
**Flag**: `MATCH_REQUEST_WEIGHT_STRICT_ENABLED` (`match_request_weight_strict_enabled`, default `True`)

Before this flag, the match request-weight check (W1-02) ran only while
`score_clamp_enabled` was on. It coerced each value with `float()`, so `"0.5"`
and `True` passed. On the supplied-keys path it let `nan` through, because
`nan < 0` and `nan > 1` are both false.

With the flag on (`_strict_request_weight`, `_request_weights_mapping`,
`engine/handlers.py`):

* `weights` must be a mapping. An absent or `None` value is `{}`, and a list,
  string or number is refused.
* Each value must be an `int` or `float`: not `bool`, `str`, `None` or a
  container. It must also be finite, which covers an `int` too large for a
  float, and lie in [0, 1].
* The effective sum keeps its 1.0 ceiling (`match_effective_weight_validation`).
* The check runs whether `score_clamp_enabled` is on or off, on both the
  effective-weight path and the supplied-keys path.
* A refused request raises `ValidationError` before any query is sent.

### Validation

`tests/unit/test_match_request_weight_validation.py` covers the following:

* str, bool, list, `None`, ±inf, `nan`, `10**400`, negative and >1 values are
  refused, under clamp on and off and on both validation paths.
* Non-mapping `weights` are refused.
* Valid weights (`0`, `0.3`, `1`, …) are accepted, and empty or absent weights
  are accepted.
* The sum ceiling holds without the clamp.
* Rollback restores the previous behaviour.

### Rollback

Set `MATCH_REQUEST_WEIGHT_STRICT_ENABLED=false`. The check returns to the
clamp-gated `float()` coercion.

---

## 8. LLM Security (ValidatedLLMClient)

**State**: Active — fully implemented (not a stub)
**Flag**: `LLM_PROVIDER` (default `"openai"` even if unset), `OPENAI_API_KEY` (required)

> **Correction**: earlier revisions of this doc and `DEFERRED.md: DEFERRED-002`
> described this as a stub requiring SDK integration. Inspection of
> `engine/security/P2_9_llm_schemas.py` confirms `_LLMBackend` and
> `ValidatedLLMClient` are fully wired to the OpenAI SDK — this was already
> shipped, just undocumented as active.

Input sanitization and output schema validation wrap the actual `_call()`
integration, which calls the OpenAI SDK using `OPENAI_API_KEY`. Raises
`FeatureNotEnabled("LLM SDK", flag="OPENAI_API_KEY")` only when the key is
missing — the provider selection itself (`LLM_PROVIDER=openai` |
`openai-compatible`) does not gate the feature.

### Activation Steps
1. Set `OPENAI_API_KEY` in environment (required — no default).
2. `LLM_PROVIDER` defaults to `openai`; set explicitly for clarity or to use
   an OpenAI-compatible endpoint.

### Rollback
- Unset `OPENAI_API_KEY`. Any LLM-backed call raises `FeatureNotEnabled`
  cleanly rather than failing at the network layer.

---

## 9. Constellation Orchestration

**State**: Accepted architectural gap (documented, not scheduled)

PacketEnvelope protocol, delegation chains, and hop traces are fully
implemented in `engine/packet/`, but multi-node Constellation routing
(Gate-authored dispatch across independently-deployed engine nodes) is not
exercised by this repo's test suite or CI. Single-node deployment — the only
topology this repo runs today — uses the chassis bridge directly
(`engine/boot.py: GraphLifecycle.execute()` → `chassis.actions.execute_action`),
never a cross-node hop.

### Why this is accepted, not a bug
- This repo (`Cognitive.Engine.Graphs`) is one **engine node**. It is not the
  routing authority — `constellation-gate` is (see that repo's `AGENTS.md`
  for the routing-law invariants: Gate is sole routing authority, worker
  dispatch must be Gate-authored, node-origin traffic must target Gate).
- Exercising real multi-node orchestration requires a second live engine
  node plus a Gate instance — infrastructure this repo does not provision
  and should not fake with local mocks that could drift from the real
  routing contract.
- The SDK chassis (`create_node_app()`) already registers this node with
  Gate at startup and keeps it registered (L9-PARTICIPATION-01),
  so the node-side half of the integration is live; what remains dormant is
  *receiving* Gate-dispatched cross-node requests, which requires an actual
  Constellation deployment to test end-to-end.

### What would close the gap
- A staging Constellation deployment (Gate + ≥2 engine nodes) with an
  integration test that dispatches a cross-node request through Gate and
  asserts `provenance.resolved_by_gate == true` on receipt.
- Out of scope for a single-repo change — requires coordination with
  `constellation-gate` and is tracked as a cross-repo follow-up, not a
  `DEFERRED.md` entry local to this repo.

---

## 10. Outcome Persistence (W2-02b)

**State**: On by default since founder decision D3 (2026-12-31); on in `docker-compose.prod.yml` (2026-11-08)
**Flag**: `OUTCOME_PERSISTENCE_ENABLED=True`
**Prerequisites**: PacketStore reachable (`PACKET_STORE_ENABLED`, `PACKET_STORE_DSN`).

Writes match outcomes through to the PacketStore. This is a second gate on top of
`FEEDBACK_ENABLED`: the feedback loop can run in-memory without it, and enabling it
without a reachable PacketStore degrades to logged warnings rather than hard failure.

---

## 11. Tenant Auth (W3-01) and the tenant allowlist (CEG-AUTH-01)

**State**: `TENANT_AUTH_ENABLED` active in the chassis; `TENANT_ALLOWLIST` is the
enforced control
**Flag**: `TENANT_AUTH_ENABLED=True` (default on)

What `TENANT_AUTH_ENABLED` does today: `chassis/auth/auth.py` decodes the JWT
`allowed_tenants` claim onto `request.state` and honours the service-to-service
bypass key. It does **not** compare the claim against the request tenant — the
middleware defers that "to the handler layer", and no caller ever forwarded the
claim into the engine. The engine-side branch of `_validate_tenant_access` that
would have compared it was therefore unreachable; CEG-AUTH-01 removed it rather
than keep code that documented an enforcement which did not exist.

**Legacy chassis (RU-082 / CEG-COR-039, DEC-29/DEC-30).** The legacy dict chassis
(`chassis/chassis_app.py`, dev/test only) now enforces the claim at the chassis,
where it belongs:

- `create_app` refuses to build (`ValueError`) outside `dev`/`local`/`test` while
  `REQUIRE_SDK_CHASSIS_IN_PROD` is on — the same predicate as
  `chassis.entrypoint.resolve_chassis` (`legacy_chassis_refusal`), so
  `uvicorn chassis.chassis_app:create_app --factory` cannot bypass the entrypoint.
- With `L9_API_KEY` set (`ChassisSettings.l9_api_key`) and
  `LEGACY_CHASSIS_AUTH_ENABLED=True` (default), `BearerAuthMiddleware` is
  registered: no `Authorization` → 401, wrong key → 403, `/v1/health` public.
- With `TENANT_AUTH_ENABLED`, POST `/v1/execute` compares `ExecuteRequest.tenant`
  with the token's `allowed_tenants` and returns 403 on a mismatch; a valid
  `X-Internal-Bypass-Key` skips the comparison. A string claim names one tenant.
- Without `L9_API_KEY` the legacy chassis stays auth-free, which is acceptable
  only because it cannot start outside dev/local/test.

Rollback in dev: `LEGACY_CHASSIS_AUTH_ENABLED=false` and/or
`TENANT_AUTH_ENABLED=false`; the factory guard is relaxed only by
`REQUIRE_SDK_CHASSIS_IN_PROD=false`. The SDK chassis (`chassis/node_app.py`) is
unaffected.

**Legacy chassis status mapping (RU-083 / CEG-COR-087 / CEG-COR-088).** With
`LEGACY_CHASSIS_STATUS_MAPPING_ENABLED=True` (default), the legacy POST
`/v1/execute` keeps the failure class: an open Neo4j circuit is HTTP 503 with a
`Retry-After` header (seconds, rounded up) instead of 200 with `status_code: 503`
inside `data`; `FeatureNotEnabled` and other `ChassisError`s use their
`status_code` (422 for a disabled feature) and an engine `ValidationError` (e.g.
the tenant allowlist rejection) is 422, where both were 500; other `EngineError`s
are 500 with their message; any other exception is 500 with the detail
`Internal server error` — before, its raw text (connection URIs, query text)
was the response body. The persisted response packet is unchanged and still
carries the error text. An unknown action stays 400 and success responses are
unchanged. Off restores the previous mapping.

The control that is enforced on every action is `TENANT_ALLOWLIST`
(comma-separated tenant ids, resolved into `EngineState` at startup):

| `TENANT_ALLOWLIST` | `L9_ENV` | Behaviour |
|---|---|---|
| set | any | tenants not listed are rejected (`ValidationError`, 422) |
| unset | `dev` / `local` / `test` / `staging` | every tenant admitted, with a WARNING at startup |
| unset | `prod` | **every tenant rejected** (fail closed) and an ERROR at startup naming the fix |

Before CEG-AUTH-01 the last row admitted every tenant with only a warning. A
production deployment that forgot the allowlist now refuses requests instead of
running open.

**Flag**: `TENANT_ALLOWLIST_REQUIRED_IN_PROD` (`tenant_allowlist_required_in_prod`),
default `True`. **Rollback**: set it to `false` to restore the pre-CEG-AUTH-01
last row (admit every tenant, WARNING at startup) without inventing an allowlist.

---

## 12. Capability Auth (W3-02 / W3-03)

**State**: Active
**Flag**: `CAPABILITY_AUTH_ENABLED=True` (default on)

Enforces the domain-spec capability model, mapping each action to the permissions it
requires. In deployed environments, a domain policy must explicitly grant every write
capability (`sync:write` includes `resolve`, `admin:write` includes admin operations).
An absent or missing policy entry never grants a graph write in production or other
deployed environments. In `dev`, `local`, and `test`, the capability guard retains
the established legacy compatibility bypass. `CAPABILITY_AUTH_ENABLED=False` is also
permitted only in those environments; production and staging-style environments reject
both bypasses.

To enable a write action in production, add the corresponding capability and allowed
subject to the domain pack, deploy the pack, and verify a denied read-only request before
admitting traffic. This CEG mechanism does not replace Gate/SDK caller authentication or
route authorization.

---

## 13. Graph Inference Feedback (EIE-008 / CEG-006)

**State**: Dormant
**Flag**: `GRAPH_INFERENCE_FEEDBACK_ENABLED=False` (default off)

Emits `graph-inference-result` to Enrichment.Inference.Engine through Gate.
EIE advertises that action to Gate and implements the whole consumer side —
packet validation, per-tenant queues, target extraction, a 0.55 confidence
floor, injection into the convergence loop — and nothing in CEG ever produced
the packet, so the loop had a consumer and no producer. Both sides were even
built to the same confidence floor.

### Prerequisites

- `GATE_URL` configured and Gate reachable; `graph-inference-result` is owned by
  `eie` in Gate's `CANONICAL_ACTION_OWNERS`, so Gate resolves the destination.
- EIE registered with Gate advertising `graph-inference-result`.

### Activation Steps

1. Set `GRAPH_INFERENCE_FEEDBACK_ENABLED=true`.
2. Drive the `admin` subaction `emit_inference_feedback` with an `entity`,
   an `entity_id`, and optionally a `rules` list (defaults to every registered
   inference rule).

### Validation

The dispatch result carries `sent_outputs`: how many findings cleared the 0.55
floor and were actually sent. `status: "skipped"` with
`no_outputs_above_confidence_floor` means nothing qualified and no packet was
sent — an empty `inference_outputs` list is valid to EIE and would cost a Gate
round trip to queue nothing.

### Rollback

Set the flag back to `False`. Each emission queues re-enrichment targets in EIE
and therefore spends EIE budget, which is why it ships off. This is now CEG's
only egress to EIE: CEG sends no `enrich` request (§15).

### Graph-read trigger (A3, `GRAPH_INFERENCE_TRIGGER_ENABLED`, default off)

Added 2026-11-22 (campaign EIE-CEG-GATE-COLLAB-2026-11-21). The activation
steps above feed the rules a caller-supplied `entity`, so what CEG sends is what
the caller asserted. With this flag on as well:

- **Evidence is the graph.** Inference reads the node as stored, scoped to the
  packet tenant (`n._tenant = $tenant`), and runs only the rules the tenant's
  spec authorizes (`plugins.inference_rules`; `rules: []` runs none). A node of
  another tenant is not found.
- **Trigger.** A node `sync` whose write committed evaluates the synced
  entities (at most 500 per batch). Relationship and outcome syncs do not.
  The sync response is unchanged (no new keys) and never waits for Gate:
  delivery is scheduled after it answers.
- **Change detection.** `evidence_revision` is a digest of the node's own
  properties (no `_`-prefixed keys, no timestamps); `rule_revision` digests the
  authorized rules, their declared parameters and the spec version. Both are
  stored on one `CegInferenceObligation` node per (tenant, entity_type = node
  label, entity_id). An unchanged revision pair is not new work; a finding
  whose value the graph already holds (an EIE writeback) proposes nothing; a
  finding set equal to the last accepted one is not resent.
- **Delivery.** One `graph-inference-result` through `engine/gate_egress.py`
  with an idempotency key bound to tenant, entity, both revisions and the
  findings. The obligation is `accepted` only on EIE's complete intake ack
  (`status: accepted`, `targets_queued` equal to the outputs sent) — an intake
  ack, not consumption. `partial` (some targets queued; never resent, since a
  resend could queue them twice), `unconfirmed`, `blocked` (no `GATE_URL`)
  and `pending` (Gate/EIE failure, or zero targets queued) are not delivered.
  `admin` `emit_inference_feedback` with `retry: true` re-sends a `pending`,
  `blocked` or `unconfirmed` obligation under its original key. Writes are
  compare-and-set on the revisions the decision read, and a superseded
  pending finding is retired, so a retry or a late scheduled delivery never
  sends a finding the graph no longer supports.
- **Admin.** `emit_inference_feedback` takes `entity_type` + `entity_id`
  instead of `entity` (refused while the flag is on); see
  `docs/contracts/HANDLER_PAYLOADS.md`.
- **Schema.** `init_schema` creates the uniqueness constraint
  `ceg_inference_obligation_key` on `(tenant, entity_type, entity_id)` and
  fails if it cannot (Neo4j 5 node-key/uniqueness support required). Until the
  constraint exists the trigger writes nothing (`obligation_constraint_missing`).

Activation: set both flags, declare the tenant's `plugins.inference_rules`,
run `admin init_schema`, ensure Gate's caller policy lets CEG originate
`graph-inference-result`. Rollback: set this flag off; obligation nodes stay
inert and the admin subaction returns to its caller-entity form.

### Sync-version counters are not evidence (A8 P22, `GRAPH_INFERENCE_EVIDENCE_EXCLUDES_SYNC_VERSION_ENABLED`, default on)

Added 2026-11-30 (#591). `evidence_revision` digested every first-party
property, and that included `sync_version`, the stale-write guard's per-subject
counter that EIE raises on every row. A resync of identical facts with a higher
`sync_version` therefore moved the revision: the obligation was re-evaluated
and rewritten (no resend, since the finding set equalled the accepted one), and
P22 — an identical resync changes nothing — failed on Neo4j
(`tests/integration/test_inference_resync_identity.py`).

- **On (default).** `sync_version` and the per-writer `sync_version_observed` /
  `sync_version_enriched` (decision D11 names, frozen ahead of the writer that
  sets them) are left out of the digest. They order writes; they assert nothing
  about the entity. The rules still read the node's properties unchanged.
- **Kept as evidence.** Every fact and every `<field>_provenance` companion. A
  companion records who supplied the fact, and an observed fact replacing an
  enriched one of the same value is a change in support. Sync precedence keeps
  the stored companion when a row omits it, so an identical resync does not move
  it (witness case `companions_omitted`). Item-level `provenance` lives on the
  line relationship, not the node, and was never digested.
- **Off.** Today's digest, byte for byte.

Turning it on changes the stored revision of any obligation written before:
the next sync of each such entity re-evaluates it once and resends nothing whose
findings were already accepted. Rollback: set it to `false`.

### Content-derived obligation key (l-obl-key, `GRAPH_INFERENCE_CONTENT_KEY_ENABLED`, default on)

Added 2026-12-01 (#591; decisions D23, D24, D25). The obligation key is the
`graph-inference-result` packet header `idempotency_key` (`pending_key` →
`emit_graph_inference_result` → SDK `TransportHeader`). It was bound to
`evidence_revision`, so an obligation sent but not accepted (`pending`,
`unconfirmed`, `partial`) whose evidence moved while its findings did not was
re-sent under a new key; Gate (which dedups only on the header key) and EIE (whose
intake key starts from it) could not recognise the duplicate. Witnessed on Neo4j
(`tests/integration/test_obligation_key_content.py`): one content under 2 keys
after a rename, under 36 keys across 20 concurrent resync rounds.

- **On (default).** Each finding's `provenance` drops the evidence revision
  (`ceg:graph:<label>:<id>/rules@<rule_revision[:16]>`) and findings are sent in a
  defined order (rule, field, canonical bytes). The canonical bytes are the
  canonical JSON (sorted keys, no insignificant whitespace, shortest round-trip
  floats) of the action, the tenant, the entity and the exact payload sent, every
  value and confidence included. The key, in precedence order (D24, D31):
  1. the canonical bytes equal the obligation's stored pending output bytes: the
     stored `pending_key`, unchanged (an identical resend, across an
     evidence-revision change or a restart);
  2. they equal the bytes of the last emission CEG sent
     (`last_sent_outputs_digest`): `last_sent_key` (a pending emission that never
     left CEG, e.g. Gate not configured, does not re-key a return to what was
     sent);
  3. otherwise `ceg:graph-inference:<tenant>:<label>:<id>:c<sha256[:32]>` over the
     canonical bytes followed by `last_sent_key` (empty on the first emission; an
     obligation written before `last_sent_key` existed chains its stored pending,
     then accepted, key).

  So a change in any value, rule, entity, tenant or confidence is a new key, and
  so is a return to earlier content after a different send (A → B sent → A):
  Gate caches a terminal success per key for `GATE_IDEMPOTENCY_TTL_SECONDS`
  (86400) and EIE's intake is unique per key and fact for 7 days, so reusing A's
  first key would leave EIE holding B. New stored fields on
  `CegInferenceObligation` (none on the wire): `last_sent_key` and
  `last_sent_outputs_digest` (sha256 of the canonical outputs), written by
  `record_delivery` in the same statement that records the send, for every
  delivery that may have left CEG (all but `blocked` and `skipped`), whether or
  not it is still the active pending key; an evaluation never writes them.
  `record_evaluations` applies a chained row only while the stored `pending_key`
  and `last_sent_key` still equal what the key was derived from, so that read and
  the write of the new pending key commit as one; a row that loses to a
  concurrent delivery record is `superseded` and re-evaluated on the next sync,
  as one that loses to a concurrent evaluation. Every key read comes from the
  stored obligation, never process memory. `evidence_revision` stays on the
  obligation for change detection and audit.
- **Return to the accepted set (D27, D28).** When the findings return to the
  accepted set while a later emission is outstanding (it may have reached EIE),
  the decision is `emit`, under a new chained key, not `same_findings`; with
  nothing outstanding it stays `same_findings`. Outstanding means
  `last_sent_key` is set and differs from `accepted_key`, which survives an
  intervening `no_findings` write (D28); an obligation written before
  `last_sent_key` existed uses `pending_findings_digest` set and different from
  the accepted digest (D27). Off: #599's `same_findings`.
- **Delivery order.** Deliveries for one obligation are not ordered: an
  in-flight older send can reach EIE after a newer one. The key chain does not
  sequence sends; tracked in #624 (since #599).
- **Deploy.** The first emission per obligation after deploy re-keys once.
  The one-time re-key applies only to new emissions (changed content or no
  stored pending key); an identical resend of a pre-deploy pending or
  unconfirmed obligation keeps its stored key (D32: its stored bytes are
  compared with the evidence revision dropped from `provenance`).
- **Off.** Today's payload and key, byte for byte
  (`tests/unit/test_obligation_key_content.py`). Rollback: set it to `false`.

### Per-obligation delivery ordering (l-obl-order, `GRAPH_INFERENCE_DELIVERY_ORDERING_ENABLED`, default on)

Added 2026-12-01 (#624; decisions D29, D30, D33; lane spec
`docs/campaigns/last-mile-11-30-26/lanes/l-obl-order.md`). `deliver` checked that
its pending key was still the obligation's and then sent; the check and the send
were not atomic, and deliveries run as independent tasks in each of production's
four uvicorn workers. So an older send for one obligation could reach Gate after a
newer one, and EIE could apply the stale findings last. Witnessed with two OS
processes on one Neo4j
(`tests/integration/test_obligation_delivery_order_multiprocess.py`): with the flag
off, B is sent while A is in flight and A lands after it.

- **On (default, D33/D38).** The stored obligation arbitrates. Every `emit` increments `emit_seq` in
  the `record_evaluations` statement that sets the pending key. Before sending,
  `deliver` claims the sequence it read with the obligation in its own
  write-locked statement (`claim_send`): granted only while that sequence is the
  current `emit_seq`, the pending key is still its own, and no claim is open. A
  sequence that was never claimed was never on the wire, so a newer one does not
  wait for it. The claim also requires the obligation to be still to be sent
  (`pending`, `blocked` or `unconfirmed`), so a late delivery never resends an
  accepted or partial one. A refused claim sends nothing: the delivery reports
  `deferred`, the obligation stays pending, and a watcher (an in-flight task,
  drained like a delivery) re-reads the obligation once a second and retries it
  through `retry_pending` as soon as no claim is open, or, while one is, once its
  lease may have expired, when the claim takes the stale claim over. So a newer
  emission behind a holder that crashed, was cancelled or could not record its
  disposition is sent once the lease has expired, within the watcher's limit.
  The watcher stops when the obligation is sent or no longer to be sent,
  and gives up after twice the lease (the obligation then stays pending, as a
  failed send does today, until a later sync or `retry_pending`). At the
  in-flight bound (`MAX_INFLIGHT_DELIVERIES`) no watcher starts, as no delivery
  starts there today. `record_delivery` settles the claim it holds
  (`claim_id`) in the same statement that records the disposition, even when a
  newer emission has meanwhile replaced the pending key, and the disposition is
  recorded only against its own pending key and claim. If a newer sequence is
  pending (`emit_seq > settled_seq`), it is scheduled through
  `schedule_deliveries`. `retry_pending` goes through the same claim. A claim open
  longer than the lease (`DEFAULT_INFERENCE_TIMEOUT_MS` 10 s + 20 s margin = 30 s)
  is taken over in the claim statement (lease clock `datetime.realtime()`, read after
  the node lock): it is settled, `claim_detail` reads `claim_expired` (the delivery
  disposition `last_detail`, which carries the zero-intake marker, is left alone), and the
  newer claim is granted under the same wire key (D30, no rotation; EIE
  deduplicates by that key for seven days).
- **New stored fields** on `CegInferenceObligation` (all optional; absent =
  legacy, claimed as sequence 0; none on the wire): `emit_seq`, `claimed_seq`,
  `settled_seq`, `claimed_at`, `claim_owner`, `claim_id`, `claim_open` and
  `claim_detail`.
  `claim_open` / `claim_id`, beside the spec's sequence pair, mark a claim as open:
  a retry re-claims a sequence that is already settled, which a comparison of
  `claimed_seq` and `settled_seq` alone could not tell from a settled claim.
- **Does NOT guarantee.** Crash after send: a sender that crashed after its send
  left CEG, before its disposition was recorded, may have that send arrive after a
  newer one sent under a takeover (same key, so a duplicate of the same content is
  deduplicated). A paused sender: one that claimed and then stalled past the lease
  before sending can still send after a takeover sent a newer sequence; the lease
  cannot revoke its permission, and there is no fencing at the receiver. Network
  reordering between CEG and Gate after a send leaves CEG. Receiver-side ordering
  at Gate or EIE (a wire change, next campaign). Ordering across different
  obligations.
- **Rollout.** Set the flag the same on every process that delivers for a tenant
  (production's four uvicorn workers share one container environment, so they
  switch together). A flag-off writer neither advances `emit_seq` nor respects or
  clears a claim, so a mixed fleet loses the guarantee, and a claim left open by
  a flag-on process is taken over only after its lease once the flag is back on.
- **Deploy.** Obligations written before have no `emit_seq` and no claim: their
  next delivery claims sequence 0 and the first `emit` after deploy starts the
  sequence at 1; nothing is re-keyed and nothing is resent.
- **Off.** Today's statements and parameters, byte for byte
  (`tests/unit/test_obligation_delivery_order.py`). Rollback: set it to `false`
  on every process.

### Graph inference stage counters (M2-L6, `GRAPH_INFERENCE_STAGE_COUNTERS_ENABLED`, default off)

`graph_inference_stage_counters_enabled` (`False`). When on, each process counts, per tenant,
the two stages of the graph-read trigger that CEG owns:
- each obligation **decision** `evaluate_and_record` makes: `unchanged`, `no_findings`,
  `same_findings`, `emit`, `entity_not_found_for_tenant`,
  `superseded_by_concurrent_evaluation`, `obligation_constraint_missing`;
- each delivery **disposition** `classify_intake_ack` returns: `accepted`, `partial`,
  `unconfirmed`, `blocked`, `skipped`, and `pending` (a send failure or a zero intake, left
  pending).

The `health` action reports the requesting tenant's counts under `graph_inference_stages`.
The response also carries `boundary`: `accepted` is EIE's intake acknowledgement only, and
consumption, retention and result persistence are `not_observed_by_ceg`. They are never
inferred.

- **Bounded.** The store keeps a fixed key set per tenant (`engine/state.py`
  `INFERENCE_STAGE_KEYS`) and only tenants in `TENANT_ALLOWLIST` when one is set. Without an
  allowlist it keeps at most `MAX_STAGE_COUNTER_TENANTS` (256); later tenants are not counted
  (`EngineState.inference_stage_overflow`, process-wide, never reported per tenant).
  `EngineState.reset()` clears it.
- **In process.** The counts cover this process since its start or last reset. They are not
  persisted, not aggregated across processes, and carry no Prometheus or dependency.
- **Exposure.** `health` is the unauthenticated probe. With the flag on, it reports activity
  counts for whichever tenant id it is called with. Turn it on only where that is acceptable.
- **Off.** Nothing is counted, and the `health` response is exactly `status` and `checks`, as
  before (`tests/unit/test_m2_p05_stage_counters.py`). No decision, key, emission or graph
  write depends on the flag. Witness on Neo4j:
  `tests/integration/m2_stage_observation/test_stage_counters_real_graph.py`.

### Graph inference obligation recovery (M2-L7, `GRAPH_INFERENCE_OBLIGATION_RECOVERY_ENABLED`, default off)

`graph_inference_obligation_recovery_enabled` (`False`), with
`graph_inference_recovery_interval_seconds` (`300`, 30–3600) and
`graph_inference_recovery_batch_size` (`100`, 1–1000). Operator decision D4 = A.

When on, `GraphLifecycle.startup` starts one background task per process after the driver
connects (`engine/feedback/obligation_recovery.py`). The task runs a pass at once and then
once per interval. Startup never waits for it. A pass covers every served domain whose
graph-read trigger is active (tenant = domain id, within `TENANT_ALLOWLIST` when one is set):
- **Obligation sweep.** Re-delivers at most `batch_size` of the tenant's `pending`, `blocked`
  and `unconfirmed` obligations, oldest `evaluated_at` first, each through `retry_pending`.
  - The stored key is used; recovery never mints one, and the zero-intake rotation is
    unchanged.
  - With `graph_inference_delivery_ordering_enabled` (the default) every send goes through
    the delivery claim. Two processes sweeping at once send one emission once.
  - A refused claim is left for its holder and the next pass.
  - The sweep pages on from the previous pass and wraps at the end. A delivery attempt does
    not move `evaluated_at`, so obligations that keep failing cannot starve newer ones.
- **Reconciler.** Re-evaluates at most `batch_size` committed entities per pass through
  `evaluate_and_record`, and delivers what it emits.
  - The entities are paged in id order over each sync endpoint's id property. That is an
    ordered index scan of the endpoint's uniqueness constraint, cut at the batch size
    (`read_entity_ids_page`). The cursor lives in the task and wraps at the end.
  - Each page is also cut at `MAX_TRIGGER_ENTITIES` (500), the most one
    `evaluate_and_record` call takes, so no id the cursor passes is skipped.
  - An entity whose evaluation was lost after its source commit has no obligation, or stale
    stored revisions. It is decided and recorded exactly as a sync would do it.
  - An entity already evaluated decides `unchanged` and writes nothing. With the M2-L6
    stage counters on, those `unchanged` decisions are counted too.

A failed pass is logged and retried at the next one; an unreachable Neo4j does not block
startup. `GraphLifecycle.shutdown` cancels the task; a send it interrupted stays
not-accepted in the graph and the next process recovers it (`drain_inflight` unchanged).

- **Promised:** at-least-once re-delivery under the stored key, within one interval plus
  the batches ahead of it, for every not-accepted obligation and every entity whose
  evaluation was lost, with no further sync.
- **Not promised:** EIE consumption or result persistence (EIE-owned), and nothing at all
  with the flag off.
- **Health exposure.** With `obligation_recovery_health_enabled` (default off) on, the
  `health` action adds `obligation_recovery` describing the loop: `state` is `running` while
  the held task has not finished, `stopped` with a `reason` once it finishes or is cancelled,
  and `disabled` when recovery is not enabled or no task was started. Off: the health
  response is byte-identical.
- **Off.** No task is created. Boot, shutdown and every inference and obligation path are
  unchanged.
- **Activation note.** On over an existing graph, the reconciler evaluates entities that were
  never evaluated, so CEG emits findings for history.
  - That backlog drains at most `batch_size` entities per tenant per interval.
  - Expect it, and consider starting with a small `graph_inference_recovery_batch_size`.
- **Known limitation.** No index covers the obligation sweep's `status` / `evaluated_at`
  predicates, so each pass scans the tenant's obligations. Only the rows it returns are capped.
  The index is a follow-up in `init_schema` (M2-L3).

Witnesses: `tests/integration/m2_recovery/test_recovery_real_graph.py` (real Neo4j, a booted
lifecycle, two processes for the concurrent sweep) and `tests/unit/test_m2_p06_recovery.py`.

---

## 14. Domain Database Provisioning (CEG-008)

**State**: Dormant by default; on in the deployment contract (`.l9/deployment.yaml`), because staging
and production read one pack folder and boot stops for a served pack whose database is missing
**Flag**: `AUTO_CREATE_DOMAIN_DATABASE=False` (default off)

`match` and `sync` route queries to a Neo4j database named after the domain id.
Neo4j does not create databases implicitly, so on a fresh instance every sync
and match failed with an `ExecutionError` until an operator ran
`CREATE DATABASE` by hand. With this flag on, `GraphDriver` provisions the
database on first use — once per database per process.

### Prerequisites

- **Neo4j Enterprise Edition.** `CREATE DATABASE` is an Enterprise
  administrative command; Community Edition rejects it.
- Credentials with database administration privileges.

### Activation Steps

1. Set `AUTO_CREATE_DOMAIN_DATABASE=true`.
2. No restart of Neo4j is required; the next query against an unprovisioned
   domain creates it.

### Validation

`Ensured Neo4j database '<id>' exists` is logged on the provisioning call.
A refusal (Community Edition, or missing privilege) is logged as a warning and
does **not** raise: a deployment whose database already exists is never blocked
by a CREATE it is not allowed to run.

### Rollback

Set the flag back to `False`. Provisioning stops; a query against an absent
database then raises `DatabaseNotProvisionedError`, which names the missing
database and the exact `CREATE DATABASE` command. That message is present
whether or not the flag is on.

---

## 14a. Schema Init at Boot (D8, lane l-schema)

**State**: Active
**Flag**: `INIT_SCHEMA_AT_BOOT_ENABLED=True` (default on; operator decision D8,
campaign LAST-MILE-MATCHING-2026-11-30)

`init_schema` ran only as the `admin` subaction. Nothing at boot called it, so
the graph-inference trigger (§13) wrote nothing and logged `obligation
constraint missing; run admin init_schema`, and no spec-required property was
enforced until an operator ran the subaction. With this flag on,
`GraphLifecycle.startup` runs `init_schema` for every loaded domain after the
handler dependencies are wired and before Gate registration.

- **Idempotent.** Every statement is `CREATE CONSTRAINT ... IF NOT EXISTS`. Two
  engines booting against one database at once both succeed and leave one
  constraint each. Concurrent schema DDL deadlocks in Neo4j
  (`Neo.TransientError.Transaction.DeadlockDetected`). At boot, `init_schema`
  retries a transient error up to 4 attempts with jitter. Boot runs domains one
  after another before the engine serves, so no other schema DDL in the process
  overlaps it. `admin init_schema` makes one attempt per statement, as before.
- **Circuit breaker.** Schema DDL never pushes an existing failure streak of the
  process-wide Neo4j breaker to `NEO4J_CIRCUIT_THRESHOLD`. Before every
  statement, including the edition probe, it reads the breaker's streak, which
  carries across statements and domains. When one more counted failure would
  reach the threshold, or the breaker is open within its recovery window, the
  statement is not sent and fails as `schema DDL not sent: …`. Once the
  window has passed, the next schema statement goes to the breaker as its
  recovery probe. A statement from a clean streak is ordinary traffic: with
  `NEO4J_CIRCUIT_THRESHOLD=1` the breaker is configured to open on any single
  counted failure, schema DDL included.
- **Required properties.** Each `required: true` ontology property gets a
  property-existence constraint (`REQUIRE n.<prop> IS NOT NULL`) where the
  server enforces one: Neo4j Enterprise. On Community Edition, which has no
  property-existence constraint, they are skipped and logged as `property
  existence constraints not enforceable on Neo4j community edition`, naming
  each `Label.property`. Uniqueness and the obligation constraint are still
  created. The obligation constraint is attempted before any strict
  failure is raised; in strict mode its own failure is reported with the rest. If the edition probe fails, the constraints are attempted as before.
- **Uniqueness at boot comes from declared identity.** Boot creates a
  uniqueness constraint only for a node sync endpoint's `idproperty` (the key
  sync MERGEs on). A name match such as `provider_id` or `valid` is not
  identity and could fail boot on existing data. `admin init_schema` keeps its
  pre-D8 rule (required and the name contains `id`).
- **Failure policy.** A domain whose schema cannot be initialised while Neo4j
  is reachable fails startup with `SchemaInitAtBootError`. The error names every
  failed domain, and the other domains are still attempted. Boot runs
  `init_schema` strictly: any constraint that cannot be created fails the
  domain. That covers a missing tenant database, a missing privilege, and
  existing data that violates the constraint. `admin init_schema` still logs
  and skips such failures, and the Community existence skip applies to both. When Neo4j is
  unreachable at connect, the existing boot contract stands: the container
  comes up and health reports `neo4j=error`. The skip is logged at ERROR with
  the affected domains, and `GET /v1/ready` stays 503 until the step has run.
  Recovery needs no restart: the engine checks every 10 s, and once Neo4j
  answers it runs the same strict path. If that fails, the failed domains are
  logged at ERROR, the node stays not ready, and the step is retried.
  `admin init_schema` is best-effort and keeps the name heuristic for
  uniqueness, so it is not equivalent to boot and does not make the node ready.

### Validation

`D8: init_schema at boot for domain=<id> (<n> constraints ensured)` is logged
per domain. `SHOW CONSTRAINTS` in the tenant database lists
`ceg_inference_obligation_key` (trigger on) and one `NODE_PROPERTY_EXISTENCE`
constraint per required property (Enterprise). Witnesses:
`tests/integration/test_boot_init_schema.py`, `tests/unit/test_boot_init_schema.py`.

### Rollback

Set `INIT_SCHEMA_AT_BOOT_ENABLED=false`. Boot no longer touches the schema;
`admin init_schema` remains the only way to run it, as before D8. Constraints
already created stay. The Community-edition skip and the deadlock retry stay in
`init_schema` either way.

---

## Neo4j Driver Bounds (D8 / ND-DRIVER)

**Flags**: `neo4j_query_timeout_enabled` (`NEO4J_QUERY_TIMEOUT_ENABLED`, default
`True`) and `neo4j_query_timeout_s` (`NEO4J_QUERY_TIMEOUT_S`, default `25`).

`GraphDriver.connect()` hard-coded its pool (50 connections, 3600 s lifetime,
60 s acquisition) and ignored the declared settings, and no statement carried a
transaction timeout, so a slow query held a pooled connection for as long as the
server let it run — past the 30 s `TransportHeader.timeout_ms` caller budget.

- **Pool** (always): `max_connection_pool_size`, `max_connection_lifetime` and
  `connection_acquisition_timeout` come from `neo4j_pool_size`,
  `neo4j_max_connection_lifetime` and `neo4j_connection_acquisition_timeout`.
  The defaults (50 / 3600 / 60) equal the former literals.
- **Timeout** (flag on, default — hardening that bounds each statement's
  server-side execution; a transaction bound, not a request deadline): `execute_query`, `execute_read` and both forms of
  `execute_write` run under a server-enforced transaction timeout of
  `neo4j_query_timeout_s` (a `neo4j.Query` timeout, or `unit_of_work(timeout=)`
  on the managed transaction function). A transaction function the caller
  already decorated with its own `unit_of_work(timeout=)` keeps it. Commands
  on the `system` database (provisioning's `CREATE DATABASE ... WAIT`, which
  carries its own WAIT bound) are not bounded.
- **Validation**: `Settings` refuses `neo4j_query_timeout_s` outside the open
  interval (0, 30), so one transaction's execution bound is shorter than the
  30 s caller budget.
- **What it does not bound**: it is a transaction timeout, not a request
  deadline. Connection acquisition before the transaction starts (up to
  `neo4j_connection_acquisition_timeout`), and the driver's retries of a
  managed read or write transaction after a transient error (up to its
  `max_transaction_retry_time`), are outside it. A request can therefore still
  exceed the caller's 30 s budget.
- **Failure**: the server terminates the statement and `GraphDriver` raises the
  engine's typed `ExecutionError` (action `graph_query`, tenant = the database),
  whose `__cause__` is the neo4j driver's transaction-timeout error
  (`Neo.ClientError.Transaction.TransactionTimedOut` or
  `...TransactionTimedOutClientConfiguration`; the driver has no dedicated
  class, so the code is matched). The connection returns to the pool. A
  `ClientError` on Neo4j 5, it does not count against the circuit breaker. Any
  other server error leaves the driver unchanged.

Out of scope: a per-request deadline derived from the request header.

Rollback: `NEO4J_QUERY_TIMEOUT_ENABLED=false` — statements are sent bare and
the server's `db.transaction.timeout` applies. Tests:
`tests/unit/test_driver_bounds.py`, `tests/integration/test_query_timeout.py`.

---

## 22. Health Commercial Mode (HEALTH-02 / COMM-01 / COMM-02) and batch ceilings (BATCH-01 / BATCH-02)

**State**: Dormant
**Flags**: `HEALTH_COMMERCIAL_MODE_ENABLED=False` (default off),
`HEALTH_ENTITLED_TIER=seed`, `HEALTH_BATCH_MAX_ENTITIES=100`,
`HEALTH_BATCH_COST_CEILING_USD=10.0`, `HEALTH_BATCH_ENTITY_COST_USD=0.05`

The health surface (§15) carries a Seed → Enrich → Discover → Autonomous
commercial model: `TIER_FEATURES` in `engine/health/health_schemas.py`, upgrade
prompts, and a Seed → Enrich conversion funnel. Nothing in this deployment
bills or entitles a tenant, and the tier used to be whatever the request
declared — so any caller could claim `autonomous` and receive auto-enrichment
(an EIE spend), while Seed callers were upsold and recorded in a funnel for a
product that cannot be bought.

One resolver, `resolve_effective_capabilities()` in `health_schemas.py`, now
decides every health call's capabilities. The request's `tier` is echoed back
as `requested_tier` and grants nothing, in either mode.

| Mode | Effective tier | Upgrade prompts | Conversion events |
|---|---|---|---|
| off (default) | full capability set (`autonomous` row, with `conversion_tracking` forced off) | never | never |
| on | `HEALTH_ENTITLED_TIER` (server-owned; unknown value → `seed`, logged) | yes | per the entitled tier's `TIER_FEATURES` row |

The enum, `TIER_FEATURES` and the report helpers are retained; only who
selects the row changed. The `auto_enrich` tier feature no longer has any
effect: CEG's enrichment trigger was retired (operator decision 2026-11-15, see
§15), together with `AUTO_ENRICH_VIA_GATE`. `enrichment_priority` and
`enrichment_dispatch` remain on every assess and batch entry for wire
compatibility and are always `null` (HEALTH-03 retired).

### Batch ceilings

`health_batch_assess` accepts `max_entities` and `cost_ceiling_usd` as
*requests*. Each is bounded above by `HEALTH_BATCH_MAX_ENTITIES` /
`HEALTH_BATCH_COST_CEILING_USD`; a request may lower a ceiling and never raise
it, and a negative or non-numeric value is rejected (422). The report's buckets
partition the request: `total_scanned` + `total_skipped` + `total_truncated`
= `total_candidates`; `estimated_eligible` replaces `total_enriched` (a batch
scan enriches nothing) and `dispatched` is always `0`: CEG dispatches no
enrichment.

**Cost model** (server-owned, 2026-11-15). The ceiling used to be charged with
the retired ROI priority's per-entity estimate. It is now charged with
`HEALTH_BATCH_ENTITY_COST_USD` (`health_batch_entity_cost_usd`, default `0.05`,
must be ≥ 0) for each entity that has a gap — a critical gap or an enrichment
target. An entity with no gap costs nothing, is not counted in
`estimated_eligible` and is counted in `total_skipped`, as before. An entity is
admitted only while `cost_usd + HEALTH_BATCH_ENTITY_COST_USD` stays within the
ceiling; `cost_usd` = `estimated_eligible` × the entity cost and never exceeds
`cost_ceiling_usd`. The request may lower `cost_ceiling_usd`, never raise it.

Choosing the default: the retired priority estimated
`(800 × critical gaps + 400 × scoring gaps) × min(3 + 0.5 × critical gaps, 5)`
tokens at $5 per million. A typical entity with 2 critical and 3 scoring gaps
came to 11,200 tokens, $0.056 (1 + 2: $0.028; 3 + 5: $0.099). `0.05` sits just
below the typical estimate, so the default $10 ceiling admits 200 such entities
where it admitted 178 — more than the default 100-entity window, so the window,
not the ceiling, bounds a default batch, as before. One difference is
intentional: the old rule also skipped an entity *with* gaps whose ROI fell
below its thresholds; that ROI judgement now belongs to EIE, so every entity
with a gap is eligible.

### Activation Steps

1. Decide the entitlement source. `HEALTH_ENTITLED_TIER` is a deployment-wide
   value; per-tenant entitlement needs a lookup that does not exist yet.
2. Set `HEALTH_COMMERCIAL_MODE_ENABLED=true` and `HEALTH_ENTITLED_TIER`.
3. The conversion-event store is in-memory and bounded; a persistent funnel
   store is a prerequisite for reading the metrics in anger.

### Rollback

Set the flag back to `False`. Prompts stop, events stop, and every call runs
with the full capability set again.

---

## 23. Strict Tenant Database (W7-01 / DB-STRICT-01)

**State**: Active (hardening; default flipped to on 2026-10-22)
**Flag**: `STRICT_TENANT_DATABASE=True` (default on)

Every tenant's data lives in a Neo4j database named after its domain id, so a
`GraphDriver.execute_query` / `execute_write` call that names no `database=`
can only mean the caller forgot — and the old silent fallback put that caller's
reads and writes on the shared `neo4j` database. The flag shipped `False` while
callers were audited; the audit found every engine caller names its database
(handlers, GDS scheduler, feedback, resolution, causal, scoring, sync), so the
default is now `True` and an omitted `database=` raises a `ValueError` that
names the method and this flag.

`handle_health`'s liveness probe passes `database="neo4j"` explicitly and is
unaffected. Live GDPR erasure (`erase_subject` admin subaction with
`GDPR_DRY_RUN=false`) passes the subject's domain database — the caller's
`domain_id`, the same value its dry-run count queries — so it runs under the
strict default without an opt-out.

### Rollback

`STRICT_TENANT_DATABASE=false` restores the `neo4j` fallback.

---

## 15. Health API (CEG-006)

**State**: Active (operator decision 2026-11-15)
**Flag**: `HEALTH_API_ENABLED=True` (default on; `docker-compose.prod.yml` also sets it explicitly)

EIE's enrichment trigger is the intended caller: it sends `health-assess`
through Gate (`health_batch_assess` for sweeps, `health_assess` for single
records) and reads `entity_health.critical_gaps`, `enrichment_targets`,
`readiness_score`, `grade` and `gate_completeness`.

**The enrichment trigger lives in EIE (operator decision 2026-11-15).** CEG's
own trigger — `compute_enrichment_priority` (the ROI priority),
`trigger_reenrichment_v2` and `engine.gate_egress.request_enrichment` (the
CEG → Gate → EIE `enrich` request) — was retired once EIE's trigger shipped
(EIE #350, #351, #352), with its flags `AUTO_ENRICH_VIA_GATE` and
`HEALTH_PRIORITY_STALENESS_ENABLED` and the unreachable
`engine/health/nightly_health_scan.py` (an ROI-sorted enrichment queue no
scheduler, handler or chassis called). CEG sends no enrichment request.
`enrichment_priority` and `enrichment_dispatch` stay on every response,
always `null`, deprecated and retained for wire compatibility; EIE never read
them. `tests/architecture/test_seam_gate_only.py::test_ceg_sends_no_enrichment_request`
locks this.
Set `HEALTH_API_ENABLED=false` to restore the dormant surface (every health
subaction answers `{"status": "disabled"}`).

Exposes `engine/health/api.py` through the subactions `health_assess`,
`health_batch_assess` and `health_report`. That module implemented three
handlers and was imported by nothing (CEG-006). The surface needs a gate of its
own, which is what this is.

### Route (HEALTH-01)

Health is **not** routed through `admin` (operator decision 2026-10-22). The
canonical route is the advertised action `health-assess`, owned by `ceg` in
Gate's action-ownership map (Constellation.Gate lane G3: consumer and operator
keys call it; worker keys are refused it, except EIE's node `enrichment-engine`,
which Gate admits for `health-assess` alone — HEALTH-01 amendment 2026-11-15,
Constellation.Gate #43, `WORKER_ORIGINATED_OPERATOR_ACTIONS`). CEG checks only
Gate provenance, never caller kind. `engine/handlers.py::handle_health_assess`
dispatches exactly the three subactions above and refuses every other
`subaction` with `ValidationError`, so nothing else `admin` offers is reachable
from a Gate-routed packet. `admin`, `health` and `healthcheck` are never
advertised (`engine/spec.yaml`, `tests/architecture/test_seam_gate_only.py`);
the same subactions stay on `admin` only so a direct operator call in dev keeps
working. Both routes share one dispatcher (`_dispatch_health`), so the flag,
the HEALTH-05 check and the results are identical.

The SDK runtime admits inbound actions from `L9_ALLOWED_ACTIONS`
(`constellation_node_sdk.runtime.inbound_policy`). `make dev` derives that list
from `ACTION_HANDLERS`; the deployment surfaces (`docker-compose.yml`,
`docker-compose.prod.yml`, `.env.template`) enumerate it by hand and must list
`health-assess` for a Gate-routed health packet to be admitted.

### Validation

With the flag off the subactions return `{"status": "disabled"}` rather than
404-ing, so an operator can tell "switched off" from "not a subaction".

### Identity (HEALTH-05)

Tenant id, domain spec id and Neo4j database name are one identity — there is
no mapping layer (operator decision 2026-10-22). `payload.domain` may be absent
or equal to the packet tenant; any other value is rejected by `handle_admin`
before a domain pack is loaded, and again by `engine/health/api.py` for direct
callers. A health call cannot read another tenant's spec.

### Rollback

Set back to `False`. Note that assess/report append to the conversion-event
store in `engine/health/health_report.py` only while commercial mode (§22) is
on; that store is bounded (`CONVERSION_EVENT_MAX`) and discards oldest-first.

---

## 16. Domain Pack Admission: Unvalidated and Dormant Packs (CEG-009 / Stage 2 R07)

**State**: Dormant
**Flags**: `UNVALIDATED_DOMAIN_PACKS_ENABLED=False`, `DORMANT_DOMAIN_PACKS_ENABLED=False` (both default off)

The loader admits a pack through one generic, fail-closed policy
(`engine.config.loader.withholding_reason`) that names no domain:

1. the pack validates against `DomainSpec`;
2. the pack does not declare `domain.activation: dormant` — or the operator set
   `DORMANT_DOMAIN_PACKS_ENABLED=true`;
3. every gate compiles to executable Cypher (`admission_defects`) — or the
   operator set `UNVALIDATED_DOMAIN_PACKS_ENABLED=true`.

A withheld pack is neither listed by `list_domains` nor loadable; the refusal
names the reason and the override. This replaced the former per-domain flag
allowlist (`idea_portfolio_enabled`, and the seven CEG-009 packs named in the
loader). The same packs are withheld as before — `idea-portfolio` because its
pack now declares itself dormant, the seven below because their gates still do
not compile — but the engine no longer knows any of them by name, and an
unknown but valid pack is admitted on the same terms.

CEG-009 moved nine domain packs out of a flat `<name>_domain_spec.yaml` shape
the loader never reads into `domains/<id>/spec.yaml`. Making them readable
exposed that seven do not compile to executable, faithful Cypher:

| Pack | Defect |
|---|---|
| `executive-assistant` | `RELATES_TO` fallback + `$85.0` |
| `repo-as-agent` | `RELATES_TO` fallback + `$5` |
| `roofing-company` | `RELATES_TO` fallback + `$1` |
| `aios-god-agent` | `RELATES_TO` fallback |
| `healthcare-referral` | `$1` |
| `legal-discovery` | `strictwhen` on a gate, consumed by no compiler |
| `research-agent` | `strictwhen` on two gates, consumed by no compiler |

Three root causes, all in the spec-to-Cypher contract rather than in the files:

1. `type: traversal` gates written with `pattern` and `condition`, which
   `GateCompiler` does not consume. With no `edgetype` the compiler falls back
   to `RELATES_TO`, an edge no ontology here declares, so the gate is a hard
   filter that matches nothing.
2. A scalar `queryparam` (`85.0`, `5`, `1`). `GateSpec.coerce_queryparam_to_str`
   turns it into a string; since C-009 validates parameter names like labels
   the compiler refuses the gate outright instead of emitting `$85.0`.
3. `strictwhen` on a gate. `GateSpec` declares it and nothing under `engine/`
   consumes it, so a gate the author wrote as conditional (`legal-discovery`,
   `research-agent`) runs as an unconditional hard filter.

**Do not turn this on to "see if they work".** They do not: the first serves
zero candidates, the second fails at execution. Fixing them means either
compiler support for `pattern`/`condition` and literal operands, or a declared
query-schema parameter per constant — a schema decision, not a file move.

`tests/unit/test_domain_pack_shape.py` holds both ends: an admitted pack must
compile to executable Cypher, and every withheld pack must still have a live
generic reason (a compile defect or a declared dormant posture). A pack fixed
later is served automatically — there is no per-domain list to forget it in.

### Scoring admission (RU-020 / CEG-COR-027..029)

`SCORING_ADMISSION_CHECK_ENABLED` (default `False` — owner decision 2026-10-29:
withholding stays off, and every pack is served as on main, until the operator
enables it) extends `admission_defects`
from gates to scoring. For every declared match direction each applicable
dimension is compiled as `ScoringAssembler` compiles it, and the pack is
withheld when:

- the scoring compiler refuses a dimension (for example a `community_bridge`
  whose `query_<prop>` is unbound; `preference_attention` without
  `metadata.success_value` is reported once, as the named
  `undeclared scoring metadata: …` defect, by
  `PREFERENCE_ATTENTION_METADATA_REQUIRED_ENABLED` — see §32);
- a dimension references a `$parameter` that `handle_match` does not bind —
  not a queryschema field, derived parameter, scoring `queryprop`, `top_n`, or
  a value the assembler binds itself (`community_bridge` without a
  `query_<prop>` field; `geodecay`'s `$lon`);
- a dimension declares an option nothing produces: `null_strategy:
  inherit_prior` or `cold_start_fallback: structural_similarity`, unless the
  pack declares the property they read (`_prior_<dim>`,
  `shared_neighbor_score`) on a candidate node, which sync writes.
  `population_mean` (either option) reads `$_popmean_<dim>`: a pack that
  declares it as a queryschema field or derived parameter is admitted
  (`handle_match` binds it); otherwise it is the unbound-parameter defect above.

Each such pack failed every match (`ValueError` / `ParameterMissing`) or
silently degraded. `freight-matching` was withheld by this check while its
scoring referenced `$lat` / `$lon` / `$target_price` (CEG-COR-011); since RU-037
its dimensions declare their operands and it is served.
Rollback: `SCORING_ADMISSION_CHECK_ENABLED=false` (gate-only admission, the
previous wording of the withholding reason), or
`UNVALIDATED_DOMAIN_PACKS_ENABLED=true` to serve every validated pack.

### Scoring spec strict validation (CEG scoring audit L2, D3)

`SCORING_SPEC_STRICT_VALIDATION_ENABLED` (default `True` — operator decision
D3, option A, 2026-11-26) refuses structurally invalid scoring declarations at
the schema owner (`engine/config/schema.py`), so the `DomainSpec` fails to load
with a pydantic `ValidationError` naming the defect:

- a `defaultweight` that is non-finite (`.nan`, `.inf`) or negative;
- a non-finite `defaultwhennull`;
- two scoring dimensions with the same `name` (the name is the Cypher alias
  and the learned-weight key, so the second silently shadowed the first);
- an unknown key on a scoring dimension (`extra="forbid"` semantics);
- `aggregation: multiplicative` (never compiled: the score is always the
  additive weighted sum);
- `preference_sample_size` that is not a positive integer (`auto` was never
  resolved and crashed the compiler);
- a `decision_arbitration.constraints[].dimension` naming an undeclared
  scoring dimension;
- a `preference_attention` dimension active in a match direction where no
  traversal step applicable to that direction binds a `qe` node (its outcome
  sample is matched from `qe`; unbound, the subquery matched every node);
- a non-default value for an option no engine code reads: `normalization`,
  `edge_type_strategy`, `entity_types`, `adaptive_sample_size`,
  `preference_attention_feedback_blend`, Pareto `weight_hint`, arbitration
  `optimization_method` and `policy_weights`;
- an option whose input nothing produces (the producer rules under "Scoring
  admission" above): `population_mean` without a `_popmean_<dim>` queryschema
  field or derived parameter, `inherit_prior` / `structural_similarity`
  without the candidate property they read.
  The candidate property counts only where the dimension scores (CEG-R01):
  it must be declared on each candidate label of every match direction the
  dimension applies to (`matchdirections`, else every declared direction); a
  declaration on another direction's candidate is not a producer. The
  loader's admission producer check (`SCORING_ADMISSION_CHECK_ENABLED`)
  applies the same rule; with this flag off both use the former union over
  every candidate node.

Every committed design pack loads with the flag on. This flag does not touch
admission withholding: `SCORING_ADMISSION_CHECK_ENABLED` keeps its default
(`False`). `tools/validate_domain.py --dry-run <pack-or-root>` reports,
without serving anything, which published packs this flag would refuse, so
operators can check them before deploy. Rollback:
`SCORING_SPEC_STRICT_VALIDATION_ENABLED=false` (such packs load as before).

Also in this lane (no new flag): `cypher_number` refuses `inf` / `-inf` /
`nan`, which Python renders as identifiers Cypher cannot parse as numbers.

Tests: `tests/unit/test_scoring_spec_strict_validation.py`.

### Full-match admission (RU-039)

`ADMISSION_CHECKS_FULL_MATCH` (default `False` — owner decision 2026-10-29:
withholding stays off, and every pack is served as on main, until the operator
enables it) makes admission keep the promise
that an admitted pack executes for every declared match direction. For each
direction `TraversalAssembler.assemble_traversal` must not raise,
`GateCompiler.compile_all_gates` must not raise, and every `$parameter` in the
gate WHERE, the traversal and the scoring clause must be a queryschema field, a
derived parameter, a scoring `queryprop` (backfilled by `handle_match`), `top_n`
or a value a compiler binds itself; otherwise the defect names the direction
and the parameter or step. No Neo4j access. `mortgage-brokerage` was withheld
by it until RU-038 rewrote its `lenderresolve` step in the assembler's
`(alias:Label)-[:TYPE]->(alias:Label)` grammar (CEG-COR-012); it failed every
match before. The repaired pack compiles cleanly. It is served, as on main
(owner decision 2026-10-29), without state-licensing or lender-blacklist
enforcement; its DEC-15 `domain.activation: dormant` declaration is left
commented in the pack until the owner enables withholding. Rollback: `ADMISSION_CHECKS_FULL_MATCH=false` (with
`SCORING_ADMISSION_CHECK_ENABLED=false` for the pre-remediation verdicts) or
`UNVALIDATED_DOMAIN_PACKS_ENABLED=true`.

### Exclusion endpoint validation (RU-041 / CEG-COR-019)

`EXCLUSION_ENDPOINT_VALIDATION` (default `False` — owner decision 2026-10-29;
the legacy fragment below is what ships until the operator enables it): the
exclusion gate compiles
to `NOT EXISTS { MATCH (candidate)-[:EDGE]->(…) }`, always anchored at the
matched candidate. A gate that declares `fromnode` / `tonode` (an anchor the
compiler ignores), or whose ontology edge type is undeclared or does not start
at a candidate label of the gate's direction(s), compiled to a predicate that
is always true. The compiler now refuses it, naming the gate, and admission
withholds the pack. The case that motivated it, `mortgage-brokerage`
`blacklist_exclusion` (`BorrowerProfile -[:BLACKLISTEDLENDER]-> Lender`), was
removed by RU-038; until a query-anchored exclusion construct exists (DEC-15 "D
now, then A") the blacklist is not enforced, and the pack is served as on main
(owner decision 2026-10-29) rather than declared dormant. A
candidate-origin edge (PlasticOS `exclusion_check`) compiles unchanged.
Rollback: `EXCLUSION_ENDPOINT_VALIDATION=false`.

---

## 17. Gate Re-registration

Gate keeps its node registry in memory, and its health monitor only probes
nodes that are already registered — it never discovers an unregistered one.
A single startup registration therefore leaves this node unroutable after any
Gate restart (observed on the Constellation Docker rail: after `docker restart`
of Gate, `match` answered `404 no node registered` until CEG itself restarted),
or when Gate was unreachable at CEG's startup.

`sdk_participation_enabled` (default `True`, hardening) gives Gate
participation to Gate_SDK (L9-PARTICIPATION-01). `chassis/node_app.py` then
calls `create_node_app(auto_register_with_gate=True)`: the SDK registers at
startup from `GATE_NODE_SPEC_PATH`, re-registers every
`GATE_REREGISTRATION_INTERVAL_SECONDS` (default `300`; `0` registers once
only), each attempt `overwrite=True` so repeats are idempotent, and answers
`GET /v1/ready` 503 while Gate has not accepted the node. `GET /v1/health`
stays a liveness probe and reports the participation state.
`GATE_REGISTRATION_ENABLED=false` turns the SDK registration off.

`SDK_PARTICIPATION_ENABLED=false` rolls the cutover back. GraphLifecycle then
runs `engine/gate_registration.py`, and `gate_reregistration_enabled` plus
`gate_reregistration_interval_seconds` (default `300`) bound that loop. The
SDK chassis passes `auto_register_with_gate=False` on that path so the two
loops do not both register.

---

## 18. Causal Rejection Enforcement (CEG-FIX-001)

When a domain sets `causal.enabled`, `handle_outcomes` runs
`CausalEdgeRuntimeValidator` (R3) over the outcome's RESULTED_IN edge record
(`source_ts`, `target_ts`, `confidence`, judged against the domain's
`RESULTED_IN` `CausalEdgeSpec`). Before CEG-FIX-001 a rejection was only
logged, and both write paths still created the edge.

`causal_rejection_enforcement_enabled` (default `True`, hardening) makes the
rejection binding. A rejected edge is not created by either write path, the
`TransactionOutcome` node is still recorded — the validator judges the edge,
not the outcome observation (`docs/contracts/data/graph-schema.yaml`) — and
the response carries `rejected_count`, matching `handle_sync`.

Two consequences follow from the domain's causal configuration:

- the edge record names `RESULTED_IN`, so `CausalEdgeSpec.temporal_validation`
  is applied: `source_ts` must strictly precede `target_ts` when both are given;
- with `causal.enabled` and no `RESULTED_IN` entry in `causal.causal_edges`,
  every outcome edge is rejected as `invalid_edge_type`.

Domains with `causal.enabled=false` are unaffected: the validator is not
consulted and the edge is written as before.

`CAUSAL_REJECTION_ENFORCEMENT_ENABLED=false` restores the log-only behaviour.

---

## 19. Ingress Packet Audit (CEG-FIX-002)

On the SDK chassis (`L9_CHASSIS=sdk`), `chassis/handler_registration.py` wraps
every engine handler so each call persists a request/response packet pair to
PacketStore. Before CEG-FIX-002 the wrapper minted a new trace id and rebuilt
the request with `inflate_ingress`, so the audited pair carried a `packet_id`,
`trace_id`, `correlation_id` and lineage `root_id` unrelated to the packet Gate
sent. Gate_SDK holds one trace, one correlation and one root across every
generation of a request.

`ingress_packet_audit_enabled` (default `True`, hardening) registers the
wrapper in the SDK's packet-aware `(tenant, payload, packet)` form: the audited
request is the ingress packet itself and the audited response derives from it.
Engine handlers keep their `(tenant, payload)` signature, and the wire
response is unchanged.

The flag is read when handlers are registered (node app startup), because the
SDK dispatches on the wrapper's parameter count.
`INGRESS_PACKET_AUDIT_ENABLED=false` restores the reconstructed request.

---

## 28. Relationship Evidence Sync (QM.POC0.CEG.GRAPH_EVIDENCE.002A)

**State**: Active (default on since 2026-10-30, operator decision)
**Flag**: `RELATIONSHIP_SYNC_ENABLED=True` (`relationship_sync_enabled`, default on)
**Requires**: Neo4j Enterprise Edition 5.7+ (relationship property uniqueness constraints)

`sync` to an endpoint that declares `targetedge` / `fromnode` / `tonode` writes
typed evidence edges (`ceg.relationship_evidence.v1`) that the local
`graph_evidence_priority_v1` scorer reads. Off: such a request is refused with
`FeatureNotEnabled` and no edge is written, whatever the tenant spec declares.
On: the declaration, tenant and evidence guards all still apply, the batch is
written in one transaction, and a per-type uniqueness constraint on
`(_tenant, evidence_ref)` is created on first use. Node sync is unaffected in
both states.

### Enterprise requirement (open operator action)

The `(_tenant, evidence_ref)` uniqueness constraint is what stops two
concurrent writers both committing one `evidence_ref`; a transaction alone
cannot, because each writer's MERGE matches only its own endpoint pair. The
constraint is a relationship property uniqueness constraint, an Enterprise
Edition 5.7+ feature. On Community Edition creating it fails, and every
relationship sync is refused with `ExecutionError` before any write ("requires
Neo4j Enterprise 5.7+; nothing written"). Node sync is unaffected.

**Open:** the production Neo4j account is not yet on Enterprise. Until it is
upgraded, relationship sync fails closed in production. Tracked in
`.claude/rules/system-state.md` (Pending Operator Actions).

The constraint is ensured (`CREATE CONSTRAINT ... IF NOT EXISTS`) before every
relationship write. `constraint_ensure_memo_enabled` (§30 "Constraint ensure memo",
default off) reduces that to once per database and relationship type per process
within 30 s; a failed ensure is never remembered, so the refusal above is unchanged.

### Validation

`tests/unit/test_relationship_sync.py` (flag off/on, node sync unchanged,
constraint unavailable refuses the batch) and
`tests/integration/test_graph_evidence_score.py` (rollback, concurrent
identity, replay).

### Tenant mapping declarations (QM.POC0.TENANT_ASSOCIATION_MAPPING.004)

`observedfrom` (provider associations a relationship endpoint accepts),
`refnamespace` (a node label's graph-ref namespace) and `evidencerelevance`
(approved relevance of an evidence edge type) are tenant-spec declarations, not
flags. They are validated on every spec load, unconditionally: a malformed,
ambiguous or conflicting declaration stops the spec from loading
(`engine/config/tenant_mapping.py`). Writes they describe are still gated by
`RELATIONSHIP_SYNC_ENABLED`. A declared `refnamespace` refuses node and
relationship rows whose ids fall outside it, before compliance records the
request or anything touches the graph. Relevance reaches scoring only from a
`-reviewed` or `-production` spec. Tests:
`tests/unit/test_observed_association_schema.py`,
`tests/integration/test_tenant_mapping_identity.py`.

### Rollback

Set the flag to `false`. Edges already written keep their stamp and stay
readable by the scorer; the constraint is left in place.

### Audit on commit (`relationship_sync_audit_on_commit_enabled`, default `True`)

The compliance checks (prohibited fields, field mappings) still run before any
graph I/O, but the `Sync <type> batch_size=N` mutation record is buffered only
after the relationship write committed. A refused or rolled-back batch records
nothing; no audit entry is ever removed. Off: recorded before the write, as for
node sync. Tests: `tests/unit/test_relationship_sync.py` (refusal, rollback).

### Observed association provenance (D-9, #386)

The tenant spec held by CEG decides which provider associations a relationship
endpoint accepts (`observedfrom`). A producer's mirror of that spec is not CEG
approval. A relationship row may carry an optional `observed_association`
object with exactly `provider`, `fromobjecttype`, `toobjecttype`,
`associationcategory` and `associationtypeid`. It is provenance, checked and
never stored, so `ceg.relationship_evidence.v1` is unchanged (additive key).

Always, whatever the flag: a present key must name one entry of the endpoint's
own `observedfrom`, on a row with `assertion_status: observed`. A malformed,
reversed or undeclared key, a key on an endpoint without `observedfrom`, and a
key on a `reported`/`inferred` row refuse the whole batch before compliance
records the request or anything touches the graph, with
`ObservedAssociationRejectedError` (a `ValidationError`, HTTP 422). A failure packet
carries the error class name, not its message, so that name is how a producer
learns its spec mirror has drifted from CEG.

`observed_association_required` (`OBSERVED_ASSOCIATION_REQUIRED`, default
`False`): on, an observed row for an endpoint that declares `observedfrom` must
carry the key. It ships off because EIE does not send the key yet, and turning
it on first would refuse every observed row EIE sends. **It must be on before
production/live acceptance.** Order: deploy this CEG change, then EIE sending
the key (Quantum-L9/Enrichment.Inference.Engine), then set the flag. Endpoints
without `observedfrom` are unchanged in both states. Tests:
`tests/unit/test_observed_association_provenance.py`.

### Evidence identity per type (`evidence_identity_per_type_enabled`, default `True`)

On: `handle_score` dedupes on `(relationship_type, evidence_ref)`, the identity
this sync writes, so one `evidence_ref` under two types is not
`conflicting_evidence`. Off: `evidence_ref` alone. Tests:
`tests/unit/test_graph_evidence_binding.py`.

## 31. Typed sync contract — list and map shapes (2026-11-11)

**Flags**: `SYNC_DECLARED_PROJECTION_ENABLED=True`, `SYNC_ROW_TYPE_VALIDATION_ENABLED=True`,
`SYNC_UNDECLARED_PROPERTY_REFUSAL_ENABLED=False`

The sync generator relied on shapes the spec could not declare: childsync
assumed a list of maps under an untyped `field`, taxonomy edges assumed a
scalar (a list silently created no edge while the sync reported success), and
`SET n += row{.*}` stored whatever a row carried. `PropertySpec` now declares
`list` (element type in `items`) and `map` (keys in `properties`):

```yaml
- {name: certifications, type: list, items: {type: string}}
- name: processed_polymers
  type: list
  items:
    type: map
    properties:
      - {name: code, type: string, required: true}
```

Storage rule: `list<primitive>` is storable; `map` and `list<map>` are wire-only
and legal on a node only as the `field` of a childsync on a sync endpoint
targeting that node. Admission (`admission_defects`, unconditional — the
override is `UNVALIDATED_DOMAIN_PACKS_ENABLED`, §16) refuses a declared `map` /
`list<map>` nothing consumes (Neo4j cannot store either), and a node sync
endpoint whose childsync field is not declared `list<map>` on `targetnode`,
whose `targetid` is not a required scalar of the item map (and a scalar of the
child node), whose taxonomy field is not a scalar or `list<scalar>`, or whose
`fieldsupdated` names an undeclared or wire-only property.

| Flag | On | Off |
|---|---|---|
| `sync_declared_projection_enabled` | `SyncGenerator.project_batch` binds `$batch` as `{node: <declared storable keys present>, children: {<field>: [<item keys the child node declares>]}}`; the Cypher is `SET n += row.node`, `FOREACH (child_row IN coalesce(row.children.<field>, []) \| MERGE ... SET c += child_row ...)` (`ON CREATE SET` for a `managedby: static` child), and a `list<scalar>` taxonomy field `OPTIONAL MATCH (tax:L) WHERE tax.<id> IN coalesce(row.node.<field>, [])` → one edge per element | `SET n += row{.*, <child fields>: null}` / `SET n += row` and the §20 paths |
| `sync_row_type_validation_enabled` | `handle_sync` builds a `SyncRowContract` (`engine/sync/row_contract.py`) for a node endpoint and refuses the whole batch on any defect, before compliance logging and before any Cypher, with `SyncRowRejectedError` (a `ValidationError`) listing every defect: `row 0 processed_polymers: expected list<map>, got string`, `row 1 processed_polymers[0]: expected map, got string`, `row 2 rate_per_ton: expected float, got string`, `row 3 processed_polymers[0].code: expected string (required), got missing`. No coercion; values are never echoed (only JSON types). `required` is enforced on the endpoint's `idproperty` and on map members; `nullable: false` refuses null | No ingress check; a mistyped row fails the whole statement inside Neo4j (`ExecutionError`) |
| `sync_undeclared_property_refusal_enabled` | Undeclared keys (top level or inside a map) are row defects: `row 0 color: expected no such declared property, got string` | Undeclared keys are dropped by the projection (never written), counted in the response as `undeclared_properties: {<key path>: <rows>}` and logged by name |

**Frozen class name.** `SyncRowRejectedError` (a `ValidationError`, in
`engine/handlers.py`) is part of the wire contract: the SDK failure packet carries the
class name as `payload["error"]` (the defect list reaches the message only with
`expose_internal_errors`), and a consumer tells this refusal from any other failure by
comparing that name for equality. The refusal is deterministic: the same rows are
refused again until the rows, the tenant's spec or CEG's sync flags change. The class
defines no `problem` attribute, which would replace the class name in the packet. A
rename, alias or subclass is a contract change. Pinned by
`tests/unit/test_typed_sync_contract.py`.

Rollback of the write and ingress behaviour is `SYNC_DECLARED_PROJECTION_ENABLED=false`
and `SYNC_ROW_TYPE_VALIDATION_ENABLED=false`; a pack whose declarations admission
refuses is served only with `UNVALIDATED_DOMAIN_PACKS_ENABLED=true`. Domain-spec
changes of this section: plasticos 1.4.0 declares `Facility.processed_polymers`
as `list<map{code: string required}>`; the synthetic `orbital-logistics` 0.2.0
fixture carries a `list<string>` property, a `list<string>` taxonomy field and a
`list<map>` childsync.

## Declared temporal value types (ceg-scoring-audit L1, operator decision D1, 2026-11-26)

JSON has no temporal type, so a declared `datetime` / `date` / `duration`
reaches `sync` as an ISO-8601 string. The node sync projection wrote that
string, and every temporal expression the match query compiles —
`duration.inDays(candidate.p, datetime())` in `temporalproximity`, the
freshness gate's `candidate.p >= datetime() - duration(...)` — refuses or
nulls a string (ND-TEMPORAL-SYNC). Once a value *was* native (a `datetime()`
stamp such as the `n.updated_at = datetime()` UNWINDMATCHSET writes,
`engine/sync/generator.py`), the response row carried a `neo4j.time.DateTime`
that crashed `deflate_egress` with a raw `TypeError` (ND-SERIAL); a stored
`Infinity` crashed it with a raw `ValueError` (SC-003, response part).

| Flag | On (default) | Off |
|---|---|---|
| `sync_temporal_native_values_enabled` | `SyncRowContract.project` (`engine/sync/row_contract.py`) writes a declared `datetime` as an aware `datetime`, `date` as `date`, `duration` as `neo4j.time.Duration` (weeks and fractional units included), on the node, in `list<temporal>` and in childsync items — the driver stores Neo4j `DateTime` / `Date` / `Duration`. Ingress (`sync_row_type_validation_enabled`) refuses a timezone-naive datetime: `row 0 opened_at: expected datetime, got string (timezone-naive ISO-8601 datetime)`; a date-only string is not a datetime. Malformed values and non-finite floats stay refused; values are never echoed | The ISO strings are stored as sent; a naive datetime is accepted |
| `egress_value_normalisation_enabled` | `deflate_egress` (`engine/packet/chassis_contract.py`) first runs `normalise_egress_values` on `engine_data`, **in place**, so the response packet and the dict `chassis/actions.py` returns carry the same values: Neo4j temporals → `iso_format()` (nanoseconds and offset kept), Python temporals → `isoformat()`, `timedelta` → ISO duration. A non-finite float, or any value with no JSON form, raises `EgressValueError` (a `ValueError`) naming its path (`data.candidates[0].candidate.rate_per_ton`), never the value | A temporal or a non-finite float crashes egress (legacy) |
| `freshness_gate_declared_temporal_enabled` | A freshness gate whose `candidateprop` every applicable candidate label declares `date` compiles `candidate.p >= date() - duration({days: N})`; `datetime`-declared, undeclared (`updated_at`) or mixed keep `datetime()` | Always `datetime()`: a native `Date` compares null and fails every candidate |

No historical data is converted (D1). The read-only audit of string-valued
declared temporals ships separately (PR #565, `fix/scoring-l1b-temporal-storage-audit`,
with its own runbook). Relationship-endpoint
(`targetedge`) rows write only the fixed evidence keys of §28, never declared
edge properties, so their `expires_at` (an offset-bearing ISO string, already
refused when naive) is outside this section.

Tests: `tests/unit/test_temporal_value_types.py`,
`tests/unit/test_egress_value_normalisation.py`,
`tests/integration/test_temporal_sync_match.py`.

## ISO 8601 duration grammar (ceg-scoring-audit L1-duration, 2026-11-29)

A declared `duration` reaches `sync` as a string. The D1 grammar
(`_ISO_DURATION`, `engine/sync/row_contract.py`) let a fraction appear on every
component, so `P1.5Y2.5M` was admitted although ISO 8601 allows a decimal
fraction only on the lowest-order component present. EIE validates the same
property (Enrichment.Inference.Engine#427), and the two sides now share one
grammar and one verdict table.

| Flag | On (default) | Off |
|---|---|---|
| `iso8601_duration_strict_enabled` | A declared duration accepts exactly `P[nY][nM][nW][nD][T[nH][nM][nS]]`: at least one component; `T` followed by at least one time component; no sign; upper-case designators in that order, each at most once (`W` combines with the others, `P1W2D`); `.` as the only decimal mark, with digits on both sides; a fraction only on the last component present, so on at most one. Anything else is a row defect at ingress (`sync_row_type_validation_enabled`): `row 0 service_window: expected duration, got string (not an ISO-8601 duration)`, the batch is refused and nothing is written. Accepted forms are projected to `neo4j.time.Duration` as before (D1) | The legacy regex, which also admits several fractional components (`P1.5Y2.5M`) |

The verdict table shared with EIE (34 cases, 14 accepted) is pinned in
`tests/unit/test_iso8601_duration_grammar.py`. Every accepted form maps to the
driver's `Duration` (months, days, seconds, nanoseconds: weeks are 7 days,
fractional seconds become nanoseconds), which is Neo4j's own `Duration`
representation; `tests/integration/test_iso8601_duration_sync.py` stores each
through `handle_sync` and reads its value back. No stored value is converted.

## 32. Stage 2 follow-up — declared domain vocabulary (owner decisions 2026-11-11)

The engine borrows no pack's vocabulary as a default. Each behaviour below ships
`True` because it restores "the domain spec is the single source of truth" and
changes nothing for a pack that declares what it uses; every served pack
(freight-matching, mortgage-brokerage, plasticos) declares it. Set the env var to
`false` to restore the previous behaviour verbatim (C-21 rollback).

| Flag (env var) | Default | Behaviour on | Off (rollback) |
|---|---|---|---|
| `outcome_vocabulary_required_enabled` (`OUTCOME_VOCABULARY_REQUIRED_ENABLED`) | `true` | `FeedbackLoopSpec.outcome_node_label` defaults to `None`. `handle_outcomes`, sync `entity_type=outcome`, admin `score_feedback` / `generate_calibration_pairs` / `discover_weights`, the feedback loop (signal weights, propagation, pattern matching, drift), causal attribution and a `preference_attention` dimension without `metadata.outcome_node` read the domain's declared label; on a pack that declares none they raise before any Cypher — `OutcomeVocabularyUndeclaredError` (a `ValidationError`) from handlers, `OutcomeNodeLabelUndeclaredError` (a `ValueError`) from the engine modules — naming the domain and the operation. freight-matching and mortgage-brokerage declare `outcome_node_label: TransactionOutcome` (the label their graphs already hold), plasticos already declared it, so no graph migrates | An undeclared label resolves to the former default `TransactionOutcome` |
| `declared_structural_properties_required_enabled` (`DECLARED_STRUCTURAL_PROPERTIES_REQUIRED_ENABLED`) | `true` | No borrowed structural names. An `exclusion` gate declares `edgetype`, and `candidateprop` (the excluded node's property) when it names a `queryparam`; `geodecay` declares `candidateprop` (latitude) and `candidateprop_lon` (longitude), its query operands defaulting to those declared names; `communitymatch` / `preference_attention` declare `candidateprop` (the community property; communitymatch's `queryprop` defaults to it); `community_bridge` declares `candidateprop` or `metadata.community_properties`; GDS `louvain` declares `writeproperty` (so writer and readers use the same declared property, M8) and `geoproximity` declares `writeproperties` `lat_property` / `lon_property` / `id_property`. `engine.config.loader.admission_defects` withholds a pack that uses one undeclared with `undeclared structural property: <gate/scoring/GDS job> …` (`engine/config/structural_vocabulary.py`); the compilers raise `UndeclaredStructuralPropertyError` for callers that bypass admission. plasticos now also declares `candidateprop_lon` / `queryprop_lon: lon` on its two geodecay dimensions (the names it used), so its generated Cypher is byte-identical | The gate compiler, scoring assembler and GDS scheduler substitute `EXCLUDED_FROM`, `entity_id`, `community_id`, `communityId`, `lat`, `lon` |
| `preference_attention_declared_community_enabled` (`PREFERENCE_ATTENTION_DECLARED_COMMUNITY_ENABLED`) | `true` | `preference_attention` reads the outcome nodes' community from `metadata.outcome_community_property`, defaulting to the candidate's declared community property (item 7 / M5b). `ScoringDimensionSpec.metadata` (`ScoringDimensionMetadata`) makes the key reachable from pack YAML | The outcome side reads a hardcoded `community_id` |
| `preference_attention_metadata_required_enabled` (`PREFERENCE_ATTENTION_METADATA_REQUIRED_ENABLED`) | `true` | `engine.config.loader.admission_defects` withholds a pack whose `preference_attention` dimension declares no `metadata.success_value` with `undeclared scoring metadata: Dimension '<name>': preference_attention requires metadata.success_value …` (`engine/config/outcome_vocabulary.py`) — the scoring compiler's own refusal text, reported once (the scoring admission check does not repeat it). No served pack declares the dimension | The pack is admitted and the scoring compiler refuses the dimension at match time, as before |

The outcome *edge* (`feedbackloop.outcome_edge_type`, default `RESULTED_IN`) is
not part of this section: its split stays deferred with A09.

**Persona vocabulary (no flag).** `infer_buyer_persona` reads its personas, keywords,
precedence and confidences from `plugins.inference_rule_parameters.infer_buyer_persona`
(`personas: [{persona, keywords, confidence}]`, optional `unmatched: {persona, confidence}`);
the hardcoded keyword lists (which included `plant` / `facility`) are gone. Admission
withholds a pack that authorizes the rule without a valid declaration, or declares
parameters for a rule it does not authorize. No pack authorizes the rule, so no served
behaviour changes and there is no rollback flag.

### Validation

`tests/unit/test_outcome_vocabulary_required.py` (synthetic packs: orbital-logistics
declares `DockingResult`, cheese-aging declares nothing).
`tests/unit/test_domain_neutrality_acceptance.py` (structural properties: a declared and an
undeclared cheese-aging variant with an exclusion gate, geo and community scoring, Louvain and
geoproximity jobs; `preference_attention` outcome community property).
`tests/unit/test_scoring_dimension_metadata.py` (a `preference_attention` dimension declared in
orbital-logistics YAML keeps its metadata and compiles with it; without `success_value` it is withheld
by name; a misspelled or unread metadata key fails validation).

**Scoring dimension metadata (schema, no flag).** `ScoringDimensionSpec.metadata` is a typed
`ScoringDimensionMetadata` (`extra="forbid"`) declaring exactly the keys the scoring assembler reads:
`preference_attention` — `success_value`, `success_property`, `outcome_relation`, `outcome_node`,
`outcome_community_property`; `community_bridge` — `community_properties`. A key the dimension's
computation does not read is a validation error. Before, pydantic dropped `metadata:` from pack YAML,
so these keys were reachable only from code building the dimension directly. No served or fixture pack
declared `metadata:` on a scoring dimension, so no pack's output changes and there is no rollback flag;
code-built dimensions (a mapping assigned to `dim.metadata`) are read exactly as before.

### Rollback

Set `OUTCOME_VOCABULARY_REQUIRED_ENABLED=false`, `DECLARED_STRUCTURAL_PROPERTIES_REQUIRED_ENABLED=false`,
`PREFERENCE_ATTENTION_DECLARED_COMMUNITY_ENABLED=false` or
`PREFERENCE_ATTENTION_METADATA_REQUIRED_ENABLED=false` and restart.

### Community membership scoring (`communitymatch_membership_scoring_enabled`, default `False`) — SI-19 / SI-20

A community id (Louvain's `writeproperty`, or any declared community property) is a
label, not a coordinate: ids 7 and 8 are no closer than 7 and 1000. `communitymatch`
with `soft_match: true` nevertheless scored a non-member
`bias / (1 + |candidate.<prop> - $<prop>|)`, and an undeclared `bias` (and a declared
`0.0`, via `bias or 1.5`) became 1.5, which the score clamp cut to 1.0.

On:

- only membership equality scores: `soft_match` compiles exactly like the binary match
  (member → `bias`, non-member → 0.2, either side null → 0.5). Graduated credit would
  need a declared community-similarity relation, which no spec field expresses today;
- an undeclared `bias` is **1.0** — full credit for a member, which is what the clamp
  produced from 1.5 anyway, so with `score_clamp_enabled` on (default; it clamps each
  dimension to [0, 1] before weighting) a member's score in packs without a `bias` is
  unchanged.
  A declared `bias` (including `0.0`) is used as declared. 1.0 was chosen over an
  admission refusal because every pack that omits `bias` would otherwise be withheld
  for a value whose clamped effect is already 1.0.

Off: the legacy expression, byte for byte (`tests/unit/test_communitymatch_membership.py`;
live Neo4j: `tests/integration/test_community_membership.py`). Rollback: set the flag to
`false`.


## 33. Capability tenant binding (CAP-TENANT-01, W2)

### Capability tenant binding (`capability_tenant_binding_enabled`, default `True`)

Admin `revoke_capability` revoked any registered capability id, along with its
derived children, and `capability_audit` counted the whole registry. So any tenant
holding `admin:write` could revoke another tenant's capability. `admin` stays
reachable at production ingress by operator decision (2026-11-11,
Quantum-L9/Constellation.Gate#37), which made this a cross-tenant hole.

On:

- `revoke_capability` requires the caller to own the capability:
  `CapabilityValidator.is_owned_by` holds when the capability's own tenant, or the
  tenant of any ancestor in its registered derivation chain, is the caller. A
  delegator therefore keeps the right to revoke what it granted.
- A `"*"` (tenant-less) capability is owned by no tenant.
- A chain broken by an unregistered parent confers nothing beyond the links that
  remain.
- An unowned id is refused with the same `ValidationError` as an unknown one, before
  any mutation, so revoke is not an oracle for other tenants' ids.
- `capability_audit`, and the `audit` block of the revoke response, count only the
  caller's capabilities. A derivation counts when its parent or child is owned.

Off: the registry-wide legacy behaviour.

Tests: `tests/unit/test_capability_tenant_binding.py`. Production ingress behaviour
for `enrich` (refused by the SDK allowlist before dispatch) and `admin` (admitted,
then guarded by `admin:write`) is pinned in `tests/unit/test_node_app.py`.

## 36. Learned weights read the outcome handler's dimension scores (CEG-FEEDBACK-1)

### `signal_weight_dimension_scores_enabled` (default `True` since founder decision D1/D2 loop completion, 2026-12-31)

`SignalWeightCalculator._compute_dimension_weight` counted an outcome for a
dimension only when the outcome node carried `<dim>_score`. No engine writer
sets that property. The outcome handler (`_build_outcome_write`, both the
CREATE and the keyed MERGE form) stores `fingerprint.dimension_scores` under
`outcome_schema_unified` as one string property, the RU-005 codec's sorted-key
JSON (`encode_outcome_map`), because a Neo4j property cannot hold a map
(proved against the enterprise testcontainer in
`tests/integration/test_feedback_dimension_scores.py`). So with the feedback
loop on, every per-dimension count was 0 and every learned weight stayed at
`baseline_weight`; the CEG-462 suite passed only because it seeds
`geo_proximity_score` itself.

The stored representation is the established one (RU-005/RU-006, already read
by `discover_weights` and the score-feedback reader), so the reader moves to
it and the writer is unchanged. On: an outcome counts for a dimension when
`o.<dim>_score IS NOT NULL` **or** its stored `dimension_scores` text contains
the dimension's key. The key is `"<dim>": ` derived from the codec
(`dimension_scores_key`) and bound as `$dimension_key`, never interpolated;
dimension names pass `sanitize_label`, scores are finite numbers, so the key
occurs exactly when the dimension was recorded (a longer name ending in it is
preceded by a name character, not a quote). Semantics are unchanged: presence,
not "scored high" (`docs/contracts/feedback/convergence-loop.yaml`). Off: the
legacy `<dim>_score` predicate only, byte for byte as before.

Stored data: nothing is written, migrated or deleted, and no outcome-node
property changes. Outcomes written with `dimension_scores` before the flag is
turned on are counted once it is on (they become evidence for the next
recalculation). Outcomes carrying only `<dim>_score` keep counting.
Outcomes written while `outcome_schema_unified` was off carry neither and
stay uncounted. Turning the flag on moves no weight by itself: a
recalculation records `DimensionWeightChange` candidates and only
`learned_weight_auto_apply_enabled` (§34) applies one.

Tests: `tests/unit/test_signal_weight_dimension_scores.py`,
`tests/integration/test_feedback_dimension_scores.py`.

### `signal_weight_value_lift_enabled` (default `True` since founder decision D1/D2 loop completion, 2026-12-31)

Presence says a dimension was evaluated, not that it predicted success. Once
every outcome records every active dimension, the presence count above equals
the total for each of them, every lift is 1.0 and no weight is learned. On, the
learner reads the recorded **value**, not the presence.

For each dimension, over the bounded outcome window (the 500 newest outcomes
of the tenant, `dimension_scores` decoded with `decode_outcome_map`; admin
`score_feedback` reads its outcomes through the same function,
`read_recent_outcomes`):

| Term | Definition |
|---|---|
| Scored population | Outcomes with a finite numeric recorded score for the dimension. |
| Median | The median recorded score of the scored population. |
| Dimension group | Scored outcomes at or above the median; ties at the median are in the group. When more than half of the scores tie at the lowest value, the median is that value and "at or above" would be everyone, so the group is the scores strictly above the median (`evidence_group_rule: above_median`). |
| `dim_win_rate` | Share of `success` in the dimension group. |
| `base_win_rate` | Share of `success` in the scored population, not in all outcomes: an outcome with no score for the dimension can be in neither group, so counting it in the base would bias the lift. `partial` counts as not a win on both sides, as before. |
| Frequency ratio | Scored population over the window size. |

The lift, frequency factor, dampening, clamp to `[min_weight, max_weight]`,
confidence interval and the multiplier scale (baseline 1.0) are unchanged; both
definitions run the same arithmetic (`SignalWeightCalculator._lift_weight`).
Only `dimension_scores` is read: the legacy `<dim>_score` property is not a
recorded value here.

`OutcomeFeedback` (the computation behind `score_feedback`) qualifies each
candidate from the same records. A dimension without usable evidence is
**held**, whichever of the four reasons applies:

- **Minimums** (`minimums_not_met`). Fewer than `MIN_OUTCOMES` outcomes in the
  window, or an outcome class below the per-class minimum
  (`feedback_min_samples_per_class` under `feedback_per_class_minimum_enabled`).
  One outcome class only is this case.
- **No split** (`no_recorded_scores`, `uniform_scores`). No recorded score, or
  every recorded score equal.
- **Conflict** (`evidence_conflict`). The lift is above 1.0 and
  `discriminability` (success mean minus failure mean) is not positive, or below
  1.0 and it is not negative. `evidence_conflict` is `true` and
  `evidence_unqualified_weight` keeps what the lift alone would have given.

A held candidate has confidence 0 and its `new_weight` is the stored
`DimensionWeight.weight`, read in the statement that writes the record (under
auto-apply, after the lock); the baseline is recorded only when nothing is
stored for the dimension. Too little data is therefore never a proposal to
reset a learned weight to the baseline, and under auto-apply a held weight does
not move. The three no-signal statuses recorded the baseline before
2026-12-20; `evidence_status` tells a held row from a `value_lift` one.

Each `DimensionWeightChange` of a value-lift recalculation has `method`
`value_lift/<ci>/v1` and these properties, created with the record (an absent
value is an absent property):

| Property | Meaning |
|---|---|
| `evidence_status` | `value_lift`, `no_recorded_scores`, `minimums_not_met`, `uniform_scores` or `evidence_conflict` |
| `evidence_window_size` | Outcomes read |
| `evidence_sample_size` | Scored population |
| `evidence_success_count`, `evidence_failure_count` | `success` and `failure` in the scored population |
| `evidence_group_size`, `evidence_group_success_count` | Dimension group and its `success` count (`sample_size` is the group size) |
| `evidence_median`, `evidence_group_rule` | The median used and which side of it the group took |
| `evidence_discriminability` | From `OutcomeFeedback`; absent when its minimums are not met |
| `evidence_minimums_met` | Whether `OutcomeFeedback`'s minimums were met |
| `evidence_conflict` | Lift direction and discriminability disagree |
| `evidence_unqualified_weight` | On a conflict only: the weight the lift alone would have given |

Turning the flag on moves no weight by itself. A recalculation still records
unapplied `DimensionWeightChange` candidates. One is applied only by
`learned_weight_auto_apply_enabled` (§34, default off by the operator decision
of 2026-11-30) or by an approved admission through `apply_weight_proposal`
(§34 "Approved admission", `learned_weight_admission_enabled`, default on since
founder decision D2, 2026-12-31),
which admits only a candidate whose `evidence_status` is `value_lift`. Off: the
presence count above and the statements it sends, byte for byte; no evidence
property is written. The flag is independent of
`signal_weight_dimension_scores_enabled`, which only changes the presence
predicate.

Limits: the evidence is the 500 newest outcomes, not the tenant's history
(`outcome_count` / `win_count` on the record stay tenant totals). There is one
window read, `read_recent_outcomes` in `engine/feedback/signal_weights.py`:
admin `score_feedback` (`engine/handlers.py`) calls it with the bound domain's
database, so its reply is unchanged (same records, order, bound and decoding;
the bound travels as `$limit`). Under auto-apply a held row still sets the
stored `DimensionWeight`'s `confidence` to 0 and moves `updated_at`; only its
`weight` (and the legacy per-dimension copy) is kept.

Rollback: `SIGNAL_WEIGHT_VALUE_LIFT_ENABLED=false`. Recorded candidates stay;
none was applied by this flag.

Tests: `tests/unit/test_signal_weight_value_lift.py`,
`tests/integration/test_feedback_value_lift.py`.

### Scoring bounds and effective null strategies (CEG scoring audit L2, D3a / D5)

`NULL_STRATEGY_EFFECTIVE_ENABLED` (default `True`, decision D3a) makes
`null_strategy: inherit_prior` and `population_mean` take effect. Each
computation coalesces (or CASE-guards) its own property, so the legacy
`coalesce((<dimension>), candidate._prior_<dim>, default)` never saw a null and
both options were dead. On, the dimension compiles to
`CASE WHEN <source property> IS NULL THEN <fallback> ELSE coalesce((<dimension>),
<fallback>) END` with `<fallback>` = `coalesce(<prior | $_popmean_<dim>>,
defaultwhennull)`: a missing source property takes the declared fallback, a
present one keeps the computed value (including 0.0), and a computation that is
still null with its source present (geodecay with a null query operand) takes
the fallback as before. The guarded property is the one the computation reads
(geodecay: latitude and the longitude `geodecay_declared_longitude` selects).
Computations without one stored source property (`customcypher`,
`community_bridge`) keep the legacy wrapper. Rollback:
`NULL_STRATEGY_EFFECTIVE_ENABLED=false`.

Under `SCORE_CLAMP_ENABLED` (default `True`, decision D5) the composite `score`
is clamped to [0, 1] like each dimension, so a learned-weight penalty still
subtracts inside the range and floors at 0.0. Learned `DimensionWeight.weight`
values that are not finite numbers (`NaN`, `±Infinity`, non-numeric) are
ignored on read with a logged reason; the dimension scores with its request or
spec weight. `LEARNED_WEIGHT_FINITE_READ_ENABLED` (default `True`) gates this
filter; `false` restores the legacy reader.

Tests: `tests/unit/test_scoring_bounds_and_null_strategy.py`,
`tests/property/test_scoring_property.py`,
`tests/integration/test_scoring_bounds_real_graph.py`.

## 37. temporalproximity reads declared auxiliary signals (CEG-FEEDBACK-1)

### `temporalproximity_declared_signals_enabled` (default `True` since SC-001, 2026-11-26)

`ScoringAssembler._compile_temporalproximity` scored
`0.6 * recency + 0.25 * candidate.touch_count_30d / 30 + 0.15 * candidate.is_accelerating`,
naming two properties no committed pack declares. Declared-projection sync
drops undeclared properties, so those terms read null and a pack's recency
ranged over [0, 0.6] (a fresh candidate scores 0.6; verified in Neo4j).

On: a `temporalproximity` dimension declares its auxiliary signals in
`metadata` (`ScoringDimensionMetadata`):

| Key | Meaning | Default |
|---|---|---|
| `frequency_property` | candidate count property; contributes `min(max(value / frequency_scale, 0), 1)` | not declared: no term |
| `frequency_weight` | weight of that term, [0, 1] | 0.25 |
| `frequency_scale` | the count that scores 1.0, > 0 | 30.0 |
| `acceleration_property` | candidate flag; `true` or `1` scores 1.0, anything else 0.0 | not declared: no term |
| `acceleration_weight` | weight of that term, [0, 1] | 0.15 |

Recency takes the weight the declared signals leave, `1 - frequency_weight -
acceleration_weight`, so an undeclared signal contributes nothing and a
dimension declaring none is pure recency decay over [0, 1] (renormalised, not
capped). A candidate date in the future has a negative age; the declared path
floors the age at 0 days (decision D2, 2026-11-26), so a future date scores the
same recency as a fresh one and never more (`exp` of a positive exponent
exceeded 1.0). The legacy path is not floored. Every weight and the scale bind as query parameters
(`tp_recency_w_<dim>`, `tp_freq_w_<dim>`, `tp_freq_scale_<dim>`,
`tp_accel_w_<dim>`); property names pass `sanitize_label`. The compiler
refuses a weight or scale declared without its property and auxiliary weights
summing past 1.0; with `scoring_admission_check_enabled` that refusal withholds
the pack at admission. The keys are refused at validation on any other
computation ("metadata the compilers do not read is refused"), and a
misspelled key is refused everywhere (`extra="forbid"`). No engine default
names a domain property.

Effect on committed packs (`tests/fixtures/design_packs`): none declares the
legacy properties or the new keys, so under the flag each `temporalproximity`
dimension's value is its legacy value divided by 0.6 for a candidate dated today or earlier whose legacy auxiliary signals (`touch_count_30d`, `is_accelerating`) contribute nothing.
The ratio does not hold for a future date (declared recency floors its age at
0 and scores 1.0; legacy does not floor it) or where a legacy auxiliary value
adds to the legacy score (`is_accelerating=true`, dated today: legacy 0.75,
declared 1.0). The ranking order within the dimension is unchanged only among
candidates the ratio covers (dated today or earlier, no legacy auxiliary
value): candidates with different future dates, which the legacy path ranks
apart, tie at 1.0, and a stale auxiliary value can reverse an order (with
`maxvalue` 90, one day old with `touch_count_30d` 30 scores about 0.843 legacy
against 0.6 for a fresh candidate; declared, 0.989 against 1.0). For those
covered candidates the dimension's contribution to the weighted total grows. Off: the legacy text, byte for byte, and `metadata` on a
`temporalproximity` dimension is accepted but not read.

**Default `True` (SC-001, audit L5; operator instruction 2026-11-26 to fully
close the finding, superseding D2's deferral of activation).** The declared
path is what every pack now compiles: scoring reads no property a pack did not
declare, so a value an older writer left in `is_accelerating` /
`touch_count_30d` (a boolean, a string) no longer enters the score or the
compiled Cypher. On the committed packs (no auxiliary signal declared) each
`temporalproximity` value is its legacy value divided by 0.6 for
a candidate dated today or earlier whose legacy auxiliary signals (`touch_count_30d`, `is_accelerating`) contribute nothing, so a candidate dated today scores recency 1.0 instead of 0.6 and a
candidate `maxvalue` days old scores `exp(-1)` instead of `0.6 * exp(-1)`. Do
not use the ratio for a future date (declared recency floors its age at 0 and
scores 1.0; legacy does not) or for a candidate whose stale auxiliary values
the legacy path read. Only among the candidates the ratio covers is the order
within the dimension unchanged and the dimension's contribution to the
composite grown by the same factor: candidates with different future dates tie
at 1.0, and a stale auxiliary value can reverse an order. For covered
candidates in `plasticos` (recency weight 0.1) a
dated candidate's composite rises by up to 0.04 and dated candidates gain on
undated ones. `tests/integration/test_temporalproximity_rescale_fixtures.py`
records the legacy and declared recency per candidate and the composite
ranking under each.

**Rollback:** `TEMPORALPROXIMITY_DECLARED_SIGNALS_ENABLED=false` restores the
legacy compiler, its text byte for byte (no age floor; `metadata` accepted and
not read). It is kept only as this rollback.

Tests: `tests/unit/test_temporalproximity_declared_signals.py`,
`tests/integration/test_temporalproximity_default.py` (default settings,
`handle_sync` then `handle_match` on `plasticos`),
`tests/integration/test_temporalproximity_rescale_fixtures.py`.

## 35. Production pack root required (issue #400 A4/A5)

**Flag**: `DOMAINS_ROOT_REQUIRED_IN_PROD` (`domains_root_required_in_prod`), default `True` (hardening, C-21).

Before: outside receipt mode a production pack root that was missing listed zero
domains and the service reported healthy; an unset `DOMAINS_ROOT` silently used
the relative `./domains`, and the loader also read a second variable,
`DOMAIN_SPECS_PATH`.

On, under `L9_ENV=prod`: constructing `DomainPackLoader` (which `GraphLifecycle`
does at startup) raises `DomainSpecError` naming `DOMAINS_ROOT` when the root is

- **not explicitly configured** — `DOMAINS_ROOT` never reached Settings
  (environment, `.env` or constructor; `domains_root` absent from
  `settings.model_fields_set`) and the caller passed no root other than the
  Settings default. Boot passes `str(settings.domains_root)`, so an unset
  `DOMAINS_ROOT` always refuses;
- relative (a production root never depends on the working directory);
- missing, not a directory, or not readable (`os.access(R_OK | X_OK)`).

Off, and in every non-production environment: the former behaviour (a missing
root lists zero domains). Receipt mode (`DOMAIN_PACK_RECEIPTS_ENABLED`) keeps its
own absolute/present/no-symlink check on top of this one.

Independently of the flag (issue #400 A5): the loader's root is its argument,
then the legacy `DOMAIN_SPECS_PATH` alias (the precedence it had before #400,
kept for compatibility), then `Settings.domains_root`. A root supplied by the
alias counts as explicitly configured and must pass the same production checks;
a refusal names the variable that supplied it. Boot passes
`str(settings.domains_root)`, so the alias only reaches callers that construct
the loader with no argument. The chassis `YAMLDomainLoader` takes its root from
the argument or that alias and refuses to construct with neither; vertical
discovery reads YAML only from a root its caller names. `Settings.domains_root`'s `./domains` default is the one
pack-root literal under `engine/` and `chassis/`, enforced by
`tests/architecture/test_runtime_reads_no_repo_packs.py`.

Tests: `tests/unit/test_domains_root_required.py`.

## Receipt-mode revision parse reuse (CIC01-C2, `DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED`, default off)

**Flag**: `DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED` (`domain_pack_revision_parse_reuse_enabled`), default
`False`. Performance only: it restores no invariant, so it ships off (C-21). It does nothing outside
receipt mode (`DOMAIN_PACK_RECEIPTS_ENABLED`).

Before: in receipt mode every `load_domain`, `load_domain_revision`, `load_domain_async` and domain
listing parsed the revision's `spec.yaml` again. The parse is the bounded pure-Python YAML loader and
is about 95 % of a load. Measured on the PlasticOS design pack (27 KB), published into a temporary
store the way the receipt-mode tests publish it, on a shared host whose load varied between runs
(300 loads per run; each range is the medians of 8 to 10 runs, and On was 15 to 20 times faster than
Off in every round):

| Per load (median) | Off | On |
|---|---|---|
| Whole load | 40 to 82 ms (best 35 ms) | 2.6 to 3.8 ms (best 2.3 ms) |
| Read and verify pointer, bytes, sha256, receipt, approval binding | 0.6 to 0.9 ms | 0.4 to 0.6 ms |
| YAML parse | 38 to 84 ms | not run; 0.4 ms to copy the kept document |
| `DomainSpec` validation, identity and stage | 1.2 to 1.9 ms | 1.4 to 2.2 ms (includes the copy) |
| Complete admission | 1.1 to 1.7 ms | 0.9 to 1.3 ms |

One request loads the domain once (`match`, `sync`, `outcomes`, `health`), or twice for a
contract-form `match` (`contract_version`). With a stubbed graph driver the whole handler went from
44 to 112 ms to 3.4 to 6.9 ms (`match`) and from 90 to 179 ms to 6 to 13 ms (contract-form `match`).

On, the loader keeps, per tenant, the parsed YAML document of the last revision that passed every
check, together with the sha256 of the bytes it was parsed from.

- **Reused**: the YAML parse, and nothing else. It is a pure function of the bytes: it reads no
  setting, clock or registry. It is reused only when the bytes verified on this load have the kept
  sha256, for the same tenant.
- **Still done on every load**: read `current.json`, the revision's `spec.yaml` and `receipt.json`;
  hash the bytes and compare with the pointer; validate the receipt (tenant, version, digests,
  reviewer, reference, time) and bind it to the bytes; validate the document as a `DomainSpec`;
  check identity and stage; run complete admission; compare the pointer's version.
- **Never cached**: a validated `DomainSpec`, an admission verdict, or a refusal. Validation and
  complete admission read 40 different settings across the repository's 15 packs, and which ones
  depends on the pack, so a verdict cannot be keyed safely. They cost about 2.5 ms and run every
  time. A changed setting therefore decides the very next load.
- **After a refusal**: a load that is refused for any reason drops the tenant's kept document. A
  document is kept only after the whole load has succeeded, so a refused pack leaves nothing to
  reuse. There is still no fallback to `<root>/<tenant>/spec.yaml`.
- **Isolation**: each load validates and admits its own deep copy of the kept document and returns
  a new `DomainSpec`, as before. A caller that mutates a returned spec changes no later load.
- **Bound**: one document per tenant, at most `DOMAIN_CACHE_MAXSIZE` tenants, least recently used
  first out. It lives on the loader instance; `invalidate()` drops it.

The publisher, rollback and `tools/validate_domain.py` call the module functions and parse every time,
with the flag on or off.

Off: every load parses. The code path is the one that ran before the flag existed.

### Rollback

Unset `DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED` and restart. Nothing is stored outside the process.

Tests: `tests/unit/test_domain_pack_revision_parse_reuse.py`.

## 29. Gate-routed score and Gate key binding (SCORING-GATE-01)

### Gate signing key binding (`gate_signing_key_binding_enabled`, default `True`) — GATE-KEY-01

The SDK verifies an inbound `/v1/execute` signature against any key in
`L9_VERIFYING_KEYS_JSON`, and the chassis gate-only check compared claims the
signer chooses (`source_node`, `origin_kind`, `resolved_by_gate`). A peer whose
key CEG verifies could therefore claim Gate and hand a handler any tenant.

On: `L9_GATE_SIGNING_KEY_IDS` (comma-separated) names the key ids Gate signs
with, and a packet signed under any other id, or unsigned, is refused with 403
before the SDK runs it. In staging/prod (`L9_ENVIRONMENT` staging/prod, or
`L9_ENV=prod`) the list is required — startup fails without it — and an
`hmac-sha256` signature is refused, because every verifier of a shared HMAC key
can mint it. Gate must sign with `ed25519` there and CEG must hold only Gate's
public key under those ids. Elsewhere an unset list keeps the claim-only check
with a warning. Off: the claim-only check everywhere.

**Operator action:** set `L9_GATE_SIGNING_KEY_IDS` and move Gate to ed25519
before deploying this build to staging/prod. Tests: `tests/unit/test_node_app.py`
(GATE-KEY-01 section).

### Remote score (`remote_score_enabled`, default `False`)

`score` is registered (`handle_score_remote`) and advertised, but refused with
`FeatureNotEnabled` before any spec load or graph read while off. Production
stays off pending a separate operator approval. On, every one of these still
holds, each checked before the read:

- `evidence_identity_per_type_enabled` is on (otherwise `FeatureNotEnabled`: a
  ref-only rank is never served remotely, whatever the flag's default);
- the tenant passes the allowlist and is a legal database name;
- the request is `{entity_refs, top_n}` only (server-owned fields refused);
- the tenant spec grants `score:read` to the tenant by name. A wildcard, another
  tenant's grant, `match:read`, or no `capabilities` section is refused with
  `AuthorizationError`, independently of `CAPABILITY_AUTH_ENABLED`;
- the spec has approved `evidencerelevance` (`-reviewed`/`-production`) and at
  least one `targetedge` evidence type, otherwise the result is `blocked`.

The binding (`GraphEvidenceBinding`, type-bounded by the spec's declared types)
is built from the admitted spec and the injected driver; the local
`handle_score` and the `graph_evidence_priority_v1` algorithm are unchanged.
Activation also needs `score` in `L9_ALLOWED_ACTIONS`, a Gate that owns `score`
(Gate refuses a registration advertising an action it does not own), a Gate
consumer key policy naming `score` and the tenant, GATE-KEY-01 in force, and
Neo4j Enterprise 5.7+ for the evidence it reads. Tests:
`tests/unit/test_handle_score.py` (SCORING-GATE-01 section).

### Rollback

`REMOTE_SCORE_ENABLED=false` refuses every remote score immediately.
`GATE_SIGNING_KEY_BINDING_ENABLED=false` restores the claim-only ingress check
(not recommended: it reopens tenant injection by any verified peer).

---

## Querying Feature Status

Use the `feature_status` admin subaction to get current state of all gates:

```json
{
  "subaction": "feature_status"
}
```

Returns all feature flags with their current boolean/integer values.

---

## 20. Domain-neutral Cypher: Traversal Gate and Childsync (Stage 2)

**State**: Active (hardening)
**Flags**: `TRAVERSAL_GATE_EXISTS_SUBQUERY=True`, `CHILDSYNC_FOREACH_PROJECTION=True` (default on)

The CEG Stage 4 real-Neo4j proof ran two unrelated synthetic domain packs
through `handle_sync` and `handle_match` against `neo4j:5.18-enterprise` and
found three spec-driven paths that could not execute at all:

| Path | Emitted on baseline `7925c790` | Neo4j 5 response |
|---|---|---|
| `type: traversal` gate | `exists((candidate)-[:E]->(t:Label {prop: $param}))` | `PatternExpressions are not allowed to introduce new variables: 't'` |
| `childsync` endpoint | `SET n += row` with the child list still in `row` | `Property values can only be of primitive types or arrays thereof` |
| `childsync` with `edgedirection: childtoparent` | `MERGE (n)-[:T]<-(c)` | `Invalid input '<'` |

The traversal gate is the only spec-level way to constrain candidates by a
related taxonomy node's property, so without it a query field such as
`route_code` cannot constrain a match.

`traversal_gate_exists_subquery` (on): the gate compiles to
`EXISTS { MATCH (candidate)-[:E]->(t:Label) WHERE t.prop = $param }` — the form
the exclusion gate already uses — and its null handling checks the query
parameter only, because `candidateprop` on this gate type names the target
node's property, not the candidate's. Off: the legacy predicate and the legacy
`candidate.<prop>` null wrap.

`childsync_foreach_projection` (on): the parent `SET` becomes
`SET n += row{.*, <childfield>: null, …}`, children are created inside
`FOREACH (child_row IN coalesce(row.<field>, []) | …)`, `childtoparent` emits
`(n)<-[:T]-(c)`, and an undeclared direction raises. Off: the legacy
`UNWIND`-based path.

Both ship on because the legacy output cannot execute on any supported Neo4j;
the flags exist for C-21 staging and rollback, not because the legacy path is
a working alternative. Endpoints without `childsync` keep the exact previous
`SET n += row` regardless of the flag.

Two further hidden vertical assumptions surfaced by the same proof:

`gate_explicit_nullbehavior` (on): C-14 says every gate declares its null
behavior and the compiler honours it, but `GateSpec.nullbehavior` defaults to
`pass`, so an explicit `nullbehavior: pass` was indistinguishable from
"undeclared" and was overridden by the per-type default (`fail` for boolean,
freshness and traversal gates). Pydantic records which fields a spec actually
set; a declared value now wins, an undeclared one keeps the type default. This
changes ranking for packs that declared `pass` on a boolean gate and relied on
the override — PlasticOS `food_grade_check` is one. Off: the legacy override.

`spec_declared_candidate_id` (on): `handle_match` read a hardcoded `entity_id`
off every candidate for Pareto-front ids and causal explanations, a PlasticOS
convention. The id property is now the one the domain declares — the sync
endpoint's `idproperty` for the candidate label (the key the engine MERGEs on),
else the node's first `required` property — with `entity_id` as the final
fallback so existing packs are unaffected. Off: `entity_id` only.

Honouring a declared `pass` admitted PlasticOS candidates that the override had
hidden, and they exposed a third defect under the existing `score_clamp_enabled`
flag: the `[0, 1]` clamp passed a null dimension through untouched, so a
candidate missing a scored property (`point.distance` on a null `lat`, a
freshness date never synced) produced a null weighted `score` that
`handle_match` crashed ranking. Null is outside `[0, 1]`; the clamp now maps it
to `0.0`, which is the `NullStrategy.ZERO` contract the dimension strategies
already assume. The handler also ranks a null score as `0.0` when the clamp is
off. No new flag: this is the clamp doing what its flag already promises.

### Validation

Stage 4 harness (two synthetic domains, 27 proofs): 23/27 on baseline, 27/27
with both flags on. Unit coverage: `tests/unit/test_gates_all_types.py`
(`test_compile_traversal_gate*`) and `tests/unit/test_sync.py`
(`test_child_entity_sync*`) assert both the new and the flag-off shapes.

### Rollback

Set either flag to `false`. The legacy Cypher is emitted again verbatim.

---

## 21. Gate Declared Bounds (CEG-009b)

**State**: Active (hardening)
**Flag**: `GATE_DECLARED_BOUNDS_ENABLED=True` (default on)

`GateSpec` declares `queryparam_min` / `queryparam_max` (a range gate whose
candidate property must fall inside a query window) and `candidateprop_start`
/ `candidateprop_end` (a temporalrange gate whose candidate window must overlap
the query window). `GateCompiler` ignored all four, so:

| Gate as written | Emitted before | Emitted now |
|---|---|---|
| `range` with `queryparam_min: a`, `queryparam_max: b` | `candidate.min_<prop> <= $value AND $value <= candidate.max_<prop>` | `candidate.<prop> >= $a AND candidate.<prop> <= $b` |
| `temporalrange` with `candidateprop_start: s`, `candidateprop_end: e` | `candidate.timestamp >= $start AND candidate.timestamp <= $end` | `candidate.s <= $end AND candidate.e >= $start` |

`$value` is a parameter nothing supplies and `candidate.timestamp` a property
no such candidate carries, so neither legacy fragment ever matched what the
spec author wrote. `freight-matching`'s `availability_window` was the live case:
it compared `candidate.timestamp` and therefore rejected every candidate (since
RU-046 it is a `threshold` gate, `availabledate <= $pickupdate`).

Off: the legacy fragments, for C-21 rollback only. The surrounding CEG-009b
change — a scalar `queryparam` (`85.0`, `true`) is bound as a generated
parameter (`$gate_<name>_value`, exposed on `GateCompiler.last_query_params`)
instead of being emitted as a parameter *name* — has no flag: the previous
output (`$85.0`, `$True`) could not execute, so there is no legacy behaviour
to return to.

### Validation

`tests/unit/test_gates_all_types.py` (`TestLiteralOperands`,
`TestDeclaredBounds`) assert both shapes and the flag-off fragments.

### Rollback

Set the flag to `false`. The placeholder fragments are emitted again verbatim.

### Null operands from the predicate (RU-042 / CEG-COR-020, CEG-COR-021)

`GATE_NULL_OPERANDS_FROM_PREDICATE` (default `True`): each gate handler reports
the operands its predicate tests and `NullHandler.wrap_operands` applies the
declared policy to exactly those — `pass`: a NULL operand imposes no
constraint on its side; `fail`: any NULL tested operand rejects. Before, the
wrap always used `candidate.<candidateprop>` and `$<queryparam>`:

| Gate | Before | Now |
|---|---|---|
| `range` `fail`, candidate bounds | NULL `min_`/`max_` bound passed | NULL bound rejects (`candidate.min_x IS NOT NULL AND …`) |
| `range` with `candidateprop` and derived bounds | null-checked `candidate.<prop>`, which it never reads | only the bounds and `$<queryparam>` |
| `range` query window | a NULL `$min`/`$max` rejected under `pass` | each NULL bound is unconstrained on its side |
| `temporalrange` window forms | no null handling | per-side handling of both candidate props and both params |
| `temporalrange` with derived names | null-checked undeclared `$<queryparam>` | `$<queryparam>_start` / `_end` |
| `exclusion` with `candidateprop` | null-checked `candidate.<candidateprop>` (a target-node property) | `$<queryparam>` only |

Compiled fragments of `plasticos` and `mortgage-brokerage` are byte-identical
(they declare `pass` with explicit bounds); of the shipped packs only
temporalrange window gates change (dormant `legal-discovery`
`temporal_relevance`; `freight-matching` `availability_window` until RU-046
re-expressed it as a threshold gate). Rollback:
`GATE_NULL_OPERANDS_FROM_PREDICATE=false`.

### Composite subgate scoping (RU-043 / CEG-COR-022)

`COMPOSITE_SUBGATE_SCOPING` (default `True`): `compile_all_gates` and
`compile_relaxed` skip, at top level, every gate referenced as a subgate by a
composite applicable to the direction, so `logic: OR` over `ga`, `gb` compiles
to `((ga) OR (gb))` instead of `(ga) AND (gb) AND ((ga) OR (gb))`. A subgate
whose `matchdirections` exclude the direction being compiled is refused (it was
silently compiled inside the composite). Cycle and missing-subgate refusal
(CEG-009c) are unchanged; specs without composites compile byte-identically
(no shipped pack declares one). Rollback: `COMPOSITE_SUBGATE_SCOPING=false`.

### Freshness max-age validation (RU-052 / CEG-COR-079)

`FRESHNESS_MAXAGEDAYS_VALIDATED` (default `True`): a freshness gate without
`maxagedays` still compiles as 1 day; `maxagedays: 0` (formerly coerced to 1)
and negative values (formerly a cutoff in the future) raise at compile, so
admission withholds the pack naming the gate. No shipped pack is affected
(the template declares 90). Rollback: `FRESHNESS_MAXAGEDAYS_VALIDATED=false`.

---

## Correctness remediation — lane D (plan 0d84ec8)

Safety fixes from the correctness remediation plan, lane D (compliance, PII,
prohibited factors, causal, safe_eval). Each ships on and each flag restores the
previous behaviour when set to `false`.

### Prohibited Factor Full Coverage (RU-061 / CEG-COR-008)

**Flag**: `PROHIBITED_FACTOR_FULL_COVERAGE=True` (default on)

On: `ProhibitedFactorValidator` compares, casefolded, every gate property field
(`candidateprop`, `candidateprop_min/_max/_start/_end`, str `queryparam`,
`queryparam_min/_max/_start/_end`), every scoring dimension `candidateprop` /
`queryprop` (`ComplianceEngine.validate_scoring`, called by `handle_match` next to
`validate_gates`) and every key at any depth of a sync row
(`validate_sync_row`, nested dicts and lists of dicts). Off: the legacy check of
gate `candidateprop` / `queryparam` and top-level sync keys, exact-case.
Contract: `docs/contracts/PROHIBITED_FACTORS.md`.

Rollback: set the flag to `false` while a spec is corrected.

### PII Redaction Recursive (RU-062 / CEG-COR-009)

**Flag**: `PII_REDACTION_RECURSIVE=True` (default on)

`engine/compliance/pii.py` `PIIHandler.detect_pii` descended only into dicts, so the
match response's `candidates` list was opaque and `ComplianceEngine.redact_response`
returned candidate PII unchanged; `redact()` / `mask_fields()` shallow-copied and then
edited nested caller dicts in place. On: detection descends into dicts and
lists/tuples at any depth with index-aware paths (`candidates[0].candidate.contact_email`;
dict-only payloads keep their dotted paths), and redaction/masking copy every container
on the edited path, so the input is never mutated. `redact_response` reaches
`candidates` only for a domain whose `compliance.pii.enabled` is `true`; a domain that
opts out (`enabled: false`, or no `pii` section — `PIISpec.enabled` defaults to `false`)
keeps the pre-RU-062 reach: dict paths only, candidate fields untouched.
`check_sync_request` records the detected field paths (never values) in the access audit
entry. Off: the legacy dict-only traversal.

Rollback: set the flag to `false`.

### Compliance Audit Soft Sink (RU-065 / CEG-COR-052, CEG-COR-053)

**Flag**: `COMPLIANCE_AUDIT_SOFT_SINK=True` (default on)

The PostgreSQL audit pool (`POSTGRES_DSN`, §7) is a soft dependency, but without it
`AuditLogger` retained every entry forever, and with it every flush failed (the
`metadata` dict was bound to the JSONB column) and `handle_match` / `handle_sync`
re-raised the failure after their Neo4j work had succeeded. On:

- `ComplianceEngine` builds its `AuditLogger` with `buffer_size=COMPLIANCE_BUFFER_MAX`
  (default 100; a value < 1 is refused at Settings load and by `AuditLogger`, since 0
  would drop every entry meant for persistence). Metadata is bound as the JSON text of
  the entry's Pydantic JSON form (datetimes, UUIDs and decimals become strings, NaN
  becomes `null`), and the rows are built inside the protected block, so a batch that
  fails to serialize or persist is re-buffered rather than lost. `_emit`, `emit_async` and the re-buffer after a failed
  `flush_to_store` keep the newest `buffer_size` entries; dropped entries are counted
  (`AuditLogger.dropped_count`) and logged at WARNING once per `buffer_size` drops.
  Every entry is still emitted to the `l9.audit` logger when it is created.
- `flush_to_store` binds `metadata` as `json.dumps(...)` text.
- `handle_match` / `handle_sync` call `ComplianceEngine.flush_audit_for_request()`,
  which logs a failure and returns 0; the entries stay buffered for the boot periodic
  flush loop (`engine/boot.py` `_compliance_flush_loop`), which is unchanged.

Off: unbounded retention, dict-bound metadata, and request-path propagation.

Rollback: set the flag to `false`.

### Prohibited Factor Violation Audit (RU-063 / CEG-COR-050)

**Flag**: `PROHIBITED_FACTOR_VIOLATION_AUDIT=True` (default on)

`ProhibitedFactorsSpec.auditonviolation` was read nowhere. On: when the domain's
`prohibitedfactors.auditonviolation` is true, `ComplianceEngine.validate_gates`,
`validate_scoring` and `check_sync_request` (endpoint and rows) catch the violation,
emit one entry through `AuditLogger.log_violation` (severity `critical`,
`outcome: denied`, regimes as `compliance_tags`, the subject and field name — never a
value) and re-raise the same error. `handle_match` passes the tenant as the actor. Off:
no entry. The `enforcement` mode value is still not interpreted (DEC-23 pending).

Rollback: set the flag to `false`.

### PII Declared Fields Enforced (RU-064 / CEG-COR-051)

**Flag**: `PII_DECLARED_FIELDS_ENFORCED=True` (default on; takes effect while
`PII_REDACTION_RECURSIVE` is also on)

`ComplianceEngine` probed `compliance.pii.additional_fields`, which `PIISpec` does not
have, so declared fields no built-in hint matched survived raw (healthcare-referral
`name`, `patientid`; legal-discovery `clientname`), `handling: hash` became deletion, and
`PIISpec.enabled` was ignored. On, when `compliance.pii` is present and `enabled: true`:
`PIISpec.fields` + `candidatefields` are PII by exact, case-insensitive key at any depth
in addition to built-in inference, and `redact_response` transforms every detected field
per `PIISpec.handling`:

| `handling` | Response value |
|---|---|
| `hash` | `PIIHandler.hash_value` SHA-256 hex digest of the value's string form |
| `redact` | `[REDACTED]` (`engine.compliance.pii.REDACTION_MARKER`) |
| `encrypt`, `tokenize`, other | fail closed to `[REDACTED]`, with a WARNING naming the mode and field paths (decision DEC-22 (a); no key sourcing or token store exists) |

`compliance.pii.enabled: false` (or no `pii` section): built-in inference with key
deletion over dict paths only (never into `candidates`), as `pii_redaction_recursive`
documents for opted-out domains. Ingest-time hashing of stored PII is out of scope. Off: built-in
inference with key deletion for every domain.

Rollback: set the flag to `false`.

### GDPR Erasure correctness (RU-066 / CEG-COR-054) — no new flag

Still gated by `GDPR_ERASURE_ENABLED=False` / `GDPR_DRY_RUN=True` (§2). With erasure
enabled, `erase_subject` now uses the domain's `compliance.gdpr_subject_id_field`
(sanitized; default `data_subject_id`) for both the dry-run count and the deletion, calls
`gdpr_erase_subject($1, $2)` with `performed_by` = tenant on the PacketStore pool
(`PacketStore.get_pool()`, only while `PACKET_STORE_ENABLED`; otherwise the summary
reports `packets_deleted: null`, `packets_erasable: false`), stores an integer count, and
records the `PII_ERASURE` CRITICAL entry in the domain's `ComplianceEngine` audit trail
before any deletion. **Release gate:** do not enable live erasure in any environment
before the admin tenant-binding fix (RU-003, CEG-COR-003) is deployed with it — until
then `domain_id` is caller-supplied.

**Tenant-scoped packet erasure (RU-066 follow-up, PR #352 review).** The packet step
erases only the requesting organization's packets: `gdpr_erase_subject(subject_id,
performed_by, tenant)` deletes where `org_id = tenant`, whichever actor stored the packet,
and logs what that delete returns, in one statement. The actor is not the key: an
organization's packets carry whichever actor called for it, and another organization's actor
may have this one's name. The policies `erasure_select` and `erasure_delete` show these rows to
`l9_product` while the function runs, and nowhere else. A packet without an organization stays.
`PIIHandler.erase_subject` runs it in one transaction
after `set_config('app.current_tenant', tenant, true)` (while
`PACKET_STORE_RLS_TENANT_SESSION_ENABLED`, as `PacketStore` does since RU-079). Before,
the two-argument function filtered on the subject id only, so on an owner/admin DSN a
subject id reused by another tenant deleted that tenant's packets too, and on the
RLS-enforced `l9_product` DSN the unset `app.current_tenant` hid every row and the call
reported 0. `packet_store.sql` drops the two-argument function, so re-apply it
(§7) together with this release; a packet erasure without a tenant raises `ValueError`
in Python and an exception in SQL. No new flag: the SQL and Python contracts change
together (an off path would call the dropped function), and live erasure stays behind
`GDPR_ERASURE_ENABLED=False` / `GDPR_DRY_RUN=True`.

**Durable pre-delete audit and packet dry-run scope (RU-066 follow-up, plan T13).** The
`PII_ERASURE` entry is flushed with `ComplianceEngine.flush_audit_before_erasure()`, which
is strict: `COMPLIANCE_AUDIT_SOFT_SINK` (RU-065, a request continues past a failed flush)
does not apply to it. With no `POSTGRES_DSN` audit pool, or when the flush raises, the
admin call fails with `ExecutionError` and **nothing** is deleted (the entry stays
buffered for the periodic flush). Before, the soft request-path flush logged the failure
and the packet and graph deletes ran with no durable audit entry. Operator consequence:
live erasure now requires `POSTGRES_DSN` (the audit pool) in addition to
`PACKET_STORE_DSN`. The dry run also reports `would_affect.packets`: the requesting
tenant's PacketStore rows for the subject id (`org_id = tenant`, whichever actor stored
them; `gdpr_count_subject` reads what `gdpr_erase_subject` would delete, also as
`l9_product`), `null` while `PACKET_STORE_ENABLED` is off (not erasable), `-1` when the count
fails. No new flag: both changes sit on the same off-by-default path
(`GDPR_ERASURE_ENABLED=False`) and restore the "audited before deleted" invariant §2
already states. Verified by `tests/unit/test_wave6_dormant_features.py`
(`test_erase_subject_failed_audit_flush_blocks_every_delete`,
`test_erase_subject_without_audit_sink_blocks_every_delete`) and the two-tenant
PostgreSQL scenarios in `tests/integration/test_packet_store_pg.py`.

### Causal Attribution Unique Touchpoints (RU-067 / CEG-COR-055)

**Flag**: `CAUSAL_ATTRIBUTION_UNIQUE_TOUCHPOINTS=True` (default on)

`AttributionCalculator` received one row per causal PATH (`ORDER BY distance ASC`) and
weighted rows, so a touchpoint reached by several paths split mass or had its credit
overwritten (diamond: linear summed to 0.6, first_touch to 0). On: rows are collapsed to
unique touchpoint ids keeping the first (minimum-distance) occurrence before weighting,
and that row's link ages feed temporal decay; `total_touchpoints` counts unique ids.
Model ordering semantics are unchanged (DEC-27 pending). Off: per-row weighting.

Rollback: set the flag to `false`.

### Causal Attribution Time Ordered (SI-27)

**Flag**: `CAUSAL_ATTRIBUTION_TIME_ORDERED=False` (default off)
**Declaration**: `CausalEdgeSpec.source_timestamp_property` (optional; domain-spec schema 1.2.0)

`AttributionCalculator` ordered touchpoints by the trace query's `ORDER BY distance ASC`,
so `first_touch` credited the touchpoint nearest the outcome in the graph and `last_touch`
the farthest — graph distance, not time. RU-067 only removed duplicate rows.

On, for the order-dependent models (`first_touch`, `last_touch`, `position_based`):

- the trace returns `touchpoint_ts`, a CASE over the causal-edge source labels that
  declare `source_timestamp_property` (labels and property sanitized, C-9); the engine
  names no timestamp property of its own;
- touchpoints are ordered oldest first by that value (Neo4j `DateTime` / `Date` or ISO-8601
  as instants, a naive value read as UTC; numbers as declared; equal values by touchpoint
  id). A touchpoint whose label declares no property, whose value is NULL, or whose value
  is not a timestamp is **excluded and counted**, never placed by distance;
- the response adds `ordering: "event_timestamp"` and `untimestamped_touchpoints`
  (`total_touchpoints` counts the ordered ones; temporal decay, when enabled, runs over them);
- refused with `TouchpointTimestampConflictError` (a `ValueError`): two causal edges
  declaring different properties for one source label, or a mix of temporal and numeric
  timestamps in one trace.

`linear` does not depend on order and is unchanged (no timestamp column, nothing
excluded). Off: the legacy Cypher and weights, byte for byte, whether or not the property
is declared (`tests/unit/test_attribution_time_order.py`; live Neo4j:
`tests/integration/test_causal_attribution_time_order.py`).

Rollback: set the flag to `false`. The declaration is optional, so packs that omit it
validate unchanged.

### Causal Edge Declared Identity (RU-068 / CEG-COR-057, PO-04)

**Flag**: `CAUSAL_EDGE_DECLARED_IDENTITY=True` (default on)

`CausalCompiler.compile_causal_edge_create` matched both ends by `entity_id` (an outcome
node carries only `outcome_id`, so the edge never matched), emitted
`AND $confidence >= <literal>` with no `WHERE` when `temporal_validation` was false, and
MERGEd on `{confidence, mechanism, created_at: datetime()}` so every repeat created a
parallel edge. On:

- identity per label from `engine/causal/identity.py`: `outcome_id` for
  `feedbackloop.outcome_node_label`, else the sync endpoint `idproperty`, else the node's
  first required property, else `entity_id` (same rule as `handle_match`, honouring
  `SPEC_DECLARED_CANDIDATE_ID`); `handle_outcomes` passes the candidate's id property
  explicitly;
- one `WHERE` (only when non-empty) joining `source.created_at < target.created_at` and
  `$confidence >= $confidence_threshold` (bound by `handle_outcomes`);
- `MERGE (source)-[r:TYPE]->(target)` with `ON CREATE SET` created_at / confidence /
  mechanism and `ON MATCH SET` confidence / mechanism;
- `AttributionCalculator` (PO-04) returns `CASE WHEN touchpoint:<Label> THEN
  coalesce(touchpoint.<declared id>, touchpoint.entity_id) … ELSE touchpoint.entity_id END`
  over the causal-edge source labels instead of `touchpoint.entity_id`.

Off: the legacy Cypher, kept for rollback although it cannot match outcome nodes.

Rollback: set the flag to `false`.

### Causal Validator Batch Edge Type (RU-069 / CEG-COR-058)

**Flag**: `CAUSAL_VALIDATOR_BATCH_EDGE_TYPE=True` (default on)

With a `CausalSubgraphSpec` (the production type), `CausalEdgeRuntimeValidator` found
the edge spec via `record["edge_type"]`; `handle_sync` records carry no such key, so a
declared `temporal_validation: true` was never enforced on sync batches. On:
`validate_batch` passes its `edge_type` to `_validate_record`, and enforcement is
`CausalSpec.enforce_temporal_precedence` when present, else the matching
`CausalEdgeSpec.temporal_validation`. Tenants syncing inverted timestamps now see
`rejected_count` / `all_rejected`. Off: the record-key lookup.

Rollback: set the flag to `false`.

### safe_eval Rejects Keyword Arguments (RU-076 / CEG-COR-125)

**Flag**: `SAFE_EVAL_REJECT_KEYWORDS=True` (default on)

`engine/utils/safe_eval.py` evaluated only positional arguments of a whitelisted call,
so `round(2.567, ndigits=2)` returned `3`. On: any `ast.Call` with keywords raises
`ValueError("keyword arguments not allowed")`. No shipped expression uses keywords.
The companion resource bounds (RU-070: `_MAX_INT_BITS`, `_MAX_ROUND_NDIGITS`, overflow
as `ValueError`) are guard-only and carry no flag. Off: keywords silently dropped.

Rollback: set the flag to `false`.

### Causal Serializer Variable Depth (RU-074 / CEG-COR-121)

**Flag**: `CAUSAL_SERIALIZER_VARIABLE_DEPTH=True` (default on)

`CausalSubgraphSerializer.serialize_neighborhood` matched `(start)-[r:T]->(neighbor)`, a
single hop, so `match_explanation.depth_reached` never exceeded 1. On: the pattern is
`[:T1|T2*1..N]` (`[*1..N]` without declared causal edges) where N is `max_depth` as an
integer clamped to `[1, causal.chain_depth_limit]` and interpolated as a literal — Cypher
does not accept a parameter as a variable-length bound; `$max_depth` carries N and
`LIMIT $max_nodes` still bounds the result. `handle_match` keeps its depth policy
(`min(chain_depth_limit, 2)`). Off: the one-hop pattern.

Rollback: set the flag to `false`.

### Counterfactual Dedupe and Spec Label (RU-075 / CEG-COR-122)

**Flag**: `COUNTERFACTUAL_DEDUPE_AND_SPEC_LABEL=True` (default on)

`CounterfactualGenerator._diff_fingerprints` appended
`(change_weight, <dim>_weight_increase)` once per qualifying positive outcome, so
duplicates consumed `max_scenarios_per_outcome` slots, and both fingerprint queries
hardcoded `:TransactionOutcome`. On: a seen-set on `(intervention_type, key_difference)`
suppresses duplicates, and `handle_outcomes` passes
`sanitize_label(feedbackloop.outcome_node_label)` (default `TransactionOutcome`) as the
queried label. Off: duplicates and the literal label.

Rollback: set the flag to `false`.

### Counterfactual Support Semantics (SI-26)

**Flag**: `COUNTERFACTUAL_SUPPORT_SEMANTICS_ENABLED=True` (default on since 2026-11-24, operator decision F08)

`CounterfactualGenerator` set `confidence = count / total_positives` — the share of the
compared positive outcomes that carry a factor — and stored
`counterfactual_outcome: "success"`, as if the intervention had been run and had
worked. Nothing is intervened on: the number is a co-occurrence frequency within the
comparison pool, not a causal effect estimate. On, each scenario (and its
`CounterfactualScenario` node) carries:

| Field | Meaning |
|---|---|
| `support` | `support_count / compared_positives`, rounded to 4 places |
| `support_count`, `compared_positives` | the counts behind it |
| `support_basis` | `share_of_compared_positive_outcomes` |
| `claim` | `co_occurrence` — association only, never a causal claim |
| `counterfactual_outcome` | `untested` |

and no `confidence`. For `change_weight` the support counts the positives whose weight
for the dimension exceeds 1.5× the actual one (the legacy value counted positives with
the dimension active, whatever its weight). `counterfactual.min_confidence` is applied
as the minimum support; `max_scenarios_per_outcome` is unchanged. Off: the legacy
fields and Cypher (`tests/unit/test_counterfactual_support.py`).

Scenarios already stored keep the fields they were written with; an outcome whose
scenarios were generated is not regenerated (the `counterfactual_generated_at` claim).

Rollback: set the flag to `false`.
## 24. Correctness remediation lane F (plan 0d84ec8)

Hardening fixes from the CEG correctness remediation plan. Each restores an
invariant the code already claimed, so each ships `True`; set the env var to
`false` to restore the previous behaviour verbatim.

| Flag (env var) | Default | Unit | On | Off |
| `neo4j_circuit_release_cancelled_probes` (`NEO4J_CIRCUIT_RELEASE_CANCELLED_PROBES`) | `true` | RU-094 / CEG-COR-035 | A HALF_OPEN probe that ends in `asyncio.CancelledError` returns its probe slot (only within the HALF_OPEN cycle it was taken in) and records neither success nor failure | The slot leaks; `half_open_max_calls` cancelled probes leave the breaker rejecting every call until process restart |
| `neo4j_circuit_ignore_client_errors` (`NEO4J_CIRCUIT_IGNORE_CLIENT_ERRORS`) | `true` | RU-093 / CEG-COR-034 | `neo4j.exceptions.ClientError` and subclasses are a neutral breaker outcome: re-raised unchanged (absent-database translation still applies), not counted, streak not reset, HALF_OPEN probe slot returned; counted in `BreakerMetrics.total_neutral_errors`. ServiceUnavailable, SessionExpired, TransientError, DatabaseError, OSError and everything else still count. Exception: the credential classes `AuthError` (incl. `TokenExpired`) and `Forbidden` are `ClientError` subclasses but still count as failures, so bad or expired credentials open the breaker (owner decision 2026-10-29) | Every exception counts; five consecutive client errors from one tenant open the breaker for all tenants |
| `neo4j_provision_inside_breaker` (`NEO4J_PROVISION_INSIDE_BREAKER`) | `true` | RU-095 / CEG-COR-170 | The coroutine admitted by the breaker provisions on first use and then runs the query/write, so an OPEN breaker raises `CircuitOpenError` with no `system` call; provisioning semantics (once per database per process, shielded shared task, failed CREATE retried later) unchanged; a malformed database name is still refused before admission as a `ValueError` | Every call for a not-yet-ensured database awaits a `CREATE DATABASE` on `system` (up to the 60 s acquisition timeout) before the breaker can reject it |
| `gds_dag_job_identity_by_name` (`GDS_DAG_JOB_IDENTITY_BY_NAME`) | `true` | RU-096 / CEG-COR-036 | `GDSScheduler._build_execution_dag` keys nodes by `job.name` in declaration order; a `depends_on` entry (an algorithm name, per the schema) depends on every job with that algorithm; unknown dependencies are ignored with a warning and cycle members land in a final fallback wave as before. Every declared cron job is registered with APScheduler, and the registration log reports the number actually registered. Job-name uniqueness is not enforced (DEC-42, pending decision) | The DAG is keyed by algorithm: of two `louvain` jobs only the last declared is scheduled |
| `gds_temporal_recency_decay_existing` (`GDS_TEMPORAL_RECENCY_DECAY_EXISTING`) | `true` | RU-097 / CEG-COR-037 | Three statements per run: create aggregates per (src, dst) — `max(t.<timestamp_property>)` is `last_event_date`, its age drives `recency_score`, and (when `count_property` is declared) `recent_count` sums `coalesce(t.<count_property>, 1)` over the pair's interactions within `half_life_days`; refresh recomputes `recency_score` of every existing overlay edge from its `last_event_date`; prune deletes edges with `recency_score < prune_below` or age `> max_age_days`. The first run prunes stale overlay edges accumulated so far (derived data) | The overlay edge carries whichever matching interaction row was SET last, and an edge whose interactions aged out is never re-scored, so the defaults never prune it |
| `gds_cooccurrence_deterministic_prune` (`GDS_COOCCURRENCE_DETERMINISTIC_PRUNE`) | `true` | RU-098 / CEG-COR-168 | Per-node keep sets are computed from edges ordered by `r.weight` DESC, `elementId(r)`; a node with degree > 10 keeps its `floor(degree^0.86)` strongest edges, a node with degree <= 10 keeps all of them, and an edge is deleted only when it is outside the keep set of both endpoints. Identical input gives an identical surviving edge set. Alpha 0.86, the > 10 floor and the Step-1 MERGE are unchanged | Unordered `collect` on pre-deletion degree with deletion from either endpoint: K15 hubs end with 1-5 edges instead of 9, leaves of a hub lose their only edge, and the survivors differ run to run |
| `gds_history_utc_timestamps` (`GDS_HISTORY_UTC_TIMESTAMPS`) | `true` | RU-100 / CEG-COR-086 | `GDSScheduler.execute_job` takes start, duration and the history `timestamp` from `datetime.now(tz=UTC)`; the ISO-8601 timestamp gains a `+00:00` offset and still parses with `datetime.fromisoformat`. Consumers (`handlers.py` gds_health, `boot.py`) are unchanged and keep their naive-as-UTC fallback | Naive local time read as UTC by consumers: a just-run job looks 7 h old under America/Los_Angeles and -9 h under Asia/Tokyo |
| `gds_staleness_per_schedule_enabled` (`GDS_STALENESS_PER_SCHEDULE_ENABLED`) | `true` | GDS-STALE-01 | `engine/gds/staleness.py` judges each job against its own schedule in the boot GDS probe and admin `gds_health`: a cron job is stale once `now` passes the next fire time after its last run plus `gds_staleness_grace_minutes` (`GDS_STALENESS_GRACE_MINUTES`, default `60`, `>= 0`); the next fire uses `engine.gds.cron.crontab_trigger`, as the scheduler does (GDS-CRON-01). A manual job is never stale by age. A never-run job stays stale. A job absent from the spec, or a schedule type other than `cron`/`manual`, keeps `gds_max_staleness_hours`. An unparsable cron or timestamp is stale. The boot probe names stale jobs by job name; `gds_health` adds `stale_after`, `staleness_per_schedule` and `staleness_grace_minutes` | One global age, `gds_max_staleness_hours` (25 h), for every job: a weekly job reads degraded six days of seven and an hourly job can miss 24 runs unreported; the boot probe keys by algorithm |
| `gds_cron_posix_weekday_enabled` (`GDS_CRON_POSIX_WEEKDAY_ENABLED`) | `true` | GDS-CRON-01 | A GDS job's cron reads `day_of_week` as standard crontab: 0 and 7 are Sunday, 1-6 Monday-Saturday. `engine/gds/cron.py` `crontab_trigger` expands numeric weekday terms (single values, lists, ranges, `*/S`, `a-b/S`, `N/S` over 0-7) to APScheduler weekday names; name terms (`mon`, `sat-sun`) and a bare `*` pass through, and the other four fields are unchanged; malformed input raises `ValueError`. `GDSScheduler._register_cron_job` and the GDS-STALE-01 staleness deadline both build their trigger there, so they agree. Turning it on moves every weekly job written with a numeric weekday to the day its spec states (`0 2 * * 0` runs Sunday, not Monday; `1-5` runs Monday-Friday, not Tuesday-Saturday), and the staleness deadline moves with it | `CronTrigger.from_crontab` exactly: APScheduler 3 numbers `day_of_week` from Monday (0 = Monday), so a numeric weekly job runs a day late |
| `gds_dependency_barrier_enabled` (`GDS_DEPENDENCY_BARRIER_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 F04 (G01-G08) | `depends_on` is a run-time barrier in `GDSScheduler.execute_job`, for cron fires and `trigger_job` alike: every job whose algorithm a dependent names must have no run in flight, no cron fire due since its last start, and a latest attempt of `success`. While a provider runs or is due the dependent waits (at most `GDSScheduler.dependency_wait_timeout_sec`, 3600 s); otherwise it records `blocked` with `unsatisfied` (`<job>: never run`, `<job>: last attempt failed`, `<job>: running`, ...) and writes nothing. A dependency on an algorithm no declared job runs, a dependency cycle, and every job downstream of either are `refused` (`GDSScheduler.refused_jobs`): never cron-registered, refused on manual trigger. A job name declared more than once is `refused` (provider state is keyed by name). An unknown algorithm is `refused`, not `skipped`, and is not cron-registered. A job counts as running from the moment it is triggered (also while it waits on its own providers), once per concurrent attempt; every cancelled attempt is recorded in the history as `cancelled` (never read as a success); one cancelled after its effect started also becomes the provider's status and does not satisfy a dependent, while one cancelled before writing anything leaves the earlier success standing. With the barrier on, the execution DAG is name-keyed whatever `gds_dag_job_identity_by_name` says, so every provider is registered. Independent jobs are unaffected. Provider state is the scheduler's own, so after a restart a dependent waits for its providers' next successful run | Registration-order waves only: a dependent runs whenever its cron fires, even after its provider failed or before it finished; an unknown dependency is ignored with a warning, cycle members are scheduled in a fallback wave; an unknown algorithm is `skipped` |
| `gds_prune_failure_partial_enabled` (`GDS_PRUNE_FAILURE_PARTIAL_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 F05 (G12) | A `cooccurrence` power-law prune or a `reinforcement` stale-edge prune that raises after the job's edges were written makes the job `partial` with `prune_error` (`edges_pruned: null` for cooccurrence). Completed writes and deletes are not rolled back (a reinforcement run whose negative prune fails keeps the positive deletions already made); the next run repeats the write and prune phases. A `partial` provider does not satisfy a dependent (above) | The prune failure is logged as a warning and the job reports `success` (`edges_pruned: 0`) |
| `gds_cooccurrence_owned_edges_enabled` (`GDS_COOCCURRENCE_OWNED_EDGES_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 G10 / X06 | A `cooccurrence` job pairs only nodes of its label (`projection.nodelabels[0]`, else the domain candidate), MERGEs `writeedge` on the owner marker `gds_job = <job name>` (the nodeSimilarity marker), so another producer's edge of the same type between the same nodes is never adopted or re-weighted, and its power-law prune counts and deletes only edges it owns between nodes of that label. Unmarked edges are never adopted, re-weighted or pruned (another producer's edge of the same type cannot be told from the job's pre-flag output, CEG-NATIVE-CLOSURE-001 X06). Known one-time migration cost: the first owned run writes a marked edge beside each pre-flag unmarked edge of a co-occurring pair, and the unmarked leftovers stay; turning the flag off again does not remove the marked edges (the legacy MERGE and prune then see both). Removing the leftovers is a separate operator action: delete unmarked `writeedge` relationships between the job's label only after confirming no other producer writes that type there | Any two nodes sharing a `sourceedge` target are paired whatever their label; the MERGE adopts an existing edge of the type; the prune counts and can delete any edge of the type, including another producer's |
| `declared_structural_properties_required_enabled` — GDS `causal_chain_scoring` (`DECLARED_STRUCTURAL_PROPERTIES_REQUIRED_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 G22 | A `causal_chain_scoring` job over a domain that declares no `causal.causal_edges` fails with `undeclared structural property: …`; it no longer reads every relationship type as causation | With no declared causal edge, the job scores paths of any relationship type |
| `gds_health_last_attempt_enabled` (`GDS_HEALTH_LAST_ATTEMPT_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 F06 / F07 (G14, G15, G17, G18) | Admin `gds_health` and the boot W6-03 probe judge every declared job with `engine.gds.staleness.assess_gds_health`: a job is healthy only when its latest attempt is `success` and its latest *success* is not stale (staleness is measured from that success, by the GDS-STALE-01 policy). A `failed`, `skipped`, `partial`, `blocked` or `refused` latest attempt is never healthy however recent; a declared job with no history is `never_run` and stale, so the probe does not report `ok` before any job has run. `gds_health` adds `healthy` and `last_success` per job; the probe reports `stale jobs: …` and `unhealthy jobs: <job> (<status>)` | The newest history entry's timestamp alone decides: a failure or skip 5 minutes ago reads healthy, and the probe reports `ok` with an empty history |
| `entity_resolution_merge_integrity` (`ENTITY_RESOLUTION_MERGE_INTEGRITY`) | `true` | RU-101 / CEG-COR-059, -060, -061 | `resolve_batch` rejects a `threshold` that is not a number in [0, 1] (`ValueError`) and threads it to `resolve_entity` (new optional `threshold` kwarg); already-resolved entities are neither candidates nor canonical; the canonical is the highest-degree entity with `RESOLVED_FROM` excluded from degree and ties broken by `entity_id` ascending; a member is merged only when its similarity to the canonical meets the threshold and the edge stores that measured similarity; the edge is `MERGE`d with `ON CREATE SET`; batch runs skip merged entity ids and the canonical and count only new edges. Responses gain `merged_entity_ids`. Only reachable when a domain enables `semantic_registry` (none shipped) | Batch over three identical entities writes six edges (`total_merged` 6); a degree tie can produce an e1<->e2 cycle; the batch `threshold` is ignored; a member is merged into a canonical it is 0.33 similar to, with confidence defaulting to 1.0 |
| `resolution_behavioral_label_scoped` (`RESOLUTION_BEHAVIORAL_LABEL_SCOPED`) | `true` | RU-103 / CEG-COR-177 (+ PO-04 extension of RU-002) | `SimilarityScorer._behavioral_similarity(a, b, label)` matches `(a:<label> {<id>: $a_id})` / `(b:<label> {<id>: $b_id})`, label and id property through `sanitize_label`, ids as `$params`. The id property is the label's declared id (sync `idproperty`, else first required property, else `entity_id`; `entity_id` while `spec_declared_candidate_id` is off), read from the `DomainSpec` passed to `EntityResolver` / `SimilarityScorer` (new optional `domain_spec` kwarg) or, when none is passed, from the engine's domain loader for the domain id. Only reachable when a domain enables `semantic_registry` | `(a {entity_id: $a_id})` matches nodes of any label, so `RESULTED_IN` outcomes of a same-id node of another label are counted |

### Rollback

Set the flag's env var to `false` and restart the process. A process already
wedged by the pre-fix behaviour needs a restart either way.

## 25. Correctness remediation lane I (plan 0d84ec8, round 2) — domain spec validation

Every flag below tightens `engine/config/schema.py` validation, so a spec that
violates the rule stops loading (`DomainSpec.model_validate` raises). All default
`true`; every shipped pack and `tests/fixtures/design_packs/_template.yaml` validate with all of them on.

| Flag (env var) | Default | Unit | On | Off |
|---|---|---|---|---|
| `weight_ceiling_includes_unscoped` (`WEIGHT_CEILING_INCLUDES_UNSCOPED`) | `true` | RU-044 / CEG-COR-024 | Under `domain_strict_validation`, for each `queryschema.matchdirections` entry (and any direction a dimension is scoped to) the default weights of unscoped dimensions plus the dimensions scoped to it must be <= 1.0; the error names the direction | Each scope bucket (`*` and every direction) is summed alone, so `{'*': 0.6, 'd1': 0.6}` loads with an effective `d1` sum of 1.2 |
| `traversal_open_range_rejected` (`TRAVERSAL_OPEN_RANGE_REJECTED`) | `true` | RU-045 / CEG-COR-038 | `TraversalSpec.validate_traversal_hops` matches `\*(\d*)(\.\.)?(\d*)`: a min < 1 is refused (`hop count must be >= 1`), a `..` with no upper bound is refused (`has no explicit upper bound`), an explicit upper bound (or the fixed count) above `max_hop_hard_cap` is refused, bare `*` stays refused (`exceeds hard cap`). `_validate_traversal_pattern` additionally requires `*N` or `*[M]..N` in the relationship, so `*`, `*N..`, `*..` fail `pattern does not match allowed structure`. No shipped pack declares a variable-length step | `*1..` / `*2..` load (the regex matched `*1` and read one hop) and the assembler emits them unbounded |
| `gate_name_uniqueness` (`GATE_NAME_UNIQUENESS`) | `true` | RU-049 / CEG-COR-076 | `DomainSpec.validate_cross_references` raises `Duplicate gate name(s): [<names>]` (sorted) when any gate name repeats; independent of `domain_strict_validation`. No shipped pack repeats a gate name | Duplicates load; the second gate's compiled literal overwrites the first |
| `domain_undeclared_param_rejected` (`DOMAIN_UNDECLARED_PARAM_REJECTED`) | `true` | RU-050 / CEG-COR-077 | Under `domain_strict_validation`, when the spec declares any queryschema field or derived parameter, a gate whose string `queryparam` is undeclared raises `ValueError("Gate '<g>' references undeclared parameter '<q>'")`. Declared means: the name itself, its base after stripping `_min`/`_max`/`_start`/`_end`, or, for a `temporalrange` gate, both `<q>_start` and `<q>_end` (the names the compiler derives). Literal (scalar) operands are exempt | The same message is a WARNING log and the spec loads; admission (`admission_defects`) is the only refusal |
| `gate_spec_forbid_unknown_keys` (`GATE_SPEC_FORBID_UNKNOWN_KEYS`) | `true` | RU-053 / CEG-COR-081 | A `GateSpec` `model_validator(mode="before")` raises `Gate '<name>' has unknown key(s) [<keys>]` for any input key outside `GateSpec.model_fields`, adding `'<key>' (did you mean '<field>'?)` when the key matches a field with underscores removed (e.g. `null_behavior` → `nullbehavior`). No aliases are introduced. Fields added to `GateSpec` later are accepted automatically | Unknown keys are ignored: `null_behavior: fail` leaves `nullbehavior` at its `pass` default and the gate admits NULL operands |
| `domain_version_semver_enforced` (`DOMAIN_VERSION_SEMVER_ENFORCED`) | `true` | RU-057 / CEG-COR-152 | `DomainMetadata.version` must fully match `(0\|[1-9]\d*)\.(0\|[1-9]\d*)\.(0\|[1-9]\d*)` optionally followed by `-seed`, `-discovered`, `-inferred`, `-proposed`, `-reviewed` or `-production` (DOMAIN_SPEC_VERSIONING.md); anything else raises `domain.version '<v>' is not semver`. `TemplateProvenance.version` is unchanged. Shipped pack versions (0.1.0, 1.0.0, 1.0.1, 1.1.0, 1.2.0) validate | Any string, including `latest`, `v2` and dates, is accepted |
## 26. Correctness remediation lane J (plan 0d84ec8, round 2)

|---|---|---|---|---|
| `geodecay_declared_longitude` (`GEODECAY_DECLARED_LONGITUDE`) | `true` | RU-037 / CEG-COR-011 (DEC-14 option A) | A `geodecay` dimension's declared `candidateprop_lon` / `queryprop_lon` name the longitude operands (`point({latitude: candidate.<candidateprop>, longitude: candidate.<candidateprop_lon>})` vs `point({latitude: $<queryprop>, longitude: $<queryprop_lon>})`); undeclared they default to `candidate.lon` / `$lon`, so dimensions without them (PlasticOS `geo_proximity`, `active_supply_geo`) compile byte-identically. `freight-matching` `deadhead_distance` measures Carrier `currentlat`/`currentlon` to Load `pickuplat`/`pickuplon` | The declarations are ignored and `candidate.lon` / `$lon` are emitted; `freight-matching` is withheld again by the scoring admission check for its unbound `$lon` |

### Rollback

Set `GEODECAY_DECLARED_LONGITUDE=false` and restart. Domain-spec changes of this
lane (plasticos 1.3.0, mortgage-brokerage 1.1.0, freight-matching 1.2.0) roll
back by restoring the previous spec file; the loader hot-reloads on mtime.
## 27. Correctness remediation lane K (plan 0d84ec8)

Round-2 fixes from the CEG correctness remediation plan. Each ships `True`; set
the env var to `false` to restore the previous behaviour verbatim.

|---|---|---|---|---|
| `gds_shared_scheduler_registry` (`GDS_SHARED_SCHEDULER_REGISTRY`) | `true` | RU-007 / CEG-COR-016 | `GraphLifecycle.startup` registers each started scheduler in `get_state().gds_schedulers[domain_id]` (one per domain id); the W6-03 GDS health probe reads that registry at probe time; `_get_or_create_scheduler` (admin `trigger_gds`, `gds_status`, `gds_trigger`, `gds_health`) reuses the registered instance, and for a domain boot did not start it registers the jobs and starts APScheduler only when `gds_enabled` is true, so `GDS_ENABLED=false` runs no cron job anywhere while manual triggers still execute; `EngineState.shutdown` (called by `GraphLifecycle.shutdown`) stops every started scheduler and skips one that never started | Boot keeps its schedulers in `GraphLifecycle._schedulers`, which nothing stops; the first admin `gds_*` call starts a second scheduler for the same domain (cron jobs run twice, `gds_status` reports the duplicate's empty history) and starts it even with `GDS_ENABLED=false` |
| `outcome_schema_unified` (`OUTCOME_SCHEMA_UNIFIED`) | `true` | RU-006 / CEG-COR-015 (R1a-DEC-02 first alternative) | `_build_outcome_write` is the one outcome writer: `handle_outcomes` and sync `entity_type=outcome` both create the domain's `feedbackloop.outcome_node_label` node with the canonical `success`/`failure`/`partial` (sync maps `positive`→`success`, `negative`→`failure`, `neutral`→`partial`; canonical values pass through; anything else is skipped), link it by RESULTED_IN from the candidate's declared id, and apply the R3 causal check per item (sync reports `rejected_count` when edges were suppressed). The node carries `dimension_scores` (sorted-key JSON of the optional `fingerprint.dimension_scores` map; null when absent) and `was_selected` (optional bool); a malformed value is a `ValidationError` on `outcomes` and a skipped item on sync. `score_feedback` RETURNs `o.dimension_scores`, decoded with `decode_outcome_map`, and `OutcomeFeedback` treats `success` as positive and `failure` as negative (`partial` is neither). `discover_weights` already reads `dimension_scores` / `was_selected`. Existing `:Outcome` nodes are not migrated | Sync writes `:Outcome` with `positive`/`negative`/`neutral` and HAS_OUTCOME; `handle_outcomes` writes no `dimension_scores` / `was_selected`; `score_feedback` and `discover_weights` therefore never produce output |
| `strict_null_gates` (`STRICT_NULL_GATES`, existing W1-03 flag; meaning fixed by R1a-DEC-03) | `true` | RU-010 / CEG-COR-023 | `handle_match` calls `GateCompiler.validate_gates(resolved_query, match_direction=…, reject_unbound=True)` after defaults backfill and derived resolution, over the gates active for the direction (`matchdirections` empty or containing it). A gate whose named `queryparam` is missing/null and is undeclared (neither a queryschema field nor a derived parameter) or a `required` queryschema field raises `ValidationError` naming every such gate; a null optional or derived parameter is left to the gate's `nullbehavior` (C-14) and logged as a WARNING once per gate. Literal operands and gates without a named parameter are not checked. Required queryschema fields are therefore enforced for gates that read them (e.g. plasticos `polymer_type`) | `validate_gates` is never called on the match path; a null undeclared parameter reaches Neo4j as a missing parameter |
| `match_request_contract_admission` (`MATCH_REQUEST_CONTRACT_ADMISSION`) | `true` | RU-012 / CEG-COR-063 (R1a-DEC-04 "admit both") | `handle_match` validates a payload that carries `contract_version` with `admit_payload(MatchRequest, payload, DomainContract.from_spec(<tenant's pack>))` — tenant-bound `domain`, declared `direction`, `extra=forbid`, transport fields refused, failures raised as `ValidationError` before any query — and continues with `{query: query.facts, match_direction: direction, top_n}`. Payloads without `contract_version` (legacy `MatchPayload`) are unchanged. The response stays the legacy shape | The `MatchRequest` example is rejected with `Missing required field 'match_direction'` |
| `gate_role_exemption` (`GATE_ROLE_EXEMPTION`) | `true` | RU-015 / CEG-COR-080 (R1a-DEC-05 "withhold") | `engine.config.loader.admission_defects` adds `<gate>: roleexempt … is not consumed — match takes no request role` for a gate whose `roleexempt` is set and `<gate>: relaxedpenalty … is not consumed — relaxed matching is not exposed` for a gate that declares `relaxedpenalty` (explicitly, any value), so `withholding_reason` withholds the pack unless `UNVALIDATED_DOMAIN_PACKS_ENABLED`. No shipped pack declares either field. `schema.py`, the compiler's `role` / `compile_relaxed` support and the match payload are unchanged | The fields are accepted and silently ignored by every match |

## 30. Feedback convergence closure (FEEDBACK-IDEMP-01, FEEDBACK-PARTIAL-01)

Both apply only where the feedback loop runs: `feedback_enabled` (default
`False`) and the domain's `feedbackloop.enabled` must both be true.

### Outcome idempotency (`outcome_idempotency_enabled`, default `True`) — FEEDBACK-IDEMP-01

`handle_outcomes` minted a fresh `outcome_id` per call and `ScorePropagator`
never read it, so a retried outcome multiplied every `DimensionWeight`
`boost_factor` a second time (up to the clamp).

On:

- A caller-supplied `outcome_id` (1-128 characters of letters, digits, `_`, `.`,
  `:`, `-`, starting alphanumeric) is the replay key. Before the write,
  `CREATE CONSTRAINT ceg_outcome_id_<label> IF NOT EXISTS … REQUIRE o.outcome_id IS UNIQUE`
  runs on the domain's outcome label (a node uniqueness constraint: Community and
  Enterprise); if it cannot be created the call fails closed and nothing is written.
  The write is a `MERGE`: a replay changes nothing, returns `"replayed": true`, and
  skips counterfactuals, the compliance outcome log, PacketStore linkage and causal
  edges, which ran with the first write. A replay whose `match_id`, `candidate_id`,
  `outcome` or tenant differ from the stored outcome is refused (`ValidationError`).
  Without `outcome_id` the server mints one, as before; such a call cannot be
  recognised as a replay.
- Propagation claims the outcome node: in one transaction it write-locks the node,
  reads `propagated_at`, stamps it, and only the transaction that found it unset
  multiplies the DimensionWeights (each also write-locked), clamped to
  `signal_weights` [`min_weight`, `max_weight`]. A replay reports
  `propagation.reason = "already_applied"`. A failed propagation rolls its stamp
  back, so a retry with the same `outcome_id` applies it. Requires
  `propagation_single_application`; with that off, the legacy unclaimed query runs.

Off: server-minted ids only, `CREATE`, and the unclaimed propagation query.

Sync-path outcomes (`sync` with `entity_type: outcome`) are batch ingestion and
backfill: they are written through the same outcome writer but never invoke the
convergence loop, by design, so history replayed through `sync` does not move live
weights. Report a live outcome through the `outcomes` action.

Tests: `tests/unit/test_feedback_convergence_closure.py`,
`tests/integration/test_feedback_convergence_closure.py`.

### Outcome id constraint ensure (`outcome_id_constraint_ensure_enabled`, default `False`) — OUTCOME-ID-CONSTRAINT

Every keyed `outcomes` write ran `CREATE CONSTRAINT ceg_outcome_id_<label> IF NOT EXISTS`
in an auto-commit transaction before writing. Concurrent first callers on a database
that does not yet hold the constraint contend for the schema lock; an auto-commit
statement is not retried, so a deadlock (`TransientError`) failed the call with
"Outcome write could not enforce outcome_id uniqueness; nothing written" and the
outcome was lost. Reproduced on neo4j:5.18-enterprise, 8 concurrent first callers:
2 lost. The same pattern as the weight-admission constraints (WP5).

On:

- The handler reads `SHOW CONSTRAINTS` for the constraint first; an established
  database runs no schema statement per request.
- When absent, it is created in a managed transaction (retried by the driver on a
  transient deadlock). After a failure the schema is read again, since a concurrent
  caller may have created it; after 3 attempts the call fails closed, nothing written.

Off: the per-write auto-commit statement, unchanged. Requires
`outcome_idempotency_enabled` (only keyed writes need the constraint).

**A leftover index (both states).** Neo4j builds the constraint's index in a transaction
of its own, gives up the exclusive lock on the label while the index fills, and takes it
again to add the constraint. A creation that is made the deadlock victim at that point
cannot take the lock to clean up either, so the index `ceg_outcome_id_<label>` stays
without a constraint, and the server refuses every later `CREATE` with
`Neo.ClientError.Schema.IndexWithNameAlreadyExists`. Every keyed outcome of that tenant
was then refused until somebody dropped the index. Now that answer makes the handler drop
the index, create the constraint and write the outcome; a warning names the index.

- `SHOW INDEXES` cannot tell a leftover from a creation in progress: both are `POPULATING`
  and have no owner. The answer can: the server gives it while holding the exclusive lock
  on the name, which a running creation holds from before its index exists until it ends.
- Should another caller start a creation between the answer and the `DROP INDEX`, the
  server makes the `DROP` wait for it and then refuses it, because the index belongs to
  the constraint.
- Only an unowned range index on (outcome label, `outcome_id`) is dropped. Any other
  index under that name is left alone and the write is refused, as is a write whose
  constraint cannot be created (two stored outcomes share an `outcome_id`).
- Relationship sync removes a leftover of `ceg_relationship_evidence_<TYPE>` the same way,
  then sends its `CREATE` once more. Weight admission does not: it refuses and names the
  `DROP INDEX` to run.

Activation: turn on before any client sends `outcome_id` concurrently against a new
domain database. See `docs/runbooks/closed-loop-activation.md`.

Tests: `tests/unit/test_outcome_id_constraint_ensure.py`,
`tests/integration/test_outcome_id_constraint_concurrency.py`,
`tests/integration/test_outcome_leftover_index.py`,
`tests/integration/test_relationship_leftover_index.py`.

### Constraint ensure memo (`constraint_ensure_memo_enabled`, default `False`) — CIC01-C3

Relationship sync (§28) and a keyed `outcomes` write each sent one schema statement per
request for a constraint a database needs once: `CREATE CONSTRAINT ... IF NOT EXISTS` in
an auto-commit transaction, or the `SHOW CONSTRAINTS` read under
`outcome_id_constraint_ensure_enabled`. A schema statement cannot share a transaction with
the write, so it is its own round trip: 1 of the 2 driver calls of such a request.

Measured 2026-12-22 on neo4j:5.18-enterprise (single instance, synthetic pack, one row per
request, flag off and on alternated in one process, 300 requests per arm, median of 3 runs):

| Request | Driver calls | Median, sequential | Median, 8 concurrent |
|---|---|---|---|
| relationship `sync`, off | 2.0 | 17.6 ms | 163.8 ms |
| relationship `sync`, on | 1.0 | 15.1 ms | 117.4 ms |
| keyed `outcomes`, off | 2.0 | 7.8 ms | 31.1 ms |
| keyed `outcomes`, on | 1.0 | 5.6 ms | 20.5 ms |

A cluster, where a schema statement is routed to the leader, is NOT RUN.

On:

- A constraint this process confirmed is not ensured again for 30 s
  (`engine.state.CONSTRAINT_MEMO_TTL_SECONDS`). The memo is `EngineState`'s. Its key is the
  database and the whole `CREATE CONSTRAINT` statement (name, label or relationship type,
  properties), and it belongs to the driver that confirmed it. It holds at most 1024
  confirmations (`CONSTRAINT_MEMO_MAX_ENTRIES`), evicting the oldest. Shutdown, reset and a
  different driver clear it.
- A confirmation is recorded only after the ensure returned, and is aged from the moment
  before the ensure was sent. A failed ensure is not remembered: the request fails closed as
  before (`ExecutionError`, nothing written) and the next request ensures again. Concurrent
  first requests each run the idempotent statement; none skips it on another's unfinished one.
- A guarded write that fails, by a constraint violation or any other database error, drops
  the database's confirmations, so the next request ensures again.
- Both ensure forms are covered: with `outcome_id_constraint_ensure_enabled` on, the
  `SHOW CONSTRAINTS` read is what runs once.

**The bound.** A constraint dropped while the process runs is not noticed until the
confirmation expires. For up to 30 s after the last confirmation, a relationship sync or a
keyed outcome for that database is written without it; the first such request after that
creates it again, or fails closed if it cannot. Measured with the constraint dropped from a
second connection and one request per second: back after 30.3 s (relationship sync) and
30.8 s (keyed outcomes). Off, the window is one request. Drop a guarded constraint only
with its writers stopped, or with this flag off.

Off: one ensure per request; the statements and their order are unchanged.

Unchanged in both states: weight admission (`ceg_dimension_weight_identity`,
`ceg_weight_admission_key`: one `SHOW CONSTRAINTS` read per approved admission),
`init_schema` at boot and by admin, and the obligation constraint check (already once per
database per process).

A test that drops a guarded constraint under a live process and expects the next request to
create it again must also call `get_state().forget_constraints(<database>)`.
`tests/integration/test_outcome_id_constraint_concurrency.py::test_concurrent_first_keyed_outcomes_all_record`
does not, and fails from its second round with this flag on; the same scenario with the
confirmation dropped is `test_flag_on_concurrent_first_keyed_outcomes_on_an_unseen_database_all_record`.

Tests: `tests/unit/test_constraint_ensure_memo.py`,
`tests/integration/test_constraint_ensure_memo.py`.

### Partial feedback results (`feedback_partial_results_enabled`, default `True`) — FEEDBACK-PARTIAL-01

The convergence loop runs after the outcome node is written. A stage that raised
escaped `handle_outcomes`, so the caller got an error with no record of what had
been applied. On: propagation, weight recalculation and drift detection each run
isolated; the `feedback` metadata carries `stages` (`ok` or `failed:<ExceptionClass>`;
the message is logged, not returned, because it can carry driver detail) and
`status` `complete` or `partial`. The outcome stays `recorded`. Off: the first stage
failure propagates.


## Local enrich property writer (CEG-ENRICH-GATE)

| Capability | Env Var | Default | Status |
|---|---|---|---|
| CEG local `enrich` property writer | `ENRICH_LOCAL_WRITER_ENABLED` | `False` | dormant |

`handle_enrich` runs `MATCH (n:<label>) SET n.<prop> = <expr>`: a second writer
of node properties beside `sync`, able to overwrite values sync wrote and
scoring reads. It had only a capability check. Gate owns the action name
`enrich` for EIE (`engine/spec.yaml` never advertises it; no checked-in
`L9_ALLOWED_ACTIONS` lists it), and no engine code calls the handler, so it now
ships dormant (`enrich_local_writer_enabled` in `engine/config/settings.py`).

**Off (default):** `enrich` raises `FeatureNotEnabled` naming
`ENRICH_LOCAL_WRITER_ENABLED` (HTTP 422) before any spec load or graph access.
Nothing is written; it is never a silent no-op.

**On:** the call keeps its tenant allowlist, capability check, label/property
sanitization and expression whitelist, and additionally refuses, before any
Cypher runs, every `_`-prefixed system property and every property the pack
assigns to `sync` on the target label: a node sync endpoint's `idproperty`,
every ontology-declared property of its `targetnode`, its `fieldsupdated`,
taxonomy and childsync row fields, and the `targetid` and declared properties of
a childsync `targetnode`. Declared properties are refused even when sync never
sends them, because the legacy `SET n += row` path writes any of them; this also
keeps enrich off declared properties another engine writer fills (e.g. a
declared `community_id`). Undeclared row keys that legacy sync (`SYNC_DECLARED_PROJECTION_ENABLED`
off) still copies onto a node are not visible in the pack and are not covered.

The `expression` form is kept: it is caller-supplied, never pack-supplied, and
the whitelist admits only literals, `n.<property>` reads, `$name` parameters,
whitelisted scalar functions and arithmetic — no clause keyword, map, list,
label or second assignment can be expressed. Contract:
`docs/contracts/HANDLER_PAYLOADS.md` "enrich".

Turning this on is the operator's decision, and does not route `enrich` from
Gate: ownership of the action name with EIE is unchanged.

Tests: `tests/unit/test_enrich_gate.py`, `tests/integration/test_enrich_gate.py`.

## 30a. Outcome preference history (L8 item 3, 2026-11-26)

Operator decision 2026-11-26 ("go with recommendations"), producer side of the
`preference_attention` defect: the scorer reads
`(qe)-[:<outcome_relation>]->(o:<outcome node>)` with `o.<success_property>`
and `o.<outcome community property>` (`engine/scoring/assembler.py`
`_compile_preference_attention`), while `handle_outcomes` wrote only
`(candidate)-[:RESULTED_IN]->(o)` with `o.outcome` and no community, so no
recorded outcome could reach the score.

| Flag (env var) | Default | On | Off |
|---|---|---|---|
| `outcome_preference_history_enabled` (`OUTCOME_PREFERENCE_HISTORY_ENABLED`) | `true` | `handle_outcomes` with a payload `query_entity_id` (non-empty string or integer) also writes, for each `preference_attention` dimension of the outcome's direction (`fingerprint.match_direction`, or the pack's only query entity label): `MERGE (qe)-[:<metadata.outcome_relation, default feedbackloop.outcome_edge_type>]->(o)` from the direction's declared `queryentity` node matched on its declared id, `o.<metadata.success_property, default outcome_type>` = the dimension's `metadata.success_value` for a success (the value the reader compares against), the outcome itself otherwise; a `success_value` of `failure` or `partial` is refused and `o.<metadata.outcome_community_property, default candidateprop> = <candidate's candidateprop>`. The outcome, its binding to the query entity (`o.query_entity_id`) and every link are written in one transaction, so a failure leaves no outcome without its history and a retry is a first write. A malformed id (empty, boolean, or an integer outside signed 64-bit), an ambiguous query entity label (checked only when a dimension applies), or a dimension whose `metadata.outcome_node` is not the label outcomes are written under is refused before anything is written; a query entity absent from the graph links nothing. A keyed replay naming another query entity is refused and changes nothing, and so is one that names a query entity for an outcome first recorded without one (no query entity is part of the observation; replaying it without one stays a no-op). The binding is the resolved query entity, its label for the outcome's direction with its id (`o.query_entity_label`, `o.query_entity_id`), so a replay whose direction resolves the same local id under another label is refused too (CEG-04), and so is a replay under another `match_direction` than the outcome was first written with, even when both directions share the query label (CEG-15). Before anything is written the whole history write set is validated (CEG-03): no applicable dimension's success or community property may name a property the outcome writers, the replay binding or the propagation claim own (`created_at`, `value`, `match_direction`, `propagated_at`, the counterfactual claim's `counterfactual_generated_at` and `_counterfactual_lock`, …; CEG-14), and no property may be written by two dimensions in different roles or from different sources; an unchanged replay re-MERGEs the same edge and keeps the community recorded with the outcome (`coalesce`). With `preference_attention_declared_community_enabled` off the community is written to `community_id`, the property the reader then reads. The response carries `preference_history: {query_entity_id, linked_dimensions}` | Only `(candidate)-[:RESULTED_IN]->(o)` with `o.outcome`: `preference_attention` never reads a recorded outcome |

Not covered by this flag: the reader side. `handle_match` does not bind `qe` to
the request's query entity (traversal patterns refuse `$params` and braces), so
until a declared query-entity binding exists the scorer still cannot select
this history by requester.

Tests: `tests/unit/test_outcome_preference_history.py`,
`tests/integration/test_outcome_preference_history.py`.

## 34. Feedback weight governance and the retired boost_factor (CEG-462)

The outcome path applies only where the feedback loop runs: `feedback_enabled`
(default `False`) and the domain's `feedbackloop.enabled` must both be true, and
weight recalculation also needs `feedbackloop.signal_weights.enabled`. A GDS job
with algorithm `feedback_recalculation` calls the same writer (no shipped pack
declares one) and reports `weights_computed` and `weights_updated` (applied only).

### Boost propagation (`feedback_boost_propagation_enabled`, default `False`)

`ScorePropagator` multiplied every tenant `DimensionWeight.boost_factor` by
`feedbackloop.propagation_boost_factor` (a hand-set 1.15) on any success, and
divided it on any failure, whichever dimension the outcome concerned. No engine
code reads `boost_factor`, so the stage wrote a number with no evidence behind it
that never reached ranking. Off: the loop skips the stage and reports
`propagation = {"propagated": false, "reason": "boost_propagation_disabled"}`;
`stages` does not list it. On: the legacy stage (§30 claim and clamp), for
rollback only. `propagation_boost_factor` stays in the spec schema and is inert
while this flag is off. Ranking is identical in both states.

### Weight change record (`learned_weight_change_record_enabled`, default `True`)

`SignalWeightCalculator._store_weights` overwrote `DimensionWeight.weight` with
no history. On: each recalculation appends one `DimensionWeightChange` node per
scoring dimension with `tenant`, `dimension`, `recalculation_id` (shared by the
dimensions of one recalculation), `prior_weight` (absent when no weight was
stored), `new_weight`, `applied`, `confidence`, `ci_width`, `lift`,
`sample_size`, `outcome_count`, `win_count`, `method`
(`outcome_lift/<ci>/v1`) and `recorded_at`. Nothing in the engine updates or
deletes one (`tests/unit/test_feedback_weight_governance.py::test_change_records_are_append_only`).
The whole recalculation is one transaction, so its records (and any weights it
applies) commit together or not at all; a failed recalculation reports
`weights_recalculated: false`, `weights_applied: false` and changes nothing.
`should_recalculate` measures new outcomes from the newer of the last applied
weight and the last record, so an unapplied recalculation is not repeated on
every later outcome. A recalculation with no outcomes writes nothing. Off: no
history; a weight is then written only by the legacy overwrite under
`learned_weight_auto_apply_enabled`, and with auto-apply also off nothing is
recalculated or written. This flag never decides whether a weight moves.

### Automatic application (`learned_weight_auto_apply_enabled`, default `False`)

The only switch under which a recalculation writes `DimensionWeight.weight` (an approved
admission of a recorded candidate is the other writer; next subsection). Off: a recalculation is recorded with
`applied: false` and `DimensionWeight` is neither written nor created, so
`ScoringAssembler.load_learned_weights` keeps returning the weights already
stored. The outcome response reports `weights_recalculated: true`,
`weights_applied: false`. On: approved automatic recalculation (issue #462,
option b). One write transaction locks every target DimensionWeight in its own
statement, then reads each prior, writes, and records `applied: true` (a
single-statement lock let the planner read a cached prior: CI run 43130108743).
Two concurrent first writes of a missing DimensionWeight can each create a node:
no `(dimension, tenant)` uniqueness constraint exists (unchanged by CEG-462). Turning auto-apply on applies nothing retroactively:
recorded candidates stay unapplied, and the first applied write waits for
`min_outcomes_for_recalculation` new outcomes after the last record.
Bounds are unchanged: `min_outcomes_for_recalculation`, the
`[min_weight, max_weight]` clamp, confidence dampening and the C-22
renormalisation in the reader.

Turning this on is the operator's decision. The recalculation counts outcomes
in which a dimension's `<dim>_score` is present, not outcomes where it scored
high, and outcomes exist only for candidates that were matched and shown; see
`docs/contracts/feedback/convergence-loop.yaml` (`weight_governance`).

### Approved admission (`learned_weight_admission_enabled`, default `False`) — WP5

A recorded candidate could not be admitted: `apply_weight_proposal` took
caller-supplied `current_weights` and `proposed_weights`, returned
`OutcomeFeedback.apply_weights(...)` and persisted nothing. Its result is also
on another scale (absolute weights clamped to `[0, 1]`) than
`DimensionWeight.weight` (a multiplier, baseline 1.0), so it must never be
stored as one. On, the subaction takes two more forms. A recorded candidate and
caller-supplied weights do not mix: a payload carrying a recalculation key
(`recalculation_id` or `revert_recalculation_id`) together with
`current_weights` or `proposed_weights`, or both recalculation keys, is a
`ValidationError`, flag on or off. Without a recalculation key a payload is the
computed form, exactly as before (it still ignores keys it never read).

| Form | Payload | Effect |
|---|---|---|
| Computed | `{current_weights, proposed_weights}` | As before, plus `persisted: false`. Never reaches the graph, whatever the flags. |
| Admit | `{recalculation_id, dimensions?, approver, reason}` | Admits the candidates of one recorded recalculation of the caller's tenant. |
| Revert | `{revert_recalculation_id, dimensions?, approver, reason}` | Writes back the prior weight of each dimension admitted from that recalculation. |

`dimensions` narrows the request to a subset (default: every dimension of the
recalculation; for a revert, every dimension admitted from it). `approver`
(at most 128 characters) and `reason` (at most 1024) are required and recorded
with the change. They are statements of the caller, **not an authenticated
identity**: the caller is whoever holds `admin:write`, the capability every
admin subaction needs. No new capability is introduced, and `admin` is never
Gate-advertised.

**One transaction per request**, the applied recalculation's own shape: the
lock statement (`_APPLIED_LOCK_CYPHER`, alone), then a read of the stored
weight and of the admissions already recorded, then the applied write with a
compare-and-set on the stored weight. A candidate row is only read. An
admission or a revert is a **new** applied `DimensionWeightChange` with the
candidate's `recalculation_id`, `change_kind` (`admission` or `revert`; absent
on a recalculation's own rows), `change_id` (one per request), `admission_key`,
`approver`, `reason`, `prior_weight`, `new_weight`, `prior_confidence`,
`prior_ci_width`, the candidate's `confidence`, `ci_width`, `lift`,
`sample_size`, `outcome_count`, `win_count` and `method`, and on a revert
`reverts_change_id` and `method: revert/v1`. Nothing sets a property on an
existing change record
(`tests/unit/test_feedback_weight_governance.py::test_change_records_are_append_only`).

**A request is all or nothing.** One refused dimension refuses the request:
nothing is written and the reply names every selected dimension with its
verdict, so a recalculation is never partly applied without saying so. A
dimension that was already admitted (or already reverted) does not refuse the
rest. To admit the evidence-backed dimensions of a recalculation that also
recorded held ones, name them in `dimensions`.

| Verdict | Meaning |
|---|---|
| `admitted` / `reverted` | Written by this call (`prior_weight`, `new_weight`). |
| `already_admitted` / `already_reverted` | Written by an earlier call, named by `change_id`, `approver` and `admitted_at` / `reverted_at`. Nothing is written again. |
| `admissible` / `revertible` | Passes every check; not written because another dimension refused the request. |
| `no_evidence` | The candidate has no `evidence_status`: recorded under the presence rule (§36). |
| `evidence_not_value_lift` | `evidence_status` is a held status (`no_recorded_scores`, `minimums_not_met`, `uniform_scores`, `evidence_conflict`), reported beside it. |
| `candidate_already_applied` | The recalculation's own row is `applied: true` (auto-apply wrote it). |
| `not_in_recalculation`, `dimension_not_in_spec`, `candidate_ambiguous` | No row for the dimension, a dimension the served spec does not score, or more than one row. |
| `weight_not_finite`, `weight_out_of_bounds` | The weight to write is not a finite number, or outside `feedbackloop.signal_weights` `[min_weight, max_weight]`. Checked on admission and on revert. |
| `stale` | The stored weight, read after the lock, is not the `prior_weight` the candidate was computed against (nothing stored equals only an absent prior). Never re-based: recalculate. |
| `admission_reverted` | This candidate was admitted and reverted. It is closed; recalculate. |
| `not_admitted` | Revert: no admission of that recalculation for the dimension. |
| `weight_changed_since_admission` | Revert: the stored weight is no longer the admitted one, or (`later_change_applied: true`) a later change was applied to the dimension and left the same value. Either way something else changed it since. |
| `stored_weight_ambiguous` | More than one `DimensionWeight` node for the dimension. Reported only for a request already refused for another reason; a request that would write is stopped earlier (below). |

Reply status: `weights_admitted`, `weights_already_admitted` or
`weight_admission_refused`; `weights_reverted`, `weights_already_reverted` or
`weight_revert_refused`. `persisted` is true only when this call wrote, and
`change_id` is present only then. An unknown `recalculation_id` is a
`ValidationError`, and another tenant's is refused with the same words: every
statement is keyed by the packet tenant and runs on its database.

**Idempotent under concurrency.** When a `DimensionWeight` exists the lock
serializes callers and the later ones read the first one's record. When none
exists there is no node to lock, so two constraints carry the guarantee:

| Constraint | On | Effect |
|---|---|---|
| `ceg_dimension_weight_identity` | `DimensionWeight (tenant, dimension)` unique | A second concurrent `MERGE` of a missing node waits for the first and matches its node, so every caller locks the same node. Two different candidates admitted at the same instant: one is admitted, the other is `stale`. |
| `ceg_weight_admission_key` | `DimensionWeightChange.admission_key` unique | One admission and one revert per candidate and dimension. A writer that still loses the key rolls back whole and is judged again from the winner's record (at most three attempts, then an `ExecutionError`). |

Both are created on first use, each in its own managed schema transaction
(retried by the driver when first callers deadlock on the schema lock), and
only when a read (`SHOW CONSTRAINTS`) finds them absent, so an established
database runs no schema statement per request. The identity constraint cannot
exist over duplicates: if any dimension in the tenant's database already
stores two `DimensionWeight` nodes, the request is refused with an
`ExecutionError` before any write, until the duplicate is removed. Once the
identity constraint exists it also serializes first writes of an approved
automatic recalculation in that database.

**Make the first admission on a database singly.** Concurrent first creations
of one constraint can fail inside the server. Seen on Neo4j 5.18.1 Enterprise
(once, at about the 41st first-use round of four concurrent admissions on a
loaded host; not in 150 such rounds on an idle one; 5.15 and 5.26 were not
run): the creating transaction is
the deadlock victim, the server's own cleanup deadlocks too
(`Error while removing index created for failed constraint creation`), and an
index named `ceg_weight_admission_key` is left with no owning constraint. The
server then answers every later creation with `IndexWithNameAlreadyExists`,
and the state survives a restart. An "already exists" answer is therefore
settled from the schema: the expected constraint read back is success (a
concurrent caller created it); an index of that name still without its
constraint after about three seconds is refused with an `ExecutionError` that
names the database and the repair, `DROP INDEX ceg_weight_admission_key`, run
once no other admission is in flight. Nothing is dropped by the engine. After
the repair the same request is admitted.

**Revert.** Restores the weight, confidence and interval the admission
replaced, as a new record naming the admission (`reverts_change_id`). It is
accepted only while the admission is the newest change applied to the
dimension and the stored weight is the admitted one. A revert
of a first write removes the weight again (nothing was stored before), which
the scorer reads as no learned multiplier. A reverted candidate cannot be
admitted a second time.

An admission needs a pack that learns weights: with
`feedbackloop.signal_weights.enabled: false` the scorer loads no learned
weight, so the admit form answers `disabled` naming that setting and writes
nothing (a revert is still accepted). An admission and a revert are always
recorded, whatever `learned_weight_change_record_enabled` says: the record is
the approval.

Unchanged: `learned_weight_auto_apply_enabled` and
`feedback_boost_propagation_enabled` stay off and are not read here; a
recalculation still records unapplied candidates; the scorer
(`ScoringAssembler.load_learned_weights`, the penalty below `penalty_threshold`
and the C-22 renormalisation) reads `DimensionWeight.weight` as before. An
admission or a revert moves `DimensionWeight.updated_at` and adds a record, so
like an applied recalculation it is the point from which `should_recalculate`
counts new outcomes. Off: the two persisting forms answer `{"status":
"disabled", "message": ..., "persisted": false}` naming the flag, before any
read; the computed form differs from before only by `persisted: false`.

The limit recorded above (two concurrent first writes of a missing
`DimensionWeight` can each create a node) does not apply to admission, and
stops applying to automatic recalculation in a database once an admission has
created the identity constraint there. A database that never ran an admission
is unchanged.

Tests: `tests/unit/test_weight_admission.py`,
`tests/unit/test_weight_admission_revert.py`,
`tests/unit/test_weight_admission_request.py`,
`tests/unit/test_weight_admission_handler.py`,
`tests/integration/test_weight_admission.py` (real handlers on Neo4j: planted
outcomes, a value-lift recalculation, admission, a match whose applied
coefficients and order change, revert, the pre-admission match again; stale,
repeated, inadmissible, another tenant's, a later change of equal value,
duplicate weight nodes, and concurrent callers of one candidate and of two
candidates, with and without a stored weight and with and without the
constraints).

Tests: `tests/unit/test_feedback_weight_governance.py`,
`tests/integration/test_feedback_weight_governance.py`.

## GDS node similarity job (CEG-GDS-SIM)

**Flag**: `gds_node_similarity_enabled` (`GDS_NODE_SIMILARITY_ENABLED`), default `False` (new behaviour, C-21).

A GDS job may declare `algorithm: nodeSimilarity` (canonical) or its documented
alias `algorithm: node_similarity`; both dispatch to the same job, whose result
reports `algorithm: nodeSimilarity`. No other spelling is accepted. With the flag on, `GDSScheduler` runs it against the
tenant's domain database (`domain.id`), all through `GraphDriver.execute_query`:

1. drop a stale projection named `<job name>_graph`, if one exists;
2. delete the job's leftover staging relationships from a crashed run;
3. `gds.graph.project($graph_name, $node_labels, $edge_types)` over the job's
   `projection.nodelabels` / `projection.edgetypes`;
4. `gds.nodeSimilarity.write($graph_name, $config)` into the job's private
   staging relationship type (`GDS_STAGING_<16 hex of sha256(job name)>`);
5. swap, in one statement and so one transaction: delete the `writeedge`
   relationships this job wrote last time, then turn every staging
   relationship into a `writeedge` relationship carrying `writeproperty` and
   the ownership marker `gds_job = <job name>`;
6. drop the projection, always (also when a step fails, including a failed
   projection call).

The previous result survives any failure before the swap, so a failed run
leaves the last good edges in place (the job reports `failed`). Only
relationships whose `gds_job` equals this job's name are ever deleted: another
job or application data that uses the same relationship type is never
touched. `writeedge`, `writeproperty` and a non-empty projection are required;
a job missing any of them fails with a `ValueError` naming the field. Every
label, type and property name passes `sanitize_label()`; values reach Cypher as
parameters, and only the sanitized `writeedge`, staging type and
`writeproperty` are interpolated (steps 2 and 5). Bounds come
from the optional job block `nodesimilarity` (`GDSNodeSimilaritySpec`):

| Field | GDS key | Default | Range |
|---|---|---|---|
| `topk` | `topK` | `10` | 1–100 (always sent; at most `topk` relationships per compared node) |
| `similaritycutoff` | `similarityCutoff` | unset (GDS default 1E-42) | 0.0–1.0 |
| `degreecutoff` | `degreeCutoff` | `1` | ≥ 1 |
| `similaritymetric` | `similarityMetric` | `JACCARD` | `JACCARD`, `OVERLAP`, `COSINE` |

Unknown keys in the block are refused. Written relationships are directed: a
pair similar both ways gets two relationships.

Off: the job returns `status: skipped` with reason
`gds_node_similarity_enabled is off; nodeSimilarity job not run` and touches no
database. Before this flag the job fell to `unknown algorithm` and was likewise
never run, so turning it off is the prior behaviour.

Requires the Neo4j Graph Data Science plugin. Tests:
`tests/unit/test_gds_node_similarity.py`,
`tests/integration/test_gds_node_similarity.py`.

## GDS tenant-scoped projection and evidence filter (M2-L8)

Campaign CEG-M2B-EVIDENCE-INTEGRITY, lane M2-L8 (contract C-3 tenant isolation;
EIE P-11, P-12). All three flags default to `False`. With all three off, the Louvain
statements and the `communitymatch` expression are byte-identical to before.
Evidence: `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L8/EVIDENCE.md`.

| Flag (env var) | Default | Behaviour when on | Behaviour when off |
|---|---|---|---|
| `gds_tenant_scoped_projection_enabled` (`GDS_TENANT_SCOPED_PROJECTION_ENABLED`) | `false` | A `louvain` job (including `stability_runs`) runs once per tenant. It projects only that tenant's nodes and the relationships between them, then writes only that tenant's nodes. Community ids do not repeat across tenants. If the tenant set cannot be determined, nothing is written and the job reports `failed`. | One native `gds.graph.project` over the whole domain database. Communities can span tenants, and every tenant's nodes are written. |
| `gds_projection_evidence_filter_enabled` (`GDS_PROJECTION_EVIDENCE_FILTER_ENABLED`) | `false` | A relationship whose `expires_at` has passed at run time is not projected. This applies to the tenant-scoped projection, or, with the flag above off, to one database-wide Cypher projection followed by `gds.louvain.write`. | Expired relationships are projected and shape communities. |
| `communitymatch_singleton_as_unknown_enabled` (`COMMUNITYMATCH_SINGLETON_AS_UNKNOWN_ENABLED`) | `false` | A candidate whose community has no other node of a declared candidate label in its own `_tenant` scores the unknown value 0.5, not the mismatch value 0.2. | After Louvain, an edgeless candidate is a one-member community and scores 0.2 against any query community. |

**How the tenant set is determined.** The scheduler takes the distinct `_tenant`
values of the job's projected nodes (`projection.nodelabels`; sync stamps `_tenant`
on every node and relationship it writes). When `EngineState.tenant_allowlist` is
configured, only listed tenants are kept. Each excluded tenant is counted in
`tenants_excluded` and none of its nodes is written. The set is undeterminable, so
the job fails closed with no projection and no write, when:

- the tenant read fails, or
- any projected node has no string `_tenant`.

The logged reason gives counts only, never node ids or properties. When no tenant
remains after the allowlist filter, the job reports `skipped`.

**Per tenant, in sorted tenant order:**

1. Drop any stale projection named `<job>_graph_t<16 hex of sha256(tenant)>`. The
   name is unique per (job, tenant).
2. Run the Cypher aggregation projection `gds.graph.project($graph_name, source,
   target, dataConfig)`. Every value is passed as a `$parameter`, and labels go
   through `sanitize_label()`. The projection holds:
   - source nodes with `_tenant = $tenant`;
   - relationships of the job's types whose target is in the same tenant and whose
     own `_tenant`, when set, is that tenant;
   - only the labels the job lists;
   - with a null target from the `OPTIONAL MATCH`, an unconnected node, as the
     native projection projects an edgeless node.
3. Run `gds.louvain.mutate` with `consecutiveIds: true`.
4. Stream the in-memory community and `SET n.<writeproperty> = $offset +
   community` on nodes with `n._tenant = $tenant`. `$offset` is the tenant's own
   range base, `slot × 2^31`, where `slot` is in [1, 2^31 − 1] and comes from the
   SHA-256 of the tenant id (`engine.gds.scheduler.tenant_community_base`).
5. Drop the projection, always, including on failure.

**Community id ranges.** A tenant's ids depend only on the tenant id. They never
depend on which other tenants ran or failed, so ids a failed tenant keeps from an
earlier run cannot be reused by another tenant. Every range starts at 2^31 or
above, so it never meets the ids a native (flag-off) run writes, which are below
the node count. If two tenants present in the graph fall into the same range, the
job fails closed with nothing written. A tenant with 2^31 or more communities is
refused, not written.

A failing tenant does not undo the others: the job reports `partial` with
`tenant_errors`. If every tenant fails, the job reports `failed`. With
`stability_runs` > 1, a run that reports `failed` does not count as a successful
run, any `partial` run makes the job `partial`, and `skipped` ends the job as
`skipped`. The result reports:

- `communities`: the total;
- `modularity`: the mean across tenants;
- `tenants` and `tenants_excluded`;
- `tenant_results`: per tenant, its communities, modularity, nodes written and
  range base (`community_offset`).

**Evidence filter.** The relationship predicates come from
`engine.gds.scheduler.projection_evidence_predicates`. That function returns one
list, so a later evidence state (M2-L9 withdrawn evidence) adds an entry without
reshaping the projection. Today the list holds `r.expires_at IS NULL OR
datetime(r.expires_at) > datetime($as_of)`, with `$as_of` set to the run start in
UTC. A malformed `expires_at` fails the projection, so the job writes nothing.

**Singleton communities.** The member count is `COUNT { MATCH (peer:<candidate
labels>) WHERE peer.<candidateprop> = candidate.<candidateprop> AND peer._tenant =
candidate._tenant } = 1`. Peers are counted only within the candidate's own tenant,
so another tenant sharing the id never makes a singleton look populated; a
candidate without `_tenant` counts no peer and keeps the legacy branches. It ORs into
the unknown branch of both the binary and the `soft_match` expressions, so a
singleton scores 0.5 even when the query names its community. A domain with no
declared candidate label gets no predicate. The count runs once per scored
candidate. It can use an index on the candidate label's community property when
one exists.

GDS API: the Cypher aggregation projection as documented in the GDS 2.6 manual
("Projecting graphs using Cypher"). Verified on GDS 2.6.2 with Neo4j 5.18.1
enterprise, the image CI uses. `nodeSimilarity` keeps its own native projection
(`engine/gds/node_similarity.py`) and is not changed by these flags.

Tests: `tests/unit/test_m2_gds_tenant_projection.py`,
`tests/integration/m2_gds/test_tenant_isolation.py`,
`tests/integration/m2_gds/test_evidence_filter.py`,
`tests/integration/m2_gds/test_communitymatch_measurement.py`.

## GDS qualified-evidence projection (LANE-D, 2026-12-20)

Lane D (relationship intelligence), EIE finding P-11, fix option B of
`docs/evidence/p11-p12-louvain-disposition.md`. Default `False`. With the flag off the
Louvain statements are byte-identical to before.

| Flag (env var) | Default | Behaviour when on | Behaviour when off |
|---|---|---|---|
| `gds_projection_qualified_evidence_enabled` (`GDS_PROJECTION_QUALIFIED_EVIDENCE_ENABLED`) | `false` | A `louvain` job runs on the Cypher projection. A relationship whose `polarity` is not `positive`, or whose `assertion_status` is not `observed`, is not projected. A relationship that carries neither property is projected as before. The job result carries `qualified_evidence: true`. | Negative, reported and inferred evidence are projected and shape communities. |

- **Predicates.** `engine.gds.scheduler.qualified_evidence_predicates` returns
  `(r.polarity IS NULL OR r.polarity = $qualified_polarity)` and
  `(r.assertion_status IS NULL OR r.assertion_status = $qualified_assertion_status)`.
  The two values are bound as parameters from `QUALIFIED_EVIDENCE_PARAMS`.
- **Why null passes.** Relationship evidence sync writes both properties on every
  edge it creates. An edge without them was written another way (child sync,
  taxonomy, a GDS job) and has no evidence state to judge.
- **Composition.** The flag routes to the same Cypher projection as
  `gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`
  and withdrawn-edge exclusion, and adds its predicates to theirs. Any subset works.
- **Scope.** Louvain, and a `nodeSimilarity` job when
  `gds_node_similarity_tenant_scoped_enabled` is on (next section). A database-wide
  `nodeSimilarity` run keeps its own projection (`engine/gds/node_similarity.py`).
  No edge is weighted.
- **Effect on stored values.** Turning it on changes which nodes share a
  `community_id` at the next run wherever negative, reported or inferred edges exist.

Tests: `tests/unit/test_louvain_scope_characterization.py`,
`tests/integration/m2_gds/test_qualified_evidence.py`,
`tests/unit/test_plasticos_relationship_mapping.py`,
`tests/integration/test_plasticos_relationship_intelligence.py`.
Evidence: `docs/evidence/lane-d-relationship-intelligence.md`.

## GDS tenant-scoped node similarity (LANE-D, 2026-12-20)

Lane D (facility similarity). Default `False`. With the flag off a `nodeSimilarity`
job runs the same six statements, in the same order, as before.

| Flag (env var) | Default | Behaviour when on | Behaviour when off |
|---|---|---|---|
| `gds_node_similarity_tenant_scoped_enabled` (`GDS_NODE_SIMILARITY_TENANT_SCOPED_ENABLED`) | `false` | A `nodeSimilarity` job runs once per tenant. Only nodes carrying that tenant's `_tenant` are compared; the swap deletes and writes that tenant's relationships only and stamps `_tenant` on each. This job's earlier relationships between two tenants, or to a node with no tenant, are deleted first. Needs `gds_node_similarity_enabled`. | One database-wide projection and swap: two nodes of different tenants that share neighbours are written as similar. |

- **Tenants.** The distinct string `_tenant` of the job's projected nodes, narrowed
  to the tenant allowlist when one is configured (`GDSScheduler._similarity_tenants`).
  A projected node with no string `_tenant` is counted in `unattributed_nodes` and is
  never a compared node.
- **Projection.** The Cypher projection Louvain uses
  (`louvain_projection_cypher(..., shared_targets=True)`): the source carries
  `_tenant = $tenant` and a relationship's own `_tenant`, when present, is that
  tenant. The target is not constrained. Child sync stamps a shared reference node
  with its last writer's tenant, and the target only identifies a neighbour:
  similarity between two of a tenant's nodes depends on their own relationships.
- **Evidence.** `gds_projection_evidence_filter_enabled`,
  `gds_projection_qualified_evidence_enabled` and withdrawn-edge exclusion add
  their predicates, as they do for Louvain. With the tenant flag off none of the
  three reaches a `nodeSimilarity` job, except withdrawn-edge exclusion, which
  keeps its existing database-wide projection.
- **Failure.** One tenant's failure leaves the others written: the job is
  `partial`, and `failed` when every tenant fails. A tenant's previous result
  survives a failure before its swap. Every projection is dropped.
- **Result.** `tenant_scoped`, `tenants`, `tenants_excluded`, `unattributed_nodes`,
  `unscoped_relationships_deleted`, `tenant_results`, `evidence_filter`, and
  `qualified_evidence` when that switch is on.
- **Consumers.** None. No gate or scoring dimension reads a similarity
  relationship; the output is offered as discovery targets.

Tests: `tests/unit/test_gds_node_similarity_tenant_scope.py`,
`tests/integration/test_gds_node_similarity_tenant_scope.py` (Neo4j + GDS, two tenants).

## Scoring compiler defaults (CEG scoring audit L7)

Operator decisions 2026-11-26 ("go with recommendations"), rules Q1 and Q3.
Four switches in `engine/config/settings.py`, all default `True`; each one off
restores its legacy behaviour exactly. Tests:
`tests/unit/test_scoring_compiler_defaults.py` (compiled Cypher, both flag
states) and `tests/integration/test_scoring_compiler_defaults_real_graph.py`
(values through `handle_sync` + `handle_match` on Neo4j).

| Flag (env) | Item | On | Off (legacy) |
|---|---|---|---|
| `zero_weight_dimension_excluded_enabled` (`ZERO_WEIGHT_DIMENSION_EXCLUDED_ENABLED`) | SCR-01, rule Q1 | A dimension whose pre-learning weight (the request override for its `weightkey`, else its `defaultweight`) is 0 is excluded from the match like a dimension scoped to another direction: no score term, not in `dimension_scores`, `absent_sources` or `last_effective_weights`, and no learned-weight multiplier or penalty reaches it. The match weight-ceiling check still validates the request as supplied. A 0 weight removes the dimension from ranking only and never disables declared `decision_arbitration` (CEG-R02): a 0-weight dimension an enabled arbitration constraint or Pareto objective names stays compiled and projected (its value reaches the hard / soft constraint and the Pareto front, and its absent-source term is kept) with no score term and no learned-weight multiplier or penalty | Compiled with coefficient 0; a learned weight below `penalty_threshold` turned that 0 into `-penalty_factor`, subtracting from a dimension the request had switched off |
| `absent_sources_compiler_resolution_enabled` (`ABSENT_SOURCES_COMPILER_RESOLUTION_ENABLED`) | SCR-07 | `absent_sources` tests the property each compiler reads, through the same resolution as the null-strategy guard: the defaulted `candidateprop` (`value`, `rate`, `price_per_unit`, `last_activity_date`), structural declarations, both geodecay coordinates, and weightedrate's confidence property. Only candidate-held sources are reported | Only a declared `candidateprop` was reported, so a defaulted property was never absent |
| `weightedrate_unknown_confidence_enabled` (`WEIGHTEDRATE_UNKNOWN_CONFIDENCE_ENABLED`) | SCR-08, rule Q3 | A missing confidence property (`queryprop`, else `confidence`) is unknown: under `null_strategy: zero` the dimension scores `defaultwhennull`; `inherit_prior` / `population_mean` substitute their fallback (the guard tests the confidence property beside the rate) | `coalesce(confidence, 1.0)`: an unknown confidence counted as full confidence |
| `scoring_explicit_numeric_defaults_enabled` (`SCORING_EXPLICIT_NUMERIC_DEFAULTS_ENABLED`) | SCR-09 | `decayconstant`, `minvalue` and `maxvalue` are read as declared (`x if x is not None else default`): an inverselinear range `[-10, 0]` keeps its 0. A lognormalized candidate value <= -1 (where `log(1 + x)` is undefined) is unknown: the null-strategy guard tests it beside the null, and under `zero` the dimension clamp reads the -Infinity / NaN as 0.0 | `x or default`: a declared 0 became the default; a value <= -1 reached `log` |
| `dimension_knownness_projection_enabled` (`DIMENSION_KNOWNNESS_PROJECTION_ENABLED`) | CEG-13 | The scoring WITH projects `<dim>__known` for every active and observed-only dimension, computed while its operands (traversal aliases included) are in scope, with the compiler's source resolution: a numeric source (and geodecay's longitude, weightedrate's confidence) is known when not null and not NaN, a temporal (temporalproximity) or categorical (communitymatch, preference_attention) one when not null; a dimension with no single stored source (customcypher, community_bridge) when its compiled value is a number. `handle_match` carries `{<dim>: <dim>__known}` through the per-candidate collapse as `dimension_known` on each row, for arbitration. Score values are unchanged | No knownness columns, no `dimension_known`; the Cypher is byte-identical to before |

**Load-time refusals (SCR-09).** Under `scoring_spec_strict_validation_enabled`
(the D3 strict-validation switch, scoring audit L2; read as on where a tree
does not declare it) `ScoringDimensionSpec` refuses `maxvalue <= 0` for
lognormalized, pricealignment and temporalproximity (a divisor or scale),
`decayconstant <= 0` for geodecay, and `minvalue >= maxvalue` for
inverselinear, with the compiler defaults 0 and 100 for an undeclared bound.
Each of those scales and bounds must also be finite: a `.nan` or `.inf`
`maxvalue`, `decayconstant`, `minvalue` is refused at load instead of failing
in the compiler. Every committed design and synthetic pack loads unchanged.

communitymatch's documented constants (0.5 for a null side, 0.2 for a
mismatch, §32) are unchanged.

## 38. Buyer line identity (G02)

`buyer_line_identity_enabled` (env `BUYER_LINE_IDENTITY_ENABLED`, default `True`).

A childsync may declare `edgeidentity`, `edgeproperties` and `fromrow`. On, each
item with a non-empty identity MERGEs its own relationship
(`MERGE (n)-[rel:TYPE {line_id: child_row.line_id}]->(c)`) and writes those
properties on the relationship. The child node stays the declared taxonomy:
edge properties are null-overridden out of its `SET`. A parent-row `fromrow`
key fills an item that omits it; a value on the item wins, including a blank.
An item with no identity keeps the unkeyed `MERGE (n)-[:TYPE]->(c)` and stores
no line properties. A traversal gate's `edgepredicates` (`equals` literal or
`present`) are AND-ed inside the same `EXISTS` as the target-node comparison,
so polymer, direction and form are one line. Labels pass `sanitize_label()`;
literal operands are compiler parameters.

An edge predicate can also compare that same relationship with the request
([ADR-114](adr/ADR-114-edge-predicates-compare-with-the-request.md), DomainSpec
schema 2.1.0):

| Form | YAML | Passes when |
|---|---|---|
| Equal to a query field | `{property: form, equals_param: form}` | the field is null, or the property equals it |
| Query field within two bounds | `{property_min: mfi_min, property_max: mfi_max, contains_param: mfi}` | the field is null, or it is at or above the lower bound and at or below the upper bound; a null bound is open |

A null query field never excludes a candidate, whatever the gate's
`nullbehavior`: it is guarded inside its own clause and is not a gate operand.
It is reported in `query_evidence_gaps` like any other null request field. A
relationship whose `equals_param` property is null matches no given value. The
parameter must be a declared `queryschema` field and the properties must be
declared on the edge; the two bounds and their query field must be `int` or
`float`. Prohibited factors are checked against every property and field an edge
predicate names. No separate flag: a pack that declares neither form compiles to
the same Cypher as before, so declaring one in a pack is the switch.

Off: the relationship is unkeyed, `fromrow` keys are undeclared, and
`edgepredicates` are not compiled. PlasticOS 1.6.0 declares this on
`PROCESSES` for `supply_opportunity_to_buyer_facility`: direction `in` and a
non-empty form, on the same relationship as the polymer.

PlasticOS 1.8.0 also stores `mfi_min`, `mfi_max`, `density_min` and
`density_max` on that relationship and adds `line_specification_gate` after the
unchanged `polymer_capability_gate`. The new gate repeats polymer, direction and
form-present, then compares the load's optional `form`, `mfi` and `density` with
that same line, so a candidate never matches by mixing two lines. A candidate
that passes the first gate and fails the second accepts the polymer but not this
load.

Tests: `tests/unit/test_buyer_line_identity.py`,
`tests/unit/test_edge_predicate_params.py`,
`tests/unit/test_plasticos_pack_line_specification.py`,
`tests/integration/test_line_specification_match.py`.

## 38a. Second-audit scoring fixes (L8, 2026-11-26)

Operator decision 2026-11-26 ("go with recommendations"). Each flag ships on (a
correctness fix); off restores the behaviour before the fix.

| Flag (env var) | Default | Finding | On | Off |
|---|---|---|---|---|
| `score_malformed_evidence_abstention_enabled` (`SCORE_MALFORMED_EVIDENCE_ABSTENTION_ENABLED`) | `true` | SCR-06 | `GraphEvidenceBinding.read` reports every stamped evidence edge it cannot turn into an observation in `EvidenceRead.malformed`, with its identity (`relationship_type`, and `evidence_ref` when it is a non-empty string, else unknown). `score_cohort` then abstains an entity with detail `malformed_evidence` (reason `insufficient_evidence`, `score: null`) when its only evidence is malformed, or when a malformed edge may share an identity with a readable one (same identity under `evidence_identity_per_type_enabled`; an unknown ref may be any identity of its relationship type, or any at all under ref-only identity). A malformed edge under its own identity is counted and the entity scores on its readable evidence. When the read reports any malformed edge, every entity in the result carries `malformed_evidence_count`. The same flag covers two read failures (third audit). CEG-A04: an outage the driver translated into the engine's `ExecutionError` (a transaction timeout, with the neo4j error as `__cause__`) is recognised through its cause chain, so the score is `blocked`; only an `ExecutionError` whose cause is itself an outage counts, and one caused by bad Cypher, a type or an authorization error still propagates. CEG-A08: a `source_revision` that is not a string (a foreign writer's list) is unknown, so the cohort's revision is `null` instead of the read failing on an unhashable value. Live through `handle_score_remote` (behind `REMOTE_SCORE_ENABLED`) | The edge is skipped with a warning: an entity whose only evidence is malformed reads as `no_evidence`, and a valid edge scores although an unreadable one may be the same evidence. A translated timeout raises `ExecutionError` out of the score; a list `source_revision` fails the read with `TypeError` |
| `feedback_per_class_minimum_enabled` (`FEEDBACK_PER_CLASS_MINIMUM_ENABLED`) with `feedback_min_samples_per_class` (`FEEDBACK_MIN_SAMPLES_PER_CLASS`, default `5`, `>= 1`) | `true` | SCR-13 | `OutcomeFeedback.compute_feedback` (admin `score_feedback`, over outcomes `handle_outcomes` recorded) proposes a nudge for a dimension only when each class (success and failure) holds at least the minimum of scored outcomes. A dimension below it is reported with `positive_count` / `negative_count` and no nudge; the result names `min_samples_per_class` and, with no proposal, says so. `MIN_OUTCOMES` (10 in total) still applies first | One scored outcome per class is enough: nine successes and one failure produce a weight proposal |
| `hop_trust_neutral_uninformative_enabled` (`HOP_TRUST_NEUTRAL_UNINFORMATIVE_ENABLED`) | `true` | SCR-05 | `hop_trust_from_entry` maps PENDING, DELEGATED and unknown statuses to `TRUST_NEUTRAL = 0.5`, the value `bayesian_update`'s symmetric likelihood treats as uninformative, and the timeout penalty degrades a completed hop down to it (25 s of a 30 s timeout: 0.65; at the timeout: 0.5). Dormant: no engine caller | `TRUST_NEUTRAL_LEGACY = 0.60`, which raises every belief it updates (0.5 becomes 0.6) |
| `importance_strict_inputs_enabled` (`IMPORTANCE_STRICT_INPUTS_ENABLED`) | `true` | SCR-11 | `ImportanceScorer.compute` raises `ValueError` for a vertex absent from `visit_counts`, as its docstring always said; `compile_importance_cypher` scores `default_when_null` when `$total_visits` is null or `<= 0` instead of dividing by it. Dormant: no engine caller | An unknown vertex scores 0.0; the Cypher divides by `$total_visits` unguarded |

SCR-11 docstrings (no flag): `engine/scoring/helpfulness.py` and
`engine/scoring/importance.py` now state that they are dormant — no
`ComputationType` dispatches to them, nothing imports them, and no engine code
writes the `similarity_score` / `visit_count_normalized` / `visit_count`
properties they read. The `IMPORTANCE_BLOB` pin in
`tests/unit/test_score_numeric_lifecycle.py` moves with the file.

Tests: `tests/unit/test_score_malformed_evidence.py`,
`tests/integration/test_score_malformed_evidence.py`,
`tests/unit/test_score_outage_and_revision.py`,
`tests/integration/test_score_outage_and_revision.py`,
`tests/unit/test_feedback_per_class_minimum.py`,
`tests/integration/test_feedback_per_class_minimum.py`,
`tests/unit/test_hop_trust_neutral.py`,
`tests/unit/test_importance.py`.

## 39. Value provenance precedence (#351 revision, 2026-11-24)

`sync_provenance_precedence_enabled` (env `SYNC_PROVENANCE_PRECEDENCE_ENABLED`,
default `False`; the EIE-CEG rail enables it for its test tenants; requires
`sync_declared_projection_enabled`).

Naming (EIE #419): a node row field `F` is declared beside
`F_provenance: enum[observed|enriched]`; a childsync item declares one
item-level `provenance`, stored on the line edge or child node that receives
it. Identity keys are never governed. Undeclared fields and items stay legacy
(byte-identical Cypher) with the flag on.

On, the sync `SET` keeps a stored value when the incoming one is null, or is
`enriched` (an absent provenance value counts as `enriched`) while the stored
provenance is `observed`; otherwise it writes the value and its provenance
(an item's `provenance` moves only when the item writes a value). Covers node
`SET`, `fieldsupdated`, child nodes and keyed line edges; values bind as
`$provenance_observed` / `$provenance_enriched`. Admission withholds malformed
declarations (`engine/sync/row_contract.py`). Off: last write wins.

Stale-write guard (EIE #419 rule 6): a node sync target that declares
`sync_version: int` takes a per-subject, strictly increasing version on each
row. With the flag on, the statement locks the node (`SET n._tenant`), compares
`row.node.sync_version` with the stored one and runs the whole row write (node,
taxonomy, childsync) in a unit `CALL` subquery only when it is not lower. Equal
is an idempotent replay, lower is refused whole and counted as `stale_count` in
the ack (not an error). With the flag on, a versioned endpoint refuses (ingress) a
row without a non-null integer `sync_version`, whether or not
`sync_row_type_validation_enabled` is on, and the write never clears a
stored version. Rows compare per row, so a later row of the same batch sees an
earlier one's write.
Undeclared: today's statement. Tests: `tests/unit/test_sync_version_guard.py`,
`tests/integration/test_sync_version_guard.py`.

Tests: `tests/unit/test_sync_provenance.py`,
`tests/integration/test_sync_provenance_precedence.py`.

### Two writers on buyer lines (L5, 2026-11-30)

`sync_writer_scoped_line_delete_enabled` (env
`SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED`, default `False`; operator D14,
FROZEN two-writer contract v1). Requires `sync_provenance_precedence_enabled`,
`sync_declared_projection_enabled`, `buyer_line_identity_enabled` and
`ingress_packet_audit_enabled`; settings refuse to start otherwise, and the
generator refuses at runtime.

Applies to a node sync target that declares the writer marker
`line_provenance: enum[observed|enriched]` (a row property, never a companion
and never stored on the node). The system of record sends `observed` with an
`observed` companion for every governed value it sends; the enrichment writer
sends `enriched`. Each line item carries `line_id` and a `provenance` equal to
the row's `line_provenance`. On, per row:

* **List semantics.** An omitted or null line list touches no line; `[]`
  removes every keyed line of the row's provenance; a list upserts its items
  and removes the row's own keyed lines it does not name. Legacy unlabelled
  keyed lines count as `observed` (D10). Unkeyed links are never removed.
* **Values.** Enriched never overwrites a non-null value on an observed line or
  under an observed companion; it fills a null one, and the line stays
  `observed` (F-L5-1). A line the MERGE creates is stamped with its incoming
  provenance.
* **Versions.** The stale-write guard compares `sync_version` with the
  writer's own stored version, `sync_version_observed` or
  `sync_version_enriched` (F-L5-2, D11); the shared `sync_version` is left as
  stored. On the first write under the flag an absent `sync_version_observed`
  is seeded from the legacy shared `sync_version` (the previous single writer
  was the system of record); `sync_version_enriched` starts absent (never
  stale) (master decision A1.1 (3)). Rows apply in batch position: two rows
  for one node id in a batch are two sequential writes, the later judged
  against what the earlier stored.
* **Admission.** A malformed row is refused whole (nothing written) and the
  other rows proceed: `line_provenance_absent`, `line_provenance_invalid`,
  `line_provenance_mismatch`, `item_provenance_absent`, `line_id_absent`,
  `node_provenance_not_observed` (and the A1 reasons below). An enriched row
  that sends any `X_provenance: observed` is refused `line_provenance_mismatch`:
  only the system of record asserts an observed value (master decision A1.1
  (2)). Admission runs before the D-13 ref-namespace check, which then sees
  only admitted rows. A non-`UNWINDMERGE` endpoint declaring the marker is an
  admission defect, and so is a marked target that declares no int
  `sync_version`.
* **Writer attestation (A1, Gate DG2 = C).** Gate keeps the payload opaque and
  attests the caller only through the re-signed packet's
  `provenance.original_source_node`. The chassis binds that node from the
  SDK-verified ingress packet (`chassis/handler_registration.py`) into the
  engine accessor `engine/sync/writer_context.py`; the admission checks every
  row's `line_provenance` against `sync_writer_node_provenance` (env
  `SYNC_WRITER_NODE_PROVENANCE`, JSON; empty in code: it is deployment identity,
  never domain vocabulary (ADR-112), so an unset map fails closed; values other
  than observed/enriched, or a key with surrounding whitespace, refuse
  start-up). A mapped node declaring
  the other value: `line_provenance_not_permitted_for_node`. No verified node,
  or one absent from the map: every row `writer_node_unmapped`, nothing written.
* **Ack.** The sync result keeps `status`, `entity_type`, `synced_count`,
  `stale_count` and `rejected_count`, and adds `ack_schema:
  l9.ceg.sync-ack/v1`, `rows` (refused, then `stale` with
  `stale_sync_version` and both versions; at most 100), `rows_truncated` and
  `lines` (`upserted`, `removed_stale`, `retained_foreign`, `retained_legacy`,
  `unkeyed_skipped`).

Off: today's Cypher, byte for byte. That restores today's statements, not the
state they expect, so turning the flag off after writers have used it is **not
a safe in-place rollback**: the shared `sync_version` stopped advancing (the
legacy guard reads it), and today's delete removes every keyed line absent from
a list, including the other writer's. Supported procedure, in order:

1. Pause both writers, and do not start step 2 until every writer-scoped
   write already accepted has committed or failed.
2. While both stay paused, lift the shared watermark to the observed one on
   every node the flag wrote: `sync_version` to the greater of `sync_version`
   and `sync_version_observed` (never `sync_version_enriched`). The legacy guard
   reads only the shared value, which stopped advancing under the flag; without
   this a delayed observed snapshot the flag would refuse passes the legacy
   guard and replaces newer lines. A fresh observed version above it still
   passes.
3. Stop every producer sending `line_provenance`, and publish a
   legacy-compatible pack that no longer declares the `line_provenance` marker.
   Keep sending item-level `provenance: observed` from the system of record
   while `sync_provenance_precedence_enabled` stays on: legacy precedence still
   reads it, and an unlabelled update counts as enriched and cannot overwrite
   an observed line value. With the flag off a pack declaring the marker is
   refused at admission (`provenance_defects`), so turning the flag off first
   would withhold the pack.
4. Keep the enrichment writer paused for good: today's delete removes every
   keyed line absent from an observed list, so its lines would be deleted by
   the next observed list.
5. Turn the flag off and resume the system of record.

Re-enabling after writes made with the flag off is **not supported as is**:
the per-writer watermarks do not reset. `sync_version_observed` keeps its value
from before the rollback while the legacy writes advanced only the shared
`sync_version`, and the first-activation seed applies only while
`sync_version_observed` is absent; `sync_version_enriched` likewise keeps its
old value. Before re-enabling, reconcile both on every affected node against
the writers' authoritative sequences (at least `sync_version_observed` set to
the shared `sync_version` the legacy writes reached, and
`sync_version_enriched` to the enrichment writer's last applied sequence or
removed), with both writers paused.
Activation: the observed watermark is the stored `sync_version_observed`, else
the legacy shared `sync_version`, so a delayed pre-activation observed snapshot
is stale; the enriched writer starts with no version. Set
`SYNC_WRITER_NODE_PROVENANCE` before turning the flag on.
`sync_writer_scoped_line_delete_enabled` also requires
`ingress_packet_audit_enabled`: the writer node is read from the verified
ingress packet only the packet-aware wrapper receives. Tests (land
in the stacked PRs on this one: #606 for the unit suite, #607 for the
witnesses): `tests/unit/test_sync_writer_scoped_delete.py`,
`tests/integration/test_two_writer_lines.py` (W1-W6, W5 concurrent).


### Valid flag combinations (D37, M-P22, l-p22-provenance-marker)

| `sync_provenance_precedence_enabled` | `sync_writer_scoped_line_delete_enabled` | `SYNC_WRITER_NODE_PROVENANCE` | Result |
|---|---|---|---|
| off | off | — | Valid (shipped default): last write wins, legacy stale-line delete, no provenance admission check. Startup unchanged. |
| on | on | set, every writer node mapped | Valid: the two-writer contract (also needs `sync_declared_projection_enabled`, `buyer_line_identity_enabled`, `ingress_packet_audit_enabled`, all default on). |
| on | off | — | Valid only while no **served** domain declares `line_provenance`. With one served, startup refuses (`LineProvenanceConfigurationError`, engine/boot.py), naming `sync_writer_scoped_line_delete_enabled` and the domains: the legacy stale-line delete matches stale lines by line identity alone and would remove the other writer's lines (witness: tests/integration/test_line_provenance_cross_writer_delete.py). |
| off | on | — | Invalid: startup refused (`WRITER_SCOPED_LINE_DELETE_REQUIRES`). |

"Served" means listed by the domain pack loader. In the on/off row the loader
already withholds a plain pack declaring `line_provenance` (admission reaches
`provenance_defects`), so such a pack is never served or synced and startup is
not refused for it. `UNVALIDATED_DOMAIN_PACKS_ENABLED=true` skips that
admission check and serves the pack; that is the case startup now refuses. The
check runs in `GraphLifecycle.startup` right after `init_dependencies`, outside
the `init_schema_at_boot_enabled` step, and loads nothing under any other flag
combination. Pure rule: `line_provenance_configuration_defect` in
engine/config/settings.py. Tests: tests/unit/test_line_provenance_boot_check.py.

## 39a. Confidence flag is always a list (SCR-13 / L10, 2026-11-27)

`confidence_flag_list_enabled` (env `CONFIDENCE_FLAG_LIST_ENABLED`, default
`True`). Operator decision 2026-11-27.

`handle_match` runs the W2-03 confidence checks when `confidence_check_enabled`
is on, through one of two producers: `_annotate_weighted_confidence` in
`engine/handlers.py` (weighted monoculture, `monoculture_weighted_contribution`
on, the default) or `ConfidenceChecker.annotate_candidates` (raw values). Both
now write the annotation through `apply_confidence_flags` in
`engine/scoring/confidence.py`, so they cannot drift apart again.

| | `confidence_flag` | `confidence_detail` |
|---|---|---|
| On, no check fired | `[]` | absent |
| On, one check fired | `["monoculture"]` or `["low_dimensional_agreement"]` | present |
| On, both fired | `["monoculture", "low_dimensional_agreement"]` | present |
| Off | absent / bare string / two-element list | as on |
| `confidence_check_enabled` off (either setting) | absent | absent |

The published contract is array-only: `contracts/payloads/match-response.schema.yaml`
and the native `MatchCandidate` model (`engine/models/payloads.py`,
`list[str] | None`, values limited to the vocabulary below and unique) both
reject a bare string. Three states (CEG-16): the confidence stage ran and found
nothing → `[]`; it ran and flagged → `[x]` / `[x, y]`; it did not run
(`confidence_check_enabled` off) → the field is absent. The native model never
defaults a missing field to `[]`, and serializes `None` as no field at all.
Setting the flag off restores the pre-contract legacy shape, which is outside the
published contract; use it only as an emergency rollback for a consumer that has
not moved to the list.

Order is fixed: monoculture before low dimensional agreement. The vocabulary
(`monoculture`, `low_dimensional_agreement`, `ensemble_divergence`) and the
thresholds are unchanged; `ensemble_divergence` is in the vocabulary but no
match producer emits it today. When the checks are off the key stays absent,
because `[]` asserts "checked, nothing found".

Consumers: Enrichment.Inference.Engine has no code consumer of the field
(checked by the campaign coordinator). The Odoo mapper cannot be verified from
this repository's session; a consumer
that compared the field with a string must read list membership instead.

Tests: `tests/unit/test_confidence_flag_list.py`,
`tests/unit/test_confidence_flag_contract.py`,
`tests/integration/test_match_confidence_flag_list.py`.

## 39b. Enriched extension capture (L10, FROZEN two-writer addendum A2, D18-D22)

Contract: `docs/campaigns/last-mile-11-30-26/contracts/two-writer-contract-v1-A2.md`
(on top of the frozen v1 + A1 + A1.1 and §39); decisions D18-D22.

| Flag (env var) | Default | Behaviour when on | Behaviour when off |
|---|---|---|---|
| `sync_enriched_extension_capture_enabled` (`SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED`) | `false` (until proven) | Requires `sync_writer_scoped_line_delete_enabled` (refuses to start otherwise). On a target under the two-writer contract: a key an **enriched** row or keyed line item carries that the pack does not declare is captured as `xenr_<name>` on the same node (row) or line edge (item), with `xenr_<name>_provenance = "enriched"` and, when sent, `<name>_confidence` as `xenr_<name>_confidence`; an **observed** row never captures (its undeclared keys and any `X_confidence` are dropped and counted in `undeclared_properties`, as before). An enriched declared value's `X_confidence` is stored beside it on the node, line edge or (non-static) child node and moves with it: written only when X is written (null when none is sent), kept when X is kept by precedence, removed when an observed value replaces X. Omitted = no change; an explicit null never clears a captured value. Bounds (D21): at most 32 extension keys per row and per line item; a value is a scalar (string, bool, 64-bit int, finite float) or a homogeneous list of scalars of at most 4 KiB (a string's UTF-8 bytes, a list's compact JSON); a name matches `^[a-z][a-z0-9_]{0,63}$` and does not start `xenr_`. A key named in the pack's `compliance.pii.fields` is never captured: the row is refused whole `extension_property_rejected`. A row breaking a bound is refused whole `extension_property_rejected`; an invalid confidence (not a finite number in [0, 1]) is refused whole `confidence_invalid`. The ack keeps `ack_schema` `l9.ceg.sync-ack/v1` and adds `ack_extensions` `l9.ceg.sync-ack/v1.1` and `extensions: {captured: {<key> or <field>[].<key>: count over written rows}, rejected_rows}`. Pack admission withholds a pack that declares an `xenr_` property or whose gate, scoring dimension or traversal names one. Admin `extensions_report` (D20, read-only) lists per writer-scoped target and keyed line edge each captured key, the entities carrying it, its value types and whether the served pack declares it; no value is returned | Today's sync: undeclared keys dropped and counted; the generated Cypher is byte-identical to main (`tests/unit/test_extension_capture.py`); `extensions_report` answers `disabled`; admission unchanged |
| `sync_extension_promotion_enabled` (`SYNC_EXTENSION_PROMOTION_ENABLED`) | `true` (effective only with capture on) | D22: each sync of a node (or keyed line) copies a captured `xenr_<p>` into the declared property `p` where `p` is null — its confidence and the enriched label with it (`p_provenance = "enriched"`, so a promoted value keeps the enriched label) — then removes the `xenr_` copy (also when `p` already held a value, which is kept with its label). When the pack declares its own `p_provenance` for an ungoverned `p`, that property keeps its value and `xenr_<p>_provenance` stays as the label | Captured values stay as `xenr_` until promotion is turned on |

Never scored: `tests/contracts/test_extension_never_scored.py` compiles every
admitted pack's gate, scoring and traversal Cypher with capture on and asserts
no `xenr_`. Admission also withholds a pack whose Cypher fragment reads every
property of an entity (`keys()`, `properties()`), since captures would be
included. The report lists at most 100 keys per scope (`truncated: true` when a
scope held more). With promotion on, a taxonomy link reads the stored value, so
a promoted taxonomy code links. An explicit null that clears an ungoverned value
clears its `X_confidence`; a declared property named like a companion
(`quality_confidence` beside `quality`) keeps its own value.

The L10 stack lands bottom-up (#616 engine, #617 tool, #618 unit + contract
tests, #614 integration witnesses). From #617 on,
`tools/propose_pack_extension.py --report <extensions_report.json>` prints the
declarations a reviewer would add (never an `xenr_` name, never a value).

Tests (#618 and #614): `tests/unit/test_extension_capture.py`,
`tests/integration/test_extension_capture.py` (Neo4j 5.18 Enterprise, incl. 24
concurrent enriched + observed rounds), `tests/contracts/test_extension_never_scored.py`.

## 39c. Unlive two-writer contract refusal (operator decision M16, 2026-12-01)

`sync_unlive_contract_refusal_enabled` (env `SYNC_UNLIVE_CONTRACT_REFUSAL_ENABLED`,
default **`True`**; operator decision M16 = BOTH, "with CEG's new flag on by
default").

**Why.** While `sync_provenance_precedence_enabled` is off the two-writer
contract (§39) is not live: node sync is last write wins, so an enriched value
from the enrichment writer overwrites an observed one from the system of
record, and an enriched keyed line list replaces the observed lines.

**Semantics.** With the flag on **and** precedence off, `handle_sync` refuses
the **whole** batch when any row carries enriched provenance:

* `line_provenance == "enriched"`, or
* any `<X>_provenance == "enriched"`, or
* any keyed or unkeyed line item `provenance == "enriched"` (an item of a list
  field).

The test is exact equality with the string `"enriched"`: `None`, `1`,
`"ENRICHED"` and any other casing or type are not enriched and are left to the
existing validation. A non-mapping row has no marker and falls through to it.
The refusal runs after the endpoint is resolved and before two-writer
admission, the D-13 namespace check, the D-9 association check, the typed row
check, compliance and audit recording, causal edge validation, inference
obligations and every `GraphDriver` call: nothing is recorded or written. It is
an exception, never a `rows[]` refusal: there is no partial ack, and an accepted
batch's result (ack fields included) is unchanged.

The message is
`Sync refused, nothing written: two_writer_contract_not_live: row <i> carries enriched provenance (<where>)`,
where `<i>` is the first enriched row's index and `<where>` is `line_provenance`,
`<X>_provenance` or `<field>[<n>].provenance`; it names no value. The exception
carries `action="sync"` and the tenant.

**Frozen class name.** `TwoWriterContractNotLiveError` (a `ValidationError`, in
`engine/handlers.py`) is a contract with EIE: the SDK failure packet carries the
class name as `payload["error"]` (the reason code reaches the message only with
`expose_internal_errors`), and EIE's retry carve-out matches that name (a
refused intent is otherwise retried 8 times). The class defines no `problem`
attribute, which would replace the class name in the packet. A rename, alias or
subclass is a contract change.

**Who is refused now.** Under the shipped defaults (precedence off), every
enrichment-writer row: EIE's rows carry `line_provenance: enriched` or enriched
companions. Observed rows (the system of record) and unmarked legacy rows are
written exactly as before.

**Unchanged.** With precedence on, the flag changes nothing (§39 resolves
precedence in Cypher). With the flag off, behaviour is byte-identical to before.

Tests: `tests/unit/test_unlive_contract_refusal.py`,
`tests/integration/test_unlive_contract_refusal.py`;
the flag-off witnesses `test_precedence_off_and_refusal_off_keeps_last_write_wins`
(`tests/integration/test_sync_provenance_precedence.py`) and
`test_flag_off_keeps_todays_delete_and_ack` (`tests/integration/test_two_writer_lines.py`).

## 39d. Taxonomy edges to an absent target (F-S4-6, CEG-DOMAIN-NEUTRAL-DOGFOOD)

`sync_taxonomy_unlinked_report_enabled` (env `SYNC_TAXONOMY_UNLINKED_REPORT_ENABLED`, default
**`True`**) and `sync_taxonomy_missing_target_refused_enabled` (env
`SYNC_TAXONOMY_MISSING_TARGET_REFUSED_ENABLED`, default **`False`**).

**Why.** A node sync links each declared taxonomy edge with an `OPTIONAL MATCH` on the target node
(`engine/sync/generator.py`, `_taxonomy_clauses`). When the target does not exist yet, the edge is
not written, and nothing said so: the batch still reported plain success. The S4 verification
found interventions synced before their objective, with no `ADVANCES` edge written and `match`
returning no row
(`docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4-RESULT.md:189`). A later sync
of the target does not repair the link.

**Reporting (`sync_taxonomy_unlinked_report_enabled`, ships on).** Before the write, `handle_sync` runs one read-only statement per
taxonomy edge (`SyncGenerator.taxonomy_target_probes`) over the exact `$batch` the write reads,
and looks the target up exactly as the write does. The result gains
`taxonomy_unlinked: {<EDGE_TYPE>: <count>}`, naming the edges not written, only when a count is
non-zero. A row whose taxonomy field is null or absent names no target and is not counted. The
count is of what the row sends: a provenance-governed field that keeps its stored value, or a row
refused as stale, may link differently. An endpoint without taxonomy edges sends no extra query.
A failed check never blocks the write while refusal is off: the batch is written and the result
gains `taxonomy_unlinked_unavailable: true` (the report is unknown, not zero). With refusal on, a
failed check is an `ExecutionError`, and nothing is written.

**Refusal (flag on).** When any count is non-zero, the batch is refused before anything is
written, with `ValidationError`
`Sync refused, nothing written: taxonomy edge targets do not exist (<EDGE>=<n>, ...); sync the target nodes first`.
Sync the targets first, then the batch.

**Off.** With both flags off, no check runs and the sync path is exactly the previous one. With
only the report on, the write and its Cypher are unchanged and only the `taxonomy_unlinked`
report is added. The refusal flag runs the checks whatever the report flag says.
Witness: `tests/integration/test_sync_taxonomy_target_missing.py` (l9-org pack, real Neo4j).

## 39e. A row that can only update

`sync_incomplete_row_update_only_enabled` (env `SYNC_INCOMPLETE_ROW_UPDATE_ONLY_ENABLED`, default
**`True`**).

**Why.** The system of record retires an entity by sending its id and an empty line list. An
`UNWINDMERGE` sync creates a missing node, and a node without a property its pack marks `required`
is refused by the database (`init_schema`, Enterprise). One retired entity the graph does not hold
therefore failed every row sent with it, on every retry.

**On.** A row that omits a property its pack requires and the tenant database enforces (an existence
constraint or a node key) updates the node when the graph holds it, or when an earlier row of the
batch creates it. Otherwise it is left out of the write: no node is created and the other rows are
written. `unmatched_count` counts these rows, and they are part of `synced_count`, because the sender
has nothing left to do. The rule holds on every write path.

**Without the constraint.** On Community Edition, or with `init_schema` never run, the database accepts
a node without the property. Nothing changes there: the row creates a bare node, with no line, which
can't match, and `unmatched_count` is absent.

Still failing the batch as before: a row that states a required property as null, a row without an
id, and an enriched row (`line_provenance`, an `X_provenance` or an item `provenance` of `enriched`).
The enrichment writer must not read values the graph never stored as delivered.

**Cost.** Two short statements before the write, only when the batch holds such a row: the label's
constraints, then `SyncGenerator.absent_ids_query`. The write statement is unchanged. When the
constraints cannot be read, every row goes to the write, as with the flag off.

**Concurrency.** Over a unique id (`init_schema` at boot) the check waits for a creation another
transaction has not committed, then updates that node. A creation that starts after the check is
ordered after the retirement: the retirement left no version behind, so even an older row creates the
entity then, and its sender's next row for the entity settles it. A node deleted between the check
and the write fails the batch as before; the retry settles it.

The check asks for one id per transaction, so it holds no id while it waits for another and cannot
deadlock with a creation.

**Off.** No check runs, and such a row fails its batch.
Witness: `tests/integration/test_sync_incomplete_row_update_only.py` (synthneutral pack, real Neo4j).

## Resolution on the declared identity (CEG-NATIVE-CLOSURE-001, A1 / L-RES)

| Flag (env var) | Default | Origin | Behaviour when on | Behaviour when off |
|---|---|---|---|---|
| `resolution_prefilter_recall_enabled` (`RESOLUTION_PREFILTER_RECALL_ENABLED`) | `true` | CEG-NATIVE-CLOSURE-001 F03 | `SimilarityScorer._find_property_candidates` admits a candidate sharing **any** declared `semantic_registry.comparison_properties` value (source value non-null), never a node without the label's declared id, and orders the capped read by shared-value count DESC then id ASC, so the `max_candidates` subset and tied results do not depend on insertion order. Only reachable when a domain enables `semantic_registry` | The previous prefilter: the first comparison property only, no ordering (still on the declared id property) |

Under the existing flags the change also does the following.
- **Declared ids** (`spec_declared_candidate_id`): every scorer and resolver query uses the label's declared id property. Ids keep their stored type.
- **Outcome label** (`resolution_behavioral_label_scoped`): behavioral similarity reads `feedbackloop.outcome_node_label`. A domain that declares none contributes 0.0 and reads nothing.
- **Verified path** (`entity_resolution_merge_integrity`):
  - Already-resolved nodes are excluded before `LIMIT` on both prefilter paths.
  - `_merge_resolution` write-locks both endpoints in `elementId` order, by writing a per-call token to `ceg:resolution-lock` and then writing the prior value back, so any stored value under that key is unchanged. It then checks eligibility again before the `MERGE`, so concurrent resolutions never give one source two canonicals.

Tests: `tests/unit/test_resolver.py` and `tests/integration/test_resolution_native_identity.py`.

## Trace-root continuity (CEG #441, operator decision D4)

| Flag (env var) | Default | Origin | Behaviour when on | Behaviour when off |
|---|---|---|---|---|
| `trace_root_continuity_enabled` (`TRACE_ROOT_CONTINUITY_ENABLED`) | `true` | CEG #441 / D4 | CEG never starts a second root trace. With `ingress_packet_audit_enabled=false` the SDK audit wrapper takes the packet-aware `(tenant, payload, packet)` form and its reconstructed request carries the inbound packet's `trace_id`. The legacy `POST /v1/execute` route takes the body `trace_id`, then the `X-Trace-ID` header, then the trace-id of a valid W3C `traceparent` (version `ff`, an all-zero trace-id or parent-id, or a malformed header is ignored; a version above `00` may carry extra `-`-prefixed fields, which are ignored); only when the caller supplies none does it assign a `trace_<12 hex>` root, logged at INFO. The route returns the trace it executed under in the `X-Trace-ID` response header, on error responses too (the token-tenant 403 included, which still precedes engine execution); a body `trace_id` that is not printable ASCII, that has leading or trailing whitespace, or that is longer than 256 characters, reaches the engine unchanged but is not echoed. With `cors_origins` set, `X-Trace-ID` is listed in `Access-Control-Expose-Headers` so browser callers can read it | The reconstructed request starts a fresh uuid4 root; `/v1/execute` uses the body `trace_id` or mints `trace_<12 hex>`, ignores trace headers, and sets no `X-Trace-ID` header |

Read at handler registration for the SDK path (as `ingress_packet_audit_enabled`)
and per request for `/v1/execute`. With `ingress_packet_audit_enabled=true` the
audited request is Gate's ingress packet itself (§19) and this flag changes nothing.
`/v1/health`'s `health_<8 hex>` id is a probe id, not request correlation, and is
unchanged.

Scope: root continuity only. Span emission and export stay the open known gap
`observability/otel-traces.yaml`, owned by the planned org telemetry node; this
flag adds no OpenTelemetry dependency, tracer or exporter and leaves the
TransportPacket wire shape unchanged.

Tests: `tests/unit/test_trace_root_continuity.py`.

## Relationship-evidence withdrawal (M2-L9, contract v1, CEG side)

| Flag (env var) | Default | Origin | Behaviour when on | Behaviour when off |
|---|---|---|---|---|
| `relationship_withdrawal_enabled` (`RELATIONSHIP_WITHDRAWAL_ENABLED`) | `false` | CEG-M2B-EVIDENCE-INTEGRITY M2-L9; CEG implementation of contract v1 (accepted by the CEG CTO for the CEG side; EIE ACCEPT-WITH-CHANGES recorded 2026-12-05 in EIE N21_CONTRACT_V1_ACCEPTANCE.md @ `079566f7` (EIE #558, merged as EIE main `eae69ce6bb1b5cdbb13c29fff8f54d112e6f8ce4`): D-1, D-5 accepted as implemented, D-2..D-4 EIE-side changes on EIE #548, activation order CEG flag before EIE flag) | A relationship sync row may carry `evidence_version` (int ≥ 0) and `op` (`assert` \| `withdraw`). A withdrawal row is `{relationship_type, evidence_ref, from_id, to_id, evidence_version, op: "withdraw", reason}`; `reason` is `facility_deactivated`, `partner_merged`, `partner_archived`, `facility_flag_changed` or `source_invalidated`. A row whose new keys are malformed is refused alone (`withdrawal_row_invalid`). A strictly newer withdrawal sets `_withdrawn`, `_withdrawn_version`, `_withdrawn_reason`, `_withdrawn_at` and `evidence_version` on that one `(_tenant, type, evidence_ref)` edge; nothing is deleted. A strictly newer re-assertion of the same evidence clears them (`reinstated`). The verified writer node is stamped as `_asserted_by` when an edge is created; where one is recorded, only that writer may change the edge (`withdrawal_not_owner`). Every row gets one outcome in `relationship_rows` (`ceg.relationship_withdrawal_ack.v1`). `GraphEvidenceBinding` reads `_withdrawn` and `graph_evidence_priority_v1` never qualifies a withdrawn observation | The new keys are unknown keys and refuse the batch as today; nothing is stamped, the ack is today's, and scoring does not read `_withdrawn` |

Outcomes: `created`, `replayed`, `version_advanced`, `reinstated`,
`assertion_not_newer`, `withdrawn`, `withdrawal_not_newer`,
`withdrawal_evidence_not_found`, `withdrawal_not_owner`, `stale_evidence_version`,
`withdrawal_row_invalid`. An assertion whose evidence differs from the stored edge
beyond its version still refuses the whole batch. An edge recorded without a
version orders before every version. `expires_at` is unchanged: expiry is not
withdrawal.

Readers that traverse spec-declared edge types without reading the evidence schema
skip a withdrawn edge only under `withdrawn_edges_excluded_enabled` (below), the GDS
projections and jobs (M2-L9 step 4) included.

### Domain settings (DOMAIN-SETTINGS, `DOMAIN_SETTING_OVERRIDES`, default empty)

One process serves several domains, and one may need a setting before another is ready. `DOMAIN_SETTING_OVERRIDES` gives a domain its own values:

```json
{"<domain id>": {"RELATIONSHIP_WITHDRAWAL_ENABLED": true, "WITHDRAWN_EDGES_EXCLUDED_ENABLED": true}}
```

- **Closed list:** `RELATIONSHIP_WITHDRAWAL_ENABLED`, `WITHDRAWN_EDGES_EXCLUDED_ENABLED`,
  `SYNC_STALE_ROW_GUARD_ENABLED`, `MATCH_FACT_STATUS_ENABLED` and `SYNC_LINE_PROVENANCE_MARKER_ENABLED`, spelled like that.
- **Everything else keeps the process value:** a domain the map does not name, and a setting it does not name
  for a domain. A domain may also switch a setting off that is on for the process.
- **CEG refuses to start** on any other name, a value that is not JSON `true` or `false`, an empty or blank entry, and
  a domain id without a pack directory, and a domain or setting named twice. A pack that is there but withheld does not stop the other domains.
- **Dependencies hold per domain.** `WITHDRAWN_EDGES_EXCLUDED_ENABLED` needs `RELATIONSHIP_WITHDRAWAL_ENABLED`, and
  `SYNC_STALE_ROW_GUARD_ENABLED` needs the process's `SYNC_DECLARED_PROJECTION_ENABLED`, in the values the domain ends up with.
- **What a pack must declare stays as it is:** the stale row guard acts only on an endpoint with `staleguard: true`, fact
  status only with a `factstatus` block. Pack files and their digests do not change.

**Switch off:** take the domain out of the map (or the setting out of the domain) and restart; the process values apply
again. Nothing stored is deleted, and that matters for withdrawal: an edge marked `_withdrawn` stays marked, and with
`WITHDRAWN_EDGES_EXCLUDED_ENABLED` off the readers below count it again. To go back without counting ended facts, switch
that one off last.

**`SYNC_LINE_PROVENANCE_MARKER_ENABLED`** is on for every domain and can be switched off only for a named one. A pack may
declare `line_provenance` long before a second writer exists. With `SYNC_PROVENANCE_PRECEDENCE_ENABLED` and
`SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` on for the process, such a domain then refuses every row of a writer that is not in
`SYNC_WRITER_NODE_PROVENANCE`; with only the first on, its pack is not served. Switched off for the domain:

- The domain has one writer, and everything is as with both settings off: `line_provenance` is an ordinary optional field,
  the pack loads, unlabelled rows are written, nothing is ranked by provenance (node values and lines), and a row may come
  without `sync_version`. `enrich` leaves to sync what it leaves to it then.
- Extension capture, enriched withdrawal and the conflict marker do nothing there: they act on two-writer rows only.
- A row labelled `enriched`, as a whole or on one value, is refused. `SYNC_UNLIVE_CONTRACT_REFUSAL_ENABLED` does not switch
  this off for such a domain, because nothing else would stop the row.
- The domain's other settings work as before, `SYNC_STALE_ROW_GUARD_ENABLED` included.

Switch it on again once the domain's writers are in the map and send the label.

**In the code:** `engine/config/domain_settings.py` `domain_setting(name, domain_id)` is the only reader. It has no default
domain: a caller without one raises. `tests/architecture/test_withdrawn_reader_coverage.py` refuses a direct read of them.

### Withdrawn edges excluded (WITHDRAWN-READERS, `WITHDRAWN_EDGES_EXCLUDED_ENABLED`, default off)

`withdrawn_edges_excluded_enabled` is `False` by default, and the settings refuse it without
`relationship_withdrawal_enabled`: only the withdrawal contract marks an edge `_withdrawn`.
Without it, the match readers below traverse a withdrawn edge as if it were live, so an edge the
source withdrew still admits, excludes, binds and is cited.

With both on, each of these readers skips an edge whose `_withdrawn` is true, in Cypher
(`coalesce(r._withdrawn, false) = false`, or `all(...)` over every relationship of a bound path):

| Reader | Effect of a withdrawn edge |
|---|---|
| `type: traversal` gate (`EXISTS` subquery form) | no longer admits the candidate |
| `type: exclusion` gate | no longer excludes the candidate |
| traversal step (`traversal.steps`) | not matched: a required step drops the row, an optional step binds nulls and keeps it |
| gate blocking nodes (GATEDIAG) | a node reached only over it is not a blocking node |
| edge evidence refs (GR-EVREF), step and gate branches | its `evidence_ref` is not cited |
| dimension evidence paths (`evidence_edges.paths`) | a path over it cites nothing |
| `preference_attention` outcome history | takes no sample slot (filtered before `LIMIT`) |
| causal serializer (`match_explanation`) | a path over it is dropped before the `max_nodes` cut |
| causal attribution (`outcomes`, `attribution`) | a path over it attributes nothing |
| resolve degree (canonical choice, both forms) | adds nothing to an entity's degree |
| structural similarity (resolution) | a neighbour reached only over it is not shared |
| GDS Louvain projection | not projected; the job then uses the Cypher projection, which can test the mark (see below) |
| GDS nodeSimilarity projection | not projected, by the same rule |
| GDS co-occurrence, reinforcement, temporal recency (both writers), causal-chain scoring | not read from the job's `sourceedge` / causal types |

A strictly newer re-assertion removes the mark (`reinstated`), and the edge counts again. An edge
never withdrawn has no `_withdrawn` property and always passes.

The two GDS projections keep their native form until an edge they would read is withdrawn. Both forms
project the same graph, but Louvain groups it differently, so changing the form moves community ids, scores
and order. The job asks its own database whether an edge of the types it projects, between the labels it
projects, is withdrawn: once before the projection, and once over the finished one, because a withdrawal may
arrive in between. Only the answer "none" keeps the native form. A withdrawn edge, a failed question or an
unclear answer gives the Cypher form. Tenant scope, the evidence filter and qualified evidence need the Cypher
form in any case; nothing is asked then. The question reads each edge of those types until it finds a
withdrawn one: about 0.5 s per million edges when there is none, twice per run.

Mechanics: the readers bind reserved variables (`_wd` for a relationship, `_tp<i>` for a
traversal step's path, `_wx` inside `all(...)`). Each traversal step's filter is attached to its
own `MATCH` / `OPTIONAL MATCH`. When the C-21 rollback of row-scoped gates
(`gate_where_row_scope=false`) is on, a `WITH *` still separates the steps from the gate `WHERE`.

Not filtered:
- a `customcypher` scoring expression: it is pack-authored Cypher;
- the legacy `exists(...)` traversal predicate (`traversal_gate_exists_subquery=false`, the C-21
  rollback that Neo4j 5 cannot run);
- behavioral similarity (resolution): it reads only the outcome edges the `outcomes` handler
  writes, and relationship sync never marks an engine-written edge;
- `subgraph`, which already skips withdrawn edges;
- graph-evidence scoring, which already reads `_withdrawn`.

`preference_attention` is filtered all the same. Its history edges are engine-written, so the filter
is a no-op on them. It takes effect only when a pack names a relationship-synced edge type as its
`outcome_relation`.

Off (either flag), every query is byte-identical. Witness: `tests/unit/test_withdrawn_edges_excluded.py`
and `tests/unit/test_withdrawn_edges_excluded_gds.py` (goldens taken before each change),
`tests/integration/test_withdrawn_edges_excluded_real_graph.py` and
`tests/integration/m2_gds/test_withdrawn_edges.py` (a withdrawn relationship shapes no Louvain
community and is not in the nodeSimilarity projection until reinstated), and
`tests/integration/m2_gds/test_community_native.py` (with nothing withdrawn, the same groups, scores and order
as with the setting off).

Tests: `tests/unit/test_m2_relationship_withdrawal_contract.py`,
`tests/integration/m2_relationship_withdrawal/test_withdrawal_real_graph.py`.

## Stale row guard (STALE-ROW-GUARD, `SYNC_STALE_ROW_GUARD_ENABLED`, default off)

A node sync endpoint may declare `staleguard: true` when its node declares an int `sync_version`. With
`sync_stale_row_guard_enabled` on, a row whose `sync_version` is lower than the stored one changes nothing, an equal
one replays, and a row without a version is never stale. This is the comparison
`sync_provenance_precedence_enabled` already applies to every versioned node, taken alone and for that endpoint only:
no value precedence, and no version is demanded of a row. A skipped row is counted in `stale_count` and not in
`synced_count`.

A pack may not declare it on a relationship endpoint, whose rows are ordered by `evidence_version`, or on a node with
`line_provenance`, whose two writers have a guard of their own. Off, or not declared, the Cypher is byte-identical.
A node that declares `sync_version` falls under the older rule too: with `sync_provenance_precedence_enabled` on, every
row for it must carry a version.

Witnesses: `tests/unit/test_fact_status.py`, `tests/integration/test_l9_ops_currentness.py`.

## Match evidence gap fields (WP2.1, `MATCH_EVIDENCE_GAP_FIELDS_ENABLED`, default off)

| Feature | Flag | Default | Local `.env` | State |
|---|---|---|---|---|
| Match Evidence Gap Fields (WP2.1) | `MATCH_EVIDENCE_GAP_FIELDS_ENABLED` (`match_evidence_gap_fields_enabled`) | `False` | unset | inactive; on, each match row lists in `evidence_gaps` the stored candidate fields whose value is missing behind its `missing_evidence` dimensions and its gates, and the response lists once in `query_evidence_gaps` the request fields that resolved to null. Off: neither key, response byte-identical |

A match row's `missing_evidence` names scoring dimensions. A consumer that wants to research the
missing facts needs the stored fields behind them, and must not rebuild the scoring model to find
them. With the flag on:

| Key | Where | Holds |
|---|---|---|
| `evidence_gaps` | every row of `candidates` | the candidate fields missing for that row (`owner` `candidate`); `[]` when none |
| `query_evidence_gaps` | the response, beside `candidates` | the request fields that resolved to null (`owner` `query`), once for the match; `[]` when none |

Both lists are ordered by `priority_score`, highest first, then by `field` (an entry with no field last).
A request-side entry is a fact of the request, the same for every candidate, so no row repeats it.
Each entry, at either level:

| Key | Value |
|---|---|
| `field` | The property as the DomainSpec declares it. Null when a missing dimension has no stored candidate property at all (rows only). |
| `owner` | `candidate` in a row's `evidence_gaps`; `query` in `query_evidence_gaps`. |
| `node_label` | The label of that node: the direction's candidate label, or its query entity label. |
| `source` | `gate` when a gate reads the field, else `dimension`. |
| `source_ids` | The gate ids, then the scoring dimension names, that read the field. |
| `gate_critical` | `true` when a gate reads the field. |
| `priority_score` | `gap_priority_score` (`engine/health/gap_prioritizer.py`), the arithmetic health ranks its enrichment targets with, over the weights this match applied (see Priority). Never negative. |
| `researchable` | `false` when the source is not a plain stored property an outside researcher could find. |

What is listed:
- **A missing dimension.** For each dimension in the row's `missing_evidence`, each stored candidate
  property its score reads that is null on the returned candidate. The properties come from
  `ScoringAssembler.dimension_source`, the resolution `absent_sources` is compiled from, with
  geodecay's longitude and weightedrate's confidence. A missing dimension whose stored properties are
  all present (an unusable value, or a missing required evidence reference) lists nothing.
- **A gate that passed on a null.** Each candidate property a PASS gate let through as null
  (`GateCompiler.last_null_pass_candidate_props`, the record `null_passed_gates` reads).
- **A gate that failed on a null.** On a row the gate-exclusion diagnostics append
  (`MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED`), each null candidate property of a failed top-level
  gate whose null behaviour is FAIL (`GateCompiler.last_null_fail_candidate_props`). A null operand
  is by itself enough for such a gate to fail. A gate that failed on a known value lists nothing.
- **A null request field.** Each declared `queryschema` field that a gate of the direction
  null-checks (`GateCompiler.last_null_checked_params`) and that resolved to null, with owner
  `query`. Listed in the response's `query_evidence_gaps`, never on a row.

One entry per field in each list: the gates and dimensions reading one field are merged in
`source_ids`. A present value is never listed. An entry carries field names only, never a value. A
row that carries no readable candidate node judges no candidate property (an unread property is not
a missing one) and lists nothing.

`researchable` is `false` when:
- the dimension's computation produces its source inside the graph: `traversalalias`, `kge`,
  `variantdiscovery`, `ensembleconfidence`, `communitymatch`, `preference_attention`, `customcypher`,
  `community_bridge`. A gate reading the same property as a plain value makes it researchable again;
- the property is not declared on that node in the ontology, is declared `managedby` `gds`,
  `computed` or `customaggregation`, or is the `writeproperty` of a GDS job;
- `field` is null.

A missing relationship or community score is therefore never a research request.

Priority. `priority_score` is `1000` if gate-critical, plus `50` times the summed weight of the
dimensions reading the field, plus the freshness term `10` (a missing value has no age). The inference
unlock term is 0: health has no inference-rule descriptors either.

A dimension's weight is the one this match applied, not the spec default: the magnitude of the
coefficient the score expression multiplies the dimension by (`ScoringAssembler.last_effective_weights`,
the number `scoring_meta.weights_used` reports under `MATCH_EVALUATION_COORDINATES_ENABLED`; the
priority uses it whether or not that flag is on).
- A request weight replaces the spec `defaultweight`. A dimension the spec leaves at 0 and the request
  weights 0.5 adds `25` to its field, and one the request sets to 0 adds nothing.
- A learned multiplier is included as the scorer applies it, after its renormalisation
  (`learned_weight_renormalization`).
- A learned penalty makes the coefficient `-penalty_factor`. Its magnitude counts: the field still
  moves the score by that much. `known_weight_fraction` weighs a dimension the same way.
- A dimension projected without a score term (0 weight, read by decision arbitration) adds nothing.
- A dimension with no applied coefficient falls back to its spec `defaultweight`.

Health's own numbers are unchanged: its callers of `gap_priority_score` still pass the per-field
weight of the field map (`tests/unit/test_health_api.py`, `tests/unit/test_health_engine.py`).

Not listed, because the data cannot tell a missing value from a present one that fails:
- a FAIL subgate inside a composite gate, on an excluded row;
- a traversal or exclusion gate, whose failure is a missing or blocking path, not a field;
- on an excluded row, a dimension with no stored candidate property (the row was never scored);
- a request parameter read only by a scoring dimension, and a derived parameter.

Rows and dependencies. Both keys need `MATCH_CONSUMER_CONTRACT_ENABLED` (ships `True`), which
writes `missing_evidence`; without it neither key is emitted. Rows the gate-exclusion diagnostics
append carry `evidence_gaps` too: they were never scored, so every active dimension's stored
properties are judged on the node the diagnostic read. The flag adds no query and changes no Cypher.
Which candidates pass, their scores, order and every other field are unchanged.

Health's field mapping. Health credits a dimension's weight to its declared `candidateprop`
(`engine/health/domain_field_mapper.py` `dimension_scoring_field`); the scoring compiler resolves
the property it reads. The two differ for a compiler-default property, a `customcypher` dimension
that also declares `candidateprop`, and geodecay's longitude. `health-assess` output is unchanged
by this flag; the differences across the fixture packs are pinned in
`tests/unit/test_evidence_gap_field_mapping.py`. `HEALTH_COMPILER_FIELD_ALIGNMENT_ENABLED` (next
section) removes them.

Rollback: set the flag to `False`. Nothing is stored.

Witness: `tests/unit/test_match_evidence_gap_fields.py` (flag off is byte-identical to main
`a10544c`; the entries on ranked and excluded rows and on the response; the priority under a
request weight, a learned multiplier and a learned penalty) and
`tests/unit/test_evidence_gap_field_mapping.py`.

## Parameter groups (ADR-115, `MATCH_PARAMETER_GROUPS_ENABLED`, default off)

| Feature | Flag | Default | Local `.env` | State |
|---|---|---|---|---|
| Match Parameter Groups (ADR-115) | `MATCH_PARAMETER_GROUPS_ENABLED` (`match_parameter_groups_enabled`) | `False` | unset | inactive; on, a pack's `parametergroups` limit the distance to a candidate by a value of the request, and the response reports what was applied in `parameter_groups`. Off: Cypher, parameters and response are byte-identical |

A pack declares a table of tiers under `parametergroups`, a gate `type: georadius` that enforces its
limit, and optionally `parametergroup` on a `geodecay` dimension
([ADR-115](adr/ADR-115-parameter-groups-limit-the-distance.md)).

The limit at the request's key value is interpolated between tiers, and the first and last tier hold
beyond the table. `point.distance` measures in metres over the sphere, and the pack's `limitunit` is
converted to metres. A candidate exactly at the limit is kept.

A request may send its own table under the group's name:

```json
{"schema": "<schemaid>", "tiers": [{"<key>": 100, "<limit>": 200, "<plateau>": 150}]}
```

The response carries one report per group of the direction, under `parameter_groups.<name>`:

| Key | Value |
|---|---|
| `schema` | The group's `schemaid` |
| `outcome` | `applied`: the request's tiers. `clamped`: the request's tiers after clamping. `defaulted`: the pack's tiers, because the request sent none. `refused`: see `reason` |
| `applied_tiers` | The table the limit was read from. Empty when no limit was applied |
| `evaluated` | The key value, the limit and the plateau, by the pack's member names. A null limit means none was applied |
| `load_weight_absent` | The request carries no usable key value: missing, not a number, zero or negative |
| `adjustments` | One object `{tier, field, requested, applied, bound}` per clamped value. A sentence when no limit was applied, or when returned candidates have no coordinates |
| `reason` | Null unless `refused` |

| Reason | What was applied |
|---|---|
| `schema_mismatch`, `tier_count`, `member_missing`, `member_invalid_type`, `load_not_increasing`, `full_score_exceeds_max`, `max_miles_decreasing` | The pack's tiers |
| `load_weight_absent`, `origin_absent` | No limit |

Values are clamped after the type check and before the three order checks, so two keys clamped to one
bound are refused as `load_not_increasing`.

The origin is the pair of query fields the group names. When they give no position, the object under
`originfallback` is read, with the same two names, and its position is used for the score too.

A candidate without coordinates is kept (`nullbehavior: pass`), scores 0 on distance and is counted
in `adjustments`. A pack that wants it excluded sets `nullbehavior: fail` on the gate.

PlasticOS 1.9.0 declares the group `viability` for `supply_opportunity_to_buyer_facility`, enforced by
`load_distance_limit` and scored by `geo_proximity`:

| Load weight | Limit | Full distance score up to |
|---|---|---|
| 12,000 lb or less | 200 miles | 200 miles |
| 20,000 lb | 300 miles | 300 miles |
| 40,000 lb or more | 500 miles | 300 miles |

The weight is the request's `quantity_per_load_lbs`. The origin is `lat` and `lon`, or else the same
two names inside `location`; a `location` that holds only a postal code gives no origin. A request may
send at most 8 tiers, from 1,000 to 80,000 lb and from 0 to 1,500 miles.

Tests: `tests/unit/test_viability_parameter_groups.py`, `tests/unit/test_viability_plasticos_pack.py`,
`tests/integration/test_viability.py`.

## Health compiler field alignment (WP2.1, `HEALTH_COMPILER_FIELD_ALIGNMENT_ENABLED`, default off)

| Feature | Flag | Default | Local `.env` | State |
|---|---|---|---|---|
| Health Compiler Field Alignment (WP2.1) | `HEALTH_COMPILER_FIELD_ALIGNMENT_ENABLED` (`health_compiler_field_alignment_enabled`) | `False` | unset | inactive; on, health credits a scoring dimension's weight to the stored candidate properties the scoring compiler reads for it. Off: to its declared `candidateprop` only, `health-assess` output byte-identical |

The enrichment sweep researches what `health-assess` names. Health credits a scoring dimension's
weight to its declared `candidateprop`. The scoring compiler does not always read that property, so
a field a match needs can carry no weight in health, and a field the match never reads can carry
one. With the flag on, health uses the compiler's own resolution
(`ScoringAssembler.dimension_source`, the one a match row's `evidence_gaps` uses):

| Dimension | Off (declared `candidateprop`) | On (what the compiler reads on the candidate) |
|---|---|---|
| `geodecay` | the latitude | the latitude and the longitude (`candidateprop_lon`) |
| `weightedrate` | the rate | the rate and the confidence property |
| no `candidateprop` declared | nothing | the compiler's default property for the computation |
| `customcypher` that also declares `candidateprop` | that property | nothing: the expression is not a stored candidate property |
| a traversal-alias source | the declared `candidateprop` | nothing: the property is on the alias node, not the candidate |
| any other dimension | its `candidateprop` | the same property |

Health reports the properties a node declares in the ontology. A property the compiler reads but no
node declares (a default property, a confidence) gains nothing.

What moves with the flag, all of it derived from a field's `scoring_weight`:
- `field_health[].scoring_weight` and `impact_tier`;
- `enrichment_targets[].priority_score`, their order and `estimated_tokens`;
- `scoring_dimension_coverage`, and with it `readiness_score`, `grade` and `next_enrichment_priority`.
  An entity that stores a latitude and no longitude was fully covered on that dimension and is not
  any more.

What does not move:
- which fields are gate-critical, `critical_gaps` and `gate_completeness`;
- which fields are named in `enrichment_targets`. Every unpopulated declared property is named
  under either rule. A field that gains weight moves up the list. It does not newly appear.

Not changed by the flag, and still different from a match's `evidence_gaps`:
- Health keeps one weight per property name: a later dimension naming the same property replaces
  the weight, never adds to it, and the dimension's match direction and the node label are not
  considered. A match sums the dimensions of its own direction.
- Health uses the spec `defaultweight`. A match uses the weights it applied.
- A property read through an alias on a related node is credited on no node.

Measured over every node of the fixture packs
(`tests/unit/test_evidence_gap_field_mapping.py`): seven field weights move. A geodecay longitude
gains its dimension's weight in three packs. One alias-read `customcypher` property loses its weight.

Rollback: set the flag to `False`. Nothing is stored.

Witness: `tests/unit/test_evidence_gap_field_mapping.py` (off, the 11 known differences from the
compiler; on, none, over all 60 fixture dimensions) and
`tests/unit/test_health_compiler_field_alignment.py` (flag off is byte-identical to main `a10544c`;
on, only weight-derived keys move).

## Served spec identity (SERVED-SPEC-ID, CEG #400 F4, 2026-12-05)

`ADMIN_SERVED_REVISION_SCHEMA_VERSION_ENABLED` (default `False`).

Each tenant's served DomainSpec is identified in admin by four values:
- `sha256`: the loaded `spec.yaml` bytes, or the receipt-verified revision;
- `version`: `domain.version`;
- `stage`: its suffix;
- `schema_version`: the DomainSpec contract version the spec was validated against.

The first three shipped with #484 and are always reported. The flag adds `schema_version`, which
comes from `DOMAIN_SPEC_SCHEMA_VERSION` in `engine/config/domain_spec_schema_version.py`. It is
engine-wide: a spec file declares no schema version, and every spec is validated against the one
contract. With all four values, an operator can confirm that CEG and EIE serve the same revision
under the same contract.

Exposure: admin `get_domain` (`served_revision`) and `list_domains` (`served_revisions`). No handler
signature changes. The loader's `ServedRevision` record is unchanged, and so are match
`evaluation.served_revision`, the OUTCOME-BIND `spec_digest` and every `contracts/payloads` file.
Off, the admin responses are byte-identical.

Witness: `tests/unit/test_served_revision.py`. It covers four cases:
- off is byte-identical for both subactions;
- on names the contract version in both subactions;
- a one-byte change moves `sha256` but not `schema_version`;
- the flag never reaches the match evaluation.

## Broad excepts narrowed at four sites (RATCHET-EXCEPTS, CEG #642, 2026-12-05)

This is a behavior note, not a flag. The nightly central scan flags every `except Exception`, `except BaseException`
and bare `except` (`L9-PYTHON-BROAD-EXCEPT`). A flag cannot clear it: keeping the old catch-all
behavior while the flag is off would itself need a broad except in the source. So these four sites now
catch only the failures their guarded code meets in operation. A programming error (`TypeError`, `KeyError`,
`RuntimeError`, ...) propagates instead of being swallowed. Operational failures are handled as before.

| Site | Now catches | A programming error now |
|---|---|---|
| `engine/handlers.py` `_dimension_candidate_reads` (M2-L5B) | `ValueError`, the only type the scoring compiler raises (pinned by a test that walks its `raise` statements) | propagates from the match |
| `engine/gds/scheduler.py` `_drop_projection` (M2-L8) | `GraphDriver.query_failures()` | propagates from the GDS job |
| `engine/feedback/obligation_recovery.py` `run_pass`, per tenant (M2-L7) | `GraphDriver.query_failures()`, `DomainNotFoundError`, `DomainSpecError`, pydantic `ValidationError` | propagates and ends the recovery task |
| `engine/feedback/obligation_recovery.py` `recovery_loop` (M2-L7) | the same | ends the recovery task |

`GraphDriver.query_failures()` (`engine/graph/driver.py`, beside `_translate_query_failure`) names every
failure a statement can leave the driver as:
- the neo4j `Neo4jError` and `DriverError` it passes through;
- `CircuitOpenError`;
- `DatabaseNotProvisionedError` and the engine `ExecutionError` it translates to;
- `TimeoutError` and `OSError`.

A caller's `ValueError` (a missing or malformed database name) is not in that set.

Recovery:
- One tenant's operational failure still never stops the other tenants' pass.
- When a programming error ends the recovery task, `recovery_loop` first logs at ERROR, with the exception, the
  tenant being recovered and the phrase "recovery loop stopped". A cancellation (shutdown) is not
  logged that way.
- No health or readiness detail reports whether the recovery task is running. `EngineState` only holds the
  task so it can be cancelled.

Witness: `tests/unit/test_ratchet_broad_excepts.py`. Each site is tested with an operational failure and with an
unexpected one. The tests also cover tenant isolation for every operational type and the ERROR log on a stop.

## Joint selection (MATH-BUILD, cg-drain-12-16)

**State**: Dormant. Development is authorized; this is not a production default.

**Flag**: `JOINT_SELECTION_ENABLED` (`joint_selection_enabled`, default `False`). The solve time
limit is `JOINT_SELECTION_TIME_LIMIT_SECONDS` (`joint_selection_time_limit_seconds`, default
`1.0`, at most `30`).

**Dependency**: SciPy, from the optional `solver` extra (`pyproject.toml`
`[project.optional-dependencies]`). The `full` profile (`make setup`, CI, the devcontainer) installs it. The
`runtime` profile, which every image installs, does not. SciPy is imported only inside a solve in
`engine/scoring/joint_selection.py`, so the engine imports and runs without it. Under CI, the MILP tests fail
rather than skip when SciPy is missing.

With the flag on, and the SI-06 pre-cut not active (the pre-cut takes precedence when both are on):
- `handle_match` binds the bounded pool (`precut_pool_limit(top_n)`).
- `select_rows` solves a binary MILP that picks `top_n` rows maximising the sum of their composite
  scores. It uses `x`/`y` with all three conjunction inequalities, and validates the input first.
- An independent checker re-prices the selection.
- The kept rows stay in pool order.
- A missing score is held out as missing evidence, never treated as zero.

Fallback: when SciPy is absent, the solve hits its time or node limit, the problem is infeasible, the solver errors,
the checker rejects the result or the input is invalid, the response is the query's own cut (`pool[:top_n]`). The
`joint_selection` log record carries `fallback_reason`: `scipy_absent`, `time_limit`, `infeasible`,
`solver_error`, `checker_rejected`, `invalid_input` or `empty_input`.

The response schema is unchanged. The record goes to the log only.

Constraints (PR-2) are read from candidate node properties. All of them are empty by default, which means
score-only:
- `JOINT_SELECTION_BUDGETS` maps a node property to its limit, as env JSON, e.g. `{"cost_credits": 10}`.
- `JOINT_SELECTION_EXCLUSION_PROPERTY`: candidates sharing a non-empty value pick at most one.
- `JOINT_SELECTION_PREREQUISITE_PROPERTY`: the value names the id of the candidate required.

A missing, non-finite or negative cost, or a prerequisite outside the gate-admitted pool, is unknown evidence. That
candidate is held out and listed in the record's `unknown_evidence`; it is never priced as zero.

The record also carries:
- the default cut's objective, resource use and feasibility;
- the decision delta (`added`, `removed`);
- the latency.

The time limit bounds the whole selection, including tie enumeration and the frontier. Selection runs only over the
pool the Cypher gate admitted. It never re-filters eligibility in Python and never widens the fetch.

Benchmark: `docs/benchmarks/joint-selection-2026-12-17.md`.

Rollback: set `JOINT_SELECTION_ENABLED=false` (the default). The query then binds `$top_n = top_n`, as before.

Witness: `tests/unit/test_joint_selection.py` runs without SciPy. It covers validation, the checker, every fallback
reason and an engine import with SciPy unimportable. `tests/unit/test_joint_selection_milp.py` runs with the
extra installed. It covers the pack-04 cases, the conjunction ablation and agreement with brute force.
`tests/unit/test_joint_selection_seam.py` checks that flag off is identical to main, and that flag on returns a
checker-verified selection or the default cut.
