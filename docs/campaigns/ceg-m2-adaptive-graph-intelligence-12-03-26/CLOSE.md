<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, close, evidence]
owner: engine-team
status: active
/L9_META -->

# M2 close-out — CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE

The campaign is closed by operator decision D6 = C (2026-12-04): what merged is recorded,
and every unfinished item stays open with its owner and next step. Lane spec:
[lanes/M2-CLOSE/SPEC.md](lanes/M2-CLOSE/SPEC.md). Per-row final status lines:
[CENSUS.md](CENSUS.md). Exit-evidence definitions:
[docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md](../../evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md).
Every `file:line` below is at `origin/main` `baf8c426` unless stated.

Campaign-close integration receipt: verdict **pass**, purpose `campaign_close`, candidate `ceg-m2-close`, base `baf8c42693ecc224e5bf081b30d6e75270dfc627`, 2026-12-04.
- The candidate rebuilt the seven audited heads (#654–#660) onto main. Its tree is identical to main's (91cde91c).
- Static checks passed: `make setup`, `make validate`, `make check`.
- Suite: 340 tests passed, none failed, on real Neo4j. It covered:
  - tests/integration/m2_{echo,first_proof,knownness,recovery,retraction,stage_observation};
  - tests/unit/test_m2_*.py and tests/unit/test_audit_m2_*.py;
  - the sync provenance/stale-guard/unlive-contract suites;
  - the graph-inference trigger/handler suites;
  - the obligation key/delivery-order (incl. multiprocess)/resync-identity suites;
  - null_semantics, multi_tenant, sync_handler.
- The receipt is kept in the CTO workspace (`.l9/cto-mode/integration/ceg-m2-close.json`), not in the repo.

## Merged

| PR | Lane | Merge SHA | What it carries |
|---|---|---|---|
| #654 | M2-L0 | `a56d5428` | M3 carry-forward and the M2 census ([CENSUS.md](CENSUS.md)). Docs only. |
| #655 | M2-L1 | `1ebf9467` | CEG-local first proof on a real Neo4j: changed and contradicted evidence, tenant-negative step, F8/F9 characterization; TEST_ONLY synthneutral r9. Tests only. |
| #656 | M2-L4 | `bf08e067` | Echo witness: duplicate and echoed evidence on a real Neo4j (M2-P03). Tests only. |
| #657 | M2-L6 | `13eb75c6` | Graph-read inference stage counters (M2-P05). |
| #658 | M2-L5A | `e1504b9c` | Null-pass gate marker; known-zero vs unknown witnessed (M2-P04). |
| #659 | M2-L7 | `8d9a6b56` | Obligation recovery after an idle restart (M2-P06 (a), (c)). |
| #660 | M2-L3 | `baf8c426` | Joint retraction contract v1, CEG side (M2-P02 F8/F9); L3-x graph-application counters; L3-8 sweep index; L3-9 TEST_ONLY r10. |

## Decisions

| Decision | Ruling | Effect |
|---|---|---|
| D1 | GO | The campaign ran. |
| D3 | JOINT | Retraction contract v1, CEG and EIE halves. The EIE operator accepted it as EIE D15, "Option A (accept the amended contract)", 2026-12-03 18:51 EST. The CEG half merged in #660. |
| D4 | A | Boot startup hook plus a periodic reconciler, flag default off. Merged in #659. |
| D5 | JOINT | Conflict carrier as a joint contract. Pending the EIE operator's D16. |
| D6 | C (2026-12-04) | Close now and record unfinished items as open. |

## What is claimed

Every new capability is behind a default-off flag, and nothing is activated in production.
The flags, each `False` by default in `engine/config/settings.py`:

| Flag | Lane / PR | Witnesses |
|---|---|---|
| `match_null_pass_gate_marker_enabled` | M2-L5A #658 | `tests/integration/m2_knownness/test_knownness_real_graph.py`, `tests/unit/test_m2_p04_knownness.py` |
| `graph_inference_stage_counters_enabled` | M2-L6 #657; graph-application group (L3-x) in M2-L3 #660 | `tests/unit/test_m2_p05_stage_counters.py`, `tests/integration/m2_stage_observation/test_stage_counters_real_graph.py`, `tests/integration/m2_retraction/test_retraction_real_graph.py::test_p02_graph_application_is_counted_per_tenant_under_the_stage_counter_flag` |
| `graph_inference_obligation_recovery_enabled` (with `graph_inference_recovery_interval_seconds`, `graph_inference_recovery_batch_size`) | M2-L7 #659 | `tests/integration/m2_recovery/test_recovery_real_graph.py`, `tests/unit/test_m2_p06_recovery.py` |
| `graph_inference_retraction_enabled` | M2-L3 #660 (Half A) | `tests/integration/m2_retraction/test_retraction_real_graph.py::test_p02_accepted_finding_losing_support_emits_one_retraction_under_the_flag`, `tests/unit/test_m2_p02_retraction.py` |
| `sync_enriched_withdrawal_enabled` | M2-L3 #660 (Half B) | `tests/integration/m2_retraction/test_retraction_real_graph.py::test_p02_enriched_withdrawal_removes_only_the_enriched_value_and_ranking_follows`, `tests/integration/m2_retraction/test_audit_m2_l3_withdrawal_version.py` |

- **Flags off.** The flag-off behaviour of the M2-L3 statements is pinned to `main`'s digests:
  `tests/unit/test_m2_p02_retraction.py::test_with_both_flags_off_every_touched_statement_is_mains`.
- **Without a flag.**
  - M2-L1 and M2-L4 add tests only. M2-L1 also changes the TEST_ONLY pack (r9).
  - L3-8's index `ceg_inference_obligation_sweep` is created by `init_schema` while the
    graph-read trigger is on. It is inert:
    `tests/integration/m2_retraction/test_obligation_sweep_index.py`.
- **Per-row status.** No exit-evidence row is claimed satisfied. Each row's final status, with
  its PR, merge SHA and test ids, is in [CENSUS.md](CENSUS.md).

## What is not claimed

- **EIE rail legs beyond N16 M2-FP-1..5a.** M2-FP-5b and Gate dedup were not observable on the
  rail (the rail runs are cited in `tests/fixtures/test_only_packs/TEST_ONLY.json` r10).
- **EIE's emitter halves of the retraction and conflict contracts.** That is EIE sending
  `op: retract` handling and `withdrawn_fields`, and the conflict marker.
- **What CEG cannot observe.** EIE consumption, retention and result persistence (M2-P05,
  M2-P06 (b)).
- **M2-P07.** It is EIE-owned. There was no CEG lane.

## Open

| Item | Owner | Next step |
|---|---|---|
| **M2-L5B** — conflict carrier (M2-P04) | CEG engine-team and EIE, jointly (D5 = JOINT) | The CEG side is drafted. It waits on the EIE operator's D16 ruling; on a ruling, the CTO assigns the lane against the accepted wire form. |
| **M2-L8** — Louvain tenant isolation and evidence-state filtering | CEG engine-team | Add a `_tenant` (and evidence-state) filter to the native Louvain projection in `engine/gds/scheduler.py:735-797`. Today the projection has no `_tenant` filter, so communities cross tenants. Prove it with a two-tenant test. |
| **M2-L8** — edgeless-facility `communitymatch` delta | CEG engine-team | Measure the delta in `engine/scoring/assembler.py:674-725` (0.2 vs 0.5) on a real graph. It is not yet measured. |
| **M2-L9** — joint relationship-evidence withdrawal (DQ-3) | CEG engine-team and EIE, jointly | Agree a withdrawal wire form for relationship evidence. The relationship MERGE at `engine/sync/generator.py:1369-1386` (`relationship_merge_query`; `1315-1330` before #660 shifted it) has no withdrawal path, and `expires_at` is honoured only in `engine/scoring/graph_evidence.py:163-184`. |
| **G3-1..5** | Campaign CTO, with EIE | As answered to EIE on 2026-12-04. That answer is the record and is not reproduced here; the next step for each item is the one it names. |

**Resolved.** The M2-L7 known limitation (no index on the obligation sweep's predicates) is
resolved by L3-8 in #660 (`baf8c426`): `init_schema` creates `ceg_inference_obligation_sweep`
on `(tenant, status, evaluated_at)`. Witness:
`tests/integration/m2_retraction/test_obligation_sweep_index.py`.
