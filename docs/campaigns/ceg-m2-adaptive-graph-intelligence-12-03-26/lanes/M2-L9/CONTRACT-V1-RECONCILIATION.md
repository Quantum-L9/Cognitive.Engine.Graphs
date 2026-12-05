<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [m2-l9, relationship-withdrawal, contract-v1, reconciliation, eie]
owner: engine-team
status: active
/L9_META -->

# Relationship-evidence withdrawal contract v1: CEG / EIE reconciliation

**Status: pending joint admission.** This is a read-only comparison prepared under EIE operator
decision OD-6, which approved the direction and made formal admission wait on a bounded joint
reconciliation. It admits nothing. Joint CEG/EIE admission of contract v1 needs a recorded
cross-owner decision by the EIE owner, and none is recorded. Every proposal below is pending that
decision. No CEG code changes in this document; any CEG change it implies is raised separately.

**Admission (2026-12-05), appended:** the EIE owner recorded ACCEPT-WITH-CHANGES on contract v1;
see §8. The text above is kept as written at reconciliation time.

| Side | Repository, PR, head | Read |
|---|---|---|
| CEG | `Quantum-L9/Cognitive.Engine.Graphs` #666, head `1667ab5f` | `lanes/M2-L9/SPEC.md`, `engine/sync/generator.py`, `engine/handlers.py`, `engine/config/settings.py` |
| EIE | `Quantum-L9/Enrichment.Inference.Engine` #548, branch `agent/eie/n21-relationship-withdrawal`, head `5b9e1fd2` | read-only clone; nothing written to EIE |

CEG paths are relative to the CEG repository; EIE paths to the EIE repository. `G` is CEG
`engine/sync/generator.py`, `H` is CEG `engine/handlers.py`, `W` is EIE
`app/engines/relationship_withdrawal_wire.py`, `R` is EIE `app/engines/packet_router.py`, `L` is
EIE `app/services/relationship_evidence_ledger.py`.

## 1. Wire fields

| # | Item | CEG | EIE | Verdict |
|---|---|---|---|---|
| 1.1 | Operation key and values | `op` ∈ {`assert`, `withdraw`}, absent = assert (`G:1489-1492`, `G:1547-1550`) | `op` ∈ {`assert`, `withdraw`} (`W:25-28`, `R:2021-2023`) | MATCH |
| 1.2 | Version key and lower bound | `evidence_version`, int ≥ 0, never bool (`G:1488`, `G:1526-1533`) | same (`W:31`, `R:1999-2005`) | MATCH |
| 1.3 | Version upper bound | `2**63 - 1` (`EVIDENCE_VERSION_MAX`); larger refused per row as `withdrawal_row_invalid` (`G:1491`, `G:1529-1540`) at the D-1 commit (every other `G:` line cites `1667ab5f`) | `2**63 - 1`; larger refused, never truncated (`W:35`, `R:2004`, `R:2019`) | MATCH after D-1 (CEG side implemented; joint admission pending) |
| 1.4 | Withdrawal reasons | `facility_deactivated`, `partner_merged`, `partner_archived`, `facility_flag_changed`, `source_invalidated` (`G:1493-1495`) | identical set (`W:38-46`) | MATCH |
| 1.5 | Withdraw row keys | exactly `relationship_type, evidence_ref, from_id, to_id, evidence_version, op, reason` (`G:1496-1498`, `G:1566`) | the same seven, in that order (`W:56-64`, `R:2110-2121`) | MATCH |
| 1.6 | `relationship_type` | required on withdraw; optional on assert, must equal the endpoint's `targetedge`, not stored (`G:1500`, `G:1551-1552`) | sent on withdraw only, from the resolved sync contract (`W:50-53`, `R:2112`) | MATCH |
| 1.7 | `reason` on an assert row | refused: "reason is accepted only on a withdrawal row" (`G:1558`) | never sent; refused locally (`R:2030`) | MATCH |
| 1.8 | `from_id` / `to_id` | non-empty string or integer node id (`G:1536-1543`, `G:1571`) | subject / object ids (`R:2114-2115`, `R:2129-2130`) | MATCH |
| 1.9 | `evidence_ref` | non-empty string, ≤ 256 characters (`G:1089`, `G:1574`) | stored as `String(256)` (`L:56`) | MATCH |
| 1.10 | Ack schema id | `relationship_ack_schema = "ceg.relationship_withdrawal_ack.v1"` (`G:1487`) | the only accepted value (`W:69-70`, `R:2190`) | MATCH |
| 1.11 | Ack row members | `index, evidence_ref, op, outcome, stored_version, incoming_version`, plus `detail` on a refused row (`H:5708-5721`) | the same members (`W:72-81`) | MATCH |
| 1.12 | Ack `op` on an assert row | always `assert` for an admitted assertion (`G:1636`) | matched against the row's own `op`; read only for rows that carry `op` (`R:2206-2210`, `R:2317-2324`) | MATCH (EIE reads the outcome only when it sent `op`) |

## 2. Withdrawal semantics

| # | Item | CEG | EIE | Verdict |
|---|---|---|---|---|
| 2.1 | Effect of a withdrawal | the edge stays; `_withdrawn = true`, `_withdrawn_version`, `_withdrawn_reason`, `_withdrawn_at` set; nothing is deleted (SPEC.md:39; `G:1770`) | only `withdrawn` is a success; every other outcome is recorded (`W:82-84`, `R:2277-2300`) | MATCH |
| 2.2 | Ordering | applied only when strictly newer than the stored version, under the edge's write lock (`G:1698-1711`; locked outcome in `locked_change_outcome`) | withdraws only above its last recorded version; unknown or unversioned evidence refused locally (`L:3-7`) | MATCH |
| 2.3 | Ownership | an edge stamped `_asserted_by` answers `withdrawal_not_owner` to any other writer (`G:1702-1703`) | outcome known (`W:101`) | MATCH for withdrawals |
| 2.4 | Withdraw outcomes | `withdrawn`, `withdrawal_not_newer`, `stale_evidence_version`, `withdrawal_evidence_not_found`, `withdrawal_not_owner`, `withdrawal_row_invalid` (`G:1508-1513`) | identical set (`W:104-106`) | MATCH |
| 2.5 | Versioned-assert outcomes | `created`, `replayed`, `version_advanced`, `reinstated`, `assertion_not_newer`, `stale_evidence_version`, `withdrawal_row_invalid`, **and `withdrawal_not_owner`**: a newer-versioned assert of evidence another writer owns (`G:1658-1711`, `G:1702-1703`) | `ASSERT_OUTCOMES` omits `withdrawal_not_owner` (`W:111-114`); `_versioned_assert_result` then falls back to the counts and loses the reason (`R:2320-2324`) | **DIVERGE** (D-2) |
| 2.6 | Unversioned re-assert of versioned evidence | refuses the whole batch as a provenance conflict (`G:1690-1692`) | `evidence_version` is optional on an assert (`R:2019`, `R:2145-2146`) | **DIVERGE** (D-3) |
| 2.7 | Reinstatement | a strictly newer assert of withdrawn evidence clears the withdrawal (`reinstated`; `G:1773`, `G:1711`) | `reinstated` is a success (`W:85-93`, `W:108-110`) | MATCH |

## 3. Ledger and replay keys

| # | Item | CEG | EIE | Verdict |
|---|---|---|---|---|
| 3.1 | Evidence identity | `(_tenant, relationship_type, evidence_ref)`: one uniqueness constraint per relationship type (SPEC.md:24; `G:1452-1464`) | ledger row per `(tenant_id, evidence_ref)`, not per relationship type (`L:10`, `L:73`) | **DIVERGE** (D-4) |
| 3.2 | Version storage | Neo4j integer on the edge (`G:1770`) | `BIGINT`, only ever raised (`greatest`) (`L:61-62`, `L:149`) | MATCH, given D-1 |
| 3.3 | Replay | an identical repeat is written once and acknowledged at every input index; an equal-version withdraw answers `withdrawal_not_newer` (`G:1641-1652`, `G:1707-1708`) | idempotency key `eie:relwithdraw:` / `eie:relsync:` + tenant + evidence_ref + digest of contract and row (`R:2152-2175`) | MATCH |

## 4. Flag names and defaults

| # | Item | CEG | EIE | Verdict |
|---|---|---|---|---|
| 4.1 | Flag | `relationship_withdrawal_enabled` (`RELATIONSHIP_WITHDRAWAL_ENABLED`), default `False` (`engine/config/settings.py:667`) | `l9_relationship_withdrawal_enabled` (`L9_RELATIONSHIP_WITHDRAWAL_ENABLED`), default `False` (`app/core/config.py:255`; `docs/contracts/config/env-contract.yaml:164`) | MATCH: one flag per owner, both off by default |
| 4.2 | Activation order | flag off: every withdraw key is refused as an unsupported key and the batch is refused (`G:1233`) | flag on: EIE sends `op` and `evidence_version` | Constraint, not a divergence: CEG must be enabled before EIE in any environment, or every EIE row with the new keys is refused |

## 5. Error and refusal texts

| # | Item | CEG | EIE | Verdict |
|---|---|---|---|---|
| 5.1 | Normative refusal vocabulary | outcome codes in `relationship_rows` (§2.4, §2.5) | reads outcome codes only; a peer's error vocabulary is never read (`R:2250`) | MATCH |
| 5.2 | Row-defect texts | e.g. "evidence_version must be an integer >= 0", "a withdrawal row carries exactly …", "reason must be one of …" (`G:1531`, `G:1566`, `G:1568`) | its own local texts, e.g. "evidence_version must be an integer in [0, 2**63 - 1] when present", "a withdrawal requires evidence_version" (`R:2019`, `R:2026`) | DIVERGE, non-normative (D-5) |

## 6. Divergences and proposals (each pending joint admission)

| Id | Divergence | Proposed change, side and reason |
|---|---|---|
| D-1 | Upper version bound (1.3) | **CEG side implemented** on #666 (CTO answer, 2026-12-04): `_evidence_version` refuses values above `2**63 - 1` per row as `withdrawal_row_invalid`, with unit tests at the bound and at the bound + 1; behaviour below the bound is unchanged; no flag. EIE's comment says CEG owns the bound (`W:29-35`), and Neo4j stores a signed 64-bit integer. **Joint admission pending.** |
| D-2 | `withdrawal_not_owner` on a versioned assert (2.5) | **EIE** adds `withdrawal_not_owner` to `ASSERT_OUTCOMES` as a refusal. CEG's owner rule (SPEC: the owner is the verified writer stamped at creation) applies to every change of a stamped edge, assertions included. Narrowing it on the CEG side would weaken ownership. |
| D-3 | Unversioned re-assert of versioned evidence (2.6) | **EIE** sends `evidence_version` on every assert of evidence its ledger holds a version for, and never sends an unversioned assert for it. CEG's batch refusal protects ordering: an unversioned assert cannot be ordered against a versioned edge, and relaxing it would allow a silent regression. |
| D-4 | Evidence identity scope (3.1) | Either **EIE** keys its ledger on `(tenant_id, relationship_type, evidence_ref)`, or **both** state in contract v1 that an `evidence_ref` is unique per tenant across relationship types. Recommended: the EIE ledger change, because CEG's identity is per relationship type (SPEC.md:24) and EIE's idempotency key already includes the relationship type (`R:2158-2166`). |
| D-5 | Defect texts (5.2) | **Neither** side changes code. Contract v1 should state that `detail` text is informative and that only outcome codes are normative. |

## 7. Observations outside the table

- EIE #548 describes its wire as pinned to CEG #666 head `054b37f2` (`W:4-6`). The CEG head
  reconciled here is `1667ab5f`. The wire names compared above are unchanged between the two; the
  refactor commit `72e1327` changed no wire name or Cypher.
- EIE #548 cites an "operator decision D19 A" in several places (`W:1`, `L:3`, `L:23`,
  `app/core/config.py:250`, `docs/contracts/observed-association-ingest.md:191`). CEG holds no
  record of that decision, and #666 no longer relies on it. Reconciling that citation is for the
  EIE owner. Nothing here was written to EIE.

## 8. Admission record (2026-12-05)

Appended after the EIE decision; §1-§7 are unchanged.

- **Record:** EIE `docs/campaigns/eie-capability-realization-ii-12-03-26/lanes/N21_CONTRACT_V1_ACCEPTANCE.md` at `079566f7` as merged by EIE #558 (EIE main merge `eae69ce6bb1b5cdbb13c29fff8f54d112e6f8ce4`; revisions as cited by the #666 audit, finding M1). Decision: **ACCEPT-WITH-CHANGES**, recorded by the EIE CTO under the
  operator's ownership instruction alone. The admitted record states that no D17 ruling is recorded
  in EIE or CEG, and CEG's `DECISION-RECONCILIATION-D15-D19.md` records D17 as never asked.
- **Revisions it binds:** this file at #666 head `bb053e1c0b3243c68cbdcfc11c865922a6161b5b`, file
  sha256 `2946959ff933fb2a2d87729e11fd7581c4d5c673e84f8db6f7d46588cd160248`; EIE #548 head `5b9e1fd2`.

| Item | EIE decision | Side that changes |
|---|---|---|
| D-1 upper version bound | ACCEPT | none: CEG implemented on #666, EIE already refuses above the same bound |
| D-2 `withdrawal_not_owner` on a versioned assert | ACCEPT, EIE changes | EIE: add it to `ASSERT_OUTCOMES` as a refusal, reason recorded |
| D-3 unversioned re-assert of versioned evidence | ACCEPT, EIE changes | EIE: always send `evidence_version` for evidence its ledger versions |
| D-4 evidence identity scope | ACCEPT the recommended option, EIE changes | EIE: ledger keyed on `(tenant_id, relationship_type, evidence_ref)`; the uniqueness-statement option is rejected |
| D-5 `detail` texts | ACCEPT | none: only outcome codes are normative |
| §4.2 activation order | ACKNOWLEDGED | CEG `RELATIONSHIP_WITHDRAWAL_ENABLED` on before EIE `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`, in every environment |

**What this changes for CEG:** no code change. D-1 and D-5 are accepted as implemented; D-2, D-3
and D-4 are EIE-side obligations on #548. **What it does not do:** it does not admit EIE #548 for
merge (that needs D-2, D-3 and D-4 implemented and audited), it does not change either flag's
default (both stay off), and it replaces the "operator decision D19 A" citation (§7) as #548's
authority. #666 merges only after its audit passes and EIE #558 is on EIE main.

## 9. Status (2026-12-05): CEG readers complete

Appended; §1-§8 are unchanged.

CEG readers complete (#712, #713); M2-L9 step 4 GDS done.

- **What changed:** under `withdrawn_edges_excluded_enabled` (default off; the settings refuse it
  without `relationship_withdrawal_enabled`), every CEG reader of a declared edge skips one marked
  `_withdrawn`. The filter is applied in Cypher, and a reinstated edge counts again.
  - #712: the match readers (gates, traversal steps, evidence mirrors, `preference_attention`,
    causal serializer).
  - #713: causal attribution, resolve degree and structural similarity, and the GDS projections and
    jobs. That is M2-L9 step 4: the native Louvain and nodeSimilarity projections route to a Cypher
    aggregation projection that tests the mark.
- **Where it is recorded:** `docs/FEATURE_GATES.md` "Withdrawn edges excluded", and
  `docs/runbooks/match-intelligence-profile.md` activation plan, Set 2 step 3. That step is now
  conditional, no longer held.
- **Contract v1 §4.2 still binds:** CEG's two flags on, then EIE's `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`.
- **Not changed:** no default changed, and EIE #548's admission is still governed by §8.
