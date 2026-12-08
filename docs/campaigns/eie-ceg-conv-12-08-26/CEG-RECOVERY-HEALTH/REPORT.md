<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, eie-ceg-conv-12-08-26, ceg-recovery-health, lane-report]
owner: engine-team
status: active
/L9_META -->

# CEG-RECOVERY-HEALTH — Lane Report

Campaign: `eie-ceg-conv-12-08-26`
Lane: `CEG-RECOVERY-HEALTH`
Repository: `Quantum-L9/Cognitive.Engine.Graphs`
Task: TASK-002 (lane report), reporting on the TASK-001 change

## Lane spec (verbatim from the campaign source)

The lane is wave `W0` ("lane") of campaign `eie-ceg-conv-12-08-26`, dropped at
`docs/campaigns/eie-ceg-conv-12-08-26/CEG-RECOVERY-HEALTH/CAMPAIGN_SOURCE.yaml`.

### Objective

> Add a default-off settings flag obligation_recovery_health_enabled in engine/config/settings.py. When on, handle_health in engine/handlers.py includes the recovery loop state (running, stopped or disabled) plus a reason string, read through engine/state.py and engine/feedback/obligation_recovery.py. When off, the health response is byte-identical to main. Add one row for the flag to docs/FEATURE_GATES.md.

### Write paths

Declared scope include:

- engine/feedback/obligation_recovery.py
- engine/state.py
- engine/handlers.py
- engine/config/settings.py
- docs/FEATURE_GATES.md
- tests/unit/test_obligation_recovery_health.py
- docs/campaigns/eie-ceg-conv-12-08-26/CEG-RECOVERY-HEALTH/REPORT.md

Declared scope exclude:

- .github/workflows/**
- .l9/**
- Dockerfile
- docker-compose.yml
- remote mutation, push, PR, merge, release, deploy

### Acceptance

- AC-TASK-001: "tests/unit/test_obligation_recovery_health.py proves: flag off gives a payload byte-identical to the pre-change payload; flag on with the task running reports running; with the task done or cancelled reports stopped with a reason; with recovery not configured reports disabled. The unit suite passes."
- AC-TASK-002: "Report carries the spec and the Hosted receipt section."
- GATE-001 (`lane_validated`) pass criteria:
  - Every task is complete with its declared validation passing.
  - Admission evidence binds the target repository revision.
  - No remote mutation was attempted by the campaign.

## Change made

Commit `b2962285` ("pec: FEATURE_GATES output", TASK-001), 5 files changed, 226 insertions:

- `docs/FEATURE_GATES.md` (+6): added the "Obligation Recovery Health" flag row
  (`obligation_recovery_health_enabled`, default `False`) and a "Health exposure"
  note under §13.
- `engine/config/settings.py` (+7): added the default-off flag
  `obligation_recovery_health_enabled: bool = False`.
- `engine/feedback/obligation_recovery.py` (+26): added `recovery_loop_status()`,
  which returns `{"state": ..., "reason": ...}` where `state` is `running`,
  `stopped` (with a reason) or `disabled`, read through the recovery task held in
  `EngineState` and the `graph_inference_obligation_recovery_enabled` flag.
- `engine/handlers.py` (+5): in `handle_health`, when
  `obligation_recovery_health_enabled` is on, adds
  `response["obligation_recovery"] = recovery_loop_status()`; the key is absent
  while the flag is off, so the off response is byte-identical to before.
- `tests/unit/test_obligation_recovery_health.py` (+182): new unit test module, 7 tests.

`engine/state.py` was a declared write path but required no change: `EngineState`
already held `inference_recovery_task` / `set_inference_recovery_task` at the base
revision (`d5493ec9`), so the new code reads through it without modifying it.

## Tests and their result before and after the change

Before the change, `tests/unit/test_obligation_recovery_health.py` did not exist
(the commit adds it as a new file), so the recovery-loop health exposure had no
dedicated coverage; `handle_health` returned only `status` and `checks`.

After the change:

- `python -m pytest -q -p no:cacheprovider tests/unit/test_obligation_recovery_health.py` — PASS (7 passed).
- `python -m pytest -q -p no:cacheprovider tests/unit -m unit` — PASS (exit code 0; only pre-existing SKIPPED entries and one pre-existing XFAIL, no failures).
- `ruff check` on the touched files (`engine/feedback/obligation_recovery.py`,
  `engine/state.py`, `engine/handlers.py`, `engine/config/settings.py`,
  `tests/unit/test_obligation_recovery_health.py`) — all PASS.

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. This lane performed repo-local work
only; no remote mutation (push, PR, merge, release, deploy) was attempted, so the
hosted CI result on the PR head has not been observed and is UNKNOWN until CI runs.
