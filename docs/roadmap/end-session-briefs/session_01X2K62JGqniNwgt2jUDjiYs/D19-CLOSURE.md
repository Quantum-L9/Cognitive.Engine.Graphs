<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [roadmap, end-session-brief, eie-ceg-conv, d19, closure]
owner: engine-team
status: active
/L9_META -->

# D19 closure: domain-neutral dogfooding experiment CLOSED (2026-12-08)

> Corrections of 2026-12-09 (CEG main `19423dc`, EIE main `2238de1`, read from GitHub). Statements that `main` has since made false carry an inline **Update 2026-12-09** note; the original 2026-12-08 text is kept beside it.

**Decision.** D19 is **SETTLED = A** by the operator on 2026-12-08, relayed by master CTO
`session_01X2K62Fs9h9Pq28LecUkEFs`. The operator's words, verbatim: "D19 = A. Close the domain-neutral dogfooding
experiment on its measured negative result. Preserve all reusable capabilities, evidence, decisions and
remaining obligations." … "Preserve the existing halt; do not restart implementation campaigns."

**Closed campaigns.**
- EIE `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/` (Quantum-L9/Enrichment.Inference.Engine)
- CEG `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/` (Quantum-L9/Cognitive.Engine.Graphs)

**Measured negative result (preserved as-is).** S4-R (CEG #695, `lanes/VERIFY/S4R-RESULT.md`) gave 14-question
medians of 0.927 / 0.984 / 0.927 / 0.940 and a token ratio iii/i of 0.98×, against the required ≤ 0.70×.
Hypothesis H-R is **refuted**. This was the last measurement on question set Q. S5 was never admitted. No scoring
change and no weakened acceptance may be used later to turn this result positive.

**EIE and CEG are the last repositories to be dogfooded.** This is a settled operator decision of 2026-12-08,
relayed by the master. The operator's words, verbatim: "https://github.com/Quantum-L9/Enrichment.Inference.Engine and
https://github.com/Quantum-L9/Cognitive.Engine.Graphs are last ones to get dog fooded based on the results. Note
that". On the measured negative result, no further domain-neutral dogfooding campaign is to be opened elsewhere.

**No successor campaign is opened by this closure.** The successors in this file are named, not launched. The
operator halt [M-163] stands.

## Preserved reusable capabilities (all on main, flag-gated where noted)

| Capability | Repo | Where | Flag / state |
|---|---|---|---|
| Observed-association rail | EIE | #543 `e2cda8c0`; `app/services/crm/observed_association_core.py`, `app/engines/observed_association_ingest.py`, `tests/integration/test_observed_association_ingest_rail.py` | synthetic proof |
| Observed-association (CEG side) | CEG | `observed_association_required` (`engine/config/settings.py` ~742) | flag |
| Conflict-marker rail | EIE + CEG | EIE #549 `4249e2ad` (`rail.py` `c_conflict_marker_v1`); CEG `sync_conflict_marker_enabled`, `match_consumer_conflicting_evidence_enabled` | flags |
| Relationship-evidence withdrawal | EIE + CEG | EIE #548 `9e6562f3` (`app/engines/relationship_withdrawal_wire.py`, `app/services/relationship_evidence_ledger.py`); CEG #666 `2760b2f`, #712, #713, #716, #720 (`engine/utils/withdrawn_edges.py`) | `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`; CEG `relationship_withdrawal_enabled`, `withdrawn_edges_excluded_enabled` |
| Retraction (engine) | EIE + CEG | EIE `app/engines/retraction_wire.py`; CEG `graph_inference_retraction_enabled` (`graph_inference_trigger.py` ~525-560) | flags; the rail case #566 is still red (remediation obligation). **Update 2026-12-09:** repaired by EIE #570 (`e1af76a`). |
| Observation-as-premise | EIE | #559; `app/engines/convergence/observation_premises.py` | `L9_OBSERVATION_PREMISES_ENABLED` |
| Generic field reference `value_from` | EIE | #561, #562 | `L9_RULE_FIELD_REFERENCES_ENABLED` |
| Cartridge schema export and validation | EIE | #563; `tools/cartridge_contract.py`, `docs/contracts/cartridge/eie-cartridge.schema.json`, `tests/contracts/test_cartridge_schema_contract.py` | on |
| Activation-profile witness | CEG | `tests/integration/test_match_intelligence_profile.py` (11 flags combined) | partial coverage (see the register). **Update 2026-12-09:** extended by CEG #743. |
| DomainSpec supply chain WS-A/WS-B/F4 | CEG | #711, #714, #718, #719 | on |

## Preserved evidence

- CEG S4-R result: #695, `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-RESULT.md`.
- CEG campaign directory `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/`, plus the handoff PR #735 (`978b9840c5`).
- EIE `CLOSEOUT.md`, `DECISIONS.md`, `SUCCESSOR-ACQUISITION-COMPILATION.md` in
  `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/` (merged by #564 `a5fd64ca`).
- EIE III–IV consolidated pack #535 (`3529aac9cc`, unadmitted, OD-9).

## Preserved decisions

- CEG D1–D19: the #735 `HANDOFF.md` ledger is the only durable copy; the live `decisions.json` was never committed.
  **Merging #735 preserves it** (it is green, docs only). D19 is now SETTLED = A.
- EIE decisions: `DECISIONS.md` (#564).
- CEG #703 (S5) stays unmerged. It closes under D19 = A, and its two findings (`l9-org-s5` has no `match:read` grant;
  `_untenanted` has an `assert` side effect) should be recorded in the close comment. **Update 2026-12-09:** #703 was closed unmerged on
  2026-12-08T22:15:54Z with a D19 = A close comment.

## Remaining obligations (owners; see `DECISION-REGISTER.md`)

| Obligation | Owner |
|---|---|
| Fix CEG main Deep plan red: `test_a20` asserts the pre-#707 contract | CEG CTO successor (register B1). **Update 2026-12-09:** done, CEG #749; Deep plan not yet re-run at a later head. |
| Fix EIE #566 RV-5 retraction rail | EIE CTO successor (register B2). **Update 2026-12-09:** done, EIE #570. |
| Merge #735 (the ledger) | master CTO / operator merge authority |
| Close #703 with its findings | CEG CTO successor (needs closing permission). **Update 2026-12-09:** done, closed 2026-12-08T22:15:54Z. |
| Every other remediation, decision and dependency | as assigned in `DECISION-REGISTER.md` |

## Named successors (not launched)

1. **EIE-CEG remediation**: register section B, P0 first.
2. **CEG domain-general intelligence**: recovery-loop health, combined profile, withdrawn-reader coverage,
   breaker evidence (handoff lanes 3–8). **Update 2026-12-09:** lanes 3–8 merged as CEG #741, #742/#748, #743, #744, #745, #747.
3. **EIE L9 positive witness**: only after Q-R1VOCAB and Q-CRITERIA are settled (register section C).
4. **Compiler two-native-derivatives integration**: CTO-COMPILER owns the compiler side.
