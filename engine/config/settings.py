"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [config, settings]
owner: engine-team
status: active
--- /L9_META ---

engine/config/settings.py

Application settings via pydantic-settings.
Reads from .env file and environment variables.
Single source of truth for all L9_* configuration.
"""

import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from engine.config.domain_settings import (
    checked_domain_setting_overrides,
    domain_setting,
    domain_setting_dependency_defects,
)

_DEFAULT_SECRETS = frozenset({"password", "change-me-in-production"})

# L5: flags sync_writer_scoped_line_delete_enabled needs on (FROZEN two-writer contract v1).
WRITER_SCOPED_LINE_DELETE_REQUIRES = (
    "sync_provenance_precedence_enabled",
    "sync_declared_projection_enabled",
    "buyer_line_identity_enabled",
    # A1: the writer node is read from the SDK-verified ingress packet, which only
    # the packet-aware handler wrapper receives (chassis/handler_registration.py).
    "ingress_packet_audit_enabled",
)


# A1: the line_provenance values a writer node may be mapped to.
WRITER_PROVENANCE_VALUES = frozenset({"observed", "enriched"})


def writer_scoped_line_delete_missing(config: object) -> list[str]:
    """The prerequisite flags of the two-writer line contract that ``config`` has off."""
    return [name for name in WRITER_SCOPED_LINE_DELETE_REQUIRES if not getattr(config, name)]


# M-P22 / D37 (l-p22-provenance-marker option C): the row writer marker of the two-writer
# contract (engine/sync/row_contract.py LINE_PROVENANCE, kept literal to avoid an import cycle).
LINE_PROVENANCE_MARKER = "line_provenance"


def domain_declares_line_provenance(spec: Any) -> bool:
    """Some ontology node of ``spec`` declares the writer marker ``line_provenance``, and it counts for the domain."""
    ontology = getattr(spec, "ontology", None)
    declared = any(
        prop.name == LINE_PROVENANCE_MARKER
        for node in getattr(ontology, "nodes", None) or ()
        for prop in getattr(node, "properties", None) or ()
    )
    return declared and domain_setting("SYNC_LINE_PROVENANCE_MARKER_ENABLED", spec.domain.id)


def line_provenance_check_applies(config: "Settings") -> bool:
    """The half-configuration flags: precedence on, writer-scoped line delete off."""
    return config.sync_provenance_precedence_enabled and not config.sync_writer_scoped_line_delete_enabled


def line_provenance_configuration_defect(config: "Settings", declaring_domains: Iterable[str]) -> str | None:
    """Why ``config`` must not start with ``declaring_domains`` loaded, or None.

    With precedence on and the writer-scoped line delete off, a target declaring
    ``line_provenance`` is written by the legacy stale-line delete, which matches stale
    lines by line identity alone, so each writer removes the other's keyed lines
    (witness: tests/integration/test_line_provenance_cross_writer_delete.py). Every other
    combination is unaffected: the shipped defaults (both off), the two-writer contract
    (both on) and precedence alone with no domain declaring the marker.
    """
    if not line_provenance_check_applies(config):
        return None
    domains = sorted(set(declaring_domains))
    if not domains:
        return None
    return (
        "sync_provenance_precedence_enabled is on but sync_writer_scoped_line_delete_enabled is off, "
        f"and domain(s) {', '.join(domains)} declare {LINE_PROVENANCE_MARKER!r}: the legacy stale-line "
        "delete would remove lines across writers. Turn sync_writer_scoped_line_delete_enabled on "
        "(two-writer contract) or sync_provenance_precedence_enabled off."
    )


# Under pytest, ignore a developer's local .env so test suites stay hermetic
# and reflect code-level defaults (or explicit monkeypatch/patch overrides)
# rather than whatever opt-in flags the operator activated for local dev.
# "pytest" is guaranteed to be in sys.modules by the time this module is
# first imported during test collection (pytest imports itself before
# collecting conftest.py / test modules).
_ENV_FILE: str | None = None if "pytest" in sys.modules else ".env"


class Settings(BaseSettings):
    """L9 Engine configuration. All env vars prefixed L9_ unless noted."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Project Identity ---
    l9_project: str = "l9-engine"
    l9_env: str = "dev"

    # --- Neo4j ---
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = "password"
    neo4j_database: str = "neo4j"
    neo4j_pool_size: int = 50
    neo4j_max_connection_lifetime: int = 3600
    neo4j_connection_acquisition_timeout: int = 60
    # D8 (FEATURE_GATES "Neo4j Driver Bounds"): GraphDriver.connect() hard-coded
    # its pool (50 / 3600 s / 60 s) and ignored the three settings above, and no
    # query carried a transaction timeout, so a slow statement held a pooled
    # connection past the 30 s TransportHeader.timeout_ms caller budget. The pool
    # now comes from those settings. On (default; hardening that bounds each
    # statement's server-side execution): every query, read and write runs under a server-enforced
    # transaction timeout of neo4j_query_timeout_s, validated to (0, 30) so the
    # execution bound alone is shorter than the caller budget. It is a
    # transaction bound, not a request deadline: connection acquisition (up to
    # neo4j_connection_acquisition_timeout) and the driver's managed-transaction
    # retries are outside it. Off: no driver-side timeout (the server's
    # db.transaction.timeout applies).
    neo4j_query_timeout_enabled: bool = True
    neo4j_query_timeout_s: float = Field(default=25.0, gt=0, lt=30)
    # D6 / SC-002 (FEATURE_GATES §4): ScoreCalibrator.run_calibration reported
    # zero pairs as a pass, and forward_simulate took its ideal DCG from the
    # concrete ranking's own relevances re-sorted, so [a,b,c,d] vs [d] scored
    # NDCG 1.0. On (default; hardening that restores the documented invariant):
    # zero pairs is not a pass and NDCG is NDCG@k over the abstract ranking's
    # top-k relevances. Off: both behave exactly as before.
    calibration_ndcg_abstract_basis_enabled: bool = True
    # SCR-12 (FEATURE_GATES §4): ScoreCalibrator.detect_score_drift and
    # hgkr_utils.check_score_drift dropped ScoreDriftSignal.status and disagreed
    # on a sample with no finite value (drift True / ks 1.0 versus no drift). On
    # (default; hardening): both report status insufficient_data with
    # drift_detected False and zeroed statistics whenever either sample has no
    # finite value, in both drift_canonical_signals_enabled states, and status
    # computed otherwise. Off: main exactly, status None.
    drift_insufficient_data_status_enabled: bool = True

    # CEG-007: there was a `redis_url` here, and a redis service in both compose
    # files, and a redis dependency in requirements — and no `import redis`
    # anywhere under engine/ or chassis/. The declared contract claimed scoring
    # and domain-pack caching that was never built. Operators could not start the
    # api service without Redis running, for a dependency nothing used. All of it
    # is removed; if shared state is wanted later, add it with the code that uses it.

    # --- API ---
    api_port: int = 8000
    api_workers: int = 4
    api_secret_key: str = "change-me-in-production"
    cors_origins: list[str] = []  # Default deny-all; set via CORS_ORIGINS env var

    # --- Domain Packs ---
    # The one pack-root default in engine/ and chassis/ (issue #400 A5): every
    # reader takes its root from here or from an explicit argument. Production
    # never serves from it implicitly — see domains_root_required_in_prod.
    domains_root: Path = Path("./domains")
    # Issue #400 A4: under L9_ENV=prod the pack loader refuses (DomainSpecError
    # naming DOMAINS_ROOT) a root that is not explicitly configured — DOMAINS_ROOT
    # unset, so this default would apply — or that is relative, missing, not a
    # directory or unreadable. Hardening, ships on (C-21). Off: the former
    # behaviour, where a missing root lists zero domains and the service reports
    # healthy. Non-production environments are unaffected either way.
    domains_root_required_in_prod: bool = True

    # Native operator supply chain: opt-in only, existing fixture layout unchanged.
    # Receipt mode reads tenant/current.json and verifies the immutable revision
    # on every load (no cached fallback). In prod it requires an absolute root.
    domain_pack_receipts_enabled: bool = False
    # CIC01-C2 (performance only; C-21: not hardening, so it ships off). In
    # receipt mode every load parsed the revision's YAML again, which is ~95% of
    # a load (a large pack: ~37 ms of ~40 ms). On: the loader keeps, per
    # tenant, the parsed YAML document of the last revision that passed every
    # check, with the sha256 of the bytes it came from, and reuses it while the
    # verified bytes are unchanged. Only that pure parse is reused. Pointer,
    # revision bytes and receipt are still read and verified on every load, and
    # DomainSpec validation and complete admission still run on every load, on a
    # private copy, so no verdict is cached and a refused load keeps nothing.
    # Off: every load parses, byte-identical to before. No effect outside
    # receipt mode. See docs/FEATURE_GATES.md "Receipt-mode revision parse reuse".
    domain_pack_revision_parse_reuse_enabled: bool = False
    # Unsuffixed example versions remain usable unless the operator opts in.
    # The offline publisher always requires reviewed/production, independent of this.
    domain_production_stage_required: bool = False

    # --- Logging ---
    log_level: str = "INFO"

    # --- GDS ---
    gds_enabled: bool = True

    # --- Match result bound ---
    # Scoring dimensions and their default weights are the domain's
    # (scoring.dimensions[*].defaultweight, ceiling checked per direction at
    # spec load, C-22). The former fixed four-dimension weights (structural,
    # geo, reinforcement, freshness) reached no scoring path and were retired.
    max_results: int = 25

    # --- Temporal Decay ---
    # Half-life for causal attribution temporal decay (engine/causal/attribution.py).
    # Stage 2 R10: the former facility/structural half-lives, geo_decay_km,
    # community_cross_bias, outcome_ema_alpha and the melt-flow-index / density
    # resolution tolerances were industry-specific global defaults with no
    # caller anywhere under engine/ or chassis/; they were removed rather than
    # kept as dead configuration. Per-domain tuning belongs in the domain spec.
    decay_transaction_halflife: float = 180.0  # days

    # --- KGE (Phase 4) ---
    kge_enabled: bool = False
    kge_embedding_dim: int = 256  # Must match KGESpec.embeddingdim default (schema.py)
    kge_confidence_threshold: float = 0.3
    # TRC-01 (KGE verified seam reconnaissance, 2026-12-17): a pack whose scoring
    # declares a KGE-family dimension (kge, variantdiscovery, ensembleconfidence)
    # is withheld at admission unless KGE_ENABLED and PARKED_SUBSYSTEMS_ENABLED
    # are both on, so a disabled KGE never scores. Off: such a dimension reads
    # its stored node property whatever those flags say (the pre-gate behavior).
    kge_dimension_admission_gate_enabled: bool = True
    # CEG-KGE-PARK (operator decision 2026-11-14): HopRAG and CompoundE3D are
    # parked — their entry points refuse with ParkedSubsystemError. True only
    # for engine mechanism tests or a recorded un-park decision
    # (docs/PARKED_SUBSYSTEMS.md). Independent of kge_enabled.
    parked_subsystems_enabled: bool = False

    # --- Pareto / Multi-Objective ---
    pareto_enabled: bool = True
    pareto_n_samples: int = 50
    pareto_weight_discovery_enabled: bool = True  # D5 (founder decision 2026-12-31): outcome data now flows; discover_weights also needs the pack's decision_arbitration section
    # NUM-N0: admin discover_weights read ``n_samples`` from the payload with no
    # bound (an O(n^2) Pareto filter in the thread pool) and an uncaught error
    # for a non-integer. On (hardening): the default is ``pareto_n_samples`` and
    # an integer in [1, ``pareto_n_samples_max``] is required, else a
    # ValidationError. Off restores ``int(payload.get("n_samples", 50))``.
    pareto_n_samples_bounds_enabled: bool = True
    pareto_n_samples_max: int = 1000
    # NUM-DIR: discover_weights scalarised every arbitration objective as
    # maximised, so a ``direction: minimize`` objective rewarded higher cost.
    # On (correctness): a minimised objective's score is negated when a weight
    # vector ranks outcomes, matching ``_dominates``. Off restores maximise-all.
    pareto_weight_discovery_direction_enabled: bool = True
    # SI-06: handle_match cut to top_n in Cypher, then ran decision_arbitration's
    # Pareto filter on the cut list as metadata only, so a dominated candidate
    # could hold a top_n slot a non-dominated one lost. On (and the spec declares
    # decision_arbitration objectives): fetch a bounded pool
    # (pareto_integrator.precut_pool_limit), order it by Pareto front, then cut.
    # A missing objective value is never filled with 0.0. Off: unchanged.
    pareto_precut_enabled: bool = False
    # MATH-BUILD: optional joint selection (engine/scoring/joint_selection.py, SciPy
    # MILP from the `solver` extra). On, and the SI-06 pre-cut not active: fetch the
    # same bounded pool, select top_n jointly, keep pool order. Any failure (no SciPy,
    # time limit, infeasible, solver error, checker rejection) returns the default
    # cut plus a logged reason. Off: unchanged. Not a production default.
    joint_selection_enabled: bool = False
    joint_selection_time_limit_seconds: float = Field(default=1.0, gt=0.0, le=30.0)
    # MATH-BUILD PR-2: constraints read from candidate node properties; all empty means
    # score-only. budgets maps a node property to its limit (env JSON, e.g.
    # {"cost_credits": 10}); exclusion: candidates sharing a non-empty value pick at most
    # one; prerequisite: the value names the candidate id required. A missing,
    # non-finite or negative value is unknown evidence: that candidate is held out.
    joint_selection_budgets: dict[str, float] = Field(default_factory=dict)
    joint_selection_exclusion_property: str = ""
    joint_selection_prerequisite_property: str = ""
    # ND-ARB (ceg-scoring-audit L3, D4): decision_arbitration constraints run in
    # the match Cypher, before ORDER BY / LIMIT: a hard constraint is a WHERE on
    # the scoring WITH, a soft penalty multiplies score. No Python post-cut pass.
    # Hardening (gate-then-score in Cypher); off restores the post-cut Python pass.
    match_arbitration_in_cypher_enabled: bool = True
    # ND-TIE (L3, D4): the final ORDER BY breaks score ties on the pack's declared
    # candidate identity, and the per-candidate path collapse orders by the
    # projected dimensions after score. Off restores ORDER BY score DESC alone.
    match_candidate_tiebreak_enabled: bool = True
    # SCR-03 / SCR-04 (ceg-scoring-audit, rule Q2): an unknown constrained value
    # (missing, null, non-numeric, NaN) fails a decision_arbitration constraint
    # (hard: rejected; soft: penalised), and a soft penalty never raises a score
    # (min(score, score * penalty); a null score passes through). Both the Cypher
    # and the Python pass. Off restores "unknown passes" and plain multiplication.
    arbitration_unknown_fails_constraint_enabled: bool = True
    # SC-004 (L3): compute_pareto_front compares the declared dimension names when
    # given, else the union of every candidate's keys, never the first row's keys
    # alone. Off restores candidates[0]'s keys (input-order dependent).
    pareto_front_declared_dimensions_enabled: bool = True

    # --- Wave 1: Invariant & Validation Hardening (seL4-inspired) ---
    domain_strict_validation: bool = True  # W1-01: cross-reference validators at load time
    score_clamp_enabled: bool = True  # W1-02: clamp dimension scores to [0, 1]
    # CEG scoring audit L2 / D3a: null_strategy inherit_prior / population_mean
    # were dead — each computation coalesces its property first, so the outer
    # coalesce never saw a null. On: when the dimension's source property is
    # missing, the dimension takes candidate._prior_<dim> / $_popmean_<dim>
    # (then defaultwhennull); a present property is unaffected. Restores the
    # declared option, so it ships ON. Off: the legacy (dead) wrapper.
    null_strategy_effective_enabled: bool = True
    # CEG scoring audit L2 / D5: a learned DimensionWeight.weight that is not a
    # finite number (NaN, +/-Infinity, a bool or a string) was emitted into the
    # score expression. On: such a weight is ignored on read with a logged
    # reason and the dimension scores with its request / spec weight. Restores
    # the [0, 1] score invariant, so it ships ON. Off: the legacy reader.
    learned_weight_finite_read_enabled: bool = True
    # CEG scoring audit L7 / SCR-01 (rule Q1): a dimension whose pre-learning
    # weight (request override, else spec default) is 0 is excluded from the
    # match: no score term, no projection, no learned-weight multiplier or
    # penalty. Off: it is compiled with coefficient 0, and a learned weight
    # below the penalty threshold turns that 0 into a negative coefficient.
    zero_weight_dimension_excluded_enabled: bool = True
    # L7 / SCR-07: absent_sources resolves each dimension's source property as
    # the compilers do (the defaulted candidateprop, structural declarations,
    # the geodecay longitude, weightedrate's confidence property). Off: only a
    # declared candidateprop is reported.
    absent_sources_compiler_resolution_enabled: bool = True
    # L7 / SCR-08 (rule Q3): weightedrate with a missing confidence property has
    # an unknown confidence: the dimension takes its declared null strategy
    # (defaultwhennull under `zero`) instead of coalescing confidence to 1.0.
    # Off: the legacy coalesce(confidence, 1.0).
    weightedrate_unknown_confidence_enabled: bool = True
    # L7 / SCR-09: compilers read a declared numeric 0 as declared
    # (`x if x is not None else default`, not `x or default`), and
    # lognormalized treats a candidate value <= -1 (log undefined) as unknown,
    # like a missing value. Off: the legacy `or` defaults and log(1 + x).
    scoring_explicit_numeric_defaults_enabled: bool = True
    # L7 / CEG-13: the scoring WITH also projects `<dim>__known` per active and
    # observed-only dimension (its resolved source is present and valid for its
    # operand type: numeric not null and not NaN, temporal / categorical not
    # null), computed while traversal aliases are in scope; handle_match carries
    # it through the per-candidate collapse as `dimension_known` for
    # arbitration. Score values are unchanged. Off: no extra projection.
    dimension_knownness_projection_enabled: bool = True
    strict_null_gates: bool = True  # W1-03: reject gates with null-resolved params
    max_hop_hard_cap: int = 10  # W1-04: maximum hops for traversal patterns
    # GR-1 (CEG-DOMAIN-NEUTRAL-DOGFOOD CENSUS): the `subgraph` action, a bounded breadth-first read
    # anchored on one declared node, over ontology-declared edge types only, tenant-scoped, skipping
    # withdrawn edges. It needs an explicit `subgraph:read` grant outside dev/local/test (never the
    # public-read default) and is not advertised to Gate. Off: the action is refused before any spec
    # load or graph read; nothing else changes. FEATURE_GATES "Subgraph read".
    subgraph_read_enabled: bool = False
    subgraph_max_hops: int = Field(default=3, ge=1, le=10)  # never above max_hop_hard_cap either
    subgraph_result_cap: int = Field(default=200, ge=1, le=1000)  # server-owned; a request may lower it
    param_strict_mode: bool = True  # W1-05: raise on derived parameter resolution failures

    # --- Wave 6: Dormant Feature Activation ---
    gdpr_erasure_enabled: bool = False  # W6-02: GDPR erasure endpoint (opt-in)
    gdpr_dry_run: bool = True  # W6-02: when True, compute erasure scope without executing
    gds_max_staleness_hours: int = 25  # W6-03: max hours before GDS job considered stale
    # GDS-STALE-01: a cron job is stale once it misses its next scheduled run
    # (after its last run) by more than gds_staleness_grace_minutes; a manual
    # job is never stale by age. Off: every job uses gds_max_staleness_hours.
    gds_staleness_per_schedule_enabled: bool = True
    gds_staleness_grace_minutes: int = Field(default=60, ge=0)
    # GDS-CRON-01: a GDS job's cron reads day_of_week as standard crontab
    # (0 and 7 Sunday, 1-6 Monday-Saturday) in the scheduler and the staleness
    # probe alike (engine/gds/cron.py). Off: CronTrigger.from_crontab exactly,
    # APScheduler 3's 0 = Monday, so a numeric weekly job runs a day late.
    gds_cron_posix_weekday_enabled: bool = True

    # --- Wave 2: Refinement-Inspired Scoring ---
    feedback_enabled: bool = True  # W2-02: outcome feedback loop. Default on per founder decision 2026-12-31 (D1); the pack's feedbackloop.enabled still gates per-domain
    confidence_check_enabled: bool = True  # W2-03: ensemble confidence bounds
    monoculture_threshold: float = 0.70  # W2-03: single-dimension dominance cap
    ensemble_max_divergence: float = 0.30  # W2-03: GDS/KGE divergence cap (Wave 6)
    score_normalize: bool = False  # W2-04: post-query min-max normalization (opt-in)
    outcome_persistence_enabled: bool = True  # W2-02b: persist outcomes to PacketStore. Default on per founder decision 2026-12-31 (D3); requires packet_store_enabled + DSN, failures are non-fatal
    # CEG-FIX-001: a RESULTED_IN edge that CausalEdgeRuntimeValidator (R3) rejects
    # is not written; the outcome node still is. Hardening that restores the R3
    # invariant, so it ships on. See docs/FEATURE_GATES.md §18.
    causal_rejection_enforcement_enabled: bool = True
    # CEG-FIX-002: the SDK audit wrapper audits the ingress TransportPacket
    # (Gate's packet_id, trace, correlation, lineage root) instead of a
    # reconstruction. Hardening; read at handler registration. See
    # docs/FEATURE_GATES.md §19.
    ingress_packet_audit_enabled: bool = True
    # CEG #441 (D4): CEG never starts a second root trace. The SDK audit
    # wrapper's reconstructed request (ingress_packet_audit_enabled=False)
    # carries the inbound packet's trace_id, and the legacy /v1/execute route
    # takes the caller's correlation (body trace_id, then X-Trace-ID, then the
    # W3C traceparent trace-id) before assigning one, which it returns in the
    # X-Trace-ID response header. Off restores the uuid4 roots. See
    # docs/FEATURE_GATES.md "Trace-root continuity".
    trace_root_continuity_enabled: bool = True

    # --- Wave 3: Capability & Access Control (seL4-inspired) ---
    tenant_auth_enabled: bool = True  # W3-01: JWT allowed_tenants enforcement
    tenant_auth_bypass_key: str = ""  # W3-01: service-to-service bypass key
    # CEG-AUTH-01: under L9_ENV=prod an unset TENANT_ALLOWLIST denies every tenant
    # instead of admitting every tenant. False restores the pre-CEG-AUTH-01
    # behaviour (admit, with a WARNING) for staging or rollback.
    tenant_allowlist_required_in_prod: bool = True
    capability_auth_enabled: bool = True  # W3-02/W3-03: domain-spec capability model

    # --- Wave 4: State Management & Resilience (seL4-inspired) ---
    neo4j_circuit_threshold: int = 5  # W4-02: consecutive failures before circuit opens
    neo4j_circuit_cooldown: float = 30.0  # W4-02: seconds in OPEN before HALF_OPEN
    neo4j_circuit_half_open_max: int = 3  # W4-02: probe calls allowed in HALF_OPEN
    domain_cache_ttl_seconds: int = 30  # W4-03: TTL for async domain pack cache
    domain_cache_maxsize: int = 100  # W4-03: max entries in domain pack cache
    compliance_flush_interval: int = 60  # W4-04: seconds between compliance audit flushes
    compliance_buffer_max: int = 100  # W4-04: max buffered audit entries before forced flush
    # SonarCloud python:S7497. On: the compliance flush task ends cancelled when
    # cancelled, and shutdown() lets a cancellation of shutdown() itself propagate.
    # Off: the loop returns normally on cancel and shutdown() swallows the
    # CancelledError raised while it waits on the flush task (previous behavior).
    boot_cancellation_propagates: bool = True
    # L9-PARTICIPATION-01. On: Gate_SDK owns registration, re-registration, and
    # /v1/ready. Off: CEG's register_from_env loop owns registration so an
    # operator can roll the cutover back. Ships on — the SDK path is what
    # keeps the node routable after a Gate restart. See docs/FEATURE_GATES.md §17.
    sdk_participation_enabled: bool = True
    # Used only while sdk_participation_enabled is False.
    gate_reregistration_enabled: bool = True
    gate_reregistration_interval_seconds: float = 300.0
    postgres_dsn: str | None = None  # W4-04: asyncpg DSN for ComplianceEngine audit-flush pool.
    # None = compliance audit flush is disabled (flush_audit() no-ops with a warning).
    # Distinct from packet_store_dsn below, which feeds PacketStore's own lazy
    # pool — both may point at the same Postgres instance.

    # --- PERSIST-01: PacketStore persistence (engine/packet/packet_store.py) ---
    # These were read with os.environ.get inside packet_store.py, so the only
    # module that persists packets was configured outside the settings SSOT.
    # The env var names are unchanged (PACKET_STORE_ENABLED, PACKET_STORE_DSN,
    # PACKET_STORE_POOL_MIN, PACKET_STORE_POOL_MAX): pydantic-settings matches
    # field names to env vars case-insensitively. Activation prerequisites for
    # production are in docs/FEATURE_GATES.md §7.
    packet_store_enabled: bool = True  # Default on per founder decision 2026-12-31 (D3); DSN still required for a live store, persist failures are non-fatal warnings
    packet_store_dsn: str | None = None
    packet_store_pool_min: int = 2
    packet_store_pool_max: int = 10

    # --- HEALTH-02 / COMM-01 / COMM-02: health commercial model ---
    # The health surface carries a Seed -> Enrich -> Discover -> Autonomous
    # commercial model (TIER_FEATURES, upgrade prompts, conversion events) that
    # nothing in this deployment bills or entitles. The request's self-declared
    # `tier` must never grant capabilities. Off (the default): every call runs
    # with the engine's full health capabilities, and upgrade prompts and
    # conversion-event tracking are suppressed. On: the server-owned
    # `health_entitled_tier` decides the capability set and the conversion
    # funnel is active. See docs/FEATURE_GATES.md §22.
    health_commercial_mode_enabled: bool = False
    # Used only while health_commercial_mode_enabled is True. Must be a key of
    # engine.health.health_schemas.TIER_FEATURES; anything else resolves to seed.
    health_entitled_tier: str = "seed"
    # BATCH-01 / BATCH-02: server-owned ceilings for health_batch_assess. A
    # request may lower either value; it can never raise it above these.
    health_batch_max_entities: int = 100
    health_batch_cost_ceiling_usd: float = 10.0
    # Server-owned cost model for health_batch_assess (operator decision
    # 2026-11-15: the enrichment trigger and its ROI priority moved to EIE).
    # Estimated cost of one entity that has a gap (a critical gap or an
    # enrichment target); an entity with no gap costs 0 and is not eligible.
    # 0.05 is below the retired priority's estimate for a typical entity (2
    # critical + 3 scoring gaps: 11,200 tokens at $5/M = $0.056), so the
    # default $10 ceiling admits at least as many such entities (200) as before
    # (178) — more than the default 100-entity window. See FEATURE_GATES §22.
    health_batch_entity_cost_usd: float = Field(default=0.05, ge=0.0)

    # CEG-008: `match` and `sync` route queries to a Neo4j database named after
    # the domain id, and nothing ever created it — Neo4j does not create
    # databases implicitly, so on a fresh instance every sync and match failed
    # with an ExecutionError until an operator ran CREATE DATABASE by hand.
    # With this on, GraphDriver provisions the database on first use (once per
    # database per process). Off by default: CREATE DATABASE is an Enterprise
    # Edition administrative command requiring privileges a read-only
    # deployment is not expected to hold. Either way the failure now names the
    # missing database and the command that provides it.
    auto_create_domain_database: bool = False
    # D8 (campaign LAST-MILE-MATCHING-2026-11-30, lane l-schema): init_schema
    # ran only as the admin subaction, so the graph-inference trigger stayed
    # inert ("obligation constraint missing") and spec-required properties were
    # unenforced until an operator called it. On: GraphLifecycle.startup runs
    # init_schema for every loaded domain (idempotent: CREATE ... IF NOT EXISTS);
    # a domain whose schema cannot be initialised while Neo4j is reachable fails
    # startup. Off: the pre-D8 boot (admin init_schema only). FEATURE_GATES §14a.
    init_schema_at_boot_enabled: bool = True
    # CEG-006: the `health_*` admin subactions make engine/health/api.py
    # reachable; the surface needs its own gate. Active (operator decision
    # 2026-11-15): EIE's enrichment trigger reads readiness through Gate
    # `health-assess`. CEG dispatches no enrichment: the trigger lives in EIE.
    health_api_enabled: bool = True
    # CEG-009: some domain packs compile to Cypher that cannot execute (a
    # `RELATES_TO` fallback for gates written with `pattern`/`condition`, scalar
    # `queryparam` values emitted as parameter names such as `$85.0`, or a
    # `strictwhen` no compiler consumes). The loader detects this generically
    # for every pack (engine.config.loader.admission_defects) and withholds the
    # pack. Turning this on serves packs whose gates are known not to execute.
    unvalidated_domain_packs_enabled: bool = False
    # A pack may declare `domain.activation: dormant` to stay withheld until an
    # operator decides otherwise (e.g. a new behavioral surface whose owner has
    # not cleared it for traffic). This is the generic replacement for the
    # per-domain flags the loader used to carry; the engine itself names no
    # domain. Default off: dormant packs are not served.
    dormant_domain_packs_enabled: bool = False

    # --- Wave 7: Explicit Tenant Database Binding ---
    # W7-01 / DB-STRICT-01: GraphDriver.execute_query / execute_write require an
    # explicit database=. Shipped False while callers were audited; the audit
    # (2026-10-22) found every engine caller names its database, so the default
    # is now True and an omitted database= is a programming error, not a silent
    # landing on the shared 'neo4j' database. False restores the fallback.
    strict_tenant_database: bool = True
    # W7-02 / seam audit 2026-09-02: the legacy chassis (dict ExecuteRequest, no Gate
    # provenance, api-key auth) is a direct-ingress side door. Default ON: startup
    # fails unless L9_CHASSIS=sdk outside dev/local/test.
    require_sdk_chassis_in_prod: bool = True

    # --- Stage 2: domain-neutral Cypher (CEG Stage 4 real-Neo4j proof) ---
    # P4 / C-14: a gate's explicitly declared `nullbehavior: pass` was overridden
    # by the per-type default (FAIL for boolean, freshness, traversal) because
    # the schema default is also PASS. On: a declared value wins; undeclared
    # keeps the per-type default. Off: the legacy override. Ships on — the spec
    # is the source of truth (C-12); flip off to reproduce pre-Stage-2 ranking.
    gate_explicit_nullbehavior: bool = True
    # P4: handle_match identified candidates by a hardcoded `entity_id`
    # property (Pareto front ids, causal explanations), a PlasticOS convention.
    # On: the id property is the one the domain declares — the sync endpoint's
    # `idproperty` for the candidate label, else the node's first required
    # property — with `entity_id` as the final fallback. Off: `entity_id` only.
    spec_declared_candidate_id: bool = True
    # P4: the `type: traversal` gate compiled to
    # `exists((candidate)-[:E]->(t:Label {prop: $param}))`, which Neo4j 5
    # rejects ("PatternExpressions are not allowed to introduce new variables"),
    # and its null wrapper tested `candidate.<prop>` although `candidateprop`
    # names the TARGET node's property. On: the gate compiles to
    # `EXISTS { MATCH (candidate)-[:E]->(t:Label) WHERE t.prop = $param }` and
    # null handling checks the query parameter only. Off: the legacy predicate.
    # Ships on — the legacy form cannot execute on any supported Neo4j.
    traversal_gate_exists_subquery: bool = True
    # P3: a `childsync` endpoint copied the child collection onto the parent via
    # `SET n += row` (Neo4j rejects a list of maps as a property) and
    # `childtoparent` emitted `(n)-[:T]<-(c)`, which is not Cypher. On: the
    # parent SET null-overrides child fields, children are created inside
    # FOREACH, and childtoparent emits `(n)<-[:T]-(c)`. Off: the legacy
    # UNWIND-based path. Ships on — the legacy path cannot execute.
    childsync_foreach_projection: bool = True
    # Typed sync contract (2026-11-11): node sync wrote `SET n += row{.*}`, so a
    # row stored every key it carried, declared or not, and the childsync and
    # taxonomy Cypher assumed shapes the spec could not declare. On: the
    # generator writes only the target node's declared, storable properties
    # (`SET n += row.node`, built by `SyncGenerator.project_batch` from the
    # spec), each childsync child only the properties its item map and child
    # node both declare (a `managedby: static` child is written on create
    # only) and a `list<scalar>` taxonomy field links one node per element.
    # Ships on — it restores "the domain spec is the single source of truth".
    # Off: the `row{.*}` contract and the childsync_foreach_projection paths.
    # (Admission of the declarations themselves is unconditional: loader.py.)
    sync_declared_projection_enabled: bool = True
    # Buyer capability lines (G02). On: a childsync that declares edgeidentity
    # MERGEs one relationship per line_id and writes the declared edge
    # properties there (parent fromrow keys fill an item that omits them; the
    # child node stays the taxonomy). A traversal gate's edgepredicates are
    # AND-ed inside the same EXISTS, so polymer, direction and form are one
    # line. Ships on — it restores the invariant that a buyer is a stored In
    # line with a form, and that two lines are not one directionless edge.
    # Off: the relationship is unkeyed and edgepredicates are not compiled.
    buyer_line_identity_enabled: bool = True
    # F-S4-6 (CEG-DOMAIN-NEUTRAL-DOGFOOD S4 finding): a node sync's taxonomy
    # edge whose target node does not exist links nothing (the OPTIONAL MATCH
    # finds no target). Report (ships on): before the write, one read-only check
    # per taxonomy edge, and the edges not written per type in
    # `taxonomy_unlinked`. Off: no check runs and the sync path is exactly the
    # previous one. Refusal (ships off): such a batch is refused before anything
    # is written, so the caller syncs the targets first; it runs the checks
    # whatever the report flag says. Off: the write is unchanged.
    sync_taxonomy_unlinked_report_enabled: bool = True
    sync_taxonomy_missing_target_refused_enabled: bool = False
    # An UNWINDMERGE row that omits a property its target node requires and the
    # database enforces (a retired entity: its id and no values) can only update
    # a node that exists. On: such a row whose node does not exist is left out
    # of the write and counted in `unmatched_count`. Off: its MERGE creates a
    # node the database refuses, and the whole batch fails with it.
    sync_incomplete_row_update_only_enabled: bool = True
    # Value provenance precedence (#351 revision, operator-approved 2026-11-24).
    # EIE syncs consumer-observed and enriched values; a pack declares each
    # governed property X beside X_provenance: enum[observed|enriched]. On: the
    # sync Cypher (node properties, childsync child nodes and line edges) keeps
    # the stored value when the incoming one is null, or when it is enriched (an
    # absent companion counts as enriched) and the stored provenance is
    # observed; otherwise it writes the value and its provenance. Admission
    # refuses a malformed companion. Requires sync_declared_projection_enabled.
    # Off: last write wins, as before. Ships off; the rail enables it per run.
    sync_provenance_precedence_enabled: bool = False
    # STALE-ROW-GUARD: a node sync endpoint that declares `staleguard: true` skips a row whose
    # `sync_version` is lower than the stored one, by the stale-write comparison provenance precedence
    # already uses, and nothing else of precedence. The skipped row is counted in `stale_count`, not in
    # `synced_count`; a row without a version is never stale. Requires sync_declared_projection_enabled.
    # Off, or not declared: the endpoint's Cypher is byte-identical. FEATURE_GATES "Stale row guard".
    sync_stale_row_guard_enabled: bool = False
    # Unlive two-writer contract refusal (operator decision M16 = BOTH, 2026-12-01).
    # On, while sync_provenance_precedence_enabled is off: handle_sync refuses a
    # whole batch, before anything is recorded or written, when any row carries
    # enriched provenance (line_provenance, any X_provenance, or any line item
    # provenance exactly equal to "enriched"), raising
    # TwoWriterContractNotLiveError: without precedence an enriched value would
    # overwrite an observed one. Observed and unmarked rows are unchanged; with
    # precedence on this flag changes nothing. Off: today's behaviour, byte for
    # byte. Ships on.
    sync_unlive_contract_refusal_enabled: bool = True
    # Two-writer buyer lines (L5, FROZEN two-writer contract v1, operator D14).
    # On: a node sync target that declares line_provenance: enum[observed|enriched]
    # names its writer per row (system of record observed, enrichment writer enriched). The stale-line delete
    # removes only keyed lines of the row's own provenance (legacy unlabelled lines
    # count as observed), each writer has its own version (sync_version_observed /
    # sync_version_enriched), enriched may fill a null value on an observed line,
    # admission refuses a malformed row alone, and the ack carries
    # l9.ceg.sync-ack/v1 rows and line counts. Requires
    # sync_provenance_precedence_enabled, sync_declared_projection_enabled and
    # buyer_line_identity_enabled (refuses to start otherwise). Off: today's Cypher.
    sync_writer_scoped_line_delete_enabled: bool = False
    # DOMAIN-SETTINGS: off for a domain named in DOMAIN_SETTING_OVERRIDES, a `line_provenance` its pack
    # declares is an ordinary optional field and not the two-writer marker: the pack loads and its rows
    # are written whatever the two settings above say, and a row labelled `enriched` is refused as
    # with the contract off. Only a domain can switch it off. FEATURE_GATES "Domain settings".
    sync_line_provenance_marker_enabled: bool = True
    # A1 writer attestation (FROZEN two-writer contract v1 addendum, Gate DG2 = C):
    # the verified packet's provenance.original_source_node -> the only
    # line_provenance that node may declare. Deployment identity, not domain pack:
    # empty in code, set by the deployment (env SYNC_WRITER_NODE_PROVENANCE, JSON).
    # An unmapped node refuses every row (writer_node_unmapped), so an unset map
    # fails closed. Enforced only with the flag above.
    sync_writer_node_provenance: dict[str, str] = Field(default_factory=dict)
    # L10 (FROZEN two-writer contract addendum A2, D18-D21): an undeclared key on an
    # enriched row or keyed line item is captured as xenr_<name> (with
    # xenr_<name>_provenance "enriched" and an optional xenr_<name>_confidence)
    # within the D21 bounds, never from an observed row; an enriched value's
    # X_confidence companion is stored beside it and moves with it; the ack adds
    # ack_extensions l9.ceg.sync-ack/v1.1 (ack_schema unchanged); the admin
    # extensions_report subaction reads what was captured; pack admission refuses
    # xenr_ declarations. Requires sync_writer_scoped_line_delete_enabled
    # (refuses to start otherwise). Default off until proven. Off: today's Cypher.
    sync_enriched_extension_capture_enabled: bool = False
    # L10 D22: with capture on, a sync of a node (or keyed line) copies a captured
    # xenr_<name> into the newly declared property <name> where that is null
    # (provenance enriched, confidence moved with it) and then removes the xenr_
    # copy. Off: captured values stay until promoted. No effect with capture off.
    sync_extension_promotion_enabled: bool = True
    # Null and non-finite match scores stay ineligible. Off restores the previous
    # wire, where a missing score was sent as 0.0 and could be ranked.
    null_score_ineligible_enabled: bool = True
    # The match consumer contract (entity_ref, eligible, rank, score_scale,
    # contributions, missing evidence). Off leaves the pre-contract row shape.
    match_consumer_contract_enabled: bool = True
    # AG-04R GAP-1: a dimension whose dimension_known is False is missing evidence,
    # not a zero contribution. Off: feature_contributions and missing_evidence
    # come from absent_sources alone, as before.
    match_consumer_knownness_missing_evidence_enabled: bool = False
    # AG-04R GAP-5: feature_contributions[].contribution is the weighted amount the
    # dimension adds to the score (effective weight x dimension value); the raw
    # value stays in dimension_scores. Off: the raw dimension value, as before.
    match_consumer_weighted_contribution_enabled: bool = False
    # AG-04R GAP-2: feature_contributions[].evidence_refs carry the candidate's
    # evidence reference from the property the feature catalog names
    # (evidence_ref_property), validated against ENTITY_REF_PATTERN; an invalid or
    # missing reference is never emitted, and a required feature without one is
    # listed in missing_evidence. Off, or no property declared: evidence_refs stay [].
    match_consumer_evidence_refs_enabled: bool = False
    # GR-EVREF B (F-S4-5, S4-R R3): feature_contributions[].evidence_refs also carry the
    # evidence_ref of the edges a dimension declares in `evidence_edges` (typed, directed hops from
    # the candidate within max_hops), read by one bounded Cypher query over the returned rows,
    # deduplicated, ordered and capped; `evidence_refs_dropped` counts stored values that are not
    # a namespaced ref (never rewritten). Needs the match consumer contract (it fills the
    # contributions). Off, or no dimension declares evidence_edges: contributions are unchanged
    # (FEATURE_GATES "Dimension evidence edges").
    match_dimension_evidence_edges_enabled: bool = False
    # Most edge evidence refs one feature contribution reports (bounded).
    match_dimension_evidence_edges_limit: int = Field(default=10, ge=1, le=100)
    # AG-04R GAP-3: candidates excluded by gates are appended to `candidates` after
    # every ranked row, as ineligible rows (eligible false, rank and score null)
    # carrying their failed gates as FailedGate entries. Ranked rows, their order,
    # rank, score, top_n and total_candidates are unchanged. Off: no diagnostic
    # query runs and `candidates` is the ranked list only.
    match_gate_exclusion_diagnostics_enabled: bool = False
    # Most excluded candidates one match reports (bounded; ordered by candidate id).
    match_gate_exclusion_diagnostics_limit: int = Field(default=20, ge=1, le=1000)
    # GR-GATEDIAG (F-S4-4): with the exclusion diagnostics on, each failed *exclusion* gate also
    # names the nodes that blocked the candidate (`blocking_nodes`: node_id, label, edge_type,
    # ordered by node id) and whether the list was capped (`blocking_nodes_truncated`). Computed
    # in the diagnostic Cypher. A traversal-gate failure is a missing path, so it has no blocking
    # node. Off: failed-gate entries carry neither key (FEATURE_GATES "Gate blocking nodes").
    match_gate_blocking_nodes_enabled: bool = False
    # Most blocking nodes one failed gate reports (bounded).
    match_gate_blocking_nodes_limit: int = Field(default=10, ge=1, le=100)
    # GR-EVREF (F-S4-5): each returned match row carries `evidence_refs`, the `evidence_ref` of the
    # traversal-step and traversal-gate edges that admitted the candidate (every traversal row of it
    # that passes the match's gates, and the edges a traversal gate itself binds), deduplicated,
    # ordered and capped, plus `evidence_refs_dropped`, the count of stored values that are not a
    # namespaced ref (never rewritten). Computed in the match Cypher after the ranking LIMIT.
    # Off: rows carry neither key and the query is unchanged (FEATURE_GATES "Edge evidence refs").
    match_edge_evidence_refs_enabled: bool = False
    # Most evidence refs one match row reports (bounded).
    match_edge_evidence_refs_limit: int = Field(default=10, ge=1, le=100)
    # FACT-STATUS: for a direction the pack's `factstatus` block names, each ranked match row carries
    # `fact_status` (confirmed / unconfirmed / retired, per fact and for the row), read in the match
    # statement itself, and the response lists `retired_candidates`: the ones whose asked facts are all
    # withdrawn. It reports stored evidence and decides nothing: no gate, score or order reads it.
    # Off, or no block: every query and answer is byte-identical. FEATURE_GATES "Fact status".
    match_fact_status_enabled: bool = False
    # Most facts one row, and most rows `retired_candidates`, reports (bounded; a cut is stated).
    match_fact_status_limit: int = Field(default=50, ge=1, le=200)
    # M2-L5A (M2-P04 gap 3): each ranked match row lists, in `null_passed_gates`,
    # the gates with null behaviour PASS that it passed because a candidate
    # property the gate tests is null. Off: no such key; which candidates pass,
    # their scores and order never depend on it. FEATURE_GATES "Null-pass gate marker".
    match_null_pass_gate_marker_enabled: bool = False
    # ADR-115: a pack's `parametergroups` (tier tables) are resolved per match and enforced by its
    # georadius gates; geodecay dimensions that name a group score a plateau, then fall to 0 at the
    # limit; the response reports what was applied in `parameter_groups`. Off: the groups and the
    # georadius gates are not in force; Cypher, parameters and response are as without them.
    match_parameter_groups_enabled: bool = False
    # WP2.1: each match row lists, in `evidence_gaps`, the stored candidate fields whose value is
    # missing behind its `missing_evidence` dimensions and its gates: {field, owner (candidate),
    # node_label, source (dimension | gate), source_ids, gate_critical, priority_score,
    # researchable}. The response lists once, in `query_evidence_gaps`, the declared request
    # fields a gate null-checks that resolved to null (same shape, owner `query`). The fields come
    # from the scoring and gate compilers' own resolution; the priority is health's formula over
    # the weights this match applied. A present value is never listed, and a source that is not a
    # plain stored property (traversal alias, community, customcypher) is `researchable: false`.
    # Rows the gate-exclusion diagnostics append carry it too. Needs the match consumer contract.
    # Off: neither key, response byte-identical. FEATURE_GATES "Match evidence gap fields".
    match_evidence_gap_fields_enabled: bool = False
    # GR-KNOWN (F-S4-2): each match row reports `known_weight_fraction`, the share of the effective
    # score weight whose dimensions are known for that row (sum of |weight| over known dimensions /
    # sum over all weighted dimensions, in [0, 1]), computed in the match Cypher from the projected
    # `dimension_known`. Off: no such key (FEATURE_GATES "Knownness coverage and abstention").
    match_knownness_coverage_enabled: bool = False
    # GR-KNOWN: a row whose unknown weight (1 - known_weight_fraction) exceeds
    # `match_knownness_max_unknown_weight` is not ranked: unknown dimensions contribute nothing, so its
    # order against known rows would rank unknown utility as lower utility. It is ordered after every
    # ranked row in the Cypher, keeps its partial score, and is reported with eligible false, rank null
    # and abstained "insufficient_evidence"; total_candidates counts ranked rows only. Off: unchanged.
    match_knownness_abstain_enabled: bool = False
    match_knownness_max_unknown_weight: float = Field(default=0.4, ge=0.0, le=1.0)
    # GR-3: render the pack's explanation catalog (DomainSpec.explanations) onto match rows. Each row
    # of a pack that declares a catalog carries `recommended_actions` ({action_id, when, message}: the
    # catalog actions whose trigger - missing_evidence, failed_gate, ineligible - matches the row, in
    # catalog order; low_score has no threshold and never fires) and its `feature_contributions` follow
    # the catalog's contribution_ordering. Off, or no catalog: unchanged (FEATURE_GATES "Explanation catalog").
    match_explanation_catalog_enabled: bool = False
    # CEG-DOMAIN-NEUTRAL-DOGFOOD GAP-4: a match response carries its evaluation
    # coordinates. `evaluation` names the served spec revision and its digest and a
    # deterministic `evaluation_id` over (tenant, spec digest, normalized request);
    # `scoring_meta.weights_used` is the per-dimension weight scoring applied. The
    # per-call `query_id` is kept. Off: response unchanged (`weights_used` is the
    # request weights, no `evaluation` key). FEATURE_GATES "Match evaluation coordinates".
    match_evaluation_coordinates_enabled: bool = False
    # OUTCOME-BIND (VERIFY PREREG F4, S5): `match` adds `match_id` (its per-call
    # `query_id`), and `outcomes` accepts `evaluation_id` + `spec_digest` (GAP-4
    # coordinates) as a pair, stores both on the outcome node, and refuses a
    # `spec_digest` that is not the tenant's served revision
    # (OutcomeEvaluationMismatchError). No pair, no binding. Off: both handlers are
    # byte-identical and the keys are ignored. FEATURE_GATES "Outcome evaluation binding".
    outcome_evaluation_binding_enabled: bool = False
    # WP3 (closed-loop): `outcomes` attaches the scoring context CEG itself served. With the
    # flag on, the handler reads CEG's own audited response to the match the outcome cites
    # (`PacketStore.get_match_response(tenant, match_id)`) and, when the cited candidate was
    # recommended in it, stores that row's `dimension_scores`, `active_dimensions` and
    # `candidate_count` on the outcome node in place of whatever the caller's fingerprint held
    # for them, and the effective `dimension_weights` only when the match recorded them. A
    # payload spec_digest / evaluation_id / fingerprint.match_direction that contradicts the
    # record attaches nothing. The node also stores where the scores came from
    # (`scoring_context_source`: ceg_recorded_match | caller | none, with
    # `scoring_context_weights_recorded`, `scoring_context_candidate_rank`,
    # `scoring_context_match_packet_id`), the reply adds `scoring_context`
    # (recorded | caller | none), and the PacketStore outcome linkage uses the resolved row.
    # A keyed replay reads no store. Needs the match stored (PACKET_STORE_ENABLED + DSN at
    # match time, packet_store.sql re-applied). Off: byte-identical, no store read.
    # Gate-routed requests: the SDK passes `tenant` = packet org_id while the audit row is
    # stored under actor_tenant = packet actor. With the flag on, when the chassis bound an
    # ingress actor that differs from `tenant` (engine/packet/actor_context.py), both the read
    # and the outcome linkage key on `actor_tenant = actor AND org_id = tenant` (RLS GUC =
    # actor). Equal, no actor bound, or flag off: the actor is `tenant`. `org_id = tenant` always holds.
    # FEATURE_GATES "Outcome fingerprint from the recorded match".
    outcome_fingerprint_from_recorded_match_enabled: bool = True  # Default on per founder decision 2026-12-31 (D3, WP3 recorded-match binding); needs PacketStore rows, absence falls back to caller fingerprint
    # OUTCOME-UNATTACHED: both outcome writes also return `resulted_in_edges` (the
    # candidate-to-outcome edges the creating write made), and `outcomes` adds
    # `outcome_not_attached: true` when the causal gate allowed the edge but the
    # outcome has none (a candidate_id that matched no node). A keyed write stores the
    # count and its causal decision on the outcome and a replay is judged by them, so it keeps
    # the first write's signal. Off: byte-identical.
    # FEATURE_GATES "Outcome unattached signal".
    outcome_unattached_signal_enabled: bool = False
    # Sync ingress validation: every node-endpoint row is checked against the
    # tenant spec's declared types (SyncRowContract) before compliance logs the
    # request or any Cypher runs; any defect refuses the whole batch, listing
    # every defect as `row <i> <field>: expected <declared>, got <actual>`.
    # No coercion (a JSON string is never parsed into a list). Ships on.
    sync_row_type_validation_enabled: bool = True
    # Undeclared row keys. Off (default): dropped by the declared projection,
    # counted in the response (`undeclared_properties`) and logged by name.
    # On: refused as defects with the rest of the batch.
    sync_undeclared_property_refusal_enabled: bool = False
    # CEG-009b: GateSpec declares `queryparam_min` / `queryparam_max` (range,
    # query-window form) and `candidateprop_start` / `candidateprop_end`
    # (temporalrange, candidate-window form), and GateCompiler ignored all
    # four: a query-window range compiled against the placeholder `$value`
    # and a candidate-window temporalrange against `candidate.timestamp`,
    # which no such candidate carries. On: the declared fields are honoured.
    # Off: the legacy fragments, kept for C-21 rollback only; neither executes
    # faithfully. See docs/FEATURE_GATES.md §21.
    gate_declared_bounds_enabled: bool = True

    # EIE-008 / CEG-006: emit `graph-inference-result` to EIE through Gate. EIE
    # advertises and implements the consumer side end to end; nothing here ever
    # produced the packet, so the feedback loop had no producer. Off by default:
    # each emission queues re-enrichment targets and so spends EIE budget.
    graph_inference_feedback_enabled: bool = False
    # QM.POC0.CEG.GRAPH_EVIDENCE.002A: relationship evidence sync for `targetedge`
    # endpoints. On (default, operator decision 2026-10-30): every declaration,
    # tenant and evidence guard still applies, and the per-type uniqueness
    # constraint requires Neo4j Enterprise 5.7+. Off: such an endpoint is refused
    # and no evidence edge is written, whatever the tenant spec declares; node
    # sync is unaffected either way. See docs/FEATURE_GATES.md §28.
    relationship_sync_enabled: bool = True
    # ceg-scoring-audit L1 (D1): declared temporal value types. On (hardening:
    # restores the declared type): node sync projects a declared datetime / date
    # / duration to the driver-native value (Neo4j DateTime / Date / Duration)
    # and refuses a timezone-naive datetime at ingress. Off: the ISO strings are
    # stored as sent and a naive datetime is accepted. See docs/FEATURE_GATES.md
    # "Declared temporal value types".
    sync_temporal_native_values_enabled: bool = True
    # ceg-scoring-audit L1-duration (hardening: restores the ISO 8601 invariant):
    # a declared duration accepts exactly P[nY][nM][nW][nD][T[nH][nM][nS]] with
    # at least one component, T followed by a time component, and a decimal
    # fraction only on the last component present (the grammar EIE#427 shares).
    # Off: the legacy regex, which also accepts several fractional components
    # (P1.5Y2.5M). See docs/FEATURE_GATES.md "ISO 8601 duration grammar".
    iso8601_duration_strict_enabled: bool = True
    # D1 / ND-SERIAL: deflate_egress normalises Neo4j and Python temporals in
    # engine_data to ISO-8601 once, in place, and raises EgressValueError for a
    # non-finite float. Off: a temporal or Infinity crashes egress (legacy).
    egress_value_normalisation_enabled: bool = True
    # D1: a freshness gate on a date-declared property compares against date();
    # off: always datetime(), which is null (fails) against a native Date.
    freshness_gate_declared_temporal_enabled: bool = True
    # T05: a targetedge sync buffers its compliance mutation record only after the
    # write committed (checks still run first), so a refused or rolled-back batch
    # leaves no 'Sync ... batch_size=N' success entry. Off: recorded before the write.
    relationship_sync_audit_on_commit_enabled: bool = True
    # D-9 (#386): a relationship row's `observed_association` is always checked
    # against CEG's own `observedfrom`. On: an observed row for an endpoint that
    # declares `observedfrom` must carry it. Off until EIE sends the key; must be
    # on before production/live acceptance. §28.
    observed_association_required: bool = False
    # A1: graph_evidence_priority_v1 dedupes on (relationship_type, evidence_ref),
    # the identity relationship sync writes. Off: evidence_ref alone. §28.
    evidence_identity_per_type_enabled: bool = True
    # M2-L9 (relationship-evidence withdrawal contract v1, CEG side): a relationship
    # row may carry `evidence_version` and `op: assert|withdraw`. A withdrawal marks
    # one (_tenant, type, evidence_ref) edge `_withdrawn` (nothing is deleted) when its
    # version is strictly newer; a strictly newer re-assertion reinstates it; each row
    # gets an outcome in `relationship_rows`; graph-evidence scoring skips withdrawn
    # edges. Off (default): the new keys stay unknown keys, byte-identical to before.
    relationship_withdrawal_enabled: bool = False
    # WITHDRAWN-READERS (contract v1, CEG readers): with relationship_withdrawal_enabled
    # also on, every reader that traverses a declared edge skips one marked `_withdrawn`,
    # in Cypher (`coalesce(r._withdrawn, false) = false`): traversal and exclusion
    # gates, traversal steps, the evidence mirrors, preference_attention, the causal
    # serializer and attribution, resolve degree and structural similarity, and the GDS
    # projections and jobs (a native projection that would read a withdrawn edge is
    # replaced by the Cypher one; otherwise it stays native). A reinstated
    # edge counts again. Requires relationship_withdrawal_enabled.
    # Off: every query is byte-identical. FEATURE_GATES "Withdrawn edges excluded".
    withdrawn_edges_excluded_enabled: bool = False
    # DOMAIN-SETTINGS: a domain's own values for a closed list of settings, as JSON
    # `{"<domain id>": {"RELATIONSHIP_WITHDRAWAL_ENABLED": true}}`: RELATIONSHIP_WITHDRAWAL_ENABLED,
    # WITHDRAWN_EDGES_EXCLUDED_ENABLED, SYNC_STALE_ROW_GUARD_ENABLED, MATCH_FACT_STATUS_ENABLED,
    # SYNC_LINE_PROVENANCE_MARKER_ENABLED. Every
    # other domain keeps the process value. Any other name, a value that is not true/false, or a domain
    # with no pack directory stops the start. Read through engine/config/domain_settings.py only.
    # Empty (default): every domain has the process value. FEATURE_GATES "Domain settings".
    # NoDecode: the validator reads the JSON text itself, so a name given twice is refused, not dropped.
    domain_setting_overrides: Annotated[dict[str, dict[str, bool]], NoDecode] = Field(default_factory=dict)
    # GATE-KEY-01: SDK /v1/execute accepts a Gate-claiming packet only when it is
    # signed under a key id in L9_GATE_SIGNING_KEY_IDS (required in staging/prod,
    # where hmac-sha256 is refused). Off: the claim-only gate-only check, under
    # which any peer whose key CEG verifies can claim Gate and pick the tenant.
    gate_signing_key_binding_enabled: bool = True
    # SCORING-GATE-01: the Gate-routed `score` action (handle_score_remote). Off
    # (default; production stays off pending operator approval): the action is
    # refused before any spec load or graph read. On still requires an explicit
    # tenant `score:read` grant, a -reviewed/-production spec with relevance and
    # declared evidence types, and evidence_identity_per_type_enabled. §29.
    remote_score_enabled: bool = False
    # SCR-06 (L8): the score evidence reader reports the edges it cannot parse;
    # an entity whose only evidence is malformed, or whose malformed edge may
    # share an identity with a valid one, abstains with `malformed_evidence`,
    # and every entity carries `malformed_evidence_count`. Off: a malformed edge
    # is dropped and its entity can read as `no_evidence`. FEATURE_GATES §38a.
    score_malformed_evidence_abstention_enabled: bool = True
    # SCR-13 (L8): admin score_feedback proposes a nudge for a dimension only
    # when each outcome class holds at least feedback_min_samples_per_class
    # scored outcomes. Off: one sample per class is enough. FEATURE_GATES §38a.
    feedback_per_class_minimum_enabled: bool = True
    feedback_min_samples_per_class: int = Field(default=5, ge=1)
    # SCR-05 (L8): a GATE hop whose status carries no information (PENDING,
    # DELEGATED, unknown) maps to trust 0.5, the value a symmetric Bayesian
    # update treats as uninformative. Off: 0.60. Dormant module. §38a.
    hop_trust_neutral_uninformative_enabled: bool = True
    # SCR-11 (L8): ImportanceScorer.compute raises for a vertex absent from
    # visit_counts (as documented) and the importance Cypher scores its
    # default when $total_visits is null or <= 0. Off: an unknown vertex scores
    # 0.0 and the division is unguarded. Dormant module. §38a.
    importance_strict_inputs_enabled: bool = True

    # Correctness remediation lane A (plan 0d84ec8, RU-001..RU-060)
    # Each flag ships on (a correctness fix); off restores the pre-fix behaviour.
    # RU-001 / CEG-COR-001: handle_match RETURNs the active dimension scores as a
    # `dimension_scores` map so Pareto, arbitration and confidence checks see
    # real values. Off: `RETURN candidate, score`.
    match_dimension_projection: bool = True
    # RU-011 / CEG-COR-033: `WITH *` between the traversal clauses and the gate
    # WHERE so gates filter candidate rows even after a trailing OPTIONAL MATCH
    # (whose own WHERE only nulls optional variables). Off: WHERE follows the
    # traversal clauses directly.
    gate_where_row_scope: bool = True
    # RU-036 / CEG-COR-007: a candidate with k matching traversal paths produced
    # k rows and LIMIT counted rows. On: after scoring, keep each candidate's
    # highest-scoring row (`head(collect(...))` over score-ordered rows) before
    # ORDER BY / LIMIT. Off: one row per path.
    match_collapse_traversal_rows: bool = True
    # RU-032 / CEG-COR-167: the W2-03 monoculture check reads weight x value per
    # dimension (ScoringAssembler.last_effective_weights), its share of the score,
    # instead of raw dimension values. Off: raw values (annotate_candidates).
    monoculture_weighted_contribution: bool = True
    # SCR-13 / ceg-scoring-audit L10 (operator decision 2026-11-27): both W2-03
    # producers write `confidence_flag` as list[str] on every candidate they
    # annotate: [] (no flag), [x] or [x, y], monoculture first. Off: a bare
    # string for one flag, a list for two, the key absent for none.
    confidence_flag_list_enabled: bool = True
    # RU-016 / CEG-COR-171: handle_match backfills queryschema defaults before
    # resolving derived parameters, so a derivation over an omitted defaulted
    # field sees its default. Off: resolve first, backfill after.
    query_defaults_before_derived: bool = True
    # RU-009 / CEG-COR-018: match `weights` are validated as the per-dimension
    # weights scoring applies for the direction (override, else spec default),
    # after the domain loads; unknown weight keys are rejected (R1a-DEC-06).
    # Off: only the supplied keys are summed, before the domain loads.
    match_effective_weight_validation: bool = True
    # SC-003 request part (ceg-scoring-audit L3, D3): request weights must be a
    # mapping of finite numbers in [0, 1] (no str / bool / list / None / nan / inf),
    # checked whatever score_clamp_enabled says. Off restores the clamp-gated
    # float() coercion.
    match_request_weight_strict_enabled: bool = True
    # RU-004 / CEG-COR-014: legacy resolve raises ValidationError when the CREATE
    # returned no row (source or target not found) instead of reporting
    # `resolved`. Off: `resolved` regardless of the result.
    resolve_requires_created_edge: bool = True
    # RU-005 / CEG-COR-056: handle_outcomes stores map-valued fingerprint fields
    # (dimension_weights) as sorted-key JSON the counterfactual reader decodes.
    # Off: the str(dict) writer (the reader stays tolerant of both).
    outcome_map_json_encoding: bool = True
    # RU-013 / CEG-COR-074: when the probed tenant has no pack, handle_health
    # reports the number of loaded packs instead of listing every domain id.
    # Off: the id list.
    health_probe_domain_count_only: bool = True
    # RU-060 / CEG-COR-169: UNWINDMATCHSET sync statements RETURN count(n) and
    # handle_sync reports that as synced_count plus unmatched_count. Off: no
    # RETURN and synced_count = len(batch).
    sync_count_from_write_result: bool = True
    # RU-003 / CEG-COR-003: every domain-bearing admin subaction's domain_id must
    # equal the packet tenant (identity contract; mirrors HEALTH-05); a differing
    # value is rejected before any load or query, and evaluate matches as the
    # tenant. Off: the caller-chosen domain_id.
    admin_tenant_bound_domain: bool = True
    # SERVED-SPEC-ID (#400 F4): admin get_domain / list_domains add `schema_version` (the
    # DomainSpec contract version, DOMAIN_SPEC_SCHEMA_VERSION, every spec is validated against) to
    # each served_revision, beside its digest, version and stage. Admin responses only: the
    # ServedRevision record, match `evaluation.served_revision` and OUTCOME-BIND are unchanged.
    # Off: the responses are byte-identical.
    admin_served_revision_schema_version_enabled: bool = False
    # Correctness remediation lane B (plan 0d84ec8, RU-017..RU-031)
    # RU-017 / CEG-COR-006: pricealignment divided candidate.<p> / $<q>, which
    # Cypher evaluates as INTEGER division when both are integer-stored
    # (450/500 -> 0). On: both operands are wrapped in toFloat(). Off: the
    # legacy expression, for C-21 rollback only.
    pricealignment_float_division: bool = True
    # RU-018 / CEG-COR-025: arbitration helpers (pareto_integrator) looked up a
    # dimension with `or`, so a genuine 0.0 fell through to `<d>_score` or was
    # treated as absent and skipped its hard constraint. On: presence is tested
    # with `is None` (dimension_scores[d] -> d -> d_score). Off: legacy truthiness.
    arbitration_zero_score_present: bool = True
    # RU-019 / CEG-COR-026: the decision_arbitration Pareto front maximised
    # every objective and was unbounded. On: ParetoObjectiveSpec.direction
    # 'minimize' is honoured and the front is trimmed to
    # ParetoConfigSpec.front_size_limit by composite score (R1b-DEC-04 A).
    # Off: maximise-all, unbounded.
    arbitration_objective_direction: bool = True
    # RU-022 / CEG-COR-030: ScoringAssembler.load_learned_weights read
    # DimensionWeight by `dimension_name` / `domain_id`, properties the writer
    # (SignalWeightCalculator, keyed {dimension, tenant}) never sets, so learned
    # weights were always {}. On: the reader filters on {tenant: $tenant} and
    # dw.dimension. Off: the legacy (inert) reader. FEEDBACK_ENABLED stays the
    # global gate (default False).
    learned_weights_tenant_keyed: bool = True
    # RU-023 / CEG-COR-083: learned multipliers (up to signal_weights.max_weight)
    # pushed the positive weight sum past the C-22 ceiling, and a learned 0.0
    # was dropped by a truthiness filter. On: a 0.0 row is loaded (and takes
    # the penalty branch) and the non-penalised coefficients are rescaled to
    # their pre-learning sum. Off: multiply-only, truthiness filter.
    learned_weight_renormalization: bool = True
    # RU-027 / CEG-COR-116: SignalWeightCalculator computed the CI as
    # 1.96*sqrt(lift*(1-min(lift,1))/n), which is 0.0 for every lift >= 1, so a
    # single winning outcome got confidence 1.0. On: the CI of the win-rate
    # proportion (Agresti-Coull), divided by the base win rate. Off: legacy.
    signal_weight_proportion_ci: bool = True
    # RU-028 / CEG-COR-117: ScorePropagator matched each prior outcome of the
    # candidate and then every DimensionWeight, so one event multiplied
    # boost_factor by factor^k and reported k*|dw| affected, unbounded. On:
    # outcomes are collapsed to one existence row, SET runs once per
    # DimensionWeight and the result is clamped to signal_weights
    # [min_weight, max_weight]. Off: the legacy query.
    propagation_single_application: bool = True
    # FEEDBACK-IDEMP-01: handle_outcomes minted a fresh outcome_id per call and
    # ScorePropagator never read it, so a retried outcome multiplied every
    # DimensionWeight boost_factor again. On: a caller-supplied outcome_id is
    # the replay key (MERGE under a uniqueness constraint; a conflicting replay
    # is refused) and propagation claims the outcome node under a write lock,
    # applying once per outcome_id (requires propagation_single_application).
    # Off: server-minted ids and the unclaimed propagation query.
    outcome_idempotency_enabled: bool = True
    # OUTCOME-ID-CONSTRAINT (closed-loop): a keyed outcome write ran
    # `CREATE CONSTRAINT ... IF NOT EXISTS` in an auto-commit transaction on every call, so
    # concurrent first callers deadlocked on the schema lock and lost their outcome (the WP5
    # weight-admission pattern). On: the handler reads SHOW CONSTRAINTS first and creates the
    # outcome_id constraint only when absent, in a managed (driver-retried) transaction,
    # re-reading it after a failure within a bounded number of attempts; an established
    # database runs no schema statement per request. Off: the per-write auto-commit statement.
    # FEATURE_GATES "Outcome id constraint ensure".
    outcome_id_constraint_ensure_enabled: bool = False
    # CIC01-C3 (convergence, measured): relationship sync and a keyed outcome write each ran one
    # schema statement per request (`CREATE CONSTRAINT ... IF NOT EXISTS`, or `SHOW CONSTRAINTS`
    # under outcome_id_constraint_ensure_enabled) for a constraint a database needs once: 1 of the
    # 2 driver round trips of such a request. On: a constraint this process confirmed is not
    # ensured again for 30 s, per (driver, database, constraint statement), in a bounded memo on
    # EngineState; the first request, a request after expiry, a failed ensure and a failed guarded
    # write all ensure before writing, as today. Off: one ensure per request, statements and order
    # unchanged. FEATURE_GATES "Constraint ensure memo".
    constraint_ensure_memo_enabled: bool = False
    # L8 item 3: an outcome whose payload names `query_entity_id` is also linked
    # the way `preference_attention` reads it — (query entity)-[outcome_relation]
    # ->(outcome), the outcome under the dimension's success property, the
    # candidate's community copied onto it. Off: only the candidate's own outcome
    # edge, which preference_attention never reads. FEATURE_GATES §30a.
    outcome_preference_history_enabled: bool = True
    # FEEDBACK-PARTIAL-01: a ConvergenceLoop stage that raised escaped
    # handle_outcomes after the outcome node was written, so the caller got an
    # error with no record of what was applied. On: each stage is isolated and
    # the feedback metadata reports status complete|partial with per-stage
    # results. Off: the first stage failure propagates.
    feedback_partial_results_enabled: bool = True
    # CEG-462 (FEATURE_GATES §34): the propagation stage multiplied every tenant
    # DimensionWeight.boost_factor by a hand-set 1.15 that nothing reads. Off
    # (default): skipped and reported as not applied. On: legacy, rollback only.
    feedback_boost_propagation_enabled: bool = False
    # CEG-462 (§34): on, each recalculation appends one append-only
    # DimensionWeightChange per dimension, in one transaction. Off: no history.
    # This flag never decides whether a weight moves.
    learned_weight_change_record_enabled: bool = True
    # CEG-462 (§34): the only switch under which a recalculation writes
    # DimensionWeight.weight (read by scoring). Off (default): an unapplied
    # candidate. On: approved automatic recalculation. The operator owns this
    # decision (issue #462, Decision 1).
    learned_weight_auto_apply_enabled: bool = False
    # WP5 (§34): admin apply_weight_proposal {recalculation_id, approver, reason}
    # admits one recorded, evidence-backed candidate into DimensionWeight.weight
    # under the same lock, as a new applied DimensionWeightChange, and
    # {revert_recalculation_id, ...} writes the recorded prior back. Off
    # (default, C-21): both forms answer "disabled" and nothing is written; the
    # {current_weights, proposed_weights} form computes and never persists.
    learned_weight_admission_enabled: bool = True  # Default on per founder decision 2026-12-31 (D2): human admission of evidence-backed candidates; learned_weight_auto_apply_enabled stays off
    # RU-029 / CEG-COR-118: DriftDetector treated only a both-empty window pair
    # as insufficient data, so an empty baseline (the first drift_window_days)
    # scored divergence 1.0 and raised alert=True. On: either window empty is
    # insufficient_data (with both counts). Off: legacy both-empty only.
    drift_requires_both_windows: bool = True
    # SI-29 (2026-10-11 audit): three score/outcome drift detectors with
    # different semantics and no canonical claim. On: score-distribution drift
    # has one canonical signal (calibration.score_distribution_drift, mean +
    # KS); ScoreCalibrator.detect_score_drift and hgkr_utils.check_score_drift
    # delegate to it and an empty sample is insufficient data, not drift;
    # DriftDetector labels its result as outcome dimension-mix drift. Off:
    # each detector's legacy verdict.
    drift_canonical_signals_enabled: bool = False
    # Correctness remediation lane C (plan 0d84ec8, RU-020..)
    # RU-020 / CEG-COR-027..029: admission_defects also compiles every declared
    # direction's scoring clause and withholds a pack whose scoring refuses to
    # compile, references a $parameter nothing binds (population_mean's
    # $_popmean_<dim> unless the pack declares it), or declares an HGKR option
    # whose candidate property no node declares (inherit_prior /
    # structural_similarity).
    # Such a pack failed every match (ValueError / ParameterMissing) or silently
    # degraded. Off: admission checks gates only, as before. Ships OFF (owner
    # decision 2026-10-29): freight-matching keeps being served as on main
    # until the operator enables withholding.
    scoring_admission_check_enabled: bool = False
    # CEG scoring audit L2 / D3 (operator decision 2026-11-26, option A): a
    # structurally invalid scoring declaration is refused at the schema owner
    # when the DomainSpec loads — a non-finite or negative defaultweight, a
    # non-finite defaultwhennull, duplicate dimension names, an unknown key on
    # a scoring dimension, aggregation: multiplicative (never compiled),
    # preference_sample_size: auto (never resolved), an arbitration constraint
    # naming an undeclared dimension, and preference_attention when no
    # traversal step binds `qe`. Hardening that restores the declared scoring
    # contract, so it ships ON. Off: such packs load as before (rollback).
    # scoring_admission_check_enabled is unchanged: cross-reference defects
    # (an unbound $_popmean_<dim>) stay under that default-off flag.
    scoring_spec_strict_validation_enabled: bool = True
    # RU-039: a pack admission serves must execute for every declared match
    # direction. On: admission_defects also requires TraversalAssembler to
    # assemble each direction and every $parameter in gates, traversal and
    # scoring to be one handle_match binds (queryschema field, derived
    # parameter, scoring queryprop, top_n or a compiler-bound literal). Off:
    # the previous checks only. Ships OFF (owner decision 2026-10-29):
    # mortgage-brokerage keeps being served as on main until the operator
    # enables withholding.
    admission_checks_full_match: bool = False
    # RU-041 / CEG-COR-019: an exclusion gate always anchors its edge at the
    # matched candidate. One declaring fromnode/tonode, or whose ontology edge
    # does not start at a candidate label of its direction(s), compiled to a
    # NOT EXISTS that is always true (mortgage blacklist_exclusion). On: the
    # compiler refuses such a gate, so admission withholds the pack. Off: the
    # legacy always-true fragment. Ships OFF (owner decision 2026-10-29), so
    # mortgage-brokerage is served as on main until the operator enables it.
    exclusion_endpoint_validation: bool = False
    # RU-042 / CEG-COR-020, CEG-COR-021: a gate's null policy was applied to
    # `candidate.<candidateprop>` and `$<queryparam>` whatever the predicate
    # tested — range FAIL passed NULL bounds, derived-bound range and
    # candidateprop exclusion null-checked a property they never read, and
    # temporalrange checked an undeclared `$<queryparam>`. On: each handler
    # reports the operands it tests and the wrap applies PASS (a NULL operand
    # imposes no constraint on its side) or FAIL (any NULL rejects) to exactly
    # those. Off: the previous fragments.
    gate_null_operands_from_predicate: bool = True
    # RU-043 / CEG-COR-022: a composite's subgates were also compiled as
    # top-level filters (an OR composite degenerated to AND), and a subgate
    # scoped to another direction was compiled inside the composite anyway.
    # On: subgates referenced by a composite applicable to the direction are
    # skipped at top level (compile_all_gates and compile_relaxed), and a
    # subgate scoped away from the direction being compiled is refused.
    # Off: the legacy compilation. Specs without composites are unaffected.
    composite_subgate_scoping: bool = True
    # RU-052 / CEG-COR-079: freshness `maxagedays` defaulted to 1 for any
    # falsy value (0 -> 1 day) and a negative age compiled to a cutoff in the
    # future. On: the default applies only when maxagedays is absent, and a
    # value < 1 is refused at compile, so admission withholds the pack. Off:
    # the legacy coercion.
    freshness_maxagedays_validated: bool = True
    # Correctness remediation lane D (plan 0d84ec8, RU-061..RU-077)
    # RU-061 / CEG-COR-008: the prohibited-factor check compared only
    # GateSpec.candidateprop/queryparam, exact-case. On: every compiled
    # property reference (gate min/max/start/end fields, scoring dimension
    # candidateprop/queryprop, sync-row keys at any depth) is compared
    # casefolded. Off: the legacy two-field exact-case check.
    prohibited_factor_full_coverage: bool = True
    # RU-062 / CEG-COR-009: PIIHandler detection descended only into dicts, so
    # PII inside lists (match `candidates`, childsync rows) was never redacted,
    # and redact()/mask_fields() mutated the caller's nested dicts. On: lists
    # and tuples are traversed with index-aware paths (`a[0].b`) and edits copy
    # every container on the edited path. Off: dict-only, legacy copies.
    pii_redaction_recursive: bool = True
    # RU-065 / CEG-COR-052/053: the compliance audit buffer grew without bound
    # when no Postgres pool was configured, a configured pool failed every
    # flush (metadata dict bound to JSONB) and handle_match / handle_sync
    # re-raised that failure after the Neo4j work succeeded. On: the buffer is
    # bounded by compliance_buffer_max (oldest dropped, count logged; every
    # entry is still emitted to the l9.audit log), metadata is bound as JSON
    # text, and a request-path flush failure is logged, not raised. Off:
    # unbounded retention and propagation.
    compliance_audit_soft_sink: bool = True
    # RU-063 / CEG-COR-050: ProhibitedFactorsSpec.auditonviolation was read
    # nowhere, so a blocked attempt left no audit trail. On: every violation
    # raised through ComplianceEngine first emits one CRITICAL `denied` entry
    # (regimes as compliance_tags, gate/dimension/endpoint/row path and the
    # field name, never a value) when the domain's auditonviolation is true.
    prohibited_factor_violation_audit: bool = True
    # RU-064 / CEG-COR-051: ComplianceEngine probed a nonexistent
    # `compliance.pii.additional_fields`, so declared PII fields that no
    # built-in hint matched survived raw and `handling: hash` became deletion.
    # On (with pii_redaction_recursive): when compliance.pii.enabled, declared
    # fields + candidatefields are PII by exact case-insensitive key at any
    # depth, and every detected field is transformed per PIISpec.handling
    # (hash -> SHA-256 digest, redact -> fixed marker, encrypt/tokenize fail
    # closed to the marker). Off: built-in inference with key deletion only.
    pii_declared_fields_enforced: bool = True
    # RU-067 / CEG-COR-055: attribution weighted one share per PATH row, so a
    # touchpoint reached by several paths (diamonds, parallel edges) split or
    # overwrote credit (linear summed to 0.6, first_touch to 0). On: rows are
    # collapsed to unique touchpoint ids keeping the minimum-distance row,
    # whose ages feed temporal decay. Off: per-row weighting.
    causal_attribution_unique_touchpoints: bool = True
    # SI-27 (2026-10-11 audit): first_touch / last_touch / position_based
    # ordered touchpoints by path distance, not by time. On: touchpoints are
    # ordered by the timestamp property their label declares
    # (CausalEdgeSpec.source_timestamp_property); a touchpoint with no
    # declared property or a NULL value is excluded and counted
    # (untimestamped_touchpoints). Off: distance order.
    causal_attribution_time_ordered: bool = False
    # RU-068 / CEG-COR-057: CausalCompiler matched source and target
    # by a hardcoded `entity_id` (an outcome node has only `outcome_id`),
    # emitted `AND $confidence >= <literal>` without a WHERE when temporal
    # validation was off, and MERGEd on `created_at: datetime()` so every
    # repeat created a parallel edge. On: declared identities (`outcome_id`
    # for the outcome label), one WHERE with `$confidence_threshold`, MERGE on
    # the type with ON CREATE / ON MATCH SET; AttributionCalculator reads each
    # touchpoint's declared id per label (PO-04). Off: the legacy Cypher.
    causal_edge_declared_identity: bool = True
    # RU-069 / CEG-COR-058: CausalEdgeRuntimeValidator looked a
    # CausalSubgraphSpec edge up by record["edge_type"], which sync records do
    # not carry, so declared temporal_validation was skipped for every sync
    # batch. On: the batch edge_type is used. Off: the record key.
    causal_validator_batch_edge_type: bool = True
    # RU-076 / CEG-COR-125: safe_eval ignored keyword arguments, so
    # round(2.567, ndigits=2) returned 3 and max(x, key=y) returned x. On: a
    # call with keywords raises ValueError. Off: keywords silently dropped.
    safe_eval_reject_keywords: bool = True
    # RU-074 / CEG-COR-121: CausalSubgraphSerializer matched `[r:T]` (one
    # hop), so match explanations never went deeper than 1. On: `[:T*1..N]`
    # with N = max_depth clamped to [1, causal.chain_depth_limit]. Off: the
    # fixed one-hop pattern.
    causal_serializer_variable_depth: bool = True
    # RU-075 / CEG-COR-122: CounterfactualGenerator emitted the same
    # (change_weight, <dim>_weight_increase) once per qualifying positive and
    # queried a hardcoded :TransactionOutcome. On: duplicates suppressed and
    # the domain's feedbackloop.outcome_node_label used. Off: legacy.
    counterfactual_dedupe_and_spec_label: bool = True
    # SI-26 (2026-10-11 audit): counterfactual scenarios called a
    # co-occurrence frequency (share of compared positives carrying the
    # factor) "confidence" and asserted counterfactual_outcome "success"
    # without testing an intervention. On: the value is stored as `support`
    # with `support_basis`, the outcome is "untested" and `claim` is
    # "co_occurrence"; spec.min_confidence is applied as a minimum support.
    # Default on by operator decision 2026-11-24 (F08). Off: legacy fields
    # (the documented rollback).
    counterfactual_support_semantics_enabled: bool = True
    # Correctness remediation lane E (plan 0d84ec8, RU-078..RU-090)
    # RU-078 / CEG-COR-040, -095: PacketStore keyed packet_store.content_hash
    # on the payload hash, so two requests with an equal payload collided, the
    # second pair's lineage insert broke the FK and the whole pair rolled back.
    # Child rows were also rewritten for a packet whose INSERT was skipped. On:
    # content_hash is the SDK transport_hash (packet identity), the INSERT
    # skips on ON CONFLICT (packet_id) so a re-delivered row stored under the
    # legacy key is skipped instead of raising on packet_store_pkey, and a
    # skipped packet writes no hop/delegation/lineage rows. Off: the legacy key
    # and unconditional child rows (C-21 rollback).
    packet_store_packet_identity_dedup_enabled: bool = True
    # RU-079 / CEG-COR-042: packet_store.sql's RLS policies compare rows to
    # current_setting('app.current_tenant') and nothing set it, so a DSN that
    # connects as an l9_product member had every write rejected (swallowed).
    # On: persist and record_outcome run `set_config('app.current_tenant',
    # <tenant>, true)` inside their transaction before writing. Off: no GUC.
    packet_store_rls_tenant_session_enabled: bool = True
    # RU-084 / CEG-COR-043: infer_geography_from_postal_code bucketed the
    # five-digit ZIP with a threshold ladder (30301 Atlanta -> Midwest, 60601
    # Chicago -> South) and labelled foreign postcodes (75001 Paris) with a US
    # region. On: USPS first-digit zones and a declared non-US `country`
    # yields no inference. Off: the legacy ladder.
    inference_geo_usps_zones_enabled: bool = True
    # RU-088 / CEG-COR-097: infer_buyer_persona matched keywords as substrings
    # ('Marketing Coordinator' -> executive via 'coo', 'DevOps Engineer' ->
    # operations via 'ops'). On: whole title tokens only. Off: substrings.
    # The keywords themselves are the domain's declaration (Stage 2 follow-up).
    inference_persona_token_match_enabled: bool = True
    # RU-089 / CEG-COR-098: infer_company_size_tier used `or` to pick a field
    # (employee_count=0 fell through to employees) and parsed both values in
    # one try (an unparseable employee count discarded a valid revenue), and
    # infer_email_domain_from_website kept the port ('acme.com:8443'). On:
    # is-None fallback, per-field parsing, and the URL hostname. Off: legacy.
    inference_input_parsing_strict_enabled: bool = True
    # RU-086 / CEG-COR-093: the SDK audit wrapper (chassis/handler_registration
    # .py) recorded a failed pair for a raising handler but not for one the SDK
    # cancelled on timeout (CancelledError bypasses `except Exception`). On:
    # the cancelled call persists one ('<action>', 'failed') pair under
    # asyncio.shield, then the cancellation is re-raised. Off: no pair.
    packet_audit_on_cancel_enabled: bool = True
    # RU-090 / CEG-COR-099: CapabilityValidator.validate_action checked the
    # presented object, so a forged Capability reusing a registered id, an
    # unexpired copy of an expired record, or an in-place `expires_at = 0`
    # edit all validated. On: the object must equal the registered record and
    # activity is read from the record; expires_at enters proof_hash (the
    # admin delegate_capability response therefore shows a new proof_hash).
    # Off: the legacy checks and hash input.
    capability_record_binding_enabled: bool = True
    # CAP-TENANT-01 (W2): admin revoke_capability revoked any registered id and
    # capability_audit counted the whole registry, so any tenant holding
    # admin:write could revoke another tenant's capability and its children.
    # On: revoke requires the caller to own the capability (its tenant or an
    # ancestor's in the derivation chain) and refuses an unowned id with the
    # same error as an unknown one; audits count only the caller's capabilities.
    # Off: the registry-wide legacy behaviour.
    capability_tenant_binding_enabled: bool = True
    # Correctness remediation lane F (plan 0d84ec8, RU-093..RU-103)
    # RU-094 / CEG-COR-035: a HALF_OPEN probe cancelled before it produced a
    # result (the SDK runtime's wait_for timeout) returns its probe slot. Off:
    # the slot leaks and three cancelled probes wedge the breaker until restart.
    neo4j_circuit_release_cancelled_probes: bool = True
    # RU-093 / CEG-COR-034: neo4j ClientError (syntax, constraint, missing
    # database, null MERGE key) is a per-request fault and no longer counts
    # toward opening the process-wide Neo4j breaker; AuthError/TokenExpired/
    # Forbidden still count. Off: every exception counts.
    neo4j_circuit_ignore_client_errors: bool = True
    # RU-095 / CEG-COR-170: with auto_create_domain_database on, breaker
    # admission happens before first-use provisioning, so an OPEN breaker
    # rejects without attempting CREATE DATABASE. Off: provision, then admit.
    neo4j_provision_inside_breaker: bool = True
    # RU-096 / CEG-COR-036: the GDS execution DAG is keyed by job name, so two
    # jobs sharing an algorithm both schedule. Off: algorithm-keyed DAG (the
    # last same-algorithm job declared silently replaces the others).
    gds_dag_job_identity_by_name: bool = True
    # RU-097 / CEG-COR-037: the temporal-recency overlay aggregates per
    # (src, dst) (newest interaction wins), re-scores every existing overlay
    # edge each run, and prunes on score OR age > max_age_days. Off: the
    # per-row create and score-only prune, under which aged edges never decay.
    gds_temporal_recency_decay_existing: bool = True
    # RU-098 / CEG-COR-168: co-occurrence power-law pruning orders each node's
    # edges by weight (elementId tie-break) and deletes an edge only when both
    # endpoints prune and neither keeps it. Off: unordered per-endpoint prune
    # that can leave hubs below their keep count and differs run to run.
    gds_cooccurrence_deterministic_prune: bool = True
    # RU-100 / CEG-COR-086: GDS job history timestamps (and the job start /
    # duration clock) are timezone-aware UTC, so staleness is the same under
    # any process TZ. Off: naive local time, which consumers read as UTC.
    gds_history_utc_timestamps: bool = True
    # CEG-GDS-SIM: a GDS job declaring ``algorithm: nodeSimilarity`` runs
    # gds.nodeSimilarity.write over its projection and replaces its declared
    # writeedge relationships. Off: the job is skipped with an explicit reason
    # (no write), as before this flag existed it fell to "unknown algorithm".
    gds_node_similarity_enabled: bool = False
    # CEG-NATIVE-CLOSURE-001 F04: a job's depends_on is a run-time barrier.
    # Before a dependent job runs (cron or manual) every job providing each
    # declared algorithm must have no run in flight, no cron fire due, and a
    # latest attempt of `success`; otherwise the dependent records `blocked`
    # and writes nothing. A dependency on an undeclared algorithm, a cycle and
    # any job downstream of either are `refused` (never cron-registered) and an
    # unknown algorithm is `refused`, not `skipped`. Independent jobs are
    # unaffected. Off: registration-order waves only, cycle members in a
    # fallback wave, unknown algorithm `skipped`.
    gds_dependency_barrier_enabled: bool = True
    # CEG-NATIVE-CLOSURE-001 F05: a cooccurrence or reinforcement prune that
    # fails after its edges were written makes the job `partial` with
    # `prune_error` (written edges stay for the retry). Off: the failure is
    # logged and the job reports `success`.
    gds_prune_failure_partial_enabled: bool = True
    # CEG-NATIVE-CLOSURE-001 G10/X06: cooccurrence pairs only nodes of the
    # job's label, writes edges carrying the owner marker gds_job=<job name>
    # (MERGE on it, so another producer's edge of the same type is never
    # re-weighted), and prunes only edges it owns. Off: any label pairs, the
    # MERGE adopts an existing edge, the prune counts and deletes any edge of
    # the type.
    gds_cooccurrence_owned_edges_enabled: bool = True
    # CEG-NATIVE-CLOSURE-001 F06/F07: admin gds_health and the boot W6-03 probe
    # judge each declared job with engine.gds.staleness.assess_gds_health:
    # healthy only when its latest attempt is `success` and its latest success
    # is fresh; failed/skipped/partial/blocked/refused and never_run are not
    # healthy. Off: the newest entry's timestamp alone decides, and the probe
    # reports `ok` while no job has run.
    gds_health_last_attempt_enabled: bool = True
    # ── CEG-M2B-EVIDENCE-INTEGRITY, lane M2-L8 (default-off, appended) ──
    # Louvain projects and writes one tenant at a time. Tenants are the distinct
    # `_tenant` of the job's projected nodes, narrowed to the tenant allowlist when
    # one is configured. A projected node without `_tenant`, or a failed tenant
    # read, fails the job closed (no write). Each tenant's projection holds only its
    # nodes and the relationships whose endpoints (and own `_tenant`, when set) are
    # that tenant's; each tenant writes its own community id range. Off: one
    # native projection over the whole domain database, byte for byte.
    # FEATURE_GATES "GDS tenant-scoped projection and evidence filter (M2-L8)".
    gds_tenant_scoped_projection_enabled: bool = False
    # A relationship whose `expires_at` has passed at run time is left out of the
    # Louvain projection (a Cypher projection; tenant-scoped when the flag above is
    # on). Off: expired relationships are projected as before. Same section.
    gds_projection_evidence_filter_enabled: bool = False
    # LANE-D (relationship intelligence; EIE P-11 fix option B; default-off): only
    # positive, observed relationship evidence shapes a Louvain community. A
    # relationship whose `polarity` is not "positive" or whose `assertion_status`
    # is not "observed" is left out of the projection (a Cypher projection, as the
    # two flags above). A relationship carrying neither property (not written by
    # relationship evidence sync) is projected as before. Off: negative, reported
    # and inferred evidence are projected, byte for byte. FEATURE_GATES "GDS
    # qualified-evidence projection (LANE-D)".
    gds_projection_qualified_evidence_enabled: bool = False
    # LANE-D (facility similarity; default-off): a `nodeSimilarity` job runs once per
    # tenant. Only nodes carrying that tenant's `_tenant` are compared, over a Cypher
    # projection that honours the three evidence switches above and
    # `withdrawn_edges_excluded_enabled`; the swap deletes and writes that tenant's
    # relationships only and stamps `_tenant` on each. A relationship this job wrote
    # between nodes of different tenants, or to a node with no tenant, is deleted.
    # Off: one database-wide projection and swap, byte for byte. Needs
    # `gds_node_similarity_enabled`. FEATURE_GATES "GDS tenant-scoped node
    # similarity (LANE-D)".
    gds_node_similarity_tenant_scoped_enabled: bool = False
    # RU-101 / CEG-COR-059..061: entity resolution threads and validates the
    # batch threshold, verifies each member against the chosen canonical,
    # MERGEs RESOLVED_FROM (at most one per pair, no cycles) and skips batch
    # entities by entity id. Off: the previous merge behaviour. The path is also
    # gated per domain by semantic_registry.enabled (default False).
    entity_resolution_merge_integrity: bool = True
    # RU-103 / CEG-COR-177: behavioral similarity matches both entities with
    # the entity label and the label's declared id property (PO-04; that part
    # also follows spec_declared_candidate_id). Off: label-less entity_id match,
    # which counts outcomes of same-id nodes of other labels.
    resolution_behavioral_label_scoped: bool = True
    # CEG-NATIVE-CLOSURE-001 F03: the resolution candidate prefilter admits a
    # candidate sharing any declared comparison property value (not only the
    # first), never admits a node without the declared id, orders the capped
    # read by shared-value count then id. Off: the previous first-property
    # prefilter. Either way the verified resolver excludes already-resolved
    # nodes before LIMIT (entity_resolution_merge_integrity).
    resolution_prefilter_recall_enabled: bool = True
    # Correctness remediation lane G (plan 0d84ec8, RU-108..)
    # RU-108 / CEG-COR-044: readiness coerced an absent field confidence to 0,
    # so a fully populated entity with no confidence map scored 0.0/F, and
    # health_batch_assess / health_report dropped a supplied map. On: a
    # populated field counts unless an explicit confidence < 0.70 discounts
    # it, batch/report forward `field_confidences`, and blocking_fields names
    # exactly the uncounted gate fields. Off: the legacy coercion.
    health_absent_confidence_counts_enabled: bool = True
    # RU-109 / CEG-COR-045: build_field_map marked only `candidateprop` as
    # gate-critical, so a range gate's candidateprop_min/max (and a
    # temporalrange's candidateprop_start/end) were "low" and an entity missing
    # every bound scored 95/A. On: all five declared keys are gate-critical.
    # Off: candidateprop only.
    health_range_gate_fields_enabled: bool = True
    # RU-110 / CEG-COR-046: a blocked readiness (gate completeness < 0.50)
    # reported gate_score * 100, so gc=0.49 scored 49.0 while gc=0.50 could
    # score 40.0. On: the blocked score is the 60% gate component
    # round(gate_score * 60, 2), always < 30. Off: gate_score * 100.
    health_blocked_score_scale_enabled: bool = True
    # WP2.1: health credits a scoring dimension's weight to its declared `candidateprop`, which is
    # not always what the scoring compiler reads: geodecay also reads the longitude, weightedrate
    # the confidence, an undeclared `candidateprop` falls back to the compiler's default property,
    # and a customcypher or alias-owned dimension reads no candidate property at all. On: the
    # weight goes to every stored candidate property `ScoringAssembler.dimension_source` names
    # (the resolution the match side's `evidence_gaps` uses) and to nothing else, so health and a
    # match name the same fields. Changes per-field `scoring_weight` and what derives from it
    # (impact tier, target priority and cost, scoring coverage, readiness); gate-critical fields
    # are untouched. Off: `candidateprop` only, health output byte-identical.
    # FEATURE_GATES "Health compiler field alignment".
    health_compiler_field_alignment_enabled: bool = False
    # Correctness remediation lane I (plan 0d84ec8, RU-044..RU-057)
    # RU-044 / CEG-COR-024: the default-weight ceiling summed each scope bucket
    # alone, so {'*': 0.6, 'd1': 0.6} loaded with an effective d1 sum of 1.2.
    # On (with domain_strict_validation): every direction's sum includes the
    # unscoped dimensions. Off: per-bucket check.
    weight_ceiling_includes_unscoped: bool = True
    # RU-045 / CEG-COR-038: the hop validator read `*1..` as one hop, so `*1..`
    # and `*2..` loaded and were emitted unbounded. On: a `..` needs an explicit
    # upper bound (checked against max_hop_hard_cap) and the assembler grammar
    # requires `*N` or `*[M]..N`. Off: legacy parse and grammar.
    traversal_open_range_rejected: bool = True
    # RU-049 / CEG-COR-076: a spec with two gates of the same name loaded and
    # the second literal overwrote the first. On: ValueError naming the
    # duplicated name(s). Off: accepted.
    gate_name_uniqueness: bool = True
    # RU-050 / CEG-COR-077: a gate naming an undeclared parameter only logged
    # a warning and the spec loaded. On (with domain_strict_validation): the
    # same message is a ValueError; a temporalrange whose derived
    # `<q>_start` and `<q>_end` are both declared is valid. Off: warning only.
    domain_undeclared_param_rejected: bool = True
    # RU-053 / CEG-COR-081: GateSpec ignored unknown keys, so the documented
    # snake_case `null_behavior: fail` compiled as PASS. On: a gate key that is
    # not a GateSpec field is a ValidationError naming it. Off: ignored.
    gate_spec_forbid_unknown_keys: bool = True
    # RU-057 / CEG-COR-152: domain.version accepted any string ('latest',
    # 'v2', dates). On: `<major>.<minor>.<patch>[-<stage>]` per
    # DOMAIN_SPEC_VERSIONING.md. Off: any string.
    domain_version_semver_enforced: bool = True
    # Correctness remediation lane L (plan 0d84ec8, RU-082..RU-083)
    # RU-082 / CEG-COR-039: the legacy dict chassis (chassis/chassis_app.py,
    # dev/test only) registered no authentication, so any caller executed for
    # any tenant, and W3-01 stored the token's allowed_tenants without ever
    # comparing it. On: when L9_API_KEY is configured, create_app registers
    # BearerAuthMiddleware (/v1/health stays public) and, with
    # tenant_auth_enabled, POST /v1/execute returns 403 for a tenant outside
    # the token's allowed_tenants. Off: the unauthenticated factory.
    legacy_chassis_auth_enabled: bool = True
    # RU-083 / CEG-COR-087 / CEG-COR-088: the legacy chassis returned 200 for an
    # open circuit, 500 for FeatureNotEnabled and engine ValidationError, and the
    # raw str(exception) of unexpected errors in the 500 body. On:
    # chassis.actions.execute_action attaches an HTTP status hint (503 +
    # Retry-After, ChassisError.status_code, 422, 500 with the EngineError
    # message, else 500 "Internal server error"). Off: the keyword mapping.
    legacy_chassis_status_mapping_enabled: bool = True
    # Correctness remediation lane J (plan 0d84ec8, RU-037)
    # RU-037 / CEG-COR-011 (DEC-14 option A): geodecay hardcoded the longitude
    # operands `candidate.lon` / `$lon`, so a pack whose coordinates are not
    # named lat/lon (freight Carrier currentlat/currentlon vs Load
    # pickuplat/pickuplon) could not bind them. On: a dimension's declared
    # `candidateprop_lon` / `queryprop_lon` name the longitude operands; a
    # dimension declaring neither compiles byte-identically. Off: the fields
    # are ignored and `candidate.lon` / `$lon` are emitted as before.
    geodecay_declared_longitude: bool = True
    # Correctness remediation lane K (plan 0d84ec8, RU-006..RU-025)
    # RU-007 / CEG-COR-016: boot registers each started GDS scheduler in
    # EngineState.gds_schedulers (the W6-03 health probe reads it), admin gds_*
    # reuses that instance instead of starting a duplicate and, with gds_enabled
    # False, registers jobs without starting APScheduler (manual trigger only);
    # EngineState.shutdown stops them all. Off: boot-local list, admin duplicate.
    gds_shared_scheduler_registry: bool = True
    # RU-006 / CEG-COR-015 (R1a-DEC-02): one outcome record schema. Sync
    # entity_type=outcome writes through handle_outcomes' writer (domain
    # outcome_node_label, positive|negative|neutral -> success|failure|partial,
    # RESULTED_IN); outcomes persist optional fingerprint.dimension_scores (JSON)
    # and was_selected; score_feedback projects dimension_scores and
    # OutcomeFeedback counts success/failure. Off: :Outcome + HAS_OUTCOME with
    # the sync vocabulary, no dimension_scores, positive/negative classes.
    outcome_schema_unified: bool = True
    # RU-012 / CEG-COR-063 (R1a-DEC-04 "admit both"): a match payload carrying
    # contract_version is admitted as engine.models.payloads.MatchRequest against
    # the tenant's DomainContract and mapped onto the legacy internals (direction
    # -> match_direction, query.facts -> query, top_n). Legacy MatchPayload is
    # unchanged. Off: such a payload is rejected (no match_direction).
    match_request_contract_admission: bool = True
    # CONTRACT-ENVELOPE (draft match-response envelope, CTO-approved): a match answering a
    # contract-form request (one admitted as MatchRequest, so carrying contract_version) echoes
    # `contract_version` and adds `domain` (the served spec's domain.id), `domain_spec_version`
    # (its domain.version) and `model_version` ("ceg-" + engine.__version__). A legacy-form request's
    # response is unchanged. Off: no such keys (FEATURE_GATES "Match response contract envelope").
    match_response_contract_envelope_enabled: bool = False
    # RU-015 / CEG-COR-080 (R1a-DEC-05 "withhold"): a gate's roleexempt and
    # relaxedpenalty are accepted by the schema and ignored by the match path, so
    # engine.config.loader.admission_defects reports a pack declaring either and
    # the loader withholds it until a domain needs roles. Off: accepted, ignored.
    gate_role_exemption: bool = True
    # CEG domain-neutrality Stage 2 follow-up (owner decision, item 5 / M2):
    # FeedbackLoopSpec.outcome_node_label defaulted to one pack's label, so a
    # pack that declared none wrote and read that pack's outcome nodes. The
    # schema default is now None and every served pack declares its label. On:
    # an outcome write or read on a pack that declares none raises
    # OutcomeNodeLabelUndeclaredError (handlers: OutcomeVocabularyUndeclaredError).
    # Ships on: hardening that restores "the domain spec is the single source of
    # truth" (C-21) and changes nothing for a pack that declares its label. Off:
    # an undeclared label resolves to the former default (C-21 rollback).
    outcome_vocabulary_required_enabled: bool = True
    # Stage 2 follow-up (owner decision, item 8 / M5-M8, "declare all,
    # including geo"): the exclusion gate fell back to EXCLUDED_FROM /
    # entity_id, community scoring to community_id, Louvain wrote communityId
    # (so writer and readers disagreed, M8), and geo scoring / geoproximity to
    # lat / lon / entity_id. On: those are declarations; a gate, scoring
    # dimension or GDS job that uses one undeclared withholds the pack at
    # admission (engine.config.loader.admission_defects, "undeclared structural
    # property: ...") and the compilers raise UndeclaredStructuralPropertyError.
    # Ships on: every served pack declares what it uses (hardening, C-21). Off:
    # the former defaults (C-21 rollback).
    declared_structural_properties_required_enabled: bool = True
    # Stage 2 follow-up (item 7 / M5b): preference_attention compared the
    # outcome nodes' hardcoded `community_id` with the candidate's declared
    # property. On: the outcome side reads metadata.outcome_community_property,
    # defaulting to the candidate's declared community property. Off: the
    # hardcoded `community_id` (C-21 rollback).
    preference_attention_declared_community_enabled: bool = True
    # SI-19 / SI-20 (2026-10-11 audit): communitymatch soft_match scored
    # bias / (1 + |candidate community - query community|), treating community
    # ids (labels) as coordinates, and an undeclared bias defaulted to 1.5,
    # which the score clamp cut to 1.0. On: membership equality only
    # (soft_match compiles like a binary match) and an undeclared bias is 1.0.
    # Off: legacy.
    communitymatch_membership_scoring_enabled: bool = False
    # M2-L8 (CEG-M2B-EVIDENCE-INTEGRITY, EIE P-12; default-off, appended): after
    # Louvain an edgeless candidate is a one-member community and communitymatch
    # scored it 0.2 (mismatch) instead of 0.5 (unknown), measured in
    # lanes/M2-L8/EVIDENCE.md. On: a candidate whose community no other node of a
    # declared candidate label shares takes the 0.5 branch. Off: legacy, byte for
    # byte. FEATURE_GATES "GDS tenant-scoped projection and evidence filter (M2-L8)".
    communitymatch_singleton_as_unknown_enabled: bool = False
    # ScoringDimensionSpec.metadata (ceg-preference-attention-unreachable): a
    # preference_attention dimension without metadata.success_value is refused
    # by the scoring compiler on every match. On: the loader withholds the pack
    # at admission ("undeclared scoring metadata: ..."). Ships on (hardening,
    # C-21): no served pack declares the dimension. Off: the pack is admitted
    # and the compiler's refusal surfaces at match time, as before.
    preference_attention_metadata_required_enabled: bool = True
    # CEG-FEEDBACK-1 (FEATURE_GATES §36): SignalWeightCalculator counted an
    # outcome for a dimension only when it carried `<dim>_score`, which no
    # engine writer sets; the outcome handler stores fingerprint.dimension_scores
    # (RU-005 JSON), so learned weights never left the baseline. On: an outcome
    # also counts when its stored dimension_scores records the dimension. Off
    # (default, C-21): the legacy `<dim>_score` predicate only. Read-side only:
    # no stored outcome property changes.
    signal_weight_dimension_scores_enabled: bool = True  # Default on per founder decision 2026-12-31: outcomes carry dimension_scores (RU-005), so the presence rule can see them
    # WP4 (FEATURE_GATES §36): counting the outcomes that RECORDED a dimension
    # says it was evaluated, not that it predicted success; once every outcome
    # records every dimension the lift is 1.0 for all of them. On: the
    # dimension group is the outcomes whose recorded score is at or above the
    # median recorded score, against the outcomes that recorded one, read from
    # the bounded window score_feedback reads and qualified by OutcomeFeedback
    # (minimums, direction); the evidence is stored on each
    # DimensionWeightChange. Off (default, C-21): the presence count, byte for
    # byte. Moves no weight by itself: learned_weight_auto_apply_enabled does.
    signal_weight_value_lift_enabled: bool = True  # Default on per founder decision 2026-12-31: value-lift candidates are the only admissible evidence (WP5); moves no weight by itself
    # CEG-FEEDBACK-1 (FEATURE_GATES §37): temporalproximity added
    # 0.25 * candidate.touch_count_30d / 30 and 0.15 * candidate.is_accelerating
    # to 0.6 * recency, reading properties no pack declares (declared-projection
    # sync drops them), so recency was capped at 0.6. On: only the auxiliary
    # signals the dimension declares in metadata contribute, recency takes the
    # remaining weight (1.0 when none is declared) and the frequency term is
    # clamped to [0, 1]. Default on since SC-001 (audit L5, operator 2026-11-26):
    # hardening that stops scoring reading undeclared properties. Off is the
    # documented rollback only: the legacy fixed 0.6/0.25/0.15, text unchanged.
    temporalproximity_declared_signals_enabled: bool = True

    # CEG-ENRICH-GATE: CEG's local `enrich` action (handle_enrich) runs
    # `MATCH (n:<label>) SET n.<prop> = <expr>` — a second writer of node
    # properties beside `sync`. Gate owns the action name `enrich` for EIE and no
    # deployment allowlists it, so it ships dormant. Off: handle_enrich raises
    # FeatureNotEnabled naming ENRICH_LOCAL_WRITER_ENABLED and writes nothing.
    # On: it still refuses any property a node sync endpoint of the target label
    # owns, and every `_`-prefixed system property. docs/FEATURE_GATES.md
    # "Local enrich property writer".
    enrich_local_writer_enabled: bool = False

    # ── Campaign EIE-CEG-GATE-COLLAB-2026-11-21, lane CEG-W (default-off, appended) ──
    # A3: graph inference reads the node from the graph (never a caller `entity`);
    # a committed node `sync` is the opt-in trigger. Also needs
    # graph_inference_feedback_enabled and plugins.inference_rules. FEATURE_GATES §13.
    graph_inference_trigger_enabled: bool = False
    # A8 P22 (#591): the obligation's evidence_revision digested `sync_version`,
    # the stale-write guard's per-write counter, so an identical resync with a
    # higher version moved the revision. On (default): `sync_version` and the
    # per-writer `sync_version_observed` / `sync_version_enriched` (D11 names)
    # are not evidence and are left out of the digest. Off: today's digest of
    # every first-party property, byte for byte. FEATURE_GATES §13.
    graph_inference_evidence_excludes_sync_version_enabled: bool = True
    # l-obl-key (#591; D24, D25): the obligation key (the `graph-inference-result`
    # header idempotency_key) was bound to evidence_revision, so an unaccepted
    # obligation re-sent with identical findings got a new key and Gate/EIE could
    # not dedup it. On (default): each finding's `provenance` drops the evidence
    # revision; identical pending bytes keep their stored key, any other emission
    # is keyed sha256(canonical bytes sent || previous sent key), the bytes being
    # action, tenant, entity and payload with every value and confidence. The
    # first emission per obligation after deploy re-keys once. Off: today's
    # payload and key, byte for byte. FEATURE_GATES §13.
    graph_inference_content_key_enabled: bool = True
    # l-obl-order (#624; D29, D30, D33): per-obligation delivery ordering across
    # processes, arbitrated by the stored obligation. On: every emit increments
    # the obligation's emit_seq in the statement that sets its pending key; a
    # sender claims that sequence in its own write-locked statement before it
    # sends (refused while an earlier claim is unsettled, taken over past a
    # lease of the delivery timeout + 20 s, same key); record_delivery settles
    # the claim and schedules the newest pending emission. On by default
    # (D33, D38); set it the same on every delivering process. Off: today's
    # statements byte for byte. FEATURE_GATES §13.
    graph_inference_delivery_ordering_enabled: bool = True
    # M2-L3 (M2-P02 F9, joint retraction contract v1 Half A, D3 = JOINT): a
    # finding CEG had `accepted` that loses all support (premise superseded, or
    # the rule no longer fires) is retracted once: one `op: retract` element
    # naming the accepted emission's wire key, under the chained content key.
    # Off: no retraction, byte-identical statements, keys and emissions.
    # FEATURE_GATES "Retraction contract v1".
    graph_inference_retraction_enabled: bool = False
    # M2-L3 (M2-P02 F8, contract v1 Half B): an enriched row's `withdrawn_fields`
    # removes the stored value of each listed field only where its stored
    # provenance is enriched; an observed value is never removed. Requires the
    # two-writer contract (precedence and the writer-scoped line contract);
    # start-up refuses otherwise. Off: `withdrawn_fields` is an undeclared key.
    sync_enriched_withdrawal_enabled: bool = False
    # M2-L5B (CEG-M2B-EVIDENCE-INTEGRITY, M2-P04 gap 2, conflict carrier contract v1: CEG side
    # accepted, CEG implementation verified, joint CEG/EIE admission pending authoritative
    # confirmation, operator D10 = B):
    # an enriched row's `F_state` (known | conflicting | unknown) and, with conflicting,
    # `F_conflict` (2..8 candidates) for a provenance-governed F are stored beside F as an
    # annotation, never over an observed F; only a strictly newer enriched row replaces or resets
    # them, and an observed write never clears them. Refused whole: conflict_marker_field_not_governed,
    # conflict_marker_invalid, conflict_marker_pii_field. Requires the two-writer contract
    # (precedence and the writer-scoped line contract); start-up refuses otherwise.
    # Off: marker keys are undeclared keys, byte-identical statements, projection and acks.
    # FEATURE_GATES "Conflict carrier v1".
    sync_conflict_marker_enabled: bool = False
    # M2-L5B: each match row lists its stored conflicting fields in `conflicting_evidence`, its
    # stored unknown fields in `missing_evidence` (reason unknown_by_source), and marks each
    # feature contribution `contested`. Candidates, scores and order are unchanged. Requires
    # match_consumer_contract_enabled. Off: rows are byte-identical.
    match_consumer_conflicting_evidence_enabled: bool = False
    # M2-L6 (M2-P05): count, per tenant and in process, each obligation decision
    # and each delivery disposition of the graph-read trigger, and report them
    # under `graph_inference_stages` in the `health` action. Bounded (fixed keys;
    # allowlisted tenants or MAX_STAGE_COUNTER_TENANTS). Off: nothing is counted
    # and the health response is byte-identical. FEATURE_GATES "Graph inference
    # stage counters".
    graph_inference_stage_counters_enabled: bool = False
    # M2-L7 (M2-P06, operator decision D4 = A): after the driver connects at boot,
    # a background task re-delivers every pending / blocked / unconfirmed
    # obligation under its stored key (retry_pending, through the delivery claim)
    # and re-evaluates committed entities whose evaluation was lost
    # (evaluate_and_record), once at startup and then every interval; each pass
    # handles at most `graph_inference_recovery_batch_size` obligations and as
    # many entities per tenant domain. Off: no task is created and boot,
    # shutdown and every inference path are byte-identical. FEATURE_GATES
    # "Graph inference obligation recovery".
    graph_inference_obligation_recovery_enabled: bool = False
    graph_inference_recovery_interval_seconds: int = Field(default=300, ge=30, le=3600)
    graph_inference_recovery_batch_size: int = Field(default=100, ge=1, le=1000)
    # M2-L7 (M2-P06) health exposure: with the flag on, the `health` action adds
    # an `obligation_recovery` object describing the recovery loop's state
    # (`running`, `stopped` or `disabled`) and a reason, read from the task
    # EngineState holds and `graph_inference_obligation_recovery_enabled`
    # (engine/feedback/obligation_recovery.py). Off: the health response is
    # byte-identical. FEATURE_GATES "Obligation recovery health".
    obligation_recovery_health_enabled: bool = False

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        """Raise if default secrets are used in production environment."""
        if self.l9_env == "prod":
            if self.neo4j_password in _DEFAULT_SECRETS:
                msg = "neo4j_password must be changed from default in production"
                raise ValueError(msg)
            if self.api_secret_key in _DEFAULT_SECRETS:
                msg = "api_secret_key must be changed from default in production"
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_stale_row_guard(self) -> "Settings":
        """STALE-ROW-GUARD: the comparison is written over declared rows only."""
        if self.sync_stale_row_guard_enabled and not self.sync_declared_projection_enabled:
            msg = "sync_stale_row_guard_enabled requires sync_declared_projection_enabled"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_withdrawn_edges_excluded(self) -> "Settings":
        """WITHDRAWN-READERS: readers can only skip withdrawn edges the withdrawal contract marks."""
        if self.withdrawn_edges_excluded_enabled and not self.relationship_withdrawal_enabled:
            msg = "withdrawn_edges_excluded_enabled requires relationship_withdrawal_enabled"
            raise ValueError(msg)
        return self

    @field_validator("domain_setting_overrides", mode="before")
    @classmethod
    def _check_domain_setting_overrides(cls, value: Any) -> dict[str, dict[str, bool]]:
        """DOMAIN-SETTINGS: only the closed list, only true/false; nothing is coerced."""
        return checked_domain_setting_overrides(value)

    @model_validator(mode="after")
    def _validate_line_provenance_marker(self) -> "Settings":
        """DOMAIN-SETTINGS: the marker is part of the two-writer contract; only a named domain leaves it."""
        if not self.sync_line_provenance_marker_enabled:
            msg = "sync_line_provenance_marker_enabled can be false only for a domain (DOMAIN_SETTING_OVERRIDES)"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_domain_setting_dependencies(self) -> "Settings":
        """DOMAIN-SETTINGS: what one setting requires of another holds for each named domain."""
        defects = domain_setting_dependency_defects(self)
        if defects:
            msg = f"domain_setting_overrides: {'; '.join(defects)}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_compliance_buffer_max(self) -> "Settings":
        """RU-065: the soft sink sizes every compliance AuditLogger from compliance_buffer_max."""
        if self.compliance_audit_soft_sink and self.compliance_buffer_max < 1:
            msg = f"compliance_buffer_max must be >= 1 when compliance_audit_soft_sink is on (got {self.compliance_buffer_max})"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_writer_node_provenance(self) -> "Settings":
        """A1: every writer node maps to observed or enriched."""
        invalid = sorted(
            node
            for node, provenance in self.sync_writer_node_provenance.items()
            if provenance not in WRITER_PROVENANCE_VALUES or not node.strip() or node != node.strip()
        )
        if invalid:
            msg = f"sync_writer_node_provenance maps {invalid} outside {sorted(WRITER_PROVENANCE_VALUES)}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_writer_scoped_line_delete(self) -> "Settings":
        """L5: the two-writer line contract needs precedence, declared projection and line identity."""
        if self.sync_writer_scoped_line_delete_enabled:
            missing = writer_scoped_line_delete_missing(self)
            if missing:
                msg = f"sync_writer_scoped_line_delete_enabled requires {', '.join(missing)}"
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_extension_capture(self) -> "Settings":
        """L10 (A2): enriched extension capture rides on the two-writer line contract."""
        if self.sync_enriched_extension_capture_enabled and not self.sync_writer_scoped_line_delete_enabled:
            msg = "sync_enriched_extension_capture_enabled requires sync_writer_scoped_line_delete_enabled"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_enriched_withdrawal(self) -> "Settings":
        """M2-L3 (contract v1 Half B): a withdrawal is judged by the two-writer provenance, so it needs it live."""
        if self.sync_enriched_withdrawal_enabled:
            missing = [
                name
                for name in ("sync_provenance_precedence_enabled", "sync_writer_scoped_line_delete_enabled")
                if not getattr(self, name)
            ]
            if missing:
                msg = f"sync_enriched_withdrawal_enabled requires {', '.join(missing)}"
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_conflict_marker(self) -> "Settings":
        """M2-L5B (conflict carrier v1): the marker is judged by the two-writer provenance and version."""
        if self.sync_conflict_marker_enabled:
            missing = [
                name
                for name in ("sync_provenance_precedence_enabled", "sync_writer_scoped_line_delete_enabled")
                if not getattr(self, name)
            ]
            if missing:
                msg = f"sync_conflict_marker_enabled requires {', '.join(missing)}"
                raise ValueError(msg)
        if self.match_consumer_conflicting_evidence_enabled and not self.match_consumer_contract_enabled:
            msg = "match_consumer_conflicting_evidence_enabled requires match_consumer_contract_enabled"
            raise ValueError(msg)
        return self

    @property
    def is_production(self) -> bool:
        return self.l9_env == "prod"

    @property
    def is_development(self) -> bool:
        return self.l9_env == "dev"


# Singleton — import this instance everywhere
settings = Settings()
