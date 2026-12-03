<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l7, recovery]
owner: engine-team
status: active
/L9_META -->

# M2-L7 — obligation recovery after an idle restart (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decisions D1 (GO) and **D4 = A** (boot startup hook + periodic reconciler, flag default off; approved by the operator 2026-12-03). **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start (contains M2-L6 `13eb75c6`).
**Inputs:** `CENSUS.md` row M2-P06 (evidence (a)–(c), gap, proposed lane M2-L7).

## Recovery promise (CTO decision, recorded here)

With `graph_inference_obligation_recovery_enabled` on:

- **At-least-once, stable key.** Every obligation in `pending`, `blocked` or `unconfirmed` is delivered again under its stored key through the existing `retry_pending` path (zero-intake rotation rules unchanged). Gate/EIE dedup by key; CEG never mints a new key for recovery.
- **Bounded delay.** A sweep runs once at startup and then every `graph_inference_recovery_interval_seconds` (default 300, range 30–3600); each pass handles at most `graph_inference_recovery_batch_size` obligations per tenant domain (default 100, range 1–1000), oldest first. A pass never blocks startup: it runs as a background task after the driver connects, and a failure is logged and retried next pass.
- **Lost evaluation (P06(a) without a resync).** An entity whose committed state was never evaluated (no obligation, or stored `evidence_revision`/`rule_revision` not equal to the current ones) is re-evaluated by the reconciler through the existing `evaluate_and_record` path, bounded the same way; the query that finds such entities must be tenant-scoped, run through `GraphDriver.execute_query()`, and use an index or a bounded scan (state which).
- **Shutdown.** The recovery task is cancelled in `GraphLifecycle.shutdown()`; in-flight deliveries are left to the durable obligation state (next pass recovers them). No `drain_inflight` change.
- **Concurrency.** Multiple processes may run the sweep; the existing delivery-ordering claim/lease (`graph_inference_delivery_ordering_enabled`) is what keeps one delivery per emission. Recovery must go through it, never around it.
- **Not promised:** EIE consumption or result persistence (P06(b) is EIE-owned); anything while the flag is off (behaviour byte-identical to `main`).

## Write paths

- `engine/boot.py` — **only** one guarded start call in `GraphLifecycle.startup()` after the driver connects and one cancel in `shutdown()` (D4 = A authorizes exactly this)
- `engine/feedback/obligation_recovery.py` (new module: sweep + reconciler)
- `engine/feedback/graph_inference_trigger.py` (a bounded read of recoverable obligations / stale entities if it belongs beside `read_obligations`; no change to existing decision, key or delivery logic)
- `engine/state.py` (recovery task handle, cancelled on reset/shutdown)
- `engine/config/settings.py` (the three settings above, flag default **False**)
- `docs/FEATURE_GATES.md` (one section)
- `tests/unit/test_m2_p06_*.py`, `tests/integration/m2_recovery/**` (new)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L7/**` (`SPEC.md` byte-for-byte, `EVIDENCE.md`)

Read-only: `chassis/**`, `engine/gate_egress.py`, `engine/handlers.py`, every other engine module, packs, `CENSUS.md` (CTO updates after merge), EIE, Gate.

## Acceptance

- L7-1: `test_p06_pending_obligation_is_delivered_after_restart_without_a_resync` (first; fails on `main`): record a pending obligation, drop process state (new `EngineState`), start the lifecycle with the flag on, assert exactly one delivery under the stored key on a recording Gate double, with no further sync.
- L7-2: `test_p06_evaluation_lost_between_commit_and_record_is_recovered_by_an_identical_resync` (characterization; passes on `main`): inject a failure after commit, replay the identical row, assert one obligation and one emission.
- L7-3: `test_p06_evaluation_lost_between_commit_and_record_is_recovered_without_any_resync` (fails on `main`): same injection, no resync, reconciler pass with the flag on recovers it — one obligation, one emission.
- L7-4: with the flag off, startup, shutdown and every inference/obligation path are byte-identical to `main` (test asserts no recovery task is created); existing trigger, delivery-ordering and obligation-key tests pass unchanged, named by id.
- L7-5: two concurrent sweeps (two `EngineState`s / processes on one database) deliver one emission once (reuse the multiprocess delivery-order harness by import).
- L7-6: bounds enforced (batch size, interval range validated in settings); tenant isolation (a sweep for tenant A never reads or delivers tenant B's obligations); startup not blocked when Neo4j is unreachable.
- L7-7: `EVIDENCE.md` states the recovery promise above, what is not promised, and maps P06(a)/(c) to test ids; P06(b) recorded as EIE-owned.
- L7-8: flags documented; no default changed; nothing skipped, xfailed or weakened; `make validate` and `make check` pass.
