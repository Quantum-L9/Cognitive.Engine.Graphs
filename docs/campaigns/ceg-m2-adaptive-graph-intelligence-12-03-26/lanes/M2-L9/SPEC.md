<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, lane-spec, m2-l9, relationship-withdrawal]
owner: engine-team
status: active
/L9_META -->

# M2-L9 — relationship-evidence withdrawal v1, CEG side (CEG-M2B-EVIDENCE-INTEGRITY)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-04, under the
operator's instruction to run CEG-M2B overnight with EIE. **Admission status:** the CEG
CTO accepted contract v1 for the CEG side. Joint CEG/EIE admission of the contract is
**not yet recorded**: it needs a recorded cross-owner decision by the EIE owner, and no
such record exists. This lane claims the CEG implementation of contract v1 only.
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`.
**Base:** fetched `origin/main` at lane start.
**Inputs:** `CLOSE.md` open item M2-L9 (DQ-3, G3-5); EIE pack OD-16, IC-1, IC-5.

**Admission (2026-12-05, appended):** the EIE owner recorded ACCEPT-WITH-CHANGES on contract v1
(EIE `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N21_CONTRACT_V1_ACCEPTANCE.md` at `079566f7` as merged by EIE #558 (EIE main merge `eae69ce6bb1b5cdbb13c29fff8f54d112e6f8ce4`; revisions as cited by the #666 audit, finding M1)). D-1 and D-5 are accepted as implemented; D-2, D-3 and
D-4 are EIE-side changes; the §4.2 activation order is acknowledged. No CEG code changes. See
`CONTRACT-V1-RECONCILIATION.md` §8.

## Contract v1 (v0 + EIE's three amendments)

- **Identity:** `(_tenant, relationship_type, evidence_ref)`. Each `evidence_ref` is its
  own edge, so withdrawing one never touches another evidence_ref between the same
  endpoints.
- **Ordering:** a new optional row key `evidence_version` (int ≥ 0).
  - It is a dedicated monotonic per-association counter assigned by Odoo and carried
    unchanged by EIE. It is never derived from `write_date`.
  - It is accepted on the assertion row and stored on the edge at creation.
  - `source_revision` keeps no ordering meaning.
- **Withdrawal row:** the same relationship sync endpoint, with `{relationship_type`
  (the endpoint's), `evidence_ref, from_id, to_id, evidence_version, op: "withdraw",
  reason}`.
  - `reason` is one of `facility_deactivated`, `partner_merged`, `partner_archived`,
    `facility_flag_changed`, `source_invalidated`.
  - A row without `op` means assert, as today.
- **Apply:** nothing is deleted.
  - CEG sets `_withdrawn = true`, `_withdrawn_version`, `_withdrawn_reason` and
    `_withdrawn_at` on that edge only. It applies only when the incoming
    `evidence_version` is strictly greater than the stored one.
  - An equal version gives `withdrawal_not_newer` (no-op). A lower version gives
    `stale_evidence_version`, refused.
  - If the edge is absent, the result is `withdrawal_evidence_not_found`.
  - If the edge was asserted by another writer, the result is `withdrawal_not_owner`.
    "Writer" is the verified writer node recorded on the edge at assertion, where the
    relationship contract records one; state how.
  - A later assertion of the same evidence_ref with a strictly greater
    `evidence_version` reinstates the edge: the `_withdrawn*` fields are cleared and the
    version is updated.
  - A duplicate withdrawal is idempotent.
- `expires_at` stays a separate field. Expiry is not withdrawal.

## Objective (flag `relationship_withdrawal_enabled`, default **False**)

1. **Admission** (`engine/sync/generator.py` `normalize_relationship_rows` and its
   neighbours):
   - with the flag off, `evidence_version` and `op` stay unknown keys, so behaviour is
     byte-identical to main;
   - with the flag on, they are validated (int ≥ 0; `op` ∈ {assert, withdraw}; `reason`
     from the enum);
   - malformed rows are refused alone with `withdrawal_row_invalid`.
2. **Persist:**
   - the assertion stores `evidence_version` at creation;
   - the withdrawal/reinstatement statements follow the rules above;
   - one per-row ack with outcome `withdrawn` | `reinstated` | `withdrawal_not_newer` |
     `withdrawal_evidence_not_found` | `withdrawal_not_owner` | `stale_evidence_version`.
3. **Consumers stop using withdrawn evidence:**
   - `engine/scoring/graph_evidence.py` and `engine/scoring/evidence_priority.py`
     exclude `_withdrawn = true` with the flag on;
   - any match-path reader of relationship evidence does the same (find them and name
     them in EVIDENCE.md).
4. **GDS:** once M2-L8 has merged, merge `origin/main` into this branch (no rebase) and
   extend M2-L8's projection evidence filter to exclude `_withdrawn = true` under this
   lane's flag. If M2-L8 has not merged when everything else is done, publish without
   it, record the GDS piece as pending in EVIDENCE.md, and add it as a follow-up commit
   to this PR when M2-L8 lands.

## Write paths

- `engine/sync/generator.py` (relationship rows and statements only), `engine/handlers.py`
  (relationship sync ack only), `engine/scoring/graph_evidence.py`,
  `engine/scoring/evidence_priority.py`, `engine/gds/scheduler.py` (only the step 4
  extension, after M2-L8), `engine/config/settings.py`, `docs/FEATURE_GATES.md`
- `tests/unit/test_m2_relationship_withdrawal_*.py`, `tests/integration/m2_relationship_withdrawal/**` (new)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L9/**`

Read-only: node-sync code paths (M2-L5B is changing them in parallel), `engine/config/schema.py`,
`chassis/**`, packs, EIE, Gate. M2-L5B and M2-L8 also touch `settings.py` and
`FEATURE_GATES.md`: append separate hunks.

## Acceptance

- L9-1 (real Neo4j): withdrawing one evidence_ref leaves an independently supported
  edge between the same endpoints untouched, and match scoring stops counting the
  withdrawn one. This test fails on main.
- L9-2: equal version → `withdrawal_not_newer` with nothing changed; lower →
  `stale_evidence_version`; absent → `withdrawal_evidence_not_found`; other writer →
  `withdrawal_not_owner`; a duplicate is idempotent.
- L9-3: a strictly greater re-assertion reinstates the edge, and scoring counts it
  again.
- L9-4: nothing is deleted; the history fields are present after withdrawal.
- L9-5: with the flag off, relationship sync, its acks and scoring are byte-identical to
  main. The relationship sync, evidence priority and graph-evidence suites (and #662's
  Odoo-shape tests if merged) pass unchanged, named by id.
- L9-6: GDS exclusion per step 4, or recorded as pending with the reason.
- L9-7: EVIDENCE.md cites contract v1 and both rulings, states what is not claimed
  (EIE translation, Odoo W1 publisher, rail), and gives the hand-off (the row contract
  for EIE).
- L9-8: `make validate` and `make check` pass; nothing skipped, xfailed or weakened.
