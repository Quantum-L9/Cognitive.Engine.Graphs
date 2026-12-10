<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, conv1210, ceg-rel-test, release]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-REL-TEST — make the CEG 2.5.0 release-runner test phase pass (campaign conv1210)

Brief-Kind: builder

## CONTEXT

Convergence Day 2026-12-10, operator mandate: ARCHITECTURE FROZEN, no new features; correct demonstrated
defects at their existing owner with the minimum change, naming the acceptance blocker removed.
The CEG v2.5.0 release is blocked. Evidence: Quantum-L9/l9-repo-template run 48480391456 ("Release
schedule"), job 148926536227 "Release Quantum-L9/Cognitive.Engine.Graphs" failed in step
"Build (make-v1 phases, then two clean rounds)": `l9-release: refused: make-v1 phases failed (2)` and
`make: *** [Repo.mk:120: repo-test] Error 1` at CEG commit c01fd5573ac584024d5e62437c9bcf6d69fe7eea.
The runner (`python3 -m tools.l9_release ... build --phases run`, from Quantum-L9/l9-ci-core
release-runner) runs `make setup validate check test` in one invocation inside a scratch tree; the
pytest output itself was truncated from the job log, so the failing tests are not yet known.
Prior work to recover first (do not redo): CEG #753/#754 (version 2.5.0), #755 (release enrollment,
DRY_RUN passed then), #756 (keep tests out of the sdist — merged 00:26 UTC, BEFORE the failing run;
check whether it caused the failure, e.g. tests depending on files now excluded or the scratch tree
layout), and the archived EIE x CEG handoff (CEG #750/#751 docs, Cursor-Governance
docs/campaigns/handoffs/). CEG main checks are green in its own CI, so the difference is the release
runner's environment (scratch tree, `.l9/runtime/packet-envelope-sdk` clone, one-invocation make).

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs only (the minimum files the root cause requires, plus the lane
spec). Read: Quantum-L9/l9-ci-core (tools/l9_release, release-runner), Quantum-L9/l9-repo-template.
If the root cause is in l9-ci-core or l9-repo-template, do NOT edit them: report CTO-QUESTION with the
exact defect and evidence. Non-goals: no version bump, no feature, no test skip/xfail/weakening
(rules 95), no tag or release by hand. Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/CEG-REL-TEST.md` (copy this brief's CONTEXT, SCOPE and SPEC into it as the first commit)
- R1: reproduce the release runner's phases locally against CEG main (l9-ci-core `tools.l9_release build --phases run` with DRY_RUN, or the exact `make setup validate check test` sequence in a clean scratch copy) and record the failing test ids and their output in the PR body.
- R2: the root cause is classified per rules/95 (product / test / fixture / environment / flake) with evidence, and the fix is made at its authoritative owner with the minimum change.
- R3: after the fix, the same reproduction passes all four phases and builds l9_engine 2.5.0 (wheel + sdist) reproducibly across two rounds; digests are in the PR body.
- R4: CEG's own required CI is green at the PR head; targeted tests pass; full suite reported as NOT RUN (gate) with the scoped run and CI result.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then `PR_REMEDIATE=0 make pr` (governance
Makefile: `make -C "$HOME/.cursor-governance" pr WS="$PWD"`). Write `CTO-STATUS: pr-open <repo>#<n> <head>`.
Re-triggering the release (l9-repo-template release schedule) is NOT yours: report when the fix is merged-ready.
