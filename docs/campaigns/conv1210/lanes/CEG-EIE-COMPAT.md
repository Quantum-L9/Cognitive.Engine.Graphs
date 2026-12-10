<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, ceg-eie-compat, qualification-record]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-EIE-COMPAT — qualify CEG 2.5.0 against the released EIE 3.0.0 (campaign conv1210)

Brief-Kind: builder

## CONTEXT

Convergence Day 2026-12-10, ARCHITECTURE FROZEN, no new features. EIE v3.0.0 is published
(Quantum-L9/Enrichment.Inference.Engine). CEG 2.5.0 source is prepared on CEG main but unreleased
(release-test lane CEG-REL-TEST runs in parallel). Done for this campaign = "CEG released and
EIE-compatible, with evidence". Recover the existing EIE x CEG convergence work first and reuse its
witnesses: CEG #742-#752 (campaign eie-ceg-conv), the handoff/decision register CEG #750/#751, the
closed handoff PRs CEG #739/#740, and Cursor-Governance docs/campaigns/handoffs/. The Gate live seam
(Quantum-L9/Constellation.Gate, workflow live-seam) also runs EIE and CEG together as siblings and is a
consumer of the same contract.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs or Quantum-L9/Enrichment.Inference.Engine, only where an
existing compatibility witness fails (minimum change at its owner), plus the lane spec in the repository
that carries the PR (CEG if nothing needs changing). Read: everything else. Non-goals: no new contract,
no new test framework, no version bump, no release by hand, no skip/xfail.
Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/CEG-EIE-COMPAT.md` (copy this brief's CONTEXT, SCOPE and SPEC into it as the first commit)
- C1: the PR body lists every existing EIE<->CEG compatibility witness (contract tests, schema pins, client/server packet tests, seam tests) with path and owning repository.
- C2: each witness is run against CEG main (2.5.0) with EIE pinned to the v3.0.0 tag (exact commit sha recorded), and the PR body records pass/fail per witness with the command used.
- C3: any failing witness is fixed at its authoritative owner with the minimum change, and the defect is named; if none fail, the PR carries only the lane spec plus the evidence table (qualification record).
- C4: any version pin of EIE inside CEG (or of CEG inside EIE) that does not admit 3.0.0 / 2.5.0 is reported with file and line.

## Qualification record (2026-12-10)

Verdict: **COMPATIBLE.** Every existing EIE<->CEG compatibility witness passes with CEG main (2.5.0) and
EIE at the v3.0.0 tag. No witness failed, so this lane changes no code (C3). No pin fails to admit
3.0.0 or 2.5.0 (C4). The record is evidence of these observations only (L9-EVIDENCE-001). It admits
nothing and does not release CEG; the release belongs to lane CEG-REL-TEST.

### Subjects (exact revisions)

| Subject | Revision |
|---|---|
| CEG main, `pyproject.toml` `version = "2.5.0"` (no `v2.5.0` tag yet) | `c01fd5573ac584024d5e62437c9bcf6d69fe7eea` |
| EIE tag `v3.0.0` (annotated tag object `5a74bf4555aa636c25e9a56a80dadd132761be79`) | `54654027f9da525fa36ea79208b9e1ba9d48135a` |
| Constellation.Gate (live-seam consumer) | `ce1be77abf9128d0ec355e834185364a18ca361b` (scheduled run); PR #116 merge `53209c2` (PR run) |

EIE v3.0.0 already pins exactly this CEG revision: `tests/contracts/ceg_revision.py:14`
`CEG_REVISION = "c01fd557…"` (EIE #586). EIE CI checks out that pin as its CEG peer.

### Witness classes and results

| # | Witness | Owner | Where it ran | Command | Result |
|---|---|---|---|---|---|
| W1 | CEG pin + native CEG validator bound to the pin: `tests/contracts/ceg_revision.py`, `tests/contracts/test_native_yaml_integrity.py`, `test_cross_engine_domain_compatibility.py`, `test_plasticos_0_6_0_candidate.py`, `test_plasticos_subject_profiles.py`, `test_audit_provenance_status.py`, `test_l9_org_eie_cartridge.py`, `test_sourcemap_grammar_contract.py`, `test_observed_association_mirror_contract.py`; fixtures `tests/fixtures/ceg/plasticos.{spec.yaml,spec.provenance.json,pair.json}` | EIE | local, CEG checkout at `c01fd557` with its locked runtime (`make setup`) | A (below) | PASS |
| W2 | Client-side packet/contract tests that name CEG (graph sync, sync ack v1/v1.1/A3, field sets, L5 guard, N17 retraction, relationship withdrawal, observed association, confidence companion, extension keys, typed spec): 94 files in `tests/{contracts,contracts/tier2,unit,ci,compliance,architecture}` | EIE | local | A | PASS (per-file table below) |
| W3 | Cross-engine release and typed-row seam: `tests/integration/test_cross_engine_native_release.py`, `tests/integration/test_live_ceg_typed_row_contract.py` | EIE | local, CEG checkout at `c01fd557` | A | PASS (8 + 1) |
| W4 | Server-side packet/contract tests that name EIE (seam gate-only, extension capture, sync provenance/version guard, obligation key, Odoo shape, ISO-8601 duration grammar, retraction, conflict marker, unlive-contract refusal, graph-inference egress/trigger, health API): 26 files in `tests/{unit,architecture}` | CEG | local, `c01fd557` | B | PASS (978 passed, 2 xfailed; see note 1) |
| W5 | CEG real-graph witnesses that exercise EIE-produced shapes: `tests/integration/test_{two_writer_lines,line_takeover_witness,sync_provenance_precedence,sync_version_guard,obligation_key_content,observed_association_odoo_shape,plasticos_flag_matrix_witness,iso8601_duration_sync,extension_capture,a2_confidence_stale,unlive_contract_refusal}.py` and `tests/integration/m2_*/` | CEG | CEG CI Deep plan on `c01fd557`, run 48495608185 job 148977083640 (Neo4j) | `make test-deep` | PASS (8451 passed, 12 skipped, 6 xfailed, 0 failed) |
| W6 | EIE full catalog with the native CEG subject (`L9_CEG_NATIVE_*`) | EIE | EIE CI on `54654027`, run 48495616850 job 148977145361 | CI `Run the full catalog once` | PASS (6704 passed, 23 skipped, 0 quarantined) |
| W7 | EIE integration with Redis, Neo4j Enterprise, and Gate/CEG peers at the pin (`EIE_REQUIRE_INTEGRATION=1`, so a skip fails) | EIE | same job | CI `Run Integration Tests` | PASS (330 passed) |
| W8 | EIE seam passes: `test_l5_guard_seam.py` (default) and `test_two_writer_companion_resync_seam.py` (two-writer) | EIE | same job | CI `Seam pass: default` / `Seam pass: two-writer` | PASS (1 + 5) |
| W9 | Converge e2e (Gate + EIE images) | EIE | same job | `bash tests/e2e/run_converge_e2e.sh` | PASS (145 passed) |
| W10 | Gate live seam EIE<->Gate<->CEG, both CEG configurations (`constellation-gate/tests/e2e/seam`, `.github/workflows/live-seam-nightly.yml`); recorded siblings EIE `54654027`, CEG `c01fd557` | Constellation.Gate | Gate CI run 48482185848 (default: pass) and run 48612380691 (default: pass, two-writer: pass) | workflow live-seam | PASS (note 2) |

Commands:

- A (EIE, at `54654027`, from the EIE checkout):
  `make setup` (note 3); then
  `TESTING=true L9_SEAM_CEG_ROOT=<ceg> CEG_REPO=<ceg> CEG_PYTHON=<ceg>/.venv/bin/python L9_CEG_NATIVE_REPO=<ceg> L9_CEG_NATIVE_PYTHON=<ceg>/.venv/bin/python .venv/bin/python -m pytest @<W2 file list> tests/integration/test_cross_engine_native_release.py tests/integration/test_live_ceg_typed_row_contract.py -n 8 -q -rs`
  gave **2480 passed, 0 skipped, 0 failed**.
- B (CEG, at `c01fd557`, from the CEG checkout): `make setup`; then
  `.venv/bin/python -m pytest @<W4 file list> -n 8 -q -rx` gave **978 passed, 2 xfailed, 0 failed**.

Notes:

1. The two xfails are `tests/unit/test_l9_org_pack_audit.py::test_g1_w1b_meets_its_pre_registered_consequence` and
   `::test_g1_real_graph_w1_makes_c1_readiness_known`. Both are pre-registered L9-org evidence gaps
   (operator decision D9 = A, removal trigger stated in the marker), not EIE compatibility.
2. Live-seam run 48482185848's two-writer job failed in "Wait for services and create database plasticos":
   `Neo4j did not come up` after 60 x 5 s, so no seam test ran. That is an environment defect, not a
   witness failure. Its default job passed in the same run, and run 48612380691 passed both configurations
   with the same EIE and CEG revisions.
3. EIE `make setup` stops after `uv sync` with `.venv/bin/python: No module named uv`
   (`tools/deps/install_locked.sh:127`): syncing the project environment removes the uv that bootstrap
   installed into that same environment. The locked project install itself completed. The five Core
   tools were installed with the host uv at the pins the script printed (`pip==26.2.1 pre-commit==4.4.0
   ruff==0.16.1 mypy==2.3.0 pytest==9.1.1`). This is EIE local-setup tooling and touches no
   compatibility witness.

### C4 — cross-repo pins

| Pin | File:line | Pinned value | Admits 2.5.0 / 3.0.0? |
|---|---|---|---|
| CEG revision in EIE | EIE `tests/contracts/ceg_revision.py:14` | `c01fd5573ac584024d5e62437c9bcf6d69fe7eea` | yes: it is CEG main at 2.5.0 |
| CEG specimen provenance in EIE | EIE `tests/fixtures/ceg/plasticos.spec.provenance.json:5` | `source_commit` `c01fd557…` | yes |
| CEG specimen header in EIE | EIE `tests/fixtures/ceg/plasticos.spec.yaml:3` | `c01fd557…` | yes |
| CEG peer checkouts in EIE CI | EIE `.github/workflows/ci.yml:248,453,750`, `pr-pipeline.yml:156,285`, `l9-contract-control.yml:180` | `ref:` from `ceg_revision.py` | yes |
| EIE in CEG | CEG `tests/fixtures/test_only_packs/TEST_ONLY.json:50` | provenance note naming EIE #536 merge `6911eabc` | yes: not a gate, and `6911eabc` is an ancestor of `54654027` |
| Package dependency either way | EIE `pyproject.toml`, CEG `pyproject.toml` | none | n/a |

No pin fails to admit 3.0.0 / 2.5.0.

### Decisions resolved without escalation (CTO directive 2026-12-10, item 4)

- D1 Witness selection rule. Each repository's test files that reference the other engine
  (`\bceg\b|cognitive.engine` in EIE, `\beie\b|enrichment.inference` in CEG), plus the CI integration,
  seam and e2e jobs that load the pinned peer, plus Gate's live seam. That is broader than the pin-bound
  set, so no witness is missed for want of a narrower definition.
- D2 Service-bound witnesses (Neo4j Enterprise, Redis, Gate peers) are taken from CI runs whose logs
  record the exact revisions (`HEAD is now at c01fd55`, sibling shas `54654027`/`c01fd557`). They were
  not rebuilt in this sandbox. The CI run is the owner's own witness at the same coordinates (L9-COORD-001).
- D3 Live-seam run 48482185848 two-writer is classified as an environment fault (Neo4j start timeout,
  zero seam tests run), not a witness failure. Run 48612380691 passes that configuration at the same
  EIE and CEG revisions.
- D4 Reds outside the witness set (CEG Sonar quality gate, EIE tag SBOM job, EIE local `make setup`)
  are reported, not changed. The lane's write scope is "only where an existing compatibility witness
  fails", and none did.

Constraints found ambiguous:

- "EIE pinned to the v3.0.0 tag": `v3.0.0` is an annotated tag. The peeled commit `54654027` was used,
  and it is also EIE main HEAD at the time of the run.
- "CEG main (2.5.0)": CEG carries no `v2.5.0` tag yet. "2.5.0" is taken as `pyproject.toml` version
  2.5.0 at main `c01fd557`. If CEG-REL-TEST tags a different commit, this record no longer covers it
  until that commit's delta is re-qualified (L9-ADMISSION-001).

### Observed outside this lane's witnesses (reported, not changed)

- CEG `c01fd557`: check "SonarCloud Code Analysis" is `failure` (quality gate). That is not a compatibility witness; it belongs to the release lane CEG-REL-TEST.
- EIE `54654027`: run 48481059618 ("Docker Build & Push", push of tag `v3.0.0`) has job "Container SBOM" at `failure`; the same job passed on main's push run 48441343743. Owner: EIE release.

### Appendix — per-file results

EIE (command A):

| File | Passed | Failed | Skipped | Verdict |
|---|---|---|---|---|
| `tests/architecture/test_no_bespoke_gate_transport.py` | 17 | 0 | 0 | PASS |
| `tests/ci/test_changed_integration.py` | 45 | 0 | 0 | PASS |
| `tests/ci/test_pr_test_coverage.py` | 31 | 0 | 0 | PASS |
| `tests/ci/test_refactoring_validation_catalog.py` | 2 | 0 | 0 | PASS |
| `tests/ci/test_scan_scope.py` | 4 | 0 | 0 | PASS |
| `tests/compliance/test_architecture.py` | 11 | 0 | 0 | PASS |
| `tests/compliance/test_module_reachability.py` | 5 | 0 | 0 | PASS |
| `tests/contracts/test_audit_provenance_status.py` | 5 | 0 | 0 | PASS |
| `tests/contracts/test_contract_todos_gaps.py` | 10 | 0 | 0 | PASS |
| `tests/contracts/test_converge_sync_provenance_contract.py` | 4 | 0 | 0 | PASS |
| `tests/contracts/test_cross_engine_domain_compatibility.py` | 38 | 0 | 0 | PASS |
| `tests/contracts/test_data_model_contracts.py` | 35 | 0 | 0 | PASS |
| `tests/contracts/test_dependency_contracts.py` | 110 | 0 | 0 | PASS |
| `tests/contracts/test_domain_spec_graphonly_contract.py` | 26 | 0 | 0 | PASS |
| `tests/contracts/test_eie_native_l2_validated_row_contract.py` | 13 | 0 | 0 | PASS |
| `tests/contracts/test_enrich_request_identity.py` | 34 | 0 | 0 | PASS |
| `tests/contracts/test_enriched_childsync_reaches_graph_contract.py` | 2 | 0 | 0 | PASS |
| `tests/contracts/test_graph_sync_contract.py` | 26 | 0 | 0 | PASS |
| `tests/contracts/test_l9_org_eie_cartridge.py` | 16 | 0 | 0 | PASS |
| `tests/contracts/test_native_release_dependencies.py` | 5 | 0 | 0 | PASS |
| `tests/contracts/test_native_yaml_integrity.py` | 61 | 0 | 0 | PASS |
| `tests/contracts/test_no_domain_vocabulary.py` | 26 | 0 | 0 | PASS |
| `tests/contracts/test_observed_association_mirror_contract.py` | 6 | 0 | 0 | PASS |
| `tests/contracts/test_plasticos_0_6_0_candidate.py` | 46 | 0 | 0 | PASS |
| `tests/contracts/test_plasticos_subject_profiles.py` | 13 | 0 | 0 | PASS |
| `tests/contracts/test_side_effect_coordinator_bound.py` | 7 | 0 | 0 | PASS |
| `tests/contracts/test_sourcemap_grammar_contract.py` | 3 | 0 | 0 | PASS |
| `tests/contracts/tier2/test_confidence_companion_contract.py` | 16 | 0 | 0 | PASS |
| `tests/contracts/tier2/test_extension_keys_contract.py` | 10 | 0 | 0 | PASS |
| `tests/contracts/tier2/test_l5_guard_contract.py` | 142 | 0 | 0 | PASS |
| `tests/contracts/tier2/test_l5_guard_unproven_hint_contract.py` | 6 | 0 | 0 | PASS |
| `tests/contracts/tier2/test_n17_retraction_contract.py` | 12 | 0 | 0 | PASS |
| `tests/integration/test_cross_engine_native_release.py` | 8 | 0 | 0 | PASS |
| `tests/integration/test_live_ceg_typed_row_contract.py` | 1 | 0 | 0 | PASS |
| `tests/test_pr21_packet_router.py` | 38 | 0 | 0 | PASS |
| `tests/unit/test_audit_454_enrich_path_extension_mark.py` | 1 | 0 | 0 | PASS |
| `tests/unit/test_audit_454_extension_history_fail_closed.py` | 1 | 0 | 0 | PASS |
| `tests/unit/test_audit_454_forged_extension_mark.py` | 3 | 0 | 0 | PASS |
| `tests/unit/test_audit_454_replayed_intent_extension_mark.py` | 1 | 0 | 0 | PASS |
| `tests/unit/test_audit_459_v1_confidence_source.py` | 3 | 0 | 0 | PASS |
| `tests/unit/test_audit_466_graph_only_v2_companion.py` | 1 | 0 | 0 | PASS |
| `tests/unit/test_audit_duration_grammar.py` | 36 | 0 | 0 | PASS |
| `tests/unit/test_audit_ownership_and_assembly.py` | 15 | 0 | 0 | PASS |
| `tests/unit/test_canonical_converge_launch_contract.py` | 21 | 0 | 0 | PASS |
| `tests/unit/test_cli_input_confinement.py` | 66 | 0 | 0 | PASS |
| `tests/unit/test_converge_graph_only_field_set.py` | 30 | 0 | 0 | PASS |
| `tests/unit/test_converge_graph_sync.py` | 13 | 0 | 0 | PASS |
| `tests/unit/test_converge_v2_graph_only_field_set.py` | 12 | 0 | 0 | PASS |
| `tests/unit/test_deterministic_enrichment.py` | 24 | 0 | 0 | PASS |
| `tests/unit/test_deterministic_typed_collections.py` | 7 | 0 | 0 | PASS |
| `tests/unit/test_durable_before_completed.py` | 7 | 0 | 0 | PASS |
| `tests/unit/test_echo_guard_companion_resync.py` | 9 | 0 | 0 | PASS |
| `tests/unit/test_eie_native_e4_typed_evidence.py` | 56 | 0 | 0 | PASS |
| `tests/unit/test_eie_native_e5_generic_projection.py` | 59 | 0 | 0 | PASS |
| `tests/unit/test_eie_native_e6_observed_association.py` | 20 | 0 | 0 | PASS |
| `tests/unit/test_eie_native_e7_schema_proposal_publication.py` | 29 | 0 | 0 | PASS |
| `tests/unit/test_enrich_graph_skip.py` | 9 | 0 | 0 | PASS |
| `tests/unit/test_enriched_confidence_companion.py` | 32 | 0 | 0 | PASS |
| `tests/unit/test_enrichment_sweep.py` | 48 | 0 | 0 | PASS |
| `tests/unit/test_extension_capture_send.py` | 72 | 0 | 0 | PASS |
| `tests/unit/test_extension_completeness.py` | 20 | 0 | 0 | PASS |
| `tests/unit/test_extension_completeness_review.py` | 8 | 0 | 0 | PASS |
| `tests/unit/test_graph_inference_producer_contract.py` | 13 | 0 | 0 | PASS |
| `tests/unit/test_graph_intent_durability.py` | 33 | 0 | 0 | PASS |
| `tests/unit/test_graph_sync_outcome.py` | 28 | 0 | 0 | PASS |
| `tests/unit/test_graph_sync_settled_ack_v1.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_integration_requirement_guard.py` | 20 | 0 | 0 | PASS |
| `tests/unit/test_l5_guard.py` | 41 | 0 | 0 | PASS |
| `tests/unit/test_l5_guard_2_whole_intent.py` | 3 | 0 | 0 | PASS |
| `tests/unit/test_l5c_f1_echo_admission.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_l9_dogfood_e3_measure.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_l9_dogfood_e4_frozen.py` | 13 | 0 | 0 | PASS |
| `tests/unit/test_n15_sourcemap.py` | 69 | 0 | 0 | PASS |
| `tests/unit/test_n17_retraction_emitter.py` | 48 | 0 | 0 | PASS |
| `tests/unit/test_native_pair_artifact_security.py` | 57 | 0 | 0 | PASS |
| `tests/unit/test_observed_association_contract.py` | 42 | 0 | 0 | PASS |
| `tests/unit/test_observed_association_ingest_handler.py` | 32 | 0 | 0 | PASS |
| `tests/unit/test_observed_relationship_producer.py` | 80 | 0 | 0 | PASS |
| `tests/unit/test_orchestration_layer.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_perplexity_broad_except.py` | 19 | 0 | 0 | PASS |
| `tests/unit/test_plasticos_full_mode_two_writer.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_polymer_capability_producer.py` | 24 | 0 | 0 | PASS |
| `tests/unit/test_relationship_sync.py` | 58 | 0 | 0 | PASS |
| `tests/unit/test_relationship_withdrawal.py` | 102 | 0 | 0 | PASS |
| `tests/unit/test_retraction_rail_requirements.py` | 23 | 0 | 0 | PASS |
| `tests/unit/test_side_effect_coordinator.py` | 37 | 0 | 0 | PASS |
| `tests/unit/test_sweep_activation.py` | 26 | 0 | 0 | PASS |
| `tests/unit/test_sweep_closed_loop.py` | 9 | 0 | 0 | PASS |
| `tests/unit/test_sync_ack_a3_member_set.py` | 28 | 0 | 0 | PASS |
| `tests/unit/test_sync_ack_v1_1_classification.py` | 35 | 0 | 0 | PASS |
| `tests/unit/test_sync_ack_v1_classification.py` | 54 | 0 | 0 | PASS |
| `tests/unit/test_sync_field_set.py` | 16 | 0 | 0 | PASS |
| `tests/unit/test_sync_field_set_syncobserved.py` | 15 | 0 | 0 | PASS |
| `tests/unit/test_typed_spec_contract.py` | 38 | 0 | 0 | PASS |
| `tests/unit/test_v1_confidence_companion.py` | 15 | 0 | 0 | PASS |
| `tests/unit/test_v2_consensus_confidence_companion.py` | 10 | 0 | 0 | PASS |

CEG (command B; "Skipped" here counts the two xfails of note 1):

| File | Passed | Failed | Skipped/xfail | Verdict |
|---|---|---|---|---|
| `tests/architecture/test_seam_gate_only.py` | 57 | 0 | 0 | PASS |
| `tests/unit/test_a6_match_acceptance.py` | 11 | 0 | 0 | PASS |
| `tests/unit/test_evidence_priority.py` | 61 | 0 | 0 | PASS |
| `tests/unit/test_extension_capture.py` | 122 | 0 | 0 | PASS |
| `tests/unit/test_graph_inference_egress.py` | 10 | 0 | 0 | PASS |
| `tests/unit/test_graph_inference_handlers.py` | 30 | 0 | 0 | PASS |
| `tests/unit/test_graph_inference_trigger.py` | 33 | 0 | 0 | PASS |
| `tests/unit/test_handle_score.py` | 44 | 0 | 0 | PASS |
| `tests/unit/test_health_api.py` | 59 | 0 | 0 | PASS |
| `tests/unit/test_health_api_activation.py` | 3 | 0 | 0 | PASS |
| `tests/unit/test_health_engine.py` | 28 | 0 | 0 | PASS |
| `tests/unit/test_iso8601_duration_grammar.py` | 53 | 0 | 0 | PASS |
| `tests/unit/test_l9_org_pack_audit.py` | 60 | 0 | 2 | PASS |
| `tests/unit/test_louvain_scope_characterization.py` | 22 | 0 | 0 | PASS |
| `tests/unit/test_m2_l9_spec_audit.py` | 2 | 0 | 0 | PASS |
| `tests/unit/test_m2_p02_retraction.py` | 15 | 0 | 0 | PASS |
| `tests/unit/test_m2_p04_conflict_marker.py` | 62 | 0 | 0 | PASS |
| `tests/unit/test_m2_synthneutral_r9.py` | 5 | 0 | 0 | PASS |
| `tests/unit/test_node_app.py` | 41 | 0 | 0 | PASS |
| `tests/unit/test_obligation_key_content.py` | 39 | 0 | 0 | PASS |
| `tests/unit/test_observed_association_odoo_shape.py` | 43 | 0 | 0 | PASS |
| `tests/unit/test_pack_provenance.py` | 8 | 0 | 0 | PASS |
| `tests/unit/test_sync_provenance.py` | 24 | 0 | 0 | PASS |
| `tests/unit/test_sync_version_guard.py` | 12 | 0 | 0 | PASS |
| `tests/unit/test_sync_writer_scoped_delete.py` | 69 | 0 | 0 | PASS |
| `tests/unit/test_unlive_contract_refusal.py` | 65 | 0 | 0 | PASS |
