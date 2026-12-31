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
  - on `push`, and on `workflow_dispatch` where the workflow declares it
    (`l9-lint-test.yml`, `l9-lint-test-node.yml`, `ci.yml`; `contracts.yml`
    declares only `push` and `pull_request`);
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

## Finding: CI pre-commit hooks that check nothing

This section was added at the CTO's directive (master ruling) on #644.

ci.yml's `Pre-commit Hooks` job
[143057618794](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/actions/runs/46763280795/job/143057618794)
(#639, head `ac897bc8`) runs
`pre-commit run --show-diff-on-failure --color=always --all-files` (log line
865) on a plain checkout. Nothing is staged there. A hook that takes its file
list from the staging area therefore reads no file and reports `Passed`. Its
green tick gives false assurance: it is not a CI gate for what it claims to
check.

### Hooks that read only the staging area

This table and the next record the state in job 143057618794, with the line numbers of that head. The state now, after CEG-PRECOMMIT-CI (#645), is in "Fixed state" below.

| Hook | `.pre-commit-config.yaml` | What it reads | Result in job 143057618794 | Checks anything in CI? |
|---|---|---|---|---|
| `block-fastapi-in-engine` | `.pre-commit-config.yaml:73-82` (read at `:76`) | `git diff --cached --name-only`, `pass_filenames: false` | log line 884 "Block FastAPI imports in engine/ … Passed" | **No** |
| `check-cypher-interpolation` | `.pre-commit-config.yaml:87-99` (read at `:90`) | `git diff --cached --name-only`; it exits 0 on an empty list (`[ -z "$files" ] && exit 0`); `pass_filenames: false` | log line 885 "Check Cypher label interpolation … Passed" | **No** |
| `terminology-guard` | `.pre-commit-config.yaml:190-205` (read at `:196`) | `git diff --cached --name-only`, `pass_filenames: false` | log line 893 "Check Terminology Consistency … Passed" | **No** |
| `check-added-large-files` | `.pre-commit-config.yaml:228-229` (`args: [--maxkb=1000]`) | the file names it is given, **intersected with** `git diff --staged --name-only --diff-filter=A` unless `--enforce-all` is set (pre-commit-hooks v4.5.0, `check_added_large_files.py:45-46`, `util.py:11-13`) | log line 897 "check for added large files … Passed" | **No** (`--enforce-all` is not set) |
| `gitleaks` | `.pre-commit-config.yaml:38-39` | `gitleaks protect --staged` | log line 881 "Detect hardcoded secrets … Skipped" (`SKIP`) | Not run. It would check nothing in CI if it were. The `security` job's gitleaks scans the commit range instead. |

### Every other hook in the job

| Hook | `.pre-commit-config.yaml` | What it reads | Result in job 143057618794 | Checks anything in CI? |
|---|---|---|---|---|
| `ruff`, `ruff-format` | `:21-31` | file names passed (`types_or: [python, pyi]`) | lines 879-880 Skipped (`SKIP`) | Not run here. Core `make check` and l9-lint-test own it. |
| `mypy` | `:44-51` | file names passed | line 882 Skipped (`SKIP`) | Not run here. Core `make check` owns it. |
| `pytest-unit` | `:62-68` | file names passed | line 883 Skipped (`SKIP`) | Not run here. Core `make test-fast` owns it. |
| `cypher-lint` | `:100-105` | `tools/cypher_lint.py` with no arguments: `scan_tree(Path.cwd())`, the whole tree | line 886 Passed | **Yes** |
| `l9-contract-scan` | `:110-115` | file names passed | line 887 Skipped (`SKIP`) | Not run here. Core `make validate` and contracts.yml own it. |
| `l9-contract-files-exist` | `:116-121` | `tools/verify_contracts.py`: the contract registry and files | line 888 Skipped (`SKIP`) | Not run here. Owned as above. |
| `l9-meta-check` | `:129-136` | `git ls-files` (every tracked file, plus untracked files that are not ignored) | line 889 Skipped (`SKIP`) | Not run here. Owned as above. |
| `l9-audit-harness` | `:141-147` | `stages: [pre-push]` | not listed: `pre-commit run` runs the pre-commit stage | Not run here. `audit.yml` runs the harness. |
| `fix-deprecated-imports`, `check-deprecated-imports` | `:156-168` | file names passed (`types: [python]`) | lines 890-891 Passed | **Yes** |
| `packet-envelope-prohibited` | `:180-185` | `tools/packet_envelope_gate.py`: the full repository against the ledger, `always_run` | line 892 Passed | **Yes** |
| `check-yaml` | `:211-223` | file names passed, minus its `exclude` list (which includes `\.github/.*\.yml`) | line 894 Passed | **Yes**, on the files it does not exclude |
| `end-of-file-fixer`, `trailing-whitespace` | `:224-227` | file names passed | lines 895-896 Passed | **Yes** |

So 4 hooks that run in CI check nothing there:
- `block-fastapi-in-engine`
- `check-cypher-interpolation`
- `terminology-guard`
- `check-added-large-files`

A fifth, `gitleaks`, would check nothing if it were not skipped. Two of the
four have a real CI owner, which this PR keeps:
- `compliance.yml`'s FastAPI grep;
- `terminology-guard.yml`.

The other two have none:
- **`check-cypher-interpolation`.** C-009 in CI is `cypher-lint` (whole tree,
  and Core `make check`), so the risk is covered, though not by this hook.
- **`check-added-large-files`.** It has no CI owner at all.

### Fixed state (CEG-PRECOMMIT-CI, #645)

The lane below was built in #645 (spec: `docs/campaigns/last-mile-11-30-26/lanes/ceg-precommit-ci.md`).

On a pull request, ci.yml's `Pre-commit Hooks` step now runs pre-commit with `--from-ref <base.sha> --to-ref <head.sha>` (`.github/workflows/ci.yml:278`), so every hook gets the pull request's changed files as its file names. Push and `workflow_dispatch` keep `--all-files`. The step before it requires ripgrep (`.github/workflows/ci.yml:258`).

| Hook | `.pre-commit-config.yaml` now | What it reads now | Checks anything in CI? |
|---|---|---|---|
| `block-fastapi-in-engine` | `.pre-commit-config.yaml:77-86` (reads `"$@"` at `:80`) | the file names pre-commit passes (`pass_filenames: true`, `files: ^engine/.*\.py$`); same rule | **Yes**: the PR's changed `engine/*.py` files |
| `check-cypher-interpolation` | `.pre-commit-config.yaml:91-103` (reads `"$@"` at `:95`) | the file names pre-commit passes (`pass_filenames: true`, `files: \.py$`); same rule, and it still exits 0 without `rg`, which the job now installs | **Yes**: the PR's changed `.py` files |
| `terminology-guard` | `.pre-commit-config.yaml:194-209` (reads `"$@"` at `:198`) | the file names pre-commit passes (`pass_filenames: true`, `files: ^(engine\|tests)/.*\.py$`); same four terms | **Yes**: the PR's changed `engine/` and `tests/` Python files |
| `check-added-large-files` | `.pre-commit-config.yaml:237-238` (`args: [--maxkb=1000, --enforce-all]`) | every file name it is given (`--enforce-all`), no longer only `git diff --staged --diff-filter=A` | **Yes**: the PR's changed files over 1000 KB |
| `gitleaks` | `.pre-commit-config.yaml:38-39` | `gitleaks protect --staged`, unchanged | Not run (`SKIP`), as before. The `security` job's gitleaks scans the commit range. |

`tests/unit/test_precommit_ci_change_range.py` forbids `--cached` and `--staged` in every hook but `gitleaks`. It also runs each of the three hooks on a planted violation and on a clean file.

### Follow-up lane CEG-PRECOMMIT-CI (built in #645; proposal as written)

Make the CI pre-commit job check what it reports:
1. **Run against the PR's changed files.** On pull requests, run
   `pre-commit run --from-ref "$BASE_SHA" --to-ref "$HEAD_SHA"` instead of
   `--all-files`, so each hook gets the changed files as its file names.
   `--all-files` stays on push.
2. **Stop reading the staging area.** `--from-ref` does not fix a hook that
   ignores its file names. With `pass_filenames: false`, the
   `git diff --cached` hooks still read an empty index in CI. The lane must
   make each of them take its file names (`pass_filenames: true`, with a
   `files:` or `types:` filter in place of the `grep`), so the same hook works
   locally and in CI.
3. **Give `check-added-large-files` the `--enforce-all` argument**, or accept
   that it is local-only and say so. In CI, `added_files()` is empty under
   both `--all-files` and `--from-ref`.
4. **Pin it with a test.** No hook entry may read `git diff --cached` or
   `--staged`, and the job must not report a hook as passed that read nothing.

The lane touches `.pre-commit-config.yaml` and `ci.yml` only, and may surface
real findings that are hidden today. It needs a CTO ASSIGN.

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

## DEEP-GUARD (CEG): test files no pull request runs (2026-12-02)

Master ruling DEEP-GUARD, CEG part: name every test file that no pull request
runs, classify it by running it with no services, move the PR-safe tests onto
the pull-request path, and give every service-bound file its owner. The EIE
part is Enrichment.Inference.Engine #500. The rule and its residual are in
Quantum-L9/l9-ci-core #419, `docs/campaigns/ci-core-analyze-01/lanes/DEEP-GUARD.md`.

### What no pull request runs (main `1e2df883`)

The pull-request path is Core `make test-fast`, which runs
`pytest $(PR_FAST_TESTS) -m unit` (`Repo.mk` `repo-test-fast`).

| | Files | Tests |
|---|---|---|
| Collected under `pytest.ini` `testpaths = tests` | 366 | 7168 |
| Selected by `-m unit` over `PR_FAST_TESTS` | 290 | 6714 |
| **Files with no test selected** | **76** | 449 |

- 74 of the 76 are in `tests/integration`. Every one is integration-marked, so
  `-m unit` deselects it.
- 2 are in `tests/performance`, which is not on the `PR_FAST_TESTS` list.
- One more file runs only in part: `tests/integration/test_sync_handler.py`
  (1 of its 6 tests is `unit`; the other 5 need Neo4j).

The list was regenerated from two `--collect-only` runs: the whole of `tests`,
and `PR_FAST_TESTS -m unit`.

### Classification: each file run alone, no services

Each file ran alone with no Neo4j, PostgreSQL or Odoo mapper reachable
(`DOCKER_HOST` pointed at nothing, `NEO4J_TEST_URI` unset,
`CEG_REQUIRE_INTEGRATION` unset):

| Class | Files | Owner job and the service it needs |
|---|---|---|
| **PR-safe** | 3 tests in `test_null_semantics.py` (`TestNullSemanticsUnit`) | moved onto the pull-request path (below) |
| Neo4j Enterprise (testcontainer, or `NEO4J_TEST_URI`) | 72 `tests/integration` files, listed below, and the 5 remaining tests of `test_sync_handler.py` | `deep-plan.yml` `make test-deep` (`CEG_REQUIRE_INTEGRATION=1`) |
| Neo4j Enterprise, performance | `tests/performance/test_query_latency.py`, `test_sync_throughput.py` | `deep-plan.yml` `make test-deep` |
| PostgreSQL (`PACKET_STORE_TEST_DSN`) | `test_packet_store_pg.py` (15 tests skip without it) | `deep-plan.yml` `make test-deep` |
| None since 2026-12-31: it records the driver | `test_plasticos_buyer_identity.py` | `deep-plan.yml` `make test-deep` |

**2026-12-31 (CEG-PUBLIC-TESTS).** No test reads another repository's checkout any more:
`test_match_odoo_response.py` needs only Neo4j, and `test_plasticos_buyer_identity.py` needs no
service. The results below are the earlier run.

**Results with no services.** 435 tests errored at the Neo4j fixture
(`DockerException`), 15 skipped (PostgreSQL), 1 failed NOT_RUN (Odoo mapper),
and 3 passed. Every non-pass names its missing service. None is a code failure.

**The Neo4j files** (tests per file): `test_a2_confidence_stale` (12),
`test_admin_handler` (3), `test_boot_init_schema` (7),
`test_causal_attribution_time_order` (1), `test_causal_serializer_depth` (1),
`test_causal_serializer_identity` (5), `test_causal_temporal_decay` (1),
`test_causal_write_attribution_closure` (8), `test_clamp_nan` (2),
`test_community_membership` (1), `test_counterfactual_closure` (12),
`test_dimension_knownness_real_graph` (2), `test_dimension_weight_roundtrip` (2),
`test_enrich_gate` (1), `test_extension_capture` (11),
`test_feedback_convergence_closure` (7), `test_feedback_dimension_scores` (4),
`test_feedback_per_class_minimum` (2), `test_feedback_weight_governance` (4),
`test_gds_cooccurrence_prune` (2), `test_gds_native_effects` (16),
`test_gds_node_similarity` (4), `test_gds_temporal_recency` (2),
`test_graph_driver` (3), `test_graph_evidence_reader` (5),
`test_graph_evidence_score` (18), `test_idea_portfolio_hydration` (4),
`test_inference_resync_identity` (5), `test_iso8601_duration_sync` (3),
`test_line_provenance_cross_writer_delete` (2), `test_line_takeover_witness` (4),
`test_match_arbitration_alias_known` (3), `test_match_arbitration_order` (8),
`test_match_arbitration_typed_sources` (7), `test_match_confidence_flag_list` (4),
`test_match_gate_row_scope` (1), `test_match_handler` (27),
`test_match_odoo_response` (1), `test_multi_tenant` (7),
`test_null_semantics` (5 of 8), `test_obligation_delivery_order` (6),
`test_obligation_delivery_order_multiprocess` (2),
`test_obligation_key_content` (14), `test_outcome_preference_history` (20),
`test_outcomes_causal_integrity` (5), `test_outcomes_handler` (3),
`test_pareto_precut` (1), `test_plasticos_flag_matrix_witness` (9),
`test_preference_attention_sample` (3), `test_pricealignment_integer_operands` (2),
`test_query_timeout` (3), `test_resolution_native_identity` (19),
`test_resolve_handler_admitted_spec` (1), `test_resolver_merge_order` (1),
`test_score_benchmark_separation` (1), `test_score_contract` (1),
`test_score_malformed_evidence` (2), `test_score_outage_and_revision` (2),
`test_score_propagator_integration` (3), `test_scoring_benchmark_separation` (3),
`test_scoring_bounds_real_graph` (11),
`test_scoring_compiler_defaults_real_graph` (16),
`test_sync_provenance_precedence` (11), `test_sync_version_guard` (7),
`test_temporal_storage_audit` (1), `test_temporal_sync_match` (5),
`test_temporalproximity_default` (2), `test_temporalproximity_rescale_fixtures` (3),
`test_tenant_mapping_identity` (5), `test_two_writer_lines` (30),
`test_typed_sync_contract` (9), `test_unlive_contract_refusal` (8).

### The one change: PR-safe tests onto the pull-request path

`TestNullSemanticsUnit` in `tests/integration/test_null_semantics.py` compiles
`NullHandler` clauses with no graph, but it was marked `integration`, so no
pull request ran it. It is now marked `unit`. `tests/integration` is already on
`PR_FAST_TESTS`, so `make test-fast` selects it with no `Repo.mk` edit. The
other two classes in that file use `graph_driver` and keep `integration`.

### Who runs the service-bound files: the nightly only

- **`deep-plan.yml` (`make test-deep`) is `workflow_dispatch` only.** It has no
  `schedule`, `pull_request` or `push` trigger. Nothing in this repository runs
  these 76 files on a timer.
- **Their only scheduled owner is Core's nightly.** Core's `org-nightly-dispatch.yml`
  (cron `17 7 * * *`) dispatches `deep-plan.yml` with `mode=apply` and an
  `nd1-` dispatch key (`tools/nightly_dispatch.py`).
- **Evidence that the nightly runs them.** Run 46833534842 (2026-12-02 07:32Z,
  `1f849d23`), job 143296311237, `make test-deep`, collected 7152 items. Its
  log lists all 76 files, 440 tests. 9 failed:
  - `test_sync_version_guard.py` (7);
  - `test_obligation_delivery_order_multiprocess.py` (2).

  That is the CEG regression. #643 (CEG-DEEP-FIX, merged `eb8f80ed`) fixed both.
  On `1e2df883` both files pass against a Neo4j 5.18 Enterprise testcontainer
  (9 passed, 61.6 s).
- **The nightly does not run every day.** CEG has deep-plan runs on 11-21,
  11-22, 11-23, 11-24, 11-25, 11-30, 12-01 and 12-02. There are none on
  11-26 to 11-29, though Core's dispatcher ran on each of those days. The
  run of 2026-12-01 (46599268550, `fb5b9aae`) ran 67 of the 76: the other 9
  did not yet exist. The 2026-12-02 11:56Z dispatch at `eb8f80ed`
  (46876221127) was refused at "Validate identity, slot, and exact SHA", so
  #643's fix has no nightly receipt yet.

### Tests executed per pull request

| | Before (`1e2df883`) | After |
|---|---|---|
| `make test-fast` (`PR_FAST_TESTS -m unit`) | 6714 tests, 290 files | **6717** tests, 291 files |
| Files no pull request runs | 76 | 75 (`test_null_semantics.py` now runs in part) |

**Residual.** The other 451 tests stay nightly-only (7168 − 6717): 441 in the 75
files, plus 5 in each of `test_null_semantics.py` and `test_sync_handler.py`. A pull request that breaks one passes PR CI, and the break
is found by the next nightly that is dispatched (the CEG ValueError regression
at `1f849d23` was found that way). Running them on a pull request needs the
DEEP-GUARD (c′) job on CEG: services plus a changed-file selection, as EIE #500
does. That is not built here.

## 2026-12-30: the SDK Biome caller is removed

`l9-lint-test-node.yml` is gone. Its Biome job called `l9-biome-scan.yml` of
`Quantum-L9/l9-ci-sdk` at a commit of 2026-07-31. The SDK made that workflow
its own self-check on 2026-10-15, so no newer SDK revision can be called, and
Core retired the starter that brought it here on 2026-10-22. The job was
advisory; Core's Biome check blocks. The file's type check and test jobs need a root
`package.json`, which this repository does not have, so they never ran.

What changes: a push to `main`, and a pull request into another base than
`main`, no longer get the advisory scan. Core judges the same files when the
pull request targets `main`. The rows above that name this file record the
state of 2026-12-02.
