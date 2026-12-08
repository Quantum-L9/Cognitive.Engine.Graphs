<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, eie-ceg-conv, ceg-breaker-ledger, broad-except]
owner: engine-team
status: active
/L9_META -->

# CEG-BREAKER-LEDGER — lane report

Campaign: `eie-ceg-conv-12-08-26`
Lane: `CEG-BREAKER-LEDGER` (workstream `WS-01` / `ceg_breaker_ledger`)
Repository: `Quantum-L9/Cognitive.Engine.Graphs`
Base: `d5493ec9ae6acf6c48d861595fc43a7add952a38`
Integrated head: `204aed891928976affa6e438a4187e463fa6ea3d`

## Lane spec

### Objective

> Add the #642 marker comment to that catch in the exact format of the other
> ledgered catches (one comment line, no code change) and add the matching row
> to docs/contracts/BROAD_EXCEPT_BOUNDARIES.md in the existing table format.
> Marker and ledger row follow the existing format; any existing broad-except
> ledger test passes; the unit suite passes; no executable code changes.
> Standing constraints: preserve the architecture (one authoritative
> SemanticSpec compiled into a native CEG DomainSpec and a native EIE
> cartridge; each engine keeps its own contract, validation and
> responsibilities; no domain-specific logic hardcoded in either generic
> engine). Stay inside the declared paths. No skipped, xfail, deleted or
> weakened test; no scoring change; no edit to any path outside the declared
> paths, including build, environment, deploy/, infra/ and .github/workflows/
> files.

### Write paths

- `engine/graph/circuit_breaker.py`
- `docs/contracts/BROAD_EXCEPT_BOUNDARIES.md`

### Acceptance

> Marker and ledger row follow the existing format; any existing broad-except
> ledger test passes; the unit suite passes; no executable code changes.

## Change made

The lane ledgered the one remaining broad catch in
`engine/graph/circuit_breaker.py`, `CircuitBreaker.call` (the `except Exception`
on line 256). Two files changed, purely additive — no executable code changed:

1. `engine/graph/circuit_breaker.py` — added a one-line `#642` marker comment
   directly above the broad `except Exception as exc:`

   ```
   # broad-except retained (#642): breaker must act on every guarded-call failure; func is any query or transaction code
   ```

2. `docs/contracts/BROAD_EXCEPT_BOUNDARIES.md` — added the
   `## 2026-12-08: EXCEPTS-BREAKER slice E (1 site)` section with row `E1`
   (`engine/graph/circuit_breaker.py:256`, `CircuitBreaker.call`), recording
   that the catch is retained (not narrowed): the breaker must count or rule
   neutral every failure from the guarded call and re-raise unchanged.

## Tests

Relevant tests: the broad-except ledger test
`tests/unit/test_broad_except_retained_engine.py`, plus the full unit suite and
ruff on the changed module.

- `tests/unit/test_broad_except_retained_engine.py::test_the_breaker_keeps_its_single_unreviewed_catch`
  asserts `engine/graph/circuit_breaker.py` has exactly one broad `except`.
  The marker is a comment line, not a new handler, so the count is 1 before and
  after the change; the assertion holds in both states.
- Unit suite `python -m pytest -q -p no:cacheprovider tests/unit -m unit`
  — after the change: **PASS** (exit 0), recorded in the TASK-001 verification
  receipt `VERIFY-9553c88444ef42ed`.
- `ruff check engine/graph/circuit_breaker.py` — after the change: **PASS**
  (`All checks passed!`).

Before the change (base `d5493ec9`) the change did not yet exist; the change is
additive-only (one comment line plus one docs row) and alters no executable
behavior, so the breaker catch-count test and the unit suite are unaffected by
construction. The attempt baseline captured no separate pre-change test run.

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. At the time this report was
written, the lane's PR had not been opened and no hosted CI run exists to
report; the hosted result will be known only after CI runs on the PR head.
