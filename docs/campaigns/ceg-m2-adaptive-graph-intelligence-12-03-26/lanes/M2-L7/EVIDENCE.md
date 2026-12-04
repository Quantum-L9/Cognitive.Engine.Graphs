<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l7, recovery]
owner: engine-team
status: active
/L9_META -->

# M2-L7 — evidence (obligation recovery after an idle restart, M2-P06)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P06](../../CENSUS.md).

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `e1504b9` (contains M2-L6 `13eb75c` and M2-L5A #658) |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` as committed, unchanged (rule `infer_geography_from_postal_code`) |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_recovery/test_recovery_real_graph.py` (11); **U** = `tests/unit/test_m2_p06_recovery.py` (6) |
| Tests first | L7-1, L7-2 and L7-3, with this spec, were committed at `1066fbd`, before any engine change. Run on that tree, L7-1 failed ("no delivery after the restart") and so did L7-3 ("the lost evaluation was not recovered"). L7-2 passed: it characterizes main. |

## Recovery promise (the CTO's, implemented as stated)

With `graph_inference_obligation_recovery_enabled` on (default **off**):

- **At-least-once, stable key.**
  - Every `pending`, `blocked` or `unconfirmed` obligation is delivered again through
    `retry_pending`, under its stored key. The zero-intake rotation is unchanged.
  - Recovery never mints a key.
- **Bounded delay.**
  - A pass runs at startup and then every `graph_inference_recovery_interval_seconds`
    (300, validated 30–3600).
  - Per tenant domain, a pass handles at most `graph_inference_recovery_batch_size`
    obligations (100, validated 1–1000), oldest `evaluated_at` first, and as many entities in
    the reconciler.
  - The pass runs as a background task after the driver connects, and startup never awaits
    it. A failed pass is logged and runs again at the next interval.
- **Lost evaluation (P06(a) with no resync).**
  - The reconciler pages each sync endpoint's ids through `read_entity_ids_page`, tenant-scoped
    (`n._tenant = $tenant`) and run through `GraphDriver.execute_query()`.
  - That read is an **index** read: an ordered range over the id property, which the
    endpoint's uniqueness constraint indexes, cut at `LIMIT batch_size`.
  - It re-evaluates each page through `evaluate_and_record`:
    - An entity with no obligation, or with stored revisions that differ from the current
      ones, is recorded and emitted as a sync would.
    - An entity already evaluated decides `unchanged` and writes nothing.
  - The page cursor lives in the task and wraps at the end of the ids. Each page is also
    cut at `MAX_TRIGGER_ENTITIES`, the most one `evaluate_and_record` call takes.
- **Rotation.** The obligation sweep pages on from the previous pass, by `(evaluated_at,
  entity_type, entity_id)`, and wraps. Obligations that keep failing cannot starve newer ones.
- **Shutdown.** `GraphLifecycle.shutdown()` cancels and awaits the task, and
  `EngineState.shutdown()`/`reset()` cancel it too. An interrupted send stays not-accepted in
  the graph. `drain_inflight` is unchanged.
- **Concurrency.** Every send goes through `deliver`, so through the delivery claim of
  `graph_inference_delivery_ordering_enabled` (default on). Recovery never sends around it.

**Not promised.**
- EIE consumption or result persistence: P06(b) is **EIE-owned**.
- Nothing at all while the flag is off.
- Recovery faster than one interval plus the batches queued ahead of an item.

## Change

| File | Change |
|---|---|
| `engine/feedback/obligation_recovery.py` (new) | `run_pass` (obligation sweep + reconciler, per served domain with an active trigger, within `TENANT_ALLOWLIST`), `recovery_loop`, `start_recovery`, `stop_recovery` |
| `engine/feedback/graph_inference_trigger.py` | two bounded reads beside `read_obligations`: `read_recoverable_obligations`, `read_entity_ids_page`. No decision, key or delivery logic changed. |
| `engine/boot.py` | one guarded start call at the end of `startup()`; one cancel at the start of `shutdown()` (D4 = A) |
| `engine/state.py` | the task handle; `cancel_inference_recovery_task`, called by `shutdown()` and `reset()` |
| `engine/config/settings.py` | the three settings, flag default **False** |
| `docs/FEATURE_GATES.md` | section "Graph inference obligation recovery" |

## P06 → tests

| Point | Test | Result |
|---|---|---|
| (c) idle restart, recorded but undelivered | I `test_p06_pending_obligation_is_delivered_after_restart_without_a_resync` (L7-1) | One process records a pending obligation (Gate refusing) and shuts down. The next process, with a new `EngineState`, boots with the flag on: exactly one delivery, under the stored key, with no sync. The obligation becomes `accepted`. |
| (a) lost evaluation, with a resync | I `test_p06_evaluation_lost_between_commit_and_record_is_recovered_by_an_identical_resync` (L7-2, characterization) | The injected failure after commit (`record_evaluations` raises) leaves the station committed with no obligation. The identical row synced again gives one obligation and one emission. It passes on main and here. |
| (a) lost evaluation, no resync | I `test_p06_evaluation_lost_between_commit_and_record_is_recovered_without_any_resync` (L7-3) | Same injection, then a restart with the flag on: the reconciler records one obligation and sends one emission. |
| flag off (L7-4) | I `test_p06_flag_off_boot_creates_no_recovery_task_and_delivers_nothing`; U `test_with_the_flag_off_no_recovery_task_is_created` | No task. A pending obligation is untouched and nothing is sent. |
| concurrency (L7-5) | I `test_p06_two_concurrent_sweeps_deliver_one_emission_once` | Two spawned processes, each with its own driver and `EngineState`, sweep the same pending obligation at once. One send, one arrival, `accepted`. It reuses the multiprocess delivery-order harness by import (`_append`, `_wait_for`, `_events`). **Mutation check:** with ordering turned off in both workers, the same test records two sends, so it detects a sweep that goes around the claim. |
| bounds (L7-6) | U `test_the_recovery_bounds_are_validated[interval]`, `[batch]`; I `test_p06_a_pass_retries_at_most_the_batch_size_oldest_first`; I `test_p06_the_reconciler_is_bounded_by_the_batch_size_and_pages_on` | Out-of-range values are refused. Batch 2 over three pending obligations sends the two oldest, then the third on the next pass. The reconciler does 2, then 1, then wraps with nothing to send. |
| review on #659 | I `test_p06_obligations_that_keep_failing_do_not_starve_newer_ones`; I `test_p06_a_reconciler_page_beyond_the_trigger_cap_is_evaluated_in_chunks` | Both were written first (`571ec7e`) and failed on the then head. The sweep now pages on by `(evaluated_at ms, entity_type, entity_id)` and wraps, so a failing oldest batch no longer blocks newer obligations. A reconciler page is cut at `MAX_TRIGGER_ENTITIES`, so a batch above 500 skips no id. |
| tenant isolation (L7-6) | I `test_p06_a_sweep_never_reads_or_delivers_another_tenants_obligations`; U `test_a_pass_skips_a_tenant_outside_the_allowlist_and_an_inactive_domain` | Another tenant's pending obligation (the oldest in the database) and its station are neither sent nor evaluated. Only the own tenant's key is sent. |
| unreachable Neo4j (L7-6) | I `test_p06_startup_is_not_blocked_when_neo4j_is_unreachable` | Startup returns with the task alive, its failed pass logged. Shutdown cancels the task. |
| shutdown / reset | U `test_reset_cancels_the_recovery_task` | `EngineState.reset()` cancels it. |
| flag documented (L7-8) | U `test_the_recovery_flag_is_a_bool_that_defaults_off_and_is_documented` | All three settings are named in FEATURE_GATES. |

## Existing tests (L7-4)

All pass unchanged. 227 passed in the unit group and 49 in the integration group, both
including I and U:
- trigger:
  - `tests/unit/test_graph_inference_trigger.py` (33)
  - `tests/unit/test_graph_inference_handlers.py` (30)
- delivery ordering:
  - `tests/unit/test_obligation_delivery_order.py` (19)
  - `tests/integration/test_obligation_delivery_order.py` (6)
  - `tests/integration/test_obligation_delivery_order_multiprocess.py` (2)
- obligation key:
  - `tests/unit/test_obligation_key_content.py` (39)
  - `tests/integration/test_obligation_key_content.py` (14), including
    `test_identical_pending_content_keeps_its_key_across_a_restart`
- boot:
  - `tests/unit/test_boot_cancellation.py` (5)
  - `tests/unit/test_boot_init_schema.py` (29)
  - `tests/integration/test_boot_init_schema.py` (7)
  - `tests/unit/test_line_provenance_boot_check.py`
- other:
  - `tests/integration/test_inference_resync_identity.py`
  - `tests/integration/m2_stage_observation/`
  - `tests/integration/m2_echo/`
  - `tests/contracts/test_contracts.py`

Nothing is skipped, xfailed or weakened. No default changed. `make validate` and `make check`
pass at the lane head (PR body).

## Not claimed

- P06(b), target consumption before result persistence, is EIE-owned. CEG keeps the
  obligation not-accepted and the key stable, as before.
- No graceful drain of in-flight sends at shutdown (the spec says no `drain_inflight` change).
- The reconciler re-reads every entity once per full cycle of its cursor. Its cost is the
  rule evaluation of `batch_size` entities per tenant per interval.

## Activation note

Turning `graph_inference_obligation_recovery_enabled` on over an existing graph makes the
reconciler evaluate entities that were never evaluated, so CEG emits findings for history.
- The backlog is bounded: at most `graph_inference_recovery_batch_size` entities per tenant per
  `graph_inference_recovery_interval_seconds`.
- Operators should expect it, and may start with a small batch size.

## Known limitation

- **No index on the sweep's predicates.** The obligation sweep (`read_recoverable_obligations`)
  filters on `status` and orders on `evaluated_at`. Neither has an index, so each pass scans the
  tenant's obligations; only the rows returned are capped at the batch size.
- **Follow-up.** An index created in `init_schema`, carried by M2-L3, which owns
  `engine/handlers.py`. It is not added in this lane.
- **Audit.** Raised by the auditor at `f93e2c6`, together with the sweep starvation and the
  reconciler's skip above 500. Both of those are fixed at `ef6a4c3`, with tests written first at
  `571ec7e`.
