<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, ceg-ratchet]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-RATCHET: disposition the CEG nightly findings ratchet rise (campaign conv1210)

Brief-Kind: builder

## CONTEXT

The CEG nightly findings issue #642 (Core central scan run 48508904847, CEG main c01fd557) reports
Ratchet: fail, 42 open against 41 the night before, with one new finding: code-scanning alert #1197
`actions/unpinned-tag` (medium) in `.github/workflows/nightly.yml`. The master routed it here from
CTO-CI (nightly-sink L1). It is off the critical path. Disposition the actual finding at CEG: fix it, or
record it with an authoritative justification. Never reset or raise a baseline.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs `.github/workflows/nightly.yml` (pin the unpinned action
reference to a full commit SHA with a version comment, matching the repo's existing pin convention), plus
the lane spec. Read: everything else.
Non-goals: no baseline change, no waiver unless pinning is impossible, no other alerts (the existing
#1083-series are not the rise), and no change to what the workflow does.
Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/CEG-RATCHET.md` (copy this brief into it as the first commit)
- K1: the PR names alert #1197, its rule, file and line, and the action reference that was unpinned, plus
  the commit SHA it is pinned to and how that SHA was verified to be the tag's commit.
- K2: `actions/unpinned-tag` no longer fires on `.github/workflows/nightly.yml` at the PR head (CodeQL
  actions analysis on the PR, or the code-scanning result for the PR ref).
- K3: required CI is green at the PR head; any workflow-lint and sha-pins checks pass.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then `PR_REMEDIATE=0 make pr`
(`make -C "$HOME/.cursor-governance" pr WS="$PWD"`). Write `CTO-STATUS: pr-open <repo>#<n> <head>`, then
ready-to-merge when green.
