<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, l9-interventions, tests]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-PACKLIST: two tests did not know the new pack

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

## Cause

#960 added the design pack [`l9-interventions`](../../../../tests/fixtures/design_packs/l9-interventions/spec.yaml). Two unit tests list the admitted packs by name and were not extended, so both were red on main. Neither the pack nor the engine is at fault.

No pull-request check runs the unit tests, so the red did not show on #960.

## Change

| Test | Change |
|---|---|
| `test_served_packs_declare_every_structural_property_they_use` | The pack is in the expected list. Its `structural_property_defects` are `[]` without any change to it. |
| `test_flag_off_design_pack_cypher_is_byte_identical_to_main` | One entry in `ADMITTED_SINCE_SHA256` pins the pack's Cypher. |

`MAIN_DESIGN_PACKS_SHA256`, `MAIN_DIGEST_PACKS` and the digests of the other packs are unchanged. Nothing under `engine/` or `chassis/` and no pack is changed.

## What the new digest covers

The test turns an endpoint that cannot be generated into an `ERR` line, and a pinned error would look like a pass. So the Cypher was read before it was pinned:

- **The seven node endpoints are in the digest.** Each gives a `MERGE` on its key and a `SET` with the tenant. No line is an `ERR` line.
- **The eleven relationship endpoints are not.** The test skips them in every pack, because `relationship_merge_query` writes their Cypher and not `SyncGenerator`. They were generated with that function and read too: each one resolves and gives its `MERGE`.

## Tests

No pull-request check runs the unit tests, so these were run by hand on the code of this change, based on main at `fe722b28`:

| Run | Result |
|---|---|
| The two files of the tests above, before the change | 2 failed, 146 passed |
| The same two files, after it | 148 passed |
| Every test file outside `tests/integration` that reads the design packs, directly or through the shared fixture modules, and `tests/architecture` | 3638 passed, 9 skipped, 6 expected failures |
| The graph tests that read the design packs, against Neo4j | **Stopped.** 113 of 292 had finished, and all of them passed |

- No other list in these files misses the pack.
- The skips and expected failures are older than this lane: eight packs that are declared dormant, one check that applies to no index file, and six gaps recorded as open.
- The graph run was stopped because this change touches two lists in unit tests and a document, no pack and no engine code. The tests of `test_l9_interventions.py` are among those that had not run.
