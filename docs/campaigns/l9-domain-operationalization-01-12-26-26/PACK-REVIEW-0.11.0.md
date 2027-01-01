<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet, withdrawal]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.11.0-reviewed

**Not approved yet.** An agent prepared this packet. It is not a review.

This pack succeeds 0.10.0-proposed. It makes exactly one semantic change: the Repository node
declares the two-writer row marker `line_provenance: enum[observed, enriched]`. Everything else
— nodes, edges, scoring, directions, the fact-status block — is byte-identical to 0.10.0 except
the version line and the marker's comment.

## Why

EIE's joint-retraction path (`withdrawn_fields`) requires the endpoint row schema to declare
`line_provenance` and the row to carry `line_provenance: enriched`. Without the declaration EIE
refuses withdrawals for `l9-ops` by design, and this engine refuses the key. Declaring the
marker is the CEG-side half of resolving withdrawal with its authoritative owner. The EIE-side
half (re-vendored pack, pins, tests) lands in the EIE repository against these exact bytes.

## What does not happen yet

Declaring the marker changes no runtime behavior. Every withdrawal flag defaults off on both
sides (here: `sync_writer_scoped_line_delete_enabled`, `sync_enriched_withdrawal_enabled`,
`sync_provenance_precedence_enabled`; in EIE: `L9_GRAPH_RETRACTION_ENABLED`). The Topology
lowering sends no marker and its rows are admitted unchanged under the shipped defaults —
pinned by `test_committed_lowering_rows_are_still_admitted`. The frozen contract's own
half-configuration rule applies: precedence on with writer-scoped off refuses the marked
endpoint at contract construction (pinned by
`test_declarations_are_admitted_with_provenance_precedence_on`), and the boot check refuses
to serve a marker domain in that half-configuration. Enriched rows are admitted only under
the full chain. Activation remains a separate operator decision in both engines, in the
order this engine's settings already enforce.

## The bytes to approve

| | |
|---|---|
| Pack | `l9-ops` 0.11.0-reviewed |
| **sha256 to approve** | **`f3753eb67c4a52f3e7a9a330df58c1cf99069eea47954c302968a3057904061b`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `6de3e3eedcc231b0103e0d52bb1d19c0f71d82eb8bf34e2b411c8d3be86802df`, with two lines changed: the version, and the comment that forbids this relabelling |
| Predecessor | 0.10.0-proposed, sha256 `48aac1dafb0da0dcf41be0d85f25d34a7bacff5fd5e00ba2c13a0bc84214c458` |

Reproduce the digest from a clone of this repository at the commit carrying the source sha256
above: replace `\n  version: 0.11.0-proposed\n` with `\n  version: 0.11.0-reviewed\n` and the
`-proposed` comment line with its `-reviewed` text, exactly as
`test_the_0_11_review_packet_names_the_exact_bytes_to_approve` does, then sha256 the result.
The result must be `f3753eb67c4a52f3e7a9a330df58c1cf99069eea47954c302968a3057904061b`.
That test also proves the reviewed bytes load under complete native admission.

## Approval text

A named reviewer who has personally reviewed `l9-ops` 0.11.0 and the exact sha256 above, and
approves it for staging then production, posts that statement on the pull request carrying
these bytes, from their own GitHub account. The comment URL becomes the approval reference in
the publication receipt. Until then staging and production keep serving their current packs,
and nothing in this change touches them.
