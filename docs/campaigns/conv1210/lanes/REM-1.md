<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, rem-1, ceg-wfperm, security]
owner: engine-team
status: active
/L9_META -->

# Lane REM-1 CEG-WFPERM — least-privilege workflow permissions (campaign conv1210-rem)

Brief-Kind: builder

## CONTEXT

Founder directive "GATE × CEG × EIE: OVERNIGHT REMEDIATION CAMPAIGN". This is a security-class defect, verified genuine.

CEG nightly-findings issue #642 (Core run 48508904847, scanned c01fd557; HEAD d8e0ce2c has no workflow change since
then) lists 10 CodeQL `actions/missing-workflow-permissions` alerts. None of these workflows has a `permissions:` block:

- `.github/workflows/ci-quality.yml`: alerts 1083, 1086, 1090, 1092 (jobs at lines 55, 104, 148, 175)
- `.github/workflows/compliance.yml:20`: alert 1084
- `.github/workflows/coderabbit-notify.yml:8`: alert 1085
- `.github/workflows/contracts.yml`: alerts 1193-1196 (lines 23, 38, 54, 70)

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs only. The 4 workflow files above, plus the lane spec.

Non-goals:

- no behaviour change;
- no suppression or dismissal;
- do not touch `nightly.yml` or the `install-consumer-ci@v2` pin (#1093/#1197, routed to Core).

Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/REM-1.md` (copy this brief into it as the first commit)
- W1: each of the 4 workflows declares least-privilege permissions: top-level `permissions: contents: read`, plus a
  job-level grant only where a step provably needs more (e.g. `pull-requests: write` for a commenting step,
  `security-events: write` for a SARIF upload). The PR body lists every grant beyond `contents: read`, together with
  the step that needs it.
- W2: every job in those 4 workflows still succeeds at the PR head, with the same check names. No job silently loses a
  needed permission: a 403 in any job log counts as a failure.
- W3: required CI is green at the PR head and the PR is mergeable clean. The PR body names the 10 alert ids that are
  expected to close on the next Core nightly.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then (as a separate call) `PR_REMEDIATE=0 make pr`. Write a
ready-to-merge CTO-STATUS line with the PR and head once green, then an idle line.
