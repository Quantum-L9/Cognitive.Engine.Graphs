<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, tests, ci]
owner: engine-team
status: active
/L9_META -->

# CEG-MARKER-DOCS

Brief-SHA256: c39169dbe8d6fa94ff2d15e9bcf9b598950629dbd7ca719626f32828ae5d3d3c

## Objective

The guard in `tests/conftest.py` refuses a run when a collected test carries none of `unit`,
`integration` and `performance`. It also judged test files outside `tests/`, so a run that was given
a suite file and one of the audit witnesses under `docs/` ended with pytest exit code 4 before any
test ran. Judge the suite only: `tests/`, the tree that `make test` runs.

## Acceptance criteria

1. A run that is given a test file under `tests/` and a witness under `docs/` together collects and
   starts. A real pytest run proves it.
2. An unmarked test under `tests/` still stops the run, also when `docs/` files are collected with it.
3. CEG's own runs collect the same tests as before.
4. The witnesses under `docs/` are not changed, and no version changes: the merge starts no release
   and no deployment.

## Behaviour

| Run | Before | After |
|---|---|---|
| suite file and `docs/` witnesses, `-m unit` | exit code 4 | the suite file runs, every witness is deselected |
| suite file and `docs/` witnesses, no `-m` | exit code 4 | both run (see below) |
| unmarked test under `tests/`, with or without `docs/` files | exit code 4 | exit code 4; the message names the test under `tests/` only |
| unmarked test linked into `tests/` from elsewhere (file or directory) | exit code 4 | exit code 4 |
| `docs/` witnesses alone | collected; this conftest is not loaded | the same |

The witnesses carry no classifying marker, so `-m unit` deselects them. A run that must execute them
names them without that filter.

Such a run is not green today. Without a filter the 83 witnesses give 67 passed, 4 xfailed and 12
failed, because they describe the engine as it was at the audit: nine are strict expected failures
that now pass, and three meet a refusal or a changed state shape in the repaired code. This change
neither causes nor repairs that. A pull-request run that collects `docs/` therefore needs `-m unit`,
or must leave the witnesses out.

## Evidence

Measured at `9233c00bf4f60c785df221d02d4499ddbdb4901b` and with this change.

- The guard's test file with the five witness files under `-m unit`: exit code 4 before; 11 passed,
  83 deselected after.
- CEG's own collection (`testpaths = tests`) holds 551 files, before and after: 10684 tests before,
  10690 after. With `-m unit`: 412 files, 9850 before, 9856 after. The six added tests are the ones
  in `tests/unit/test_test_classification_guard.py`; every other file's count is unchanged, and no
  file under `docs/` is collected.
- With the previous guard, four of the eleven tests in that file fail, the two mixed runs among them.
  With a guard that judges nothing, five fail, every run with an unmarked suite test among them.
- Audit finding F-933-1: the first version of this change resolved a path before it compared, so an
  unmarked test linked into `tests/` was no longer judged and `-m unit` skipped it silently. A path
  now belongs to the suite when it lies under `tests/` as collected or once resolved. The auditor's
  test `test_an_unmarked_suite_test_that_is_a_symlink_still_stops_the_run` fails without that repair
  and passes with it.

## Limit

The guard no longer judges a test file outside `tests/`. CEG's own runs collect none.
