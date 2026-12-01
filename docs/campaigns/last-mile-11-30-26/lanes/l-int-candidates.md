<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-int-candidates

## Objective

Throwaway integration candidates (l-int-c1/c2)

## Decisions

master approval (M2)

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

branch only, never merged

## Acceptance & required tests

Not given as a list in the campaign brief. M2: integration proof = throwaway "DO NOT MERGE" PR on the merged tree, closed after read.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#601 head 9e1ac017c81261774712951e9ef62e95f650bb09 (run 46527024109); #605 head 93cc6c5ffde8dac63a4aebd0840c1ae63b4f8592 (run 46530535757); both closed as read. Details: ../EVIDENCE.md.
