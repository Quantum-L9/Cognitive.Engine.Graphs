<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, contracts]
tags: [contracts, exceptions, code-scanning, waivers]
owner: engine-team
status: active
/L9_META -->

# Broad-except boundaries retained in CEG

**Audience:** the owner of the central finding-waiver ledger (Core nightly scan,
rule `L9-PYTHON-BROAD-EXCEPT`). **Tracking issue:** #642.

This file lists every `except Exception` that CEG keeps on purpose. Each one is
either an isolation boundary around code whose exceptions cannot be enumerated
(a plug-in, an external client, a registered domain function, a driver), or a
handler that acts on any failure and then re-raises it unchanged. Narrowing
either kind changes runtime behaviour: an unlisted exception would skip the log,
the audit re-buffer or the fallback the handler exists for. Every site carries
the in-code marker `# broad-except retained (#642): <reason>` on the line above
the `except`, so a reader of the code and of this table sees the same decision.

Sites narrowed instead (no behaviour change, proven by type) are not listed:
#722 (tools/, chassis/auth) and #724 (graph_evidence, units, resolver).

**Append-only.** Add rows in a new dated section; never edit or delete a row.
When a site moves, add a dated row with the new location rather than rewriting
the old one. Line numbers are at the revision named in each section.

Handler column: **log** = logs and continues with a fallback; **convert** =
returns a defined fallback value or shape; **reraise** = acts, then re-raises
the same exception.

## 2026-12-05: EXCEPTS-ENGINE-A slice A (13 sites)

Line numbers are of the `except` line on the branch that adds the markers
(base `main` `4c3b730`; each marker adds one line above its `except`).

| # | File:line | Function | What the catch isolates | Why the reaching exceptions can't be enumerated | Handler |
|---|---|---|---|---|---|
| A1 | `engine/traversal/pseudo_query.py:343` | `PseudoQueryGenerator.generate_batch` | Query generation for one passage, so one bad passage doesn't fail the batch | `generate` calls the injected pseudo-query generator (an LLM-backed plug-in); its exception set is the plug-in's | log, skip that passage |
| A2 | `engine/traversal/pseudo_query.py:369` | `PseudoQueryGenerator._enrich_question` | The injected keyword extractor | Plug-in supplied at construction; any implementation is accepted | log, continue with no keywords |
| A3 | `engine/traversal/pseudo_query.py:376` | `PseudoQueryGenerator._enrich_question` | The injected embedding encoder | Plug-in supplied at construction; any implementation is accepted | log, continue with no embedding |
| A4 | `engine/traversal/multihop.py:438` | `MultiHopTraverser._select_by_llm` | The injected LLM client's edge evaluation | External client behind a protocol; network, provider and parsing errors are its own | log, fall back to the first edge |
| A5 | `engine/compliance/pii.py:668` | `PIIHandler.erase_subject` | GDPR erasure in the packet store (pool acquire, RLS session, erase SQL) | Pool, driver and server errors from the injected `db_pool`; the handler must log every failure of an erasure | log, reraise |
| A6 | `engine/compliance/pii.py:682` | `PIIHandler.erase_subject` | GDPR erasure in the graph (`DETACH DELETE`) | Errors from the injected graph driver; every erasure failure must be logged | log, reraise |
| A7 | `engine/compliance/engine.py:116` | `ComplianceEngine.flush_audit_for_request` | The audit sink on the request path (RU-065, `compliance_audit_soft_sink`) | Any failure of the soft-dependency pool or its store; the request must not fail on the sink | log, return 0 (entries stay buffered) |
| A8 | `engine/compliance/audit.py:413` | `AuditLogger.flush_to_store` | Persisting a batch of append-only audit entries | Pool and driver errors from the injected `db_pool`. **Append-only law:** every failure must re-buffer the batch before propagating, or entries are lost | re-buffer, reraise |
| A9 | `engine/feedback/convergence.py:92` | `ConvergenceLoop._stage` | One feedback stage (FEEDBACK-PARTIAL-01) | Each stage runs driver writes and computations that vary by stage; a failure is recorded by class and the other stages still run | log, record `failed:<class>`, continue |
| A10 | `engine/feedback/graph_inference_trigger.py:1161` | `deliver` | Recording the disposition of a delivery that has already left CEG | Ordered record, record and scheduling statements against the driver; the packet is sent, so the record must not fail the caller | log, leave pending (a same-key retry is deduped) |
| A11 | `engine/causal/serializer.py:128` | `CausalSubgraphSerializer.serialize_neighborhood` | The neighbourhood query (C09) | Errors from the injected graph driver; the caller needs the locked response shape either way | log with error class, convert to the empty shape |
| A12 | `engine/inference_rule_registry.py:127` | `execute_rule` | A registered inference rule function | Rules are registered by domain code; their exception set is open | log, return no inference |
| A13 | `engine/gate_registration.py:55` | `register_node_with_gate` | Gate registration during lifecycle startup | The SDK's `constellation_node_sdk.register_from_env` (environment parsing and the registration call to Gate), whose exceptions are the SDK's; documented to never raise so startup proceeds | log, retried by `reregister_with_gate_forever` |

## Pending

| # | Scope | Status |
|---|---|---|
| B | 2026-12-05: EXCEPTS-ENGINE-B decided (#728) | 12 sites retained, 0 narrowed; see the slice B section below. `engine/graph/circuit_breaker.py` `CircuitBreaker.call` left undecided (open design question) |

## 2026-12-05: chassis (2 sites, LEDGER-CHASSIS)

The two chassis sites EXCEPTS-TOOLS (#722) left broad. Line numbers are of the
`except` line on the branch that adds the markers (base `main` `7fe0c13`).
Neither can be narrowed with identical behaviour: both wrap code whose
exception set is open, and both act on every failure before re-raising it.

| # | File:line | Function | What the catch isolates | Why the reaching exceptions can't be enumerated | Handler |
|---|---|---|---|---|---|
| C1 | `chassis/chassis_app.py:233` | `_resolve_hook` | Resolving the operator-named `L9_LIFECYCLE_HOOK` (`module:Class`): `rsplit`, `importlib.import_module`, `getattr`, the class constructor and the `LifecycleHook` type check | `import_module` executes the named module and the constructor runs operator code; either can raise anything | log naming the hook, reraise |
| C2 | `chassis/handler_registration.py:94` | `_with_packet_audit.audited` | Any failure of the wrapped engine handler | The wrapper fronts every registered action handler; their exception sets are open. Every failure must persist the failed request/response audit pair before the SDK builds the failure packet, or the audit trail is lossy | persist failed audit pair, reraise |

## 2026-12-05: EXCEPTS-ENGINE-B slice B (12 sites, #728)

Line numbers are of the `except` line on the #728 branch after merging
`main` `7fe0c13` (each marker adds one line above its `except`). No site in
this slice could be narrowed without a behaviour change, so none was.

| # | File:line | Function | What the catch isolates | Why the reaching exceptions can't be enumerated | Handler |
|---|---|---|---|---|---|
| B1 | `engine/graph/driver.py:333` | `GraphDriver.execute_query` | A Cypher statement run through the circuit breaker | Errors from the neo4j driver (server, network, session) and from the provisioning precheck; the absent-database translation matches on any error's message, not only `Neo4jError` | convert (absent database, transaction timeout), reraise |
| B2 | `engine/graph/driver.py:367` | `GraphDriver._classified` | A query or transaction run so an expected answer reaches the breaker as neither outcome | `func` is any read or write transaction, including the caller's transaction function; the caller's predicate decides what is expected | reraise, or convert an expected answer (`_BreakerNeutral`, `_AnsweredOnProbe`) |
| B3 | `engine/graph/driver.py:417` | `GraphDriver.execute_read` | A managed READ transaction through the breaker | As B1: neo4j driver errors, translated by message | convert (absent database, transaction timeout), reraise |
| B4 | `engine/graph/driver.py:614` | `GraphDriver._provision_database` | `CREATE DATABASE ... IF NOT EXISTS WAIT` on `system` | Driver, network, edition (Community refuses the command) and privilege errors; any of them means the database is not provisioned | log, return False |
| B5 | `engine/graph/driver.py:743` | `GraphDriver.execute_write` | A write transaction through the breaker | As B1, plus the caller's transaction function, which may raise anything (`ExpectedWriteOutcome`, a `ConstraintError`, a bug) | convert (absent database, transaction timeout), reraise |
| B6 | `engine/state.py:230` | `EngineState.shutdown` | Stopping one domain's GDS scheduler | APScheduler's shutdown and the scheduler's own jobs; one failure must not skip the remaining closes | log, continue |
| B7 | `engine/state.py:245` | `EngineState.shutdown` | Closing the graph driver | The neo4j driver's close (pool, network); the pool close and state reset must still run | log, continue |
| B8 | `engine/state.py:253` | `EngineState.shutdown` | Closing the Postgres pool (compliance audit flush) | asyncpg pool close and the audit flush it triggers; the state reset must still run | log, continue |
| B9 | `engine/config/loader.py:378` | `validate_authoring_file` | W1-04 traversal validation (`TraversalAssembler.validate_traversal`) | The validator's explicit raises are `ValueError`, but other errors (`re.error`, for one) reach the catch; each must still be a FAIL row | convert to a FAIL row |
| B10 | `engine/config/loader.py:386` | `validate_authoring_file` | W3-02 prohibited-factor validation (`ProhibitedFactorValidator`) | As B9 | convert to a FAIL row |
| B11 | `engine/config/loader.py:462` | `_authoring_gate_results` | W1-03 gate compilation (`GateCompiler.compile_all_gates`) | As B9 | convert to a FAIL row |
| B12 | `engine/packet/packet_store.py:480` | `PacketStore.record_outcome` | Writing a match outcome to the packet store | asyncpg pool, driver and server errors; recording an outcome is non-fatal by contract | log, return False |

Not decided in this slice: `engine/graph/circuit_breaker.py` `CircuitBreaker.call`
counts every `Exception` from the guarded call as a failure (or neutral through
`is_failure`). Narrowing it to the Neo4j error classes needs a rule for other
errors, such as recording them as neutral so a HALF_OPEN probe slot is not
held; that is a separate design decision.

`tests/unit/test_broad_except_retained_engine.py` keeps the B1-B12 markers and
counts true, and pins B9-B11's FAIL rows for a non-`ValueError` error.

## 2026-12-05: chassis (8 sites, LEDGER-CHASSIS-2)

The remaining `except Exception` handlers in `chassis/`. Line numbers are of
the `except` line on the branch that adds the markers (base `main` `dbec881`).
None can be narrowed with identical behaviour: each fronts code whose exception
set is open (engine handlers, the packet store, audit sinks, the lifecycle
hook, registered probes) and converts or contains every failure. With these,
every `except Exception` under `chassis/` is either a row here or in the
chassis section above (C1, C2; `handler_registration.py` C2 is now at line 95).

| # | File:line | Function | What the catch isolates | Why the reaching exceptions can't be enumerated | Handler |
|---|---|---|---|---|---|
| C3 | `chassis/actions.py:110` | `execute_action` | The routed engine handler for one action | Every registered handler; classified into a 503 `circuit_open`, an engine-error `failed`, or a logged `failed` response packet, never an unhandled error | convert to a failed / 503 response packet |
| C4 | `chassis/actions.py:145` | `execute_action` | Persisting the request/response packet pair | The packet store (import, pool, server); a store failure must not fail the response | log, continue |
| C5 | `chassis/audit.py:341` | `AuditLogger.flush` | One audit sink's `write_batch` | Sinks are pluggable (`sink` per index). **Append-only law:** every failure re-buffers the entries ahead of newer ones, and the first error is re-raised after all sinks are tried | re-buffer, reraise (first error) |
| C6 | `chassis/chassis_app.py:402` | `_execute_under_trace` | The `/v1/execute` HTTP boundary, after `HTTPException` and `ValueError` | Anything the action path raises that is neither; the client gets a 500 with no internals | log, convert to HTTP 500 |
| C7 | `chassis/chassis_app.py:444` | `_health_route` | `LifecycleHook.health()` | The operator-supplied lifecycle hook; any failure must answer the probe | log, convert to 503 `unhealthy` |
| C8 | `chassis/handler_registration.py:91` | `_with_packet_audit.audited` | The audit persist on the cancelled-handler path (RU-086) | `deflate_egress` and the packet store under `asyncio.shield`; a persist failure must not replace the cancellation | log, the `CancelledError` is re-raised |
| C9 | `chassis/handler_registration.py:172` | `_persist` | Persisting a packet pair | The packet store; documented as never fatal | log, continue |
| C10 | `chassis/health.py:132` | `HealthAggregator._run_probe` | One registered health probe, after `TimeoutError` | Probes are registered functions; any failure is that probe's unhealthy result | convert to an unhealthy `ProbeResult` |

## 2026-12-05: EXCEPTS-HANDLERS slice C: handlers.py (37 sites)

Every `except Exception` in `engine/handlers.py`. Line numbers are of the `except` line on the
branch that adds the markers (base `main` `3af69c6`; each marker adds one line above its `except`).
None was narrowed. Each one guards one of two things:

- The graph driver. Its `_translate_query_failure` passes an unrecognised error through unchanged.
- An engine component whose raise set is open: the entity resolver, the counterfactual and
  attribution calculators, the graph-inference trigger, or a nested `handle_match`.

A narrowed catch would let such an error escape the handler's conversion, fallback or isolation,
which changes behaviour.

The Handler column follows the convention above. **convert to `ExecutionError`** is the handlers'
failure contract: any failure of the guarded code becomes `ExecutionError` for the failure packet,
with the original error as `__cause__`.

| # | File:line | Function | What the catch does, and why it is broad | Handler |
|---|---|---|---|---|
| H1 | `engine/handlers.py:1000` | `_dimension_evidence` | any driver error becomes the handler's ExecutionError failure contract | convert to `ExecutionError`, reraise |
| H2 | `engine/handlers.py:2355` | `handle_match` | any match-query failure is logged and becomes ExecutionError (failure contract) | log, convert to `ExecutionError`, reraise |
| H3 | `engine/handlers.py:2642` | `handle_match` | any diagnostics failure is logged and becomes ExecutionError (failure contract) | log, convert to `ExecutionError`, reraise |
| H4 | `engine/handlers.py:2744` | `_sync_outcomes_unified` | one outcome's sync failure is logged and skipped; the others still sync | log, skip, continue |
| H5 | `engine/handlers.py:2897` | `handle_sync` | one outcome's sync failure is logged and skipped; the others still sync | log, skip that outcome, continue |
| H6 | `engine/handlers.py:3075` | `handle_sync` | any sync write failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H7 | `engine/handlers.py:3147` | `_taxonomy_unlinked_counts` | any taxonomy-probe failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H8 | `engine/handlers.py:3320` | `_extensions_report` | any extensions-report failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H9 | `engine/handlers.py:3366` | `_schedule_graph_inference` | inference after a sync never fails the sync; any failure is logged | log, continue with a fallback |
| H10 | `engine/handlers.py:3512` | `handle_admin` (`score_feedback`) | any score_feedback read failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H11 | `engine/handlers.py:3737` | `handle_admin` (`trigger_kge`) | any vector-index check failure becomes ExecutionError naming the index | convert to `ExecutionError`, reraise |
| H12 | `engine/handlers.py:3769` | `handle_admin` (`kge_status`) | any kge_status spec load failure is reported in kge_config, not raised | continue with a fallback |
| H13 | `engine/handlers.py:3813` | `handle_admin` (`erase_subject`) | any dry-run node count failure reports node_count -1, not an error | continue with a fallback |
| H14 | `engine/handlers.py:3827` | `handle_admin` (`erase_subject`) | any dry-run packet count failure is logged and reports -1 | log, continue with a fallback |
| H15 | `engine/handlers.py:3870` | `handle_admin` (`erase_subject`) | any erasure failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H16 | `engine/handlers.py:4053` | `handle_admin` (`generate_calibration_pairs`) | any calibration-pair read failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H17 | `engine/handlers.py:4098` | `handle_admin` (`domain_density_report`) | any density-report read failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H18 | `engine/handlers.py:4197` | `handle_admin` (`discover_weights`) | any discover_weights read failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H19 | `engine/handlers.py:4518` | `_handle_evaluate` | one evaluation case's failure is recorded on that case; the others still run | skip, continue |
| H20 | `engine/handlers.py:4671` | `_init_schema.ensure` (nested) | classifies any schema DDL failure: transient retries, anything else re-raised | classify; reraise |
| H21 | `engine/handlers.py:4694` | `_init_schema` | any edition-probe failure is logged; schema init continues | log, continue with a fallback |
| H22 | `engine/handlers.py:4709` | `_init_schema` | any existence-constraint failure is logged and listed in failed | log, continue with a fallback |
| H23 | `engine/handlers.py:4737` | `_init_schema` | any uniqueness-constraint failure is logged and listed in failed | log, continue with a fallback |
| H24 | `engine/handlers.py:4755` | `_init_schema` | any obligation-constraint failure is re-raised (strict) or logged and listed | classify; reraise (or log and record) |
| H25 | `engine/handlers.py:4767` | `_init_schema` | any obligation sweep index failure is logged; the index is optional | log, continue with a fallback |
| H26 | `engine/handlers.py:5642` | `handle_outcomes` | any outcome write failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H27 | `engine/handlers.py:5676` | `handle_outcomes` | any preference-update failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H28 | `engine/handlers.py:5708` | `handle_outcomes` | counterfactual generation is non-fatal for an outcome; any failure is logged | log, continue with a fallback |
| H29 | `engine/handlers.py:5802` | `handle_outcomes` | causal edge creation is non-fatal for an outcome; any failure is logged | log, continue with a fallback |
| H30 | `engine/handlers.py:5814` | `handle_outcomes` | attribution is non-fatal for an outcome; any failure is logged | log, continue with a fallback |
| H31 | `engine/handlers.py:5859` | `handle_resolve` | any batch-resolution failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H32 | `engine/handlers.py:5877` | `handle_resolve` | any entity-resolution failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H33 | `engine/handlers.py:5921` | `handle_resolve` | any resolution write failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H34 | `engine/handlers.py:5968` | `handle_health` | any Neo4j ping failure is the health check's failed state, not an error | continue with a fallback |
| H35 | `engine/handlers.py:5991` | `handle_health` | any domain load failure is the health check's invalid state, not an error | continue with a fallback |
| H36 | `engine/handlers.py:6720` | `_run_relationship_write` | any relationship write failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |
| H37 | `engine/handlers.py:6833` | `_ensure_relationship_identity` | any relationship-identity failure becomes ExecutionError (failure contract) | convert to `ExecutionError`, reraise |

`tests/unit/test_broad_except_retained_handlers.py` keeps all 37 sites marked and counted. It also
pins two sites with a non-Neo4j driver error:

- H1 still raises `ExecutionError` with the error as its cause (convert).
- H34 still answers the health check with `error: connection_failed` (fallback).
