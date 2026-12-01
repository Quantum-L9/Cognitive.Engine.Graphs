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
D6 (both runners in the nightly deep plan; closure receipt is a deep-plan run id; owner signs thresholds after the first measured run). Runners merged by #595 (l-eval) and #596 (l-bench).

## Facts read at CEG main 8c1d2a57 (2026-12-01)
- `deep-plan.yml` is `workflow_dispatch` only (inputs expected_sha, utc_slot, deep_contract, dispatch_key, mode); it is not a pull_request or push trigger. Job `admit` refuses anything but this repository, the default ref, the exact default-branch SHA, the current UTC day, `deep_contract == ceg-deep/v1`, a safe dispatch key, and (apply) a duplicate apply run for the slot or key. Job `deep` runs only when `admit` succeeded with mode `apply`.
- Job `deep` steps, in order: checkout of expected_sha; proof the checkout is that SHA; `Quantum-L9/l9-ci-core/.github/actions/checkout-external@20261b6ed1f07cb2d66b4c7165b8300e5f4dc921` (pinned by #598) with `L9_EXTERNAL_READ_TOKEN`; fail closed when the pinned Odoo mapper is absent; Python 3.12; `bash tools/deps/install_locked.sh full`; `make test-deep` (env NEO4J_TEST_URI/USER/PASSWORD, PACKET_STORE_TEST_DSN, CEG_REQUIRE_INTEGRATION=1); upload `ceg-deep-coverage` (coverage.xml, if-no-files-found: error); step summary. Job timeout 90 minutes.
- Neo4j IS available in that job: service `neo4j:5.18-enterprise` (digest-pinned) with the graph-data-science plugin, bolt://localhost:7687, auth neo4j/l9-test-password; plus Postgres 16. The service is ephemeral per job.
- The deep contract `ceg-deep/v1` is defined outside this repository: l9-ci-core `docs/nightly-deep-consumer-contract.md` (cited by tests/integration/test_score_benchmark_separation.py), whose nightly dispatch runs the deep plan on main. In CEG it appears only as the admission string.
- `make eval` (Repo.mk, target `eval`): `tools/release_eval.py --out $(EVAL_RECEIPT)`, default `artifacts/eval/release_eval_receipt.json`; `EVAL_THRESHOLDS` empty means measure mode (`thresholds: null`). It reads NEO4J_TEST_URI / NEO4J_TEST_USER / NEO4J_TEST_PASSWORD. It seeds into the database named by the dataset's domain id (`orbital-logistics`, Neo4j Enterprise) and refuses a database holding non-dataset nodes unless `--reset` is passed; the Make target has no reset knob.
- There is no Make target for the benchmark. `tools/release_benchmark.py` takes `--output` (not `--out`) and reads NEO4J_URI / NEO4J_PASSWORD (required) and NEO4J_USERNAME (default neo4j), not the NEO4J_TEST_* names the deep job sets. Exit codes: 0 measured, 1 limit breached (enforce mode only), 2 setup/measurement error with no receipt. It records the GitHub run context (`GITHUB_RUN_ID`, sha, workflow) in the receipt.
- `.github/workflows/sonar.yml` consumes only a deep run whose conclusion is `success` (artifact `ceg-deep-coverage`).
- Required checks on main (ruleset, `GET repos/Quantum-L9/Cognitive.Engine.Graphs/rules/branches/main`): `Analyze (central Core)` only.

## Design (lane-local; the builder records final choices in the PR)
1. In job `deep`, after `Run the one deep plan` and after `Upload the coverage artifact` (so coverage and its Sonar consumer are produced first), add:
   - `Release evaluation (measure mode)`: `make eval` with the job's NEO4J_TEST_* values and no `EVAL_THRESHOLDS`.
   - `Release benchmark (measure mode)`: `make bench` with NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD mapped from the same service values, no `--thresholds`.
   - `Upload the release eval receipt` and `Upload the release benchmark receipt` (actions/upload-artifact pinned to the SHA the file already uses), each `if-no-files-found: error`, artifact names `ceg-release-eval` and `ceg-release-benchmark`.
   - The step summary names both receipts and states measure mode.
2. Steps run only after a green `make test-deep` (default step semantics): a receipt is bound to a tree whose deep catalog passed. A setup error (exit 2, no receipt) fails the job: Unknown is never PASS (see EC2).
3. Database state: `make test-deep` runs on the same Neo4j service first. The builder determines whether any integration test leaves nodes in database `orbital-logistics`; if so, the CI invocation passes the runner's existing `--reset` (safe only because the service is ephemeral), through a Make variable on the `eval` target, never as a default.
4. Add Repo.mk target `bench` (`BENCH_RECEIPT ?= artifacts/eval/release_benchmark_receipt.json`, `BENCH_THRESHOLDS ?=`; thresholds passed only when set), mirroring `eval`.

## Exclusive write paths
- .github/workflows/deep-plan.yml (job `deep` steps only; `admit`, triggers, inputs, services, the checkout-external pin and the timeout unchanged)
- Repo.mk (new `bench` target; `eval` target only for an opt-in reset variable per design 3)
- tests/unit/test_deep_plan_eval_wiring.py (new)

## Acceptance & required tests
Unit (tests/unit/test_deep_plan_eval_wiring.py, parsing the workflow YAML): job `deep` runs `make eval` and `make bench` after `make test-deep`; neither step sets EVAL_THRESHOLDS / BENCH_THRESHOLDS or passes `--thresholds`; both receipts are uploaded with `if-no-files-found: error`; job `admit` and the workflow triggers are unchanged; the benchmark step provides NEO4J_URI and NEO4J_PASSWORD. Unit: `make -n bench` renders `--output` and no `--thresholds` when BENCH_THRESHOLDS is empty. Proof: `Analyze (central Core)` green on a head containing then-current main. Post-merge receipt (not a merge condition): the first deep-plan apply run id on main carrying both artifacts with `"mode": "measure"`, recorded in EVIDENCE.md for the owner's threshold sign-off.

## Changes required check
No. `deep-plan.yml` is not a pull-request workflow and the only required check on main is `Analyze (central Core)` (ruleset). The PR edits `.github/workflows/`, which CODEOWNERS assigns to @Quantum-L9/platform.

## Open questions (also in ../OPEN_QUESTIONS.md)
Status 2026-12-01: EC1 forwarded by the master to the l9-ci-core CTO; the lane is held until it is answered. EC2 accepted in principle (measure steps in a second job if the ceg-deep/v1 contract allows); follows EC1.
- EC1: whether `ceg-deep/v1` (l9-ci-core `docs/nightly-deep-consumer-contract.md`, l9-ci-core-owned and outside this campaign's repository set) constrains the steps, runtime or artifact set of the apply job. Not designed around: the builder does not change `admit`, the contract string or the checkout-external pin, and stops on any contradiction.
- EC2: a measure-step setup failure fails the `Deep plan` job, and sonar.yml then withholds coverage for that SHA. Accept, or isolate the measure steps in a second job that needs `deep`?

## Dependencies
#595, #596 (merged). Answers to EC1 and EC2 before build.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Specified; not dispatched. Build by CTO ASSIGN after this spec merges (pool A3).
