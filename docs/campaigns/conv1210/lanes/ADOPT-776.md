<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, adopt-776, sonar-coverage]
owner: engine-team
status: active
/L9_META -->

# Lane ADOPT-776: adopt CEG#776 (route A', Sonar imports Analyze's coverage) and fix it to green (campaign conv1210)

Brief-Kind: builder

## CONTEXT
Every CEG PR that changes Python outside tests/ fails the "SonarCloud Code Analysis" check with "0.0% Coverage on New Code", because PR Sonar scans carry no coverage.

Route (B), a pytest run inside the Sonar job (CEG#796), was refused. Core's required check rejects it: `l9-ci-core@f8bfee1 tools/pr_expense_guard.py` tags it SONAR_PYTEST. Core's contract `docs/campaigns/cg-drain-12-16/lanes/CORE-COV.md` says Sonar reuses Analyze's `make test` coverage and never runs a second pytest.

CEG#776 implements the allowed route (A'):
- Title: `ci(sonar): import Analyze's make test coverage into the PR scan (CORE-COV, Fix A')`.
- Branch `claude/ceg-sonar-core-coverage` @43aec68b, last updated 2026-12-17T19:14Z, mergeable_state=behind.
- It changes only `.github/workflows/sonar.yml`.
- Red: Analyze (central Core), YAML Validation, Quality Gate, SonarQube Cloud, and `pr / body` (cancelled).

Its origin is UNKNOWN. The master assigned it to this CTO's pool (D27). The CI CTO is the design authority for the Core side.

YAML Validation and Quality Gate are red at base, because of docs/kge YAML. Lane YAML-DOCS-EXCL is fixing that and merges first, so do NOT fix YAML here; merge main once it lands.

## SCOPE
Write: Quantum-L9/Cognitive.Engine.Graphs, ON THE EXISTING #776 BRANCH ONLY (`claude/ceg-sonar-core-coverage`).
- `.github/workflows/sonar.yml`, plus `docs/campaigns/conv1210/lanes/ADOPT-776.md` (this brief, as the spec).

Hard rules:
- Before your first push, re-check the #776 head. If it differs from 43aec68b (someone else is live), STOP and write CTO-BLOCKER with the new head.
- Never force-push, rebase or close #776. Merge origin/main into it.
- No pytest in any Sonar job, and no renaming a job to dodge the expense guard.
- No change to Sonar exclusions, thresholds, the new-code definition or the quality gate.
- If #776 needs anything Core does not export yet (artifact name, retention, a run-sonar input), write a CTO-QUESTION naming exactly what is missing. Do not work around it in CEG. Read l9-ci-core read-only to verify what is exported (artifact `l9-core-coverage-<run_id>-<attempt>-<matrix_id>`, `run-sonar`, or a workflow_run after Analyze).
- Do not touch #779, #781, #783, #790, #795 or #796.
- Use a fresh worktree or clone for this lane.

## SPEC
- **C1.** Merge main into #776 (after YAML-DOCS-EXCL lands, if it has). Diagnose each red check at its root cause and record the cause in the PR. Fix Analyze, SonarQube Cloud and `pr / body`.
- **C2.** The PR Sonar scan imports Analyze's coverage.xml: the log shows the Cobertura sensor parsing the report, and no pytest runs in the Sonar job.
- **C3.** On the live head, every check is green, SonarCloud Code Analysis passes, and mergeable_state is clean.
- **C4.** actionlint and yamllint are clean on sonar.yml.

## CTO ANSWER (2026-12-18): Core's export is the contract
- Source: l9-ci-core `.github/workflows/org-ci.yml` step `coverage_upload`, inside the required analyze job.
- Artifact: `l9-core-coverage-${run_id}-${run_attempt}-${matrix_id}`, from `runner.temp/l9-analyze-coverage/`, Cobertura, 14-day retention, `if-no-files-found: ignore`.
- Consumer: `.github/actions/run-sonar` inputs `coverage-artifact` (default matrix id `org-semgrep`) and `coverage-run-id`.
- Shipped in Core #670 (705ce837), activated by #672 (93a61865).

#776 must prove: (1) CEG runs at a Core pin containing 705ce837 or later; (2) CEG's `make test` runs under pytest-cov and the artifact exists on a real run; (3) #776 passes the exact artifact name (with matrix id) and the run id.

## DIAGNOSIS (recorded at head 43aec68b, 2026-12-18)

| Check | Root cause | Owner |
|---|---|---|
| Analyze (central Core) | Phase `validate` (`make validate` -> `Repo.mk:96 repo-validate`): C-18 L9_META, `Noheader: 89`. All 89 files are under `docs/kge-audit/`, added to main by the KGE docs commits. Main (b39168e) fails `Validate (make validate)` the same way. | ADR-0021 root `docs/**` exclusion (#795) or the C-18 header PRs (#779, #783), all outside this lane. |
| SonarQube Cloud | Step `Wait for this head's Analyze run` failed closed because Analyze concluded `failure`; the scan step was skipped. This is the designed fail-closed path, not a sonar.yml defect. | Clears when Analyze is green. |
| YAML Validation, Quality Gate | Red at base on docs/kge YAML. | YAML-DOCS-EXCL (#797). |
| `pr / body` (cancelled) | Two `Governance` pull_request runs for the same head (50135633438 at 19:14:21Z, 50135641055 at 19:14:23Z). Workflow concurrency cancelled the older one; the newer `pr / body` passed. No defect; a new head reruns it. | None. |

## PROOFS (CTO ANSWER items)
1. **Core pin.** `Analyze (central Core)` is the org-required workflow `.github/workflows/org-ci.yml` at l9-ci-core `refs/heads/main` (CEG ruleset `rules/branches/main`, type `workflows`). l9-ci-core main is at f8bfee1, and 705ce837 and 93a61865 are its ancestors. The upload is at `org-ci.yml:2883-2889` (`id: coverage_upload`, `name: l9-core-coverage-${{ github.run_id }}-${{ github.run_attempt }}-${{ steps.runtime.outputs.matrix-id }}`). sonar.yml pins `run-sonar@705ce8371a7e47af6ed5fed0a583149bd161ed68`, whose `action.yml` declares `coverage-artifact` (L25) and `coverage-run-id` (L35).
2. **Artifact exists.** Organization CI (Core) run 50286422267 (pull_request, #795, conclusion success) uploaded `l9-core-coverage-50286422267-1-org-semgrep`: one file `coverage-2531-f67142fcb5ff.xml`, 758,420 bytes, coverage.py 7.17.2 Cobertura, lines-valid 20216, line-rate 0.9315. Run 50164963317 uploaded `l9-core-coverage-50164963317-1-org-semgrep` too.
3. **Inputs.** The wait step emits `artifact=l9-core-coverage-<run_id>-<run_attempt>-${MATRIX_ID}` (`MATRIX_ID: org-semgrep`) and `run-id`, both from this head's newest Organization CI (Core) run. sonar.yml passes them as `coverage-artifact` and `coverage-run-id`. Checked locally: the step's jq filter, run against #795's head 273f1ccc, selects run 50286422267 attempt 1. That gives `l9-core-coverage-50286422267-1-org-semgrep`, the artifact named in proof 2.

## LINT (C4)
`yamllint -c .yamllint.yml .github/workflows/sonar.yml` and `actionlint .github/workflows/sonar.yml` both exit 0 with no warnings. The four long lines this PR added, and the one long line in `sonar-coverage`, are reflowed with no change in behavior.

## Why republished (master ruling Z, D34)
- A PR against a non-default base runs no required checks. Ruleset 21895545 targets `~DEFAULT_BRANCH`, and `ci-quality` and the other quality workflows run only for `main`/`develop`. So #776, retargeted onto #795's branch, could not prove itself green.
- The ADR-0052 footprint gate (§6.2.10) refused to fold `.github/workflows/sonar.yml` into #795, because the file was outside #795's original scope (`scope_expansion`).
- Under master ruling Z, the work is republished as one fresh PR against `main` (lane ADR0021-SONAR-FOLD). Its original scope is all 7 files: the ADR-0021 root `docs/**` exclusion (`.yamllint.yml`, `biome.json`, `pyproject.toml`, `tools/l9_meta_injector.py`, `tests/unit/test_l9_meta_injector.py`), this spec, and `.github/workflows/sonar.yml`. It supersedes #795, #776 and #797, which close after it merges.
