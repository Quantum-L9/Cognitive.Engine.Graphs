<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-schema

## Objective

init_schema at boot behind a flag; required-property existence constraints

## Decisions

D8

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

engine/boot.py, engine/handlers.py (_init_schema), engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_boot_init_schema.py, tests/integration/test_boot_init_schema.py

## Acceptance & required tests

Failing witness that boot leaves the obligation constraint missing; init_schema at boot behind a flag (default on) with a non-silent failure policy; Enterprise existence constraints for spec-required properties (Station.title); concurrent boot witness.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#603, head e77f2f504ee02db766595536edf2eff4cf564b21; re-proving on main 5e56820f; open.
