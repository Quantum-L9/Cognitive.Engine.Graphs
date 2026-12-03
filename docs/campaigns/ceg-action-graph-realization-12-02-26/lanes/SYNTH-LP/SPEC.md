<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [lane-spec, synthneutral, two-writer, line-provenance, cross-campaign]
owner: engine-team
status: active
/L9_META -->

# SYNTH-LP — synthneutral Station declares the two-writer row marker

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ` (CEG-ACTION-GRAPH-REALIZATION),
2026-12-03, on a cross-campaign request from the EIE capability-realization CTO
(`session_01FYrDGXxmuAZbwsn2XV6M1m`), routed by the operator.
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main`
at lane start.

## Why

EIE rail case P05 (synthneutral graph sync) fails with `P05 FAIL no row reached CEG;
sync not observed through Gate`. With the two-writer flags on, CEG writer admission
applies only when the target node declares `line_provenance: enum[observed|enriched]`
(`engine/sync/row_contract.py` writer_scoped ~L1085-1096, writer_admission
~L1305-1324). The TEST_ONLY plasticos `Facility` declares it
(`tests/fixtures/test_only_packs/plasticos/spec.yaml` ~L62); the TEST_ONLY synthneutral
`Station` does not. EIE's analysis: EIE
`docs/campaigns/eie-capability-realization-12-02-26/lanes/N2_RAIL_SYNC_CONTRACT.md`
L65-163 (read-only reference).

## Change

1. In `tests/fixtures/test_only_packs/synthneutral/spec.yaml`, under `Station`
   properties, add
   `- {name: line_provenance, type: enum, values: [observed, enriched]}  # row writer marker (two-writer contract v1, D9/D14)`
   beside `sync_version`, mirroring plasticos `Facility`.
2. Refresh everything CEG derives from that pack: `TEST_ONLY.json`
   `synthneutral.ceg_spec_sha256` and a new `revision_note` entry `r7`, plus any other
   fixture digest or generated file a repository check derives from it. The EIE
   cartridge `sha256` in `TEST_ONLY.json` is left as-is; the r7 note says the EIE
   counterpart follows on the EIE side.
3. Update the existing tests whose rows or expectations the new declaration changes,
   at their root: `tests/integration/test_unlive_contract_refusal.py` item 15
   (`test_synthneutral_accepts_observed_and_refuses_enriched`) and any synthneutral
   expectation in `tests/unit/test_pack_provenance.py`,
   `tests/unit/test_sync_provenance.py`.
   Rows gain `line_provenance: observed`; add the `line_provenance: enriched` refusal
   case for synthneutral as plasticos has it. Never weaken an assertion.

## Write paths

- `tests/fixtures/test_only_packs/synthneutral/spec.yaml`
- `tests/fixtures/test_only_packs/TEST_ONLY.json`
- `tests/integration/test_unlive_contract_refusal.py`
- `tests/unit/test_pack_provenance.py`
- `tests/unit/test_sync_provenance.py`
- `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/SYNTH-LP/SPEC.md` (this file)

Read-only: `tests/integration/test_boot_init_schema.py` (actively claimed by campaign ceg-known-gaps-01 lane l-schema; a needed change there is a CTO-QUESTION), `engine/**`, `chassis/**`, the plasticos pack, every other repository
(EIE is read-only reference; the EIE CTO does the cartridge, `CEG_REVISION` bump and
rail rerun).

## Acceptance

- S1: synthneutral `Station` declares `line_provenance: enum[observed, enriched]` and the pack still passes complete native admission with guards on (existing loader tests green).
- S2: `TEST_ONLY.json` records the new synthneutral `ceg_spec_sha256` that equals `sha256sum` of the committed spec, with an r7 revision note; every repository check that derives from the pack passes (`make validate`).
- S3: a real-Neo4j test shows a synthneutral row with `line_provenance: observed` syncing and being read back with the two-writer flags on, and a `line_provenance: enriched` row refused while the contract is not live, with nothing written.
- S4: every test in the write paths above passes at the lane head on real Neo4j, run targeted and named by test id in the PR body; no test is skipped, xfailed or weakened.
- S5: the PR body states the merged-SHA hand-off the EIE CTO needs (synthneutral sha256 old → new).

## Scope stops

An engine change is out of scope: if S3 cannot hold without one, write a
`CTO-QUESTION` with the failing test and the exact engine location.

## Addendum (2026-12-03, CTO answers during the lane)

**Write paths, added:** `tests/unit/test_sync_version_guard.py` (the CTO registered the claim;
no other campaign holds it).

**Reason.** Once synthneutral `Station` declares `line_provenance`, turning precedence on
without the two-writer flag is a refused configuration for the pack
(`tests/unit/test_pack_provenance.py::_pair_two_writer_flags`, l-l5-pack ruling
2026-12-01). With the flags paired, the generator compiles the two-writer statement for a
marked pack (`engine/sync/row_contract.py`). Under that statement the single-writer
stale-write pins no longer hold:
- the merge compiles a different statement;
- an unversioned pack is refused;
- a MATCH-SET endpoint is refused.

The single-writer guard is still a supported engine path for any tenant pack without the
marker, so its pins must survive (CTO option (b)).

**Resolution.**

- `tests/unit/test_sync_version_guard.py`:
  - `precedence_on` sets the paired flags and writer map exactly as
    `_pair_two_writer_flags` does.
  - The five single-writer tests run on `_single_writer_raw()`, an explicitly named
    unmarked variant of the shipped pack. Every lock, compare, write and `stale_count`
    assertion is unchanged.
  - The new test `test_the_shipped_pack_compiles_the_two_writer_statement_with_paired_flags`
    pins the marked path on the unmodified shipped pack.
- `tests/unit/test_sync_provenance.py`: the precedence-only inline fixture builds on the same
  named helper `_single_writer_raw()`, with the same docstring. Its assertions are unchanged.
