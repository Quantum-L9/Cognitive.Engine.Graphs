<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-pin

## Objective

Repin deep-plan checkout-external to an l9-ci-core main SHA

## Decisions

master approval (M1)

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

.github/workflows/deep-plan.yml

## Acceptance & required tests

Pin is a Core main SHA verified by full-history ancestry; action.yml inputs unchanged; actionlint/zizmor/check_action_refs pass.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#598, head e88c9a264e7531a68470540907c3c8788db8eaeb, proof integration #601 run 46527024109; merged 2d6ed736.
