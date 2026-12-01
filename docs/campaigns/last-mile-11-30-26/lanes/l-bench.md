<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-bench

## Objective

Release benchmark runner, measure mode (#440 phase A)

## Decisions

D6

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

tools/release_benchmark.py, tests/unit/test_release_benchmark.py

## Acceptance & required tests

p50/p95/p99 + CI method, warm/cold, hardware + Neo4j recorded; measure mode; --thresholds; unit tests for percentile/CI math and fail-closed.

## Dependencies

L-EVAL-CI runs after l-eval + l-bench + l-pin.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#596, head 2c3ada35939bc105b630d19a65428cfab67fe079, proof integration #605 run 46530535757; merged 7c4ce3c2. Open: L-EVAL-CI (deep-plan wiring) not yet assigned.
