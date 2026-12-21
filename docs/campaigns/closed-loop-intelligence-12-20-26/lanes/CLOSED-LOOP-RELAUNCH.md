# Lane CLOSED-LOOP-RELAUNCH

Closed-loop intelligence campaign, continuation (2026-12-21). Owner: master CTO
session; this lane replaces the Odoo1 session, whose context filled up. Memory
records: 55491d98 (relaunch), 7b5396dc (tenant/actor finding), 963d27ef (Odoo
material-subject plan), 1802bcf2 (tenant/actor reproduced).

## Prior plan (as handed over)

CEG:

1. Gate-routed tenant assumption: PacketStore stores rows under
   `actor_tenant = packet.tenant.actor`; the WP3 recorded-match lookup and
   `record_outcome` filter `actor_tenant = <org_id>`. Prove through the chassis
   ingress on PostgreSQL; fix with a context variable (`actor_tenant = actor AND
   org_id = tenant`, behind the WP3 flag, unchanged when actor = org_id).
2. `handle_outcomes` creates its `outcome_id` constraint with an auto-commit
   schema statement on every keyed write (the WP5 deadlock pattern). Reproduce
   with concurrent first outcomes on Neo4j; fix like WP5 behind
   `outcome_id_constraint_ensure_enabled`, default off.
3. `docs/runbooks/closed-loop-activation.md`: PacketStore on, re-apply
   `packet_store.sql`, batched backfill; duplicate-DimensionWeight preflight;
   flag order with a verification query per step (tenant fix before the
   recorded-match flag); weight admit and revert calls.
4. Correct #826's claim that admission constraints need Enterprise.

EIE: the sweep `focus_fields` leg end to end; the e2e gate_loop suite.

Odoo (IB-Odoo_19, Staging): material-subject enrichment, a second run per
match result for material-mapped CEG fields (branch
`claude/closed-loop-wp2-5-odoo`).

WP6: planted-signal benchmark plus cross-repository witness; real-world lift
UNKNOWN.

## Replan against live state (2026-12-21 16:05Z)

Verified: CEG #778, #780, #803, #809, #811, #820, #826, #827, #828, #829 merged
(#793 closed, content via #803); no `claude/closed-loop-*` PR is open in CEG.
EIE #603, #605 merged. IB-Odoo_19 #828 to #831 merged to Staging. The "hold until
Cursor finishes" is lifted.

| # | Work | Repository | State |
|---|------|------------|-------|
| 1 | Tenant/actor recorded-match fix (reproduced: `scoring_context` `none` instead of `recorded` on main 19209e8) | CEG | this PR |
| 2 | `outcome_id` constraint race, `outcome_id_constraint_ensure_enabled` (default off) | CEG | own PR |
| 3 | Activation runbook; #826 is merged, so its Enterprise claim is corrected in the runbook | CEG | own PR |
| 4 | Sweep `focus_fields` on PostgreSQL through the real converge path (test only; no defect found) | EIE | own PR |
| 5 | gate_loop e2e | EIE | NOT RUN: needs a Constellation.Gate checkout and its Docker rail images |
| 6 | Material-subject enrichment | IB-Odoo_19 | own PR on Staging; Odoo runtime tests and install-smoke NOT RUN |
| 7 | WP6 proof | CEG | planted-signal benchmark and witness already merged (#827, #828); real-world lift UNKNOWN |

`outcome_fingerprint_from_recorded_match_enabled` stays off until item 1 merges.

## Acceptance

- The tenant/actor defect has a test that fails before and passes after the fix.
- The `outcome_id` race is reproduced and fixed behind its flag, default off.
- The runbook exists with the flag order and a verification query per step.
- The EIE leg is exercised end to end, or reported NOT RUN with its blocker.
- The Odoo PR is green and merge-ready on Staging, Odoo tests and install-smoke NOT RUN.
- Every durable decision, finding and merge is written to L9 memory.

## Decisions

- The actor scope is gated by the existing WP3 flag for both the read and the
  outcome linkage (`record_outcome`), so with the flag off nothing changes; the
  linkage fix ships with the read it serves.
- The actor is bound only on the packet-aware ingress path
  (`ingress_packet_audit_enabled`), where the audited packet is the SDK-verified
  Gate packet. The reconstructed path stores `actor = org_id` and needs no scope.
