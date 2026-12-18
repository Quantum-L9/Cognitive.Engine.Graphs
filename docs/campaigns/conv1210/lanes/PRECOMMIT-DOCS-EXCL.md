<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, precommit-docs-excl, evidence-record]
owner: engine-team
status: active
/L9_META -->

# Lane PRECOMMIT-DOCS-EXCL — CEG pre-commit whitespace hooks skip root docs/ (ADR-0021), main green (campaign conv1210)

Brief-Kind: builder

## CONTEXT

CEG main is red on two checks, at the merge of #798 (363a9790) and already at base b39168e9:

- "Pre-commit Hooks" (job 155333606667).
- "CI Gate" (job 155333948000), which only rolls up precommit: `precommit: failure`.

The cause: `.pre-commit-config.yaml` lines 228-231 set `end-of-file-fixer` and `trailing-whitespace` to
`exclude: \.(diff|patch)$` only. Both hooks modify 14 files under `docs/kge-audit/**`, including
`Pasted_content_100*.txt`, `code-correctness-audit/findings.json`, `deep-audit/evidence/*.txt` and
`qualification-readiness/**/receipts/*.json`. These are digest-pinned audit evidence that must stay byte-for-byte; the
yamllint comment in #798 says so too.

ADR-0021 (Quantum-L9/.github#427) says CI omits root docs/** org-wide. #798 applied that to C-18, ruff, biome and
yamllint. The same file already excludes `docs/` for another hook, at line 54.

The 12-18 nightly (l9-ci-core run 50352717232) PASSED for CEG; this lane is about main's own CI.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs, one fresh branch off current origin/main (363a9790 or later), one PR.

- `.pre-commit-config.yaml`: for `end-of-file-fixer` and `trailing-whitespace` only, extend each exclude to also skip
  root `docs/`, e.g. `exclude: ^docs/|\.(diff|patch)$`. Add an ADR-0021 comment.
- `docs/campaigns/conv1210/lanes/PRECOMMIT-DOCS-EXCL.md`: the spec copy.

Hard rules:

- Do not touch any docs/kge* content. The evidence must stay byte-identical.
- No other hook change, no global `exclude:`, no `SKIP=` and no disabling of a hook.
- The pattern must not match nested `docs/` dirs, `docsx/` or `.github/`.
- If, after this fix, another hook fails on main for some other reason, write a CTO-QUESTION naming it. Do not widen
  this lane.

## SPEC

- **P1.** Locally on the PR head, `pre-commit run --all-files` modifies no tracked file and exits 0. If a hook needs a
  network or service that is unavailable, report that hook by name, and run
  `pre-commit run end-of-file-fixer --all-files` and `pre-commit run trailing-whitespace --all-files`, both exiting 0.
- **P2.** Negative witness, local and not committed: a file with trailing whitespace at a non-docs path (e.g.
  `engine/x.txt`) and at a nested `x/docs/y.txt` is still fixed by the hook. Quote the output in the PR body.
- **P3.** `git diff origin/main...HEAD --stat` shows exactly those 2 paths.
- **P4.** On the live head, every check is green, including Pre-commit Hooks, CI Gate, Analyze (central Core) and
  SonarCloud Code Analysis, and mergeable_state is clean.

## PUBLISH

1. Scoped commit.
2. `l4_local.py authorize-release`.
3. As a separate call, `PR_REMEDIATE=1 make pr`.

## EVIDENCE (builder)

- Line-neutral by design. The first head (903d8645) added a 5-line comment above `end-of-file-fixer`, and that
  shifted `check-added-large-files` from `.pre-commit-config.yaml:236-237` to `:242-243`.
  `tests/unit/test_ci_dedup_ceg.py::test_the_finding_lists_every_hook_that_reads_only_the_staging_area` pins those lines
  against the CI-DEDUP-CEG Finding table, so it failed in Core's `make test-fast`. Analyze failed with it, and the
  SonarQube Cloud job then had no coverage to import. The ADR-0021 note now lives in the existing two comment lines
  and as inline comments on the two `exclude:` lines, so the file stays 238 lines and no hook moves. The five tests that
  read `.pre-commit-config.yaml` (`test_supply_chain_hardening`, `test_ci_dedup_ceg`,
  `test_precommit_ci_change_range`, `test_check_core_toolchain`, `test_domain_pack_shape`) exit 0 locally.

- P1, pre-commit 4.7.0 on 363a9790 plus this change: `pre-commit run end-of-file-fixer --all-files` and
  `pre-commit run trailing-whitespace --all-files` both `Passed`, exit 0, no tracked file modified.
  `pre-commit run --all-files` modified no tracked file. It exited 1 on exactly three hooks, which the CI pre-commit
  job skips (`.github/workflows/ci.yml`
  `SKIP: gitleaks,pytest-unit,ruff,ruff-format,mypy,l9-contract-scan,l9-contract-files-exist,l9-meta-check`). Each
  failed for a local-environment reason:
  - `gitleaks`: the local gitleaks binary rejects the hook's `protect` subcommand ("cannot change to 'protect'");
    0 bytes were scanned and no leak was reported;
  - `mypy`: the hook is `language: system` and the container's unpinned mypy 2.3.1 reports
    `chassis/node_app.py:152: error: Returning Any ... [no-any-return]`; CI's pinned mypy runs in `make check`;
  - `pytest-unit`: there is no project venv in the worktree (`ModuleNotFoundError: No module named 'pytest_asyncio'`).
- P2, a scratch git repo with this config and `trailing   \nno-eol` in `docs/a.txt`, `engine/x.txt`, `x/docs/y.txt`,
  `docsx/z.txt` and `.github/w.txt`: both hooks report `Fixing .github/w.txt`, `Fixing docsx/z.txt`,
  `Fixing engine/x.txt` and `Fixing x/docs/y.txt`, and exit 1 ("files were modified"). Root `docs/a.txt` is left
  byte-identical.
