<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, sync, provenance]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-p22-provenance-marker

## Status
Product defect ACCEPTED by the master (2026-12-01T18:32Z, M-P22). Option A or C is decided by the FACT below, which is PENDING WITNESS. Option B is not decided by CEG (operator; see ../deploy-checklist-two-writer.md). Order: this spec, then the witness test, then the fix as a separate PR. Tests first.

## Finding
On main (8e7a5ee0 and f7855471; neo4j:5.18-enterprise) all 5 tests in tests/integration/test_inference_resync_identity.py fail deterministically:
- `test_identical_resync_keeps_the_evidence_revision[companions_omitted, companions_omitted_sync_version_bumped, identical_row_same_sync_version, sync_version_bumped]`
- `test_concurrent_identical_resyncs_keep_one_obligation_and_one_send`

Each fails with `ValueError: sync /v1/sync/facilities: Facility property 'line_provenance': provenance companion of no storable property declared beside it` (engine/sync/row_contract.py:227, `provenance_defects`), surfacing as `Sync refused, nothing written`. The failure is at sync admission, upstream of the inference trigger. Neither #622 (l-obl-key) nor l-obl-order changes this behaviour. This lane makes the five green and no other lane may mask them.

## Product question: does a sync get refused under the shipped defaults?
No. Evidence on main e79b1aaf:
1. Shipped defaults are `sync_provenance_precedence_enabled = False` (engine/config/settings.py:475) and `sync_writer_scoped_line_delete_enabled = False` (:486). With these defaults the refusal is never reached: `provenance_defects` runs only through `_provenance_scope_defects`, called only when precedence is on (engine/sync/row_contract.py:482-483). The handler builds the row contract only when row-type validation or precedence is on (engine/handlers.py:1676). No compose or env file sets either flag.
2. With precedence ON and writer-scoped OFF, any domain declaring `Facility.line_provenance` is refused at row_contract.py:227. The writer-marker exemption requires the writer-scoped flag (row_contract.py:222-223). The design pack declares the marker as well (tests/fixtures/design_packs/plasticos/spec.yaml:42), as does the test-only pack (tests/fixtures/test_only_packs/plasticos/spec.yaml:62, added by #612, 28e5eff7).
3. The settings validator forbids writer-scoped without precedence (settings.py:27-35 `WRITER_SCOPED_LINE_DELETE_REQUIRES`, validator at :1267) but not the converse, so the refused combination is a valid configuration.
4. Whether the Constellation.Gate seam runs with precedence on and writer-scoped off is UNKNOWN from CEG: its flag set lives in Constellation.Gate, and its 40/40 pass cannot be read from here. Asked of the master.

So the defect is real for any deployment that turns precedence on before the two-writer contract, which is exactly what the test does (test_inference_resync_identity.py:82 enables precedence only).

## FACT (PENDING WITNESS)
Question: with `sync_provenance_precedence_enabled` ON and `sync_writer_scoped_line_delete_enabled` OFF, on a domain that declares `Facility.line_provenance` with two writers, and the admission refusal bypassed in the test (calling the generator / sync Cypher directly):
- When the enriched writer syncs a line list, can the legacy (non-writer-scoped) stale-line delete remove lines the observed writer wrote?
- Can the reverse happen?

Answer: PENDING. To be established by a witness test (unit Cypher-shape and/or real Neo4j; which one is stated with the result), with the file:line of the delete clause in engine/sync/generator.py.

## Ruling (master 2026-12-01T18:32Z), conditional on the FACT
- **Cross-writer removal possible ⇒ A is REJECTED, C applies.** Extend the existing settings validator (engine/config/settings.py, beside :27-35 / :1265-1273) so startup fails, naming the missing flag, when precedence is on, writer-scoped is off and a loaded domain declares `line_provenance`. If domains load after `Settings`, the check goes where domains load at boot; engine/boot.py is Ask-First, so CTO-QUESTION before touching it. The 5 resync-identity tests then set `sync_writer_scoped_line_delete_enabled` ON in their fixture, assertions unchanged: that is a correct fixture, not a mask, because the configuration they ran (precedence-only with a declared marker) is invalid.
- **Safe ⇒ A applies.** One line in `provenance_defects` (accept a declared `line_provenance` marker regardless of the writer-scoped flag; its `enum[observed|enriched]` declaration still checked), a unit test, and the 5 tests passing unchanged.

Rejected or not ours: B (both flags on by default plus `SYNC_WRITER_NODE_PROVENANCE`) is the operator's decision, not CEG's.

## Valid configurations
The same table goes into docs/FEATURE_GATES.md in the fix PR.

| `sync_provenance_precedence_enabled` | `sync_writer_scoped_line_delete_enabled` | Writer map (`SYNC_WRITER_NODE_PROVENANCE`) | Valid? |
|---|---|---|---|
| off | off | — | Valid (shipped default): last write wins, legacy stale-line delete, no provenance admission check. |
| on | on | set, every writer node mapped | Valid: two-writer contract live (also needs the defaults in ../deploy-checklist-two-writer.md). |
| on | off | — | PENDING WITNESS: valid only if the FACT shows no cross-writer removal (then A); otherwise invalid and refused at startup when a loaded domain declares `line_provenance` (C). |
| off | on | — | Invalid: startup refused (settings.py:27-35, :1265-1273). |

## Exclusive write paths
Witness: a new test file (e.g. tests/unit/test_line_provenance_cross_writer_delete.py, and/or tests/integration/ for real Neo4j). Option A: engine/sync/row_contract.py (`provenance_defects` only), a new unit test file, docs/FEATURE_GATES.md (the configuration table). Option C: engine/config/settings.py (the validator only) or, if domains load later, the boot-time load site after a CTO-QUESTION (engine/boot.py is Ask-First), a new unit test file, tests/integration/test_inference_resync_identity.py (the settings fixture only, assertions unchanged), docs/FEATURE_GATES.md (the configuration table).

## Acceptance
- The witness test states its answer to both FACT questions and the delete clause's file:line.
- The 5 tests in tests/integration/test_inference_resync_identity.py pass on real Neo4j with assertions unchanged (option A: file untouched; option C: settings fixture only).
- Option C: startup refused, naming the missing flag, for precedence on + writer-scoped off + a loaded domain declaring `line_provenance`; startup unaffected for both configurations listed as valid.
- No assertion is weakened anywhere.
- A malformed `line_provenance` declaration is still refused; a `*_provenance` companion with no storable base other than the marker is still refused.
- The flag-off path (precedence off) is unaffected: `provenance_defects` is still not reached.

## Dependencies
The witness FACT. Separately, the Gate seam flag set (point 4 above).

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Witness pending; fix not started.
