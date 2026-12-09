<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv, lane-spec, ceg-740-adopt]
owner: engine-team
status: active
/L9_META -->

# Lane spec — CEG-740-ADOPT

Brief-SHA256: f075528e2f1f8d573ef0a4ed561cabd6e39d43b0e624601f5c43cd9f7d9e8eb7

This PR supersedes CEG #740, which the CTO closed under CTO REMEDIATE [R-2] because ADR-0052 refuses new files on
an open PR. This branch starts at #740's final head `acb584063cf5683bfef555ec458082fafc772873` and keeps all of its
commits, with no rebase. Under [R-2] the write paths are the brief's three docs files plus this spec file. The
auditor's criterion `tests/unit/test_ceg740_adopt_currentness.py` is committed by the auditor, not by the builder.

The section below is copied verbatim from #740's `## Lane spec`. The Brief-SHA256 is the digest the CTO named in
CTO ASSIGN [S-2]; the adopting agent did not recompute it.

Lane CEG-740-ADOPT (campaign EIE-CEG-CONV), adopted by a coding agent of CTO-INTELLIGENCE2 (`session_013kCcgMyT55Dbib5ccxKP5R`). ADR-0052 refuses a new file on this open PR, so the spec rides here.

Brief-SHA256: f075528e2f1f8d573ef0a4ed561cabd6e39d43b0e624601f5c43cd9f7d9e8eb7 (the digest the CTO named in CTO ASSIGN [S-2]; not recomputed by the adopting agent)

<details><summary>Brief (as relayed)</summary>

```text
Brief-Kind: docs

# Lane CEG-740-ADOPT (campaign EIE-CEG-CONV)

WHY: CEG #740 (branch agent/cto-intelligence/eie-ceg-conv-d19-register, head af2c6cada5) holds the
EIE-CEG-CONV handoff, the D19 closure and the decision register. Its author, CTO-INTELLIGENCE, stood down,
and the master assigned the PR to this campaign. It was 9 commits behind main; the ruleset-required check
`Analyze (central Core)` never ran on its head (mergeable_state blocked); one `pr / body` run was cancelled.
Adopt it as this lane's single PR. No new PR.

WRITE PATHS (branch agent/cto-intelligence/eie-ceg-conv-d19-register only):
- docs/roadmap/end-session-briefs/session_01X2K62JGqniNwgt2jUDjiYs/D19-CLOSURE.md
- docs/roadmap/end-session-briefs/session_01X2K62JGqniNwgt2jUDjiYs/DECISION-REGISTER.md
- docs/roadmap/end-session-briefs/session_01X2K62JGqniNwgt2jUDjiYs/EIE-CEG-CONV-HANDOFF.md

NON-GOALS: no new file (ADR-0052); no rebase, no force-push; no CI or workflow edit.

ACCEPTANCE:
- Merge main into the branch with a merge commit (never a rebase); 0 commits behind main.
- `Analyze (central Core)` runs on the new head and passes; if it does not trigger, diagnose from the
  org-ci workflow triggers and report a CTO-BLOCKER naming the cause.
- Every check on the head green or skipped, apart from SonarCloud (l9-ci-core#472), including `pr / body`.
- Correct any statement in the three documents that main has since made false; list each correction here.

PUBLISH: scoped commits + merge commit; l4_local.py authorize-release; then (separate call)
PR_REMEDIATE=0 make pr; own the PR until green; report CTO-STATUS: ready-for-audit
Quantum-L9/Cognitive.Engine.Graphs#740 <head sha>. Never merge.

OPERATOR DECISIONS: ECC1 Claude coding-agent sessions, no PEC ("yes move compiler and intelligence lanes to
Claude coding lanes"; earlier "PEC is broken - do not use it for meta"). ECC2 D19 = A ("D19 = A. Close the
domain-neutral dogfooding experiment on its measured negative result. Preserve all reusable capabilities,
evidence, decisions and remaining obligations.").
```
</details>

