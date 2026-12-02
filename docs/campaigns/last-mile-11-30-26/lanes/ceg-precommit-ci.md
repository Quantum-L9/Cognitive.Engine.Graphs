<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, ci]
owner: engine-team
status: active
/L9_META -->

# Lane spec: CEG-PRECOMMIT-CI

Lane builder: gate-c1. Repository: Quantum-L9/Cognitive.Engine.Graphs. Base: `origin/main` @ `1e2df883` (#644 merged).

## CTO SPEC (verbatim; relayed from the l9-ci-core CTO via the master; supersedes the earlier "read #644's spec")

> Source: CEG main docs/ci/CI-DEDUP-CEG.md, section "Finding: CI pre-commit hooks that check nothing" (lines 106-183), verified against job 143057618794.
> Four hooks pass vacuously in CI:
> - block-fastapi-in-engine (.pre-commit-config.yaml:73-82). CI owner exists: compliance.yml FastAPI grep.
> - check-cypher-interpolation (:87-99). Covered by cypher-lint.
> - terminology-guard (:190-205). CI owner exists: terminology-guard.yml.
> - check-added-large-files (:228-229, no --enforce-all). NO CI owner.
> - gitleaks protect --staged would also be vacuous, but it is SKIPped. Note it in the spec; don't change it unless the doc says to.
>
> The lane:
> 1. On PRs, ci.yml runs pre-commit with --from-ref <base> --to-ref <head>.
> 2. The staged-reading hooks take file names (pass_filenames: true plus files: filters) instead of `git diff --cached`.
> 3. check-added-large-files gets --enforce-all, or is declared local-only. Pick one and justify it from the doc. My lean is --enforce-all, since it has no other CI owner.
> 4. A test forbids `git diff --cached` / `--staged` in hook entries.
>
> Paths: ONLY .pre-commit-config.yaml and .github/workflows/ci.yml, plus the test and the spec. Any other path means STOP and ask.
> Proof (required in the PR): a PR-shaped run where EACH of the four FAILS on a planted violation and passes without it. Run it locally with `pre-commit run --from-ref --to-ref` over a scratch commit range, and record the commands and results. Do not commit the planted violations.
> Do not weaken any hook's rule.

The original CTO ASSIGN (2026-12-02) also required that each hook fails in CI on a deliberately bad changed file and passes on a clean PR (no vacuous pass), and that a needed change to a shared contract or l9-ci-core stops the lane. Neither change was needed.

## Implementation

**1. ci.yml (Pre-commit job only).**
- "Run Pre-commit Hooks" passes `extra_args`: on `pull_request`, `--from-ref <pull_request.base.sha> --to-ref <pull_request.head.sha>`; otherwise `--all-files`. pre-commit diffs the range from its merge base (`base...head`), so each hook gets the PR's own changed files. The checkout keeps `fetch-depth: 0`, so both commits are present.
- A new step, "Require ripgrep for check-cypher-interpolation", installs ripgrep if it is missing and fails if `rg` is still absent. The hook exits 0 without `rg` (its local behaviour, kept), and the Ubuntu runner image ships no ripgrep, so the hook checks nothing in CI without this step.

**2. The three staged-reading hooks take file names.** Each has `pass_filenames: true` and a `files:` filter equal to the `grep` it replaces. Its script reads `"$@"`, and the entry ends in `--`, which is bash's `$0`, so pre-commit's appended file names all reach `"$@"`.

| Hook | Was | Now (`files:`) | Rule, unchanged |
|---|---|---|---|
| `block-fastapi-in-engine` | `git diff --cached --name-only \| grep "^engine/.*\.py$"` | `^engine/.*\.py$` | `grep -l "from fastapi import\|import fastapi"`, minus `engine/handlers.py` |
| `check-cypher-interpolation` | `git diff --cached --name-only \| grep "\.py$"` | `\.py$` | with `rg`: `rg -l 'f".*MATCH.*\(.*:\{'`, then files lacking `sanitize_label`, minus paths containing `test`; exits 0 without `rg` (unchanged) |
| `terminology-guard` | `git diff --cached --name-only \| grep "\.py$" \| grep -E "^(engine\|tests)/"` | `^(engine\|tests)/.*\.py$` | `grep -l -P` for `\bprint\(`, `\bOptional\[`, `\bList\[`, `\bDict\[`, minus `__pycache__` |

Locally, pre-commit hands each hook the staged files on commit, which are the files the old `git diff --cached` listed.

**3. `check-added-large-files` gets `--enforce-all`** (`args: [--maxkb=1000, --enforce-all]`).
- The doc's Finding: the hook keeps only `git diff --staged --name-only --diff-filter=A`, which is empty in CI under both `--all-files` and `--from-ref`. It has no other CI owner.
- With `--enforce-all` it checks every file it is given: on a PR, the changed files; on push, every file.
- No tracked file exceeds 1000 KB, so the push run is unaffected; all four hooks pass on `--all-files` over the whole tree.
- Locally it now also checks modified, not only added, files. That is stricter, not weaker.
- "Local-only" was rejected: it would leave the rule with no CI owner at all.

**4. `tests/unit/test_precommit_ci_change_range.py`** forbids `--cached` and `--staged` in every hook's entry and args. The one exemption is `gitleaks`: its `protect --staged` would also read nothing in CI, but the job SKIPs it and the `security` job scans the commit range. Not changed, per the doc. The test also:
- runs each hook's entry exactly as pre-commit spawns it (entry, args, file names) on planted and clean files written at test time; the planted violations are assembled from fragments, so the test file holds no forbidden string;
- pins each hook's scope (`files:`), the `handlers.py` and `test`-path allowances, all four terminology terms, `--enforce-all`, the PR `--from-ref/--to-ref` expression, the ripgrep step's order, and `fetch-depth: 0`.

Against main's config and ci.yml, 15 of its 21 tests fail. With this change all 21 pass. Where `rg` is absent on the test host, the cypher hook's execution tests skip with that reason; CI's job never runs without `rg`.

## Effect on the other hooks

On pull requests, every pass-filenames hook now gets only the PR's changed files instead of every file:
- `check-yaml`, `end-of-file-fixer`, `trailing-whitespace`, and the deprecated-import hooks;
- `check-added-large-files`.

That is item 1 of the spec. `always_run` and `pass_filenames: false` hooks still check the whole tree: `cypher-lint`, `packet-envelope-prohibited`. Push and `workflow_dispatch` keep `--all-files`.

## Proof: a PR-shaped run per hook (local, scratch commit ranges)

A scratch git repository is built from this branch's tracked tree, with a base commit, then one commit that adds a file. Each command runs pre-commit on that range. None of the planted files is in this PR.

| Command | Range adds | Result |
|---|---|---|
| `pre-commit run block-fastapi-in-engine --from-ref 9272b306a18e --to-ref 1cabb8e7400f` | `engine/zz_api.py` with a FastAPI import | **Failed**: "ERROR: FastAPI imports found in engine/ (only handlers.py allowed)" |
| `pre-commit run block-fastapi-in-engine --from-ref 9272b306a18e --to-ref 923b9343989f` | `engine/zz_api.py`, clean | Passed |
| `pre-commit run check-cypher-interpolation --from-ref 0e442280747f --to-ref 2c59b8c7d64d` | `engine/zz_cypher.py` with `f"MATCH (n:{label}) ..."` and no `sanitize_label` | **Failed**: "ERROR: Cypher label interpolation without sanitize_label()" |
| `pre-commit run check-cypher-interpolation --from-ref f993e8b6c91e --to-ref a9b3a78ead30` | `engine/zz_cypher.py`, clean | Passed |
| `pre-commit run terminology-guard --from-ref f993e8b6c91e --to-ref 10f21adc30b1` | `engine/zz_terms.py` with an `Optional[` hint | **Failed**: "❌ Found forbidden term: \bOptional\[" |
| `pre-commit run terminology-guard --from-ref 8ff910bdf9af --to-ref 776f2679090d` | `engine/zz_terms.py`, clean | Passed |
| `pre-commit run check-added-large-files --from-ref HEAD~1 --to-ref HEAD` | `zz_big.bin`, 1,100,000 bytes | **Failed**: "zz_big.bin (1075 KB) exceeds 1000 KB." |
| `pre-commit run check-added-large-files --from-ref HEAD~1 --to-ref HEAD` | `zz_small.txt` | Passed |

The CI-shaped run used `SKIP=gitleaks,pytest-unit,ruff,ruff-format,mypy,l9-contract-scan,l9-contract-files-exist,l9-meta-check pre-commit run --show-diff-on-failure --color=never --from-ref f6fa9c908413 --to-ref e47dbd761247`. That is the job's own `SKIP` list, over one range adding all four violations. It exited 1:
- Failed: `Block FastAPI imports in engine/`, `Check Cypher label interpolation`, `Check Terminology Consistency`, `check for added large files`.
- Passed: every other hook that ran.
- Skipped: exactly the `SKIP` list.

Before this change, on a plain checkout running `--all-files`, the first three hooks and `check-added-large-files` all reported Passed on such a PR (job 143057618794; reproduced locally).

## Scope

Changed:
- `.pre-commit-config.yaml`: the four hooks only;
- `.github/workflows/ci.yml`: the `precommit` job only;
- `tests/unit/test_precommit_ci_change_range.py`;
- this spec.

Not touched: gitleaks' hook, any other hook, job or workflow, l9-ci-core, any shared contract.
