<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l4, echo]
owner: engine-team
status: active
/L9_META -->

# M2-L4 — evidence (duplicate and echoed evidence, M2-P03)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P03](../../CENSUS.md). This lane changes
no `engine/**`, `chassis/**` or pack file and no flag default.

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `a56d54280cec8476aba4a20bed72ef1cc47f16db` (contains M2-L0); `main` @ `1ebf946` (M2-L1, #655) merged in before publication |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` as on `main`, served from the committed bytes: r9 since #655 (sha256 `095e7c6b…4db6`). The tests send no `w_region`, so r9's `region_fit` is excluded and their ranking is the r8 ranking; all 5 pass on r8 (lane base) and on r9 (merged head) |
| Shared harness | row helper `enriched`, the writer-node names and the station ids are imported from `tests/integration/m2_first_proof/test_first_proof_real_graph.py` (M2-L1) |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Test file | **E** = `tests/integration/m2_echo/test_echo_real_graph.py` (5 tests, 5 passed) |
| Gate | recording double `RecordingGate`, imported from `tests/integration/test_obligation_key_content.py`; it acknowledges intake (`accepted`) |

## Flags (set in E's `flags` fixture; no default changed)

- **Two-writer contract and precedence:**
  - `sync_provenance_precedence_enabled` true, except where the last test sets it false;
  - `sync_declared_projection_enabled` true;
  - `sync_writer_scoped_line_delete_enabled` true, except where the last test sets it false;
  - `sync_writer_node_provenance` = `{odoo-plasticos-sync: observed, enrichment-engine: enriched}`;
  - `sync_unlive_contract_refusal_enabled` true.
- **Graph inference and delivery:**
  - `graph_inference_feedback_enabled` true and `graph_inference_trigger_enabled` true;
  - `graph_inference_content_key_enabled` true and `graph_inference_delivery_ordering_enabled` true;
  - `graph_inference_evidence_excludes_sync_version_enabled` true.
- **Rule and ranking:**
  - `inference_geo_usps_zones_enabled` true (ZIP `94105` → `region West`, `10001` → `Northeast`);
  - `zero_weight_dimension_excluded_enabled` true and `match_candidate_tiebreak_enabled` true.

## Steps → tests (L4-1)

Every test asserts obligation count, emission count on the recording double, obligation
decision and graph state.

| Step | Test | What today does |
|---|---|---|
| 1 Exact duplicate | E `test_p03_exact_duplicate_from_either_writer_keeps_one_obligation_and_one_emission` | See "Exact duplicate" below. |
| 2 Value echo | E `test_p03_value_echo_of_a_ceg_finding_sends_nothing_more` | See "Value echo" below. |
| 3 Derived echo (P03-(2)) | E `test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support` | **Characterization: the named property does not hold today.** See "Derived echo" below. |
| 4 Unversioned replay (P03-(3)) | E `test_p03_unversioned_replay_is_refused_while_the_stale_write_guard_is_on`, E `test_p03_unversioned_replay_of_an_older_row_is_applied_while_the_guard_is_off` | See "Unversioned replay" below. |

**Exact duplicate.**
- An identical observed replay at the same `sync_version` gives `synced_count 1`,
  `stale_count 0`. The node is unchanged, and the obligation is byte-identical (decision
  `unchanged`, nothing written). There is still one emission and one obligation per station.
- The same values from the enrichment writer leave every observed value and companion
  under precedence. Only the enrichment writer's own `sync_version` entry is new. The
  obligation is identical, and there is one emission.
- Existing companions on other packs:
  `tests/integration/test_two_writer_lines.py::test_w4_an_identical_resync_from_either_writer_changes_nothing`
  (graph, versions, evidence revision) and
  `tests/integration/test_inference_resync_identity.py::test_concurrent_identical_resyncs_keep_one_obligation_and_one_send`.

**Value echo.** F (`region West`, enriched) returned at a higher `sync_version`:
- It is stored as enriched. `evidence_revision` changes, because `region` goes from absent
  to `West`.
- The rule fires again, and its finding is skipped as `already_in_graph`
  (`engine/feedback/graph_inference_trigger.py:220-222`). The decision and status become
  **`no_findings`**.
- `accepted_*` and `last_sent_key` are unchanged. There is still one emission and one
  obligation per station.

**Derived echo (P03-(2)).** F plus a `max_load` derived from F (950, enriched, v2):
- `evidence_revision` changes. The entity is re-evaluated (decision `no_findings`, F
  skipped as `already_in_graph`).
- There is one obligation for the station and one emission in total.
- The derived value is stored as ordinary enriched evidence and **moves the ranking**: light
  overtakes heavy, where before it had no load.

**Unversioned replay (P03-(3)).**
- Precedence on: a row without `sync_version` on the versioned `Station` raises
  `ValidationError` (`sync_version`, required by the stale-write guard). The node,
  obligation and emissions are unchanged.
- Precedence off (the shipped default): an unversioned replay of the older v1 row is
  applied. ZIP `10001` is overwritten back to `94105` while the stored `sync_version`
  stays 2. The entity is re-evaluated and **emits `West` again** (three emissions: `West`,
  `Northeast`, `West`).

## Observations recorded for the CTO

1. **Value echo:** the obligation is not byte-unchanged as the spec's step 2 expected. Its
   `decision` and `status` move from `emit` / `accepted` to `no_findings`, while
   `accepted_*` and `last_sent_key` are kept. Nothing is re-sent, so this is no duplicate
   effect. But a reader of `status` alone no longer sees that the finding was accepted;
   it is in `accepted_*`. Recorded, not changed.
2. **Derived echo:** the P03-(2) consequence the census predicted is confirmed on a real
   graph. A field derived from CEG's own finding re-triggers evaluation and moves ranking
   as if it were independent evidence. CEG has no counting-based corroboration in the
   match path, so no confidence number is inflated; the effect is the rerank and the
   recorded re-evaluation.
3. **Unversioned replay with the guard off:** CEG cannot tell a stale replay from a new
   row. The older value wins, and the stored version no longer describes the stored
   values.

## The derived-echo test (L4-2)

The test carries the exact name from the spec. Its docstring labels it as a
**characterization of census gap P03-(2)** and states the assertion that would hold under
the fix: a value derived from CEG's own finding is recognised as graph-origin; it does
not change `evidence_revision` or record a re-evaluation, and it does not move the
ranking as if it were independent support. Nothing is skipped or xfailed.

## Not claimed

- **Gate dedup.** Gate's keyed cache answers duplicate packets before CEG sees them; a
  recording double stands in here, so nothing about Gate is observed.
- **EIE's echo leak.** A value EIE infers from a graph-seeded input counts as a run value
  and is sent as `enriched` (EIE `app/engines/handlers.py:348-350`, per the EIE CTO,
  relayed by the campaign CTO, not read in this lane). It is EIE-owned. The test seeds
  the derived row itself.
- EIE intake, consumption or write-back; any default activation; any production claim.

## Proposed follow-up (not implemented)

**A provenance origin label for graph-derived evidence.**
- **What it would add:** a sync-contract marker, e.g. an origin value beside
  `F_provenance`, saying that a value EIE sends was derived from CEG's own
  graph-inference result.
- **What CEG would do with it:** exclude such values from `evidence_revision` and from
  re-evaluation, or otherwise not treat them as independent support.
- **Owner:** the two-writer sync contract owners, jointly EIE (sender, `graph_sync_intents`
  G2/G4) and CEG (`engine/sync/row_contract.py` admission).
- **Next step:** a contract decision for the CTOs before any engine lane.
- **Related open question:** whether an unversioned row on a versioned target should be
  refused even with the guard off (P03-(3)) is a separate decision for the same owners.
