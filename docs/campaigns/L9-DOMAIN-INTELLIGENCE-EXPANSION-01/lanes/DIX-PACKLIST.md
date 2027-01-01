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

No pull-request check runs the unit or graph tests, so these are run by hand:

- the two files of the tests above;
- every test file that reads the design packs, directly or through the shared fixture modules, with the graph tests against Neo4j;
- `tests/architecture`.

No other list misses the pack. The results are in the pull request.
