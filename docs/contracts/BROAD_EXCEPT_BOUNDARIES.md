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
| B | GAP-4 slice B (`engine/graph/`, `state.py`, `loader.py`, `packet_store.py` and the rest of slice B) | slice B: pending. Rows are appended when that slice decides which sites it retains |

## 2026-12-05: chassis (2 sites, LEDGER-CHASSIS)

The two chassis sites EXCEPTS-TOOLS (#722) left broad. Line numbers are of the
`except` line on the branch that adds the markers (base `main` `7fe0c13`).
Neither can be narrowed with identical behaviour: both wrap code whose
exception set is open, and both act on every failure before re-raising it.

| # | File:line | Function | What the catch isolates | Why the reaching exceptions can't be enumerated | Handler |
|---|---|---|---|---|---|
| C1 | `chassis/chassis_app.py:233` | `_resolve_hook` | Resolving the operator-named `L9_LIFECYCLE_HOOK` (`module:Class`): `rsplit`, `importlib.import_module`, `getattr`, the class constructor and the `LifecycleHook` type check | `import_module` executes the named module and the constructor runs operator code; either can raise anything | log naming the hook, reraise |
| C2 | `chassis/handler_registration.py:94` | `_with_packet_audit.audited` | Any failure of the wrapped engine handler | The wrapper fronts every registered action handler; their exception sets are open. Every failure must persist the failed request/response audit pair before the SDK builds the failure packet, or the audit trail is lossy | persist failed audit pair, reraise |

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
