<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, sonar-pr-cov, evidence-record]
owner: engine-team
status: active
/L9_META -->

# Lane SONAR-PR-COV — CEG pull-request Sonar scans carry real unit-test coverage (campaign conv1210)

Brief-Kind: builder

## CONTEXT

The "SonarCloud Code Analysis" check fails on every CEG pull request that changes Python outside tests/, with
"0.0% Coverage on New Code". It is red on main b39168e9, #793, #778, and on CEG#795 (the nightly C-18 fix),
where it is the only red check.

Cause: `.github/workflows/sonar.yml` (header lines 12-29). The `sonar` pull_request job "runs no tests" and
sends Sonar no coverage. Only the main-branch `sonar-coverage` job imports the deep plan's coverage.xml.

Master ruling (B), 2026-12-18 12:03Z:

- one fresh CEG PR touching only sonar.yml, plus the coverage config it needs;
- the PR job runs the EXISTING unit suite with pytest-cov and passes coverage.xml to the scan;
- no thresholds lowered, no Sonar exclusions added, no quality-gate change.

The later dedupe, where Core's Analyze job exports `make test` coverage, is route (A). It belongs to the CI
CTO and is NOT this lane.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs, one fresh branch off current origin/main, one PR.

- `.github/workflows/sonar.yml`, the `sonar` (pull_request) job only. Add steps that:
  1. set up the repo's pinned Python and toolchain the way its existing CI does (read
     `.github/workflows/*.yml` and the Makefile first; reuse the repo's own install target or lockfile);
  2. run the existing unit suite with pytest-cov, writing coverage.xml;
  3. pass it to the scan (e.g. `sonar.python.coverage.reportPaths`).
- Coverage config only if strictly needed, e.g. a `[tool.coverage]` source/relative-files setting so the
  paths in coverage.xml resolve in Sonar.
- Update the sonar.yml header comment so it describes the new PR behaviour accurately.

Non-goals and hard rules:

- Do not touch `sonar-coverage` / the main path, deep-plan.yml, l9-ci-core, or any Sonar exclusion,
  threshold, new-code definition or quality gate.
- No test skips or markers to make the run pass. A unit test that fails in this job is a finding: report
  it, do not hide it.
- Pin every action by full commit SHA, as the file already does.
- Keep the existing token fail-closed step and the fork/Dependabot skip.
- Context7 (or official docs GET): SonarSource/sonarqube-scan-action and the Sonar Python coverage
  parameters; pytest-cov.
- Use a fresh worktree via agent_worktree_start.sh. Do not touch CEG#779, #781, #783, #790 or #795.
- Rule 93: no Docker, compose, helm or kustomize files.

## SPEC

- **S1.** On the new PR, the "SonarQube Cloud" job runs the unit suite with coverage and uploads it. Its
  log shows the coverage report path being imported.
- **S2.** On the PR's live head, "SonarCloud Code Analysis" reports a non-zero, real coverage figure and
  passes. Quote the Sonar summary line in your report.
- **S3.** Every other check on the live head is green, and mergeable_state is clean.
- **S4.** actionlint or yamllint is clean on sonar.yml.

## PUBLISH

1. Scoped commits.
2. `l4_local.py authorize-release`.
3. As a separate call, `PR_REMEDIATE=1 make pr`.

## IMPLEMENTATION DECISIONS (builder, lane-local)

- **Install:** `actions/setup-python` (Python 3.12, the SHA deep-plan.yml and ci.yml pin) and
  `bash tools/deps/install_locked.sh full`, the profile deep-plan.yml uses for its pytest run, so the unit
  suite imports exactly what uv.lock records plus Core's pytest pins.
- **Selection:** `pytest tests/ -m unit`, the same selection as `make test` / `repo-test` (Repo.mk), with
  `--cov=engine` matching `[tool.coverage.run] source`. No `-k`, no deselection, no skip markers; the
  configured `[tool.coverage.report] fail_under = 70` still applies.
- **Fail closed:** a step refuses a missing or empty `coverage-reports/coverage.xml`, mirroring the main job.
- **No coverage config change:** coverage.py's XML carries the absolute `engine` source root, and the
  scanner (a node action, not a container) runs on the same runner path, so the paths resolve without
  `relative_files`. Local run on b39168e9: unit suite passed, `TOTAL 20216 1384 93%`.
- **Timeout:** the job's `timeout-minutes` rises from 20 to 30 to hold the locked install and the unit run.
- **sonar-project.properties:** only its coverage comment changed, which otherwise stated that only the
  main run passes a report.
