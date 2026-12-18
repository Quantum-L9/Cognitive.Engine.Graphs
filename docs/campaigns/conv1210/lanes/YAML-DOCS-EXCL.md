<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, yaml-docs-excl, evidence-record]
owner: engine-team
status: active
/L9_META -->

# Lane YAML-DOCS-EXCL — CEG yamllint ignores root docs/ (ADR-0021), merged first to break the cycle (campaign conv1210)

Brief-Kind: builder

## CONTEXT

YAML Validation (whole-repo yamllint) and its Quality Gate roll-up are red on CEG main b39168e9. The failures come
from yamllint `colons`/`commas` errors in:

- `docs/kge/qualification-selected/*.yaml`
- `docs/kge-audit/**/*.yaml`
- `docs/audits/2026-08-23-gap-fix-artifact-convergence/IMPLEMENTATION_FILETREE.yaml`

Those files arrived with direct pushes to main.

Every open CEG PR inherits this red check, including the Sonar coverage fix CEG#776. CEG#795 carries the fix, an
ADR-0021 `/docs/` ignore in `.yamllint.yml`, but #795 itself waits on #776's Sonar coverage, so the two block each
other.

Master ruling (12-18 13:33Z, D27): break the cycle with a YAML-only PR carrying exactly the ADR-0021 `/docs/` ignore
hunk in `.yamllint.yml`, nothing else. It merges first.

ADR-0021 is the org-wide amendment Quantum-L9/.github#427: CI omits the root docs/** folder.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs, one fresh branch off current origin/main, one PR.

- `.yamllint.yml`: add exactly the root `/docs/` ignore entry. Take it byte-for-byte from CEG#795's `.yamllint.yml`
  hunk (branch `agent/ceg-coder/ADR0021-DOCS-EXCL` @273f1ccc; read it with `gh api`), with an ADR-0021 /
  .github#427 comment.
- `docs/campaigns/conv1210/lanes/YAML-DOCS-EXCL.md`: the spec copy. It lives under docs/, which is itself excluded;
  if the lane-spec convention or the 50-file cap objects, say so in the PR body.

Non-goals and hard rules:

- No other file and no other yamllint rule change.
- Do not fix or touch any docs/kge YAML content.
- No pattern wider than root `/docs/`. The pattern must not match nested `docs/` dirs, `docsx/` or `.github/`.
- Do not touch #776, #779, #781, #783, #790, #795 or #796 (apart from the close above).
- The publish will overlap #795 on `.yamllint.yml` with an identical hunk. If the overlap gate blocks it, use
  `PR_OVERLAP=ignore` per CTO decision D27 and state that in the PR body.

## SPEC

- **Y1.** `yamllint -c .yamllint.yml .` exits 0 locally on the PR head, with no errors. Warnings are reported, not
  hidden.
- **Y2.** Negative witness: a YAML syntax error placed in a nested `x/docs/` path (or `.github/workflows/`) is still
  reported. Run it locally in a scratch copy and do not commit it; quote the output in the PR body.
- **Y3.** On the live head, YAML Validation, Quality Gate, Analyze (central Core), SonarCloud Code Analysis and every
  other check are green, and mergeable_state is clean.

## PUBLISH

1. Scoped commit.
2. `l4_local.py authorize-release`.
3. As a separate call, `PR_REMEDIATE=1 make pr`.

## EVIDENCE (builder)

- `.yamllint.yml` on this branch is byte-identical to CEG#795's at 273f1ccc (`diff` empty).
- Y1, yamllint 1.38.0 on b39168e9 plus this change: exit 0, 0 errors, 299 warnings (line-length and other
  warning-level rules, unchanged by this lane).
- Y2, scratch copy with the same `.yamllint.yml` and one malformed file in each of `docs/`, `x/docs/`, `docsx/` and
  `.github/workflows/`: exit 1. `x/docs/bad.yaml`, `docsx/bad.yaml` and `.github/workflows/bad.yml` each report
  `2:6 error syntax error: expected ',' or ']', but got ':' (syntax)`; root `docs/bad.yaml` is not reported.
