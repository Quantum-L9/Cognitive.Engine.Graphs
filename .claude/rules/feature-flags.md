---
paths:
  - "engine/config/settings.py"
  - "engine/handlers.py"
  - "engine/boot.py"
---
# Feature Flags (engine/config/settings.py)

All in Settings class, controllable via env vars. Contract 21: every behavioral change must be flag-gated.

## Core Engine
| Flag | Default | Purpose |
|------|---------|---------|
| gds_enabled | True | GDS scheduler toggle |
| kge_enabled | False | KGE embedding scoring dimension |
| kge_dimension_admission_gate_enabled | True | TRC-01: a pack declaring a `kge`/`variantdiscovery`/`ensembleconfidence` dimension is withheld unless `kge_enabled` and `parked_subsystems_enabled` are both on (FEATURE_GATES §1b); off restores reading the stored property |
| pareto_enabled | True | Multi-objective Pareto-optimal scoring |
| pareto_weight_discovery_enabled | False | Learned weight trade-offs from outcomes |
| pareto_n_samples_bounds_enabled | True | NUM-N0: admin `discover_weights` `n_samples` defaults to `pareto_n_samples` and must be an integer in `[1, pareto_n_samples_max]` (1000), else ValidationError; off restores `int(payload.get("n_samples", 50))` |
| pareto_weight_discovery_direction_enabled | True | NUM-DIR: `discover_weights` negates a `minimize` objective when ranking outcomes; off restores maximise-all |

## Wave 1 — Invariant Hardening
| Flag | Default | Purpose |
|------|---------|---------|
| domain_strict_validation | True | Cross-reference validation at domain load |
| score_clamp_enabled | True | Clamp dimension scores to [0, 1] |
| strict_null_gates | True | `handle_match` runs the W1-03 `validate_gates` pre-pass on the final resolved parameters for the direction's gates: a null gate parameter that is undeclared or a `required` queryschema field is rejected (ValidationError naming the gate); a null optional or derived one follows the gate's `nullbehavior` and is logged (RU-010 / CEG-COR-023, R1a-DEC-03); off = no pre-pass |
| max_hop_hard_cap | 10 | Maximum traversal hops |
| param_strict_mode | True | Raise on derived parameter resolution failures |

## Wave 2 — Scoring Refinement
| Flag | Default | Purpose |
|------|---------|---------|
| feedback_enabled | False | Outcome feedback loop |
| confidence_check_enabled | True | Ensemble confidence bounds |
| monoculture_threshold | 0.70 | Single-dimension dominance cap |
| ensemble_max_divergence | 0.30 | GDS/KGE score divergence cap |
| score_normalize | False | Post-query min-max normalization |

## Wave 7 — Explicit Tenant Database Binding
| Flag | Default | Purpose |
|------|---------|---------|
| strict_tenant_database | True | Require explicit `database=` on GraphDriver calls; no implicit 'neo4j' fallback (W7-01; default flipped on by DB-STRICT-01 after the 2026-10-22 caller audit — `STRICT_TENANT_DATABASE=false` restores the fallback) |
| tenant_allowlist_required_in_prod | True | Under `l9_env == prod` an unset `TENANT_ALLOWLIST` denies every tenant (CEG-AUTH-01); `TENANT_ALLOWLIST_REQUIRED_IN_PROD=false` restores admit-with-warning |
| require_sdk_chassis_in_prod | False | Fail startup if `L9_CHASSIS != sdk` when `l9_env == prod` (W7-02) |
| boot_cancellation_propagates | True | The compliance flush task ends cancelled when cancelled, and `GraphLifecycle.shutdown()` lets its own cancellation propagate (SonarCloud python:S7497); off restores the swallowing of `CancelledError` |

## Constellation Seam (EIE ↔ Gate ↔ CEG)
| Flag | Default | Purpose |
|------|---------|---------|
| health_commercial_mode_enabled | False | Tier entitlements, upgrade prompts and conversion events on the health surface; off = full capabilities, no funnel. The request's `tier` never grants (HEALTH-02 / COMM-01 / COMM-02) |
| health_entitled_tier | `seed` | Server-owned tier used only while commercial mode is on |
| health_batch_max_entities / health_batch_cost_ceiling_usd | 100 / 10.0 | Server-owned ceilings for `health_batch_assess`; a request may lower, never raise (BATCH-01) |
| health_batch_entity_cost_usd | 0.05 | Server-owned cost charged to the batch ceiling per entity with a gap (critical gap or enrichment target); no-gap entities cost 0 (replaced the retired ROI priority, 2026-11-15; FEATURE_GATES §22) |
| packet_store_enabled / packet_store_dsn | False / unset | PacketStore persistence, read through Settings (PERSIST-01; env names unchanged) |
| graph_inference_feedback_enabled | False | Emit `graph-inference-result` to EIE through Gate (EIE-008 / CEG-006) |
| graph_inference_trigger_enabled | False | A3: inference reads the node from the graph (not a caller `entity`); a committed node `sync` evaluates it, records a `CegInferenceObligation`, delivers after the write; accepted only on EIE's complete intake ack (FEATURE_GATES §13) |
| graph_inference_evidence_excludes_sync_version_enabled | True | A8 P22: `sync_version` and the per-writer `sync_version_observed` / `sync_version_enriched` are left out of the obligation `evidence_revision`, so an identical resync keeps it; off restores the previous digest (FEATURE_GATES §13) |
| graph_inference_content_key_enabled | True | l-obl-key (D24-D32): the obligation's header `idempotency_key` is, in order, the stored pending key when the canonical bytes sent (action, tenant, entity, payload with every value and confidence) equal the stored pending bytes; `last_sent_key` when they equal the last sent bytes (`last_sent_outputs_digest`); otherwise sha256(canonical bytes \|\| last_sent_key); each finding's `provenance` drops the evidence revision; a return to the accepted set while a later send is outstanding is emitted, not `same_findings` (D27, D28); new stored fields `last_sent_key`, `last_sent_outputs_digest` (none on the wire); the first emission per obligation after deploy re-keys once, only for new emissions (an identical resend of a pre-deploy pending/unconfirmed obligation keeps its stored key); off restores today's payload and key byte for byte (FEATURE_GATES §13) |
| graph_inference_delivery_ordering_enabled | True | l-obl-order (D29, D30, D33, D38; #624): per-obligation delivery ordering across processes, arbitrated by the stored obligation: `emit_seq` per emission in the statement that sets the pending key, a write-locked claim before each send (refused while another claim is open, taken over past a 30 s lease under the same key), settle then schedule the newest pending emission; a refused claim is watched and retried past the lease when a holder never settles, for up to twice the 30 s lease (then the obligation stays pending until a sync or `retry_pending`; no watcher starts at the in-flight bound); set it the same on every delivering process; new stored fields `emit_seq`, `claimed_seq`, `settled_seq`, `claimed_at`, `claim_owner`, `claim_id`, `claim_open`, `claim_detail` (none on the wire); off restores today's statements byte for byte (FEATURE_GATES §13) |
| auto_create_domain_database | False | Provision the tenant domain database on first use (CEG-008; Enterprise-only CREATE DATABASE) |
| init_schema_at_boot_enabled | True | D8: boot runs `init_schema` for every loaded domain (idempotent, deadlock-retried); a schema failure with Neo4j reachable fails startup; required properties get existence constraints on Enterprise, reported not enforceable on Community (FEATURE_GATES §14a) |
| health_api_enabled | True | Expose engine/health/api.py via the `health-assess` action (CEG-006); on since 2026-11-15 for EIE's enrichment trigger. CEG's own trigger and `auto_enrich_via_gate` were retired 2026-11-15: CEG sends no `enrich` |
| packet_store_packet_identity_dedup_enabled | True | PacketStore `content_hash` = SDK `transport_hash`; a duplicate-skipped packet writes no child rows (RU-078) |
| packet_store_rls_tenant_session_enabled | True | PacketStore sets transaction-local `app.current_tenant` before each write so the RLS policies admit an `l9_product` DSN (RU-079) |
| inference_geo_usps_zones_enabled | True | Postal-code region follows USPS first-digit zones; declared non-US `country` yields no region (RU-084) |
| inference_persona_token_match_enabled | True | Buyer-persona keywords (declared by the domain in `plugins.inference_rule_parameters.infer_buyer_persona`) match whole job-title tokens, not substrings (RU-088) |
| inference_input_parsing_strict_enabled | True | Company-size per-field parsing with is-None fallback; email domain from the URL hostname (RU-089) |
| packet_audit_on_cancel_enabled | True | SDK audit wrapper persists a failed pair for a timeout-cancelled handler, then re-raises (RU-086) |
| capability_record_binding_enabled | True | `validate_action` binds to the registered capability record; `expires_at` enters `proof_hash` (RU-090) |
| capability_tenant_binding_enabled | True | Admin `revoke_capability` requires the caller to own the capability (its tenant or an ancestor's in the derivation chain; `*` is owned by no tenant) and refuses an unowned id like an unknown one; `capability_audit` counts only the caller's capabilities (CAP-TENANT-01, FEATURE_GATES §33); off restores the registry-wide legacy behaviour |
| health_absent_confidence_counts_enabled | True | Readiness counts a populated field unless an explicit confidence < 0.70 discounts it; batch/report forward `field_confidences`; blocking_fields = uncounted gate fields (RU-108 / CEG-COR-044); off restores None→0 coercion |
| health_range_gate_fields_enabled | True | Health marks every candidate property a gate reads (candidateprop, candidateprop_min/max/start/end) gate-critical (RU-109 / CEG-COR-045); off restores candidateprop only |
| health_blocked_score_scale_enabled | True | A blocked readiness (gate completeness < 0.50) scores the 60% gate component `round(gc*60, 2)`, keeping readiness monotonic (RU-110 / CEG-COR-046); off restores `gc*100` |
| health_compiler_field_alignment_enabled | False | WP2.1: health credits a scoring dimension's weight to the stored candidate properties the scoring compiler reads (`ScoringAssembler.dimension_source`: geodecay's longitude, weightedrate's confidence, the compiler default; nothing for customcypher or an alias source), so `health-assess` and a match's `evidence_gaps` name the same fields; moves per-field `scoring_weight` and what derives from it (tier, target priority, scoring coverage, readiness), never gate-critical fields; off = declared `candidateprop` only, output byte-identical (FEATURE_GATES "Health compiler field alignment") |

## Domain Pack Admission (generic; the engine names no domain)
| Flag | Default | Purpose |
|------|---------|---------|
| unvalidated_domain_packs_enabled | False | Serve packs whose gates do not compile to executable Cypher (`engine.config.loader.admission_defects`, CEG-009) |
| dormant_domain_packs_enabled | False | Serve packs that declare `domain.activation: dormant` (replaced the per-domain `idea_portfolio_enabled`) |
| domain_pack_receipts_enabled | False (OFF) | `DOMAIN_PACK_RECEIPTS_ENABLED=true`: load `current.json` and its immutable native spec/approval revision, freshly verify exact bytes, tenant, version and reviewed-input digest plus reviewer/ref/time and complete admission on every sync/async load and domain listing; no validated spec or admission verdict is cached, and there is no legacy fallback after refusal. The only thing a load may reuse is the YAML parse of unchanged verified bytes, and only with `domain_pack_revision_parse_reuse_enabled`. In prod require an explicit absolute existing nonsymlink root. Off preserves legacy folder discovery/caching and configured resolved-path loading. |
| domain_pack_revision_parse_reuse_enabled | False (OFF) | CIC01-C2, performance only, receipt mode only. `DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED=true`: the loader keeps, per tenant, the parsed YAML document of the last revision that passed every check, with the sha256 of its bytes, and reuses that parse while the bytes verified on a load have the same sha256 (the parse is ~95% of a load: PlasticOS pack ~40-80 ms -> ~3-4 ms, 15-20x). Pointer, bytes and receipt are still read and verified, and `DomainSpec` validation and complete admission still run, on every load, on a private deep copy; a refused load drops the tenant's document; one document per tenant, at most `DOMAIN_CACHE_MAXSIZE` tenants. Off: every load parses, as before (FEATURE_GATES "Receipt-mode revision parse reuse") |
| domains_root_required_in_prod | True | Under `L9_ENV=prod` the pack loader (constructed at boot) raises `DomainSpecError` naming `DOMAINS_ROOT` when it is unset (not explicitly configured), relative, missing, not a directory or unreadable — never `./domains` (issue #400 A4, FEATURE_GATES §35). Off, and outside prod: a missing root lists zero domains. The root is the loader argument or `Settings.domains_root` only; `DOMAIN_SPECS_PATH` is not read (A5) |
| domain_production_stage_required | False (OFF) | `DOMAIN_PRODUCTION_STAGE_REQUIRED=true`: under `L9_ENV=prod`, native legacy admission requires a `-reviewed` or `-production` version suffix. Off preserves unsuffixed native examples. Receipt mode and the offline publisher require reviewed/production stages independently of this flag or runtime bypasses; neither flag creates approval or enables publication by itself. |

Entity resolution is tuned per domain in `DomainSpec.semantic_registry`; there are no
engine-wide resolution tolerances (the former melt-flow-index / density tolerances
were industry-specific and had no caller).

## Relationship Evidence (QM.POC0.CEG.GRAPH_EVIDENCE.002A)
| Flag | Default | Purpose |
|------|---------|---------|
| relationship_sync_enabled | True | `sync` to a `targetedge` endpoint writes typed evidence edges (QM.POC0 002A); requires Neo4j Enterprise 5.7+ for the per-type uniqueness constraint — fails closed otherwise |
| relationship_sync_audit_on_commit_enabled | True | Relationship sync records its compliance mutation entry only after the write commits |
| constraint_ensure_memo_enabled | False | CIC01-C3: relationship sync and a keyed outcome write ensure their uniqueness constraint once per (driver, database, constraint statement) per process within a 30 s, 1024-entry memo on `EngineState`, instead of once per request (`CREATE CONSTRAINT ... IF NOT EXISTS`, or `SHOW CONSTRAINTS` under `outcome_id_constraint_ensure_enabled`); a failed ensure is never remembered, a failed guarded write drops the database's confirmations, and a constraint dropped while the process runs is ensured again within 30 s of the last confirmation; off = one ensure per request, statements and order unchanged (FEATURE_GATES §30 "Constraint ensure memo") |
| observed_association_required | False | D-9 (#386): an observed row on an `observedfrom` endpoint must carry `observed_association`. A present key is always checked against CEG's own `observedfrom`. Turn on once EIE sends the key; required before production acceptance |
| evidence_identity_per_type_enabled | True | Score dedupes evidence on `(relationship_type, evidence_ref)` instead of `evidence_ref` alone; the remote `score` route refuses it off (SCORING-GATE-01) |
| remote_score_enabled | False | Gate-routed `score` (`handle_score_remote`); off refuses before any spec load or read. On still needs explicit tenant `score:read`, an admissible spec and typed identity (SCORING-GATE-01, FEATURE_GATES §29) |
| gate_signing_key_binding_enabled | True | SDK `/v1/execute` accepts a Gate claim only under a key id in `L9_GATE_SIGNING_KEY_IDS` (required in staging/prod, where hmac-sha256 is refused) (GATE-KEY-01); off restores the claim-only check |

## Scoring Weights (Contract 22: sum ≤ 1.0 per direction)
Scoring dimensions and their default weights are the domain's (`scoring.dimensions[*].defaultweight`);
`DomainSpec` validation refuses a spec whose weights for any match direction exceed 1.0. The engine
declares no weights of its own: the fixed `w_structural` / `w_geo` / `w_reinforcement` / `w_freshness`
settings and the boot assertion over them were retired (Stage 2).

## Stage 2 — Domain-neutral Cypher (CEG Stage 4 proof)
| Flag | Default | Purpose |
|------|---------|---------|
| traversal_gate_exists_subquery | True | Traversal gate compiles to `EXISTS { MATCH … WHERE t.prop = $param }` with query-param-only null handling; off restores the `exists((…{prop: $param}))` predicate Neo4j 5 rejects |
| childsync_foreach_projection | True | childsync null-overrides child fields in the parent SET, creates children in FOREACH, emits a valid childtoparent arrow; off restores the UNWIND path Neo4j rejects |
| sync_declared_projection_enabled | True | Node sync writes only declared, storable target-node properties (`SET n += row.node` over `SyncGenerator.project_batch` rows); childsync children get only item ∩ child-node declared properties (`static` child: ON CREATE only); a `list<scalar>` taxonomy field links one node per element; off restores `row{.*}` |
| sync_row_type_validation_enabled | True | `handle_sync` validates node-sync rows against the spec's declared types (`SyncRowContract`) before compliance logging/Cypher; any defect refuses the batch (`SyncRowRejectedError`; FROZEN class name: it is the failure packet's `error`, which a consumer compares for equality) listing every `row <i> <field>: expected <declared>, got <actual>`; no coercion; off = no ingress check |
| sync_provenance_precedence_enabled | False | #351 revision (naming per EIE #419): a row field declared beside `F_provenance: enum[observed\|enriched]`, and a childsync item declaring one item-level `provenance`, resolve precedence in the sync Cypher (node, child node, line edge): a null never clears, an enriched (or unlabelled) value never overwrites a stored observed one, anything else writes; undeclared fields/items stay legacy; a declared `sync_version: int` adds the stale-write guard (lower version refused whole, counted as `stale_count`); admission refuses malformed declarations; requires `sync_declared_projection_enabled` (FEATURE_GATES §39); off = last write wins |
| sync_unlive_contract_refusal_enabled | True | M16 (operator decision 2026-12-01): while `sync_provenance_precedence_enabled` is off, `handle_sync` refuses a whole batch in which any row carries `line_provenance`, any `X_provenance` or any line item `provenance` exactly `"enriched"`, before admission, compliance or any Cypher, raising `TwoWriterContractNotLiveError` (FROZEN class name, EIE's retry carve-out; message `two_writer_contract_not_live: row <i> carries enriched provenance (<where>)`); observed/unmarked rows unchanged; precedence on = no change (FEATURE_GATES §39c); off = today's last write wins |
| sync_writer_scoped_line_delete_enabled | False | L5 FROZEN two-writer contract v1 (D14): a target declaring `line_provenance: enum[observed\|enriched]` names its writer per row; the stale-line delete removes only keyed lines of the row's provenance (legacy unlabelled = observed), each writer has its own version (`sync_version_observed` / `sync_version_enriched`), enriched fills a null on an observed line (which stays observed), a malformed row is refused alone, the result adds `l9.ceg.sync-ack/v1` `rows`/`rows_truncated`/`lines`; requires `sync_provenance_precedence_enabled`, `sync_declared_projection_enabled`, `buyer_line_identity_enabled`, `ingress_packet_audit_enabled` (refuses to start otherwise; flag-off packs may not declare the marker); A1: each row's `line_provenance` must equal `sync_writer_node_provenance[<verified packet original_source_node>]` (else `line_provenance_not_permitted_for_node`; unmapped/absent node refuses every row `writer_node_unmapped`) (FEATURE_GATES §39); off = today's Cypher |
| sync_writer_node_provenance | {} | A1 writer map, deployment-set (env `SYNC_WRITER_NODE_PROVENANCE`, JSON; empty in code per ADR-112, so unset fails closed with `writer_node_unmapped`): verified writer node -> the only `line_provenance` it may declare; values validated to observed/enriched and keys canonical at start-up; enforced only with `sync_writer_scoped_line_delete_enabled` |
| sync_enriched_extension_capture_enabled | False | L10 A2 (D18-D21): on a two-writer target an enriched row's / keyed line item's undeclared key is stored as `xenr_<name>` (+ `_provenance` enriched, + `_confidence`) within 32 keys, 4 KiB, `^[a-z][a-z0-9_]{0,63}$`, scalars or scalar lists; observed rows never capture; out of bounds refuses the row `extension_property_rejected`, a bad confidence `confidence_invalid`; enriched `X_confidence` moves with X (removed when observed replaces it); omitted = no change, null never clears; ack adds `ack_extensions` v1.1 + `extensions`; admin `extensions_report`; admission refuses `xenr_` declarations/readers; requires `sync_writer_scoped_line_delete_enabled` (refuses to start otherwise) (FEATURE_GATES §39b); off = today's Cypher |
| sync_extension_promotion_enabled | True | L10 D22 (with capture on): a sync copies `xenr_<p>` into a newly declared null `p` (confidence and enriched label with it), then removes the copy; off leaves captures in place |
| sync_undeclared_property_refusal_enabled | False | On: undeclared row keys are defects that refuse the batch; off: dropped by the projection, counted in `undeclared_properties`, logged |
| gate_explicit_nullbehavior | True | A gate's explicitly declared `nullbehavior` wins over the per-type default (C-14); off restores the override of an explicit `pass` on boolean/freshness/traversal gates |
| spec_declared_candidate_id | True | `handle_match` identifies candidates by the domain's declared id property (sync `idproperty`, else first required property) instead of a hardcoded `entity_id`; since RU-002 also outcome edges (sync `outcome` + `outcomes`, label-scoped to the fingerprint direction or every candidate label), legacy `resolve`, `enrich` by `entity_ids` and admin `evaluate`; off restores `entity_id` only |
| match_parameter_groups_enabled | False | ADR-115: a pack's `parametergroups` (tier tables) resolve to a distance limit per match, enforced by its `georadius` gates and scored as a plateau by `geodecay`; the response reports `parameter_groups`. Off: Cypher, parameters and response byte-identical |
| match_dimension_projection | True | `handle_match` RETURNs `{<alias>: <alias>, ...} AS dimension_scores` for the active dimensions (RU-001 / CEG-COR-001); off restores `RETURN candidate, score` |
| gate_where_row_scope | True | `handle_match` emits `WITH *` between traversal clauses and the gate `WHERE`, so a trailing `OPTIONAL MATCH` cannot swallow the gates (RU-011 / CEG-COR-033); off restores the bare `WHERE` |
| match_collapse_traversal_rows | True | `handle_match` collapses to one row per candidate (highest score, `head(collect(...))`) before `ORDER BY`/`LIMIT` (RU-036 / CEG-COR-007); off restores one row per traversal path |
| monoculture_weighted_contribution | True | Monoculture flag uses `weight × value` contributions from `ScoringAssembler.last_effective_weights` (RU-032 / CEG-COR-167); off restores raw dimension values |
| query_defaults_before_derived | True | `handle_match` backfills declared queryschema defaults before derived-parameter resolution (RU-016 / CEG-COR-171); off restores resolve-then-backfill |
| match_effective_weight_validation | True | Match weight ceiling checks the merged weights (`ScoringAssembler.merged_request_weights`) and rejects unknown keys (RU-009 / CEG-COR-018); off sums supplied keys only |
| resolve_requires_created_edge | True | Legacy `handle_resolve` raises ValidationError when the CREATE returned no row (RU-004 / CEG-COR-014); off reports `resolved` unconditionally |
| outcome_map_json_encoding | True | `handle_outcomes` writes `dimension_weights` via `engine.models.outcomes.encode_outcome_map` (JSON); counterfactual reads via `decode_outcome_map` (RU-005 / CEG-COR-056); off restores `str(dict)` |
| health_probe_domain_count_only | True | `handle_health` tenant-missing text carries a pack count, not domain ids (RU-013 / CEG-COR-074); off restores the id list |
| sync_count_from_write_result | True | `UNWINDMATCHSET` sync reports the matched row count (`RETURN count(n) AS synced_count`) and `unmatched_count` (RU-060 / CEG-COR-169); off reports `len(batch)` |
| sync_incomplete_row_update_only_enabled | True | `UNWINDMERGE` sync: a row that omits a property its target node requires, where a database constraint enforces it, updates an existing node or, when there is none, is left out of the write and counted in `unmatched_count`; an enriched row is excepted. Off: its `MERGE` creates a node the database refuses and the whole batch fails |
| admin_tenant_bound_domain | True | `handle_admin` binds `domain_id` to the packet tenant via `_bind_admin_domain` (RU-003 / CEG-COR-003); off restores the caller-chosen domain |
| pricealignment_float_division | True | pricealignment divides `toFloat(candidate.<p>) / toFloat($<q>)` so INTEGER-stored prices are not truncated (RU-017 / CEG-COR-006); off restores the legacy `candidate.<p> / $<q>` text |
| arbitration_zero_score_present | True | decision_arbitration constraints and the arbitration Pareto read a dimension via `dimension_scores[d]` -> `d` -> `d_score` with `is None` tests, so a 0.0 is a score (RU-018 / CEG-COR-025); off restores the `or` fall-through |
| arbitration_objective_direction | True | decision_arbitration Pareto honours `ParetoObjectiveSpec.direction: minimize` and trims the front to `ParetoConfigSpec.front_size_limit` by composite score (RU-019 / CEG-COR-026); off restores maximise-all, unbounded |
| learned_weights_tenant_keyed | True | `ScoringAssembler.load_learned_weights` reads `(:DimensionWeight {tenant: $tenant}) WHERE dw.dimension IN $names`, the keys `SignalWeightCalculator` writes (RU-022 / CEG-COR-030); off restores the legacy `dimension_name`/`domain_id` reader, which matches nothing |
| learned_weight_renormalization | True | Learned DimensionWeight multipliers are applied, then the non-penalised coefficients are rescaled to their pre-learning sum (C-22); a learned 0.0 is loaded and takes the penalty branch (RU-023 / CEG-COR-083); off restores multiply-only and the truthiness filter |
| signal_weight_proportion_ci | True | SignalWeightCalculator derives ci_width from the win-rate proportion (Agresti-Coull 95% CI / base win rate), so confidence grows with n for any lift (RU-027 / CEG-COR-116); off restores `sqrt(lift*(1-min(lift,1))/n)` (0.0 for lift >= 1) |
| propagation_single_application | True | ScorePropagator collapses the candidate's outcomes to one existence row before the DimensionWeight MATCH, so one event multiplies each `boost_factor` once, clamped to signal_weights [min_weight, max_weight] (RU-028 / CEG-COR-117); off restores factor^k, unbounded |
| drift_requires_both_windows | True | DriftDetector reports `insufficient_data` (with recent/baseline counts) when either window is empty instead of alerting on an empty baseline (RU-029 / CEG-COR-118); off restores both-empty only |
| outcome_idempotency_enabled | True | A caller-supplied `outcome_id` is the outcome replay key: `MERGE` under a uniqueness constraint, a conflicting replay refused, and propagation claims the outcome node under a write lock so the boost applies once per `outcome_id` (FEEDBACK-IDEMP-01, FEATURE_GATES §30); off restores server-minted ids and the unclaimed query |
| feedback_partial_results_enabled | True | ConvergenceLoop stages run isolated; `feedback.status` is `complete` or `partial` with per-stage results instead of raising after the outcome is written (FEEDBACK-PARTIAL-01, FEATURE_GATES §30); off propagates the first stage failure |
| feedback_boost_propagation_enabled | False | Retired (CEG-462): the convergence loop writes no `DimensionWeight.boost_factor` (a hand-set multiplier no engine code reads) and reports `boost_propagation_disabled`; on restores the legacy stage for rollback. Ranking is identical (FEATURE_GATES §34) |
| learned_weight_change_record_enabled | True | Each weight recalculation appends one `DimensionWeightChange` per dimension (prior, new, evidence counts, confidence, method, applied), never updated or deleted; one transaction per recalculation; off keeps no history and never moves a weight by itself (CEG-462, FEATURE_GATES §34) |
| learned_weight_auto_apply_enabled | False | Operator decision (issue #462): off, a recalculation is an unapplied candidate and `DimensionWeight.weight` is not written; on, approved automatic recalculation with each write recorded. The only switch under which a recalculation writes a weight (FEATURE_GATES §34) |
| learned_weight_admission_enabled | False | WP5: admin `apply_weight_proposal` `{recalculation_id, dimensions?, approver, reason}` admits a recorded, evidence-backed (`evidence_status: value_lift`) candidate into `DimensionWeight.weight` under the applied write's lock, as a new applied `DimensionWeightChange`; `{revert_recalculation_id, ...}` writes the recorded prior back; all or nothing per request, stale candidates refused, one weight node per dimension and one admission and one revert per candidate and dimension (uniqueness constraints `ceg_dimension_weight_identity` and `ceg_weight_admission_key`, created on first use); the `{current_weights, proposed_weights}` form computes and returns `persisted: false`; off, the persisting forms answer `disabled` and nothing is written (FEATURE_GATES §34) |

## Correctness remediation lane C (plan 0d84ec8)
| scoring_admission_check_enabled | False | Owner decision 2026-10-29: off until the operator enables withholding (packs served as on main). On: admission compiles each direction's scoring and withholds a pack whose scoring refuses to compile, references an unbound `$parameter`, or declares an HGKR option with no producer (RU-020); off = gate-only admission |
| admission_checks_full_match | False | Owner decision 2026-10-29: off until the operator enables withholding (packs served as on main). On: admission requires each direction's traversal to assemble and every `$parameter` in gates, traversal and scoring to be bound by `handle_match` (RU-039) |
| exclusion_endpoint_validation | False | Owner decision 2026-10-29: off until the operator enables withholding (packs served as on main). On: refuse an exclusion gate declaring `fromnode`/`tonode` or whose edge does not start at a candidate label of its direction(s), instead of compiling an always-true `NOT EXISTS` (RU-041) |
| gate_null_operands_from_predicate | True | A gate's `nullbehavior` applies to exactly the operands its predicate tests (per-side PASS, any-NULL FAIL); off restores the `candidate.<candidateprop>` / `$<queryparam>` wrap (RU-042) |
| composite_subgate_scoping | True | Subgates referenced by a composite contribute only through it (skipped at top level of compile_all_gates / compile_relaxed); a subgate scoped away from the compiled direction is refused (RU-043) |
| freshness_maxagedays_validated | True | Freshness `maxagedays` defaults to 1 only when absent; a value < 1 is refused at compile (RU-052) |

## Correctness remediation — lane D (plan 0d84ec8)
| prohibited_factor_full_coverage | True | Prohibited-factor check covers every gate property field, scoring dimension `candidateprop`/`queryprop` and sync-row keys at any depth, casefolded (RU-061 / CEG-COR-008); off restores the gate `candidateprop`/`queryparam` exact-case check |
| pii_redaction_recursive | True | `PIIHandler` detects PII inside lists/tuples with index-aware paths (`candidates[0].candidate.email`) and redacts/masks by copying the edited path, never mutating the input; `redact_response` reaches match candidates when the domain's `compliance.pii.enabled` is true (opted-out domains keep dict-only reach) (RU-062 / CEG-COR-009); off restores dict-only traversal |
| compliance_audit_soft_sink | True | Compliance audit buffer bounded by `compliance_buffer_max` (oldest dropped, count logged, every entry still in the `l9.audit` log), JSONB metadata bound as JSON text, and a request-path flush failure in `handle_match`/`handle_sync` logged instead of raised (RU-065 / CEG-COR-052/053); off restores unbounded retention and propagation |
| prohibited_factor_violation_audit | True | Every prohibited-factor violation raised through `ComplianceEngine` first emits one CRITICAL `denied` audit entry (regimes, subject, field name — never a value) when the domain's `auditonviolation` is true (RU-063 / CEG-COR-050); off emits none |
| pii_declared_fields_enforced | True | With `compliance.pii.enabled`, declared `fields` + `candidatefields` are PII by exact case-insensitive key at any depth and every detected field is transformed per `handling` (hash → SHA-256 digest, redact → `[REDACTED]`, encrypt/tokenize fail closed to `[REDACTED]`) (RU-064 / CEG-COR-051); requires `pii_redaction_recursive`; off restores built-in inference with key deletion |
| causal_attribution_unique_touchpoints | True | Attribution collapses trace rows to unique touchpoint ids (minimum-distance row kept, its ages feed temporal decay) so weights sum to 1.0 on diamonds/parallel edges (RU-067 / CEG-COR-055); off restores per-path-row weighting |
| causal_edge_declared_identity | True | `CausalCompiler` matches source/target by declared identity (`outcome_id` for the outcome label, else sync `idproperty` / first required property, else `entity_id`), joins predicates under one WHERE with `$confidence_threshold`, and MERGEs on the relationship type with ON CREATE/ON MATCH SET; `AttributionCalculator` reads each touchpoint's declared id per label (RU-068 / CEG-COR-057, PO-04); off restores the legacy Cypher |
| causal_validator_batch_edge_type | True | `CausalEdgeRuntimeValidator` resolves a `CausalSubgraphSpec` edge's `temporal_validation` from the batch `edge_type`, so sync records (no `edge_type` key) are checked (RU-069 / CEG-COR-058); off restores the record-key lookup |
| safe_eval_reject_keywords | True | `safe_eval` raises `ValueError` for a call with keyword arguments instead of silently dropping them (RU-076 / CEG-COR-125); off restores the silent drop |
| causal_serializer_variable_depth | True | `CausalSubgraphSerializer` uses `[:T1|T2*1..N]` with N = `max_depth` clamped to [1, `causal.chain_depth_limit`] so match explanations reach the requested depth (RU-074 / CEG-COR-121); off restores the one-hop `[r:T]` pattern |
| counterfactual_dedupe_and_spec_label | True | `CounterfactualGenerator` emits at most one scenario per (intervention, key_difference) and reads fingerprints from the domain's `feedbackloop.outcome_node_label` instead of `:TransactionOutcome` (RU-075 / CEG-COR-122); off restores duplicates and the literal label |
| counterfactual_support_semantics_enabled | True | SI-26: counterfactual scenarios report co-occurrence `support` (with `support_count`, `compared_positives`, `support_basis`), `claim: co_occurrence` and `counterfactual_outcome: untested`, never a causal `confidence` or an asserted `success`; default on by operator decision 2026-11-24 (F08); off restores the legacy fields |

## Correctness remediation lane F (plan 0d84ec8)
| neo4j_circuit_release_cancelled_probes | True | A HALF_OPEN probe cancelled before producing a result (SDK `wait_for` timeout) returns its slot, so the breaker re-probes instead of wedging until restart (RU-094 / CEG-COR-035); off restores the leaking slot accounting |
| neo4j_circuit_ignore_client_errors | True | `neo4j.exceptions.ClientError` (syntax, constraint, missing database, null MERGE key) re-raises unchanged without counting toward the process-wide Neo4j breaker; infrastructure errors and the credential classes `AuthError`/`TokenExpired`/`Forbidden` still count (RU-093 / CEG-COR-034); off counts every exception |
| neo4j_provision_inside_breaker | True | With `auto_create_domain_database` on, breaker admission precedes first-use provisioning, so an OPEN breaker rejects before any CREATE DATABASE (RU-095 / CEG-COR-170); off restores provision-then-admit |
| gds_dag_job_identity_by_name | True | GDS execution DAG nodes are jobs keyed by name; `depends_on` (algorithm names) resolves to every job of that algorithm, so same-algorithm jobs all schedule (RU-096 / CEG-COR-036); off restores the algorithm-keyed DAG |
| gds_temporal_recency_decay_existing | True | Temporal-recency overlay aggregates per (src, dst) (newest interaction is `last_event_date`), re-scores every existing overlay edge each run, and prunes on score OR age > `max_age_days` (RU-097 / CEG-COR-037); off restores per-row create + score-only prune |
| gds_cooccurrence_deterministic_prune | True | Co-occurrence power-law pruning orders each node's edges by `r.weight` DESC (`elementId` tie-break) and deletes an edge only when both endpoints have degree > 10 and neither keeps it, so no node drops below `floor(d^0.86)` and the result is deterministic (RU-098 / CEG-COR-168); off restores the unordered per-endpoint prune |
| gds_history_utc_timestamps | True | GDS job history `timestamp` (and job start/duration) use `datetime.now(tz=UTC)`, so `gds_health` / boot staleness is correct under any process TZ (RU-100 / CEG-COR-086); off restores naive local time |
| gds_cron_posix_weekday_enabled | True | GDS job cron reads `day_of_week` as standard crontab (0 and 7 Sunday, 1-6 Monday-Saturday) in the scheduler and the staleness deadline alike, through `engine/gds/cron.py` `crontab_trigger` (GDS-CRON-01); off restores `CronTrigger.from_crontab` (APScheduler 3: 0 = Monday, so numeric weekly jobs run a day late) |
| entity_resolution_merge_integrity | True | Entity resolution validates and threads the batch `threshold`, verifies each member against the chosen canonical, MERGEs `RESOLVED_FROM` (one per pair, no cycles, deterministic canonical) and skips batch entities by entity id (RU-101 / CEG-COR-059..061); also gated per domain by `semantic_registry.enabled`; off restores the previous merge behaviour |
| resolution_behavioral_label_scoped | True | Behavioral similarity matches both entities as `(a:<label> {<declared id>: $a_id})`, so same-id nodes of other labels contribute nothing (RU-103 / CEG-COR-177); the declared id (PO-04) also follows `spec_declared_candidate_id`; off restores the label-less `entity_id` match |

## Correctness remediation lane I (plan 0d84ec8, round 2) — domain spec validation
| Flag | Default | Purpose |
|------|---------|---------|
| weight_ceiling_includes_unscoped | True | With `domain_strict_validation`, the default-weight ceiling (C-22) for each declared direction counts unscoped dimensions plus the dimensions scoped to it; `{'*': 0.6, 'd1': 0.6}` is refused (RU-044 / CEG-COR-024); off restores the per-scope-bucket check |
| traversal_open_range_rejected | True | `TraversalSpec` parses the whole `*[min][..[max]]` token: a `..` without an upper bound (`*1..`, `*2..`, `*..`) is refused and explicit bounds are checked against `max_hop_hard_cap`; the assembler grammar accepts only `*N` / `*[M]..N` (RU-045 / CEG-COR-038); off restores the parse that read `*1..` as one hop |
| gate_name_uniqueness | True | `DomainSpec` refuses two gates with the same `name` (ValueError `Duplicate gate name(s): [...]`) (RU-049 / CEG-COR-076); off restores acceptance, where the second literal overwrites the first |
| domain_undeclared_param_rejected | True | With `domain_strict_validation`, a gate whose string `queryparam` is neither a queryschema field, a derived parameter, a `_min/_max/_start/_end` suffix of one, nor (temporalrange) a `<q>` whose `<q>_start` and `<q>_end` are both declared raises `Gate '<g>' references undeclared parameter '<q>'` (RU-050 / CEG-COR-077); literal operands exempt; off restores the warning |
| gate_spec_forbid_unknown_keys | True | `GateSpec` refuses a key that is not one of its fields (ValidationError `Gate '<g>' has unknown key(s) [...]`, with a `did you mean` hint), so `null_behavior: fail` no longer compiles as `pass` (RU-053 / CEG-COR-081); off restores Pydantic's silent ignore |
| domain_version_semver_enforced | True | `domain.version` must be `<major>.<minor>.<patch>` with an optional `-<stage>` suffix (seed, discovered, inferred, proposed, reviewed, production) per DOMAIN_SPEC_VERSIONING.md; `latest`, `v2`, `2026-03-01` are refused (RU-057 / CEG-COR-152); off accepts any string |
## Correctness remediation lane L (plan 0d84ec8)
| Flag | Default | Purpose |
|------|---------|---------|
| legacy_chassis_auth_enabled | True | Legacy dict chassis (dev/test only): with `L9_API_KEY` set, `create_app` registers `BearerAuthMiddleware` (`/v1/health` public) and POST `/v1/execute` returns 403 for a tenant outside the token's `allowed_tenants` (with `tenant_auth_enabled`); the factory refuses to build outside dev/local/test while `require_sdk_chassis_in_prod` (RU-082 / CEG-COR-039); off restores the unauthenticated factory |
| legacy_chassis_status_mapping_enabled | True | Legacy dict chassis (dev/test only): `execute_action` attaches an HTTP status hint — circuit open → 503 + `Retry-After`, `ChassisError` → its `status_code`, engine `ValidationError` → 422, other `EngineError` → 500 with its message, else 500 `Internal server error` (no raw exception text) (RU-083 / CEG-COR-087 / CEG-COR-088); off restores 200-for-circuit-open and the keyword mapping |
## Correctness remediation lane J (plan 0d84ec8)
| Flag | Default | Purpose |
|------|---------|---------|
| geodecay_declared_longitude | True | A `geodecay` dimension's declared `candidateprop_lon` / `queryprop_lon` name the longitude operands (default `candidate.lon` / `$lon`, byte-identical when undeclared); freight `deadhead_distance` binds Carrier `currentlon` to Load `pickuplon` (RU-037 / CEG-COR-011); off ignores the declarations |
## Correctness remediation lane K (plan 0d84ec8)
| Flag | Default | Purpose |
|------|---------|---------|
| gds_shared_scheduler_registry | True | Boot registers each started GDS scheduler in `EngineState.gds_schedulers` (the W6-03 health probe reads it); admin `trigger_gds`/`gds_status`/`gds_trigger`/`gds_health` reuse it instead of starting a duplicate, and with `gds_enabled` False register jobs without starting APScheduler (manual trigger only); `EngineState.shutdown` stops every scheduler (RU-007 / CEG-COR-016); off restores the boot-local list and the admin duplicate |
| outcome_schema_unified | True | One outcome record schema (R1a-DEC-02): sync `entity_type=outcome` writes through the `handle_outcomes` writer (domain `feedbackloop.outcome_node_label`, `positive`/`negative`/`neutral` → `success`/`failure`/`partial`, RESULTED_IN, same causal check); outcomes persist optional `fingerprint.dimension_scores` (JSON) and `was_selected`; `score_feedback` projects decoded `dimension_scores` and `OutcomeFeedback` counts success/failure (RU-006 / CEG-COR-015); off restores `:Outcome` + HAS_OUTCOME, no scores, positive/negative classes |
| match_request_contract_admission | True | `handle_match` admits a payload carrying `contract_version` as `MatchRequest` against the tenant's `DomainContract` and maps `direction`/`query.facts`/`top_n` onto the legacy internals; legacy `MatchPayload` unchanged (RU-012 / CEG-COR-063, R1a-DEC-04); off rejects such a payload (no `match_direction`) |
| gate_role_exemption | True | `admission_defects` reports a gate declaring `roleexempt` or `relaxedpenalty` (accepted by the schema, ignored by match: no request role, no relaxed mode), so the loader withholds the pack until a domain needs roles (RU-015 / CEG-COR-080, R1a-DEC-05); no served pack declares them; off admits them (ignored) |

## Stage 2 follow-up — declared domain vocabulary (FEATURE_GATES §32)
| Flag | Default | Purpose |
|------|---------|---------|
| outcome_vocabulary_required_enabled | True | `feedbackloop.outcome_node_label` has no engine default; an outcome write or read on a pack that declares none raises `OutcomeVocabularyUndeclaredError` / `OutcomeNodeLabelUndeclaredError`; freight-matching and mortgage-brokerage declare `TransactionOutcome`; off resolves an undeclared label to `TransactionOutcome` |
| declared_structural_properties_required_enabled | True | Exclusion edge / target property, community property, geo lat/lon/id properties and the Louvain write property are declarations; a pack using one undeclared is withheld (`undeclared structural property: …`) and the compilers raise `UndeclaredStructuralPropertyError`; off restores `EXCLUDED_FROM` / `entity_id` / `community_id` / `communityId` / `lat` / `lon` |
| preference_attention_declared_community_enabled | True | `preference_attention` outcome-side community property is `metadata.outcome_community_property`, defaulting to the candidate's declared one; off restores a hardcoded `community_id` |
| preference_attention_metadata_required_enabled | True | A pack whose `preference_attention` dimension declares no `metadata.success_value` is withheld at admission (`undeclared scoring metadata: …`, reported once); off admits it and the scoring compiler refuses the dimension at match time |

## CEG-NATIVE-CLOSURE-001 GDS flags (lane A2 / N3-N4)

| Flag | Default | Effect |
|---|---|---|
| gds_dependency_barrier_enabled | True | `depends_on` is a run-time barrier: a dependent waits for running/due providers and runs only when every provider's latest attempt is `success`, else records `blocked`; duplicate job names, undeclared-algorithm deps, cycles and their downstream are `refused` and never cron-registered; unknown algorithm is `refused`; off restores registration-order waves |
| gds_prune_failure_partial_enabled | True | A cooccurrence/reinforcement prune failure after the write makes the job `partial` with `prune_error`; off logs it and reports `success` |
| gds_cooccurrence_owned_edges_enabled | True | Cooccurrence pairs only the job's label, MERGEs on owner marker `gds_job`, prunes only owned edges; off restores unscoped pairing and prune |
| gds_health_last_attempt_enabled | True | Admin `gds_health` and the boot GDS probe judge each declared job with `engine.gds.staleness.assess_gds_health`: healthy only when the latest attempt is `success` and the latest success is fresh; `never_run` and any non-success attempt are not healthy; off restores the newest-entry verdict |

## CEG #441 trace-root continuity (D4)

| Flag | Default | Effect |
|---|---|---|
| trace_root_continuity_enabled | True | CEG never starts a second root trace: the SDK audit wrapper's reconstructed request (`ingress_packet_audit_enabled=False`) carries the inbound packet's trace_id; `/v1/execute` uses body trace_id → `X-Trace-ID` → W3C `traceparent` trace-id, assigns a logged root only when none is supplied, and returns it in `X-Trace-ID`; off restores the uuid4 roots |

## Lane D relationship intelligence (FEATURE_GATES "GDS qualified-evidence projection")

| Flag | Default | Effect |
|---|---|---|
| gds_projection_qualified_evidence_enabled | False | A `louvain` job projects only positive, observed relationship evidence (Cypher projection; an edge with neither property is projected as before). Off: negative, reported and inferred evidence shape communities |
| gds_node_similarity_tenant_scoped_enabled | False | A `nodeSimilarity` job runs once per tenant: only that tenant's nodes are compared, the swap touches that tenant's relationships only and stamps `_tenant`, and the Louvain evidence switches apply. This job's earlier cross-tenant relationships are deleted. Off: one database-wide run. Needs `gds_node_similarity_enabled`. FEATURE_GATES "GDS tenant-scoped node similarity (LANE-D)" |
