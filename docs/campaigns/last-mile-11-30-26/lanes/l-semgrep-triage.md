<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-semgrep-triage

## Objective

Read-only triage of 91 pre-existing central semgrep findings

## Decisions

D13

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

none (read-only)

## Acceptance & required tests

Not given as a list in the campaign brief. D13 answer: classify each finding as real defect / fixture false positive / ignore-file gap, propose fix per class; no code change. Result: ../semgrep-triage-2026-11-30.md.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

No PR (read-only); done. Open: Core/SDK owner action (semgrep-triage-2026-11-30.md).
