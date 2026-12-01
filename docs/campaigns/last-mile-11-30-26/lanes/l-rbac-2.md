<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-rbac-2

## Objective
Close known gap auth/rbac-policy on Gate#38 evidence (Gate main 1de18c4b, run 46529344504)

## Decisions
D2, D5

## Scope & non-goals
Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths
tests/fixtures/gate_evidence/**, tests/contracts/test_rbac_gate_binding.py, docs/contracts/auth/rbac-policy.yaml, tests/contracts/test_known_gaps.py

## Acceptance & required tests
Pinned Gate evidence receipt; test that spec.yaml advertised actions equal the receipt's set and admin/enrich rows match handler guards and prod L9_ALLOWED_ACTIONS; contract operational_verified for Gate#37 items 1–3; release_ready false; must_not_claim unchanged; closure after #597 (D5).

## Dependencies
After l-trace.

## Merge method
Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status
PR #621 merged as squash 796af807413a7664dd8ed743b14d49b4f9b1d3d4 (head 33a456550f839c866c4a6864f2dec179b9ca384f); auditor PASS@33a45655; Gate#38 1de18c4b verified by master over REST. Open: release_ready stays false; root-registration binding stays must_not_claim.
