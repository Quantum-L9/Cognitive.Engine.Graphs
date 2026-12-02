<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [ci]
tags: [ci, dedup, workflows]
owner: platform
status: active
/L9_META -->

# CI-DEDUP-CEG: no check runs twice for one pull-request head

Campaign: ci-core-analyze-01. Lane assigned by the CTO on 2026-12-02 under the
master's ruling CI-DEDUP-WRITER = A, with master-approved scope. The owner's
rule is that no test or analysis runs twice for one pull-request head. This
spec is committed in the same PR as the change.

## Required checks and overlap

These rules were read live on 2026-12-02 from
`repos/Quantum-L9/Cognitive.Engine.Graphs/rules/branches/main`:

- a `workflows` rule requiring `.github/workflows/org-ci.yml` from Core;
- `required_status_checks: [Analyze (central Core)]`.

None of the jobs changed here is a required context. Every job keeps its name.

**Open PRs touching `.github/workflows`: none.** The only open PR is #643
(CEG-DEEP-FIX). Its files are a lane doc,
`tests/fixtures/match_response_contract.py` and
`tests/integration/test_sync_version_guard.py`, so it does not overlap.

## Proving pair

Every job id below is from the same head, PR #639 at
`ac897bc840a177cfc53e07b7cd0008cbf5783031`:

- Core's org-ci run;
- CEG's local workflow runs: run 46763280795 (CI Pipeline) and
  run 46763281188 (Supply Chain Security).

Core's `Analyze (central Core)` job is
[143057184993](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/actions/runs/46763280795/job/143057184993).
It runs `make setup`, `make validate`, `make check` and `make test-fast`, and
logs "repository verification: PASS".

## Removal table: pull requests into the default branch only

| Local job (workflow) | What it runs | Core job that runs it | Core output | Local output | Core job | Local job | Local time |
|---|---|---|---|---|---|---|---|
| Lint and Type Check (`l9-lint-test.yml`) | `ruff check .`, `ruff format --check .`, `mypy engine/` | Analyze (central Core), `make check`: `ruff check .`, `ruff format --check .`, `mypy engine/ chassis/ scripts/` (a superset) | "All checks passed!", "834 files already formatted", "Success: no issues found in 164 source files" | "834 files already formatted", "Success: no issues found in 146 source files" | 143057184993 | 143057184026 | 17 s |
| Validate Action References (`contracts.yml`) | `tools/check_action_refs.py` | `make validate` | "action-ref check passed" | same line | 143057184993 | 143057185391 | 5 s |
| Verify Contract Files Exist (`contracts.yml`) | `tools/verify_contracts.py` | `make validate` | "L9 contract files: all 27 present and wired." | same line | 143057184993 | 143057185386 | 12 s |
| Scan for Contract Violations (`contracts.yml`) | `tools/contract_scanner.py` | `make validate` | "L9 contract scan: no violations." | same line | 143057184993 | 143057185004 | 14 s |
| Verify L9_META Headers (`contracts.yml`) | `tools/l9_meta_injector.py` (default mode = `check`) | `make validate`: `tools/l9_meta_injector.py check` | "Eligible: 1045 … >>> PASS" | same lines | 143057184993 | 143057185530 | 10 s |
| Biome (format + lint), SDK-owned (`l9-lint-test-node.yml`) | the SDK Biome scan, advisory (`enforce-biome: false`) | Core org-ci `Biome` | pass | pass | 143057185858 | 143057189014 | 4 s |
| OpenSSF Scorecard (`ci.yml`) | `ossf/scorecard-action` and a SARIF upload | `supply-chain.yml` OpenSSF Scorecard: the same action and pin, and it uploads its SARIF | success | success | 143057188837 | 143057185903 | 20 s |
| Analyze Python Code (`codeql.yml`) | CodeQL default suite, Python | Core org-ci `CodeQL`: security-extended, a superset, which blocks | success | success | 143057185000 | 143057183751 | 107 s |

Times are each check run's start-to-completion on #639.

### How each removal is done

- **The first seven rows.** Each job carries one job-level condition:

  ```yaml
  if: github.event_name != 'pull_request' || github.event.pull_request.base.ref != github.event.repository.default_branch
  ```

  The job is therefore skipped **only on a pull request into the default
  branch**. It still runs:
  - on `push` and `workflow_dispatch`;
  - on a pull request into any other base: a stacked lane base, or `develop`
    for `ci.yml`.

  Core does not run on a pull request into another base, so each check still
  runs once there. A skipped job still reports under its name.
- **Why job-level, not step-level** (lane-local choice). Each of these jobs is
  a duplicate in full, so skipping the job saves the runner start too.
  Constellation.Gate's `lint-type-test` was step-level because it keeps a
  unique networked step; no job here does.
- **`ci-gate`** fails only on `validate`, `sdk-channel` or `precommit`. A
  skipped `scorecard` does not fail it.
- **CodeQL.** `codeql.yml` loses its `pull_request` trigger. Push to `main` and
  the weekly schedule keep it. This is the same treatment as CG and EIE.

## Conditional checks: all three kept

The master's rule is that a hook is not a CI gate unless a CI job runs it on the
same head. The test is ci.yml's `Pre-commit Hooks` job
[143057618794](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/actions/runs/46763280795/job/143057618794)
on #639. Its `SKIP` list is
`gitleaks,pytest-unit,ruff,ruff-format,mypy,l9-contract-scan,l9-contract-files-exist,l9-meta-check`.

| Local check | Hook | Hook in SKIP? | Pre-commit log | Does the hook check what the local job checks? | Verdict |
|---|---|---|---|---|---|
| compliance.yml "Check for FastAPI imports in engine/" | `block-fastapi-in-engine` | no | "Block FastAPI imports in engine/ … Passed" | **No.** The entry is `git diff --cached --name-only \| …`. `pre-commit run --all-files` on a plain checkout stages nothing, so the hook reads no file and passes. | **Keep** (a CEG architecture invariant; on any doubt, keep) |
| ci-quality.yml "YAML Validation" | `check-yaml` | no | "check yaml … Passed" | **No.** `check-yaml` is a parse check that excludes `\.github/.*\.yml`, the docs PlasticOS files, telemetry and others. YAML Validation is `yamllint -c .yamllint.yml .`, with lint rules and every workflow file. `quality-gate` also requires `yaml-validate` to succeed. | **Keep** |
| terminology-guard.yml | `terminology-guard` | no | "Check Terminology Consistency … Passed" | **No.** The hook reads `git diff --cached`, so it checks nothing in CI. The workflow diffs base and head and checks eight terms; the hook checks four. ci.yml runs only on pull requests into `main` or `develop`, and terminology-guard runs on every base. | **Keep** |

`tests/unit/test_ci_dedup_ceg.py` pins the reason: both diff-based hooks read
`git diff --cached`, and `check-yaml` excludes `.github/*.yml`.

## Kept as is

Nothing here changes:
- Semgrep (ci-quality), Sonar, the docker build, Gate_SDK Channel (the
  networked lock check), audit, governance, docs-sync and pr-review.
- Code Quality.
- The repository's gitleaks: 12 repository rules that Core does not copy.
- The pip-audit and uv-lock steps (out of scope).
- `compliance.yml` "Banned engine files and design-pack DomainSpec
  validation". This step also runs in Core `make validate`
  (`tools/check_compliance_layout.py`), but it is not in this lane's approved
  removal list. It was reported to the CTO and not changed.

## PR-time gates before / after

A pull request into `main`, one head:

| Gate | Before | After |
|---|---|---|
| Analyze (central Core): validate, check, test-fast | runs (required) | runs (required) |
| Core CodeQL (security-extended) | runs | runs |
| Core Biome | runs | runs |
| L9 Lint and Test / Lint and Type Check | runs | skipped |
| Contract Enforcement / 4 jobs | runs | skipped |
| L9 Lint and Test (Node) / Biome (SDK-owned) | runs | skipped |
| CI Pipeline / OpenSSF Scorecard | runs | skipped |
| Supply Chain Security / OpenSSF Scorecard (+ SARIF) | runs | runs |
| CodeQL Analysis / Analyze Python Code | runs | not triggered |
| Architecture Compliance Check (FastAPI grep) | runs | runs |
| ci-quality YAML Validation | runs | runs |
| Terminology Guard | runs | runs |
| CI Pipeline: Validate Structure, Gate_SDK Channel, Pre-commit, Security, SBOM, CI Gate | runs | runs |
| Semgrep, Sonar, docker build, audit, governance, docs-sync, pr-review, gitleaks | runs | runs |

A pull request into a stacked base, or a push to `main`: every row runs as
before, except CodeQL Analysis, which never ran on a stacked-base pull request
(its trigger was `pull_request: branches: [main]`).

Auditor sign-off: _pending delta audit_.

## Expected saving

Measured on #639: 17 + 41 + 4 + 20 + 107 = **189 s of runner time per head**,
within the CTO's 106–213 s estimate. Billed minutes per job, rounded up, give
1 + 4 + 1 + 1 + 2 = **9 billed minutes saved per head**.

The CEG baseline is 18 runner-minutes per head with 5 pushes per PR. The saving
is therefore about 17 % per head, or about 16 runner-minutes per PR.

## Blast radius and rollback

- **Blast radius:** jobs on pull requests into `main` only. Push, schedule,
  dispatch and stacked-base runs are unchanged. No required check changes.
- **Rollback:** revert this PR.
