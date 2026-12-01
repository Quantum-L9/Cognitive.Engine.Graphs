<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: rbac-gate38

## Objective

Converge Gate#38 caller-policy matrix (Constellation.Gate)

## Decisions

pre-approved

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

Gate PR #38 paths

## Acceptance & required tests

Not given as a list in the campaign brief.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

Gate#38, head 1d495d6d9c8d717d67608ba7a9b206e54ea6a16a, proof Gate Analyze (central Core) success; merged by master as 1de18c4b; Gate scope handed to Gate CTO.
