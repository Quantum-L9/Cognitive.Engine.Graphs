<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-record]
owner: engine-team
status: active
/L9_META -->

# Last-mile campaign 2026-11-30 — CEG lane record

Campaign LAST-MILE-MATCHING-2026-11-30, objectives `ceg-known-gaps-01`, L5 (two writers), L10 (`beyond-crm-fields-01`, design only). CTO session session_017xwbxvkGGiQCojdcojc334 (reports to master session_017xwbxvaCHZNqUUPmnzzuNf).

Cross-repo contracts and operator decisions: Cursor-Governance `docs/campaigns/last-mile-11-30-26/MASTER_LEDGER.md` (master-owned; linked, not copied). Decision ids below (D1–D17) are that ledger's / the CTO decision ledger's ids.

Proof = the `Analyze (central Core)` run on a head containing then-current main. Auditor verdict: none yet for any lane.

| Lane | Objective | Decisions | Exclusive write paths | PR | Head (full) | Proof | Status | Open questions | Spec | Auditor verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| l-fb | Close known gap feedback/convergence-loop on candidate_only policy | D1, D5 | docs/contracts/feedback/convergence-loop.yaml, tests/contracts/test_known_gaps.py | #594 | fa89d63c9ea020e6882a04f847186e135ce2d117 | integration #601 run 46527024109 | merged 8d6c0afc | applying a candidate is unbuilt (caveat in contract) | [lanes/l-fb.md](lanes/l-fb.md) | none yet |
| l-pin | Repin deep-plan checkout-external to an l9-ci-core main SHA | master approval | .github/workflows/deep-plan.yml | #598 | e88c9a264e7531a68470540907c3c8788db8eaeb | integration #601 run 46527024109 | merged 2d6ed736 | none | [lanes/l-pin.md](lanes/l-pin.md) | none yet |
| l-p22 | Identical resync keeps the inference obligation's evidence_revision (A8 P22) | master approval | engine/feedback/graph_inference_trigger.py, engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/integration/test_inference_resync_identity.py, tests/unit/test_graph_inference_trigger.py | #599 | d6a9c1fef4dd760d63e95f54cadf7cc4484dd329 | integration #601 run 46527024109 | merged 43604924 | obligation_key re-key: see design note obligation-key-2026-11-30.md | [lanes/l-p22.md](lanes/l-p22.md) | none yet |
| l-eval | Measure-mode release eval runner (#440 phase A) | D6 | tests/fixtures/eval/\*\*, tools/release_eval.py, tests/unit/test_release_eval.py, Repo.mk (eval target), engine/handlers.py (\_handle_evaluate docstring) | #595 | 04fb84e5308308c44ce1375a6f8e21e88f8b73d9 | integration #601 run 46527024109 | merged baf28593 | thresholds await owner sign-off after first measured deep-plan run | [lanes/l-eval.md](lanes/l-eval.md) | none yet |
| l-bench | Release benchmark runner, measure mode (#440 phase A) | D6 | tools/release_benchmark.py, tests/unit/test_release_benchmark.py | #596 | 2c3ada35939bc105b630d19a65428cfab67fe079 | integration #605 run 46530535757 | merged 7c4ce3c2 | L-EVAL-CI (deep-plan wiring) not yet assigned | [lanes/l-bench.md](lanes/l-bench.md) | none yet |
| l-trace | Trace-root continuity: CEG never starts a second root (#441 CEG part) | D4 | chassis/handler_registration.py, chassis/chassis_app.py, engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_trace_root_continuity.py, tests/unit/test_node_app.py (1 line), tests/contracts/test_known_gaps.py (otel span assertion only) | #597 | 8cf54c1b50049a9fedc5ba7a437e5b7831704e31 | run 46537999158 | merged 5e56820f | otel gap stays open on span emission (org telemetry node) | [lanes/l-trace.md](lanes/l-trace.md) | none yet |
| l-setup | make setup survives a non-3.12 host python3 | master approval | Repo.mk (repo-setup), tools/deps/install_locked.sh, tests/unit/test_install_locked.py | #602 | 1ed6e93a51e0999ea176fcff69f8bccd3465069c | run 46540739176 | merged 96880139 | none | [lanes/l-setup.md](lanes/l-setup.md) | none yet |
| l-f08 | counterfactual_support_semantics_enabled default True | operator 2026-11-24 | engine/config/settings.py (that default), docs/FEATURE_GATES.md, docs/FEATURE_FLAGS.md (that row), .claude/rules/feature-flags.md, counterfactual tests | #600 | 58419171f3631a9dedc522347564a6cb692e761e | re-proving on main 5e56820f | open | none | [lanes/l-f08.md](lanes/l-f08.md) | none yet |
| l-schema | init_schema at boot behind a flag; required-property existence constraints | D8 | engine/boot.py, engine/handlers.py (\_init_schema), engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_boot_init_schema.py, tests/integration/test_boot_init_schema.py | #603 | e77f2f504ee02db766595536edf2eff4cf564b21 | re-proving on main 5e56820f | open | none | [lanes/l-schema.md](lanes/l-schema.md) | none yet |
| l-l5 | Two writers on buyer lines: writer-scoped stale-line delete, per-writer sync_version, l9.ceg.sync-ack/v1 | D7, D9–D12, D14–D17 (frozen two-writer contract v1 + A1 + A1.1) | engine/sync/generator.py, engine/sync/row_contract.py, engine/config/settings.py, engine/handlers.py (handle_sync result), chassis (writer-node context only), docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_sync_writer_scoped_delete.py, tests/integration/test_two_writer_lines.py | #604 → #606 → #607 (stack, bottom-up) | 604 e20539648515844a7100ca31e7e831ca4185ead0; 606 594ad814e45bc424d71c0b34642d44f786d2e295; 607 e5a3922a54059ae8be545e8133262fece466cdfe | re-proving on main 5e56820f | open | none | [lanes/l-l5.md](lanes/l-l5.md) | none yet |
| l-rbac-2 | Close known gap auth/rbac-policy on Gate#38 evidence (Gate main 1de18c4b, run 46529344504) | D2, D5 | tests/fixtures/gate_evidence/\*\*, tests/contracts/test_rbac_gate_binding.py, docs/contracts/auth/rbac-policy.yaml, tests/contracts/test_known_gaps.py | not yet published | — | NOT_RUN (in build) | in progress | release_ready stays false; root-registration binding stays must_not_claim | [lanes/l-rbac-2.md](lanes/l-rbac-2.md) | none yet |
| l-semgrep-triage | Read-only triage of 91 pre-existing central semgrep findings | D13 | none (read-only) | — | — | n/a | done | Core/SDK owner action; see semgrep-triage-2026-11-30.md | [lanes/l-semgrep-triage.md](lanes/l-semgrep-triage.md) | none yet |
| l-int-c1/c2 | Throwaway integration candidates | master approval | branch only, never merged | #601, #605 (closed) | 9e1ac017c81261774712951e9ef62e95f650bb09; 93cc6c5ffde8dac63a4aebd0840c1ae63b4f8592 | 46527024109; 46530535757 | closed as read | none | [lanes/l-int-candidates.md](lanes/l-int-candidates.md) | none yet |
| l-records | This lane record | master directive 2026-12-01 | docs/campaigns/last-mile-11-30-26/\*\* | #608 | — | — | in progress | none | [lanes/l-records.md](lanes/l-records.md) | none yet |
| l-viability | CEG half of the freight-versus-weight viability rule over a request-scoped tier list | M8, V1–V12 | see lanes/l-viability.md (when released) | none | — | — | HOLD | V1–V3, V5, V6, V8–V12 open | [lanes/l-viability.md](lanes/l-viability.md) | none yet |
| rbac-gate38 (Constellation.Gate) | Converge Gate#38 caller-policy matrix | pre-approved | Gate PR #38 paths | Gate#38 | 1d495d6d9c8d717d67608ba7a9b206e54ea6a16a | Gate Analyze (central Core) success | merged by master as 1de18c4b; Gate scope handed to Gate CTO | none | [lanes/rbac-gate38.md](lanes/rbac-gate38.md) | none yet |

Known gaps (`tests/contracts/test_known_gaps.py`): feedback/convergence-loop CLOSED (#594); auth/rbac-policy closing via l-rbac-2; observability/otel-traces OPEN (span emission, org telemetry node); eval/eval-pipeline and eval/benchmarks OPEN (owner threshold sign-off after first measured deep-plan run); observability/slo-definitions OPEN (org telemetry node + staging measurements).

Held designs (no lane until GO): viability rule (viability-rule-2026-11-30.md), L10 capture (l10-capture-2026-11-30.md), obligation_key option A (obligation-key-2026-11-30.md), L-GATE-CFG (ed25519 response signing + GATE_REGISTRATION_ENABLED=false in prod compose; held for operator approval of protected deploy files).
