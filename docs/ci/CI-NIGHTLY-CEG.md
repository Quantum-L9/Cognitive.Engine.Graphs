<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [ci]
tags: [ci, nightly, deep-plan, lane-spec]
owner: platform
status: active
/L9_META -->

# CI-NIGHTLY-CEG — lane spec

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under
operator decision D3 ("It should have a nightly deep ci like
Quantum-L9/Enrichment.Inference.Engine"). **Repository:**
`Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start.

## What exists today (read live 2026-12-03)

- `.github/workflows/deep-plan.yml` runs the full catalog (`make test-deep`, Neo4j +
  Postgres) only on a `workflow_dispatch` from the Core scheduler (`ceg-deep/v1`,
  mode `apply`, one per UTC day slot, about 07:30 UTC). Its 2026-12-02 apply at
  `1f849d23` failed 9 tests (fixed by #643); the post-merge re-dispatch was
  refused as a duplicate apply for the same slot. Nothing in the repository
  notices a missed, refused or failed deep slot.
- `ci.yml` has no `schedule` trigger. EIE's `ci.yml` (reference, read-only) runs
  on `schedule: '23 2 * * *'`: the PR-fast catalog on `main`, `Lint and Type
  Check`, `Semgrep Policy Check`, plus deep admission for Core-scheduled dispatches.
- `ci.yml` is touched by open PR #645 (campaign ci-core-analyze-01). This lane
  does not edit it.

## Objective

Give CEG a nightly on `main` equivalent to EIE's scheduled run, in a new
workflow, and make a missed or failed deep slot a red, visible nightly result.

## Write paths

- `.github/workflows/nightly.yml` (new)
- `docs/ci/CI-NIGHTLY-CEG.md` (this spec, committed byte-for-byte)
- `tests/unit/test_ci_nightly_ceg.py` (new; static contract tests of the workflow)

Read-only: `ci.yml`, `deep-plan.yml`, `Makefile` (Core-generated), `Repo.mk`,
every other workflow, `engine/**`, `chassis/**`, and every other repository.
A change needed outside these paths is a CTO-QUESTION.

## Acceptance

- N1: `nightly.yml` triggers on `schedule` (one cron, after the Core deep window, e.g. 09:xx UTC with a non-zero minute) and `workflow_dispatch`, never on `pull_request` or `push`, so no check runs twice for one PR head (CI-DEDUP rule).
- N2: on `main` it runs the same make-v2 phases Core runs (`make setup`, `make validate`, `make check`, `make test`) at the default-branch tip, plus the Semgrep policy scan the way EIE's `Semgrep Policy Check` installs it (Core toolchain installer, pinned ref), each as a named job.
- N3: a `Deep slot` job reads, with `actions: read` only, the `Deep plan` runs for the current UTC day slot and fails with a named reason when there is no `apply` run, when the admitted apply did not conclude `success`, or when its `expected_sha` is not an ancestor of the nightly's checked-out `main`; it never dispatches `deep-plan.yml` itself (the Core scheduler owns dispatch; a second apply is refused as a duplicate).
- N4: a duplicate-apply refusal is reported as such, not as a test failure: the job distinguishes refused admission from a failed deep plan in its summary.
- N5: least privilege: top-level `permissions: contents: read`; any wider permission is job-scoped and justified in a comment; every action pinned to a 40-hex SHA as in the existing workflows; L9_META header present.
- N6: `tests/unit/test_ci_nightly_ceg.py` (marked `unit`) parses `nightly.yml` and fails when N1, N3 (no dispatch call, `actions: read` only) or N5 is violated.
- N7: `make validate` and `make check` pass at the lane head; the new workflow is exercised once by `workflow_dispatch` on the PR branch only if the repository permits it, otherwise that run is reported NOT RUN with the reason.

## Scope stops

No edit to `ci.yml` or `deep-plan.yml`, no new required status check, no
repository rules or secrets changes. Never skip or weaken a test.
