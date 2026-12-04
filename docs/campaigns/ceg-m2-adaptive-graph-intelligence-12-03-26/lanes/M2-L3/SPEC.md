<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l3, retraction]
owner: engine-team
status: active
/L9_META -->

# M2-L3 — joint retraction contract v1, CEG side (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decisions D1 (GO) and **D3 = JOINT**, and the **retraction wire form v1** admitted by both owners (CEG CTO accepted v1; EIE operator ruled EIE D15 "Option A (accept the amended contract)" 2026-12-03 18:51 EST). **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start. If M2-L7 (#659) merges first, merge `origin/main` into the branch (no rebase) and resolve within this lane's paths.
**Inputs:** `CENSUS.md` M2-P02 (F8/F9), M2-L1 characterization `test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback`.

## Contract v1 (as admitted)

**Half A — CEG → EIE (`graph-inference-result`).** When a finding CEG previously had `accepted` loses all support (premise superseded, or the rule no longer fires), CEG sends one element in `inference_outputs`:
`{"entity_id", "field", "rule", "op": "retract", "value": null, "retracts_key": "<wire_key of the accepted emission>", "reason": "premise_superseded" | "rule_revision_changed", "confidence": 1.0, "provenance": "inference"}`.
Elements without `op` keep today's meaning (`assert`). Idempotency as today (chained content key; retry reuses its key; `partial` not resent). CEG retracts only a finding it previously had `accepted`; never a value it never emitted; never observed data. EIE auto-withdraws only values derived purely from the retracted finding (EIE's side).

**Half B — EIE → CEG (node sync row).** A row with `line_provenance: "enriched"`, `sync_version` above the stored one, and `withdrawn_fields: [<field>, ...]` removes the stored value of each listed field **only if** its stored `F_provenance` is `enriched`. A stored `observed` value is left untouched and reported as `withdrawal_not_applicable_observed` in the sync ack; a listed field that is not provenance-governed refuses the row (`withdrawal_field_not_governed`). No null-means-clear: every unlisted field keeps G5 no-clear. The withdrawal advances the field's provenance/version record; nothing observed is cleared.

## Objective

1. **Half A** behind `graph_inference_retraction_enabled` (default **False**): flip the M2-L1 F9 characterization. The obligation records the retraction (new decision `retract`, distinct stored fields; `accepted_*` cleared only after the retraction is accepted by EIE's intake), the recording Gate double receives exactly one retract element with the right `retracts_key`, and a replay sends nothing more.
2. **Half B** behind `sync_enriched_withdrawal_enabled` (default **False**; requires `sync_provenance_precedence_enabled`, refuses to start otherwise): flip the F8 characterization — after the withdrawal the enriched `region` is gone, ranking follows (the candidate no longer gains from it), and an observed value is never removed.
3. **L3-x (auditor-found #657 gap):** the stage counters gain graph-application `synced` and `stale` per tenant under `graph_inference_stage_counters_enabled`, plus `withdrawn` / `withdrawal_not_applicable_observed` under Half B.
4. With both flags off, every response, Cypher statement, key and emission is byte-identical to `main`.

## Write paths

- `engine/feedback/graph_inference_trigger.py`, `engine/gate_egress.py` (`build_inference_outputs` accepts the retract element shape only)
- `engine/sync/generator.py`, `engine/sync/row_contract.py`, `engine/handlers.py` (`handle_sync` apply/ack only; signatures unchanged)
- `engine/state.py` (counter keys), `engine/config/settings.py` (two flags + start-up dependency check), `docs/FEATURE_GATES.md` (one section)
- `tests/unit/test_m2_p02_*.py`, `tests/integration/m2_retraction/**` (new); the M2-L1 characterization test in `tests/integration/m2_first_proof/` may gain a flag-on sibling — the flag-off characterization stays and must still pass unchanged
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L3/**` (`SPEC.md` byte-for-byte, `EVIDENCE.md`)

Read-only: `engine/config/schema.py` (no DomainSpec schema change: `withdrawn_fields` is a row-level wire key admitted by the row contract, not a pack declaration — if that proves impossible, stop with a `CTO-QUESTION`), `engine/boot.py`, `chassis/**`, packs, `CENSUS.md`, EIE, Gate.

## Acceptance

- L3-1 (Half A): `test_p02_accepted_finding_losing_support_emits_one_retraction_under_the_flag` — real Neo4j, recording Gate double: exactly one element `op: retract` with `entity_id`, `field`, `rule`, `retracts_key` = the accepted emission's wire key and the right `reason`; replay and identical resync send nothing more; a never-accepted finding and an observed value produce no retraction.
- L3-2 (Half B): `test_p02_enriched_withdrawal_removes_only_the_enriched_value_and_ranking_follows` — enriched `region` removed, ranking reverts in the independently computed direction; an observed `region` listed in `withdrawn_fields` is untouched and reported `withdrawal_not_applicable_observed`; a lower `sync_version` is refused `stale_sync_version` with nothing written; an ungoverned field refuses the row `withdrawal_field_not_governed`.
- L3-3: the M2-L1 flag-off characterization `test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback` passes unchanged at the lane head.
- L3-4: both flags off ⇒ byte-identical Cypher, responses, keys and emissions (tests); `sync_enriched_withdrawal_enabled` on without precedence refuses start-up; existing sync, provenance, stale-guard, obligation and inference suites pass unchanged, named by id.
- L3-5 (L3-x): `synced` / `stale` (and Half B `withdrawn` / `withdrawal_not_applicable_observed`) counted per tenant under the stage-counter flag; flag-off health unchanged.
- L3-6: `EVIDENCE.md` maps F8/F9 to the new tests, cites contract v1 and both rulings, states what is not claimed (EIE emitting `withdrawn_fields`, EIE auto-withdraw, the rail) and lists the rail hand-off for EIE's lane.
- L3-7: flags documented; no default changed; nothing skipped, xfailed or weakened; `make validate` and `make check` pass.
