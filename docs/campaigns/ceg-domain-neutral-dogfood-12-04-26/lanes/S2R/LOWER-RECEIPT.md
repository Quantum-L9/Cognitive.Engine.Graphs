<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, evidence, s2r]
owner: engine-team
status: active
/L9_META -->

# S2R re-lower and materialize receipt: reach knownness and edge evidence in the l9-org-r tenant

Lane S2-LOWER-R implements pre-registered repair **R2** of [`../VERIFY/S4R-PREREG.md`](../VERIFY/S4R-PREREG.md): "A downstream-reach value is reported as known only when the snapshot carries the dependency facts that determine it". It closes S4 finding F-S4-3 ([`../VERIFY/S4-RESULT.md`](../VERIFY/S4-RESULT.md)). The base is `main` `cb61526`, which contains #683. The `engine/` diff is empty. The frozen S1 pack, the S2 snapshot and the S3/S4 records are byte-for-byte unchanged. S2R is a new revision beside them, following the CTO answer of 2026-12-05 (option a).

**S2R-ADVANCES (repair R3, follow-up lane, base `main` `e6b4292`).** R3 requires "every scored `match` row carries a non-empty `evidence_refs` that resolves to a lowered record, for each dimension with a known value." The audit found that `evidence_refs` stays empty, because `ADVANCES` (the traversal edge that admits every candidate) was written as an interventions taxonomy edge with no properties. S2R now lowers `ADVANCES` as relationship evidence instead. The repair edits only relationship data and the lowering. The dimension declarations that cite edges (`evidence_edges`) belong to #690. See [R3: edge evidence](#r3-edge-evidence-s2r-advances).

## Result

| | |
|---|---|
| Content read-back | **Equal to the manifest by content.** 53 nodes and 56 edges, the same counts as S2. The 4 `ADVANCES` edges now carry evidence properties instead of none. The read-back covers the whole `l9-org-r` database. Test: `tests/integration/test_l9_org_s2r_reach.py::test_s2r_snapshot_materializes_and_reads_back_by_content`, run on testcontainers Neo4j Enterprise. |
| Manifest content digest | `sha256:6ac90f3fb0d349b05e124bebb373271e77a933d0e6495c144c54465545a62205` (`a343e7c9…1ac4` before R3 part 3, #692): the canonical JSON of `content` in [`manifest.jsonl`](manifest.jsonl). |
| Replay | Syncing every batch a second time gives `created_count` 0, one `replayed_count` per edge row, and an identical read-back. |
| Reach knownness | In `strategic_unblock`, C3's `downstream_reach` is **unknown**: `dimension_known.downstream_reach` is `false`, it is listed in `missing_evidence`, and it has no feature contribution. Under the frozen S2 pack the same C3 row has a known 0.0. In `executable_now`, C3 is excluded by its undecided DN-D1 gate under both packs, so no dimension is evaluated and the rows are identical. Test: `test_unmodelled_reach_is_unknown_and_modelled_candidates_are_unchanged`. |
| C0, C1, C2 | In both directions, their rows (score, rank, dimensions, knownness, gates, contributions) equal their rows under the frozen S2 pack and snapshot. The only differences are the new curated candidate properties and the tenant stamp. |
| Determinism | `lower.py` gives byte-identical output on every run. The committed `batches.jsonl` (`sha256:4fc880a8…c4fd`; `7e4c40d7…a0f3` before R3 part 3, #692) and `manifest.jsonl` (`sha256:43d5e1d5…a6d3`; `7f3dfda5…c9b7` before #692, `f5faf9e9…6603` before GR-EVREF B, #690) equal that output, which `tests/unit/test_l9_org_s2r_lower.py` checks. |
| Display note | `dimension_scores.downstream_reach` reads `0.0` for an unknown value, exactly as `readiness` already does. Knownness is carried by `dimension_known` and `missing_evidence`. This is the engine's existing knownness representation, unchanged here. |

## Inputs

- **Pack revision:** [`tests/fixtures/design_packs/l9-org-r/spec.yaml`](../../../../../tests/fixtures/design_packs/l9-org-r/spec.yaml) (`sha256:d52fdfca…8257`; `535672bb…4875` before R3 part 3, #692, `f16a4e70…be04` before GR-EVREF B, #690), `domain.id` `l9-org-r`, version `0.2.0-proposed`. It differs from the frozen pack (`sha256:cf83c837…e482`, still the digest the S3 record binds) only in these places, and `test_pack_revision_changes_only_what_r2_and_r3_need` pins every one of them:
  - `domain.id`, `name` and `version`, and the permission subjects (one tenant per pack);
  - new Intervention properties: `reach_modelled` (bool) and `reach_modelled_ref` (string); `reach_modelled_evidence_ref` and `record_evidence_ref` (string, R3 part 3, #692);
  - `downstream_reach` becomes `CASE WHEN candidate.reach_modelled IS NULL THEN null ELSE <frozen expression> END`. The frozen expression is unchanged inside it.
  - R3: the interventions endpoint loses its `ADVANCES` taxonomy edge, and a relationship endpoint `/v1/sync/advances` (`ADVANCES`, `Intervention` → `Objective`) is added. Every other endpoint is unchanged.
  - `downstream_reach` declares `evidence_edges` (GR-EVREF B, #690, added after this lane): the paths its expression walks, read only when `match_dimension_evidence_edges_enabled` is on. Scoring is unchanged; regenerating with `lower.py` changed only the manifest header's pack binding (batches and the manifest content digest are unchanged).
  - R3 part 3 (#692): `downstream_reach` also declares `properties: [reach_modelled_evidence_ref]`, and `readiness` and `effort_efficiency` declare `evidence_edges: {properties: [record_evidence_ref]}`. Read only under the same flag; scoring is unchanged.
- **Base lowering:** the frozen S2 `lower.py`, run unchanged over the same S2c extract (Topology packet `sha256:b8162bac…e8d9`) and the same `curated.yaml`. It is loaded as a private module instance retargeted at tenant `l9-org-r`. The manifest header `base` binds the S2 batches, manifest, curated set, S2R overlay and pack revision by digest.
- **S2R overlay:** [`curated-r.yaml`](curated-r.yaml). It adds `reach_modelled: true` and `reach_modelled_ref` to three interventions and nothing else. Together with the `advances` payload, this is the whole difference from S2, which `test_s2r_differs_from_s2_only_by_reach_modelled_and_advances_facts` checks.

## Record survey behind the overlay

| Candidate | `reach_modelled` | Record (`reach_modelled_ref`) | Why |
|---|---|---|---|
| C0 | `true` | `FIRST-PROOF.md#2-candidates` | It is declared "No intervention", so it delivers and resolves nothing by definition. Its reach 0 is known. |
| C1 | `true` | `FIRST-PROOF.md#2-candidates` | "Resolve relationship-evidence withdrawal (M2-L9 / DQ-3)". Its `RESOLVES M2-L9` edge, and M2-L9's `BLOCKS`, are in S2. |
| C2 | `true` | `FIRST-PROOF.md#2-candidates` | "Resolve GAP-4 evaluation coordinates". Its `RESOLVES GAP-4` edge, and GAP-4's `BLOCKS`, are in S2. |
| C3 | absent | none | "Establish durable Topology→CEG synchronization (Track C)" (FIRST-PROOF §2). No record names a finding it resolves or a capability it delivers (FIRST-PROOF §2; CENSUS §B and §C; S4-RESULT F-S4-3). |

No other edge could be lowered, because no source supports one:

- **Capability `DEPENDS_ON`.** The Topology packet's 61 `DEPENDS_ON` edges all target packages (59) or work references (2); none targets a capability. No campaign record (CENSUS §B/§C, DEPENDENCY-ORDER, FIRST-PROOF, DECISION-WORLD-MODEL-OWNERSHIP) states a dependency between `ceg:*` capabilities.
- **`DELIVERS`.** Neither a Topology edge nor a record says a candidate delivers a capability.
- **C3 `RESOLVES`.** None, as surveyed above.

## R3: edge evidence (S2R-ADVANCES)

| | |
|---|---|
| `ADVANCES` rows | One per intervention (C0–C3) to `OBJ-1`, lowered as the `advances` payload. `evidence_ref` is `curated:ADVANCES:<id>->OBJ-1`. `source_ref` is `curated:<record_ref>` of that intervention's curated node, the record that states the candidate and its objective. `assertion_status` is `reported` and `confidence` is 1.0, as for every curated edge. |
| Edges a known dimension or the traversal walks | `ADVANCES` (traversal and gate), `RESOLVES` and `BLOCKS` (reach), `REQUIRES_DECISION` (readiness). Every one carries a ref matching `ENTITY_REF_PATTERN` (`^[a-z0-9_.-]+:[^\s]+$`). The ref is part of its manifest content key (type, from, to, evidence_ref), so it resolves to that lowered record. `DEPENDS_ON` and `DELIVERS` are not lowered, because no source supports one (survey above). |
| Edges without a ref | The manifest header lists every lowered edge whose `evidence_ref` is absent or not namespaced, under `edges_without_evidence_ref`, with the pattern in `evidence_ref_pattern`. The list is empty: every lowered edge comes from a Topology edge record or a cited campaign record. No ref was fabricated. |
| Engine read-out | With `match_edge_evidence_refs_enabled` (#686) on, every returned S2R row in both directions carries `curated:ADVANCES:<id>->OBJ-1`, and every ref it carries is a lowered manifest record, with `evidence_refs_dropped` 0. The same rows under the frozen S2 snapshot carry no ref. Test: `test_admitting_advances_edge_carries_a_lowered_evidence_ref`. |
| Out of scope here | Dimension-level citations (`feature_contributions[].evidence_refs` from declared `evidence_edges`) are #690's declaration change. This lane supplies the edge data they would read. |
| Property-sourced values (R3 part 3, #692) | A known value that walks no edge (C0's declared effort 0.0, a modelled reach of 0) cites the record it comes from. The lowering writes that record's namespaced form, `curated:<path>`, the same string the `ADVANCES` `source_ref` already carries: `reach_modelled_evidence_ref` beside every `reach_modelled_ref` (C0–C2), and `record_evidence_ref` only on a row that declares effort or readiness (C0). C3 gets neither, and no row without a source record gets a ref. With `match_dimension_evidence_edges_enabled` on, every known dimension of every eligible S2R row cites a lowered record. Test: `tests/unit/test_l9_org_pack_audit.py::test_p1_every_known_dimension_cites_a_lowered_record_on_s2r` (auditor). |

## W1(b) (not repaired)

No committed record gives C1 a readiness value. Per the CTO answer and S4R-PREREG, W1(b) stays **NOT MET** under D9 = A. The strict expected failures in `tests/unit/test_l9_org_pack_audit.py` are unchanged.

## Pack registries (mechanical)

Adding a served design pack updates the registries that pin the served set, exactly as S1 did for `l9-org` in #670. In each case the new entry is an additional pin and no assertion is relaxed:
- `tests/unit/test_extension_capture.py` `ADMITTED_SINCE_SHA256`: the sync Cypher digest of `l9-org-r`, re-pinned for R3 because the interventions endpoint no longer writes the taxonomy edge;
- `tests/unit/test_legacy_pack_serving_boundary.py` `SERVED_PACKS`;
- `tests/unit/test_domain_neutrality_acceptance.py`: the served list;
- `tests/unit/test_outcome_vocabulary_required.py`: `l9-org-r` declares no outcome label, because its feedback loop is off as in `l9-org`.

## Reproduce

```bash
python docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2R/lower.py   # rewrites batches.jsonl, manifest.jsonl
pytest tests/unit/test_l9_org_s2r_lower.py
pytest tests/integration/test_l9_org_s2r_reach.py                              # Neo4j Enterprise testcontainer
```
