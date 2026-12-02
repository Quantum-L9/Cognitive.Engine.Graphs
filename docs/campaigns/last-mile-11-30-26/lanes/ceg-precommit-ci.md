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

Lane builder: gate-c1. Assigned by: CTO ASSIGN, 2026-12-02. Repository: Quantum-L9/Cognitive.Engine.Graphs. Base: `origin/main` @ `1e2df883` (#644 merged).

## Assignment (as given)

Four hooks in CEG's CI "Pre-commit" job pass vacuously, because they read `git diff --cached`, which is empty in CI. Make them run against the PR's changed files (the base...head diff in CI), with local behaviour unchanged.
- Source: the hook table in CEG #644's spec, `docs/ci/CI-DEDUP-CEG.md` § "Finding: CI pre-commit hooks that check nothing" (lines 106-181).
- Proof required: each hook must FAIL in CI on a deliberately bad changed file (an offline test of the file-selection logic is fine), and must still pass on a clean PR. No vacuous pass. Do not weaken any hook's rule.
- Scope: one PR in CEG, with this spec committed unchanged (SPEC-IN-PR). No workflow change outside the Pre-commit job.
- If the fix needs a change to a shared contract or l9-ci-core, STOP and tell the CTO.

## The four hooks (`.pre-commit-config.yaml` on `1e2df883`)

| Hook | Definition | What it reads |
|---|---|---|
| `block-fastapi-in-engine` | `.pre-commit-config.yaml:73-82`, read at `:76` | `git diff --cached --name-only`, `pass_filenames: false` |
| `check-cypher-interpolation` | `.pre-commit-config.yaml:87-99`, read at `:90` | `git diff --cached --name-only`; exits 0 on an empty list, and exits 0 when `rg` is not installed; `pass_filenames: false` |
| `terminology-guard` | `.pre-commit-config.yaml:190-205`, read at `:196` | `git diff --cached --name-only`, `pass_filenames: false` |
| `check-added-large-files` | `.pre-commit-config.yaml:228-229` (`--maxkb=1000`) | the file names it is given, intersected with `git diff --staged --name-only --diff-filter=A` (pre-commit-hooks v4.5.0) |

The CI job is ci.yml `precommit` ("Pre-commit Hooks", `.github/workflows/ci.yml:232-287`). It runs `pre-commit run --all-files` (pre-commit/action v3.0.1) on a plain checkout, so the index equals `HEAD` and all four hooks read nothing.

## Design

The fix is in CI only. No hook entry changes, so local behaviour is byte-identical.

A new step in the `precommit` job, before "Run Pre-commit Hooks", stages the change range in the index with `git reset --soft <base>`. The working tree and index stay at the checked-out tree; only `HEAD` moves to the base. `git diff --cached` (and `--staged --diff-filter=A`) then lists exactly the range's changes. All four hooks read that list unchanged: a hook's rule is applied to the PR's changed files, as it is to a contributor's staged files locally.

Base by event:
- `pull_request`: the first parent of the checked-out test merge commit, i.e. what the PR adds to its base. When the checkout is not a merge commit, the merge-base of `HEAD` and `github.event.pull_request.base.sha`.
- `push`: `github.event.before`, when it is a commit in the clone.
- Otherwise (`workflow_dispatch`, or a push whose `before` is all zeros or absent), there is no change range. The four hooks are added to `SKIP`, so they report `Skipped`, never a vacuous `Passed`. The step prints a `::warning` naming them.

A pull request or push whose base cannot be resolved fails the step (fail closed).

The step also installs `ripgrep` when it is missing (the Ubuntu 24.04 runner image ships none) and fails if `rg` is still absent. Otherwise `check-cypher-interpolation` would exit 0 on every staged diff.

Rejected alternative (#644 Finding, items 2 and 3): rewriting the three bash hooks as `pass_filenames: true`, and giving `check-added-large-files` `--enforce-all`. Both change local behaviour, and `--enforce-all` also checks modified files, not only added ones. The assignment requires local behaviour unchanged.

## Proof

`tests/unit/test_precommit_ci_change_range.py` reads the staging step's `run:` script from ci.yml and the four hook entries from `.pre-commit-config.yaml`, and executes them, unmodified, in a temporary git repository:
- For each of `block-fastapi-in-engine`, `check-cypher-interpolation` and `terminology-guard`, a PR that adds a deliberately bad file:
  - the hook exits 0 on the plain checkout (the vacuous pass, reproduced);
  - it exits non-zero after the CI staging step;
  - a clean PR exits 0 after the staging step.
- `check-added-large-files`: after the staging step, its added-file selection (`git diff --staged --name-only --diff-filter=A`) lists the PR's added file; on the plain checkout it is empty. The hook's arguments stay `--maxkb=1000`.
- Both the merge-commit (`pull_request`) and the `push` base are exercised. An unresolvable pull-request base fails the step. Without a range, the four hooks are skipped, not passed.
- The job installs or verifies `rg` before the hooks run. Every hook keeps its entry and arguments byte for byte, and the job keeps `--all-files`.

The `check-cypher-interpolation` execution test needs `rg` on the test host: where `rg` is absent it is skipped, with that reason. The CI job never runs without `rg`; the step fails instead.

## Scope

Write paths:
- `.github/workflows/ci.yml`: the `precommit` job only;
- `tests/unit/test_precommit_ci_change_range.py`;
- this spec.

Not touched: `.pre-commit-config.yaml`, any other job or workflow, l9-ci-core, any shared contract.
