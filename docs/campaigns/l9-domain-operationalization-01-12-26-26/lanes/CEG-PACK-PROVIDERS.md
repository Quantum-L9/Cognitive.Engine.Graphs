<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-operationalization-01, lane-spec, l9-ops, domain-pack]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-PACK-PROVIDERS

Campaign: L9-DOMAIN-OPERATIONALIZATION-01

Brief-SHA256: efb88385d5ddc418956c8b757cffb56f23262784473e8b9f3f68a0a0ae709500

The builder computed this digest from the brief as its session received it, with one final newline.

## Objective

The next proposed revision of the `l9-ops` pack, 0.9.0-proposed, with one correction: `capability_providers`
no longer names a repository whose newest Topology Packet does not state a capability of the asked kind.

## Acceptance criteria

| # | Criterion | Where it is shown |
|---|---|---|
| 1 | A test loads two packets of one repository, the newer without the capability, and the question no longer counts it as a provider; the test fails on pack 0.8.0. | `tests/integration/test_l9_ops_second_load.py`, `test_a_provider_that_ended_is_not_named`. Run on 2026-12-31 with the signed 0.8.0 bytes in the fixture's place, it failed because the repository was still named. |
| 2 | A repository whose newest packet still states the capability is answered exactly as in 0.8.0. | Same file, `test_a_provider_that_still_provides_is_answered_as_the_deployed_pack_answers`: order, score and dimension scores against the pack bytes the deployment contract declares. |
| 3 | The signed 0.8.0 pack and its deployed copy are byte-identical to main. | This change does not touch `.l9/deployment.yaml`. `tests/unit/test_deployment_staging.py` pins the signed digest. |
| 4 | The review packet states the new digest, what changed in plain words, and what the founder is asked to approve. | [`PACK-REVIEW-0.9.0.md`](../PACK-REVIEW-0.9.0.md) |

## Decisions

- **The repository is left out, not marked.** `repository_references` marks an ended entry with
  `current_statement` 0 and still returns it. The same form here would add a score to every provider and so
  break criterion 2. `capability_breadth` therefore becomes 0 for an ended provider, and a hard
  `decision_arbitration` constraint refuses that 0. The lowest score of a real provider is 1/3. No engine
  code or setting changes: the constraint is on by default (`MATCH_ARBITRATION_IN_CYPHER_ENABLED`).
- **The edge's packet is compared, not the Capability's.** Repositories can share a Capability, whose
  `packet_id` is that of the last one to state it. `PROVIDES.evidence_ref` names the packet of the edge.
- **No `packet_id` means nothing to compare,** so the repository is named as in 0.8.0.
- **The old test is replaced.** `test_a_provider_that_ended_is_still_named` recorded the limit this lane
  removes.

## Known limits

- `capability_breadth` of a named repository still counts its ended capabilities of any kind, as in 0.8.0.
  Correcting that changes scores, which criterion 2 excludes. The review packet puts it to the founder.
- The response carries one more diagnostic entry, `pareto.arbitration`.

## Not in this lane

Approval, declaration for staging or production, release and deployment. A new node label or fact class.
