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
AWAITING MASTER. Classified as a product defect (CEG CTO directive 2026-12-01). The fix is held until the master chooses an option below; nothing is built before that.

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

## Options (awaiting master)
- **A (recommended):** accept a declared `line_provenance` marker regardless of the writer-scoped flag. One-line change in `provenance_defects` (drop the `_writer_scoped_enabled()` condition from the marker exemption; the marker's own `enum[observed|enriched]` declaration is still checked). Tests first: a unit test with precedence on and writer-scoped off showing a declared marker is accepted (and a malformed marker still refused), and the 5 resync-identity tests passing unchanged.
- **B:** default both flags on, plus provisioning of `SYNC_WRITER_NODE_PROVENANCE` (writer-scoped also requires `sync_declared_projection_enabled`, `buyer_line_identity_enabled` and `ingress_packet_audit_enabled`, settings.py:27-35).
- **C:** a boot-time settings validator refusing precedence-on with writer-scoped-off when a loaded domain declares `line_provenance`.
- **A then B** as a separate lane.

The test file tests/integration/test_inference_resync_identity.py stays untouched in every option, including its declaration and assertions.

## Exclusive write paths (option A)
engine/sync/row_contract.py (`provenance_defects` only), a new unit test file (e.g. tests/unit/test_line_provenance_marker_admission.py), docs/FEATURE_GATES.md only if the documented behaviour changes.

## Acceptance (option A)
- The 5 tests in tests/integration/test_inference_resync_identity.py pass on real Neo4j, unchanged.
- No assertion is weakened anywhere.
- A malformed `line_provenance` declaration is still refused; a `*_provenance` companion with no storable base other than the marker is still refused.
- The flag-off path (precedence off) is unaffected: `provenance_defects` is still not reached.

## Dependencies
Master ruling on the option. Separately, the Gate seam flag set (point 4 above).

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Not dispatched; awaiting master.
