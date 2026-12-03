<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l6, observability]
owner: engine-team
status: active
/L9_META -->

# M2-L6 — CEG-local stage observation for graph-read inference (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decision D1. **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start (contains M2-L1 `1ebf9467`).
**Inputs:** `CENSUS.md` row M2-P05 (evidence, gap, proposed lane M2-L6).

## Objective

Make the stages CEG owns distinguishable and countable, without a shared event schema and without claiming stages CEG cannot see:

1. Count, per tenant, each obligation **decision** (`unchanged`, `no_findings`, `same_findings`, `emit`, `entity_not_found_for_tenant`, `superseded_by_concurrent_evaluation`, `obligation_constraint_missing`) and each delivery **disposition** (`accepted`, `partial`, `unconfirmed`, `blocked`, `skipped`, send failure left `pending`), plus graph application (`synced`, `stale`) of the sync that scheduled the evaluation.
2. Counters live on `EngineState` (bounded: a fixed key set per tenant, tenants bounded by the allowlist or an explicit cap; no unbounded dict), are reset on `EngineState.reset()`, and are incremented at the existing decision and disposition points in `engine/feedback/graph_inference_trigger.py` / `engine/gate_egress.py` only — no new code path, no behaviour change.
3. They are read through the existing `health` action (`engine/handlers.py` `handle_health`, signature unchanged) under a new key, only when the new flag `graph_inference_stage_counters_enabled` (default **False**, `engine/config/settings.py`, documented in `docs/FEATURE_GATES.md`) is on. With the flag off the health response is byte-identical to today.
4. The response names the boundary explicitly: `accepted` means EIE intake acknowledgement only; consumption, retention and result persistence are EIE-observed and reported as `not_observed_by_ceg`, never inferred.

No Prometheus, no new dependency, no chassis change, no logging configuration.

## Write paths

- `engine/feedback/graph_inference_trigger.py`, `engine/gate_egress.py` (increment calls only), `engine/state.py` (counter store), `engine/config/settings.py` (one flag), `engine/handlers.py` (`handle_health` body only)
- `docs/FEATURE_GATES.md` (one section)
- `tests/unit/test_m2_p05_*.py`, `tests/integration/m2_stage_observation/**` (new)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L6/**` (`SPEC.md` byte-for-byte, `EVIDENCE.md`)

Read-only: `chassis/**`, `engine/boot.py`, every other engine module, packs, `CENSUS.md` (the CTO updates it after merge), EIE, Gate.

## Acceptance

- L6-1: `test_p05_each_obligation_transition_is_counted_by_stage` (first, failing before the change) drives emit→accepted, emit→partial, a send failure left pending, and no_findings, and asserts distinct counter increments per stage and tenant.
- L6-2: with the flag off, `handle_health` output is byte-identical to `main` (test), and no counter code changes any decision, key, emission or graph write (existing inference/obligation tests pass unchanged, named by id).
- L6-3: counters are bounded and tenant-isolated (test: a second tenant's activity does not change the first tenant's counters; a tenant cap is enforced).
- L6-4: the reported shape states `not_observed_by_ceg` for consumption, retention and result persistence.
- L6-5: flag documented in `docs/FEATURE_GATES.md`; no default changed; nothing skipped, xfailed or weakened; `make validate` and `make check` pass.
