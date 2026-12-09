<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv, lane-spec, ceg-conv-handover]
owner: engine-team
status: active
/L9_META -->

# Lane spec — CEG-CONV-HANDOVER

Brief-SHA256: 511dc4931dd199d5c694fdbcdacf1485cfbbbce4f57179c71e8c988b680289ac

The digest is sha256 over the brief exactly as reproduced between the two
`BRIEF` markers below (from `# Lane CEG-CONV-HANDOVER` through its last line,
LF line endings, trailing newline). To verify:
`sed -n '/^<!-- BRIEF BEGIN -->$/,/^<!-- BRIEF END -->$/p' <this file> | sed '1d;$d' | sha256sum`.

<!-- BRIEF BEGIN -->
# Lane CEG-CONV-HANDOVER (campaign EIE-CEG-CONV)

CTO: session_013kCcgMyT55Dbib5ccxKP5R (CTO-INTELLIGENCE2). You are a coding agent in this CTO's pool. You have no CTO, coordination, integration or merge authority.

## WHY
The campaign brief requires a copy of the CTO handover in the first lane PR in each repository. CEG has no other ready code lane right now: the eight lanes from the 2026-12-08 handoff are merged (CEG #741, #743–#745, #747–#749), so this docs lane carries the handover into CEG. It also records the campaign's CEG state from GitHub at live heads, so the next CTO does not have to rebuild it.

## REPOSITORIES
- Write: Quantum-L9/Cognitive.Engine.Graphs. Attach it with add_repo (push), clone it, and register_repo_root.
- Read only: Quantum-L9/Enrichment.Inference.Engine, and any other Quantum-L9 repository you need (pre-authorized).
- Base: `main`.

## WRITE PATHS
- `docs/campaigns/EIE-CEG-CONV/CTO-HANDOVER.md`
- `docs/campaigns/EIE-CEG-CONV/lanes/CEG-CONV-HANDOVER.md`
- `docs/campaigns/EIE-CEG-CONV/CEG-STATE.md`

## NON-GOALS
 no code, test or CI change. Do not touch the files of open PRs #740 or #735.

## SPEC
Spec file: `docs/campaigns/EIE-CEG-CONV/lanes/CEG-CONV-HANDOVER.md`. Commit it in the PR, with a `Brief-SHA256:` line naming this brief's sha256.

Acceptance criteria:
- `docs/campaigns/EIE-CEG-CONV/CTO-HANDOVER.md` reproduces the HANDOVER TEXT block below byte for byte (after the indent is removed), under the repository's required doc header.
- `docs/campaigns/EIE-CEG-CONV/CEG-STATE.md` lists every EIE-CEG-CONV CEG PR, #741 through #749, with its merge sha and lane.
  - All values are read from GitHub REST at live heads, not copied from this brief.
  - It also lists every open CEG PR with its head sha and CI state.
- The repository's doc linters and `make test-fast` (or the repository's PR-fast equivalent) pass locally.
- Every check on the PR head is green except SonarCloud, which is the shared org blocker l9-ci-core#472. Diagnose and fix any other red check. Do not accept a known failure.

## PUBLISH
1. Make scoped commits (explicit pathspecs).
2. Run `python3 ops/autonomy/l4_local.py authorize-release`.
3. In a separate call, run `PR_REMEDIATE=0 make pr` (governance Makefile: `make -C "$HOME/.cursor-governance" pr WS="$PWD"`).
4. Subscribe to PR activity and own the PR until it is green.
5. Report `CTO-STATUS: ready-for-audit Quantum-L9/Cognitive.Engine.Graphs#<n> <head sha>`.
6. When the PR is green, idle. New work comes only by CTO ASSIGN.

Never merge.

## OPERATOR DECISIONS
OPERATOR DECISIONS (verbatim from decisions.json; binding on this lane; a superseded decision is omitted):
ECC1 [2026-12-09T01:37:47Z] Execution route for EIE-CEG-CONV lanes
  Answer: CLAUDE — Claude coding-agent sessions, no PEC
  Note: operator 2026-12-09 in master session: "yes move compiler and intelligence lanes to Claude coding lanes"; earlier: "PEC is broken - do not use it for meta"
ECC2 [2026-12-09T01:38:00Z] D19: domain-neutral dogfooding experiment
  Answer: A — Close on measured negative result; preserve capabilities, evidence, decisions, obligations
  Note: operator 2026-12-08: "D19 = A. Close the domain-neutral dogfooding experiment on its measured negative result. Preserve all reusable capabilities, evidence, decisions and remaining obligations."

Never use PEC, `pec`, `make campaign` or any Program Execution runner.

## HANDOVER TEXT
Write the indented block below to `docs/campaigns/EIE-CEG-CONV/CTO-HANDOVER.md` verbatim. Remove exactly 4 leading spaces from each line, then prepend the repository's required doc header (an L9_META block, if the repo's doc lint requires one).

    # CTO lane: Cognitive.Engine.Graphs + Enrichment.Inference.Engine, EIE-CEG-CONV, without PEC

    Campaign CONSTELLATION-CONT.
    - Master CTO: session_013kCcgNDr1KiTYts5cxJ3p8.
    - Repos: Quantum-L9/Cognitive.Engine.Graphs (CEG) and Quantum-L9/Enrichment.Inference.Engine (EIE).

    ## WHY
    The operator decided this on 2026-12-09, typed in the master session, verbatim: "yes move compiler and intelligence lanes to Claude coding lanes". Before that, the operator said, verbatim: "PEC is broken - do not use it for meta".

    You replace the /lcto-pec sub-CTO CTO-INTELLIGENCE (session_013kCcgL2YYqsPEcdptvGSSG), which is handing over and standing down. Run the EIE-CEG-CONV campaign as a regular CTO.
    - Your workers are Claude coding-agent sessions launched with `cto_mode.py launch-spec --role coding-agent`.
    - Never use PEC containers, `pec`, `make campaign` or any Program Execution runner.

    ## SPEC
    Lane spec path: carry this brief verbatim to `docs/campaigns/EIE-CEG-CONV/CTO-HANDOVER.md` in your first lane PR in each repo.

    1. Inherit CTO-INTELLIGENCE's lanes. The Master will relay its handover: lane specs, structured sources, any PEC output, and open PRs.
       - Already merged: CEG#742 (6b9896c0), CEG#748 (lifecycle accessor, 099ebead), CEG#749 (A20, 7f43cd0e).
       - EIE#573 is blocked. It closes when the V2 lane, which moves its test to tests/unit, opens a superseding PR. That PR then needs an audit.
       - Treat any PEC output as unverified input. Re-derive it and verify it in a Claude lane before you publish.
    2. Run one Claude coding-agent lane per ready lane, and one PR per lane.
       - Commit the lane spec in the PR.
       - Publish through `PR_REMEDIATE=0 make pr`.
       - Respect each repo's AGENTS.md and CLAUDE.md, and its ADRs.
       - Size your pool to the lanes that can run at once. The constellation runs at about 8 containers within the governed host ceiling. That is a utilization target, not permission to override resource protection.
    3. Every PR merges only after two things: an exact-head independent audit PASS, and green required CI.
       - SonarCloud is non-required. Its org quota exhaustion is the single shared blocker l9-ci-core#472. Never add a repo-specific workaround.
       - Launch your one auditor per the protocol. Until it is active, relay ready heads to the Master, who routes them to AUD-MASTER.
       - You merge only on a CTO DIRECTIVE that names the PR and its head.
    4. Report to the Master with CTO-STATUS / CTO-QUESTION / CTO-BLOCKER lines. Resolve lane-local decisions yourself.
       - Cross-repo or contract questions, for example State or Topology contracts, are CTO-QUESTIONs.
       - Never deploy, and never activate production features.

    Acceptance: every EIE-CEG-CONV lane is either published as an audited PR or parked with a named blocker, without a single PEC run.

    ## PUBLISH
    1. Workers make scoped commits.
    2. They run `python3 ops/autonomy/l4_local.py authorize-release`.
    3. In a separate call, they run `PR_REMEDIATE=0 make pr`.
    4. Report `CTO-STATUS: ready-for-audit <repo>#<n> <head sha>`.
<!-- BRIEF END -->
