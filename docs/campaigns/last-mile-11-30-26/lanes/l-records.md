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
Merged: #608 (17c813f4), #609 (e41d2e19), #610 (3388c68e), #611 (296082d6), #613 (0fcbad8e), #615 (0643b0f1), #620 (8c1d2a57), #623 (8e7a5ee0), #625 (e79b1aaf), #628 (58ea7226: D35-D37, M-XCONF-2 + A4, M-P22, l-eval-ci notes, l-p22-provenance-marker and l-a2-conf-stale specs, deploy-checklist-two-writer.md); #622 (l-obl-key, 4b010654). Current update: branch agent/claude-code/ceg-591-l-records-11, PR #632 (l-p22 boot check scope per CTO answer, resync fixture question; M9; deploy checklist operator order and enrich note; l-enrich-guard and l-line-takeover-witness specs folded from #633); in progress.
