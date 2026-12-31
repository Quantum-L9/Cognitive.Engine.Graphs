<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, deployment-receipt]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-REL-1: what runs in which environment

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01, first part of lane DIX-REL. DIX-REL-2 adds releases and declared profiles.

Brief-SHA256: 0c3bbf89e1bb576635828623ce537010cf35dc53a505dc9ad532dc0aaf3a3cca

`tools/lower_deployment_receipts.py` turns deployment receipts into graph facts, offline. No engine code or flag changes.

## Criteria of this part

`G` is `tests/integration/test_l9_facts_releases.py`, on Neo4j through the engine's own `sync`. `U` is `tests/unit/test_lower_deployment_receipts.py`.

| # | Criterion | Where it is shown |
|---|---|---|
| 2 | A receipt that did not pass deploys nothing; what ran before stays, unconfirmed while the outcome is open. | `G::test_a_receipt_that_did_not_pass...`, `G::test_a_stated_outcome...`, `G::test_a_no_effect_receipt...` |
| 3 | A passing rollback moves its own environment only. | `G::test_a_rollback_moves...`, `G::test_a_recovered_first_deployment...` |
| 4 | Order, repetition and late loads change nothing. | `U::test_any_order...`, `G::test_order_repetition...` |
| 5 | A missing or expired receipt ends nothing. No receipt is never "not deployed". | `G::test_missing_and_expired...`, `G::test_a_passing_deployment...` |
| 7 | Each fact names its receipt digest; a receipt that does not verify is refused by name. | `U::test_the_pack_admits...`, `U::test_a_receipt_whose_digest...` |
| 8 | Loaded through `sync` with a pack of its own; PlasticOS answers are equal before and after. | `G::test_plasticos...` |
| 9 | What the real receipts contain. | next section |

DIX-REL-2 covers 1 and 6, and the parts of 4, 5, 7 and 8 that concern releases and profiles.

## What the real receipts contain

Read on 2026-12-31 from every page of the artifact list, in the lane's container only. All 89 digests verify.

| Receipt | PASS | FAIL |
|---|---|---|
| Deployment, production / staging | 54 / 8 | 7 / 6 |
| Rollback, staging | 4 | 0 |
| Operation, production (not lowered: it changes no release) | 10 | 0 |

- 10 products in 12 product and environment pairs, 2026-11-16 to 2026-12-31. All 12 answer confirmed.
- No receipt is BLOCKED, UNKNOWN or PASS_WITH_FINDINGS, and no recovery is recorded. Synthetic receipts cover those.
- No FAIL has the producer's observation, so all 13 leave their outcome open. The 20 observations found say `state_changed`.
- Artifacts expire after 90 days, although the workflows ask for 365; the first on 2027-02-14.

## Decisions

- **Nothing stored is called current.** Nodes are immutable; `DEPLOYED` finds the newest observation when it is asked.
- **`previous_release` of a deployment is not evidence of what ran.** It is the release to return to.
- **A rollback receipt without `previous_release` makes nothing current.** It records the recovery of a failed first deployment and carries that release's own image.
- **Only the producer's verified observation closes an outcome.** `rolled_back` counts only for the same image; `no_effect` says nothing about what runs.
- **One receipt that does not verify refuses the whole run,** as `tools/lower_topology_packets.py` does.
- **Limit:** `DEPLOYED` is Cypher that a pack or an engine action must carry before a caller can ask it.
