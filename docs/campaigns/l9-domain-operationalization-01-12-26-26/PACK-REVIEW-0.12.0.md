<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet, feedback-loop]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.12.0-reviewed

**Not approved yet.** An agent prepared this packet. It is not a review.

This pack succeeds 0.11.0-proposed. It makes exactly one semantic change: the
`feedbackloop` block is enabled with signal-weight learning declared, and the
pack names its outcome node label `ProviderOutcome`. Everything else — nodes,
edges, scoring, directions, the fact-status block — is byte-identical to
0.11.0 except the version line and the feedback block.

## Why

The first real closed-loop learning use case for the L9 domain (roadmap
`docs/roadmap/l9/l9-domain-intelligence-roadmap-12-31-26.md` in
Cursor-Governance PR #2476, §9.1 and §15 Horizon 0) is feed verification:
Cursor-Governance `topology_ceg.py verify` compares the graph's
`capability_providers` match answers against the providers the run's own
packets name. That comparison is deterministic ground truth already produced
by an existing consumer. Recording its per-kind verdicts as outcomes is what
turns a verified feed check into learning evidence CEG already knows how to
consume.

Without this declaration CEG cannot learn on this tenant at all:
`_feedback_effective` requires the pack's `feedbackloop.enabled`, match loads
learned weights only when `signal_weights.enabled`, and the outcome vocabulary
gate requires the pack to declare `outcome_node_label`. This change supplies
exactly those three declarations and nothing else. It reuses the existing
outcome contract (`handle_outcomes`: `match_id` + `candidate_id` +
`success|failure|partial`, optional `outcome_id` idempotency key) and the
existing capability (`outcomes` requires `sync:write`, which the `l9-ops`
subject already holds via `l9_ops_sync`); no capability, endpoint, or scoring
change is needed or made.

## What does not happen yet

Enabling the pack block changes no served behaviour until the consumer emits
outcomes and a human admits learned weights. `learned_weight_auto_apply_enabled`
and `feedback_boost_propagation_enabled` remain off (founder decisions D2/D5,
PR #977): recalculation may record `DimensionWeightChange` candidates with
evidence, but no weight moves without a human `apply_weight_proposal`.
`min_outcomes_for_recalculation: 20` is set because one verify run emits
roughly one verdict per (kind, repository) pair across ~10 kinds.
`recalculation_cadence_days: 7` matches the weekly feed rhythm. No weight,
threshold, or dimension changes: currentness still rides beside the score
(`factstatus`), never inside it.

## The bytes to approve

| | |
|---|---|
| Pack | `l9-ops` 0.12.0-reviewed |
| **sha256 to approve** | **`55b6369d1f1e72ab61d592e13d2da8b57329c4f0ee25258f791ac4467bc52835`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `ee6a887c9be63c4edd2fb9963a327d4b6f1af2fd436b6d8ccd29ee90700d67b1`, with two lines changed: the version, and the comment that forbids this relabelling |
| Predecessor | 0.11.0-proposed, sha256 `6de3e3eedcc231b0103e0d52bb1d19c0f71d82eb8bf34e2b411c8d3be86802df` |

Reproduce the digest from a clone of this repository at the commit carrying the source sha256
above: replace `\n  version: 0.12.0-proposed\n` with `\n  version: 0.12.0-reviewed\n` and the
`-proposed` comment line with its `-reviewed` text, exactly as
`test_the_0_12_review_packet_names_the_exact_bytes_to_approve` does, then sha256 the result.
The result must be `55b6369d1f1e72ab61d592e13d2da8b57329c4f0ee25258f791ac4467bc52835`.
That test also proves the reviewed bytes load under complete native admission.

## Approval text

A named reviewer who has personally reviewed `l9-ops` 0.12.0 and the exact sha256 above, and
approves it for staging then production, posts that statement on the pull request carrying
these bytes, from their own GitHub account. The comment URL becomes the approval reference in
the publication receipt. Until then staging and production keep serving their current packs,
and nothing in this change touches them.
