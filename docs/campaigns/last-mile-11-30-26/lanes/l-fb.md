<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-fb

## Objective

Close known gap feedback/convergence-loop on candidate_only policy

## Decisions

D1, D5

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

docs/contracts/feedback/convergence-loop.yaml, tests/contracts/test_known_gaps.py

## Acceptance & required tests

Decision recorded in convergence-loop.yaml (decided, candidate_only, 2026-11-30, operator; caveat apply unbuilt); deep-plan CI receipt naming tests/unit+integration test_feedback_weight_governance.py; moved to CLOSED_GAPS; regression checks pinned outside xfail.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#594, head fa89d63c9ea020e6882a04f847186e135ce2d117, proof integration #601 run 46527024109; merged 8d6c0afc. Open: applying a candidate is unbuilt (caveat in contract).
