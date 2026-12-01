<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-records

## Objective

This lane record / campaign pack

## Decisions

master directive 2026-12-01 (M10)

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

docs/campaigns/last-mile-11-30-26/**

## Acceptance & required tests

Not given as a list in the campaign brief. M10: campaign pack published in-repo; no lane without its spec here. Docs only; make validate passes.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#608; in progress.
