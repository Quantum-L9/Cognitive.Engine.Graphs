<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-l5

## Objective

Two writers on buyer lines: writer-scoped stale-line delete, per-writer sync_version, l9.ceg.sync-ack/v1

## Decisions

D7, D9–D12, D14–D17 (frozen two-writer contract v1 + A1 + A1.1; ../contracts/two-writer-contract-v1.md)

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

engine/sync/generator.py, engine/sync/row_contract.py, engine/config/settings.py, engine/handlers.py (handle_sync result), chassis (writer-node context only), docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_sync_writer_scoped_delete.py, tests/integration/test_two_writer_lines.py

## Acceptance & required tests

Frozen contract v1+A1+A1.1 exactly; flag off reproduces today's Cypher; W1–W6 on real Neo4j failing-first where main is wrong, W5 concurrent ≥20 rounds; a refusal test per reason string; stack #604→#606→#607 merged bottom-up.

## Dependencies

W4 uses l-p22.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

Stack #604 → #606 → #607 (bottom-up): 604 e20539648515844a7100ca31e7e831ca4185ead0; 606 594ad814e45bc424d71c0b34642d44f786d2e295; 607 e5a3922a54059ae8be545e8133262fece466cdfe; re-proving on main 5e56820f; open.
