<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, rem-2, ceg-hygiene]
owner: engine-team
status: active
/L9_META -->

# Lane REM-2 CEG-HYGIENE — inline DSN password and an over-permissive test mock (campaign conv1210-rem)

Brief-Kind: builder

## CONTEXT

Overnight remediation campaign. Two CEG scanner findings from #642, both verified genuine:

1. gitleaks alert 1106 (`l9-postgres-url-password`, error) at `.github/workflows/deep-plan.yml:300`: an inline
   `postgresql://<user>:<password>@…` DSN for a throwaway service container.
2. CodeQL alert 1105 (`py/overly-permissive-file`, high) at `tests/unit/test_tool_safe_child_output.py:209`: a mock
   whose default is `mode=0o777`.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs — `.github/workflows/deep-plan.yml`,
`tests/unit/test_tool_safe_child_output.py`, plus the lane spec.

Non-goals:

- no allowlist, `nosemgrep`, gitleaks ignore or dismissal;
- no change to what the deep plan tests.

Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/REM-2.md` (copy this brief into it as the first commit)
- H1: deep-plan builds the DSN from separate env vars (user, password and host as separate service-container env), so
  the source file contains no `user:password@` URL literal. The container still receives an equivalent connection.
  Show the workflow still works: if it supports workflow_dispatch, run it on the branch and put the URL in the PR
  body; otherwise state that it doesn't and show the step diff.
- H2: the test mock's default mode becomes 0o600. The test's assertions on real chmod behaviour (lines ~145-166) are
  unchanged and pass.
- H3: required CI is green at the PR head and the PR is mergeable clean. The PR body names alerts 1106 and 1105 as
  expected to close on the next Core nightly.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then (as a separate call) `PR_REMEDIATE=0 make pr`. Write a
ready-to-merge CTO-STATUS line with the PR and head, then an idle line.
