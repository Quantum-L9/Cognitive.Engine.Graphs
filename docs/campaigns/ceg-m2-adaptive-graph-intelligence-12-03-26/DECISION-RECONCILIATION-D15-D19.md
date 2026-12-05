<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, decisions, reconciliation, eie]
owner: engine-team
status: active
/L9_META -->

# Decision reconciliation: EIE D15–D19 across CEG and EIE

One bounded reconciliation, issued under CTO ASSIGN RECON (2026-12-04) after operator decision
**D10 = B** (EIE D16 was never ruled). It is read-only for EIE. Nothing here rules a decision: it
records what each citation claims and whether an authoritative record exists.

## Coordinates

| Repository | Revision read |
|---|---|
| CEG `Quantum-L9/Cognitive.Engine.Graphs` | `main` @ `290e58ab`; open PR #666 @ `1667ab5f` |
| EIE `Quantum-L9/Enrichment.Inference.Engine` | `main` @ `3c58141`; head refs of PRs #530–#553 (#544 @ `ad0ea18`, #548 @ `5b9e1fd`, #549 @ `78871f2`, #535 @ `3529aac`) |

EIE was read through anonymous git only. The REST API was not available for EIE in this
session, so whether each EIE PR is open, merged or closed is **UNKNOWN** here. The EIE campaign
census calls #544 merged and #548 open (EIE `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/CENSUS.md:38`).

Records searched:
- EIE `docs/campaigns/eie-capability-realization-ii-12-03-26/decisions.json`. The ledger holds D1–D13 and stops at D13.
- EIE `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/DECISIONS.md` OD-6 (line 31). It says D14 and D15–D19 are cited but not recorded.
- The EIE governed CTO ledger `.l9/cto-mode/decisions.json` (named at EIE `DECISIONS.md:3`). It is not committed, so it could not be read.
- CEG tracked `.l9/`. It holds no decision records.
- CEG campaign docs.

**Namespace collision.** CEG campaign `last-mile-11-30-26` has its own D15–D19 (A1.1 writer map, observed companion and watermark, L10 storage, ack v1.1). They are recorded in `docs/campaigns/last-mile-11-30-26/DECISIONS.md:57-92`. CEG `engine/sync/row_contract.py:172` ("D19") cites that ledger. Those decisions are out of scope. Every D15–D19 below means **EIE's** ledger. EIE #535 (`OPERATOR_DECISIONS.md:20`, `PHASE0_REBIND.md:58`) also plans to start a III/IV ledger "at `D15`", which would be a third use of these ids.

## Summary

| Decision | Subject | Class |
|---|---|---|
| D15 | Joint retraction contract v1 (CEG M2-L3, EIE N17) | **RULED-NOT-RECORDED**: ruled per the EIE CTO attestation; not in any ledger; EIE `v1` ↔ CEG "Option A" mapping UNKNOWN |
| D16 | Joint conflict carrier contract v1 (CEG M2-L5B, EIE N20) | **RULED-NOT-RECORDED**: never ruled (operator D10 = B) |
| D17 | none found | **NEVER ASKED** (EIE CTO attestation: "NEVER ASKED / UNKNOWN") |
| D18 | none found | **NEVER ASKED** (EIE CTO attestation: "NEVER ASKED / UNKNOWN") |
| D19 | Joint relationship-evidence withdrawal v1 (CEG M2-L9 / #666, EIE N21 / #548) | **RULED-NOT-RECORDED**: never ruled (operator D8 = B) |

## D15: joint retraction contract v1

**Record:** none. Not in EIE `decisions.json` (the ledger stops at D13). EIE OD-6 lists D15 as unrecorded. No CEG record exists.

**What the citations claim:** the EIE operator ruled D15 "Option A (accept the amended contract)" on 2026-12-03 at 18:51 EST, admitting retraction v1 on the EIE side. EIE records the answer key as `v1`, CEG as `Option A`; the citations agree on the time.

| Repository | Citation | Claim |
|---|---|---|
| CEG main | `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md:49` | D3 row: "The EIE operator accepted it as EIE D15, 'Option A …', 2026-12-03 18:51 EST" |
| CEG main | `…/lanes/M2-CLOSE/SPEC.md:29` | "EIE D15 accepted it 2026-12-03 18:51 EST" |
| CEG main | `…/lanes/M2-L3/SPEC.md:13` | retraction wire form v1 "admitted by both owners", EIE D15 "Option A" |
| CEG main | `…/lanes/M2-L3/EVIDENCE.md:14-17` | "admitted by both owners", EIE D15 ruled "Option A" |
| CEG main | `docs/FEATURE_GATES.md:280` (also in #666) | "admitted by the CEG CTO and by the EIE operator, EIE D15 'Option A'" |
| EIE main | `CHANGELOG.md:139` | "Joint retraction v1, EIE half (lane N17, decision D15 v1)" |
| EIE main | `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N17_RETRACTION_EMITTER.md:3` | "Operator decision D15 v1 (2026-12-03 18:51 EST)" |
| EIE main | `app/core/config.py:190`, `app/engines/retraction_wire.py:1`, `docs/contracts/config/env-contract.yaml:160`, `docs/contracts/data/graph_return_intake.md:144`, `docs/contracts/data/graph_sync_intents.md:872`, `migrations/versions/007_graph_retraction.py:1`, `tests/contracts/tier2/test_n17_retraction_contract.py:1`, `tests/unit/test_n17_retraction_emitter.py:1` | label N17 as "D15" / "operator decision D15 v1" |

**Class: UNRESOLVED.** The citations are specific, but no authoritative record exists, and no operator ruling on D15 is known to this lane. The CEG claims were not rewritten here: the brief scopes Part 1 to D16.

## D16: joint conflict carrier contract v1

**Record:** none in EIE `decisions.json`. EIE OD-6 lists D16 as unrecorded. No CEG record exists.

**Known ruling:** none. Operator **D10 = B** (2026-12-04): EIE D16 was never ruled.

**What the citations claim:** EIE D16 = A, the operator ruled A on 2026-12-04 at about 22:40 EST, and contract v1 is admitted on both sides.

| Repository | Citation | Claim | Disposition |
|---|---|---|---|
| CEG main | `…/lanes/M2-L5B/SPEC.md:13` | "EIE D16 ruled A (2026-12-04 ~22:40 EST); contract v1 admitted on both sides" | **corrected in this PR** |
| CEG main | `…/lanes/M2-L5B/SPEC.md:20` | heading "Contract v1 (admitted: …; EIE D16 = A)" | **corrected in this PR** |
| CEG main | `…/lanes/M2-L5B/EVIDENCE.md:18-19` | contract v1 "admitted on both sides" | **corrected in this PR** |
| CEG main | `…/lanes/M2-L5B/EVIDENCE.md:22` | "EIE D16 = A (2026-12-04): admits contract v1 on the EIE side" | **corrected in this PR** |
| CEG main | `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:42` | "EIE D16 = A (M2-L5B/EVIDENCE.md:6)" | **corrected in this PR** |
| CEG main | `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/CENSUS.md:151` | conflict carrier "settled both sides" | **corrected in this PR** |
| CEG main | `docs/FEATURE_GATES.md:220` | "EIE D16 = A" | **not edited**: #666 also modifies this file |
| CEG main | `engine/config/settings.py:1365`, `engine/sync/row_contract.py:196` (comments) | "EIE D16 = A" | not edited: code is out of scope |
| CEG main | `tests/unit/test_m2_p04_conflict_marker.py:14` (docstring) | "EIE D16 = A" | not edited: tests are out of scope |
| CEG main | `…/CLOSE.md:51`, `:91`; `…/CENSUS.md:306`, `:586`; `…/lanes/M2-CLOSE/SPEC.md:29`, `:35`; dogfood `CENSUS.md:53` | "pending EIE D16" | consistent with D10 = B; no change |
| EIE main | `CHANGELOG.md:152` | "Joint conflict carrier v1, EIE half (lane N20, decision D16 A)" | EIE CTO item |
| EIE main | `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N20_CONFLICT_MARKER.md:1`, `:5` | "Contract (operator ruling D16 A, 2026-12-04; CEG agrees)" | EIE CTO item |
| EIE main | `app/core/config.py:197`, `app/engines/packet_router.py:1770`, `app/engines/sync_field_set.py:76`, `docs/contracts/config/env-contract.yaml:168`, `tests/contracts/tier2/test_n20_conflict_marker_contract.py:1`, `tests/unit/test_n20_conflict_marker.py:1` | "D16 A" / "operator ruling D16 A" | EIE CTO item |
| EIE #549 | `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N22_CONFLICT_MARKER_RAIL.md:1`, `tests/e2e/gate_loop/rail.py:3653`, `tests/e2e/gate_loop/test_rail_harness.py:1770`, `tests/e2e/gate_loop/cartridges/synthneutral/spec.yaml:79` | "D16" (as a label, no answer) | EIE CTO item: keep the label, claim no ruling |

**Class: RULED-NOT-RECORDED** (ruling known: never ruled). What stands is the CEG side of contract v1, accepted by the CEG CTO, and the CEG implementation, verified by `lanes/M2-L5B/EVIDENCE.md` (#664). Joint admission is pending authoritative confirmation.

## D17 and D18

**Record:** none. **Citations:** no EIE-ledger D17 or D18 appears in CEG main, CEG #666, EIE main, or any EIE PR head #530–#553. EIE `CENSUS.md:38` and OD-6 name the range "D15–D19" as cited, but neither id is cited individually. CEG `D17`/`D18` hits belong to `last-mile-11-30-26` (see the namespace collision note above).

**Class: UNRESOLVED.** It is not known whether these ids were ever asked.

## D19: joint relationship-evidence withdrawal v1

**Record:** none in EIE `decisions.json`. EIE OD-6 lists D19 as unrecorded. No CEG record exists.

**Known ruling:** none. Operator **D8 = B**: EIE D19 was never ruled.

**What the citations claim:** D19 = A on 2026-12-04, at about 23:00 EST according to the claim PR #666 carried earlier.

| Repository | Citation | Claim | Disposition |
|---|---|---|---|
| CEG #666 | `…/lanes/M2-L9/SPEC.md:13-16` @ `1667ab5f` | joint admission "not yet recorded"; CEG side only | already consistent |
| CEG #666 | `tests/unit/test_m2_l9_spec_audit.py:15-17`, `:39`, `:51-52` | auditor guard: refuses "admitted on both sides" or "D19 = A" without a record | guard, consistent |
| CEG main | `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2/LOWER-RECEIPT.md:65-67`; `…/lanes/S2/AUDIT.md:87`; `…/lanes/S3/RESULT.md:49`; `tests/unit/test_l9_org_pack_audit.py:297-314` | record the earlier #666 "D19 = A" claim as contested; DQ-3 lowered undecided | consistent with D8 = B; no change |
| EIE main | `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/CENSUS.md:18` | "#548 … N21 relationship withdrawal (D19 A)" | EIE CTO item |
| EIE #548 | `CHANGELOG.md:14`, `app/core/config.py:250`, `app/engines/observed_association_ingest.py:35`, `app/engines/packet_router.py:1934`, `app/engines/relationship_withdrawal_wire.py:1`, `app/services/crm/observed_association_core.py:25`, `:81`, `:471`, `app/services/relationship_evidence_ledger.py:3`, `:23`, `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N21_RELATIONSHIP_WITHDRAWAL.md:7`, `docs/contracts/config/env-contract.yaml:168`, `docs/contracts/dependencies/constellation-gate.yaml:79`, `docs/contracts/observed-association-ingest.md:191`, `migrations/versions/008_relationship_evidence_ledger.py:1`, `tests/contracts/test_relationship_withdrawal_contract.py:1`, `tests/unit/test_relationship_withdrawal.py:1` | "operator decision D19 A (2026-12-04)" | EIE CTO item |

**Class: RULED-NOT-RECORDED** (ruling known: never ruled).

## Items for the EIE CTO (not done here; this lane never writes EIE)

1. D16: correct the "D16 A" / "operator ruling D16 A … CEG agrees" claims on EIE main listed above. Keep the N20 implementation and evidence; state that joint admission is pending authoritative confirmation (operator D10 = B).
2. D19: correct the "D19 A" claims on EIE main `CENSUS.md:18` and across #548 before it merges (operator D8 = B).
   That includes the #548 pull request title, which carries "(D19 A)" and would enter EIE's history on merge.
   This session could not read EIE PR titles over REST. The RECON audit (H1, on this PR) reports the title.
3. D15: record D15 in `decisions.json` with the operator's verbatim answer once confirmed, and reconcile the EIE `v1` answer key with CEG's `Option A`.
4. OD-6: when recording, avoid reusing D15+ for the #535 III/IV ledger (EIE `PHASE0_REBIND.md:58`).

## Items for CEG outside this PR

- `docs/FEATURE_GATES.md:220`: correct it with, or after, #666, which also modifies the file.
- `engine/config/settings.py:1365`, `engine/sync/row_contract.py:196`, `tests/unit/test_m2_p04_conflict_marker.py:14`: comment and docstring claims "EIE D16 = A". They need a code-scoped lane.
- The D15 claims listed under D15 wait on question 1 below.

## EIE CTO attestation (2026-12-04, 6:51 PM ET)

**Source:** EIE dogfood CTO session `session_017xwbxytQWLeJ4JTAqPtu8n`, relayed by the CEG CTO (RECON-2). It is based on a git grep of EIE `origin/main` and EIE records only.

**Scope:** the attestation comes from the dogfood CTO, not from the Realization campaign. That lane's author may hold records outside the tree.

| Decision | Attested class | Basis |
|---|---|---|
| D15 | **RULED-NOT-RECORDED** | See the D15 notes below. |
| D17 | **NEVER ASKED / UNKNOWN** | No reference on EIE main. |
| D18 | **NEVER ASKED / UNKNOWN** | No reference on EIE main. |

**D15 notes:**
- EIE `decisions.json` stops at D13.
- The ruling is cited at EIE `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N17_RETRACTION_EMITTER.md:3`: "Operator decision D15 v1 (2026-12-03 18:51 EST). CTO ASSIGN N17". The timestamp matches the CEG citations.
- It is implemented as joint retraction v1 Half B. The attestation named EIE #545 / `9c40f4f7`. EIE history attributes Half B to #541 / `fbe46a6`, and #545 is a follow-up (see the RECON-3 change note).
- The mapping between EIE `v1` and CEG "Option A (accept the amended contract)" is **UNKNOWN**: EIE holds no verbatim operator text.

**Verification by this lane** (read-only, EIE `main` @ `3c58141`):
- The N17 line above reads exactly as quoted.
- `git grep` finds no EIE-ledger `D17` or `D18` on EIE main (CEG `last-mile` ids excluded).
- EIE main history holds `fbe46a6` "N17: EIE retraction emitter, joint retraction v1 Half B (D15)" (#541) and `9c40f4f` "N17b: …" (#545).

## Questions for the operator (UNRESOLVED)

1. EIE D15: the ruling itself is attested (EIE CTO attestation above); the mapping between EIE `v1` and CEG "Option A (accept the amended contract)" is unconfirmed. Was your D15 answer the amended contract, recorded by EIE as `v1` and by CEG as "Option A"?
2. EIE D17: resolved by EIE-CTO attestation: never asked.
3. EIE D18: resolved by EIE-CTO attestation: never asked.

## Change note (RECON-3, 2026-12-05)

Append-only. The sections above keep the class each one had when it was written. This note records what changed and why.

**Summary table.** The table now reflects the EIE CTO attestation. Before this change, D15, D17 and D18 read **UNRESOLVED**.
- D15 is now **RULED-NOT-RECORDED**. The ruling is attested, but no ledger records it, and the EIE `v1` ↔ CEG "Option A" mapping is still UNKNOWN (operator question 1).
- D17 and D18 are now **NEVER ASKED**, per the attestation.
- D16 (never ruled, operator D10 = B) and D19 (never ruled, operator D8 = B) are unchanged.
- No decision is marked ruled beyond what the record shows.

**Half B attribution.** EIE `main` @ `3c58141`, read with git (`git show --stat`):

| Commit | Subject | Size | Role |
|---|---|---|---|
| `fbe46a6f8cd8a71a7c6c9f95beeee729a2d31018` (#541, 2026-12-03 22:33 −05:00) | "N17: EIE retraction emitter, joint retraction v1 Half B (D15), behind L9_GRAPH_RETRACTION_ENABLED" | 20 files, +3347/−58. Adds `app/engines/retraction_wire.py`, migration `007_graph_retraction.py`, and the N17 lane doc and tests. | **The Half B implementation** |
| `9c40f4f76070adf57d223aca4e43e05550f33f5b` (#545, 2026-12-03 23:49 −05:00) | "N17b: a retraction names the asserting packet's idempotency key (CEG wire key), not an output member" | 6 files, +163/−45, all of them files #541 created or changed | A follow-up correction to Half B's retraction key |

The attestation's "#545 / `9c40f4f7`" therefore names the follow-up. Half B is #541 / `fbe46a6`, and #545 amends it.

