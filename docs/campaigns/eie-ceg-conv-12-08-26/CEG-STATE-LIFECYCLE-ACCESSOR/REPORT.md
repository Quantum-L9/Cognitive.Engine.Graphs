<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, eie-ceg-conv-12-08-26, ceg-state-lifecycle-accessor, lane-report]
owner: engine-team
status: active
/L9_META -->

# CEG-STATE-LIFECYCLE-ACCESSOR — Lane Report

Campaign: `eie-ceg-conv-12-08-26`
Lane: `CEG-STATE-LIFECYCLE-ACCESSOR`
Repository: `Quantum-L9/Cognitive.Engine.Graphs`
Task: TASK-002 (lane report), reporting on the TASK-001 change

## Lane spec (verbatim from the campaign source)

The lane is wave `W0` of campaign `eie-ceg-conv-12-08-26`, compiled from the accepted
blueprint (`TASK_CARDS.yaml`, `PROGRAM.yaml`, `CONVERGENCE_GATES.yaml`) at
`/pec/home/.l9/blueprints/eie-ceg-conv-ceg-state-lifecycle`.

### Objective

> Add a public, read-only lifecycle marker to EngineState in engine/state.py (for example a property named lifecycle_token returning an object that EngineState.reset() replaces and nothing else changes, such as a new object() assigned in __init__ and in reset(); do not reuse _lock for it) with a docstring stating that it changes exactly when the engine lifecycle is reset. Switch engine/feedback/obligation_recovery.py to record and compare that marker instead of state._lock (rename the record field accordingly and update the docstrings and comments that mention _lock). Behaviour must not change: a loop cancelled through stop_recovery() in the same lifecycle reports stopped/obligation_recovery_task_cancelled, a reset engine with no loop started in its lifecycle reports disabled/obligation_recovery_task_not_started, and the flag-off health payload stays byte-identical. Add a unit test named test_rem_lifecycle_token_changes_only_on_reset in tests/unit/test_obligation_recovery_health.py proving the token is stable across stop_recovery() and changes on reset(). Do not edit any test whose name starts with test_audit_. tests/unit/test_obligation_recovery_health.py passes in full, including both test_audit_ tests unchanged and the new token test; obligation_recovery.py no longer references _lock; the unit suite stays green. Standing constraints: preserve the architecture (one authoritative SemanticSpec compiled into a native CEG DomainSpec and a native EIE cartridge; each engine keeps its own contract, validation and responsibilities; no domain-specific logic hardcoded in either generic engine). Stay inside the declared paths. No skipped, xfail, deleted or weakened test; no scoring change; no edit to any path outside the declared paths, including build, environment, deploy/, infra/ and .github/workflows/ files.

### Write paths

Declared scope include:

- engine/state.py
- engine/feedback/obligation_recovery.py
- tests/unit/test_obligation_recovery_health.py
- docs/campaigns/eie-ceg-conv-12-08-26/CEG-STATE-LIFECYCLE-ACCESSOR/REPORT.md

Declared scope exclude:

- .github/workflows/**
- .l9/**
- deploy/**
- infra/**
- remote mutation, push, PR, merge, release, deploy

### Acceptance

- AC-TASK-001: "tests/unit/test_obligation_recovery_health.py passes in full, including both test_audit_ tests unchanged and the new token test; obligation_recovery.py no longer references _lock; the unit suite stays green."
- AC-TASK-002: "Report carries the spec and the Hosted receipt section."
- GATE-001 (`lane_validated`) pass criteria:
  - Every task is complete with its declared validation passing.
  - Admission evidence binds the target repository revision.
  - No remote mutation was attempted by the campaign.

## Change made

Commit `c0273e75` ("pec: obligation_recovery output", TASK-001), 3 files changed,
54 insertions(+), 13 deletions(-):

- `engine/state.py` (+14): added the public read-only `lifecycle_token` property,
  backed by a new `_lifecycle_token` attribute holding a fresh `object()` assigned in
  `__init__` and again in `reset()`. Nothing else changes it. The docstring states
  that it changes exactly when the engine lifecycle is reset.
- `engine/feedback/obligation_recovery.py` (13 changed): renamed the
  `_RecoveryLoopRecord.state_lock` field to `lifecycle_token`; `start_recovery` now
  records `state.lifecycle_token` instead of the private `state._lock`, and
  `recovery_loop_status` compares `_recovery_loop.lifecycle_token is
  state.lifecycle_token` instead of `_recovery_loop.state_lock is state._lock`.
  Docstrings and comments that mentioned `_lock` were updated. The file no longer
  references `_lock`.
- `tests/unit/test_obligation_recovery_health.py` (+27): added
  `test_rem_lifecycle_token_changes_only_on_reset`, proving the token is stable
  across `start_recovery()` and `stop_recovery()` and changes on `reset()`. No
  `test_audit_*` test was edited.

## Tests and their result before and after the change

Before the change, `tests/unit/test_obligation_recovery_health.py` held 10 tests (the
module and its coverage were introduced by the CEG-RECOVERY-HEALTH lane at #742) and
did not contain `test_rem_lifecycle_token_changes_only_on_reset`;
`engine/feedback/obligation_recovery.py` still read the private `EngineState._lock`.

After the change (verified in this worktree at `c0273e75`):

- `python -m pytest -q -p no:cacheprovider tests/unit/test_obligation_recovery_health.py` — PASS (11 passed).
- `grep _lock engine/feedback/obligation_recovery.py` — no matches (the file no longer references `_lock`).

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. This lane performed repo-local work only;
no remote mutation (push, PR, merge, release, deploy) was attempted, so the hosted CI
result on the PR head has not been observed and is UNKNOWN until CI runs.
