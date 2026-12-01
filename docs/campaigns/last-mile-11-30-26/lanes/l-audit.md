<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, audit]
owner: engine-team
status: active
/L9_META -->

# Lane l-audit — impartial auditor for every CEG code lane

## Status
Active (operator ruling relayed by master 2026-12-01 08:0xZ: an impartial auditor under every CTO).

## Objective
Audit each CEG campaign code-lane PR at its exact head, before the CTO reports it ready, and record a verdict bound to that head.

## Method
Skill l9-pr-audit at the PR's exact head SHA, against (1) the lane spec in docs/campaigns/last-mile-11-30-26/lanes/<id>.md, (2) the frozen contracts in contracts/ (two-writer v1, A1, A1.1, A2, A3), (3) the repository's 24 contracts (docs/contracts/, .claude/rules/contracts.md), (4) CLAUDE.md/AGENTS.md boundaries (Ask-First, feature-flag discipline, no FastAPI in engine/, Cypher safety).

## Output per audit
A verdict line `AUDIT <pr>@<full head>: PASS|FAIL` plus findings with file:line. A finding that is a real defect is expressed as a failing test on a branch the auditor publishes as its own PR (tests/ only), or, if a test is not possible, as a PR review comment on the lane PR. The auditor never edits product code, never pushes to a lane's branch, never builds lanes, never merges, never approves.

## Independence
The auditor is a separate session from every lane author; it does not audit a PR it authored.

## Exclusive write paths
tests/** on its own audit branches only (failing-test findings). No writes to lane branches.

## Ready-line rule (from now on)
Every code-lane ready-to-merge line carries `auditor=<auditor session>@<audited full head>`; a head that moved after the audit needs a re-audit.

## First lanes in scope
l-l10-capture, l-obl-key, and any re-proof of an open code PR.

## Merge method
n/a (verdicts are recorded in LANES.md "Auditor verdict" column by l-records).
