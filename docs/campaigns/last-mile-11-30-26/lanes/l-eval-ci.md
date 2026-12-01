<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, eval]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-eval-ci

## Objective
Wire `tools/release_eval.py` (`make eval`) and `tools/release_benchmark.py` into the deep plan (`.github/workflows/deep-plan.yml`, job `deep`, named `Deep plan`, apply mode only), after `make test-deep`, in MEASURE mode only: no thresholds, no limit can fail a run (D6). Upload both receipts as artifacts of that run.

The closure receipt for known gaps eval/eval-pipeline and eval/benchmarks stays a deep-plan apply run id plus owner threshold sign-off (D6). Both gaps stay OPEN after this lane; it does not touch `tests/contracts/test_known_gaps.py`.

## Decisions
D34 (second job, failure semantics, unchanged run-name and concurrency). D6 (both runners in the nightly deep plan; closure receipt is a deep-plan run id; owner signs thresholds after the first measured run). Runners merged by #595 (l-eval) and #596 (l-bench).

## Facts read at CEG main 8c1d2a57 (2026-12-01)
- `deep-plan.yml` is `workflow_dispatch` only (inputs expected_sha, utc_slot, deep_contract, dispatch_key, mode); it is not a pull_request or push trigger. Job `admit` refuses anything but this repository, the default ref, the exact default-branch SHA, the current UTC day, `deep_contract == ceg-deep/v1`, a safe dispatch key, and (apply) a duplicate apply run for the slot or key. Job `deep` runs only when `admit` succeeded with mode `apply`.
- Job `deep` steps, in order: checkout of expected_sha; proof the checkout is that SHA; `Quantum-L9/l9-ci-core/.github/actions/checkout-external@20261b6ed1f07cb2d66b4c7165b8300e5f4dc921` (pinned by #598) with `L9_EXTERNAL_READ_TOKEN`; fail closed when the pinned Odoo mapper is absent; Python 3.12; `bash tools/deps/install_locked.sh full`; `make test-deep` (env NEO4J_TEST_URI/USER/PASSWORD, PACKET_STORE_TEST_DSN, CEG_REQUIRE_INTEGRATION=1); upload `ceg-deep-coverage` (coverage.xml, if-no-files-found: error); step summary. Job timeout 90 minutes.
- Neo4j IS available in that job: service `neo4j:5.18-enterprise` (digest-pinned) with the graph-data-science plugin, bolt://localhost:7687, auth neo4j/l9-test-password; plus Postgres 16. The service is ephemeral per job.
- The deep contract `ceg-deep/v1` is defined outside this repository: l9-ci-core `docs/nightly-deep-consumer-contract.md` (cited by tests/integration/test_score_benchmark_separation.py), whose nightly dispatch runs the deep plan on main. In CEG it appears only as the admission string.
- `make eval` (Repo.mk, target `eval`): `tools/release_eval.py --out $(EVAL_RECEIPT)`, default `artifacts/eval/release_eval_receipt.json`; `EVAL_THRESHOLDS` empty means measure mode (`thresholds: null`). It reads NEO4J_TEST_URI / NEO4J_TEST_USER / NEO4J_TEST_PASSWORD. It seeds into the database named by the dataset's domain id (`orbital-logistics`, Neo4j Enterprise) and refuses a database holding non-dataset nodes unless `--reset` is passed; the Make target has no reset knob.
- There is no Make target for the benchmark. `tools/release_benchmark.py` takes `--output` (not `--out`) and reads NEO4J_URI / NEO4J_PASSWORD (required) and NEO4J_USERNAME (default neo4j), not the NEO4J_TEST_* names the deep job sets. Exit codes: 0 measured, 1 limit breached (enforce mode only), 2 setup/measurement error with no receipt. It records the GitHub run context (`GITHUB_RUN_ID`, sha, workflow) in the receipt.
- `.github/workflows/sonar.yml` consumes only a deep run whose conclusion is `success` (artifact `ceg-deep-coverage`).
- Required checks on main (ruleset, `GET repos/Quantum-L9/Cognitive.Engine.Graphs/rules/branches/main`): `Analyze (central Core)` only.

## Design (D34; lane-local details recorded in the PR)
1. A second job in `.github/workflows/deep-plan.yml` (proposed name `Release measure`), gated exactly like `deep`: `needs: admit` and `if: needs.admit.result == 'success' && needs.admit.outputs.mode == 'apply'`. It gets two Neo4j Enterprise services of its own (the same digest-pinned image, GDS plugin and auth as `deep`), one per runner on separate ports (e.g. 7687 for eval, 7688 for bench), so neither runner shares a database with `make test-deep` or with the other and none needs `--reset`. One service is not enough: `make eval` seeds database `orbital-logistics` and leaves its nodes, and `tools/release_benchmark.py` refuses (exit 2, no receipt) when that database holds any node other than its lease. It checks out `inputs.expected_sha`, proves the checkout, sets up Python 3.12 and runs `bash tools/deps/install_locked.sh full`, as `deep` does. No `continue-on-error` anywhere.
2. Steps: `Release evaluation (measure mode)` runs `make eval` with the job's NEO4J_TEST_* values and no `EVAL_THRESHOLDS`; `Release benchmark (measure mode)` runs `make bench` with NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD mapped from the same service values and no `--thresholds`; `Upload the release eval receipt` and `Upload the release benchmark receipt` (actions/upload-artifact pinned to the SHA the file already uses, `if-no-files-found: error`, artifact names `ceg-release-eval` and `ceg-release-benchmark`); the step summary names both receipts and states measure mode.
3. Measured values never fail the run: both runners are in measure mode (thresholds unsigned), so no metric value can exit non-zero. A setup or execution failure (runner exit 2, no receipt, or a missing artifact) fails the job and therefore the run (D34). Correction (l9-ci-core CTO via the master 2026-12-01T18:35Z; l9-ci-core tools/nightly_apply.py:230-231): Core skips failed applies and takes the newest SUCCESSFUL apply under the contract, so a failing measure job leaves the last good SHA recorded, and CEG is re-dispatched when its head differs from that SHA (a failed apply of the SHA already recorded as successful does not by itself cause a re-dispatch). A failed apply does not reset the recorded success. Core judges the run conclusion only and reads only display_title, head_sha and conclusion; there is no wall-time ceiling from Core.
4. Unchanged: the run-name (byte-identical), `concurrency.cancel-in-progress: false`, job `admit`, job `deep`, triggers, inputs, the checkout-external pin.
5. Add Repo.mk target `bench` (`BENCH_RECEIPT ?= artifacts/eval/release_benchmark_receipt.json`, `BENCH_THRESHOLDS ?=`; thresholds passed only when set), mirroring `eval`.
6. If the first nightly turns the deep run red for a reason outside CEG: CTO-QUESTION, never `continue-on-error`.

## Exclusive write paths
- .github/workflows/deep-plan.yml (the new second job only; `admit`, `deep`, run-name, concurrency, triggers, inputs and the checkout-external pin unchanged)
- Repo.mk (new `bench` target only)
- tests/unit/test_deep_plan_measure_job.py (new; N11 accepted: the actual test path, replacing the planned tests/unit/test_deep_plan_eval_wiring.py), plus the auditor's tests/unit/test_audit_626_runner_services.py

## Acceptance & required tests
Unit (tests/unit/test_deep_plan_measure_job.py, parsing the workflow YAML): a second job needs `admit` and carries the same apply-mode `if` as `deep`; it runs `make eval` and `make bench`; neither step sets EVAL_THRESHOLDS / BENCH_THRESHOLDS or passes `--thresholds`; no job or step has `continue-on-error`; both receipts are uploaded with `if-no-files-found: error`; the run-name, `cancel-in-progress: false`, job `admit`, job `deep` and the triggers are unchanged; the benchmark step provides NEO4J_URI and NEO4J_PASSWORD. Measured-value vs setup-failure distinction (D34), proved by tests: a measure-mode run with any metric value exits 0 and writes its receipt (both runners). A setup or execution failure exits 2 and fails the step and the job: for a handled failure (e.g. a missing dataset, with a valid, writable `--out`) `tools/release_eval.py` still writes a receipt with `"verdict": "failed"`, so its test asserts exit 2 plus that failed receipt for that case (an argument error such as an invalid `--root` or `--out` exits 2 from the parser before any receipt); `tools/release_benchmark.py` writes no receipt, so its test asserts exit 2 and no receipt. The workflow test asserts each runner has its own Neo4j service. Unit: `make -n bench` renders `--output` and no `--thresholds` when BENCH_THRESHOLDS is empty. Proof: `Analyze (central Core)` green on a head containing then-current main. Post-merge receipt (not a merge condition): the first deep-plan apply run id on main carrying both artifacts with `"mode": "measure"`, recorded in EVIDENCE.md for the owner's threshold sign-off.

## Changes required check
No. `deep-plan.yml` is not a pull-request workflow and the only required check on main is `Analyze (central Core)` (ruleset). The PR edits `.github/workflows/`, which CODEOWNERS assigns to @Quantum-L9/platform.

## Open questions
None. EC1 and EC2 answered by D34 (master 2026-12-01T17:51Z relaying the l9-ci-core CTO; l9-ci-core docs/nightly-deep-consumer-contract.md DC:48,50,51,53-55,62-64; tools/nightly_apply.py NA:229).

## Dependencies
#595, #596 (merged). EC1/EC2 answered (D34).

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
DISPATCHED (owner A2, session_013kCcgNCn1rtEsfUaKxPypw); PR #626 (open). Auditor F1 (one Neo4j service per runner): remediation in progress, test tests/unit/test_audit_626_runner_services.py. N11 accepted (test path above). D35: the gitleaks hit on #626 is the throwaway Neo4j service-container password, merge as is.
