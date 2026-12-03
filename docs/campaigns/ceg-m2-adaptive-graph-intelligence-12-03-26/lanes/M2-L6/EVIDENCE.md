<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l6, observability]
owner: engine-team
status: active
/L9_META -->

# M2-L6 — evidence (CEG-local stage observation, M2-P05)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P05](../../CENSUS.md).

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `1ebf9467d6e2` (contains M2-L1, #655) |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_stage_observation/test_stage_counters_real_graph.py`; **U** = `tests/unit/test_m2_p05_stage_counters.py` |

## Change (flag `graph_inference_stage_counters_enabled`, default **False**)

| File | Change |
|---|---|
| `engine/config/settings.py` | the flag (one field) |
| `engine/state.py` | per-tenant counter store on `EngineState`. Fixed keys `INFERENCE_STAGE_KEYS`; tenants bounded by the allowlist or `MAX_STAGE_COUNTER_TENANTS` (256); process-wide overflow count; cleared by `reset()`; `inference_stage_snapshot(tenant)`; `INFERENCE_STAGE_BOUNDARY` |
| `engine/feedback/graph_inference_trigger.py` | `_count_stages` (returns at once with the flag off), called at the two decision points of `evaluate_and_record` (missing constraint; after the compare-and-set reconcile) and at the disposition point of `deliver` (right after `classify_intake_ack`) |
| `engine/handlers.py` | `handle_health` body: with the flag on, adds `graph_inference_stages` for the requesting tenant |
| `docs/FEATURE_GATES.md` | one section, §13 "Graph inference stage counters" |

`engine/gate_egress.py` is unchanged: its disposition is counted where `deliver` receives it.
No chassis, boot, dependency, Prometheus or logging change.

## Acceptance

- **L6-1 — demonstrated, tests first.** I `test_p05_each_obligation_transition_is_counted_by_stage`.
  - Committed before the engine change at `6467ebe`; it failed there because the flag did
    not exist (`AttributeError: … has no attribute 'graph_inference_stage_counters_enabled'`).
  - It passes at the lane head. Through the real sync, inference and delivery path on Neo4j
    (TEST_ONLY PlasticOS pack, rules `infer_geography_from_postal_code` and
    `test_obl_key_credit_band`), it drives these transitions:
    - emit → `accepted` (two findings, both queued);
    - emit → `partial` (two findings, one queued);
    - emit → send failure left `pending` (Gate refuses);
    - `no_findings`;
    - `unchanged` (identical resync).
  - It then reads `health` for `plasticos`: decisions `emit 3`, `no_findings 1`,
    `unchanged 1`; dispositions `accepted 1`, `partial 1`, `pending 1`; every other key 0.
    The double recorded three sends.
- **L6-2 — demonstrated.**
  - U `test_flag_off_the_health_response_is_exactly_status_and_checks`: with the flag off the
    response serializes to exactly `{"status", "checks"}` as before.
  - U `test_flag_on_only_adds_the_stage_key_for_the_requested_tenant`: with the flag on, the
    rest of the response is equal.
  - U `test_flag_off_the_trigger_counts_nothing`.
  - The counter calls only read their arguments, and no decision, key, emission or graph
    write depends on them. The existing suites pass unchanged (350 passed together with I
    and U):
    - `tests/unit/test_graph_inference_egress.py`
    - `tests/unit/test_graph_inference_handlers.py`
    - `tests/unit/test_graph_inference_trigger.py`
    - `tests/unit/test_obligation_delivery_order.py`
    - `tests/unit/test_obligation_key_content.py`
    - `tests/unit/test_wave4_state_resilience.py`
    - `tests/integration/test_inference_resync_identity.py`
    - `tests/integration/test_obligation_delivery_order.py`
    - `tests/integration/test_obligation_delivery_order_multiprocess.py`
    - `tests/integration/test_obligation_key_content.py`
    - `tests/contracts/test_contracts.py`
    - `tests/test_enrich.py`
    - `tests/test_handlers.py`
- **L6-3 — demonstrated.**
  - U `test_counters_are_tenant_isolated_and_keep_only_fixed_keys`: a second tenant's
    activity leaves the first tenant's snapshot unchanged; unknown keys and groups are not
    stored.
  - U `test_the_tenant_cap_is_enforced_and_overflow_is_not_attributed`: with a cap of 2, tenants
    3 and 4 are not tracked, the overflow is 2, and tracked tenants keep counting.
  - U `test_an_allowlist_bounds_the_counted_tenants`.
  - U `test_with_an_allowlist_the_fallback_cap_does_not_apply`: with an allowlist, every
    allowlisted tenant is counted beyond the fallback cap (review finding, fixed at `50fb48b`).
  - U `test_reset_clears_the_counters`.
  - On Neo4j, I also asserts that another tenant (`synthneutral`) reads all zeros after
    `plasticos` activity.
- **L6-4 — demonstrated.** I and U assert `boundary`:
  - `accepted: eie_intake_acknowledgement_only`;
  - `consumption`, `retention` and `result_persistence` are each `not_observed_by_ceg`.
- **L6-5 —**
  - The flag is documented in `docs/FEATURE_GATES.md` (§13 section).
  - U `test_the_flag_is_a_bool_that_defaults_off`;
    `tests/contracts/test_contracts.py::TestContract21FeatureFlagDiscipline` passes.
  - Nothing is skipped, xfailed or weakened.
  - `make validate` and `make check` pass at the lane head (PR body).

## Also covered by the fixed key set

- U `test_the_decision_keys_are_exactly_the_trigger_decisions`: the decision keys equal every
  `DECISION_*` value of the trigger.
- U `test_every_intake_disposition_is_a_counted_key[*]`: every status `classify_intake_ack`
  returns is a counted key.

## Not in this lane

- **Graph application (`synced`, `stale`) of the scheduling sync** is NOT implemented.
  - Those counts exist only in `handle_sync`'s result (`engine/handlers.py:2233-2265`).
  - The trigger receives the raw batch (`_schedule_graph_inference`,
    `engine/handlers.py:2268`), stale rows included, so it cannot tell them apart.
  - Counting them needs a call in `handle_sync`, outside this lane's write paths.
  - Raised as a `CTO-QUESTION`. No placeholder keys were added.
- **Not counted:** the pre-send delivery outcomes `superseded` and `deferred`, which `deliver`
  returns before any send. They are not intake dispositions.
- **Not claimed:** consumption, retention and result persistence, which EIE observes.
  Counts are per process and in memory, not persisted or aggregated.
- **Exposure note:** `health` is unauthenticated. With the flag on, it reports activity
  counts for the tenant id it is asked about. The flag stays off by default, and
  FEATURE_GATES says when to turn it on.
