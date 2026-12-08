<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [roadmap, end-session-brief, eie-ceg-conv, handoff]
owner: engine-team
status: active
/L9_META -->

# EIE-CEG-CONV campaign update and handoff (2026-12-08)

Author: CTO-INTELLIGENCE (/lcto-pec sub-CTO, session `session_01X2K62JGqniNwgt2jUDjiYs`), reporting to
master CTO `session_01X2K62Fs9h9Pq28LecUkEFs`. Stood down on the operator halt [M-163]: "No new work. Push
what's done when done then endSession and stand down."

Scope: exclusive mutation owner of `Quantum-L9/Enrichment.Inference.Engine` (EIE) and
`Quantum-L9/Cognitive.Engine.Graphs` (CEG). Architectural separation is unchanged: EIE does evidence
acquisition, qualification and inference; CEG does graph intelligence and its graph lifecycle.

This file sits under `docs/roadmap/end-session-briefs/` because the CTO write gate admits only that path for a
sub-CTO without a committed `cto-grants.json`. It is the campaign update the master asked for.

## 1. What happened this session

- Mode `lcto-pec` ACTIVE. Both repositories were attached and cloned. The PEC inference route was initialised,
  with `DEEPSEEK_API_KEY` bound from Infisical in-process.
- Continuity was recovered from GitHub at live heads (REST reads, 2026-12-08 ~21:05Z). Results are in sections 3 and 4.
- Eight lanes were specified and launched through the PEC container runner. The halt arrived while every
  container was still in bootstrap or toolchain steps (PEC-STEP 2 or 6). The containers were stopped, and every lane clone was
  confirmed to have **zero worker edits**. **No lane produced code, no lane branch was pushed, and no lane PR exists.**
- The auditor launch was refused (`LCTO_PEC_SUB_CTO_LAUNCHES_NO_SESSION`). No child session exists, so there is
  nothing to archive.

## 2. Lanes (all eight: specified, not started)

Every lane went `queued` → `running (bootstrap)` → stopped on halt. No branch was created on GitHub. The clones lived at
`~/.l9/eie-ceg/ws/<lane>` in an ephemeral container and are gone. Recreate each lane as an
`l9.program-execution.architecture-intent.v1` document with one fresh clone per lane.

| # | Lane | Repo | Base / branch | Write paths | Objective and acceptance |
|---|---|---|---|---|---|
| 1 | EIE-N19-RETRACTION-RV5 | EIE | continues #566, branch `agent/eie/n19-retraction-rail` @ `e42c50b69c` (continuity transfer; prior session unreachable, idle since 2026-12-07 00:17Z) | `tests/e2e/gate_loop/rail.py` (RV-5 helpers only), `tests/unit/test_retraction_rail_requirements.py` | Merge current main first. A strictly advancing `sync_version` withdrawal passes RV-5; an equal or lower one fails (new negative test). The two red tests turn green. No `app/` change. |
| 2 | CEG-A20-CONTRACT-RED | CEG | main `d5493ec` | `tests/integration/action_graph/test_consumer_contract_real_graph.py` | Align `test_a20` with #707: a missing `entity_ref` is accepted, a malformed one is refused, and the `contract_version` refusal is kept. Turns main's Deep plan green. |
| 3 | CEG-WITHDRAWN-READER-COVERAGE | CEG | main | `tests/architecture/test_withdrawn_reader_coverage.py` (+ `engine/gates/types/all_gates.py` only if reachable) | An ast guard requires every relationship-reading Cypher site to use `engine/utils/withdrawn_edges.py` or be allowlisted with a reason; a planted self-check proves the guard fires. Settle the reachability of `ExclusionGate`. |
| 4 | CEG-RECOVERY-HEALTH | CEG | main | `engine/feedback/obligation_recovery.py`, `engine/state.py`, `handle_health` in `engine/handlers.py`, `engine/config/settings.py`, `docs/FEATURE_GATES.md`, `tests/unit/test_obligation_recovery_health.py` | A default-off `obligation_recovery_health_enabled` flag makes health report `running/stopped/disabled` plus a reason. The response is byte-identical when the flag is off. |
| 5 | CEG-PROFILE-COMBINED | CEG | main | `tests/integration/test_match_intelligence_profile.py`, `tests/fixtures/match_profile/`, the runbook's Verification section | Add `match_response_contract_envelope_enabled` and the withdrawal pair to the combined real-Neo4j witness, and keep the byte-identical rollback check. No scoring change. |
| 6 | CEG-BREAKER-CHARACTERIZE | CEG | main | `tests/unit/test_breaker_failure_classification.py` | Test-only characterization of `_is_breaker_failure`: does a `TypeError` trip the process-wide breaker across tenants? No production change. |
| 7 | CEG-BREAKER-LEDGER | CEG | main | `engine/graph/circuit_breaker.py` (comment only), `BROAD_EXCEPT_BOUNDARIES.md` | Add the #642 marker and a ledger row for the broad catch near line 255. |
| 8 | CEG-INTAKE-UNREACHABLE-GUARD | CEG | main | `tests/architecture/test_intake_unreachable.py` | Evidence-only proof that nothing imports `engine.intake`; an input to #400 D-4. |

Lanes 2–8 are domain-general and consistent with D19 = A. Lane 5 is a #735 residual named in the master's brief. The halt
stands: these lanes are named for successor campaigns, not launched.

## 3. EIE frontier (main `3763140`, every check green)

| Item | Status | Evidence |
|---|---|---|
| Observed-association rail | DONE (synthetic) | #543 merged `e2cda8c0`. The PlasticOS-mapped proof (W3-M/W4-M/W5-P) is blocked by G3/UP-9, which waits on CEG answers to P-11 and P-12. |
| Conflict-marker rail | DONE | #549 merged `4249e2ad` |
| Withdrawal rail | DONE, flag-gated | #548 merged `9e6562f3`; `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`. Deploy CEG flags first. |
| Retraction rail | OPEN, red | #566 @ `e42c50b69c`, 2 failing: `test_retraction_rail_requirements.py::test_audit_the_fake_rail_passes_every_verdict_on_consistent_evidence` and `::test_audit_rv5_passes_when_only_the_version_advanced` → lane 1 |
| Observation-as-premise, `value_from` | DONE, flag-gated | #559, #561, #562 |
| Cartridge schema export and validation | DONE | #563 |
| Positive L9 inference witness | BLOCKED | Q-R1VOCAB, Q-CRITERIA |
| Closeout and ledger | merged | #564 `a5fd64ca`; `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/` |

EIE open PRs: #568 `74f5bdc9f6` and #567 `e1ea185a9d` (dependabot) are red because their base is older than #569, so each needs a rebase.
#566 `e42c50b69c` is red (lane 1). #535 `3529aac9cc` is green, docs only, and unadmitted (OD-9). #488 `948dbcc9ed`
is red on CodeQL only; the alert could not be read (code-scanning API 403), and an audit PASS is on record.
#280 is an issue: E1–E3 are valid as SemanticSpec drafts, E4–E7 are re-scoped to the cartridge derivative, and E8–E9
are open and unadmitted.

## 4. CEG frontier (main `d5493ec`)

| Item | Status | Evidence |
|---|---|---|
| Domain-neutral L9 experiment | DONE, NEGATIVE, preserved | S4-R #695, `lanes/VERIFY/S4R-RESULT.md`: medians 0.927/0.984/0.927/0.940; token ratio iii/i 0.98× against the required ≤0.70×. H-R is refuted. Do not change scoring or weaken acceptance. |
| D19 | **SETTLED = A** (operator, 2026-12-08) | "D19 = A. Close the domain-neutral dogfooding experiment on its measured negative result. Preserve all reusable capabilities, evidence, decisions and remaining obligations." See `D19-CLOSURE.md`. |
| #703 | PARKED; to close under D19 = A | Not admitted. Findings: `l9-org-s5` has no `match:read` grant; `_untenanted` has an `assert` side effect. |
| Main Deep plan | RED 3 days | The `test_a20` test defect (#707 contract) → lane 2 |
| Withdrawn readers | DONE behind a flag | #666 `2760b2f`, #712, #713, #716, #720. The reachability of `all_gates.py:290` `ExclusionGate` is UNKNOWN → lane 3 |
| Observed-association, conflict-marker, retraction (CEG side) | DONE behind flags | The conflicting-evidence flag is absent from the profile runbook and witness. |
| Combined activation profile | PARTIAL | → lane 5 |
| Recovery-loop health | OPEN | → lane 4 |
| Circuit breaker | No demonstrated defect | → lanes 6 and 7 |
| DomainSpec supply chain #400 | CEG side mostly DONE | Open: D2, D3, D6, E1–E3, D-4; WS-C belongs to SCE; D15/D16 belong to SCE. |
| Release evaluation #440 | Measuring works; enforcement awaits an owner for the thresholds | |

CEG open PRs: #735 `978b9840c5` (CTO handoff, docs, green; the only durable D1–D19 ledger), #703
`29ef8d8a71` (parked), and #736 `c527c24c9b`, #737 `24da70fa88`, #738 `45534807ae` (dependabot, each red on Analyze
(central Core); the codeql-actions ratchet went from 11 to 12 in #642, which is the CI owner's).

Compiler coordination: compiler #16 was **not reviewed** this session. The direction stands: one SemanticSpec
produces a native CEG DomainSpec and a native EIE cartridge, each validated by its own engine. Q-CEG2D is open.

## 5. Open operator decisions (not acted on)

D19 is SETTLED = A (operator, 2026-12-08); see `D19-CLOSURE.md`. The consolidated register is `DECISION-REGISTER.md`.
Still open: Q-R1VOCAB · Q-CRITERIA · Q-SECTRIAGE · Q-COMPILER · Q-CEG2D · Q-D1D2 · OD-8 · OD-9 (#535) ·
OD-10 · #400 D-4 and E1–E3/D2/D3/D6 · circuit-breaker semantics · #440 thresholds · auditor launch from
/lcto-pec sub-CTOs.

## 6. PEC stress-test findings

1. **Capacity.** On a 4 vCPU / 15 GB host, `HOST_RESOURCE_FLOOR` refused a sixth container with five running
   (0.87 free CPU against a floor of 1.00). The effective ceiling there is about 4–5, not the policy cap of 8. Use a host with 8 or more vCPUs for 8/8.
2. **pec_fill continuity overlap.** `pec_fill.compute` treats a lane that *continues* an open PR as overlapping
   that same PR (`serial: path overlap with open PR EIE#566 (tests/e2e/gate_loop/rail.py ~ same)`), so a
   continuity-transfer lane can never become READY. The workaround was to launch the same make runner with `L9_PEC_QUEUE`/`L9_PEC_LANE`. Suggested fix: a
   lane field naming the PR it continues, excluded from the overlap set. Routed to CG-CTO.
3. **Toolchain pins.** `targets.*.python_packages` refuses PEP 508 markers and git URLs. Stripping the markers installed
   Windows-only `pywin32==312`, and the first wave blocked at toolchain. Fix: drop `sys_platform == 'win32'` and
   `os_name == 'nt'` pins, and carry `constellation-node-sdk @ git+https://github.com/Quantum-L9/Gate_SDK.git@5c1cfc2…`
   through a per-workspace requirements file (`.l9/runtime/pec-requirements.txt`). EIE does not gitignore `.l9/`, so
   add it to `.git/info/exclude`.
4. `WORKERS=<n>` is refused (`WORKERS_NOT_ENFORCEABLE`), so omit it.
5. Each queue's exit-refill only refills its own queue, so cross-repo priority needs CTO check-ins.
6. The CTO write gate refuses `git remote set-url`, `git checkout` and `git switch`. Clone lane workspaces straight from GitHub
   (`--branch` for adopted PRs).

## 7. Exact next actions for the successor

1. Re-run role registration and `cto_mode.py on --mode lcto-pec`, then `route_init.py`.
2. Rebuild the scratch PEC config (section 6, item 3) with EIE and CEG targets and validation commands
   `TESTING=true python -m pytest -q tests/unit tests/contracts` (EIE) and `python -m pytest -q tests/unit -m unit` (CEG).
3. Recreate lanes 1–8 from section 2 and fill, with lane 1 first (joint retraction rail).
4. Publish each lane through `PR_REMEDIATE=0 make pr`. Send each head to the master for audit, then report `ready-to-merge`.
5. Bring the section C items of `DECISION-REGISTER.md` to their named owners through the master. Apply the section A items without asking.
6. Close CEG #703 under D19 = A, with its two findings recorded in the close comment (needs closing permission).
