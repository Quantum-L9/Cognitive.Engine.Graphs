<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-eval

## Objective

Measure-mode release eval runner (#440 phase A)

## Decisions

D6

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

tests/fixtures/eval/**, tools/release_eval.py, tests/unit/test_release_eval.py, Repo.mk (eval target), engine/handlers.py (_handle_evaluate docstring)

## Acceptance & required tests

Versioned synthetic dataset with digest; runner fails closed; measure mode thresholds null; --thresholds enforcement exits 1 on breach; unit tests; ablation docstring fixed.

## Dependencies

L-EVAL-CI runs after l-eval + l-bench + l-pin.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#595, head 04fb84e5308308c44ce1375a6f8e21e88f8b73d9, proof integration #601 run 46527024109; merged baf28593. Open: thresholds await owner sign-off after first measured deep-plan run.
