<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, two-writer]
owner: engine-team
status: active
/L9_META -->

# Lane l-l5-pack — PlasticOS design pack declares Facility.line_provenance

## Status
Approved (master 2026-12-01 03:45Z, inside approved L-L5 scope; D9 as amended — line_provenance is a ROW property declared in the domain spec; D14; frozen contract v1+A1+A1.1).

## Objective
EIE's PlasticOS 0.6.3 pair check fails against CEG main a39b1b65 because tests/fixtures/design_packs/plasticos/spec.yaml does not declare Facility.line_provenance (enum observed|enriched), so CEG keeps PlasticOS single-writer. Declare it so the PlasticOS design pack is two-writer per the frozen contract.

## Scope & non-goals
Scope: pack declaration plus a witness test. Non-goals: no engine change (engine behaviour is what #604 merged); no other pack property change unless required for the declaration to admit; no production pack (operator-published).

## Exclusive write paths
tests/fixtures/design_packs/plasticos/spec.yaml (Facility line_provenance declaration only), tests/unit/test_plasticos_two_writer_pack.py (new), tests/integration/test_plasticos_two_writer_pack.py (new, optional real-Neo4j witness)

## Acceptance & required tests
The pack admits (`tools/validate_domain.py tests/fixtures/design_packs/plasticos/spec.yaml --complete` exits 0); a unit test asserts Facility declares line_provenance as enum[observed|enriched] and that with the two-writer flags on SyncRowContract for /v1/sync/facilities treats the target as two-writer (line_provenance required per row, processed_polymers items carry provenance); a test fails on main a39b1b65 and passes after; make check / make test green.

## Scope amendment (CTO 2026-12-01)
Flag pairing: for a pack that declares line_provenance, `sync_provenance_precedence_enabled` on requires `sync_writer_scoped_line_delete_enabled` on; otherwise refused. Widened exclusive write paths: tests/unit/test_pack_provenance.py, tests/unit/test_native_strict_compatibility.py, tests/fixtures/test_only_packs/plasticos/spec.yaml, tests/fixtures/test_only_packs/TEST_ONLY.json, tests/fixtures/native_authoring_predecessor_f8d933.json (digest re-pin only if it pins current bytes).

## Dependencies
#604 merged (yes).

## Merge method
Squash by master on a ready line naming this spec; on merge the CTO sends the master `GATE eie-l5-C <ceg main sha>` material with the declaration's file:line.

## PR & status
PR tbd; approved.
