<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, ci, codeql, deep-plan]
owner: engine-team
status: active
/L9_META -->

# CEG-DEEP-CHECKOUT

Brief-SHA256: bab331b97d78067b04a6c5f528a508165b3330decf56b8640deb5b696ed882b0

## Objective

Close CodeQL alerts 1453 to 1456 in `.github/workflows/deep-plan.yml` at their cause. They are new
since the night of 2026-12-31 (#642) and make Core's nightly scan fail for this repository.

## Acceptance criteria

1. No job in `deep-plan.yml` checks out a ref taken from an input. The proof of the admitted SHA stays
   in both heavy jobs.
2. A test fails if a job of this workflow checks out an input ref again, and fails on main at
   `b0bec8a56b896ac65c568dd442af7f5ae64e4756`.
3. The pull request's CodeQL result shows no alert of the two rules in this file, or this spec says why
   the next nightly is the proof.
4. Each alert is explained: the step and why it was reported.

## Cause

Job `deep` checked out `ref: ${{ inputs.expected_sha }}`. CodeQL takes an `actions/checkout` whose `ref`
is a value with `sha` in its name for a checkout of a pull request's head. `workflow_dispatch` counts as
an event that others can trigger and that can write the default branch's cache.

The input was never needed. `admit` refuses a run whose `github.sha` differs from `expected_sha`, so the
default checkout is the same commit. The next step still compares `HEAD` with `expected_sha`.

## The four alerts

All four belong to job `deep`. The alerts cannot be read with this session's access, so their numbers
are not matched to single steps. The steps come from reading the sources of the two CodeQL queries
against this file: they select exactly these four, one and three as reported. CodeQL itself was not run
here.

| Rule | Step | Why it was reported |
|---|---|---|
| `actions/untrusted-checkout/medium` | `Checkout expected SHA` | the checkout itself, in a job without secrets or write access |
| `actions/cache-poisoning/poisonable-step` | `Install dependencies` | runs a script of the checkout: `bash tools/deps/install_locked.sh` |
| `actions/cache-poisoning/poisonable-step` | `Run the one deep plan` | runs the checkout's `make test-deep` |
| `actions/cache-poisoning/poisonable-step` | `Record deferred Codecov` | runs nothing of the checkout; CodeQL reads the text `make test-deep` between backticks in an `echo` as a command |

Job `measure` runs the same kinds of steps and was not reported, because its checkout has no `ref`.

## Why they appeared with #928

Both rules leave out a job that uses a secret other than the workflow token. Until #928, `deep` read such
a secret for its second checkout, so the rules did not apply to it. #928 removed that step, and the rules
then saw the input ref, which was there before. The pull request check passed because it judges only
changed lines, and #928 changed none of the four steps. The secret's removal was right; it stays removed.

## Evidence

- `test_no_job_checks_out_a_chosen_revision` and the `deep` case of
  `test_a_heavy_job_proves_the_admitted_sha_before_any_heavy_step`, in
  `tests/unit/test_deep_plan_measure_job.py`, fail with main's workflow file and pass with this change.
- The first test covers every job: no `actions/checkout` with a `ref` or a `repository`, from an input or
  not, and no script that fetches or switches to another revision.

## What proves the alerts closed

Core's CodeQL job on a pull request analyses workflows when one changes, but judges and reports only the
changed lines. The checkout step is on changed lines, so that run covers the `untrusted-checkout` rule.
The other three steps are on unchanged lines. For them the next nightly scan of main is the proof: it
must show no open alert of either rule in this file.

## Not in this lane

No waiver, no dismissed alert, no CodeQL configuration, and no dispatch of the deep plan. No version
changes: the merge starts no release and no deployment.
