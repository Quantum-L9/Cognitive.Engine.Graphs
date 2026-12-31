<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, ci, architecture-guards]
owner: engine-team
status: active
/L9_META -->

# CEG-MAIN-GUARDS: the architecture guards are green again

Brief-SHA256: 92da25e5d3d59a980ff82312c42a92637ad9e2291a6a69930508eb805e3f701d

Campaign L9-DOMAIN-OPERATIONALIZATION-01. The CTO supplied this digest with the brief.

## Objective

Two guard tests failed on `main` and no check was red. Repair both at their cause, and let a pull request run such guards.

## Acceptance criteria

1. Both guards are green, repaired at the cause, neither weakened nor skipped.
2. The guards in `tests/architecture` that need no service run on a pull request, with their number and seconds stated.
3. A new guard file that runs in no pull-request check cannot go unnoticed.
4. The catalog that needs no service ran once, and every other failure on `main` is listed with its cause.

This pull request carries criterion 1. The others follow in a second one, so that `main` is green first.

## The two failures

| Guard | Cause | Repair |
|---|---|---|
| `test_core_vocabulary_guard.py` | #958 named a product in a comment of `engine/gates/compiler.py` | the comment says what it means without the name |
| `test_withdrawn_reader_coverage.py` | #944 added a reader, `engine/utils/fact_status.py`, that wrote the check for a live edge by hand | it calls the shared `live_edge` |

The new reader treats withdrawn edges rightly. It reads them on purpose, to report `retired`, and skips them wherever it
asks whether an edge is still live. Three such places held a copy of the shared predicate. A copy would not follow a
change of the shared one, which is what the guard is for. No allowlist grew.

The statements it builds are byte-identical before and after, compared for a fact with and without a second edge and with
and without a filter (sha256 `0eac94d590b7b973fa7db32196b96a469446f272d9bbf0b0408883b0e11782e1`, 8,876 characters).

## Why no check was red

Both guards carry the marker `unit` and stand in a folder that `make test-fast` lists. The required check runs no test on a
pull request in this repository: its log says "TEST-NIGHTLY: no test phase on pull_request; the nightly full suite runs
it". The operator decided that on 2026-12-21, and Core applies it (`docs/test-phase-nightly.md` in l9-ci-core). So the
marker is not the cause, and a failing test reaches `main` until the nightly names it.

## Evidence

`tests/architecture`: 130 tests pass in 17 to 21 seconds; 3 of them failed on `ac9100f1`. `tests/unit/test_fact_status.py`
passes unchanged.
